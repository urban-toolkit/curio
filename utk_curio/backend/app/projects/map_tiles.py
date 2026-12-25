"""Large rasters and raster collections as map tiles: the links a page draws
them by, and the tiles behind a link.

A page asks for a link on a route of its own: a dataflow's canvas
(:func:`on_a_canvas`), a dashboard (:func:`on_a_dashboard`), and a canvas with
no dataflow yet (:func:`on_an_unsaved_canvas`). A dashboard's also says which
output named a Python node's raster that an Autark node handed on
(``handed_on_rasters.py``). The sandbox opens the output as that page's other
reads open it, and answers the source it keeps for it
(``sandbox/app/map_tiles.py``). A table of a raster collection's files names
only the ids of its collections, which are looked up here for whoever reads
them (:class:`Reader`) before the sandbox opens a file of one. One of them may
be a photo that a service gives as map tiles: the page then gets that
service's own address, and nothing of what follows is for it
(``photo_tiles.py``).

A link is a template of tile URLs with a token in its query
(:class:`Grant`), signed under a salt of its own (``common/signed_links.py``)
for :data:`LINK_TTL_SECONDS`. It holds no sign-in, no read session and no
output's name: the sandbox finds a source by its key, which the token holds
and the requests of the sandbox carry in a header. A tile's route needs no
sign-in, since a map sends none with a tile. The token opens the source on
the path of the dataflow it names alone, and only while whoever the link was
made for may still read what it draws, which is asked again every
:data:`CHECKED_FOR_SECONDS` (:func:`_still_reads`).

``tests/test_projects/test_map_tiles.py`` and the ``test_map_tiles_*.py``
beside it, on collections, dashboards, hosted guests and the logs, hold who
gets a link and who gets its tiles, as ``test_handed_on_rasters.py`` does for
a raster an Autark node handed on.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable, Optional

from flask import Response, after_this_request, jsonify, request, url_for

from utk_curio.backend.app.common import signed_links
from utk_curio.backend.app.common.address_limiter import AddressLimiter
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.discovery.application import exec_collections
from utk_curio.backend.app.discovery.application.exec_collections import read_account, read_account_for
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError, sandbox_request
from utk_curio.backend.app.projects import handed_on_rasters, output_reads, photo_tiles, services, visitor_copies
from utk_curio.backend.app.projects.repositories import NotFoundError
from utk_curio.backend.extensions import db
from utk_curio.common import map_tiles as grid

logger = logging.getLogger(__name__)

#: How long a link opens its tiles.
LINK_TTL_SECONDS = 8 * 60 * 60

#: What the links' tokens are signed under: a token of another kind of link,
#: such as a collection's file's (``discovery/application/media.py``), opens
#: no tile, and one of these opens nothing else.
_LINK_SALT = "curio-map-tiles"

#: How long a link's check of who may read what it draws answers its tiles
#: before it is made again, a refusal no longer than an approval, and how many
#: links' checks this process remembers.
CHECKED_FOR_SECONDS = 30
MAX_REMEMBERED_CHECKS = 4096

#: The tiles one address may ask for in a minute, and all of them together,
#: from this process: the one the dataflow belongs to in a start of several.
TILES_PER_MINUTE = 3000
OVERALL_TILES_PER_MINUTE = 30_000
_BUDGET = AddressLimiter(TILES_PER_MINUTE, OVERALL_TILES_PER_MINUTE)

#: How long the sandbox may take to answer a tile: it waits 3 s for a place
#: and reads for 8 s at most, and answers 503 past either.
SANDBOX_TILE_TIMEOUT = 13

#: The most characters a source's credit takes, as the sandbox cuts a
#: raster's own.
MAX_CREDIT = 300

#: The visitor a block serves that serves no hosted guest
#: (``visitor_copies.serving_visitor``): a name none of them has, under which
#: not even the request's sign-in lists a hosted guest's own dataset.
_NO_GUEST = ""


class Refused(Exception):
    """A link or a tile that is not given: the answer's HTTP *status*, its
    *code*, and why, in words the page reads after "input_0 cannot be drawn: "."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code

    def answer(self) -> tuple:
        return jsonify({"error": self.code, "message": str(self)}), self.status


class NotTheirs(Refused):
    """A table names collections its reader may not read, *ids*."""

    def __init__(self, ids: list):
        super().__init__(
            403, "collection-not-readable",
            "it comes from a dataset that you cannot read in this dataflow",
        )
        self.ids = ids


def _not_now() -> Refused:
    return Refused(503, "unavailable", "it cannot be read now; try again in a moment")


def _no_card() -> Refused:
    return Refused(404, "not-found", "no card of this dashboard reads it")


def _not_a_link() -> Refused:
    """The one answer to a token that opens nothing here: not one of ours, past
    its time, of another dataflow, or whose reader lost access."""
    return Refused(403, "link-refused", "this link to its map tiles opens nothing now; ask for another")


# ---------------------------------------------------------------------------
# What a page asks a link to, and who reads it
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Asked:
    """The output a page asks a link to, as it names one to ``/raster``:
    *file_name*, and *part*, its place in what a node returned together, or
    None. *named_by* is the output that named it, for a raster an Autark node
    handed on, which a dashboard alone asks about."""

    file_name: str
    part: Optional[int] = None
    named_by: Optional[str] = None

    @classmethod
    def of(cls, body) -> "Asked":
        """What *body*, a request's, asks a link to. Raises :class:`Refused`
        for one that does not name an output."""
        body = body if isinstance(body, dict) else {}
        file_name, part, named_by = body.get("fileName"), body.get("part"), body.get("namedBy")
        a_place = part is None or (isinstance(part, int) and not isinstance(part, bool) and part >= 0)
        a_name = named_by is None or (isinstance(named_by, str) and named_by != "")
        if not isinstance(file_name, str) or not file_name or not a_place or not a_name:
            raise Refused(
                400, "bad-request",
                "name an output as fileName, its part, a whole number, as part, and what named it as namedBy",
            )
        return cls(file_name, part, named_by)


@dataclass(frozen=True)
class Opening:
    """How the sandbox opens what a page asked for: from the saved output's
    file *saved_path*, when there is one, or in the session *session*, with
    the accounts whose files it reads for the reader's, *owners*. *visitor*
    says it is for a dashboard's page or a hosted guest, whose reads have
    places of their own."""

    asked: Asked
    session: Optional[str]
    saved_path: Optional[str] = None
    owners: tuple = ()
    visitor: bool = False


@dataclass(frozen=True)
class Page:
    """Where a link is used: *dataflow*, the dataflow its path names, or None
    on a canvas that has none. A hosted guest's names their own copy, whose
    backend process serves it. Given before the copy is made, it also names
    *example*, the dataflow it will copy, which stands for the copy until
    then (:func:`_still_reads`)."""

    dataflow: Optional[str] = None
    example: Optional[str] = None

    @classmethod
    def of(cls, project_id: str, own: Optional[str]) -> "Page":
        """The page of *project_id*, whose own copy, for a hosted guest who
        asks, is *own*, made or not yet."""
        if own is None:
            return cls(project_id)
        return cls(own, None if visitor_copies.is_copy(own) else project_id)


@dataclass(frozen=True)
class Files:
    """The raster collections a table names, as the sandbox opens their files:
    *collections* and *indexes*, each by id, as a node's run gets them;
    *stores*, the key of the store that holds each; *opens_as*, the accounts
    that open them; *credit*, whose imagery it is; *found*, each as the Data
    Catalog finds it, by id; and *missing*, the ids their reader reads no
    collection by."""

    collections: dict
    indexes: dict
    stores: dict
    opens_as: Optional[dict]
    credit: Optional[str]
    found: dict
    missing: list


@dataclass(frozen=True)
class Reader:
    """Whose raster collections a table's files are read from: those the
    account *account_id* reads, its own and those listed by *through*, a
    dataflow it owns or was invited to edit, None for one it only watches. For
    a hosted guest, *guest* names the visitor (``visitor_copies.visitor_of``),
    since every guest has one account: what another guest added is not found.
    A link's tiles ask with the same three, so they find what its page found.
    A lookup that fails, as on a busy database, raises: it does not say who
    reads a collection, and a map asks no more for a tile it was refused."""

    account_id: Optional[int]
    through: Optional[str] = None
    guest: Optional[str] = None

    @classmethod
    def owner_of(cls, dataflow_id: str, guest: Optional[str] = None) -> "Reader":
        """The owner of the dataflow *dataflow_id*, reading through it, for
        the hosted guest *guest* names, if any."""
        from utk_curio.backend.app.projects.models import Project

        return cls(db.session.get(Project, dataflow_id).user_id, dataflow_id, guest)

    def files(self, ids: list) -> Files:
        """The collections *ids* as this reader reads them. A photo of map
        tiles that its source has no more is missing. Raises :class:`Refused`
        (503) when the files of one cannot be reached now, as those in a
        folder that is not mounted."""
        from utk_curio.backend.app.execution.node_exec import resolve_dataset_ids

        found: dict = {}
        with visitor_copies.serving_visitor(self.guest or _NO_GUEST):
            user, user_key = self._account()
            try:
                collections = exec_collections.resolve_collections(
                    ids, user_key, user=user, dataflow_id=self.through, found=found, strict=True,
                )
            except DiscoveryError as out_of_reach:  # its words are for people, and name no folder
                raise Refused(503, "unavailable", f"its files cannot be read now ({out_of_reach})") from None
            except OSError:  # its words may name a folder, so they go to the log alone
                logger.warning("Could not reach the files of %s", ", ".join(ids), exc_info=True)
                raise _not_now() from None
            found = {each.id: each for each in found.values() if not photo_tiles.is_gone(each)}
            collections = {dataset_id: collections[dataset_id] for dataset_id in found}
            indexes = resolve_dataset_ids(list(collections), self.through, user)
            stores = {dataset_id: collection.store for dataset_id, collection in found.items()}
        return Files(
            collections=collections, indexes=indexes, stores=stores, opens_as=_opens_as(stores.values(), user_key),
            credit=_credit(found.values()), found=found,
            missing=[dataset_id for dataset_id in ids if dataset_id not in found],
        )

    def found(self, ids) -> dict:
        """Each of the collections *ids* this reader reads now, by id, as the
        Data Catalog finds it: its files are not looked for."""
        with visitor_copies.serving_visitor(self.guest or _NO_GUEST):
            user, user_key = self._account()
            if user is None:
                return {}
            return {
                collection.id: collection for collection in
                exec_collections.found_collections(ids, user_key, user=user, dataflow_id=self.through, strict=True)
            }

    def stores(self, ids) -> dict:
        """The key of the store that holds each of the collections *ids* this
        reader reads now."""
        return {dataset_id: collection.store for dataset_id, collection in self.found(ids).items()}

    def _account(self) -> tuple:
        from utk_curio.backend.app.execution.node_exec import exec_user_key
        from utk_curio.backend.app.users.repositories import user_by_id

        user = user_by_id(self.account_id) if self.account_id is not None else None
        return user, exec_user_key(user)


def _opens_as(stores, reader_key: Optional[str]) -> Optional[dict]:
    """The accounts that open the files of the collections the stores
    *stores* hold, from now on and whoever draws them: the accounts whose
    stores they are, another's than the reader's first, which is the owner's
    of the dataflow an editor reads through. None for no store."""
    accounts = [read_account(store) for store in sorted(set(stores), key=lambda key: (key == reader_key, key))]
    return {"account": accounts[0], "owners": accounts[1:]} if accounts else None


def _credit(collections) -> Optional[str]:
    """Whose imagery *collections* are: how the source each was added from
    asks to be credited (its manifest's ``credit``), else the source's name,
    with its publisher when the name does not say who that is. None for
    none."""
    credits = []
    for collection in collections:
        name, publisher = collection.manifest.name, collection.manifest.publisher
        named = name if not publisher or publisher.casefold() in name.casefold() else f"{name}, {publisher}"
        said = collection.manifest.credit or named
        if said not in credits:
            credits.append(said)
    return "; ".join(credits)[:MAX_CREDIT] or None


# ---------------------------------------------------------------------------
# The links, one function a page
# ---------------------------------------------------------------------------

def linked(give: Callable[[Asked], Optional[dict]]):
    """The answer of a route that gives links: what *give* gives for the
    output its request's body names, 200 with ``{urlTemplate, bounds, minZoom,
    maxZoom, tileSize, attribution, expiresIn}``; 202 with ``{"state":
    "preparing"}`` while the sandbox prepares the source, which it goes on
    doing whoever waits; or a refusal, ``{error, message}``. For a photo that
    comes as map tiles, 200 with the same fields but ``expiresIn``, and
    ``fromService`` true: its ``urlTemplate`` is its service's own address
    (``photo_tiles.answer``)."""
    try:
        link = give(Asked.of(request.get_json(silent=True)))
    except Refused as refused:
        return refused.answer()
    if link is None:
        return jsonify({"state": "preparing"}), 202
    return jsonify(link), 200


def on_a_canvas(user, project_id: str, asked: Asked, *, sign_in: Optional[str]) -> Optional[dict]:
    """The link to *asked* on the canvas of the dataflow *project_id*, for
    *user*, signed in as *sign_in*: opened as their canvas reads it
    (``output_reads.output_read``), and the files of a raster collection, or a
    photo that comes as map tiles, as they read them through the dataflow.
    Someone who does not read them gets them as its owner does: every one in a
    result she ran or saved, which is for whoever opens the dataflow, and in
    any other table those the dataflow lists, put there by her, since an
    editor's run and their own may write any id in one. She is told as they
    are of an editor's collection that she does not read
    (:class:`NotTheirs`). A hosted guest's own copy is the guests' account's:
    its tables, and those of the guest's other runs, open what the guest reads
    and nothing as the owner of the dataflow it copies, whose code did not make
    them. None while the source is prepared."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project

    try:
        read = output_reads.output_read(user, project_id, asked.file_name, sign_in=sign_in)
    except NotFoundError:
        raise Refused(404, "not-found", "its dataflow is not there any more") from None
    project = db.session.get(Project, project_id)
    guest = visitor_copies.visitor_of(sign_in) if visitor_copies.copies_for(user) else None
    page = Page.of(project_id, visitor_copies.own_copy_id(user, project, sign_in=sign_in))
    opening = Opening(asked, read.session, read.saved_path, tuple(read.owners), visitor=guest is not None)
    edits = guest is None and access.agents_role(user, project) in access.EDIT_ROLES
    reader = Reader(user.id, project_id if edits else None, guest)
    account = output_reads.reader_account(user, project_id, read)
    owner = services._owner_user_dir_key(project) if project is not None else None
    a_guests = guest is not None and visitor_copies.every_guest_opens(project) and read.made_by in (None, GUEST_KEY)
    owns_it = project is None or project.user_id == user.id or a_guests
    an_editors = not a_guests and read.made_by not in (None, owner)
    try:
        return _an_accounts(opening, reader, page, account=account, whole=not owns_it or an_editors)
    except NotTheirs as named:
        if not read.owners_own and not set(named.ids) <= listed_by_the_owner(
            owner, project_id, spec=dataflow_docs.read(owner, project_id),
        ):
            raise
    # A link on the path of a guest's copy, which is no dataflow of hers, names
    # the guest, so its tiles read her own store alone (:func:`_still_reads`).
    owners = Reader.owner_of(project_id, guest if page.dataflow != project_id else None)
    return _an_accounts(opening, owners, page, account=account, whole=False)


def on_an_unsaved_canvas(user, asked: Asked, *, sign_in: Optional[str]) -> Optional[dict]:
    """The link to *asked* on a canvas that has no dataflow yet, for *user*,
    signed in as *sign_in*: opened as ``/raster`` reads it, and the files of a
    raster collection as the account's own. None while the source is
    prepared."""
    from utk_curio.backend.app.runs import kept

    guest = visitor_copies.visitor_of(sign_in) if visitor_copies.copies_for(user) else None
    opening = Opening(asked, kept.read_session(user.id, asked.file_name, sign_in), visitor=guest is not None)
    return _an_accounts(opening, Reader(user.id, None, guest), Page(), account=read_account_for(user), whole=False)


def on_a_dashboard(project_id: str, asked: Asked, *, token: Optional[str]) -> Optional[dict]:
    """The link to *asked* on the dashboard of *project_id*, for whoever opens
    it, signed in or not: an output of a node a card reads, saved or kept by a
    run of the dashboard, or made for the one page that follows its run with
    *token* (``services.card_output``). For any other, a Python node's raster
    that an output a card reads named, as *asked* says
    (``handed_on_rasters.of_a_card``). None while the source is prepared."""
    named = None
    try:
        output = services.card_output(project_id, asked.file_name, token=token)
    except NotFoundError:
        named, output = _handed_on(project_id, asked, token=token)
    page = Page.of(project_id, visitor_copies.dashboard_copy_id(project_id))
    return _a_cards(output, asked, page, visitor=True, named=named)


def _handed_on(project_id: str, asked: Asked, *, token: Optional[str]) -> tuple:
    """The output *asked* says named its raster, and the raster's own, as
    ``handed_on_rasters.of_a_card`` finds them. Raises :class:`Refused` when
    *asked* says none, or with the reason the raster is not given."""
    if asked.named_by is None:
        raise _no_card()
    try:
        return handed_on_rasters.of_a_card(project_id, asked.named_by, asked.file_name, asked.part, token=token)
    except handed_on_rasters.NotHandedOn as why:
        raise Refused(why.status, why.code, str(why)) from None


def _an_accounts(
    opening: Opening, reader: Reader, page: Page, *, account: Optional[str], whole: bool,
) -> Optional[dict]:
    """The link to *opening* on *page* for the account *account*, the files of
    a raster collection read as *reader* reads them. With *whole*, one
    collection the reader does not read refuses them all, before a file of any
    is opened (:class:`NotTheirs`); else the sandbox says which is missing, as
    a node that loads it does. A raster that reads other files than its own
    may read those of the dataflow's owner for an editor (*opening*'s
    ``owners``): its link names the editor's account, and draws while they
    edit the dataflow. For someone who does not, only a result of the dataflow
    reads another's files (``output_reads.output_read``), and its link names
    nobody."""
    said = _opened(opening, account=account)
    if said["state"] != "collections":
        as_an_editor = bool(opening.owners) and not said.get("oneFile") and reader.through is not None
        return _link(said, page, visitor=opening.visitor, reader=reader if as_an_editor else None)
    files = reader.files(said["collections"])
    if whole and files.missing:
        raise NotTheirs(files.missing)
    photo = _photo(said["collections"], files.found)
    if photo is not None:
        return photo
    said = _opened(opening, account=account, files=files)
    return _link(said, page, visitor=opening.visitor, reader=reader, files=files)


def _a_cards(
    output: "services.CardOutput", asked: Asked, page: Page, *, visitor: bool,
    named: Optional["services.CardOutput"] = None,
) -> Optional[dict]:
    """The link to *asked*, the output *output* a card reads, on *page*: read
    as the dashboard reads it, a kept one in the session that made it, for the
    account whose run made it, and a saved one from its file, under a session
    of its own (``output_reads.card_read``). The files of a raster
    collection, or a photo that comes as map tiles, are read as the dataflow's
    owner reads them, since the card shows them to everyone: an editor's table
    that names one she does not read is refused (:class:`NotTheirs`). A table
    made for one page alone holds what that page sent, and may name any
    collection of the owner's, so it opens none. When *output* is a raster
    handed on, *named* is the output that names it, which the card reads
    (:func:`_handed_on`): a table of files there opens none either, and the
    tiles need that *output*'s node still feeds *named*'s."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.users.dependencies import get_current_user

    entry, project_id = output.entry, output.project_id
    account = output_reads.card_reader(output)
    read = output_reads.card_read(output)
    opening = Opening(asked, read.session, read.saved_path, tuple(read.owners), visitor=visitor)
    said = _opened(opening, account=account)
    reader = files = None
    if said["state"] == "collections":
        if named is not None:
            raise _no_card()
        if output.private:
            raise Refused(404, "not-found", "a table made on this page draws no files; one made by a node does")
        guest = visitor_copies.visitor_of() if visitor_copies.copies_for(get_current_user()) else None
        reader = Reader(output.owner_id, project_id if db.session.get(Project, project_id) is not None else None, guest)
        files = reader.files(said["collections"])
        if files.missing and entry is not None and kept.editors_key(entry.made_by, entry.private_to):
            raise NotTheirs(files.missing)
        photo = _photo(said["collections"], files.found)
        if photo is not None:
            return photo
        said = _opened(opening, account=account, files=files)
    node, maker = (output.node_id, None) if named is None else (named.node_id, output.node_id)
    return _link(said, page, visitor=visitor, node=node, maker=maker, reader=reader, files=files)


def _photo(ids: list, found: dict) -> Optional[dict]:
    """What the page gets for a table that names the collections *ids*, those
    of them read being *found*, when one is a photo that comes as map tiles
    (``photo_tiles.answer``); None when none is. Raises :class:`Refused` for a
    photo named beside anything else."""
    try:
        return photo_tiles.answer(ids, found, credit=_credit(found.values()))
    except photo_tiles.OneAtATime as several:
        raise Refused(422, "one-at-a-time", str(several)) from None


def _opened(opening: Opening, *, account: Optional[str], files: Optional[Files] = None) -> dict:
    """What the sandbox answers for *opening*, read for *account*
    (``POST /map-tiles/open``): ``{"state": "ready"}`` with the source's key,
    its bounds, its zooms and whether it is a raster of one file alone
    (``oneFile``); ``{"state": "preparing"}``; or, with no *files*,
    ``{"state": "collections"}`` with the ids a table of raster files names,
    none of whose files it opened. Raises :class:`Refused` with the sandbox's
    status, code and words when it refuses."""
    from utk_curio.backend.app.api.routes import SANDBOX_RASTER_TIMEOUT

    try:
        response = sandbox_request(
            "post", "/map-tiles/open", label="/map-tiles/open", timeout=SANDBOX_RASTER_TIMEOUT,
            params={"sessionId": opening.session}, account=account, owners=opening.owners,
            json={
                "fileName": opening.asked.file_name,
                "part": opening.asked.part,
                "savedPath": opening.saved_path,
                "collections": files.collections if files is not None else None,
                "indexes": files.indexes if files is not None else None,
                "opensAs": files.opens_as if files is not None else None,
                "visitor": opening.visitor,
                "address": _address(),
            },
        )
    except SandboxTransportError:
        raise _not_now() from None
    try:
        said = response.json()
    except ValueError:
        said = None
    finally:
        response.close()
    said = said if isinstance(said, dict) else {}
    states = ("ready", "preparing") if files is not None else ("ready", "preparing", "collections")
    if response.ok and said.get("state") in states:
        return said
    if not response.ok and isinstance(said.get("error"), str) and isinstance(said.get("message"), str):
        raise Refused(response.status_code, said["error"], said["message"])
    print(f"[/map-tiles/open] id={opening.asked.file_name} answered status={response.status_code}", flush=True)
    raise _not_now()


def _link(
    said: dict, page: Page, *, visitor: bool, node: Optional[str] = None, maker: Optional[str] = None,
    reader: Optional[Reader] = None, files: Optional[Files] = None,
) -> Optional[dict]:
    """The link on *page* to the source the sandbox opened, as *said* gives it
    (:func:`_opened`), or None while it is prepared. Its tiles need that a card
    reads *node*, when it is a dashboard's, that *maker*, the node of a raster
    *node* hands on, feeds it, that *reader* reads the collections of *files*
    it draws, when there are any, and that a *reader* given with no *files*
    edits the dataflow."""
    if said["state"] == "preparing":
        return None
    grant = Grant(
        key=said["key"], bounds=tuple(said["bounds"]), zooms=(said["minZoom"], said["maxZoom"]), visitor=visitor,
        dataflow=page.dataflow, example=page.example, node=node, maker=maker,
        account_id=reader.account_id if reader is not None else None,
        guest=reader.guest if reader is not None else None,
        collections=tuple((dataset_id, files.stores[dataset_id]) for dataset_id in said["collections"])
        if files is not None else (),
    )
    return {
        "urlTemplate": _template(page.dataflow, _signer().dumps(grant.claims())),
        "bounds": said["degrees"],
        "minZoom": said["minZoom"],
        "maxZoom": said["maxZoom"],
        "tileSize": said["tileSize"],
        "attribution": files.credit if files is not None else said.get("credit"),
        "expiresIn": LINK_TTL_SECONDS,
    }


def _template(dataflow: Optional[str], token: str) -> str:
    """The URL of a tile, from the root, on the path of *dataflow*, or of
    none: ``{z}/{x}/{y}`` stand where a map writes the tile's place, which
    ``url_for`` would escape."""
    if dataflow is None:
        first = url_for("api.map_tile", z=0, x=0, y=0)
    else:
        first = url_for("projects_api.map_tile", project_id=dataflow, z=0, x=0, y=0)
    return f"{first.removesuffix('0/0/0')}{{z}}/{{x}}/{{y}}?t={token}"


# ---------------------------------------------------------------------------
# The token
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Grant:
    """What a link's token says. The source: its *key*, by which the sandbox
    finds it, its *bounds* in EPSG:3857 and its *zooms*, the first and the
    last. Whether it is for a *visitor*, a dashboard's page or a hosted guest.
    The path it opens, *dataflow*'s, or, with None, the one that names no
    dataflow, and *example* (:class:`Page`). And the ids each tile's check
    needs (:func:`_still_reads`): *node*, for a dashboard, which a card of it
    reads, and *maker*, for a raster *node* hands on, the node that made it,
    which feeds *node*; for the files of raster collections, *account_id* and
    *guest*, whose they are read as (:class:`Reader`), and *collections*,
    ``(id, store)`` pairs, each with the key of the store that held it; and
    for a raster that may read the owner's files for an editor, that editor's
    *account_id* alone. Whoever holds a link can read what its token says, so
    it never says a sign-in, a read session or an output's name."""

    key: str
    bounds: tuple
    zooms: tuple
    visitor: bool = False
    dataflow: Optional[str] = None
    example: Optional[str] = None
    node: Optional[str] = None
    maker: Optional[str] = None
    account_id: Optional[int] = None
    guest: Optional[str] = None
    collections: tuple = ()

    def claims(self) -> dict:
        """The grant as its token holds it; what it does not say is left out."""
        said = {
            "k": self.key, "b": list(self.bounds), "z": list(self.zooms), "v": 1 if self.visitor else None,
            "d": self.dataflow, "e": self.example, "n": self.node, "m": self.maker,
            "u": self.account_id, "g": self.guest, "c": dict(self.collections) or None,
        }
        return {name: value for name, value in said.items() if value is not None}

    @classmethod
    def of(cls, claims: dict) -> "Grant":
        """The grant *claims* hold. Raises ``KeyError``, ``TypeError`` or
        ``ValueError`` for claims of another shape."""
        west, south, east, north = claims["b"]
        first, last = claims["z"]
        return cls(
            key=claims["k"], bounds=(west, south, east, north), zooms=(first, last), visitor=bool(claims.get("v")),
            dataflow=claims.get("d"), example=claims.get("e"), node=claims.get("n"), maker=claims.get("m"),
            account_id=claims.get("u"), guest=claims.get("g"),
            collections=tuple(dict(claims.get("c") or {}).items()),
        )

    @property
    def access(self) -> tuple:
        """What :func:`_still_reads` asks about: two links that agree on it
        have one check."""
        return self.dataflow, self.example, self.node, self.maker, self.account_id, self.guest, self.collections

    def shows(self, z: int, x: int, y: int) -> bool:
        """Whether the source has anything on the tile *z*/*x*/*y*."""
        first, last = self.zooms
        return grid.on_the_grid(z, x, y) and first <= z <= last and grid.meets(self.bounds, z, x, y)


def _signer():
    return signed_links.serializer(_LINK_SALT)


def _granted(token: Optional[str], dataflow: Optional[str]) -> tuple:
    """``(grant, seconds left)`` of the token *token* on the path of
    *dataflow*, or of none. Raises :class:`Refused` for one that is not ours,
    is past its time, or names another path."""
    from itsdangerous import BadData

    try:
        claims, signed_at = _signer().loads(token or "", max_age=LINK_TTL_SECONDS, return_timestamp=True)
        grant = Grant.of(claims)
    except (BadData, KeyError, TypeError, ValueError):
        raise _not_a_link() from None
    if grant.dataflow != dataflow:
        raise _not_a_link()
    return grant, max(0, int(LINK_TTL_SECONDS - (time.time() - signed_at.timestamp())))


# ---------------------------------------------------------------------------
# Who may still read what a link draws
# ---------------------------------------------------------------------------

def _still_reads(grant: Grant) -> bool:
    """Whether whoever *grant*'s link was made for may read what it draws now:
    the dataflow it names, or the hosted guest's copy, is still there; for a
    dashboard, a card still reads the node, and the node that made a raster
    handed on still feeds it; for the files of raster collections, the account
    they are read as still reads each collection, from the store it was opened
    from; and for a raster that may read the owner's files for an editor, that
    account still edits the dataflow. A lookup that fails raises, and refuses
    nobody."""
    there = grant.dataflow
    if grant.example is not None and not visitor_copies.is_copy(there):
        there = grant.example
    if there is not None and not _is_there(there):
        return False
    if grant.node is not None and (there is None or not _a_card_reads(grant.node, there, grant.maker)):
        return False
    if grant.collections:
        opened_from = dict(grant.collections)
        reader = Reader(grant.account_id, None if grant.guest is not None else grant.dataflow, grant.guest)
        return reader.stores(list(opened_from)) == opened_from
    return grant.account_id is None or _edits(grant.account_id, grant.dataflow)


def _is_there(dataflow_id: str) -> bool:
    """Whether *dataflow_id* names a dataflow, a hosted guest's copy of one or
    a hosted guest's new one, that is there now."""
    from utk_curio.backend.app.projects.models import Project

    return db.session.get(Project, dataflow_id) is not None or visitor_copies.is_copy(dataflow_id)


def _edits(account_id: int, dataflow_id: str) -> bool:
    """Whether the account *account_id* edits the dataflow *dataflow_id* now
    (``access.agents_role``). One that is gone edits nothing."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.users.repositories import user_by_id

    return access.agents_role(user_by_id(account_id), db.session.get(Project, dataflow_id)) in access.EDIT_ROLES


def _a_card_reads(node_id: str, dataflow_id: str, maker: Optional[str] = None) -> bool:
    """Whether a card pinned to the dashboard of *dataflow_id*, as it is now,
    reads the node *node_id* (``services.card_output``'s rule), and, with
    *maker*, whether that node's rasters reach *node_id*
    (``handed_on_rasters.makers_above``)."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.dashboard_payload import dashboard_source_node_ids
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    project = db.session.get(Project, dataflow_id)
    if project is not None:
        owner = services._owner_user_dir_key(project)
        spec = dataflow_docs.read(owner, dataflow_id)
    else:
        owner, spec = GUEST_KEY, visitor_copies.spec_of(dataflow_id)
    packages = TemplateGrammars.for_account(owner)
    if node_id not in dashboard_source_node_ids(spec or {}, packages):
        return False
    return maker is None or maker in handed_on_rasters.makers_above(spec, node_id, packages)


@dataclass
class _Check:
    """One check of a link: when it *began*, whether it *ended*, and its
    *answer*, None until then and for one that raised."""

    began: float
    ended: threading.Event = field(default_factory=threading.Event)
    answer: Optional[bool] = None


class Checks:
    """What each link's check answered, remembered in this process for
    :data:`CHECKED_FOR_SECONDS` from when it began, for the
    :data:`MAX_REMEMBERED_CHECKS` links checked last. A map asks for many
    tiles at once, so one request checks while the others wait for its
    answer. A check that raises is not remembered: its request fails with its
    error, those that waited for it are told to try again, and the next one
    checks anew."""

    def __init__(self):
        self._lock = threading.Lock()
        self._made: OrderedDict = OrderedDict()

    def answer(self, about: tuple, check: Callable[[], bool]) -> bool:
        """What *check* answers about *about*, or answered less than
        :data:`CHECKED_FOR_SECONDS` ago. Raises what *check* raises, or
        :class:`Refused` (503) for one that another request made."""
        with self._lock:
            made = self._made.get(about)
            by_another = made is not None and _clock() - made.began < CHECKED_FOR_SECONDS
            if not by_another:
                made = self._made[about] = _Check(_clock())
                self._made.move_to_end(about)
                while len(self._made) > MAX_REMEMBERED_CHECKS:
                    self._made.popitem(last=False)
        if by_another:
            made.ended.wait()
            if made.answer is None:
                raise _not_now()
            return made.answer
        try:
            made.answer = bool(check())
            return made.answer
        finally:
            if made.answer is None:
                self._forget(about, made)
            made.ended.set()

    def _forget(self, about: tuple, made: _Check) -> None:
        with self._lock:
            if self._made.get(about) is made:
                del self._made[about]


def _clock() -> float:
    """The time the checks are remembered by and the requests counted by."""
    return time.monotonic()


_CHECKS = Checks()


# ---------------------------------------------------------------------------
# The tiles
# ---------------------------------------------------------------------------

def tile(dataflow: Optional[str], z: str, x: str, y: str):
    """The answer of a tile's route, on the path of *dataflow* or of none, to
    the token in the request's ``t``: the tile, which the browser alone keeps
    for the rest of the link's life, or ``{error, message}``, which nothing
    keeps, not even an answer of the app's own error handlers. Each answer has
    its CORS header from the app, as every answer of the backend has."""
    after_this_request(_not_kept_unless_drawn)
    try:
        return _tile(dataflow, z, x, y)
    except Refused as refused:
        return refused.answer()


def _not_kept_unless_drawn(response: Response) -> Response:
    if response.status_code != 200:
        response.headers["Cache-Control"] = "no-store"
    return response


def _tile(dataflow: Optional[str], z: str, x: str, y: str) -> Response:
    if not _BUDGET.allow(request.remote_addr or "unknown", _clock()):
        raise Refused(429, "too-many-requests", "too many of its map tiles were asked for in a minute")
    grant, left = _granted(request.args.get("t"), dataflow)
    if not _CHECKS.answer(grant.access, lambda: _still_reads(grant)):
        raise _not_a_link()
    place = [int(number) for number in (z, x, y) if number.isascii() and number.isdigit() and len(number) < 10]
    if len(place) != 3:
        raise Refused(400, "bad-request", "a map tile is named by three whole numbers, z/x/y")
    if grant.shows(*place):
        drawn = _drawn(grant, *place)
    else:
        drawn = Response(grid.EMPTY_TILE, mimetype=grid.TILE_TYPE)
    if drawn.status_code == 200:
        drawn.headers["Cache-Control"] = f"private, max-age={left}"
    return drawn


def _drawn(grant: Grant, z: int, x: int, y: int) -> Response:
    """The sandbox's answer for the tile *z*/*x*/*y* of *grant*'s source, as
    it comes: the picture, or its refusal's status, code and words."""
    from utk_curio.backend.app.api.routes import _relay_sandbox_reply

    # The wait for the sandbox holds no database connection.
    db.session.rollback()
    headers = {grid.KEY_HEADER: grant.key, grid.ADDRESS_HEADER: _address()}
    if grant.visitor:
        headers[grid.VISITOR_HEADER] = "1"
    t0 = time.perf_counter()
    try:
        response = sandbox_request(
            "get", "/map-tiles/tile", label="/map-tiles/tile", timeout=SANDBOX_TILE_TIMEOUT, stream=True,
            params={"z": z, "x": x, "y": y}, headers=headers,
        )
    except SandboxTransportError:
        raise _not_now() from None
    return _relay_sandbox_reply(response, label="/map-tiles/tile", file_name=f"{z}/{x}/{y}", t0=t0)


def _address() -> str:
    """The address that asks, as the sandbox counts its reads and builds: a
    digest under this deployment's link key, so nothing the sandbox writes
    names an address."""
    asking = f"map-tiles\n{request.remote_addr or 'unknown'}".encode("utf-8")
    return hmac.new(signed_links.link_secret(), asking, hashlib.sha256).hexdigest()

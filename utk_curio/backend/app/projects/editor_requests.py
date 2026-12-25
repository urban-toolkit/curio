"""What an invited editor asks the owner of a dataflow to add to it, kept for her review.

An editor the owner of a dataflow invited (``access.py``) changes the dataflow
as she does, but an item of his own store is not in hers: her runs cannot read
it, and only her own changes put an item of hers in the lists her editors'
runs read (``collaboration/owner_uses.py``). So when he brings an item of his
own to her dataflow, or an item of a shared catalog her dataflow does not use,
he asks her instead: a request in her install review, the review an install an
agent asks for waits in, shown on the same card
(``src/contracts/agentInstalls.json``). Each kind of item has its module, which
says what is asked and what her Apply does (:data:`KINDS`):

* ``datasets``: a dataset, a layer group or a collection of his Data Catalog,
  or a dataset of the shared one (``datasets/application/editor_requests.py``);
* ``packages``: a node package or a model package of his store, or one of the
  shared catalog (``packages/application/editor_requests.py``).

* :func:`ask` keeps the request beside the dataflow's spec
  (:data:`REQUESTS_FILE`), which the doc does not carry and no tab writes. It
  writes nothing in the owner's store and nothing in the dataflow. One
  request stands for an item, whoever asked: a later ask names its node on
  it. A build of the owner's own that reads a dataset of hers the dataflow
  does not list, while the dataflow has editors, asks her the same way
  (*her_build*), so nothing of hers joins the dataflow without her Apply.
* :func:`pending` lists the requests: all of them for the owner, and for an
  editor every one but what a build of hers asked her for, which names a
  dataset of her own store, unless he asked for it too.
* :func:`apply`, the owner's alone, does what the kind's Apply does, as her
  change, then tells what registered for it (:func:`when_applied`): the
  agents end the wait of a node whose source is the item (an editor's pick on
  a Dataset Finder's card). A request whose asker no longer edits the
  dataflow goes, with the reason. One the kind cannot apply stays in her
  review, with the reason; one whose item the kind added though the
  dataflow's updated date could not be written now goes as one applied, in
  words that say so.
* :func:`dismiss`, the owner's alone, drops the request, and tells what
  registered for it (:func:`when_dismissed`): the agents end the wait of a
  node whose source was the item, saying she declined it.
* :func:`settle_listed`: when an add of her own (Add to project, Add to all
  projects, her Apply of an agent's install card, her build's add of a
  dataset Curio ships) lists an item a request asks for, the request leaves
  her review, and what an Apply tells is told.
* :func:`drop_her_builds`: once the owner takes off the last editor, what
  her builds asked her for leaves her review, and what registered for it is
  told (:func:`when_withdrawn`).
* A request keeps every editor who asked for it (``askers``), and stands
  while any of them edits, or the owner asked for it too
  (:func:`_still_editing`).

Each change is told to the dataflow's room (:data:`CHANGED_EVENT`), so every
tab reads the requests again.
"""

from __future__ import annotations

import importlib
import json
import logging
import os
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: The requests of a dataflow, of every kind, beside its spec.
REQUESTS_FILE = "dataset-requests.json"
#: What the dataflow's room is told after a request is made, applied or dismissed.
CHANGED_EVENT = "editor_requests_changed"
#: Why a request ended that her Apply refused because it stood no more
#: (:func:`_still_editing`): the editors who asked for it left the dataflow,
#: or the store it copies from is no longer its asker's. What
#: :func:`when_dismissed`'s hooks are told it ended by (``ended``), with the
#: names of those editors (``endedFor``), in place of her Dismiss.
ASKER_LEFT = "asker-left"
STORE_MOVED = "store-moved"
#: The status of an error that says what it refused cannot be done now, and
#: may be done later, as the Data Catalog's routes answer it: a copy whose
#: read of the rows cannot be made now, whose sandbox could not be asked, or
#: that found no room or met an input or output error
#: (``carry.FilesNotCopied``), an add whose dataflow's list could not be
#: written now (``mutations._written_now``), and one whose dataflow lists the
#: dataset but whose updated date could not be (``ListedNotDated``). An Apply
#: the kind refuses with such an error answers it too, and so does one whose
#: item the kind added all the same (:func:`apply`).
NOT_NOW = 503

#: Each kind of request, by the name its routes give it, and the module that
#: says what is asked and what the owner's Apply does.
KINDS = {
    "datasets": "utk_curio.backend.app.datasets.application.editor_requests",
    "packages": "utk_curio.backend.app.packages.application.editor_requests",
}

_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


class RequestError(Exception):
    """A request refused, with what the caller is told and its status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _lock(project_id: str) -> threading.Lock:
    """The lock of one dataflow's requests: a read, a change and its write."""
    with _guard:
        return _locks.setdefault(project_id, threading.Lock())


def kind_of(name: str):
    """The module of the kind of request *name*; a 404 for any other name."""
    module = KINDS.get(name)
    if module is None:
        raise RequestError(f"no requests of {name!r}", 404)
    return importlib.import_module(module)


# ---------------------------------------------------------------------------
# Who asks, and of whom
# ---------------------------------------------------------------------------

class Dataflow:
    """The dataflow a request names, its owner's store and the asker's role.
    Anyone but its owner and an editor she invited is refused, in the words
    of the kind (*items*). A hosted guest works on a copy of its own of a
    dataflow every guest opens (``visitor_copies.py``), which nobody else
    edits: it reads that dataflow's requests as an owner nobody asks."""

    def __init__(self, user, project_id: str, items: str):
        from utk_curio.backend.app.projects import access, visitor_copies
        from utk_curio.backend.app.projects.models import Project
        from utk_curio.backend.app.projects.repositories import NotFoundError
        from utk_curio.backend.app.projects.services import _owner_user_dir_key, _user_dir_key
        from utk_curio.backend.extensions import db

        if user is None:
            raise RequestError("Authorization required", 401)
        project = db.session.get(Project, project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found")
        its_own = visitor_copies.copies_for(user) and visitor_copies.every_guest_opens(project)
        self.role = access.OWNER if its_own else access.agents_role(user, project)
        if self.role not in access.EDIT_ROLES:
            raise RequestError(
                f"Only the owner and the editors the owner invited add {items} to this dataflow.", 403,
            )
        self.user = user
        self.project = project
        self.project_id = project.id
        self.asker_key = _user_dir_key(user)
        self.owner_key = self.asker_key if its_own else _owner_user_dir_key(project)
        owner = project.owner
        self.owner_name = (owner.name or owner.username) if owner is not None else "the owner"

    @property
    def owner(self) -> bool:
        from utk_curio.backend.app.projects import access

        return self.role == access.OWNER


def _owners_alone(flow: Dataflow) -> None:
    """Refuse an editor's Apply or Dismiss: a request waits for the owner's
    review, as an install an agent asks for does."""
    if flow.owner:
        return
    from utk_curio.backend.app.projects.access import owners_review

    raise RequestError(owners_review(flow.owner_name), 403)


# ---------------------------------------------------------------------------
# The requests file
# ---------------------------------------------------------------------------

def _path(owner_key: str, project_id: str) -> Path:
    from utk_curio.backend.app.projects import storage

    return storage.project_dir(str(owner_key), project_id) / REQUESTS_FILE


def _read(owner_key: str, project_id: str) -> list[dict[str, Any]]:
    path = _path(owner_key, project_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        logger.warning("%s does not read; the dataflow holds no request", path, exc_info=True)
        return []
    held = data.get("requests") if isinstance(data, dict) else None
    return [entry for entry in held if isinstance(entry, dict)] if isinstance(held, list) else []


def _write(owner_key: str, project_id: str, requests: list[dict[str, Any]]) -> None:
    """Write *requests* whole, so a reader never sees half of them; with none
    left, the file goes."""
    path = _path(owner_key, project_id)
    if not path.parent.is_dir():
        return
    if not requests:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps({"requests": requests}, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _kind_name(request: dict[str, Any]) -> str:
    """The kind a held request is of: a request kept before there were kinds
    is a dataset's."""
    kind = request.get("kind")
    return kind if kind in KINDS else "datasets"


def _shown(request: dict[str, Any]) -> dict[str, Any]:
    """A request as the routes answer it: all but the store it copies from."""
    return {key: value for key, value in request.items() if key != "store"}


def _tell_the_room(project_id: str, kind: str) -> None:
    """Tell the dataflow's tabs its requests changed, so each reads them again."""
    from utk_curio.backend import extensions
    from utk_curio.backend.app.collaboration import room_state
    from utk_curio.backend.config import COLLAB_NAMESPACE

    sio = extensions.socketio
    if sio is None:
        return
    try:
        sio.emit(CHANGED_EVENT, {"dataflowId": project_id, "kind": kind}, to=room_state.room_for(project_id),
                 namespace=COLLAB_NAMESPACE)
    except Exception:  # noqa: BLE001 - a request stands whether or not the room heard of it
        logger.exception("the room of dataflow %s could not be told its requests changed", project_id)


# ---------------------------------------------------------------------------
# Ask, read, apply, dismiss
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Asked:
    """What a kind says an editor's ask is for: the item, by its id (*item*),
    and the request's own fields (*fields*), or *reason*, why nothing needs
    asking."""

    item: str = ""
    fields: dict | None = None
    reason: str | None = None


def _checked(user, project_id: str, kind_name: str, item: object, *, add: bool, owners_own: bool,
             her_build: bool = False):
    """The kind, the dataflow and what the kind says an ask of *item* is for
    (:func:`ask`), or the refusal the ask would answer. The owner asks only
    for a build of her own (*her_build*), which an editor never does."""
    kind = kind_of(kind_name)
    flow = Dataflow(user, project_id, kind.ITEMS)
    if flow.owner and not her_build:
        raise RequestError(kind.OWNERS_OWN, 409)
    if her_build and not flow.owner:
        raise RequestError(f"only a build of the owner's own asks her for {kind.ITEMS} of hers", 400)
    item_id = str(item or "").strip()
    if not item_id:
        raise RequestError(f"{kind.ITEM} is required", 400)
    if not owners_own:
        return kind, flow, kind.asked(flow, item_id, add=add)
    if not getattr(kind, "ASKS_FOR_THE_OWNERS_OWN", False):
        raise RequestError(f"no request asks the owner for {kind.ITEMS} of her own", 400)
    return kind, flow, kind.asked(flow, item_id, add=add, owners_own=True)


def check(user, project_id: str, kind_name: str, item: object, *, add: bool = False,
          owners_own: bool = False, her_build: bool = False) -> None:
    """Refuse an ask :func:`ask` would refuse, asking nothing. A caller that
    asks for several items checks each first, so a refusal of one leaves no
    request of the others in the owner's review."""
    _checked(user, project_id, kind_name, item, add=add, owners_own=owners_own, her_build=her_build)


def asked_for(user, project_id: str, kind_name: str, item: object, *, add: bool = False,
              owners_own: bool = False) -> Asked:
    """What an ask of *item* is for, as :func:`ask` reads it, asking nothing:
    the kind's :class:`Asked`, whose ``reason`` says why nothing needs asking
    (``listed``: the dataflow lists the item), and whose fields say whose the
    item is (a dataset's ``ownersOwn``, ``shared``). Refused as :func:`ask`
    refuses."""
    return _checked(user, project_id, kind_name, item, add=add, owners_own=owners_own)[2]


def ask(user, project_id: str, kind_name: str, item: object, *, node_id: object = None,
        node_name: object = None, add: bool = False, owners_own: bool = False,
        her_build: bool = False, node_held: object = None) -> dict[str, Any]:
    """An editor's request that the owner add *item*, of the kind *kind_name*,
    to her dataflow: dropped on the node *node_id*, or onto the canvas, which
    made that node, or added with Add to project (*add*). The answer says when
    nothing was asked. One request stands for an item the owner has not
    reviewed, whoever asked for it: asking again names the new node too.

    *node_name* is the node's name, which her card shows (``nodeNames``, by
    node id): the loader an editor's pick on a Dataset Finder's card asks the
    dataset for.

    *owners_own* lets the kind name an item of the owner's own store, for a
    kind that has such requests (``ASKS_FOR_THE_OWNERS_OWN``): an editor's
    pick on a Dataset Finder's card of a dataset of hers, which the card
    offered (``agents/application/dataset_selection.py``). The routes never
    pass it, so no ask a person makes by an id names what her store holds.

    *her_build*: the owner's own ask, which only a build of hers makes, while
    the dataflow has editors, for a dataset of hers its loader reads that the
    dataflow does not list (``agents/application/loader_datasets.py``): her
    Apply adds it, and nothing else does for that build.

    *node_held*: a build's ask, what the node held as the dataflow held it
    then, its code's digest and its widgets' datasets, kept by node
    (``nodeHeld``), the latest ask's: a build of the node waits on the
    request while the node holds that.

    Writes the request beside the dataflow's spec and nothing else: not the
    owner's store, not the dataflow."""
    kind, flow, asked = _checked(user, project_id, kind_name, item, add=add, owners_own=owners_own,
                                 her_build=her_build)
    if asked.reason:
        return {"requested": False, "reason": asked.reason}
    node = str(node_id).strip() if isinstance(node_id, str) and node_id.strip() else None
    named = str(node_name).strip() if node and isinstance(node_name, str) and node_name.strip() else None
    held = node_held if node and isinstance(node_held, dict) and node_held else None

    from utk_curio.backend.app.common.record_clock import utc_now
    from utk_curio.backend.app.projects.services import _history_person

    # A request that copies from no one's store (a shared item, or one of
    # hers) stands for every ask of it; one that copies from an editor's
    # store, for his asks alone.
    copies_from = (asked.fields or {}).get("store")
    with _lock(flow.project_id):
        requests = _read(flow.owner_key, flow.project_id)
        mine = next((r for r in requests if r.get("status") == "pending" and _kind_name(r) == kind_name
                     and r.get(kind.ITEM) == asked.item
                     and ((r.get("by") or {}).get("account") == str(user.id)
                          or (r.get("store") is None and copies_from is None))), None)
        if mine is not None:
            anew = bool(node) and node not in mine.setdefault("nodeIds", [])
            changed = anew
            if anew:
                mine["nodeIds"].append(node)
            if flow.owner:
                if not mine.get("herBuild") and not mine.get("ownerAsked"):
                    # Her own ask of what an editor asked for: it stands while
                    # she owns the dataflow, whoever asked first.
                    mine["ownerAsked"] = True
                    changed = True
                if anew and not mine.get("herBuild"):
                    # Her node, which waits on it no more once no editor is
                    # left (:func:`drop_her_builds`).
                    mine.setdefault("ownerNodes", []).append(node)
            elif str(user.id) != (mine.get("by") or {}).get("account") and str(user.id) not in mine.setdefault(
                    "askers", []):
                # Every editor who asks for it is kept: it stands while any of
                # them edits, and what her build asked for he sees too.
                mine["askers"].append(str(user.id))
                changed = True
            if named and (mine.get("nodeNames") or {}).get(node) != named:
                mine.setdefault("nodeNames", {})[node] = named
                changed = True
            if held and (mine.get("nodeHeld") or {}).get(node) != held:
                mine.setdefault("nodeHeld", {})[node] = held
                changed = True
            if changed:
                _write(flow.owner_key, flow.project_id, requests)
            request = mine
        else:
            request = {
                "proposalId": uuid.uuid4().hex,
                "kind": kind_name,
                "tool": kind.TOOL,
                "status": "pending",
                **(asked.fields or {}),
                kind.ITEM: asked.item,
                "by": _history_person(user),
                "nodeIds": [node] if node else [],
                **({"nodeNames": {node: named}} if named else {}),
                **({"nodeHeld": {node: held}} if held else {}),
                **({"herBuild": True} if her_build else {}),
                "requestedAt": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            requests.append(request)
            _write(flow.owner_key, flow.project_id, requests)
    _tell_the_room(flow.project_id, kind_name)
    return {"requested": True, "request": _shown(request)}


def pending(user, project_id: str, kind_name: str, *, everyone: bool = False,
            standing: bool = False) -> list[dict[str, Any]]:
    """The requests of the kind *kind_name* the owner has not reviewed, oldest
    first: all of them for the owner, and for an editor every one but what a
    build of hers asked her for (``herBuild``), which names a dataset of her
    own store by its title, unless he asked for it too (``askers``). Every
    editor's tab reads an editor's request, whose node then waits.
    *everyone*, for the server's own reads of what waits (whether a node's
    source waits for her review), lists them all for an editor too; with
    *standing*, only those that stand (:func:`_still_editing`): a request her
    Apply refuses, its asker gone, holds no build."""
    kind = kind_of(kind_name)
    flow = Dataflow(user, project_id, kind.ITEMS)
    with _lock(flow.project_id):
        requests = _read(flow.owner_key, flow.project_id)
    shown = [r for r in requests if r.get("status") == "pending" and _kind_name(r) == kind_name]
    if not (flow.owner or everyone):
        shown = [r for r in shown if not r.get("herBuild") or str(user.id) in (r.get("askers") or [])]
    if standing:
        shown = [r for r in shown if _still_editing(flow, r)]
    return [_shown(r) for r in shown]


def _held(flow: Dataflow, kind_name: str, request_id: str, *, take: bool) -> dict[str, Any]:
    """The pending request *request_id* of the kind *kind_name*, taken off the
    dataflow's requests when *take*; 404 when there is none. Under the lock."""
    requests = _read(flow.owner_key, flow.project_id)
    request = next((r for r in requests if r.get("proposalId") == request_id), None)
    if request is None or request.get("status") != "pending" or _kind_name(request) != kind_name:
        raise RequestError(f"request {request_id!r} not found", 404)
    if take:
        _write(flow.owner_key, flow.project_id, [r for r in requests if r is not request])
    return request


def review(user, project_id: str, kind_name: str, request_id: str) -> dict[str, Any]:
    """What the owner's review of a request shows before her Apply, as its
    kind reads it (a package's permissions, dependencies and conflicts with
    hers); the owner's alone."""
    kind = kind_of(kind_name)
    flow = Dataflow(user, project_id, kind.ITEMS)
    _owners_alone(flow)
    if not hasattr(kind, "review"):
        raise RequestError(f"a request for {kind.ITEMS} has no review to show", 404)
    with _lock(flow.project_id):
        request = _held(flow, kind_name, request_id, take=False)
    return kind.review(flow, request)


def settle_listed(user, project_id: str, kind_name: str, item: object) -> int:
    """An add of her own listed *item* in her dataflow: her Add to project,
    her Add to all projects, her Apply of an agent's install card, or her
    build's add of a dataset Curio ships, which is not hers. The request of
    the kind *kind_name* for it asks for what the dataflow lists now, so it
    leaves her review, settled, and what an Apply tells is told
    (:func:`when_applied`), as her Apply of it would tell it: the wait of a
    node whose source it is ends. A dataset of her own store no build adds,
    so only her Apply and her own adds settle a request for one. Nothing for
    a change that is not hers. Returns how many requests were settled."""
    from utk_curio.backend.app.projects.repositories import NotFoundError

    kind = kind_of(kind_name)
    try:
        flow = Dataflow(user, project_id, kind.ITEMS)
    except (RequestError, NotFoundError):
        return 0
    item_id = str(item or "").strip()
    if not flow.owner or not item_id:
        return 0
    with _lock(flow.project_id):
        requests = _read(flow.owner_key, flow.project_id)
        settled = [r for r in requests if r.get("status") == "pending" and _kind_name(r) == kind_name
                   and str(r.get(kind.ITEM) or "") == item_id]
        if not settled:
            return 0
        _write(flow.owner_key, flow.project_id, [r for r in requests if all(r is not s for s in settled)])
    _tell_what_was_applied(flow)
    _tell_the_room(flow.project_id, kind_name)
    return len(settled)


def dismiss(user, project_id: str, kind_name: str, request_id: str) -> dict[str, Any]:
    """The owner's Dismiss of a request: it goes, and what registered for it
    is told (:func:`when_dismissed`), so a node whose source waited for it
    waits no longer, saying she declined it."""
    kind = kind_of(kind_name)
    flow = Dataflow(user, project_id, kind.ITEMS)
    _owners_alone(flow)
    with _lock(flow.project_id):
        request = _held(flow, kind_name, request_id, take=True)
    _tell_what_was_dismissed(flow, request)
    _tell_the_room(flow.project_id, kind_name)
    return {"proposalId": request_id, "status": "dismissed"}


def apply(user, project_id: str, kind_name: str, request_id: str) -> dict[str, Any]:
    """The owner's Apply of a request: what its kind's Apply does, as her
    change. The request leaves her review while it is applied, so no second
    Apply runs it again, and the work, a package's install among it, runs
    outside the lock the review's reads take.

    A request whose asker no longer edits the dataflow, or whose store is no
    longer his, goes with a 409 that says why, and what her Dismiss tells is
    told (:func:`when_dismissed`), saying it ended because he left
    (:data:`ASKER_LEFT`): a node whose source waited for it waits no longer,
    as no one can answer it now. One the kind cannot apply
    (``kind.refusal`` names why) comes back to her review with a 409 that says
    why, or a 503 (:data:`NOT_NOW`) where the kind's error says it cannot be
    done now, and what this Apply did stays or goes as the kind's Apply says
    (``packages/application/editor_requests.apply``,
    ``datasets/application/editor_requests.apply``): a dataset's keeps the
    folders it copied whole where only its add to the dataflow failed. One
    whose item the kind added though its Apply raised (``kind.added_anyway``:
    a dataset the dataflow lists whose updated date could not be written now)
    has left her review as an Apply that lands leaves it, and what that tells
    is told; it answers 503 in the kind's words, which say so."""
    kind = kind_of(kind_name)
    flow = Dataflow(user, project_id, kind.ITEMS)
    _owners_alone(flow)
    with _lock(flow.project_id):
        request = _held(flow, kind_name, request_id, take=True)
    name = request.get(kind.NAME) or request.get(kind.ITEM)
    if not _still_editing(flow, request):
        ended, who = _why_it_stands_no_more(flow, request)
        _tell_what_was_dismissed(flow, request, ended=ended, who=who)
        _tell_the_room(flow.project_id, kind_name)
        said = names_said(who)
        if ended == STORE_MOVED:
            raise RequestError(f"{name} could not be added: the Data Catalog {said} asked for it from is no longer "
                               f"{said}'s.", 409)
        raise RequestError(f"{name} could not be added: {said} no longer edit{'s' if len(who) == 1 else ''} "
                           "this dataflow.", 409)
    try:
        outcome = kind.apply(flow, request)
    except Exception as exc:
        if _added_anyway(kind, exc):
            # Its item is in the dataflow: the request has left her review,
            # as an Apply that lands leaves it, and what one tells is told.
            _tell_what_was_applied(flow)
            _tell_the_room(flow.project_id, kind_name)
            raise RequestError(str(exc), NOT_NOW) from exc
        _put_back(flow, request)
        _tell_the_room(flow.project_id, kind_name)
        reason = kind.refusal(exc)
        if reason is None:
            raise
        status = NOT_NOW if getattr(exc, "status", None) == NOT_NOW else 409
        raise RequestError(f"{name} could not be added: {reason}", status) from exc
    _tell_what_was_applied(flow)
    _tell_the_room(flow.project_id, kind_name)
    return {"proposalId": request_id, "status": "applied", **outcome}


#: What is told of an Apply that landed: each called with the dataflow's
#: owner key and its id, after the kind's Apply. The agents register theirs
#: (``agents/application/dataset_selection.py``): a node whose source waited
#: for what the Apply added stops waiting.
_applied_hooks: list = []


def when_applied(hook) -> None:
    """Call *hook* with ``(owner_key, project_id)`` each time the owner's
    Apply of a request lands (:func:`apply`), once however often it is
    registered."""
    if hook not in _applied_hooks:
        _applied_hooks.append(hook)


def _tell_what_was_applied(flow: Dataflow) -> None:
    """Tell :func:`when_applied`'s hooks that an Apply landed on *flow*. A
    hook that fails never fails the Apply, which stands: the next Solve or
    Resume ends the wait it would have ended."""
    for hook in list(_applied_hooks):
        try:
            hook(flow.owner_key, flow.project_id)
        except Exception:  # noqa: BLE001 - the Apply stands whether or not it was told
            logger.exception("what the owner added to dataflow %s could not be told", flow.project_id)


#: What is told of a Dismiss: each called with the dataflow's owner key, its
#: id and the request she dismissed. The agents register theirs
#: (``agents/application/dataset_selection.py``): a node whose source waited
#: for what she declined waits no longer, and says so.
_dismissed_hooks: list = []


def when_dismissed(hook) -> None:
    """Call *hook* with ``(owner_key, project_id, request)`` each time the
    owner dismisses a request (:func:`dismiss`), once however often it is
    registered."""
    if hook not in _dismissed_hooks:
        _dismissed_hooks.append(hook)


def _tell_what_was_dismissed(flow: Dataflow, request: dict[str, Any], *, ended: str | None = None,
                             who: list[str] | None = None) -> None:
    """Tell :func:`when_dismissed`'s hooks of the request dismissed on
    *flow*: by her Dismiss, or why else it *ended* (:data:`ASKER_LEFT`,
    :data:`STORE_MOVED`), for *who*, the names of its askers that reads of.
    A hook that fails never fails the Dismiss, which stands."""
    shown = {**_shown(request), **({"ended": ended, "endedFor": list(who or [])} if ended else {})}
    for hook in list(_dismissed_hooks):
        try:
            hook(flow.owner_key, flow.project_id, dict(shown))
        except Exception:  # noqa: BLE001 - the Dismiss stands whether or not it was told
            logger.exception("what the owner dismissed in dataflow %s could not be told", flow.project_id)


#: What is told of a request of her build's that left her review with no
#: answer of hers (:func:`drop_her_builds`): each called with the dataflow's
#: owner key, its id and the request. The agents register theirs
#: (``agents/application/dataset_selection.py``): a node whose source waited
#: on it waits no longer, its pick a source as it is.
_withdrawn_hooks: list = []


def when_withdrawn(hook) -> None:
    """Call *hook* with ``(owner_key, project_id, request)`` each time a
    request a build of the owner's made leaves her review because no editor
    is left (:func:`drop_her_builds`), or her nodes leave an editor's request
    her own ask joined (the request naming them alone, ``herNodesOnly``),
    once however often it is registered."""
    if hook not in _withdrawn_hooks:
        _withdrawn_hooks.append(hook)


def drop_her_builds(user, project_id: str) -> int:
    """The owner took the last editor off her dataflow: what her builds asked
    her for (``herBuild``) needs her review no more, since no one but her
    reads its runs and her runs read her store, as on main. Each such request
    leaves her review, her own ask that joined an editor's request leaves
    that request (:func:`_without_her_ask`), and what registered for each is
    told (:func:`when_withdrawn`). Nothing while an editor is left, nor for
    anyone but the owner. Returns how many requests left."""
    from utk_curio.backend.app.projects import repositories as projects_repo
    from utk_curio.backend.app.projects.repositories import NotFoundError

    kind = kind_of("datasets")
    try:
        flow = Dataflow(user, project_id, kind.ITEMS)
    except (RequestError, NotFoundError):
        return 0
    if not flow.owner or projects_repo.editors_of(flow.project_id):
        return 0
    with _lock(flow.project_id):
        requests = _read(flow.owner_key, flow.project_id)
        dropped = [r for r in requests if r.get("status") == "pending" and r.get("herBuild")]
        joined = [r for r in requests if r.get("status") == "pending" and not r.get("herBuild") and r.get("ownerAsked")]
        if not dropped and not joined:
            return 0
        told = [_shown(request) for request in dropped] + [_without_her_ask(request) for request in joined]
        _write(flow.owner_key, flow.project_id, [r for r in requests if all(r is not d for d in dropped)])
    for request in told:
        for hook in list(_withdrawn_hooks):
            try:
                hook(flow.owner_key, flow.project_id, request)
            except Exception:  # noqa: BLE001 - the request is gone whether or not it was told
                logger.exception("what left the review of dataflow %s could not be told", flow.project_id)
    _tell_the_room(flow.project_id, "datasets")
    return len(dropped)


def _without_her_ask(request: dict[str, Any]) -> dict[str, Any]:
    """*request*, an editor's that the owner's own ask joined (``ownerAsked``),
    once no editor is left: her nodes (``ownerNodes``) leave it, and it stands
    for the editor's ask alone, as on main. Returns what of it was hers, for
    :func:`when_withdrawn`: the request naming her nodes alone
    (``herNodesOnly``), whose waits on it end."""
    hers = [node for node in request.pop("ownerNodes", None) or [] if isinstance(node, str)]
    request.pop("ownerAsked", None)
    request["nodeIds"] = [node for node in request.get("nodeIds") or [] if node not in hers]
    for by_node in (request.get("nodeNames"), request.get("nodeHeld")):
        if isinstance(by_node, dict):
            for node in hers:
                by_node.pop(node, None)
    return {**_shown(request), "nodeIds": hers, "herNodesOnly": True}


def _put_back(flow: Dataflow, request: dict[str, Any]) -> None:
    """Return *request* to the dataflow's requests, where it waited."""
    with _lock(flow.project_id):
        requests = _read(flow.owner_key, flow.project_id)
        if not any(r.get("proposalId") == request.get("proposalId") for r in requests):
            requests.append(request)
            requests.sort(key=lambda r: str(r.get("requestedAt") or ""))
            _write(flow.owner_key, flow.project_id, requests)


def _added_anyway(kind, exc: Exception) -> bool:
    """Whether the kind *kind*'s Apply that raised *exc* added its item all
    the same (its ``added_anyway``; a kind with none never does)."""
    added_anyway = getattr(kind, "added_anyway", None)
    return bool(added_anyway is not None and added_anyway(exc))


def _still_editing(flow: Dataflow, request: dict[str, Any]) -> bool:
    """Whether the request stands: the owner asked for it herself, a build of
    hers (``herBuild``) or her ask of what an editor asked for
    (``ownerAsked``); or an account that asked for it, the first (``by``) or
    another (``askers``), is still an editor the owner invited, and the store
    the request copies from is that account's."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.extensions import db

    if request.get("herBuild") or request.get("ownerAsked"):
        return True
    store = request.get("store")
    for account in [(request.get("by") or {}).get("account"), *(request.get("askers") or [])]:
        try:
            asker = db.session.get(User, int(account))
        except (TypeError, ValueError):
            continue
        if asker is not None and access.agents_role(asker, flow.project) == access.EDITOR and (
                store is None or store == _user_dir_key(asker)):
            return True
    return False


def _why_it_stands_no_more(flow: Dataflow, request: dict[str, Any]) -> tuple[str, list[str]]:
    """Why *request*, which stands no more (:func:`_still_editing`), does not,
    and for whom, each by the name their account has now: :data:`STORE_MOVED`
    for an asker who still edits the dataflow, whose store is then no longer
    the one the request copies from (only its first asker asks for one that
    copies from an editor's store, :func:`ask`); else :data:`ASKER_LEFT`, for
    every account that asked for it, each of which left the dataflow, one
    whose account is gone named "an editor"."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.extensions import db

    by = request.get("by") or {}
    left: list[str] = []
    moved: list[str] = []
    for account in dict.fromkeys([by.get("account"), *(request.get("askers") or [])]):
        try:
            asker = db.session.get(User, int(account))
        except (TypeError, ValueError):
            asker = None
        if asker is not None and access.agents_role(asker, flow.project) == access.EDITOR:
            moved.append(str(asker.name or asker.username))
        elif asker is not None:
            left.append(str(asker.name or asker.username))
        else:
            left.append(str(by.get("name") or "") if account == by.get("account") and by.get("name") else "an editor")
    return (STORE_MOVED, moved) if moved else (ASKER_LEFT, left or ["an editor"])


def names_said(names: list[str]) -> str:
    """*names* as a sentence says them: "Bob", "Bob and Carol", "Bob, Carol
    and Dan"; "an editor" for none."""
    names = [name for name in names if name] or ["an editor"]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"

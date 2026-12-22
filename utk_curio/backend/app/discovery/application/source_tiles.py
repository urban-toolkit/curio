"""The map tiles of a photo its service gives as tiles, for whoever needs them:
a node's run, which loads many (:func:`begin`, :func:`ask`, :func:`end`), and a
page, which shows the picture of one (:func:`picture`).

Any process of the backend makes these calls. Only the home process asks the
services and writes the store, so that all of this Curio's asking is one queue
(``tile_home.py``): a call goes to it here when this process is home, else as a
POST to ``/internal/source-tiles/<call>`` on 127.0.0.1, signed with the start's
secret, as a dataflow's owner is called (``collaboration/owner_calls.py``). The
route lies outside ``/api``, which is all the site's proxy sends the backend.

A call names a photo by its source and resource (:class:`PhotoId`) and tiles by
their ids, never an address: home reads the source's manifest, and refuses a
tile that is not on the photo or at a zoom it is not offered at. Its answers
(``tile_answers.py``) hold codes, numbers and the service's own words, and no
sentence. What cannot be asked raises a :class:`DiscoveryError` with its status,
and a home process that cannot be reached
:class:`~utk_curio.backend.app.collaboration.owner_calls.OwnerCallFailed`.
"""

from __future__ import annotations

import logging
import threading
from functools import partial
from typing import Iterable, NamedTuple

from flask import Blueprint, jsonify, request

from utk_curio.backend.app.collaboration import owner_calls
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.common.egress_policy import url_host
from utk_curio.backend.app.discovery import providers
from utk_curio.backend.app.discovery.application import tile_home
from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
from utk_curio.backend.app.discovery.application.tile_answers import Begun, Came, Shown
from utk_curio.backend.app.discovery.application.tile_rules import Service
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, ResourceNotFound
from utk_curio.backend.app.discovery.domain.request_form import TileSpec, request_digest
from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.backend.app.discovery.infrastructure.transport import build_transport
from utk_curio.common import backend_processes
from utk_curio.common.tile_grid import Tile, tile_of_id

log = logging.getLogger(__name__)

#: Where home answers another process's calls.
PREFIX = "/internal/source-tiles"

#: How long another process waits for home's answer to each call: a little more
#: than home takes for it, so that a home that answers is heard.
ANSWERED_WITHIN_S = {"begin": 30, "ask": tile_home.ASK_S + 5, "end": 10, "picture": tile_home.PICTURE_S + 1}

#: How often the tiles nobody holds are swept, and how long after the start for
#: the first time.
SWEEP_EVERY_S = 60 * 60
FIRST_SWEEP_S = 60

source_tiles_bp = Blueprint("source_tiles", __name__, url_prefix=PREFIX)

#: The queue, which only home's is ever asked.
_home = tile_home.Home()


class PhotoId(NamedTuple):
    """A photo a source gives as map tiles: the *source*'s folder name in the
    Discovery Catalog and the id of its *resource*."""

    source: str
    resource: str


class CallRefused(DiscoveryError):
    """What home answered a call it refused with: its words and its status."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


# -- the calls ----------------------------------------------------------------


def begin(photo: PhotoId, asker: Asker, tiles: Iterable[Tile]) -> Begun:
    """Begin a run about *tiles*, at most as many as the source takes in one.
    The answer says which are here and which the service has no picture for, and
    gives the id to ask for the others with (:func:`ask`), whose number is taken
    from the person's day; or it is refused, for the day or for a pause. A run
    with no tile to ask for has no id, and is never refused."""
    return Begun.from_json(_at_home(
        "begin", source=photo.source, resource=photo.resource, asker=asker.to_json(),
        tiles=[tile.tile_id for tile in dict.fromkeys(tiles)],
    ))


def ask(run: str, tiles: Iterable[Tile] = ()) -> Came:
    """Ask for a few more of a run's new tiles, each once, with at most
    ``tile_rules.WAITING_OF_A_RUN`` of them waiting at a time. The answer comes
    within ``tile_home.ASK_S`` seconds, sooner when a tile does: what came since
    the last one, and whether the run is over and why. A run nobody asks about
    for ``tile_rules.LEFT_BEHIND_S`` seconds ends."""
    return Came.from_json(_at_home("ask", run=run, tiles=[tile.tile_id for tile in tiles]))


def end(run: str) -> None:
    """End a run, over or not: the person's day gets back what was not asked
    for."""
    _at_home("end", run=run)


def picture(photo: PhotoId, asker: Asker, tile: Tile) -> Shown:
    """The picture of one tile, for a page, answered within
    ``tile_home.PICTURE_S`` seconds: the tile is here, the service has no
    picture there, or it is not to be had now, and why. A tile that is here
    takes no call to home."""
    digest = _photo(photo, [tile]).digest
    held = tile_store.held(digest, [tile]).get(tile)
    if held is not None:
        return Shown(digest, held=held)
    return Shown.from_json(_at_home(
        "picture", source=photo.source, resource=photo.resource, asker=asker.to_json(), tile=tile.tile_id,
    ))


def _at_home(call: str, **asked) -> dict:
    """What home answers *call*, wherever it was made."""
    if backend_processes.is_home():
        return _answer(call, asked)
    try:
        answer = owner_calls.post_to_process(
            backend_processes.HOME, f"{PREFIX}/{call}", asked, timeout=ANSWERED_WITHIN_S[call],
        )
    except owner_calls.OwnerCallFailed as exc:
        raise owner_calls.OwnerCallFailed(f"a call to the home process for map tiles {exc}", exc.status) from None
    if answer.get("ok"):
        return answer["result"]
    raise CallRefused(str(answer.get("error") or "home refused the call"), int(answer.get("status") or 500))


# -- what home answers --------------------------------------------------------


def _answer(call: str, asked: dict) -> dict:
    """Home's answer to *call*. :class:`DiscoveryError` for what cannot be
    asked."""
    if call == "ask":
        return _home.ask(asked["run"], [tile_of_id(tile_id) for tile_id in asked["tiles"]]).to_json()
    if call == "end":
        _home.end(asked["run"])
        return {}
    asker = Asker.from_json(asked["asker"])
    named = PhotoId(asked["source"], asked["resource"])
    if call == "picture":
        tile = tile_of_id(asked["tile"])
        return _home.picture(_photo(named, [tile]), asker, tile).to_json()
    tiles = [tile_of_id(tile_id) for tile_id in asked["tiles"]]
    return _home.begin(_photo(named, tiles), asker, tiles).to_json()


def _photo(named: PhotoId, tiles: list[Tile]) -> tile_home.Photo:
    """The photo *named*, as its source's manifest has it now. A source or a
    photo there is none of, more *tiles* than a run may ask for, and a tile that
    is not the photo's are refused."""
    manifest = DiscoveryCatalog().get_manifest(named.source)
    spec, limits = manifest.resource(named.resource), manifest.tile_limits
    if spec is None or spec.request is None or limits is None:
        raise ResourceNotFound(f"{manifest.name} has no photo {named.resource!r} that comes as map tiles")
    if len(tiles) > limits.per_run:
        raise DiscoveryError(f"{len(tiles):,} tiles, more than the {limits.per_run:,} one run may ask for")
    for tile in tiles:
        if not _is_offered(spec.request.tile, tile):
            raise ResourceNotFound(f"{spec.name} has no tile {tile.tile_id}")
    base = manifest.provider.base_url
    service = providers.build_service(manifest, build_transport())
    return tile_home.Photo(
        digest=request_digest(base, spec.request),
        service=Service(url_host(base), limits.at_once, limits.per_minute, limits.per_day),
        name=manifest.name, size=spec.request.tile.size, address=partial(service.tile_address, spec),
    )


def _is_offered(photo: TileSpec, tile: Tile) -> bool:
    """Whether a tile is at a zoom the photo is offered at, and touches it."""
    return photo.min_zoom <= tile.z <= photo.max_zoom and tile.meets(photo.bounds)


@source_tiles_bp.route("/<call>", methods=["POST"])
def answered_here(call: str):
    """A call another backend process of this start makes to home
    (:func:`_at_home`), answered as ``{ok, result}`` or ``{ok, error, status}``."""
    if backend_processes.process_count() <= 1:
        return jsonify({"ok": False, "error": "a start of one backend process takes no call from another"}), 404
    if not owner_calls.signed(request.headers.get(owner_calls.TOKEN_HEADER) or ""):
        return jsonify({"ok": False, "error": "not signed with this start's secret"}), 403
    if call not in ANSWERED_WITHIN_S:
        return jsonify({"ok": False, "error": f"no call {call!r}"}), 404
    if not backend_processes.is_home():
        return jsonify({"ok": False, "error": "only the home process asks for map tiles"}), 421
    try:
        return jsonify({"ok": True, "result": _answer(call, request.get_json(silent=True) or {})})
    except DiscoveryError as exc:
        return jsonify({"ok": False, "error": str(exc), "status": exc.status})
    except (KeyError, TypeError, ValueError) as exc:
        return jsonify({"ok": False, "error": f"a call that cannot be read: {exc!r}"}), 400


# -- the sweep, and a reset ---------------------------------------------------


def sweep() -> int:
    """Remove the least recently used of the tiles nobody holds and no open run
    is about, down to ``curio.py --source-tiles-max-gb``; how many went. Home's,
    which knows the runs."""
    return tile_store.sweep(_home.names)


_sweep_timer: threading.Timer | None = None


def start_sweep() -> None:
    """Sweep every :data:`SWEEP_EVERY_S`, the first time :data:`FIRST_SWEEP_S`
    after the start. Off under ``--testing``, whose tests call :func:`sweep`."""
    from utk_curio.backend.config import _is_testing

    global _sweep_timer
    if _is_testing() or _sweep_timer is not None:
        return

    def _sweep() -> None:
        try:
            sweep()
        except Exception:  # noqa: BLE001 - the next one tries again
            log.exception("could not sweep the map tiles")
        finally:
            _schedule(SWEEP_EVERY_S)

    def _schedule(seconds: float) -> None:
        global _sweep_timer
        _sweep_timer = threading.Timer(seconds, _sweep)
        _sweep_timer.daemon = True
        _sweep_timer.start()

    _schedule(FIRST_SWEEP_S)


def forget() -> None:
    """Forget every run, day, pause and 404, and keep nothing a request that is
    still out brings (``tile_home.Home.forget``): a test rig's reset, and
    tests."""
    _home.forget()


__all__ = [
    "ANSWERED_WITHIN_S", "Begun", "Came", "CallRefused", "PhotoId", "Shown", "ask", "begin", "end", "forget", "picture",
    "source_tiles_bp", "start_sweep", "sweep",
]

"""Where map tile services are asked from: this Curio's one queue, in its home
process.

``tile_rules.py`` says who is served, what may be sent now and when to look
again. Here is what acts on it: a thread that asks the rules what to send
(:meth:`Home._work`), a few that send it (:meth:`Home._send`), and the calls that
wait for what comes of it. The threads start at the first ask and live as long
as the process. ``source_tiles.py`` holds the calls any process makes.

One lock guards the rules. It is held while they are asked, and never while a
request is out, while a tile is looked for or written, or while a caller waits.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass
from http import HTTPStatus
from typing import Callable, Sequence

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.common.egress_policy import EgressRefused
from utk_curio.backend.app.discovery.application.places import USER_AGENT
from utk_curio.backend.app.discovery.application.tile_answers import Begun, Came, Shown
from utk_curio.backend.app.discovery.application.tile_rules import (
    KEPT, LEFT, NONE, NOT_KEPT, REFUSED, UNANSWERED, Answer, Rules, Service, Want, Why, asked_to_wait,
)
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.backend.app.discovery.infrastructure.transport import (
    DiscoveryTransportError, answered, build_transport,
)
from utk_curio.backend.app.discovery.providers.request import MAX_BYTES_A_PIXEL, NoTile, check_tile
from utk_curio.common.tile_grid import Tile, tile_of_file

log = logging.getLogger(__name__)

#: How long one request may take, its redirects and its body included.
REQUEST_S = 15

#: How long a run's call waits for a tile to come.
ASK_S = 5

#: How long a map's call waits for its tile: a map gives up on one after 15 s.
PICTURE_S = 13

#: How long :meth:`Home.forget` waits for a tile that is being written.
WRITTEN_S = 10

#: How long the worker waits after it failed, before it looks again.
WORKS_AGAIN_S = 1


@dataclass(frozen=True)
class Photo:
    """A photo its service gives as map tiles, as its source has it now: the
    *digest* its tiles are kept under, the *service* that is asked for them,
    the source's *name*, a tile's *size* in pixels, and the *address* it is
    asked for at."""

    digest: str
    service: Service
    name: str
    size: int
    address: Callable[[Tile], str]


@dataclass(frozen=True)
class Picture:
    """A tile its service sent: the bytes, and the ending its file gets."""

    data: bytes
    ext: str


def fetch(photo: Photo, tile: Tile) -> Picture | Answer:
    """Ask a photo's service for one tile, in one request, followed on the
    service's own host alone and over within :data:`REQUEST_S`: the picture, or
    what came instead."""
    taken = bytearray()

    def refuse(headers: dict, url: str, *, status: int = HTTPStatus.OK) -> None:
        # A refusal is known by its status, before its page is read.
        if not 200 <= status < 300:
            raise answered(url, status, headers)

    try:
        build_transport().download(
            photo.address(tile), taken.extend, max_bytes=MAX_BYTES_A_PIXEL * photo.size**2,
            headers={"User-Agent": USER_AGENT}, before_body=refuse, deadline_s=REQUEST_S, own_host=True,
        )
        return Picture(bytes(taken), check_tile(bytes(taken), size=photo.size, source=photo.name))
    except DiscoveryTransportError as exc:
        return _instead(exc)
    except EgressRefused as exc:  # its host could not be looked up or reached, or may not be
        return Answer(UNANSWERED, words=str(exc))
    except NoTile as exc:
        return Answer(REFUSED, words=exc.words)
    except DiscoveryError as exc:  # more bytes than a tile takes
        return Answer(REFUSED, words=str(exc))


def _instead(failure: DiscoveryTransportError) -> Answer:
    """What came instead of a picture: the service's status when it answered,
    else no answer."""
    status = failure.portal_status
    if status == HTTPStatus.NOT_FOUND:
        return Answer(NONE)
    if status is not None:
        wait_s = None if failure.retry_after is None else asked_to_wait(failure.retry_after, time.time())
        return Answer(REFUSED, status=status, words=_status_words(status), wait_s=wait_s)
    if failure.unanswered:
        return Answer(UNANSWERED, words=f"no answer in {REQUEST_S} seconds" if failure.timed_out else "no answer")
    return Answer(REFUSED, words=str(failure))


def _status_words(status: int) -> str:
    """A status as people know it: ``503 Service Unavailable``."""
    try:
        return f"{status} {HTTPStatus(status).phrase}"
    except ValueError:
        return str(status)


class Home:
    """The queue. The process has one, in ``source_tiles.py``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        #: Rung when there may be something new to send, or to end.
        self._changed = threading.Condition(self._lock)
        #: Rung when a tile is written, or could not be.
        self._written = threading.Condition(self._lock)
        self._rules = Rules()
        #: What the senders take: a tile to send for, with the rules it is of.
        self._to_send: queue.SimpleQueue = queue.SimpleQueue()
        self._worker: threading.Thread | None = None
        #: How many senders there are, how many tiles they were handed and are
        #: not done with, and how many of these are being written.
        self._senders = self._handed = self._writing = 0

    # -- what the calls ask ---------------------------------------------------

    def begin(self, photo: Photo, asker: Asker, tiles: Sequence[Tile]) -> Begun:
        """A run about *tiles*: which are here, which the service has no picture
        for, and the id to ask for the others with, or why it is refused."""
        here = tile_store.held(photo.digest, tiles)
        rest = [tile for tile in tiles if tile not in here]
        with self._lock:
            now = time.monotonic()
            none = tuple(self._rules.without_a_picture(photo, rest, now))
            known = set(none)
            new = tuple(tile for tile in rest if tile not in known)
            begun = Begun(photo.digest, here=here, none=none, new=new)
            if not new:
                return begun
            run = self._rules.begin(uuid.uuid4().hex, photo, asker, tiles, new, now)
            if isinstance(run, Why):
                return Begun(photo.digest, here=here, none=none, new=new, refused=run)
            self._look_again()
            return Begun(photo.digest, run=run.id, here=here, none=none, new=new)

    def ask(self, run_id: str, tiles: Sequence[Tile]) -> Came:
        """Ask for more of a run's tiles, and wait up to :data:`ASK_S` for what
        comes of those it waits for. A run this process does not know, or no
        longer, was left behind."""
        with self._lock:
            rules = self._rules
            run = rules.run(run_id)
            if run is None:
                return Came(over=Why(LEFT))
            try:
                rules.ask(run, tiles, time.monotonic())
            except ValueError as exc:
                raise DiscoveryError(str(exc)) from exc
            news = threading.Condition(self._lock)
            run.wake = news.notify_all
            self._look_again()
            news.wait_for(lambda: run.came or run.over or not run.waiting, ASK_S)
            came = rules.heard_from(run, time.monotonic())
            return Came(
                here={tile: held for tile, held in came if isinstance(held, tile_store.Held)},
                none=tuple(tile for tile, answer in came if answer == NONE),
                missing={tile: why.words for tile, why in came if isinstance(why, Why)},
                over=run.over,
            )

    def end(self, run_id: str) -> None:
        """End a run: what was not sent for goes back to the person's day."""
        with self._lock:
            run = self._rules.run(run_id)
            if run is not None:
                self._rules.end(run, time.monotonic())

    def picture(self, photo: Photo, asker: Asker, tile: Tile) -> Shown:
        """One tile for a map or a page, waited for up to :data:`PICTURE_S`."""
        with self._lock:
            rules = self._rules
            news = threading.Condition(self._lock)
            ask = rules.show(photo, asker, tile, time.monotonic(), news.notify_all)
            if ask.answer is None:
                self._look_again()
                news.wait_for(lambda: ask.answer is not None, PICTURE_S)
                rules.leave(ask, time.monotonic())
        if isinstance(ask.answer, tile_store.Held):
            return Shown(photo.digest, held=ask.answer)
        return Shown(photo.digest, none=True) if ask.answer == NONE else Shown(photo.digest, why=ask.answer)

    def names(self, digest: str, file_id: str) -> bool:
        """Whether an open run is about a tile (``tile_store.sweep``)."""
        with self._lock:
            return self._rules.names(digest, tile_of_file(file_id))

    def forget(self) -> None:
        """End every run, answer every map that waits, and remember nothing: no
        day, no pause, no 404. What a request that is still out brings is not
        kept, and none is being written once this returns. For a test rig's
        reset, and for tests."""
        with self._lock:
            self._rules.close(time.monotonic())
            self._rules = Rules()
            self._changed.notify()
            if not self._written.wait_for(lambda: not self._writing, WRITTEN_S):
                log.warning("a map tile is still being written after %s s", WRITTEN_S)

    # -- the threads ----------------------------------------------------------

    def _look_again(self) -> None:
        """Have the worker ask the rules anew, started at the first ask. Under
        the lock."""
        if self._worker is None or not self._worker.is_alive():
            worker = threading.Thread(target=self._work, name="map tiles", daemon=True)
            worker.start()
            self._worker = worker
        self._changed.notify()

    def _work(self) -> None:
        """The worker: hand out what may be sent, then wait for a change or for
        the time the rules name."""
        with self._lock:
            while True:
                try:
                    wait_s = self._hand_out()
                except Exception:  # noqa: BLE001 - the queue goes on
                    log.exception("could not hand out the map tiles to ask for")
                    wait_s = WORKS_AGAIN_S
                self._changed.wait(wait_s)

    def _hand_out(self) -> float | None:
        """Hand the senders every tile that may be sent for now, with a sender
        for each. How long nothing changes by itself, None for ever. Under the
        lock."""
        rules, now = self._rules, time.monotonic()
        rules.tick(now)
        while (want := rules.next(now)) is not None:
            self._handed += 1
            self._to_send.put((rules, want))
        while self._senders < self._handed:
            threading.Thread(target=self._send, name="map tiles: a request", daemon=True).start()
            self._senders += 1
        again = rules.look_again(now)
        return None if again is None else max(0.0, again - time.monotonic())

    def _send(self) -> None:
        """A sender: one tile after another."""
        try:
            while True:
                rules, want = self._to_send.get()
                try:
                    self._send_for(rules, want)
                finally:
                    with self._lock:
                        self._handed -= 1
        finally:
            with self._lock:
                self._senders -= 1

    def _send_for(self, rules: Rules, want: Want) -> None:
        """See to one tile that has a place: it is here already, or its request
        is sent and what comes of it told."""
        photo, tile = want.photo, want.tile
        held = tile_store.held(photo.digest, [tile]).get(tile)
        with self._lock:
            now = time.monotonic()
            if held is not None:
                rules.found(want, held, now)
            goes_out = held is None and rules.sent(want, now)
            self._changed.notify()
        if not goes_out:
            return
        answer = Answer(UNANSWERED, words="no answer")
        try:
            answer = self._answer(rules, photo, tile)
        except Exception:  # noqa: BLE001 - a tile with no answer, and the queue goes on
            log.exception("could not ask %s for a map tile", photo.name)
        finally:
            with self._lock:
                rules.back(want, answer, time.monotonic())
                self._changed.notify()

    def _answer(self, rules: Rules, photo: Photo, tile: Tile) -> Answer:
        """Send the request for a tile and keep what it brings."""
        came = fetch(photo, tile)
        if isinstance(came, Answer):
            return came
        with self._lock:
            if rules is not self._rules:
                return Answer(UNANSWERED)  # forgotten meanwhile
            self._writing += 1
        try:
            return Answer(KEPT, held=tile_store.keep(photo.digest, tile, came.data, came.ext))
        except tile_store.TileNotKept as exc:
            return Answer(NOT_KEPT, words=exc.words)
        finally:
            with self._lock:
                self._writing -= 1
                self._written.notify_all()


__all__ = ["ASK_S", "Home", "PICTURE_S", "Photo", "Picture", "REQUEST_S", "fetch"]

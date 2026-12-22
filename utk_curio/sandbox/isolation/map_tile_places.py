"""What map tiles run at once in the sandbox, and what waits for it
(:class:`MapTilePlaces`).

Two reads make them: a block of tiles (``map_tiles.block``), which a page waits
for, and a build (``map_tiles.overviews``), the smaller copies of a large
raster its tiles of the low zooms are drawn from, which nothing waits for.

- Blocks take at most half of the read slots, and never the last one: they
  share the slots adds take (``runner.ADD_READS``), so another read finds one
  while both are busy.
- Builds have places of their own beside the read slots
  (``exec_pool.map_tile_builds``).
- Of each, dashboards' visitors and hosted guests, who are many and share one
  account, have a part that leaves the rest to accounts, and one address has a
  few places and a few requests waiting.

``test_map_tile_places.py`` holds each of these.
"""
from __future__ import annotations

import collections
import contextlib
import sys
import threading
import time

from utk_curio.common.exec_pool import map_tile_builds

#: How long a request waits for a block's read to start, in seconds. One that
#: joins a read already running waits for it to end.
SLOT_WAIT_SECONDS = 3

#: How many blocks are read at once for one address.
BLOCKS_PER_ADDRESS = 2

#: How many requests wait at once, for a read to start or for one another
#: request started: of one address, and in all. One more is refused at once.
WAITING_PER_ADDRESS = 32
WAITING_IN_ALL = 256

#: Whose place a build takes.
ACCOUNTS, VISITORS = "accounts", "visitors"


class NoPlace(Exception):
    """A block whose read could not start in time, or that as many requests
    as may wait are waiting before."""


class _Flight:
    """One block's read, which every request for that block shares."""

    def __init__(self):
        #: Whether its read has started, and whether it has ended.
        self.running = self.done = False
        #: What it made or raised, once it ran.
        self.value = self.error = None

    def outcome(self):
        if self.error is not None:
            raise self.error
        return self.value


class _Build:
    """One source being made ready, or waiting to be: in whose place, and for
    which address of a visitor's."""

    def __init__(self, name, work, whose, address):
        self.name, self.work, self.whose, self.address = name, work, whose, address
        self.running = False


class MapTilePlaces:
    """The places map tiles are made in on a sandbox of *read_slots* read
    slots. *slots* are the semaphores a block's read holds as it runs, taken in
    that order: the adds' share, then the read slots; none with isolation off,
    where a read waits for no slot."""

    def __init__(self, read_slots: int, *, slots=()):
        #: How many blocks are read at once, and how many of them for visitors.
        self.blocks = max(1, read_slots // 2)
        self.visitors_blocks = max(1, self.blocks // 2)
        #: How many builds run at once, by whose.
        self.builds = dict(zip((ACCOUNTS, VISITORS), map_tile_builds(read_slots)))
        self._slots = tuple(slots)
        self._changed = threading.Condition()
        self._flights = {}
        self._reading = self._reading_for_visitors = 0
        self._reading_for = collections.Counter()
        self._waiting_from = collections.Counter()
        self._builds = {}
        self._builds_waiting = {ACCOUNTS: collections.deque(), VISITORS: collections.deque()}

    # -- blocks -----------------------------------------------------------------

    def block(self, name, make, *, address, visitor=False):
        """What *make* returns for the block *name*, called by one of the
        requests that ask for that block at once, once it has a place and its
        slots; the others get the same, or what it raised. Raises
        :class:`NoPlace` for a request whose read does not start within
        :data:`SLOT_WAIT_SECONDS`, or that finds as many waiting as may."""
        deadline = time.monotonic() + SLOT_WAIT_SECONDS
        with self._in_line(address):
            flight, its_own = self._flight(name, address, visitor, deadline)
            if its_own:
                slots = self._slots_by(deadline)
                if slots is None:
                    self._land(name, flight, address, visitor)
                    raise NoPlace()
                with self._changed:
                    flight.running = True
                    self._changed.notify_all()
        if not its_own:
            return flight.outcome()
        try:
            flight.value = make()
        except BaseException as exc:
            flight.error = exc
            raise
        finally:
            for slot in reversed(slots):
                slot.release()
            self._land(name, flight, address, visitor)
        return flight.value

    @contextlib.contextmanager
    def _in_line(self, address):
        """A ``with`` block in which a request of *address* waits, counted."""
        with self._changed:
            if self._waiting_from[address] >= WAITING_PER_ADDRESS or self._waiting_from.total() >= WAITING_IN_ALL:
                raise NoPlace()
            self._waiting_from[address] += 1
        try:
            yield
        finally:
            with self._changed:
                self._one_less(self._waiting_from, address)

    def _flight(self, name, address, visitor, deadline) -> tuple:
        """``(flight, whether it is this request's to make)`` of the block
        *name*: another request's, once its read has ended, or this one's own,
        once it has a place."""
        with self._changed:
            while True:
                flight = self._flights.get(name)
                if flight is None:
                    if self._has_place(address, visitor):
                        flight = self._flights[name] = _Flight()
                        self._reading += 1
                        self._reading_for_visitors += bool(visitor)
                        self._reading_for[address] += 1
                        return flight, True
                    self._wait(deadline)
                    continue
                while not flight.done:
                    self._wait(None if flight.running else deadline)
                if flight.running:
                    return flight, False
                # No slot came for that request: this one may still have time.

    def _has_place(self, address, visitor) -> bool:
        return (
            self._reading < self.blocks
            and (not visitor or self._reading_for_visitors < self.visitors_blocks)
            and self._reading_for[address] < BLOCKS_PER_ADDRESS
        )

    def _wait(self, deadline) -> None:
        """Wait, the lock held, for a change: until *deadline*, when one is
        given."""
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left <= 0:
            raise NoPlace()
        self._changed.wait(left)

    def _slots_by(self, deadline):
        """The slots of a block's read, taken by *deadline*, or None with none
        of them taken."""
        taken = []
        for slot in self._slots:
            if not slot.acquire(timeout=max(0.0, deadline - time.monotonic())):
                for other in reversed(taken):
                    other.release()
                return None
            taken.append(slot)
        return taken

    def _land(self, name, flight, address, visitor) -> None:
        """End *flight*: its place is free again."""
        with self._changed:
            flight.done = True
            self._flights.pop(name, None)
            self._reading -= 1
            self._reading_for_visitors -= bool(visitor)
            self._one_less(self._reading_for, address)
            self._changed.notify_all()

    @staticmethod
    def _one_less(counter, name) -> None:
        counter[name] -= 1
        if counter[name] <= 0:
            del counter[name]

    # -- builds -----------------------------------------------------------------

    def build(self, name, work, *, address=None, visitor=False) -> bool:
        """Have *work* run once in the background, in a build's place, for the
        source *name*, and return at once: whether a build of that source waits
        or runs now. One that waits in the visitors' place moves to the
        accounts' when an account asks for it. A visitor's *address* that has a
        build waiting or running gets no other: its next ask after that one
        ends does."""
        whose = VISITORS if visitor else ACCOUNTS
        with self._changed:
            build = self._builds.get(name)
            if build is None:
                if visitor and any(
                    other.whose == VISITORS and other.address == address for other in self._builds.values()
                ):
                    return False
                build = self._builds[name] = _Build(name, work, whose, address)
                self._builds_waiting[whose].append(build)
            elif not build.running and build.whose == VISITORS and whose == ACCOUNTS:
                self._builds_waiting[VISITORS].remove(build)
                build.whose, build.address = ACCOUNTS, address
                self._builds_waiting[ACCOUNTS].append(build)
            self._start_builds()
            return name in self._builds

    def building(self, name) -> bool:
        """Whether a build of the source *name* waits or runs."""
        with self._changed:
            return name in self._builds

    def _start_builds(self) -> None:
        """Start each build that waits and has a place, the lock held."""
        for whose, waiting in self._builds_waiting.items():
            running = sum(build.running and build.whose == whose for build in self._builds.values())
            while waiting and running < self.builds[whose]:
                build = waiting.popleft()
                try:
                    threading.Thread(target=self._run, args=(build,), daemon=True, name="map-tiles-build").start()
                except RuntimeError as exc:
                    # No thread can start now: its source's next ask tries again.
                    print(f"[map tiles] a build could not start: {exc}", file=sys.__stderr__, flush=True)
                    del self._builds[build.name]
                    continue
                build.running = True
                running += 1

    def _run(self, build) -> None:
        try:
            build.work()
        except Exception as exc:  # noqa: BLE001 - a build answers nobody
            print(f"[map tiles] a build failed: {type(exc).__name__}", file=sys.__stderr__, flush=True)
        finally:
            with self._changed:
                del self._builds[build.name]
                self._start_builds()
                self._changed.notify_all()

    def wait_for_builds(self, timeout=None) -> bool:
        """Wait until no build waits or runs, *timeout* seconds at most, and
        return whether none does."""
        with self._changed:
            return self._changed.wait_for(lambda: not self._builds, timeout)

"""What map tiles run at once in the sandbox
(``isolation/map_tile_places.py``), so that no visitor and no busy address
keeps a node run, another read or another person's map waiting.

- A block of tiles is read once however many ask for it, in one of the places
  that half of the read slots make, half of those for visitors, two at most for
  one address. A request waits 3 s for its read to start, and no more than 32
  requests of an address wait at once, nor 256 in all.
- A source's levels are built in a place of their own beside the read slots,
  those of visitors apart from the accounts', one at a time for a visitor's
  address.
- Whatever map tiles and adds take of the read slots, another read finds one.

A test of a wait lowers it, and one that fills a line makes the wait long, so a
slow machine empties none of it. ``test_map_tile_load.py`` tests the same limits
through the routes. What this change adds is imported by each test, so a checkout
without it fails each on its own.
"""
from __future__ import annotations

import threading
import time

import pytest

#: How long a test waits for what must happen, in seconds.
LONG = 30

#: How long what waits for nothing may take, on a machine that is busy.
SOON = 10

#: How long it looks for what must not happen.
A_MOMENT = 0.2


class Held:
    """A read, or a build's work, that runs until it is let go (``go``), then
    returns *value* or raises *error*. It holds its place for longer than a
    test waits, so what must run beside it cannot run after it instead."""

    def __init__(self, value="tiles", error=None):
        self.started, self.go = threading.Event(), threading.Event()
        self.calls, self.value, self.error = 0, value, error

    def __call__(self):
        self.calls += 1
        self.started.set()
        assert self.go.wait(2 * LONG), "the test never let this read go"
        if self.error is not None:
            raise self.error
        return self.value


@pytest.fixture
def held():
    """Makes :class:`Held` reads, each let go when the test ends."""
    made = []

    def make(value="tiles", error=None):
        made.append(Held(value, error))
        return made[-1]

    yield make
    for each in made:
        each.go.set()


class Asked:
    """A request for the block *name* of *places*, in a thread of its own."""

    def __init__(self, places, name, make, *, address="here", visitor=False):
        self.value = self.error = self.seconds = None

        def ask():
            begun = time.monotonic()
            try:
                self.value = places.block(name, make, address=address, visitor=visitor)
            except Exception as exc:  # noqa: BLE001 - the test looks at it
                self.error = exc
            self.seconds = time.monotonic() - begun

        self._thread = threading.Thread(target=ask, daemon=True)
        self._thread.start()

    def is_waiting(self):
        return self._thread.is_alive()

    def ended(self):
        """This request, once it is answered."""
        self._thread.join(LONG)
        assert not self._thread.is_alive(), "a request was never answered"
        return self


def _until(condition):
    """Wait for *condition* to hold, and return whether it did."""
    end = time.monotonic() + LONG
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(0.005)
    return True


def _running(reads):
    return sum(read.started.is_set() for read in reads)


def _places(read_slots, **more):
    """The places of a sandbox of *read_slots* read slots, with the slots a
    block's read takes, as ``runner.IsolationConfig`` gives them."""
    from utk_curio.sandbox.isolation.map_tile_places import MapTilePlaces

    slots = threading.BoundedSemaphore(max(1, read_slots - 1)), threading.BoundedSemaphore(read_slots)
    return MapTilePlaces(read_slots, **{"slots": slots, **more})


def _waiting(places, address=None):
    """How many requests wait, of *address* or in all."""
    return places._waiting_from.total() if address is None else places._waiting_from[address]


def _is_idle(places):
    """Whether no place, no slot and no line of *places* is held."""
    free = [slot._value == slot._initial_value for slot in places._slots]
    return all(free) and not (
        places._flights or places._reading or places._reading_for_visitors or places._reading_for
        or places._waiting_from or places._builds
    )


@pytest.fixture
def wait_seconds(monkeypatch):
    """Sets how long a request waits for a block's read to start."""
    from utk_curio.sandbox.isolation import map_tile_places

    return lambda seconds: monkeypatch.setattr(map_tile_places, "SLOT_WAIT_SECONDS", seconds)


# -- the limits ---------------------------------------------------------------

def test_the_limits_of_a_line_and_of_an_address():
    from utk_curio.sandbox.isolation import map_tile_places as limits

    assert limits.SLOT_WAIT_SECONDS == 3
    assert limits.BLOCKS_PER_ADDRESS == 2
    assert (limits.WAITING_PER_ADDRESS, limits.WAITING_IN_ALL) == (32, 256)


@pytest.mark.parametrize("read_slots, blocks, visitors, builds", [
    (1, 1, 1, 1), (2, 1, 1, 1), (4, 2, 1, 1), (7, 3, 1, 1), (8, 4, 2, 2), (16, 8, 4, 2),
])
def test_the_places_of_a_sandbox_by_its_read_slots(read_slots, blocks, visitors, builds):
    """Blocks take half of the read slots, visitors half of those, each at
    least one. Accounts have one build's place, two on 8 read slots or more,
    and visitors one of their own."""
    places = _places(read_slots)

    assert (places.blocks, places.visitors_blocks) == (blocks, visitors)
    assert places.builds == {"accounts": builds, "visitors": 1}


def test_a_block_and_a_build_have_a_budget_and_a_time_of_their_own():
    """512 MB and 8 s a block, 1024 MB and 300 s a build, whatever a node run
    has. A read of another kind keeps the budget and the time it had."""
    from utk_curio.common.exec_pool import usable_cpus
    from utk_curio.sandbox.isolation import runner, supervisor

    config = runner.IsolationConfig(
        socket_path="", limits=dict(supervisor.DEFAULT_LIMITS), wall_timeout=60, exec_uid=None, parallelism=1,
        read_parallelism=4,
    )
    block, build, other = (
        (runner.read_limits(config, kind), runner.read_timeout(config, kind))
        for kind in ("map_tiles.block", "map_tiles.overviews", "artifact.raster")
    )

    assert (block[0]["memory_mb"], block[1]) == (512, 8)
    assert (build[0]["memory_mb"], build[1]) == (1024, 300)
    assert (other[0]["memory_mb"], other[1]) == (runner.READ_MEMORY_MB, 60)
    # The backstop behind each time, as a node run has one.
    assert block[0]["cpu_seconds"] == 8 * usable_cpus() and build[0]["cpu_seconds"] == 300 * usable_cpus()
    assert {name: limit for name, limit in block[0].items() if name not in ("memory_mb", "cpu_seconds")} == {
        name: limit for name, limit in config.limits.items() if name not in ("memory_mb", "cpu_seconds")
    }


def test_with_isolation_off_the_server_has_as_many_places(monkeypatch):
    """They are one set for the process, whose reads take no read slot."""
    from utk_curio.sandbox.isolation import runner

    monkeypatch.setenv("CURIO_READ_PARALLELISM", "8")
    monkeypatch.setattr(runner, "_places_here", None)

    places = runner.map_tile_places(None)

    assert (places.blocks, places.visitors_blocks, places._slots) == (4, 2, ())
    assert places.builds == {"accounts": 2, "visitors": 1}
    assert runner.map_tile_places(None) is places


# -- one read for all who ask ---------------------------------------------------

def test_requests_for_one_block_share_one_read(held):
    """Two requests for a block at once make one read, whatever their
    address, and both get what it made."""
    places, read = _places(4), held()
    first = Asked(places, "a block", read, address="one")
    assert read.started.wait(LONG)
    second = Asked(places, "a block", read, address="another")
    assert _until(lambda: _waiting(places) == 1)

    read.go.set()

    assert [first.ended().value, second.ended().value] == ["tiles", "tiles"]
    assert read.calls == 1
    assert _is_idle(places)


def test_requests_for_one_block_share_the_error_of_its_read(held):
    error = ValueError("damaged")
    places, read = _places(4), held(error=error)
    first = Asked(places, "a block", read, address="one")
    assert read.started.wait(LONG)
    second = Asked(places, "a block", read, address="another")
    assert _until(lambda: _waiting(places) == 1)

    read.go.set()

    assert first.ended().error is error and second.ended().error is error
    assert read.calls == 1
    assert _is_idle(places), "a read that failed kept its place"


# -- shares -----------------------------------------------------------------------

def test_an_address_has_two_reads_at_once_and_leaves_the_rest_to_others(held, wait_seconds):
    """The third block an address asks for waits while two of its own are
    read, though six places are free. Another address's is read meanwhile."""
    wait_seconds(LONG)
    places, reads, others = _places(16), [held(place) for place in range(3)], held("other")
    asked = [Asked(places, place, read, address="busy") for place, read in enumerate(reads)]
    assert _until(lambda: _running(reads) == 2)
    another = Asked(places, "other", others, address="another")

    assert others.started.wait(LONG), "another address's block was not read"
    time.sleep(A_MOMENT)
    assert _running(reads) == 2, "an address had three reads at once"

    for read in (*reads, others):
        read.go.set()
    assert [each.ended().value for each in asked] == [0, 1, 2], "the third was not read after"
    assert another.ended().value == "other"
    assert _is_idle(places)


def test_visitors_take_half_of_the_blocks_places(held, wait_seconds):
    """Of the four places of 8 read slots, visitors take two, each from an
    address of its own, and an account's block is read while more of them
    wait."""
    wait_seconds(LONG)
    places, reads, mine = _places(8), [held(place) for place in range(4)], held("mine")
    visitors = [
        Asked(places, place, read, address=f"visitor {place}", visitor=True) for place, read in enumerate(reads)
    ]
    assert _until(lambda: _running(reads) == 2)
    account = Asked(places, "mine", mine, address="account")

    assert mine.started.wait(LONG), "an account's block waited behind visitors'"
    time.sleep(A_MOMENT)
    assert _running(reads) == 2, "visitors took more than half of the places"

    for read in (*reads, mine):
        read.go.set()
    assert [each.ended().value for each in visitors] == [0, 1, 2, 3]
    assert account.ended().value == "mine"
    assert _is_idle(places)


@pytest.mark.parametrize("read_slots", [2, 4, 8])
def test_another_read_finds_a_slot_while_map_tiles_and_adds_take_all_they_may(read_slots, held, wait_seconds):
    """On a sandbox of any size, with as many blocks asked for as it has read
    slots and as many reads of adds, a read of another kind starts."""
    from utk_curio.sandbox.isolation import runner, supervisor

    wait_seconds(LONG)
    config = runner.IsolationConfig(
        socket_path="", limits=dict(supervisor.DEFAULT_LIMITS), wall_timeout=60, exec_uid=None, parallelism=1,
        read_parallelism=read_slots,
    )
    reads = [held() for _ in range(2 * read_slots)]

    def read(kind, make):
        # As execute_read takes them.
        with config.add_slot(kind), config.read_slot():
            make()

    blocks = [
        Asked(config.map_tiles, place, make, address=str(place)) for place, make in enumerate(reads[:read_slots])
    ]
    assert _until(lambda: _running(reads) >= 1)
    adds = [
        threading.Thread(target=read, args=("collection.probe", make), daemon=True) for make in reads[read_slots:]
    ]
    for thread in adds:
        thread.start()
    # Every slot adds and blocks may take together, and no more.
    assert _until(lambda: _running(reads) == read_slots - 1)
    other = held()
    other.go.set()
    another = threading.Thread(target=read, args=("artifact.raster", other), daemon=True)
    another.start()
    another.join(LONG)

    assert other.calls == 1, "a read of another kind waited for map tiles and adds"
    assert _running(reads) == read_slots - 1

    for make in reads:
        make.go.set()
    for thread in adds:
        thread.join(LONG)
    assert [block.ended().error for block in blocks] == [None] * read_slots
    assert _is_idle(config.map_tiles)


# -- a wait that ends --------------------------------------------------------------

def test_a_request_whose_read_cannot_start_in_time_is_refused(held, wait_seconds):
    """The one place is taken: the request for another block waits its time,
    then is refused."""
    from utk_curio.sandbox.isolation.map_tile_places import NoPlace

    wait_seconds(0.3)
    places, long = _places(2), held()
    first = Asked(places, "long", long, address="one")
    assert long.started.wait(LONG)

    late = Asked(places, "late", held("late"), address="another").ended()

    assert isinstance(late.error, NoPlace), late.value
    assert 0.25 < late.seconds < SOON
    long.go.set()
    assert first.ended().value == "tiles"
    assert _is_idle(places)


def test_a_request_that_joins_a_read_waits_until_it_ends(held, wait_seconds):
    """Past the time it would wait for a read of its own to start: the read
    it joined has started."""
    wait_seconds(0.2)
    places, long = _places(2), held()
    first = Asked(places, "a block", long, address="one")
    assert long.started.wait(LONG)
    joined = Asked(places, "a block", long, address="another")

    time.sleep(0.5)
    assert joined.is_waiting(), "it was refused while the read went on"

    long.go.set()
    assert [first.ended().value, joined.ended().value] == ["tiles", "tiles"]
    assert long.calls == 1


def test_a_block_no_read_slot_came_for_gives_back_what_it_took(held, wait_seconds):
    """Every read slot is taken by other reads: the request is refused, the
    share of adds it had taken is free again, and so is its place."""
    from utk_curio.sandbox.isolation.map_tile_places import NoPlace

    wait_seconds(0.2)
    adds, slots = threading.BoundedSemaphore(1), threading.BoundedSemaphore(2)
    places, read = _places(2, slots=(adds, slots)), held()
    read.go.set()
    assert slots.acquire(blocking=False) and slots.acquire(blocking=False)

    late = Asked(places, "a block", read, address="one").ended()

    assert isinstance(late.error, NoPlace) and read.calls == 0
    assert adds.acquire(blocking=False), "it kept the adds' slot"
    adds.release()
    slots.release()
    assert Asked(places, "a block", read, address="one").ended().value == "tiles"
    slots.release()
    assert _is_idle(places)


def test_one_who_waited_for_a_request_that_got_no_slot_reads_the_block_itself(held, wait_seconds):
    """The first request for a block gets no read slot in its time. Another,
    which waited for it, still has time when it gives up: a slot comes, and
    it makes the read."""
    from utk_curio.sandbox.isolation.map_tile_places import NoPlace

    adds, slots = threading.BoundedSemaphore(1), threading.BoundedSemaphore(1)
    places, never, read = _places(2, slots=(adds, slots)), held(), held()
    read.go.set()
    assert slots.acquire(blocking=False)
    wait_seconds(0.5)
    first = Asked(places, "a block", never, address="one")
    assert _until(lambda: "a block" in places._flights)
    wait_seconds(LONG)
    second = Asked(places, "a block", read, address="another")

    assert isinstance(first.ended().error, NoPlace)
    slots.release()

    assert second.ended().value == "tiles", second.error
    assert (never.calls, read.calls) == (0, 1)
    assert _is_idle(places)


# -- a line that ends --------------------------------------------------------------

def test_one_more_waiting_request_of_an_address_is_refused_at_once(held, wait_seconds):
    """With 32 requests of an address waiting, its next is refused with no
    wait. Another address's waits, and each is answered in the end."""
    from utk_curio.sandbox.isolation import map_tile_places

    wait_seconds(LONG)
    places, reads, quick = _places(4), [held(), held()], held("quick")
    quick.go.set()
    running = [Asked(places, f"running {place}", read, address="busy") for place, read in enumerate(reads)]
    assert _until(lambda: _running(reads) == 2)
    waiting = [
        Asked(places, f"waiting {place}", quick, address="busy") for place in range(map_tile_places.WAITING_PER_ADDRESS)
    ]
    assert _until(lambda: _waiting(places, "busy") == 32)

    refused = Asked(places, "one more", quick, address="busy").ended()
    another = Asked(places, "another's", quick, address="another")

    assert isinstance(refused.error, map_tile_places.NoPlace), refused.value
    assert refused.seconds < SOON, "it waited before it was refused"
    assert _until(lambda: _waiting(places, "another") == 1)
    for read in reads:
        read.go.set()
    assert [each.ended().error for each in (*running, *waiting, another)] == [None] * 35
    assert _is_idle(places)


def test_one_more_waiting_request_of_any_address_is_refused_at_once(held, wait_seconds, monkeypatch):
    """With as many requests waiting as may in all, here 40 of four addresses,
    a new address's is refused with no wait."""
    from utk_curio.sandbox.isolation import map_tile_places

    monkeypatch.setattr(map_tile_places, "WAITING_IN_ALL", 40)
    wait_seconds(LONG)
    places, reads, quick = _places(4), [held(), held()], held("quick")
    quick.go.set()
    running = [Asked(places, f"running {place}", read, address=f"running {place}") for place, read in enumerate(reads)]
    assert _until(lambda: _running(reads) == 2)
    waiting = [Asked(places, f"waiting {place}", quick, address=str(place % 4)) for place in range(40)]
    assert _until(lambda: _waiting(places) == 40)

    refused = Asked(places, "one more", quick, address="new").ended()

    assert isinstance(refused.error, map_tile_places.NoPlace), refused.value
    assert refused.seconds < SOON, "it waited before it was refused"
    for read in reads:
        read.go.set()
    assert [each.ended().error for each in (*running, *waiting)] == [None] * 42
    assert _is_idle(places)


# -- builds ------------------------------------------------------------------------

def test_a_build_in_the_visitors_place_leaves_the_accounts_free(held):
    """A visitor's build runs, a second visitor's waits for that one place,
    and an account's runs at once."""
    places, first, second, mine = _places(4), held(), held(), held()

    assert places.build("one", first, address="a visitor", visitor=True)
    assert first.started.wait(LONG)
    assert places.build("two", second, address="another visitor", visitor=True)
    assert places.build("mine", mine, address="an account")

    assert mine.started.wait(LONG), "an account's build waited for a visitor's"
    time.sleep(A_MOMENT)
    assert not second.started.is_set(), "two visitors' builds ran at once"
    first.go.set()
    assert second.started.wait(LONG), "the visitors' next did not run after"
    second.go.set()
    mine.go.set()
    assert places.wait_for_builds(LONG)
    assert _is_idle(places)


def test_an_accounts_builds_wait_for_one_another_and_never_run_in_the_visitors_place(held):
    places, first, second = _places(4), held(), held()

    assert places.build("one", first) and first.started.wait(LONG)
    assert places.build("two", second)

    time.sleep(A_MOMENT)
    assert not second.started.is_set() and places.building("two")
    first.go.set()
    assert second.started.wait(LONG)
    second.go.set()
    assert places.wait_for_builds(LONG)


def test_a_visitors_address_has_one_build_at_a_time(held):
    """Waiting or running: its other source is not taken, and is once the
    first is built. Another address's is, and waits its turn."""
    places, first, other, another = _places(4), held(), held(), held()
    other.go.set()

    assert places.build("one", first, address="a visitor", visitor=True) and first.started.wait(LONG)
    assert places.build("two", other, address="a visitor", visitor=True) is False
    assert not places.building("two")
    assert places.build("one", first, address="a visitor", visitor=True), "it waits for the source it asked for"
    assert places.build("three", another, address="another visitor", visitor=True)
    # Waiting counts as running does.
    assert places.build("two", other, address="another visitor", visitor=True) is False

    first.go.set()
    another.go.set()
    assert places.wait_for_builds(LONG)
    assert (first.calls, other.calls, another.calls) == (1, 0, 1)
    assert places.build("two", other, address="a visitor", visitor=True) and places.wait_for_builds(LONG)
    assert other.calls == 1


def test_an_accounts_ask_moves_a_visitors_waiting_build_to_the_accounts_place(held):
    """It runs there while the visitors' place is still taken, once, and the
    visitor's address may have another build."""
    places, running, waiting, next_one = _places(4), held(), held(), held()
    assert places.build("one", running, address="a visitor", visitor=True) and running.started.wait(LONG)
    assert places.build("two", waiting, address="another visitor", visitor=True)
    time.sleep(A_MOMENT)
    assert not waiting.started.is_set()

    assert places.build("two", waiting, address="an account")

    assert waiting.started.wait(LONG), "an account's source still waited for the visitors' place"
    assert places.build("three", next_one, address="another visitor", visitor=True)
    for work in (running, waiting, next_one):
        work.go.set()
    assert places.wait_for_builds(LONG)
    assert (running.calls, waiting.calls, next_one.calls) == (1, 1, 1)


def test_a_build_that_fails_frees_its_place(held, capfd):
    """The next one runs, and the log says that one failed."""
    places, failing, after = _places(4), held(error=RuntimeError("no")), held()
    failing.go.set()
    after.go.set()

    assert places.build("failing", failing)
    places.build("after", after)

    assert places.wait_for_builds(LONG)
    assert (failing.calls, after.calls) == (1, 1)
    assert "a build failed: RuntimeError" in capfd.readouterr().err


def test_a_build_whose_thread_cannot_start_is_taken_at_the_next_ask(held, monkeypatch):
    """Out of threads, the source is not left as one being built."""
    places, work = _places(4), held()
    work.go.set()

    def no_thread(*_args, **_kwargs):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as out_of_threads:
        out_of_threads.setattr(threading.Thread, "start", no_thread)
        taken = places.build("one", work)

    assert taken is False and not places.building("one")
    assert places.build("one", work) and places.wait_for_builds(LONG)
    assert work.calls == 1

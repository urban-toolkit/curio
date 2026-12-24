"""The queue at work in the home process (``tile_home.py``): its threads, the calls
that wait, what is kept, and what a service's answer is taken for. The service
is a stand-in that answers at once, or once it is told to. In what order tiles
are sent for and when, ``test_source_tiles_rules.py`` checks on a clock of its
own.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import egress_policy
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.discovery.application import source_tiles, tile_home, tile_rules
from utk_curio.backend.app.discovery.application.tile_answers import Begun, Came
from utk_curio.backend.app.discovery.application.tile_home import Fetched, Photo
from utk_curio.backend.app.discovery.application.tile_rules import (
    ASKED, DISK, ENDED, LEFT, NONE, REFUSED, UNANSWERED, Answer, Service, Why,
)
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, DownloadTooLarge
from utk_curio.backend.app.discovery.infrastructure import tile_store, transport
from utk_curio.backend.app.discovery.infrastructure.tile_store import TileNotKept
from utk_curio.backend.app.discovery.infrastructure.transport import DiscoveryTransportError, answered
from utk_curio.backend.tests._support import peers
from utk_curio.backend.tests._support.tile_service import (
    HELD, KEPT_S, PICTURE, SHIPPED, UNPACKED, StandIn, fetched_ago, load, picture_of, ship,
)
from utk_curio.common.tile_grid import Tile

ONE, TWO = Asker("account:1", False), Asker("account:2", False)

#: The folder of the store the photo's tiles are in.
DIGEST = "ab" * 32


def photo(shipped=None, **limits) -> Photo:
    numbers = {"at_once": 4, "per_minute": 600, "per_day": 20_000, **limits}
    return Photo(
        digest=DIGEST, service=Service("maps.example.org", **numbers), name="Example WMS", size=256,
        address=lambda tile: f"https://maps.example.org/{tile.tile_id}", shipped=shipped,
    )


def row(count: int, y: int = 0) -> list[Tile]:
    """So many tiles side by side, on the row *y*."""
    return [Tile(18, x, y) for x in range(count)]


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    """The state folder of a Curio of this test's own."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))


@pytest.fixture()
def service(monkeypatch):
    stand_in = StandIn()
    monkeypatch.setattr(tile_home, "fetch", stand_in)
    yield stand_in
    stand_in.may_answer.set()


@pytest.fixture()
def home():
    """The process's queue, which forgets while the stand-in is still there."""
    yield source_tiles._home
    source_tiles.forget()


def until(happened) -> None:
    """Wait for what another thread is about to do."""
    deadline = time.monotonic() + 30
    while not happened():
        assert time.monotonic() < deadline, "it did not happen within 30 s"
        time.sleep(0.002)


def askers_of(home, tile: Tile) -> int:
    """How many runs wait for a tile."""
    want = home._rules._host(photo()).wants.get((DIGEST, tile))
    return len(want.runs) if want else 0


class TestARun:
    def test_it_gets_its_tiles_each_is_kept_and_none_is_asked_for_again(self, home, service):
        begun = home.begin(photo(), ONE, row(50))
        assert (begun.here, begun.none, begun.new, begun.refused) == ({}, (), tuple(row(50)), None)
        assert load(home, begun) == Came(dict.fromkeys(row(50), HELD))
        assert sorted(tile.x for tile in service.asked) == list(range(50))
        assert tile_store.held(DIGEST, row(50)) == dict.fromkeys(row(50), HELD)
        assert picture_of(DIGEST, Tile(18, 7, 0)) == (PICTURE.data, "jpg")

        again = home.begin(photo(), TWO, row(50))
        assert again.run is None and again.new == () and again.here == dict.fromkeys(row(50), HELD)
        assert len(service.asked) == 50

    def test_a_tile_is_not_asked_for_on_its_last_day_and_is_once_its_days_are_over(self, home, service):
        last_day, over = row(2)
        for tile, ago in ((last_day, KEPT_S - 60), (over, KEPT_S + 60)):
            tile_store.keep(DIGEST, tile, PICTURE.data, PICTURE.ext)
            fetched_ago(DIGEST, [tile], ago)
        begun = home.begin(photo(), ONE, row(2))
        assert begun.here == {last_day: HELD} and begun.new == (over,)
        assert load(home, begun) == Came({over: HELD})
        assert service.asked == [over]
        assert home.begin(photo(), TWO, row(2)).here == dict.fromkeys(row(2), HELD)

    def test_those_that_came_since_it_began_send_no_request(self, home, service):
        begun = home.begin(photo(per_day=8), ONE, row(8))
        for tile in row(8):
            tile_store.keep(DIGEST, tile, b"a picture", "jpg")
        assert load(home, begun).here == dict.fromkeys(row(8), HELD)
        assert service.asked == []
        assert home.begin(photo(per_day=8), ONE, row(8, y=1)).refused is None, "the day paid for them"

    def test_a_404_is_an_answer_that_no_store_keeps(self, home, service):
        service.answers[Tile(18, 0, 0)] = Answer(NONE)
        assert load(home, home.begin(photo(), ONE, row(1))) == Came(none=tuple(row(1)))
        assert not list(tile_store.root().rglob("*")), "a 404 left something on the disk"
        begun = home.begin(photo(), TWO, row(1))
        assert begun.none == tuple(row(1)) and begun.run is None
        assert len(service.asked) == 1

    def test_a_missing_tile_comes_with_what_was_answered(self, home, service):
        service.answers[Tile(18, 1, 0)] = Answer(REFUSED, status=403, words="403 Forbidden")
        came = load(home, home.begin(photo(), ONE, row(3)))
        assert came.missing == {Tile(18, 1, 0): "403 Forbidden"} and len(came.here) == 2 and came.over is None

    def test_the_day_and_a_pause_refuse_it_with_their_numbers(self, home, service):
        begun = home.begin(photo(per_day=3), ONE, row(5))
        assert begun.run is None and begun.new == tuple(row(5))
        assert begun.refused == Why("day", needed=5, left=3, per_day=3)
        busy = Tile(18, 0, 9)
        service.answers[busy] = Answer(REFUSED, status=429, words="429 Too Many Requests", wait_s=600)
        asked = Why(ASKED, words="429 Too Many Requests", minutes=10)
        assert load(home, home.begin(photo(), TWO, [busy])).over == asked
        assert home.begin(photo(), ONE, row(5)).refused == asked
        assert service.asked == [busy]

    def test_a_tile_that_cannot_be_written_ends_it_with_the_systems_words(self, home, service, monkeypatch):
        def full(*_):
            raise TileNotKept("No space left on device")

        monkeypatch.setattr(tile_store, "keep", full)
        came = load(home, home.begin(photo(), ONE, row(40)))
        assert came.over == Why(DISK, words="No space left on device") and not came.here
        assert len(service.asked) <= 4, "it asked for more"

    def test_it_tries_again_by_itself_and_goes_on(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_rules, "AGAIN_AFTER_S", (0.05, 0.05))
        tile = Tile(18, 0, 0)
        service.answers[tile] = [Answer(UNANSWERED, words="no answer")] * 2
        assert load(home, home.begin(photo(), ONE, row(2))) == Came(dict.fromkeys(row(2), HELD))
        assert service.asked.count(tile) == 3

    def test_one_nobody_asks_about_ends_by_itself(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_rules, "LEFT_BEHIND_S", 0.05)
        begun = home.begin(photo(), ONE, row(3))

        def is_over() -> bool:
            with home._lock:
                return home._rules.run(begun.run).over is not None

        until(is_over)
        assert home.ask(begun.run, row(3)) == Came(over=Why(LEFT))
        assert service.asked == []

    def test_one_that_is_not_known_was_left_behind_and_a_wrong_ask_is_refused(self, home, service):
        assert home.ask("another", row(1)) == Came(over=Why(LEFT))
        home.end("another")
        begun = home.begin(photo(), ONE, row(20))
        with pytest.raises(DiscoveryError, match="at most 16 tiles waiting") as refused:
            home.ask(begun.run, row(17))
        assert refused.value.status == 400


class TestTilesThatComeWithCurio:
    """They are in a zip in the folder of the photo's source."""

    def test_a_run_of_them_has_them_all_whatever_the_day_or_the_service_says(self, home, service, tmp_path):
        """It asks for none, and takes nothing of the person's day, here one
        tile, nor waits for a service that asked for a pause."""
        ours, busy = photo(ship(tmp_path, DIGEST, row(8) + row(8, y=1)), per_day=1), Tile(18, 0, 9)
        assert home.begin(ours, ONE, row(8)) == Begun(DIGEST, here=dict.fromkeys(row(8), UNPACKED))
        assert picture_of(DIGEST, Tile(18, 7, 0)) == (SHIPPED.data, "png")

        service.answers[busy] = Answer(REFUSED, status=429, words="429 Too Many Requests", wait_s=600)
        asked = Why(ASKED, words="429 Too Many Requests", minutes=10)
        assert load(home, home.begin(ours, ONE, [busy])).over == asked, "the day paid for the others"
        assert home.begin(ours, TWO, row(1, y=2)).refused == asked
        assert home.begin(ours, TWO, row(8, y=1)) == Begun(DIGEST, here=dict.fromkeys(row(8, y=1), UNPACKED))
        assert service.asked == [busy]

    def test_a_run_of_others_too_asks_for_those_alone(self, home, service, tmp_path):
        begun = home.begin(photo(ship(tmp_path, DIGEST, row(3))), ONE, row(5))
        assert (begun.here, begun.new) == (dict.fromkeys(row(3), UNPACKED), tuple(row(5)[3:]))
        assert load(home, begun) == Came(dict.fromkeys(row(5)[3:], HELD))
        assert sorted(tile.x for tile in service.asked) == [3, 4]

    def test_one_whose_days_are_over_goes_like_any_other_and_the_next_run_has_it_again(self, home, service, tmp_path):
        ours = photo(ship(tmp_path, DIGEST, row(1)))
        home.begin(ours, ONE, row(1))
        fetched_ago(DIGEST, row(1), KEPT_S + tile_store.LATE_S + 60)
        assert tile_store.sweep() == 1 and tile_store.count(DIGEST) == (0, 0)
        assert home.begin(ours, ONE, row(1)) == Begun(DIGEST, here={Tile(18, 0, 0): UNPACKED})
        assert tile_store.count(DIGEST) == (1, UNPACKED.size) and service.asked == []

    def test_a_full_disk_leaves_them_to_be_asked_for(self, home, service, tmp_path, monkeypatch):
        """Which ends the run as it ends any other, in the system's words."""
        def full(*_):
            raise TileNotKept("No space left on device")

        monkeypatch.setattr(tile_store, "keep", full)
        begun = home.begin(photo(ship(tmp_path, DIGEST, row(2))), ONE, row(2))
        assert (begun.here, begun.new) == ({}, tuple(row(2)))
        assert load(home, begun).over == Why(DISK, words="No space left on device")


class Blocked(BaseException):
    """An error no thread expects, as the tests' network guard raises."""


class TestTheThreads:
    def test_they_start_at_the_first_tile_to_ask_for_and_end_with_the_process(self, service):
        home = tile_home.Home()
        tile_store.keep(DIGEST, Tile(18, 0, 0), b"a picture", "jpg")
        home.begin(photo(), ONE, row(1))
        assert (home._worker, home._senders) == (None, 0)
        assert load(home, home.begin(photo(), ONE, row(2))) == Came({Tile(18, 1, 0): HELD})
        assert home._senders == 1
        ours = [thread for thread in threading.enumerate() if thread.name.startswith("map tiles")]
        assert home._worker in ours and all(thread.daemon for thread in ours)

    def test_as_many_requests_are_out_at_once_as_the_service_takes(self, home, service):
        service.may_answer.clear()
        begun = home.begin(photo(), ONE, row(6))
        with ThreadPoolExecutor() as callers:
            loading = callers.submit(load, home, begun)
            until(lambda: len(service.asked) == 4)
            time.sleep(0.05)
            assert len(service.asked) == 4, "a fifth request went out"
            service.may_answer.set()
            assert loading.result(30) == Came(dict.fromkeys(row(6), HELD))

    def two_runs(self, home, monkeypatch) -> tuple[list[str], list[int]]:
        """Two runs of one tile each, of a service that takes one request at
        once, whose calls wait for as long as it takes. And how many tiles were
        asked for, each time the worker looked."""
        monkeypatch.setattr(tile_home, "ASK_S", 60)
        looked, hand_out = [], home._hand_out

        def looks():
            looked.append(len(home._rules._host(photo()).wants))
            return hand_out()

        monkeypatch.setattr(home, "_hand_out", looks)
        return [home.begin(photo(at_once=1), asker, [tile]).run for asker, tile in zip((ONE, TWO), row(2))], looked

    def test_a_place_that_a_request_leaves_goes_to_the_next_at_once(self, home, service, monkeypatch):
        first, second = row(2)
        runs, looked = self.two_runs(home, monkeypatch)
        service.may_answer.clear()
        with ThreadPoolExecutor() as callers:
            asks = [callers.submit(home.ask, runs[0], [first])]
            until(lambda: service.asked)
            asks.append(callers.submit(home.ask, runs[1], [second]))
            until(lambda: 2 in looked)
            service.may_answer.set()
            assert [each.result(30) for each in asks] == [Came({first: HELD}), Came({second: HELD})]

    def test_so_does_the_place_of_a_tile_that_is_here_after_all(self, home, service, monkeypatch):
        first, second = row(2)
        runs, looked = self.two_runs(home, monkeypatch)
        tile_store.keep(DIGEST, first, PICTURE.data, PICTURE.ext)
        looks, may_look, held = threading.Event(), threading.Event(), tile_store.held

        def slow(*given):
            looks.set()
            assert may_look.wait(30)
            return held(*given)

        monkeypatch.setattr(tile_store, "held", slow)
        with ThreadPoolExecutor() as callers:
            asks = [callers.submit(home.ask, runs[0], [first])]
            assert looks.wait(30)
            asks.append(callers.submit(home.ask, runs[1], [second]))
            until(lambda: 2 in looked)
            may_look.set()
            assert [each.result(30) for each in asks] == [Came({first: HELD}), Came({second: HELD})]
        assert service.asked == [second]

    @pytest.mark.parametrize("mistake, ends", [
        (RuntimeError("a mistake of ours"), 0), (Blocked("no network here"), 3),
    ])
    def test_a_place_is_freed_whatever_its_request_ends_with(self, service, monkeypatch, mistake, ends):
        """And a mistake ends no thread, which goes on to the next tile. One
        that did end is replaced."""
        home, ended = tile_home.Home(), []
        monkeypatch.setattr(threading, "excepthook", lambda thread: ended.append(thread.exc_value))
        monkeypatch.setattr(tile_rules, "AGAIN_AFTER_S", ())
        service.answers.update(dict.fromkeys(row(3), mistake))
        came = load(home, home.begin(photo(at_once=1), ONE, row(4)))
        assert came == Came({Tile(18, 3, 0): HELD}, missing=dict.fromkeys(row(3), "no answer"))
        until(lambda: len(ended) >= ends)
        assert ended == [mistake] * ends

    def fails_once(self, home, monkeypatch, mistake) -> None:
        """Have the worker's first look at a tile that is asked for end with
        *mistake*."""
        mistakes, hand_out = [mistake], home._hand_out

        def looks():
            if mistakes and home._rules._host(photo()).wants:
                raise mistakes.pop()
            return hand_out()

        monkeypatch.setattr(home, "_hand_out", looks)

    def test_the_worker_goes_on_by_itself_after_a_mistake(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_home, "ASK_S", 60)
        monkeypatch.setattr(tile_home, "WORKS_AGAIN_S", 0.05)
        self.fails_once(home, monkeypatch, RuntimeError("a mistake of ours"))
        begun = home.begin(photo(), ONE, row(1))
        with ThreadPoolExecutor() as callers:
            assert callers.submit(home.ask, begun.run, row(1)).result(30) == Came({Tile(18, 0, 0): HELD})

    def test_a_worker_that_died_is_replaced_at_the_next_ask(self, home, service, monkeypatch):
        monkeypatch.setattr(threading, "excepthook", lambda _: None)
        monkeypatch.setattr(tile_home, "ASK_S", 0.05)
        self.fails_once(home, monkeypatch, Blocked("no network here"))
        begun = home.begin(photo(), ONE, row(1))
        assert home.ask(begun.run, row(1)) == Came()
        until(lambda: not home._worker.is_alive())
        monkeypatch.setattr(tile_home, "ASK_S", 60)
        with ThreadPoolExecutor() as callers:
            assert callers.submit(home.ask, begun.run, []).result(30) == Came({Tile(18, 0, 0): HELD})


class TestTheCallsWait:
    def test_a_runs_call_is_answered_when_a_tile_comes_and_with_nothing_when_none_does(
        self, home, service, monkeypatch,
    ):
        monkeypatch.setattr(tile_home, "ASK_S", 0.05)
        service.may_answer.clear()
        begun = home.begin(photo(), ONE, row(1))
        assert home.ask(begun.run, row(1)) == Came()
        monkeypatch.setattr(tile_home, "ASK_S", 60)
        started = time.monotonic()
        with ThreadPoolExecutor() as callers:
            waits = callers.submit(home.ask, begun.run, [])
            service.may_answer.set()
            assert waits.result(30) == Came({Tile(18, 0, 0): HELD})
        assert home.ask(begun.run, []) == Came()  # it waits for none
        assert time.monotonic() - started < 30

    def test_a_call_that_brings_nothing_says_why_the_tiles_are_held_back(self, home, service, monkeypatch):
        first, second = row(2)
        begun = home.begin(photo(per_minute=1), ONE, [first, second])
        assert home.ask(begun.run, [first, second]) == Came({first: HELD})
        monkeypatch.setattr(tile_home, "ASK_S", 0.05)
        assert home.ask(begun.run, []) == Came(held_back=Why(tile_rules.FULL, per_minute=1))
        assert service.asked == [first]

    def test_the_first_tile_that_comes_answers_a_runs_call_whatever_else_is_out(self, home, service, monkeypatch):
        quick, slow = row(2)
        monkeypatch.setattr(tile_home, "ASK_S", 60)
        monkeypatch.setattr(tile_home, "fetch", lambda *asked: PICTURE if quick in asked else service(*asked))
        service.may_answer.clear()
        begun = home.begin(photo(), ONE, [quick, slow])
        with ThreadPoolExecutor() as callers:
            assert callers.submit(home.ask, begun.run, [quick, slow]).result(30) == Came({quick: HELD})
            service.may_answer.set()
            assert callers.submit(home.ask, begun.run, []).result(30) == Came({slow: HELD})

    def test_a_tile_that_is_on_its_way_is_kept_though_its_run_ended(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_home, "ASK_S", 0.05)
        service.may_answer.clear()
        begun = home.begin(photo(), ONE, row(1))
        assert home.ask(begun.run, row(1)) == Came()
        until(lambda: service.asked)
        home.end(begun.run)
        service.may_answer.set()
        until(lambda: tile_store.held(DIGEST, row(1)))
        assert service.asked == row(1)

    def test_a_tile_several_ask_for_at_once_sends_one_request(self, home, service):
        tile = Tile(18, 0, 0)
        service.may_answer.clear()
        begun = [home.begin(photo(), asker, [tile]) for asker in (ONE, ONE, TWO)]
        with ThreadPoolExecutor() as callers:
            runs = [callers.submit(load, home, each) for each in begun]
            until(lambda: askers_of(home, tile) == 3)
            service.may_answer.set()
            assert [run.result(30) for run in runs] == [Came({tile: HELD})] * 3
        assert service.asked == [tile]

    def test_no_lock_is_held_while_a_request_is_out_a_tile_is_written_or_a_caller_waits(
        self, home, service, monkeypatch,
    ):
        seen = set()

        def is_free() -> bool:
            free = home._lock.acquire(timeout=5)
            if free:
                home._lock.release()
            return free

        def watched(name, work):
            def looked_at(*given, **named):
                seen.add((name, is_free()))
                return work(*given, **named)

            return looked_at

        monkeypatch.setattr(tile_home, "fetch", watched("a request", service))
        monkeypatch.setattr(tile_store, "keep", watched("a write", tile_store.keep))
        monkeypatch.setattr(tile_store, "held", watched("a look", tile_store.held))
        load(home, home.begin(photo(), ONE, row(2)))
        assert seen == {("a request", True), ("a write", True), ("a look", True)}

        service.may_answer.clear()
        begun = home.begin(photo(), ONE, row(1, y=6))
        with ThreadPoolExecutor() as callers:
            waits = callers.submit(load, home, begun)
            until(lambda: len(service.asked) == 3)
            assert is_free(), "a caller that waits holds the lock"
            service.may_answer.set()
            assert waits.result(30) == Came(dict.fromkeys(row(1, y=6), HELD))


class TestForgetting:
    def test_it_answers_all_who_wait_and_remembers_nothing(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_home, "ASK_S", 60)
        gone, waits = row(2)
        few = photo(per_day=2)
        service.answers[gone] = Answer(NONE)
        assert load(home, home.begin(few, ONE, [gone])) == Came(none=(gone,))
        service.may_answer.clear()
        begun = [home.begin(few, asker, [waits]).run for asker in (ONE, TWO)]
        with ThreadPoolExecutor() as callers:
            asks = [callers.submit(home.ask, run, [waits]) for run in begun]
            until(lambda: askers_of(home, waits) == 2 and len(service.asked) == 2)
            home.forget()
            assert [each.result(30) for each in asks] == [Came(over=Why(ENDED))] * 2
        assert home.ask(begun[0], []) == Came(over=Why(LEFT))
        again = home.begin(few, ONE, [waits, gone])
        assert again.new == (waits, gone) and again.refused is None, "the 404 or the day was remembered"

    def test_it_forgets_a_pause(self, home, service):
        service.answers[Tile(18, 0, 0)] = Answer(REFUSED, status=429, words="429 Too Many Requests", wait_s=600)
        assert load(home, home.begin(photo(), ONE, row(1))).over.code == ASKED
        assert home.begin(photo(), ONE, row(1, y=1)).refused.code == ASKED
        home.forget()
        assert load(home, home.begin(photo(), ONE, row(1, y=1))) == Came({Tile(18, 0, 1): HELD})

    def test_what_a_request_still_out_brings_is_not_kept(self, home, service):
        service.may_answer.clear()
        begun = home.begin(photo(), ONE, row(1))
        with ThreadPoolExecutor() as callers:
            callers.submit(home.ask, begun.run, row(1))
            until(lambda: service.asked)
            home.forget()
            service.may_answer.set()
        until(lambda: home._handed == 0)
        assert not list(tile_store.root().rglob("*.jpg"))


# -- one request --------------------------------------------------------------


def a_png(size: int = 256) -> bytes:
    """The start of a PNG of *size* by *size* pixels, which is all that is read."""
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + size.to_bytes(4, "big") * 2 + bytes(100)


@pytest.fixture()
def curios_own(monkeypatch):
    """Curio's own transport, whose names resolve and which reaches no host."""
    monkeypatch.setattr(tile_home, "build_transport", transport.HttpDiscoveryTransport)
    monkeypatch.setattr(egress_policy, "_default_resolver", lambda _host: ["93.184.216.34"])


@pytest.fixture()
def answers(curios_own, monkeypatch):
    """What the transport gets for each request, a status, the headers and the
    pieces of the body, and the addresses it asked."""
    script, asked = [], []

    def request_fn(_method, url, **_):
        asked.append(url)
        status, headers, body = script.pop(0)
        return status, headers, headers.get("Location"), iter(body)

    monkeypatch.setattr(egress, "_default_stream_request", request_fn)
    return script, asked


class TestOneRequest:
    TILE = Tile(18, 5, 6)

    def test_it_asks_the_tiles_address_as_curio_on_its_host_for_15_s_and_4_bytes_a_pixel(self, monkeypatch):
        asked = []

        class Records:
            def download(self, url, sink, **given):
                asked.append((url, given))
                sink(a_png())

        monkeypatch.setattr(tile_home, "build_transport", Records)
        assert tile_home.fetch(photo(), self.TILE) == Fetched(a_png(), "png")
        ((url, given),) = asked
        assert url == "https://maps.example.org/18/5/6"
        assert (given["deadline_s"], given["own_host"], given["max_bytes"]) == (15, True, 262_144)
        assert given["headers"]["User-Agent"].startswith("Curio")

    @pytest.mark.parametrize("failure, answer", [
        (answered("https://maps.example.org/", 404), Answer(NONE)),
        (answered("https://maps.example.org/", 404, {"Retry-After": "60"}), Answer(NONE)),
        (answered("https://maps.example.org/", 503, {"retry-after": "60"}),
         Answer(REFUSED, status=503, words="503 Service Unavailable", wait_s=60)),
        (answered("https://maps.example.org/", 429), Answer(REFUSED, status=429, words="429 Too Many Requests")),
        (answered("https://maps.example.org/", 408), Answer(REFUSED, status=408, words="408 Request Timeout")),
        (answered("https://maps.example.org/", 302), Answer(REFUSED, status=302, words="302 Found")),
        (answered("https://maps.example.org/", 599), Answer(REFUSED, status=599, words="599")),
        (DiscoveryTransportError("slow", unanswered=True, timed_out=True),
         Answer(UNANSWERED, words="no answer in 15 seconds")),
        (DiscoveryTransportError("reset by peer", unanswered=True), Answer(UNANSWERED, words="no answer")),
        (egress.EgressRefused("the host does not resolve"), Answer(UNANSWERED, words="the host does not resolve")),
        (DownloadTooLarge("the response declares 9 GB"), Answer(REFUSED, words="the response declares 9 GB")),
    ])
    def test_what_comes_instead_is_told_by_its_kind_and_status(self, monkeypatch, failure, answer):
        class Fails:
            def download(self, *_, **__):
                raise failure

        monkeypatch.setattr(tile_home, "build_transport", Fails)
        assert tile_home.fetch(photo(), self.TILE) == answer

    def test_a_refusal_is_known_before_its_page_is_read(self, answers):
        def page():
            pytest.fail("the page of a refusal was read")
            yield b""

        script, _asked = answers
        script.append((503, {"Retry-After": "120", "Content-Type": "text/html"}, page()))
        assert tile_home.fetch(photo(), self.TILE) == Answer(
            REFUSED, status=503, words="503 Service Unavailable", wait_s=120)

    @pytest.mark.parametrize("body, words", [
        (b'{"error": {"code": 400, "message": "Unable to complete operation."}}', "Unable to complete operation."),
        (b"", "its answer is empty"),
        (a_png(512), "its picture is 512 by 512 pixels, not 256 by 256"),
    ])
    def test_an_answer_that_is_no_tile_is_refused_in_the_services_words(self, answers, body, words):
        script, _asked = answers
        script.append((200, {"Content-Type": "image/png"}, [body]))
        assert tile_home.fetch(photo(), self.TILE) == Answer(REFUSED, words=words)

    def test_a_redirect_is_followed_on_the_host_and_not_to_another(self, answers):
        script, asked = answers
        script += [(302, {"Location": "/moved/18/5/6"}, []), (200, {}, [a_png()])]
        assert tile_home.fetch(photo(), self.TILE) == Fetched(a_png(), "png")
        assert asked == ["https://maps.example.org/18/5/6", "https://maps.example.org/moved/18/5/6"]
        script.append((302, {"Location": "https://elsewhere.example.org/18/5/6"}, []))
        assert tile_home.fetch(photo(), self.TILE) == Answer(REFUSED, status=302, words="302 Found")
        assert len(asked) == 3

    def test_an_answer_cut_short_is_no_answer_and_never_enters_the_store(self, home, curios_own, monkeypatch):
        cut = b"HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: 5000\r\n\r\n" + a_png()
        monkeypatch.setattr(egress, "_session_request", lambda *_, **__: peers.as_urllib3_reads(cut))
        monkeypatch.setattr(tile_rules, "AGAIN_AFTER_S", ())
        assert tile_home.fetch(photo(), self.TILE) == Answer(UNANSWERED, words="no answer")
        came = load(home, home.begin(photo(), ONE, [self.TILE]))
        assert came.missing == {self.TILE: "no answer"} and came.over is None
        assert not list(tile_store.root().rglob("*"))

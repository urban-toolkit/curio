"""The queue at work in the home process (``tile_home.py``): its threads, the calls
that wait, what is kept, and what a service's answer is taken for. The service
is a stand-in that answers at once, or once it is told to. In what order tiles
are sent for and when, ``test_source_tiles_rules.py`` checks on a clock of its
own.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import egress_policy
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.discovery.application import source_tiles, tile_home, tile_rules
from utk_curio.backend.app.discovery.application.tile_answers import Came, Shown
from utk_curio.backend.app.discovery.application.tile_home import Photo, Picture
from utk_curio.backend.app.discovery.application.tile_rules import (
    DISK, ENDED, FAILED, LATE, LEFT, NONE, REFUSED, UNANSWERED, Answer, Service, Why,
)
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, DownloadTooLarge
from utk_curio.backend.app.discovery.infrastructure import tile_store, transport
from utk_curio.backend.app.discovery.infrastructure.tile_store import TileNotKept
from utk_curio.backend.app.discovery.infrastructure.transport import DiscoveryTransportError, answered
from utk_curio.backend.tests._support import peers
from utk_curio.backend.tests._support.tile_service import HELD, PICTURE, StandIn, load
from utk_curio.common.tile_grid import Tile

ONE, TWO = Asker("account:1", False), Asker("account:2", False)

#: The folder of the store the photo's tiles are in.
DIGEST = "ab" * 32


def photo(**limits) -> Photo:
    numbers = {"at_once": 4, "per_minute": 600, "per_day": 20_000, **limits}
    return Photo(
        digest=DIGEST, service=Service("maps.example.org", **numbers), name="Example WMS", size=256,
        address=lambda tile: f"https://maps.example.org/{tile.tile_id}",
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
    """How many runs and maps wait for a tile."""
    want = home._rules._host(photo()).wants.get((DIGEST, tile))
    return len(want.runs) + len(want.maps) if want else 0


class TestARun:
    def test_it_gets_its_tiles_each_is_kept_and_none_is_asked_for_again(self, home, service):
        begun = home.begin(photo(), ONE, row(50))
        assert (begun.here, begun.none, begun.new, begun.refused) == ({}, (), tuple(row(50)), None)
        assert load(home, begun) == Came(dict.fromkeys(row(50), HELD))
        assert sorted(tile.x for tile in service.asked) == list(range(50))
        assert tile_store.held(DIGEST, row(50)) == dict.fromkeys(row(50), HELD)
        assert tile_store.read(DIGEST, Tile(18, 7, 0)) == (PICTURE.data, "jpg")

        again = home.begin(photo(), TWO, row(50))
        assert again.run is None and again.new == () and again.here == dict.fromkeys(row(50), HELD)
        assert len(service.asked) == 50

    def test_a_tile_that_is_here_is_never_asked_for_however_old(self, home, service):
        tile_store.keep(DIGEST, Tile(18, 0, 0), b"a picture", "jpg")
        (path,) = tile_store.root().rglob("*.jpg")
        os.utime(path, (0, 0))
        begun = home.begin(photo(), ONE, row(2))
        assert begun.here == {Tile(18, 0, 0): HELD} and begun.new == (Tile(18, 1, 0),)
        load(home, begun)
        assert service.asked == [Tile(18, 1, 0)]

    def test_one_that_came_since_it_began_sends_no_request(self, home, service):
        begun = home.begin(photo(per_day=1), ONE, row(1))
        tile_store.keep(DIGEST, Tile(18, 0, 0), b"a picture", "jpg")
        assert load(home, begun).here == {Tile(18, 0, 0): HELD}
        assert service.asked == []
        assert home.begin(photo(per_day=1), ONE, row(1, y=1)).refused is None, "the day paid for it"

    def test_a_404_is_an_answer_that_no_store_keeps(self, home, service):
        service.answers[Tile(18, 0, 0)] = Answer(NONE)
        assert load(home, home.begin(photo(), ONE, row(1))) == Came(none=tuple(row(1)))
        assert not list(tile_store.root().rglob("*")), "a 404 left something on the disk"
        begun = home.begin(photo(), TWO, row(1))
        assert begun.none == tuple(row(1)) and begun.run is None
        assert home.picture(photo(), TWO, Tile(18, 0, 0)) == Shown(DIGEST, none=True)
        assert len(service.asked) == 1

    def test_a_missing_tile_comes_with_what_was_answered(self, home, service):
        service.answers[Tile(18, 1, 0)] = Answer(REFUSED, status=403, words="403 Forbidden")
        came = load(home, home.begin(photo(), ONE, row(3)))
        assert came.missing == {Tile(18, 1, 0): "403 Forbidden"} and len(came.here) == 2 and came.over is None

    def test_the_day_and_a_pause_refuse_it_with_their_numbers(self, home, service):
        begun = home.begin(photo(per_day=3), ONE, row(5))
        assert begun.run is None and begun.new == tuple(row(5))
        assert begun.refused == Why("day", needed=5, left=3, per_day=3)
        service.answers[Tile(18, 0, 9)] = Answer(REFUSED, status=429, words="429 Too Many Requests", wait_s=600)
        home.picture(photo(), TWO, Tile(18, 0, 9))
        assert home.begin(photo(), ONE, row(5)).refused == Why("asked", words="429 Too Many Requests", minutes=10)
        assert service.asked == [Tile(18, 0, 9)]

    def test_a_tile_that_cannot_be_written_ends_it_with_the_systems_words(self, home, service, monkeypatch):
        def full(*_):
            raise TileNotKept("No space left on device")

        monkeypatch.setattr(tile_store, "keep", full)
        why = Why(DISK, words="No space left on device")
        came = load(home, home.begin(photo(), ONE, row(40)))
        assert came.over == why and not came.here
        assert len(service.asked) <= 3, "it asked for more"
        assert home.picture(photo(), TWO, Tile(18, 0, 5)).why == why

    def test_it_tries_again_by_itself_and_goes_on(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_rules, "AGAIN_AFTER_S", (0.05, 0.05))
        tile = Tile(18, 0, 0)
        service.answers[tile] = Answer(UNANSWERED, words="no answer")
        with ThreadPoolExecutor() as callers:
            loading = callers.submit(load, home, home.begin(photo(), ONE, row(2)))
            until(lambda: service.asked.count(tile) == 2)
            del service.answers[tile]
            assert loading.result(30) == Came(dict.fromkeys(row(2), HELD))
        assert service.asked.count(tile) == 3

    def test_one_nobody_asks_about_ends_by_itself(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_rules, "LEFT_BEHIND_S", 0.05)
        begun = home.begin(photo(), ONE, row(3))
        until(lambda: not home.names(DIGEST, Tile(18, 0, 0).file_id))
        assert home.ask(begun.run, row(3)) == Came(over=Why(LEFT))
        assert service.asked == []

    def test_one_that_is_not_known_was_left_behind_and_a_wrong_ask_is_refused(self, home, service):
        assert home.ask("another", row(1)) == Came(over=Why(LEFT))
        home.end("another")
        begun = home.begin(photo(), ONE, row(20))
        with pytest.raises(DiscoveryError, match="at most 16 tiles waiting") as refused:
            home.ask(begun.run, row(17))
        assert refused.value.status == 400


class TestTheCallsWait:
    def test_a_runs_call_is_answered_with_nothing_when_nothing_comes(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_home, "ASK_S", 0.05)
        service.may_answer.clear()
        begun = home.begin(photo(), ONE, row(1))
        assert home.ask(begun.run, row(1)) == Came()
        service.may_answer.set()
        monkeypatch.setattr(tile_home, "ASK_S", 30)
        assert home.ask(begun.run, []) == Came({Tile(18, 0, 0): HELD})
        assert home.ask(begun.run, []) == Came()  # at once: it waits for none

    def test_a_maps_call_is_answered_late_and_the_tile_is_kept_when_it_comes(self, home, service, monkeypatch):
        monkeypatch.setattr(tile_home, "PICTURE_S", 0.05)
        service.may_answer.clear()
        assert home.picture(photo(), ONE, Tile(18, 0, 0)) == Shown(DIGEST, why=Why(LATE))
        service.may_answer.set()
        until(lambda: tile_store.held(DIGEST, row(1)))
        assert service.asked == row(1)

    def test_a_tile_that_failed_says_so_to_a_map(self, home, service):
        service.answers[Tile(18, 0, 0)] = Answer(UNANSWERED, words="no answer in 15 seconds")
        for _ in range(2):
            assert home.picture(photo(), ONE, Tile(18, 0, 0)).why == Why(FAILED, words="no answer in 15 seconds")
        assert len(service.asked) == 1

    def test_a_tile_several_ask_for_at_once_sends_one_request(self, home, service):
        tile = Tile(18, 0, 0)
        service.may_answer.clear()
        begun = [home.begin(photo(), asker, [tile]) for asker in (ONE, TWO)]
        with ThreadPoolExecutor() as callers:
            runs = [callers.submit(load, home, each) for each in begun]
            maps = [callers.submit(home.picture, photo(), asker, tile) for asker in (ONE, TWO)]
            until(lambda: askers_of(home, tile) == 4)
            service.may_answer.set()
            assert [run.result(30) for run in runs] == [Came({tile: HELD})] * 2
            assert [shown.result(30) for shown in maps] == [Shown(DIGEST, held=HELD)] * 2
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
        with ThreadPoolExecutor() as callers:
            run = home.begin(photo(), ONE, row(1, y=6)).run
            waits = [
                callers.submit(home.picture, photo(), ONE, Tile(18, 0, 5)),
                callers.submit(home.ask, run, row(1, y=6)),
            ]
            until(lambda: len(service.asked) == 4)
            assert is_free(), "a caller that waits holds the lock"
            service.may_answer.set()
            assert waits[0].result(30) == Shown(DIGEST, held=HELD)
            assert waits[1].result(30) == Came(dict.fromkeys(row(1, y=6), HELD))


class Blocked(BaseException):
    """An error no thread expects, as the tests' network guard raises."""


class TestAPlaceIsFreed:
    @pytest.mark.parametrize("mistake", [RuntimeError("a mistake of ours"), Blocked("no network here")])
    def test_whatever_a_request_ends_with(self, home, service, monkeypatch, mistake):
        monkeypatch.setattr(threading, "excepthook", lambda _: None)
        service.answers.update(dict.fromkeys(row(3), mistake))
        one = photo(at_once=1)
        for tile in row(3):
            assert home.picture(one, ONE, tile).why == Why(FAILED, words="no answer")
        assert home.picture(one, ONE, Tile(18, 9, 9)).held == HELD

    def test_the_worker_goes_on_after_a_mistake(self, home, service, monkeypatch):
        hand_out, mistakes = home._hand_out, [RuntimeError("a mistake of ours")]

        def fails_once():
            if mistakes:
                raise mistakes.pop()
            return hand_out()

        monkeypatch.setattr(tile_home, "WORKS_AGAIN_S", 0.05)
        monkeypatch.setattr(home, "_hand_out", fails_once)
        assert home.picture(photo(), ONE, Tile(18, 0, 0)).held == HELD
        assert not mistakes


class TestForgetting:
    def test_it_answers_all_who_wait_and_remembers_nothing(self, home, service):
        gone, waits = Tile(18, 0, 0), Tile(18, 1, 0)
        few = photo(per_day=2)
        service.answers[gone] = Answer(NONE)
        assert home.picture(few, ONE, gone).none
        service.may_answer.clear()
        begun = home.begin(few, ONE, [waits, Tile(18, 2, 0)])
        with ThreadPoolExecutor() as callers:
            run = callers.submit(home.ask, begun.run, [waits])
            shown = callers.submit(home.picture, few, TWO, Tile(18, 0, 5))
            until(lambda: len(service.asked) == 3)
            home.forget()
            assert run.result(30).over == Why(ENDED)
            assert shown.result(30).why == Why(LATE)
        assert home.ask(begun.run, []).over == Why(LEFT)
        again = home.begin(few, ONE, [waits, gone])
        assert again.new == (waits, gone) and again.refused is None, "the 404 or the day was remembered"

    def test_it_forgets_a_pause(self, home, service):
        service.answers[Tile(18, 0, 0)] = Answer(REFUSED, status=429, words="429 Too Many Requests", wait_s=600)
        assert home.picture(photo(), ONE, Tile(18, 0, 0)).why.code == "asked"
        assert home.picture(photo(), ONE, Tile(18, 1, 0)).why.code == "asked"
        home.forget()
        assert home.picture(photo(), ONE, Tile(18, 1, 0)).held == HELD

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

    def test_it_waits_for_a_tile_that_is_being_written(self, home, service, monkeypatch):
        writes, may_end, keep = threading.Event(), threading.Event(), tile_store.keep

        def slow(*given):
            writes.set()
            assert may_end.wait(30)
            return keep(*given)

        monkeypatch.setattr(tile_store, "keep", slow)
        begun = home.begin(photo(), ONE, row(1))
        with ThreadPoolExecutor() as callers:
            callers.submit(home.ask, begun.run, row(1))
            assert writes.wait(30)
            forgets = callers.submit(home.forget)
            time.sleep(0.05)
            assert not forgets.done()
            may_end.set()
            forgets.result(30)
            assert tile_store.held(DIGEST, row(1)), "it returned before the tile was written"


def test_the_sweep_leaves_what_an_open_run_is_about(home, service, monkeypatch):
    here, new, another = row(3)
    for tile in (here, another):
        tile_store.keep(DIGEST, tile, b"a picture", "jpg")
    begun = home.begin(photo(), ONE, [here, new])
    for path in tile_store.root().rglob("*.jpg"):
        os.utime(path, (0, 0))  # long since anybody used them
    monkeypatch.setattr(tile_store, "cap_bytes", lambda: 0)
    assert source_tiles.sweep() == 1
    assert [path.stem for path in tile_store.root().rglob("*.jpg")] == [here.file_id]
    home.end(begun.run)
    assert source_tiles.sweep() == 1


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
        assert tile_home.fetch(photo(), self.TILE) == Picture(a_png(), "png")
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
        assert tile_home.fetch(photo(), self.TILE) == Picture(a_png(), "png")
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

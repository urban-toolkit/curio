"""The calls for map tiles any backend process makes (``source_tiles.py``): the
same answers in the home process and from another one, what they refuse, the
signed route between the two, a recorded photo's tiles from the first call to
the store, and the timer of the sweep.

The process that is not home is the test's own thread, and home a server on
127.0.0.1 with that one route. What the queue does with a call,
``test_source_tiles_home.py`` checks.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from flask import Flask

from utk_curio.backend import config
from utk_curio.backend.app.collaboration.owner_calls import TOKEN_HEADER, OwnerCallFailed
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.discovery.application import source_tiles, tile_home
from utk_curio.backend.app.discovery.application.source_tiles import PhotoId
from utk_curio.backend.app.discovery.application.tile_answers import Begun, Came, Shown
from utk_curio.backend.app.discovery.application.tile_rules import (
    DAY, FAILED, LEFT, NONE, REFUSED, Answer, Service, Why,
)
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
from utk_curio.backend.tests._support import tile_sources
from utk_curio.backend.tests._support.tile_service import HELD, PICTURE, StandIn, load
from utk_curio.backend.tests.test_collaboration._processes import as_process, as_the_one_process
from utk_curio.backend.tests.test_discovery.conftest import write_source
from utk_curio.common import backend_processes
from utk_curio.common.tile_grid import Tile, tile_at, tile_of_id

#: The secret a start's backends show each other.
SECRET = "the start's own secret"

PHOTO = PhotoId("source.example.wms@1", "photo")
COOK_COUNTY = PhotoId("source.cookcounty.aerial-imagery-2025@1", "photo")
ONE, VISITOR = Asker("account:1", False), Asker("address:203.0.113.7", True)


def row(count: int, y: int = 0) -> list[Tile]:
    """So many of the photo's tiles side by side, on the row *y* from one in
    downtown Chicago."""
    first = tile_at(-87.63, 41.88, 18)
    return [Tile(18, first.x + x, first.y + y) for x in range(count)]


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    """The state folder of a Curio of this test's own, in a start of one
    process."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    as_the_one_process(monkeypatch)


@pytest.fixture()
def example(discovery_dir):
    """The example's source in a catalog of its own; called again, it has
    other limits."""
    def write(source: str = PHOTO.source, **changes) -> PhotoId:
        write_source(discovery_dir, source, tile_sources.photo_source(id=source.split("@")[0], **changes))
        return PhotoId(source, "photo")

    write()
    return write


@pytest.fixture()
def service(monkeypatch):
    stand_in = StandIn()
    monkeypatch.setattr(tile_home, "fetch", stand_in)
    yield stand_in
    stand_in.may_answer.set()
    source_tiles.forget()


class Home:
    """The home process as another one reaches it, in the threads that serve
    its calls. *calls* are the paths it was asked at."""

    def __init__(self) -> None:
        self.app = Flask("home")
        self.app.register_blueprint(source_tiles.source_tiles_bp)
        self.calls: list[str] = []
        self.here = threading.local()

    def __call__(self, environ, start_response):
        self.here.is_home = True
        self.calls.append(environ["PATH_INFO"])
        return self.app(environ, start_response)

    def is_this_thread(self, _environ=None) -> bool:
        return getattr(self.here, "is_home", False)


@pytest.fixture()
def home_elsewhere(monkeypatch):
    """This thread as the second of two processes, and the first, which is
    home, at the port the launcher names for it."""
    from werkzeug.serving import make_server

    home = Home()
    server = make_server("127.0.0.1", 0, home, threaded=True)
    thread = threading.Thread(target=server.serve_forever, name="home process", daemon=True)
    thread.start()
    as_process(monkeypatch, 1)
    monkeypatch.setenv("CURIO_BACKEND_PORTS", f"{server.server_port},{server.server_port + 1}")
    monkeypatch.setenv("CURIO_BACKEND_TOKEN", SECRET)
    monkeypatch.setattr(backend_processes, "is_home", home.is_this_thread)
    try:
        yield home
    finally:
        source_tiles.forget()  # so that no call it still answers waits
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


@pytest.fixture(params=["home", "another process"])
def anywhere(request):
    """The calls made in the home process, then from another one."""
    if request.param != "home":
        request.getfixturevalue("home_elsewhere")


class TestFromAnywhere:
    def test_a_run_gets_its_tiles_and_what_else_came_of_them(self, anywhere, example, service):
        tiles = row(20)
        service.answers = {
            tiles[3]: Answer(NONE), tiles[5]: Answer(REFUSED, status=403, words="403 Forbidden"),
        }
        begun = source_tiles.begin(PHOTO, ONE, [*tiles, tiles[0], tiles[7]])
        assert begun == Begun(begun.digest, run=begun.run, new=tuple(tiles)) and begun.run
        came = load(source_tiles, begun)
        here = dict.fromkeys((tile for tile in tiles if tile not in service.answers), HELD)
        assert came == Came(here, none=(tiles[3],), missing={tiles[5]: "403 Forbidden"})
        assert tile_store.read(begun.digest, tiles[0]) == (PICTURE.data, PICTURE.ext)

        again = source_tiles.begin(PHOTO, VISITOR, tiles)
        assert again == Begun(begun.digest, run=again.run, here=here, none=(tiles[3],), new=(tiles[5],))
        assert source_tiles.begin(PHOTO, ONE, tiles[:5]).run is None
        assert len(service.asked) == 20
        assert source_tiles.ask(begun.run) == Came(over=Why("ended"))
        assert source_tiles.ask("another") == Came(over=Why(LEFT))

    def test_a_page_gets_a_picture_none_or_why_not(self, anywhere, example, service):
        here, gone, failed = row(3)
        service.answers = {gone: Answer(NONE), failed: Answer(REFUSED, words="No such layer")}
        shown = source_tiles.picture(PHOTO, VISITOR, here)
        assert shown == Shown(shown.digest, held=HELD)
        assert tile_store.read(shown.digest, here) == (PICTURE.data, PICTURE.ext)
        assert source_tiles.picture(PHOTO, VISITOR, gone) == Shown(shown.digest, none=True)
        assert source_tiles.picture(PHOTO, VISITOR, failed) == Shown(
            shown.digest, why=Why(FAILED, words="No such layer"))

    def test_the_day_is_refused_with_its_numbers(self, anywhere, example, service):
        example(limits={"tilesPerDay": 10})
        assert source_tiles.begin(PHOTO, ONE, row(11)).refused == Why(DAY, needed=11, left=10, per_day=10)
        load(source_tiles, source_tiles.begin(PHOTO, ONE, row(10)))
        refused = source_tiles.begin(PHOTO, ONE, row(11))
        assert refused.run is None and len(refused.here) == 10
        assert refused.refused == Why(DAY, minutes=144, needed=1, left=0, per_day=10)

    def test_a_pause_is_told_in_minutes_with_the_services_words(self, anywhere, example, service):
        words = "503 Service Unavailable"
        service.answers = {row(1)[0]: Answer(REFUSED, status=503, words=words, wait_s=600)}
        why = Why("asked", words=words, minutes=10)
        assert source_tiles.picture(PHOTO, ONE, row(1)[0]).why == why
        assert source_tiles.picture(PHOTO, ONE, row(1, y=1)[0]).why == why
        assert source_tiles.begin(PHOTO, ONE, row(3)).refused == why
        assert len(service.asked) == 1

    @pytest.mark.parametrize("photo, tile, words", [
        (PhotoId("source.example.none@1", "photo"), None, "no Discovery Catalog source 'source.example.none@1'"),
        (PhotoId("../secrets", "photo"), None, "../secrets"),
        (PhotoId(PHOTO.source, "winter"), None, "Example WMS has no photo 'winter' that comes as map tiles"),
        (PHOTO, Tile(18, 0, 0), "City photo 2025 has no tile 18/0/0"),
        (PHOTO, tile_at(-87.63, 41.88, 20), "City photo 2025 has no tile 20/"),
        (PHOTO, tile_at(-87.63, 41.88, 9), "City photo 2025 has no tile 9/"),
    ])
    def test_a_photo_or_a_tile_there_is_none_of_is_a_404(self, anywhere, example, service, photo, tile, words):
        tile = tile or row(1)[0]
        for call in (
            lambda: source_tiles.picture(photo, ONE, tile), lambda: source_tiles.begin(photo, ONE, [*row(2), tile]),
        ):
            with pytest.raises(DiscoveryError) as refused:
                call()
            assert refused.value.status == 404 and words in str(refused.value)
        assert service.asked == []

    @pytest.mark.parametrize("source, resource", [
        ("source.cityofchicago.data-portal@1", "photo"), ("source.overture.maps@1", "buildings"),
    ])
    def test_a_source_of_another_form_has_no_photo(self, anywhere, shipped_root, service, source, resource):
        with pytest.raises(DiscoveryError, match=f"has no photo '{resource}' that comes as map tiles") as refused:
            source_tiles.picture(PhotoId(source, resource), ONE, row(1)[0])
        assert refused.value.status == 404

    def test_more_tiles_than_one_run_may_ask_for_are_refused(self, anywhere, example, service):
        example(limits={"tilesPerRun": 5})
        with pytest.raises(DiscoveryError, match="6 tiles, more than the 5 one run may ask for") as refused:
            source_tiles.begin(PHOTO, ONE, row(6))
        assert refused.value.status == 400
        run = source_tiles.begin(PHOTO, ONE, row(5)).run
        with pytest.raises(DiscoveryError, match="asks once for each of the tiles it began with") as refused:
            source_tiles.ask(run, row(1, y=1))
        assert refused.value.status == 400

    def test_who_asks_and_the_sources_own_numbers_reach_the_queue(self, anywhere, example, monkeypatch):
        example(limits={"tilesAtOnce": 2, "tilesPerMinute": 60, "tilesPerRun": 100, "tilesPerDay": 1000})
        seen = []

        def begin(photo, asker, tiles):
            seen.append((photo, asker, tiles))
            return Begun(photo.digest)

        monkeypatch.setattr(source_tiles._home, "begin", begin)
        source_tiles.begin(PHOTO, VISITOR, row(2))
        ((photo, asker, tiles),) = seen
        assert (asker, tiles) == (VISITOR, row(2))
        assert photo.service == Service("maps.example.org", at_once=2, per_minute=60, per_day=1000)
        assert (photo.name, photo.size) == ("Example WMS", 256)
        assert photo.address(tiles[0]).startswith("https://maps.example.org/geoserver/wms?SERVICE=WMS&")

    def test_two_sources_of_one_photo_share_its_tiles(self, anywhere, example, service):
        other = example("source.example.copy@1", name="A copy")
        another = example("source.example.other@1", request=tile_sources.a_request(path="other"))
        begun = [source_tiles.begin(photo, ONE, row(1)) for photo in (PHOTO, other, another)]
        assert begun[0].digest == begun[1].digest != begun[2].digest
        load(source_tiles, begun[0])
        assert source_tiles.begin(other, ONE, row(1)).here == {row(1)[0]: HELD}
        assert source_tiles.begin(another, ONE, row(1)).here == {}


class TestFromAnotherProcess:
    def test_a_tile_two_processes_ask_for_at_once_sends_one_request(self, home_elsewhere, example, service):
        (tile,) = row(1)
        service.may_answer.clear()

        def in_home():
            home_elsewhere.here.is_home = True
            return source_tiles.picture(PHOTO, ONE, tile)

        with ThreadPoolExecutor() as callers:
            shown = [callers.submit(in_home), callers.submit(source_tiles.picture, PHOTO, VISITOR, tile)]
            deadline = time.monotonic() + 30
            while not (service.asked and home_elsewhere.calls):
                assert time.monotonic() < deadline, "a call did not reach home"
                time.sleep(0.002)
            service.may_answer.set()
            assert [each.result(30).held for each in shown] == [HELD, HELD]
        assert service.asked == [tile]

    def test_only_home_is_asked_each_call_at_its_own_address(self, home_elsewhere, example, service):
        load(source_tiles, source_tiles.begin(PHOTO, ONE, row(1)))
        source_tiles.picture(PHOTO, ONE, row(2)[1])
        assert home_elsewhere.calls == [
            f"/internal/source-tiles/{call}" for call in ("begin", "ask", "end", "picture")
        ]

    def test_a_tile_that_is_here_takes_no_call_and_is_used(self, home_elsewhere, example, service):
        digest = source_tiles.begin(PHOTO, ONE, row(1)).digest
        tile_store.keep(digest, row(1)[0], PICTURE.data, PICTURE.ext)
        (path,) = tile_store.root().rglob("*.jpg")
        os.utime(path, (0, 0))
        home_elsewhere.calls.clear()
        assert source_tiles.picture(PHOTO, ONE, row(1)[0]) == Shown(digest, held=HELD)
        assert home_elsewhere.calls == [] and service.asked == []
        assert path.stat().st_mtime > time.time() - 60

    def test_a_home_that_is_not_there_is_one_clear_error(self, home_elsewhere, example, monkeypatch):
        monkeypatch.setenv("CURIO_BACKEND_PORTS", "1,2")  # nothing listens at the lowest ports
        with pytest.raises(OwnerCallFailed, match="^a call to the home process for map tiles got no answer") as failed:
            source_tiles.begin(PHOTO, ONE, row(1))
        assert failed.value.status == 503

    def test_a_home_that_does_not_answer_is_waited_for_no_longer_than_it_may_take(
        self, home_elsewhere, example, service, monkeypatch,
    ):
        assert (tile_home.ASK_S, tile_home.PICTURE_S) == (5, 13)
        assert 5 < source_tiles.ANSWERED_WITHIN_S["ask"] < 15 and 13 < source_tiles.ANSWERED_WITHIN_S["picture"] < 15
        service.may_answer.clear()
        monkeypatch.setitem(source_tiles.ANSWERED_WITHIN_S, "picture", 0.2)
        with pytest.raises(OwnerCallFailed, match="timed out") as failed:
            source_tiles.picture(PHOTO, ONE, row(1)[0])
        assert failed.value.status == 503


def _asked(client, call: str, asked=None, token: str | None = SECRET):
    return client.post(f"/internal/source-tiles/{call}", json=asked, headers={TOKEN_HEADER: token} if token else {})


class TestTheRoute:
    """In the app the backend serves."""

    @pytest.fixture(autouse=True)
    def of_two_processes(self, state, app, monkeypatch):
        """The app as the home process of a start of two."""
        as_process(monkeypatch, 0)
        monkeypatch.setenv("CURIO_BACKEND_TOKEN", SECRET)

    def test_it_answers_the_starts_own_backends_and_no_one_else(self, app, monkeypatch):
        client = app.test_client()
        asked = {"run": "another", "tiles": []}
        answer = _asked(client, "ask", asked)
        assert answer.status_code == 200
        assert answer.get_json() == {
            "ok": True, "result": {"here": {}, "none": [], "missing": {}, "over": {"code": "left"}},
        }
        assert _asked(client, "ask", asked, token=None).status_code == 403
        assert _asked(client, "ask", asked, token="another secret").status_code == 403
        assert client.get("/internal/source-tiles/ask", headers={TOKEN_HEADER: SECRET}).status_code == 405
        as_the_one_process(monkeypatch)
        assert _asked(client, "ask", asked).status_code == 404, "a start of one process took a call from another"

    def test_only_home_takes_a_call(self, app, monkeypatch):
        as_process(monkeypatch, 1)
        assert _asked(app.test_client(), "ask", {"run": "another", "tiles": []}).status_code == 421

    @pytest.mark.parametrize("call, asked, status", [
        ("another", {}, 404),
        ("ask", None, 400),
        ("ask", {"run": "another"}, 400),
        ("ask", {"run": "another", "tiles": ["18/67281"]}, 400),
        ("picture", {"source": PHOTO.source, "resource": "photo", "tile": "18/67281/97443"}, 400),
        ("picture", {"source": PHOTO.source, "resource": "photo", "tile": "18/67281/97443", "asker": {}}, 400),
        ("begin", {"source": PHOTO.source, "asker": ONE.to_json(), "tiles": []}, 400),
    ])
    def test_a_call_it_cannot_read_is_refused(self, app, example, call, asked, status):
        answer = _asked(app.test_client(), call, asked)
        assert answer.status_code == status and answer.get_json()["error"]


class TestARecordedPhoto:
    """Cook County's, whose tiles its service answered once, for the tests."""

    #: One in downtown Chicago, and one off the county, a blank picture.
    TILES = [tile_of_id("19/134528/194864"), tile_of_id("19/133620/195659")]

    def test_its_tiles_are_kept_as_its_service_sent_them(self, anywhere, shipped_root, fixture_corpus):
        begun = source_tiles.begin(COOK_COUNTY, ONE, self.TILES)
        came = load(source_tiles, begun)
        assert sorted(held.ext for held in came.here.values()) == ["jpg", "png"] and not came.missing
        photo = source_tiles._photo(COOK_COUNTY, self.TILES)
        assert photo.service == Service("gis.cookcountyil.gov", at_once=4, per_minute=600, per_day=20_000)
        for tile, held in came.here.items():
            sent = bytearray()
            FixtureDiscoveryTransport(fixture_corpus).download(photo.address(tile), sent.extend, max_bytes=262_144)
            assert tile_store.read(begun.digest, tile) == (bytes(sent), held.ext) and held.size == len(sent)
        assert source_tiles.picture(COOK_COUNTY, VISITOR, self.TILES[0]).held == came.here[self.TILES[0]]


class TestTheSweepsTimer:
    @pytest.fixture()
    def timers(self, monkeypatch):
        """The timers that were started: after how long, and what they do."""
        started = []

        class Timer:
            def __init__(self, seconds, work):
                self.asked = seconds, work

            def start(self):
                assert self.daemon, "it keeps the process from ending"
                started.append(self.asked)

        monkeypatch.setattr(threading, "Timer", Timer)
        monkeypatch.setattr(source_tiles, "_sweep_timer", None)
        return started

    def test_it_sweeps_a_minute_after_the_start_then_every_hour_whatever_happens(self, timers, monkeypatch):
        swept = []

        def sweep():
            swept.append(True)
            raise OSError("the disk went away")

        monkeypatch.setattr(config, "_is_testing", lambda: False)
        monkeypatch.setattr(source_tiles, "sweep", sweep)
        source_tiles.start_sweep()
        source_tiles.start_sweep()
        assert [seconds for seconds, _ in timers] == [60], "a second start began a second timer"
        for _ in range(2):
            timers[-1][1]()
        assert [seconds for seconds, _ in timers] == [60, 3_600, 3_600] and len(swept) == 2

    def test_there_is_none_on_a_test_rig(self, timers, monkeypatch):
        monkeypatch.setattr(config, "_is_testing", lambda: True)
        source_tiles.start_sweep()
        assert timers == []

"""The map tiles a node's run brings before its code runs
(``execution/run_tiles.py``).

alice has a photo of map tiles in her Data Catalog, and a node's code asks
``curio_load_tiles`` for a few of its tiles. A stand-in answers for the service
that gives them, asked through the queue every run asks through, and another for
the GitHub a pip install downloads the tiles that come with Curio from. Each rule
is looked at on two photos: one with the numbers of a photo Curio ships, and an
invented one that shares none of them. What a run of each kind sends the
sandbox is ``test_runs/test_runs_bring_tiles.py``'s.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.collaboration.owner_calls import OwnerCallFailed
from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.datasets.infrastructure import left_out_files
from utk_curio.backend.app.datasets.service import DatasetCatalogService
from utk_curio.backend.app.discovery.application import cache_collection, source_tiles
from utk_curio.backend.app.discovery.application.tile_answers import Came
from utk_curio.backend.app.discovery.application.tile_rules import ASKED, NONE, REFUSED, Answer, Why
from utk_curio.backend.app.discovery.infrastructure import storage, tile_store
from utk_curio.backend.app.execution import run_starter, run_tiles, tile_words
from utk_curio.backend.app.execution.run_tiles import Brought, InCatalog, Looked, Photos
from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
from utk_curio.backend.app.execution.tile_words import Count
from utk_curio.backend.app.projects import output_reads
from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.left_out_files import FakeGitHub
from utk_curio.backend.tests._support.tile_runs import (
    PHOTOS, asked_for, code_of, held_by, names_of, photo_of, stored,
)
from utk_curio.backend.tests._support.tile_service import KEPT_S, fetched_ago, ship
from utk_curio.common.tile_grid import tiles_of_box
from utk_curio.sandbox.util import input_names, staging

VISITOR = Asker("address:203.0.113.7", True)


@pytest.fixture()
def service(app, monkeypatch):
    with tile_runs.a_service(monkeypatch) as stand_in:
        yield stand_in


@pytest.fixture()
def sources(app, service, tmp_path, monkeypatch) -> dict[str, str]:
    """The folder's name of each of the two sources, by its photo's. It brings
    the stand-in for their services, so no test has a photo without it."""
    return dict(zip(PHOTOS, tile_runs.a_catalog(monkeypatch, tmp_path / "discovery", *PHOTOS.values())))


@pytest.fixture(params=list(PHOTOS))
def source(request, sources) -> str:
    return sources[request.param]


@pytest.fixture()
def calls(service, monkeypatch) -> tile_runs.Calls:
    return tile_runs.Calls(monkeypatch)


@pytest.fixture()
def alice(user_and_token):
    return user_and_token[0]


@pytest.fixture()
def bob(db):
    from utk_curio.backend.app.users.models import User

    user = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def photo(alice, source) -> str:
    """The id of alice's dataset of the photo."""
    return tile_runs.add_photo(alice, source)["id"]


@pytest.fixture()
def tiles(source) -> list:
    return tile_runs.tiles_of(source)


@pytest.fixture()
def digest(source) -> str:
    return tile_runs.digest_of(source)


def no_input(_slot: int):
    raise AssertionError("an input was read")


def look(code: str, photos: Photos | None, *, first_row=no_input) -> Looked:
    """What a run of *code* that reads *photos* finds before it downloads anything."""
    return run_tiles.look(tile_runs.as_played(code), first_row=first_row, photos=photos)


def bring(user, code: str, *, by=None, first_row=no_input, stopped=lambda: False) -> Brought:
    """What a run of *code* for *user* brings, started by them, or by *by*."""
    photos = run_tiles.photos_for(user, None, by or run_starter.of(user))
    return look(code, photos, first_row=first_row).bring(stopped)


def said(brought: Brought) -> str:
    """Why a run got no tiles."""
    assert brought.tiles is None and brought.refused is not None, brought
    return str(brought.refused)


# ── what a run gets, and what the server has then ──────────────────────────


def test_a_run_gets_the_tiles_its_code_names_and_only_the_server_has_them(alice, photo, tiles, digest, service):
    """Her account has no more files than before."""
    code = code_of(photo, tiles)

    brought = bring(alice, code)

    assert brought == Brought(asked_for(code, photo, digest, tiles))
    assert len(service.asked) == len(tiles) and set(service.asked) == set(tiles)
    assert stored(digest) == names_of(tiles)
    assert held_by(alice) == 0


def test_the_next_run_of_the_same_tiles_sends_no_request(alice, photo, tiles, service, calls):
    first = bring(alice, code_of(photo, tiles))
    calls.made.clear()

    assert bring(alice, code_of(photo, tiles)) == first
    assert len(service.asked) == len(tiles)
    assert calls.made == ["begin"], "it asked for tiles that are here"


def test_tiles_whose_days_are_over_come_again_with_the_next_run(alice, photo, tiles, digest, service):
    """However often runs read them until then."""
    code = code_of(photo, tiles)
    first = bring(alice, code)
    service.asked.clear()

    fetched_ago(digest, tiles, KEPT_S - 60)
    assert bring(alice, code) == first and service.asked == []

    fetched_ago(digest, tiles[:2], KEPT_S + 60)
    assert bring(alice, code) == first
    assert len(service.asked) == 2 and set(service.asked) == set(tiles[:2])
    assert bring(alice, code) == first and len(service.asked) == 2, "they were not kept again"


def test_a_tile_found_on_its_last_day_is_there_for_the_run_after_a_sweep(alice, photo, tiles, digest, tmp_path):
    """The run's other tiles may take minutes to come, and the sweep may come by
    meanwhile."""
    code = code_of(photo, tiles)
    bring(alice, code)
    fetched_ago(digest, tiles, KEPT_S - 60)
    brought = bring(alice, code)
    fetched_ago(digest, tiles, KEPT_S + 50 * 60)

    tile_store.sweep()

    run = tmp_path / "run"
    run.mkdir()
    folder = staging.stage_source_tiles(brought.tiles, run)[photo]["folder"]
    assert sorted(path.name for path in (run / folder).iterdir()) == names_of(tiles)


def test_two_accounts_have_one_file_and_a_delete_by_one_leaves_the_other_its_tiles(
    alice, bob, source, photo, tiles, digest, service,
):
    bobs = tile_runs.add_photo(bob, source)["id"]
    code = code_of(bobs, tiles)
    assert bring(alice, code_of(photo, tiles)).tiles and bring(bob, code).tiles
    assert len(service.asked) == len(tiles), "a tile was downloaded for each account"

    DatasetCatalogService(alice).delete_dataset(photo)

    assert stored(digest) == names_of(tiles)
    assert bring(bob, code) == Brought(asked_for(code, bobs, digest, tiles))
    assert len(service.asked) == len(tiles)


def test_more_tiles_than_may_wait_at_once_all_come(alice, source, photo, digest, service, calls):
    many = tile_runs.tiles_of(source, 20)
    code = code_of(photo, many)

    assert bring(alice, code) == Brought(asked_for(code, photo, digest, many))
    assert set(service.asked) == set(many) and calls.made.count("ask") > 1


def test_a_tile_two_calls_name_is_asked_for_once(alice, photo, tiles, digest, service):
    first, second = code_of(photo, tiles[:3]), code_of(photo, tiles[1:])

    brought = bring(alice, f"{first.replace('return ', 'west = ')}\n{second}")

    west = asked_for(first, photo, digest, tiles[:3])[photo]["calls"]
    rest = asked_for(second, photo, digest, tiles[1:])[photo]["calls"]
    assert brought.tiles == {photo: {"store": digest, "calls": {**west, **rest}}}
    assert len(service.asked) == len(tiles)


def test_a_tile_with_no_picture_is_none_and_no_failure(alice, photo, tiles, digest, service):
    service.answers[tiles[1]] = Answer(NONE)
    code = code_of(photo, tiles)

    assert bring(alice, code) == Brought(asked_for(code, photo, digest, tiles, without=(tiles[1],)))
    assert stored(digest) == names_of([tile for tile in tiles if tile != tiles[1]])


def test_the_photo_that_comes_in_on_a_circle_is_found_by_its_one_row(alice, source, tiles, digest, service):
    """Its row is read once, however many calls are about it."""
    dataset = tile_runs.add_photo(alice, source)
    read = []

    def first_row(slot: int):
        read.append(slot)
        return tile_runs.row_of(dataset)

    code = code_of("input_1", tiles)
    brought = bring(alice, f"{code_of('input_1', tiles[:1]).replace('return ', 'one = ')}\n{code}", first_row=first_row)

    assert asked_for(code, dataset["id"], digest, tiles)[dataset["id"]]["calls"].items() <= (
        brought.tiles[dataset["id"]]["calls"].items()
    )
    assert read == [1] and stored(digest) == names_of(tiles)


# ── the tiles that come with Curio ─────────────────────────────────────────


@pytest.fixture()
def github(source, tiles, monkeypatch) -> FakeGitHub:
    """The GitHub of a pip install of a Curio that comes with the photo's *tiles*."""
    return tile_runs.a_pip_install(monkeypatch, source, tiles)


def told_in_the_log(caplog) -> list[str]:
    """What the log says of the zips a run did without."""
    return [record.getMessage() for record in caplog.records if record.name == source_tiles.__name__]


def test_a_pip_install_downloads_a_photos_zip_once_and_asks_its_service_for_none_of_its_tiles(
    alice, photo, tiles, digest, service, github,
):
    """A run after the tiles' days are over has them from the same zip."""
    code = code_of(photo, tiles)

    for _again in range(2):
        assert bring(alice, code) == Brought(asked_for(code, photo, digest, tiles, ext="png"))
        fetched_ago(digest, tiles, KEPT_S + 60)

    assert len(github.urls) == 1 and service.asked == []


def test_a_run_whose_tiles_are_all_here_downloads_no_zip(alice, source, photo, tiles, service, monkeypatch):
    first = bring(alice, code_of(photo, tiles))
    github = tile_runs.a_pip_install(monkeypatch, source, tiles)

    assert bring(alice, code_of(photo, tiles)) == first
    assert github.urls == [] and len(service.asked) == len(tiles)


def test_while_the_zip_comes_the_node_says_so_by_the_photos_name(alice, source, photo, tiles, github):
    told = []

    with left_out_files.reporting(told.append), left_out_files.downloading():
        assert bring(alice, code_of(photo, tiles)).tiles

    *messages, over = told
    name, [size] = photo_of(source).name, map(len, github.contents.values())
    assert [each.message for each in messages] == [
        f"Downloading {name}: {done} of {size} B ({done * 100 // size}%)" for done in (0, size // 2, size)
    ]
    assert over is None, "nothing said that the downloads are over"


def test_without_its_zip_a_run_has_the_tiles_from_the_photos_service_and_does_not_fail(
    alice, source, photo, tiles, digest, service, github, caplog,
):
    """The log says why. The next run that needs the zip downloads it."""
    github.fail = OSError("Network is unreachable")
    code = code_of(photo, tiles)

    with left_out_files.failures() as failed:
        assert bring(alice, code) == Brought(asked_for(code, photo, digest, tiles))

    assert failed == {} and set(service.asked) == set(tiles)
    [why] = told_in_the_log(caplog)
    assert why.startswith(f"Asking the service of {photo_of(source).name} for the map tiles that come with Curio: ")
    assert "Network is unreachable" in why

    github.fail = None
    fetched_ago(digest, tiles, KEPT_S + 60)
    assert bring(alice, code) == Brought(asked_for(code, photo, digest, tiles, ext="png"))
    assert len(service.asked) == len(tiles)


def test_a_zip_that_takes_too_long_is_not_waited_for(alice, photo, tiles, service, github, monkeypatch):
    monkeypatch.setattr(source_tiles, "ZIP_WITHIN_S", 0)

    assert bring(alice, code_of(photo, tiles)).tiles
    assert set(service.asked) == set(tiles)


def test_a_photo_with_no_tiles_in_curio_has_nothing_asked_of_github(alice, sources, service, monkeypatch, caplog):
    """On a pip install that downloads another photo's."""
    county, harbor = sources["county"], sources["harbor"]
    github = tile_runs.a_pip_install(monkeypatch, county, tile_runs.tiles_of(county))
    tiles = tile_runs.tiles_of(harbor)

    assert bring(alice, code_of(tile_runs.add_photo(alice, harbor)["id"], tiles)).tiles
    assert set(service.asked) == set(tiles)
    assert github.urls == [] and told_in_the_log(caplog) == []


def test_a_checkout_holds_the_zip_and_downloads_nothing(
    alice, source, photo, tiles, digest, service, monkeypatch, caplog,
):
    ship(storage.source_dir(source), digest, tiles)
    github = FakeGitHub().serve(monkeypatch)
    code = code_of(photo, tiles)

    assert bring(alice, code) == Brought(asked_for(code, photo, digest, tiles, ext="png"))
    assert github.urls == [] == service.asked and told_in_the_log(caplog) == []


# ── whom a run is for ──────────────────────────────────────────────────────


def test_a_run_a_visitor_started_reads_the_tiles_and_adds_them_to_nobodys(alice, photo, tiles, digest, service, calls):
    code = code_of(photo, tiles)

    assert bring(alice, code, by=VISITOR) == Brought(asked_for(code, photo, digest, tiles))
    assert calls.askers == [VISITOR]
    assert held_by(alice) == 0


def test_a_run_nobody_is_known_to_have_started_is_refused_and_asks_nothing(alice, photo, tiles, digest, calls):
    """Not even which tiles are here, and it is never taken for the owner's."""
    look_up = run_tiles.photos_for(alice, None, None).look_up

    for photos in (Photos(None, look_up), None):
        looked = look(code_of(photo, tiles), photos)
        assert str(looked.refused) == said(looked.bring()) == tile_words.NOBODY_KNOWN
    assert calls.made == [] and stored(digest) == []


def test_an_account_whose_cached_files_are_full_reads_its_tiles_and_gains_no_byte(
    alice, photo, tiles, digest, service, monkeypatch,
):
    monkeypatch.setenv(cache_collection.ENV_CAP, "0")
    code = code_of(photo, tiles)

    assert bring(alice, code) == Brought(asked_for(code, photo, digest, tiles))
    assert held_by(alice) == 0


def test_a_run_on_a_thread_of_its_own_finds_the_photo(alice, photo, tiles, digest, service):
    """Such a thread has neither the app's context nor a request."""
    photos = run_tiles.photos_for(alice, None, run_starter.of(alice)).carried()
    code, came = code_of(photo, tiles), []

    def run() -> None:
        came.append(look(code, photos).bring())

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(30)

    assert came == [Brought(asked_for(code, photo, digest, tiles))]


def test_a_look_up_holds_the_turn_it_is_given_and_a_download_does_not(alice, photo, tiles, service, calls):
    """The nodes of a plan that is solved read the database one at a time, and
    none of them waits there for another's tiles."""
    turn, seen = threading.Lock(), []
    hers = run_tiles.photos_for(alice, None, run_starter.of(alice))

    def look_up(dataset_id: str) -> InCatalog | None:
        seen.append(("look-up", turn.locked()))
        return hers.look_up(dataset_id)

    calls.after = lambda call, _answer: seen.append((call, turn.locked()))
    photos = Photos(hers.started_by, look_up).carried(turn)

    brought = look(code_of(photo, tiles), photos).bring()

    assert brought.tiles and len(service.asked) == len(tiles)
    assert dict(seen) == {"look-up": True, "begin": False, "ask": False, "end": False}


# ── what passes through ────────────────────────────────────────────────────


@pytest.mark.parametrize("code", [
    "return input_0",
    "# curio_load_tiles gives the tiles\nreturn input_0",
    "def curio_load_tiles(photo):\n    return photo\nreturn curio_load_tiles(input_0)",
], ids=["no call", "a comment", "a function of the code's own"])
def test_code_with_no_such_call_reads_nothing_and_asks_nothing(code, calls):
    def look_up(_dataset_id):
        raise AssertionError("a dataset was looked up")

    looked = look(code, Photos(None, look_up))

    assert looked == Looked() and looked.bring() == Brought()
    assert calls.made == []


@pytest.mark.parametrize("row", [
    None,
    {},
    {"value": 7},
    {"dataset_id": "data.example.photo", "ext": "tif"},
    {"dataset_id": "data.example.photo", "ext": None},
    {"dataset_id": "data.example.photo"},
    {"ext": "tiles"},
    {"dataset_id": None, "ext": "tiles"},
], ids=[
    "no table", "no column", "another table", "a GeoTIFF", "no ending", "no ending's column", "no dataset's column",
    "no dataset",
])
def test_an_input_that_is_no_photo_of_map_tiles_passes_through_whatever_the_call_holds(alice, calls, row):
    """The function hands it back as it is, so nothing the other arguments hold
    ends the run."""
    code = "return curio_load_tiles(input_0, tiles=[1, 'x'], bounds=7, zoom='far', most=0)"

    assert bring(alice, code, first_row=lambda _slot: row) == Brought()
    assert calls.made == []


def test_a_dataset_that_is_no_photo_of_map_tiles_passes_through(alice, calls, tmp_path):
    table = tmp_path / "stops.csv"
    table.write_text("stop,routes\nClark,22\n", encoding="utf-8")
    stops = DatasetCatalogService(alice)._mutations._install_imported_path(table, "stops.csv", "csv", title="Stops")

    assert bring(alice, f'return curio_load_tiles(curio_load_collection("{stops["id"]}"), most=0)') == Brought()
    assert calls.made == []


def test_a_photo_added_before_photos_came_as_tiles_passes_through(alice, source, photo, tiles, calls, monkeypatch):
    """Its row names a GeoTIFF, and what it was added as stays."""
    from utk_curio.backend.app.discovery.service import DiscoveryService

    found = DiscoveryService.dataset

    def of_before(self, dataset_id):
        item = found(self, dataset_id)
        block = {name: value for name, value in item["collection"].items() if name != "tiles"}
        return {**item, "collection": block}

    monkeypatch.setattr(DiscoveryService, "dataset", of_before)

    assert bring(alice, code_of(photo, tiles, most=1)) == Brought()
    assert calls.made == []


def test_a_photo_only_the_code_can_tell_is_left_for_the_function_to_answer(alice, tiles, calls):
    code = code_of("photo", tiles)

    assert bring(alice, f"photo = [input_0][0]\n{code}") == Brought()
    assert calls.made == []


# ── what is wrong is said before a tile is asked for ───────────────────────


#: Arguments that ask for what a call cannot have, each with what the node says
#: then. Both are made from the photo, and the first from four of its tiles too.
WRONG = {
    "more than the node takes": (
        lambda photo, ids: f"tiles={ids}, most=3",
        lambda photo: tile_words.more_than_the_node_takes(4, 3, by=tile_words.SELECTION),
    ),
    "more than the source gives a run": (
        lambda photo, ids: f"bounds={photo.tile.bounds}, zoom={photo.tile.max_zoom}",
        lambda photo: tile_words.more_than_the_source_gives(
            photo, tiles_of_box(photo.tile.bounds, photo.tile.max_zoom).count, by=tile_words.BOX,
        ),
    ),
    "the whole world as one tile": (
        lambda photo, ids: f"tiles=['0/0/0'], zoom={photo.tile.max_zoom}",
        lambda photo: tile_words.more_than_the_source_gives(photo, 4 ** photo.tile.max_zoom, by=tile_words.SELECTION),
    ),
    "a list the code works out": (lambda photo, ids: f"tiles=sorted({ids})", lambda photo: tile_words.unread("tiles")),
    "no tile yet": (lambda photo, ids: "tiles=None", lambda photo: tile_words.NONE_NAMED),
    "no tile selected": (lambda photo, ids: "tiles=[]", lambda photo: tile_words.NONE_SELECTED),
    "tiles and a box": (lambda photo, ids: f"tiles={ids}, bounds={photo.tile.bounds}", lambda photo: tile_words.BOTH),
    "a zoom it has not": (
        lambda photo, ids: f"tiles={ids}, zoom={photo.tile.max_zoom + 1}",
        lambda photo: tile_words.no_such_zoom(photo, photo.tile.max_zoom + 1),
    ),
    "a tile elsewhere": (
        lambda photo, ids: f"tiles=['{photo.tile.zoom}/0/0']", lambda photo: tile_words.none_on_the_photo(photo, 1),
    ),
}


@pytest.mark.parametrize("wrong", list(WRONG))
def test_a_call_that_cannot_have_its_tiles_ends_the_run_with_nothing_asked(
    alice, source, photo, tiles, service, calls, wrong,
):
    """The look says so by itself, before anything is downloaded for the run."""
    arguments, words = WRONG[wrong]
    ids = [tile.tile_id for tile in tiles]
    code = f'return curio_load_tiles(curio_load_collection("{photo}"), {arguments(photo_of(source), ids)})'
    words = words(photo_of(source))

    looked = look(code, run_tiles.photos_for(alice, None, run_starter.of(alice)))

    assert str(looked.refused) == said(looked.bring()) == words
    # Other code would get its tiles, unless a person has selected none.
    assert looked.refused.in_code is (wrong != "no tile selected")
    assert calls.made == [] and service.asked == []


def test_two_calls_that_are_too_many_together_end_the_run_with_nothing_asked(alice, sources, service, calls):
    """Each alone is within the forty the source gives a run."""
    photo = tile_runs.add_photo(alice, sources["harbor"])["id"]
    tiles = tile_runs.tiles_of(sources["harbor"], 32)
    first = code_of(photo, tiles[:20]).replace("return ", "west = ")

    brought = bring(alice, f"{first}\n{code_of(photo, tiles[9:])}")

    assert said(brought) == tile_words.more_than_the_source_gives(photo_of(sources["harbor"]), 43, by=tile_words.CODE)
    assert calls.made == [] and service.asked == []


# ── why a photo cannot be asked for ────────────────────────────────────────


def test_a_photo_that_was_deleted_or_is_anothers_is_not_in_the_data_catalog(alice, bob, photo, tiles, calls):
    assert said(bring(bob, code_of(photo, tiles))) == tile_words.NOT_THERE

    DatasetCatalogService(alice).delete_dataset(photo)
    brought = bring(alice, code_of(photo, tiles))

    assert said(brought) == tile_words.NOT_THERE
    assert calls.made == [] and brought.refused.in_code, "the code may name another dataset"


def test_a_photo_whose_one_row_is_gone_from_the_disk_is_not_in_the_data_catalog(alice, photo, tiles, calls):
    """Its manifest is still there, as it is for a moment while it is deleted."""
    Path(DatasetCatalogService(alice).get_dataset(photo)["path"]).unlink()

    assert said(bring(alice, code_of(photo, tiles))) == tile_words.NOT_THERE
    assert calls.made == []


def test_a_photo_its_source_let_go_is_said_to_be_gone(alice, source, photo, tiles, calls, tmp_path, monkeypatch):
    manifest = next(each for each in PHOTOS.values() if source.startswith(each["id"]))
    [resource] = manifest["resources"]
    another = {**manifest, "resources": [{**resource, "id": "another-photo"}]}
    others = [each for each in PHOTOS.values() if each is not manifest]
    words = f"{manifest['name']} no longer offers this photo. Use another photo."

    tile_runs.a_catalog(monkeypatch, tmp_path / "its source without it", another)
    assert said(bring(alice, code_of(photo, tiles))) == words
    tile_runs.a_catalog(monkeypatch, tmp_path / "no such source", *others)
    assert said(bring(alice, code_of(photo, tiles))) == words
    assert calls.made == []


# ── what the service answers ───────────────────────────────────────────────


def test_a_tile_that_does_not_come_ends_the_run_and_the_others_stay(alice, source, photo, tiles, digest, service):
    service.answers[tiles[2]] = Answer(REFUSED, status=403, words="403 Forbidden")
    here = [tile for tile in tiles if tile != tiles[2]]

    brought = bring(alice, code_of(photo, tiles))

    assert said(brought) == tile_words.not_every_tile(photo_of(source), Count(4, 3), "403 Forbidden")
    assert stored(digest) == names_of(here) and not brought.refused.in_code

    service.asked.clear()
    service.answers.clear()
    assert bring(alice, code_of(photo, tiles)).tiles
    assert service.asked == [tiles[2]], "it asked for more than the one that was missing"


def test_no_picture_for_any_tile_ends_the_run(alice, source, photo, tiles, service):
    service.answers = dict.fromkeys(tiles, Answer(NONE))

    brought = bring(alice, code_of(photo, tiles))

    assert said(brought) == tile_words.no_picture(photo_of(source), 4)
    assert not brought.refused.in_code


def test_a_service_that_asks_for_a_pause_ends_the_run_and_refuses_the_next(alice, source, photo, tiles, service, calls):
    service.answers[tiles[0]] = Answer(REFUSED, status=429, words="429 Too Many Requests", wait_s=600)
    in_ten_minutes = tile_words.not_every_tile(photo_of(source), Count(1, 0), "429 Too Many Requests", 10)

    assert said(bring(alice, code_of(photo, tiles[:1]))) == in_ten_minutes
    assert calls.made == ["begin", "ask", "end"]
    calls.made.clear()

    assert said(bring(alice, code_of(photo, tiles[:1]))) == in_ten_minutes
    assert calls.made == ["begin"] and len(service.asked) == 1


def test_a_day_with_too_few_tiles_left_refuses_the_run(alice, service, calls, tmp_path, monkeypatch):
    harbor = {**PHOTOS["harbor"], "limits": {**PHOTOS["harbor"]["limits"], "tilesPerDay": 3}}
    [source] = tile_runs.a_catalog(monkeypatch, tmp_path / "discovery", harbor)
    photo, tiles = tile_runs.add_photo(alice, source)["id"], tile_runs.tiles_of(source)

    assert said(bring(alice, code_of(photo, tiles))) == (
        "This run needs 4 tiles that are not here yet, and you can download 3 more of Harbor Photos 1998 for now, "
        "of 3 a day. Select fewer tiles. Nothing was downloaded."
    )
    assert calls.made == ["begin"] and service.asked == []
    assert bring(alice, code_of(photo, tiles[:3])).tiles


@pytest.mark.parametrize("call, made", [("begin", ["begin"]), ("ask", ["begin", "ask", "end"])])
def test_a_queue_that_cannot_be_reached_ends_the_run(alice, photo, tiles, calls, call, made):
    def unreachable(name, _answer):
        if name == call:
            raise OwnerCallFailed("a call to the home process for map tiles got no answer", 502)

    calls.after = unreachable

    brought = bring(alice, code_of(photo, tiles))

    assert said(brought) == tile_words.NOT_NOW
    assert calls.made == made and not brought.refused.in_code


def test_an_end_that_is_not_heard_loses_the_run_nothing(alice, photo, tiles, digest, calls):
    """The queue ends a run nobody asks about by itself."""
    def unreachable(name, _answer):
        if name == "end":
            raise OwnerCallFailed("a call to the home process for map tiles got no answer", 502)

    calls.after = unreachable
    code = code_of(photo, tiles)

    assert bring(alice, code) == Brought(asked_for(code, photo, digest, tiles))


def test_an_error_nobody_expects_ends_the_queues_run_too(alice, photo, tiles, calls):
    def broken(name, _answer):
        if name == "ask":
            raise KeyError("no one expects this")

    calls.after = broken

    with pytest.raises(KeyError):
        bring(alice, code_of(photo, tiles))
    assert calls.made == ["begin", "ask", "end"]


# ── a run that ends on its way ─────────────────────────────────────────────


def test_a_photo_deleted_after_its_first_tile_ends_the_run_and_leaves_no_folder(alice, photo, tiles, service, calls):
    """The run is told at the first tile that comes after, asks for no other and
    never makes the photo's folder again."""
    came = []

    def deleted(name, answer):
        if name == "ask" and not came:
            came.extend(answer.here)
            DatasetCatalogService(alice).delete_dataset(photo)

    calls.after = deleted

    brought = bring(alice, code_of(photo, tiles))

    assert came and said(brought) == tile_words.deleted(Count(4, len(came)))
    assert calls.made == ["begin", "ask", "end"] and not brought.refused.in_code
    assert not cache_collection.objects_dir(tile_runs.key_of(alice), photo, create=False).exists()


def test_a_photo_deleted_as_a_visitors_run_begins_ends_that_run_too(alice, photo, tiles, calls):
    def deleted(name, answer):
        if name == "begin":
            DatasetCatalogService(alice).delete_dataset(photo)

    calls.after = deleted

    assert said(bring(alice, code_of(photo, tiles), by=VISITOR)) == tile_words.deleted(Count(4, 0))
    assert calls.made == ["begin", "end"]


def test_a_photo_deleted_between_the_look_and_its_tiles_ends_the_run_with_none_asked_for(
    alice, photo, tiles, service, calls,
):
    """What else the node reads comes in between, which may take minutes."""
    looked = look(code_of(photo, tiles), run_tiles.photos_for(alice, None, run_starter.of(alice)))
    DatasetCatalogService(alice).delete_dataset(photo)

    assert said(looked.bring()) == tile_words.deleted(Count(4, 0))
    assert calls.made == ["begin", "end"] and service.asked == []
    assert not cache_collection.objects_dir(tile_runs.key_of(alice), photo, create=False).exists()


def test_a_run_that_was_stopped_before_its_tiles_asks_for_none(alice, photo, tiles, calls):
    assert bring(alice, code_of(photo, tiles), stopped=lambda: True) == Brought()
    assert calls.made == []


def test_a_run_that_is_stopped_asks_for_nothing_more_and_what_came_stays(alice, source, photo, digest, calls):
    """Of twenty tiles, the first answer brings sixteen at most, so the run is
    still on its way when it is stopped."""
    came = []

    def note(name, answer):
        if name == "ask":
            came.extend(answer.here)

    calls.after = note

    assert bring(alice, code_of(photo, tile_runs.tiles_of(source, 20)), stopped=lambda: bool(came)) == Brought()
    assert calls.made == ["begin", "ask", "end"]
    assert came and set(stored(digest)) >= set(names_of(came))


# ── a run of several photos ────────────────────────────────────────────────


@pytest.fixture()
def both(alice, sources) -> dict[str, tuple[str, list]]:
    """alice's dataset of each of the two photos, with four tiles of it."""
    return {
        name: (tile_runs.add_photo(alice, source)["id"], tile_runs.tiles_of(source)) for name, source in sources.items()
    }


def of_both(both: dict) -> str:
    return "\n".join(code_of(*each).replace("return ", f"{name} = ") for name, each in both.items()) + "\nreturn harbor"


def test_a_run_of_two_photos_gets_the_tiles_of_each(alice, sources, both, calls):
    told = []
    with left_out_files.reporting(told.append), left_out_files.downloading():
        brought = bring(alice, of_both(both))

    assert brought.tiles == {
        dataset: asked_for(code_of(dataset, tiles), dataset, tile_runs.digest_of(sources[name]), tiles)[dataset]
        for name, (dataset, tiles) in both.items()
    }
    assert calls.made[:3] == ["begin", "begin", "ask"] and calls.made[-2:] == ["end", "end"]
    assert told[0].message == (
        "Downloading Cook County Aerial Imagery 2025 and Harbor Photos 1998: 0 of 8 tiles (0%)"
    )


def test_a_photo_that_is_refused_stops_the_others_before_a_tile_is_asked_for(alice, sources, both, service, calls):
    dataset, tiles = both["harbor"]
    service.answers[tiles[0]] = Answer(REFUSED, status=429, words="429 Too Many Requests", wait_s=600)
    assert bring(alice, code_of(dataset, tiles[:1])).refused and service.asked == [tiles[0]]
    service.asked.clear()
    calls.made.clear()

    assert said(bring(alice, of_both(both))) == tile_words.not_every_tile(
        photo_of(sources["harbor"]), Count(4, 0), "429 Too Many Requests", 10,
    )
    assert calls.made == ["begin", "begin", "end"] and service.asked == []


def test_two_datasets_of_one_photo_download_it_as_one_and_each_gets_its_own_calls_tiles(
    alice, source, photo, tiles, digest, service, calls, tmp_path,
):
    """Such as alice's own and an example's."""
    index = tmp_path / "index.parquet"
    index.write_bytes(b"one row")
    mine = run_tiles.photos_for(alice, None, run_starter.of(alice))
    an_examples = InCatalog("data.example.photo", photo_of(source), index)
    photos = Photos(
        mine.started_by, lambda dataset: an_examples if dataset == an_examples.dataset else mine.look_up(dataset),
    )
    first, second = code_of(photo, tiles[:3]), code_of(an_examples.dataset, tiles[2:])

    brought = look(f"{first.replace('return ', 'west = ')}\n{second}", photos).bring()

    assert brought.tiles == {
        **asked_for(first, photo, digest, tiles[:3]), **asked_for(second, an_examples.dataset, digest, tiles[2:]),
    }
    assert calls.made.count("begin") == 1 and len(service.asked) == len(tiles)


# ── how far it has come ────────────────────────────────────────────────────


def test_it_tells_how_many_tiles_are_here_as_they_come(alice, source, photo, tiles):
    """Of all the run reads of the photo, those that were here before it too."""
    assert bring(alice, code_of(photo, tiles[:1])).tiles, "the first tile did not come"
    told = []

    with left_out_files.reporting(told.append), left_out_files.downloading():
        assert bring(alice, code_of(photo, tiles)).tiles

    *messages, over = told
    name = photo_of(source).name
    assert messages[0].message == f"Downloading {name}: 1 of 4 tiles (25%)"
    assert messages[-1].message == f"Downloading {name}: 4 of 4 tiles (100%)"
    assert [each.done for each in messages] == sorted({each.done for each in messages})
    assert over is None, "nothing said that the downloads are over"


def test_a_run_whose_tiles_are_all_here_tells_of_no_download(alice, photo, tiles):
    assert bring(alice, code_of(photo, tiles)).tiles, "the tiles did not come"
    told = []

    with left_out_files.reporting(told.append), left_out_files.downloading():
        assert bring(alice, code_of(photo, tiles)).tiles

    assert told == []


def hold_back(monkeypatch, whys, *, whose=lambda run: True) -> None:
    """Have the queue answer the runs *whose* says that their tiles are held
    back, once for each of *whys*, before it is asked for them."""
    ask, later = source_tiles.ask, []

    def held_back_first(run, more=()):
        if not whose(run):
            return ask(run, more)
        later.extend(more)
        if (why := next(whys, None)) is not None:
            return Came(held_back=why)
        now, later[:] = list(later), []
        return ask(run, now)

    monkeypatch.setattr(source_tiles, "ask", held_back_first)


def please_wait(minutes: int) -> Why:
    return Why(ASKED, words="429 Too Many Requests", minutes=minutes)


def test_while_its_tiles_are_held_back_it_tells_why_after_the_count(alice, source, photo, tiles, monkeypatch):
    """Once for each reason, and no more once a tile comes."""
    hold_back(monkeypatch, iter([please_wait(2), please_wait(2), please_wait(1)]))
    told = []

    with left_out_files.reporting(told.append):
        assert bring(alice, code_of(photo, tiles)).tiles

    name = photo_of(source).name
    none = f"Downloading {name}: 0 of 4 tiles (0%)"
    assert [each.message for each in told[:3]] == [
        none, f"{none}. {tile_words.held_back(please_wait(2))}", f"{none}. {tile_words.held_back(please_wait(1))}",
    ]
    assert told[-1].message == f"Downloading {name}: 4 of 4 tiles (100%)"
    assert not any(each.note for each in told[3:])


def test_of_two_photos_it_tells_why_only_once_the_other_is_here(alice, both, calls, monkeypatch):
    runs, told = [], []
    calls.after = lambda name, answer: runs.append(answer.run) if name == "begin" else None

    def until_it_is_told():
        for _ in range(100):
            if any(each.note for each in told):
                return
            yield please_wait(1)

    hold_back(monkeypatch, until_it_is_told(), whose=lambda run: run == runs[0])

    with left_out_files.reporting(told.append):
        assert bring(alice, of_both(both)).tiles

    assert [each.done for each in told if each.note] == [4], "it said so while the other photo's tiles came"
    assert (told[-1].done, told[-1].note) == (8, "")


# ── the output an input is ─────────────────────────────────────────────────


def element(name: str) -> dict:
    return {"path": name, "dataType": "dataframe"}


@pytest.mark.parametrize("file_path, data_type, slots", [
    ("photo", "dataframe", None),
    ("photo", "dataframe", [0]),
    ("photo", "dataframe", [2]),
    ("", "", None),
    ([element("photo"), element("streets")], "outputs", None),
    ([element("photo"), element("streets")], "outputs", [0, 2]),
    ([element("photo"), element("streets")], "outputs", [1]),
    ([element("photo"), element("streets"), element("trees")], "outputs", [0, 0, 1]),
    ([element("photo")], "outputs", [0, 1]),
])
def test_an_input_is_the_output_the_sandbox_puts_on_its_circle(file_path, data_type, slots):
    """Here each output's name stands for what the sandbox reads of it."""
    read = [each["path"] for each in file_path] if isinstance(file_path, list) else file_path
    bound = input_names.split_inputs(read, slots, data_type)

    for slot in range(4):
        on_it = bound.get(input_names.input_name(slot))
        expected = on_it if isinstance(on_it, str) else None
        assert run_tiles.stored_on(slot, file_path, data_type, slots) == expected


def test_an_input_handed_on_with_no_stored_output_has_no_row():
    inline = [{"dataType": "dataframe", "data": {"ext": ["tiles"]}}, element("streets")]

    assert run_tiles.stored_on(0, inline, "outputs", [0, 1]) is None
    assert run_tiles.stored_on(1, inline, "outputs", [0, 1]) == "streets"


@pytest.fixture()
def sandbox(monkeypatch):
    """What the sandbox answers a read (*answer*), and what it was asked."""
    asked = SimpleNamespace(answer=None, reads=[])

    def answers(method: str, path: str, **request):
        asked.reads.append((method, path, {name: value for name, value in request.items() if name in (
            "params", "json", "account", "owners",
        )}))
        if isinstance(asked.answer, Exception):
            raise asked.answer
        return asked.answer

    monkeypatch.setattr(output_reads, "sandbox_request", answers)
    return asked


def first_row_of(name: str, **reads):
    return run_tiles.read_first_row(name, **{"session_id": "kept-1", "account": "7", **reads})


@pytest.mark.parametrize("saved", [{}, {"saved_path": "data/photo.parquet"}], ids=["a run's output", "a saved one"])
def test_the_first_row_of_an_input_is_read_as_the_run_reads_it(sandbox, saved):
    """One row and no more, for the same accounts and in the same session."""
    sandbox.answer = tile_runs.answered({"count": 1, "row": 0, "cells": {"ext": "tiles"}})

    assert first_row_of("photo", owners=("9",), **saved) == {"ext": "tiles"}
    assert sandbox.reads == [("post", "/output-match", {
        "params": {
            "fileName": "photo", "sessionId": "kept-1", **({"savedPath": saved["saved_path"]} if saved else {}),
        },
        "json": {"match": {"at": 0}},
        "account": "7",
        "owners": ["9"],
    })]


@pytest.mark.parametrize("rows", [1, 2])
def test_a_row_that_must_be_alone_is_none_of_a_table_of_several(sandbox, rows):
    sandbox.answer = tile_runs.answered({"count": rows, "row": 0, "cells": {"ext": "tiles"}})

    assert first_row_of("photo") == {"ext": "tiles"}
    assert first_row_of("photo", alone=True) == ({"ext": "tiles"} if rows == 1 else None)


@pytest.mark.parametrize("status, error", [
    (400, "no-row"), (404, "not-found"), (422, "not-a-table"), (500, "failed"), (503, "runner-unavailable"),
])
def test_an_input_the_sandbox_gives_no_row_of_has_none(sandbox, status, error):
    sandbox.answer = tile_runs.answered({"error": error, "message": "No row."}, status)

    assert first_row_of("streets") is None


def test_an_input_whose_first_row_is_long_has_none(sandbox):
    """A photo of map tiles is one short row, so the rest of it is not read."""
    long = "x" * (run_tiles.FIRST_ROW_MAX_BYTES + 1)
    sandbox.answer = tile_runs.answered({"count": 1, "row": 0, "cells": {"ext": "tiles", "note": long}})

    assert first_row_of("notes") is None


def test_a_sandbox_that_cannot_be_reached_is_the_runs_own_failure(sandbox):
    """As when the run's own request does not reach it."""
    sandbox.answer = SandboxTransportError({"error": "sandbox_unreachable", "message": "Could not reach it."}, 502)

    with pytest.raises(SandboxTransportError):
        first_row_of("photo")

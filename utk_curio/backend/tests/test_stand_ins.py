"""What a shipped dataflow's e2e runs on where CI lacks the real thing
(``test_frontend/utils/stand_ins.py``), with the app's test client in place of
the stack.

A test that opens such a dataflow enters one block, ``stand_ins_in_place``.
Inside it the model's stand-in, the map tiles the dataflow's nodes read and the
photo's service are there; after it, whatever happened inside, none of them is.
The tiles that come with Curio are not put there: a run finds them.
The tiles are those the nodes' code asks for, however it names them, and the
comparison run hands them to the sandbox. The street map under a dataflow's
maps is answered in the page, with one drawn tile. Browser-free, so it lives in
the unit sweep, as ``test_photos_in_a_page.py`` does.
"""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
import requests
from PIL import Image

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.discovery.application import source_tiles
from utk_curio.backend.app.discovery.domain.request_form import request_digest
from utk_curio.backend.app.discovery.infrastructure import storage, tile_store
from utk_curio.backend.tests._support import tile2net_answers, view_field_training
from utk_curio.backend.tests._support.tile_service import picture_of
from utk_curio.backend.tests._support.tile_sources import autark_asks
from utk_curio.backend.tests._unit_fixtures import app, client, db, tmp_curio, user_and_token  # noqa: F401 - fixtures
from utk_curio.backend.tests.test_frontend.utils import (
    STREET_BASEMAPS,
    declared_photo,
    drawn_tile,
    draws_streets,
    sandbox,
    stand_ins,
    street_tiles,
    tiles_read,
    tiles_under,
)
from utk_curio.backend.tests.test_frontend.utils.photos import PhotoService
from utk_curio.backend.tests.test_frontend.workflow_spec import parse_workflow_dict
from utk_curio.backend.tests.test_photos_in_a_page import Page
from utk_curio.common.tile_grid import Tile, tile_of_id, tiles_of_ids

REPO = Path(__file__).resolve().parents[3]
PHOTO, MODEL = "data.cookcounty.aerial-photo-2025", "model.curio.tile2net@1"

#: A recorded tile of the photo, the sixteen two zooms finer on the same ground,
#: none of which comes with Curio, and their box.
WINDOW = "17/33632/48715"
SIXTEEN = [tile.tile_id for tile in tiles_of_ids([WINDOW], 19).listed(16)]
BOX = tile_of_id(WINDOW).degrees
#: What a node of the tests is given: a tag that holds the sixteen, and a widget.
METADATA = {
    "widgets": [{"name": "windows", "type": "number", "label": "Windows", "default": 1}],
    "selections": [{"name": "blocks", "node": "picker", "column": "tile_id", "ids": SIXTEEN}],
}
#: The ways a call names the sixteen, by what it names them with.
NAMED = {
    "a tag": "input_0, tiles=[!! selection blocks !!], zoom=19, most=16 * [!! windows !!]",
    "the coarser tile's id": f'input_0, tiles=["{WINDOW}"], zoom=19',
    "a box": f"input_0, bounds={BOX}, zoom=19, most=16",
    "a box of the photo the code loads": f'curio_load_collection("{PHOTO}"), bounds={BOX}, zoom=19',
}


def _dataflow(*calls: str, packages=()) -> dict:
    """The JSON of a dataflow that declares the photo and *packages*: a node
    that loads the photo, and below it a node for each of *calls*, the arguments
    its code gives ``curio_load_tiles``."""
    loads = {"id": "loads", "type": "curio.builtin/data-loading", "content": f'return curio_load_collection("{PHOTO}")'}
    reads = [{"id": f"reads-{at}", "type": "curio.builtin/python-computation", "metadata": METADATA,
              "content": f"tiles = curio_load_tiles({call})\nreturn len(tiles)"} for at, call in enumerate(calls)]
    edges = [{"id": f"to-{node['id']}", "source": "loads", "sourceHandle": "out", "target": node["id"],
              "targetHandle": "in"} for node in reads]
    return {"dataflow": {"nodes": [loads, *reads], "edges": edges, "packages": list(packages),
                         "datasets": [{"datasetId": PHOTO, "dirName": f"{PHOTO}@1"}]}}


# ---------------------------------------------------------------------------
# The tiles a dataflow's nodes read
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("named", NAMED)
def test_the_tiles_read_are_those_a_nodes_code_names(named):
    assert sorted(tile.tile_id for tile in tiles_read(_dataflow(NAMED[named]))) == sorted(SIXTEEN)


def test_a_tile_that_several_nodes_read_is_planted_once():
    read = tiles_read(_dataflow(*NAMED.values(), 'input_0, tiles=["19/134512/194864"], zoom=19'))
    assert sorted(tile.tile_id for tile in read) == sorted([*SIXTEEN, "19/134512/194864"])


def test_the_tiles_under_a_map_are_those_read_of_the_photo_its_basemap_draws():
    spec = _dataflow(NAMED["a tag"])
    over_the_photo = {"basemap": {"source": {"urlTemplate": "[!! input_0 !!]", "attribution": ""}}, "layerRefs": []}
    assert sorted(tile.tile_id for tile in tiles_under(spec, over_the_photo)) == sorted(SIXTEEN)
    assert tiles_under(spec, {"layerRefs": []}) == []
    spec["dataflow"]["datasets"] = []
    assert tiles_under(spec, over_the_photo) == []


def test_a_node_whose_run_gets_no_tiles_is_named_before_a_page_opens():
    with pytest.raises(AssertionError, match="a run of the node reads-1 gets no map tiles: .*16.*3"):
        tiles_read(_dataflow(NAMED["a tag"], f"input_0, bounds={BOX}, zoom=19, most=3"))


#: The shipped dataflows that declare a photo.
EXAMPLES = {
    path.name: spec for path in sorted((REPO / "docs" / "examples").glob("*.json"))
    if declared_photo(spec := json.loads(path.read_text(encoding="utf-8"))) is not None
}


@pytest.mark.parametrize("example", EXAMPLES)
def test_every_tile_a_shipped_dataflow_reads_is_inside_a_recorded_one(example):
    """The one two zooms out, which its maps draw, and which a tile that does not
    come with Curio is cut from. A new example's own tile sets add it."""
    _dataset, source, photo = declared_photo(EXAMPLES[example])
    service = PhotoService(source.dir_name, photo.id)
    for z, x, y in {(tile.z - 2, tile.x // 4, tile.y // 4) for tile in tiles_read(EXAMPLES[example])}:
        assert service.picture(Tile(z, x, y))


# ---------------------------------------------------------------------------
# The block
# ---------------------------------------------------------------------------

@pytest.fixture()
def stack(client, user_and_token, tmp_path, monkeypatch) -> SimpleNamespace:  # noqa: F811
    """The app where the stand-ins call a stack: the *entered* block of a
    dataflow that lacks everything, or of the one named, on the *page* it is
    given, the folder of the *package* in the stack's catalog, and the pictures
    *there* of the sixteen tiles, or of those named."""
    catalog = tmp_path / "packages"
    shutil.copytree(REPO / "packages" / MODEL, catalog / MODEL, ignore=shutil.ignore_patterns("models", "__pycache__"))
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(catalog))
    monkeypatch.delenv("CURIO_MODEL_WEIGHTS_DIR", raising=False)
    monkeypatch.setenv(storage.ENV_ROOT, str(REPO / "discovery"))

    def api_json(url, token, *, method="GET", payload=None, **_more):
        answer = client.open(url.removeprefix("http://stack"), method=method, json=payload,
                             headers={"Authorization": f"Bearer {token}"})
        if answer.status_code >= 400:
            raise HTTPError(url, answer.status_code, answer.status, {}, io.BytesIO(answer.data))
        return answer.get_json()

    monkeypatch.setattr(stand_ins, "api_json", api_json)
    spec = _dataflow(NAMED["a tag"], packages=[MODEL])
    _dataset, source, photo = declared_photo(spec)
    digest = request_digest(source.provider.base_url, photo.request)
    return SimpleNamespace(
        package=catalog / MODEL, page=Page(), photo=PhotoService(source.dir_name, photo.id), digest=digest,
        entered=lambda page, spec=spec: stand_ins.stand_ins_in_place(page, "http://stack", user_and_token[1], spec),
        there=lambda ids=SIXTEEN: [held[0] for tile in ids if (held := picture_of(digest, tile_of_id(tile)))],
    )


def _files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_what_ci_lacks_is_in_place_inside_the_block_and_gone_after_it(stack):
    shipped = _files(stack.package)

    with stack.entered(stack.page):
        assert stack.there() == [stack.photo.enlarged(tile_of_id(tile)) for tile in SIXTEEN]
        assert stack.page.ask(autark_asks(stack.photo.address, WINDOW)).body == stack.photo.picture(tile_of_id(WINDOW))[0]
        planted = _files(stack.package)
        assert {rel: planted[rel].decode("utf-8") for rel in tile2net_answers.sources()} == tile2net_answers.sources()
        assert set(tile2net_answers.files().values()) <= set(planted.values())

    assert stack.there() == [] and _files(stack.package) == shipped


def test_the_tiles_that_come_with_curio_are_left_for_a_run_to_find_and_gone_after_the_block(stack):
    """Of a dataflow that reads others too, which are put there. One that an
    earlier test left goes first."""
    window = "17/33632/48718"
    ship = [tile.tile_id for tile in tiles_of_ids([window], 19).listed(16)]
    spec = _dataflow(NAMED["a tag"], f'input_0, tiles=["{window}"], zoom=19')
    tile_store.keep(stack.digest, tile_of_id(ship[0]), b"left behind", "jpg")

    with stack.entered(stack.page, spec):
        assert (len(stack.there()), stack.there(ship)) == (16, [])
        photo = source_tiles.PhotoId(stack.photo.source, "photo")
        begun = source_tiles.begin(photo, Asker("the tests", False), map(tile_of_id, [*SIXTEEN, *ship]))
        assert (len(begun.here), begun.new) == (32, ())
        for ids in (SIXTEEN, ship):
            assert stack.there(ids) == [stack.photo.of_a_run(tile_of_id(tile))[0] for tile in ids]
        assert stack.there(ship) == [stack.photo.shipped[tile_of_id(tile).file_id][0] for tile in ship]

    assert stack.there() == stack.there(ship) == []


def _a_test_that_fails():
    raise KeyError("the test's own")


def test_a_test_that_fails_leaves_nothing_in_place_and_fails_with_its_own_words(stack):
    shipped = _files(stack.package)

    with pytest.raises(KeyError, match="the test's own"):
        with stack.entered(stack.page):
            _a_test_that_fails()

    assert stack.there() == [] and _files(stack.package) == shipped


def test_a_page_that_asks_for_a_tile_that_was_not_recorded_fails_by_name_and_leaves_nothing_in_place(stack):
    shipped = _files(stack.package)

    with pytest.raises(AssertionError, match="19/134536/194864 of .* was not recorded"):
        with stack.entered(stack.page):
            stack.page.ask(autark_asks(stack.photo.address, "19/134536/194864"))

    assert stack.there() == [] and _files(stack.package) == shipped


def test_a_tile_that_a_removal_leaves_is_told(stack, monkeypatch):
    with pytest.raises(AssertionError, match="16 map tiles of .* are still there"):
        with stack.entered(stack.page):
            monkeypatch.setattr(tile_store, "file_of", lambda *_: None)


def test_a_package_that_a_removal_leaves_changed_is_told(stack):
    with pytest.raises(AssertionError, match=f"{MODEL} is not the package it was"):
        with stack.entered(stack.page):
            source = stack.package / tile2net_answers.SEGMENTATION
            source.write_text(source.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")


def test_a_node_that_learns_hands_on_the_recorded_training_inside_the_block_alone(stack):
    """The package is the one it was after it, and one that a removal leaves
    changed is told."""
    [package] = stand_ins.NODE_STAND_INS
    folder = Path(shutil.copytree(REPO / "packages" / package, stack.package.parent / package, ignore=shutil.ignore_patterns("__pycache__")))
    shipped, spec = _files(folder), {"dataflow": {"nodes": [], "edges": [], "packages": [package]}}

    with stack.entered(None, spec):
        planted = _files(folder)
        assert {rel for rel in shipped if planted[rel] != shipped[rel]} == {view_field_training.LEARNING, "integrity.json"}
        assert "def learn(numbers, shares, held_out, passes, seed)" in planted[view_field_training.LEARNING].decode("utf-8")

    assert _files(folder) == shipped
    with pytest.raises(AssertionError, match=f"{package} is not the package it was"):
        with stack.entered(None, spec):
            (folder / view_field_training.LEARNING).write_text("# changed\n", encoding="utf-8")


def test_a_dataflow_that_lacks_nothing_asks_no_stack_and_leaves_its_page_alone(monkeypatch):
    monkeypatch.setattr(stand_ins, "api_json", None)
    with stand_ins.stand_ins_in_place(None, "http://stack", "a-token", {"dataflow": {"nodes": [], "edges": []}}):
        pass


# ---------------------------------------------------------------------------
# The street map under a map
# ---------------------------------------------------------------------------

STREETS = "https://tile.openstreetmap.org"


def _maps(*basemaps) -> dict:
    """The JSON of a dataflow with an Autark node for each of *basemaps*, each
    of one map over it, None for a map with no basemap."""
    views = [{"layerRefs": [{"dataRef": "input_0"}]} | ({"basemap": base} if base else {}) for base in basemaps]
    return {"dataflow": {"nodes": [{"id": f"map-{at}", "type": "curio.builtin/autk-grammar", "content": json.dumps({"map": view})}
                                   for at, view in enumerate(views)], "edges": []}}


@pytest.mark.parametrize("basemap, over_streets", [
    *[({"source": preset}, True) for preset in STREET_BASEMAPS],
    ({"source": "input", "input": 0}, False), ({"source": "esriWorldImagery"}, False), (None, False),
])
def test_a_map_over_openstreetmaps_tiles_is_told_from_the_others(basemap, over_streets):
    assert draws_streets(_maps(basemap)) is over_streets
    # One such map is enough, and so is one of the several maps of a node.
    assert draws_streets(_maps(None, basemap)) is over_streets
    views = [json.loads(node["content"])["map"] for node in _maps(None, basemap)["dataflow"]["nodes"]]
    several = {"id": "maps", "type": "curio.builtin/autk-grammar", "content": json.dumps({"map": views})}
    assert draws_streets({"dataflow": {"nodes": [several], "edges": []}}) is over_streets
    # A chip for a value, which is no JSON before a run, changes nothing.
    chipped = _maps(basemap)
    chipped["dataflow"]["nodes"][0]["content"] = chipped["dataflow"]["nodes"][0]["content"].replace(
        '"layerRefs": [{', '"layerRefs": [{"opacity": [!! see_through !!], ')
    assert "[!! see_through !!]" in chipped["dataflow"]["nodes"][0]["content"]
    assert draws_streets(chipped) is over_streets


def test_the_maps_of_every_shipped_dataflow_are_read():
    shipped = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (REPO / "docs" / "examples").rglob("*.json")}
    over_streets = {name for name, held in shipped.items() if isinstance(held, dict) and "dataflow" in held and draws_streets(held)}
    assert "52-downtown-brooklyn-lots" in over_streets and "06-back-bay-road-sunlight" in set(shipped) - over_streets


def test_a_page_gets_the_drawn_tile_for_every_place_and_its_asks_are_kept():
    page = Page()
    with street_tiles(page) as asked:
        there, elsewhere = page.ask(f"{STREETS}/14/4825/6160.png"), page.ask(f"{STREETS}/3/1/2.png")
        assert (there.status, there.kind, there.headers["access-control-allow-origin"]) == (200, "image/png", "*")
        assert there.body == elsewhere.body == drawn_tile()
        # What is no tile of a place gets none, and never the real service's answer.
        assert page.ask(f"{STREETS}/copyright").status == 404
    assert asked == ["14/4825/6160", "3/1/2"]
    # A map still on the page goes on asking after the block.
    assert page.ask(f"{STREETS}/3/1/3.png").body == drawn_tile()


def test_the_drawn_tiles_streets_go_on_into_the_tiles_beside_it_and_pass_for_ground():
    picture = Image.open(io.BytesIO(drawn_tile())).convert("RGB")
    assert picture.size == (256, 256)
    across, down = ([picture.getpixel(at) for at in edge] for edge in ([(x, 0) for x in range(256)], [(0, y) for y in range(256)]))
    # Four streets cross each edge, and leave it where the next tile's begin.
    assert across == [picture.getpixel((x, 255)) for x in range(256)] == down
    assert sum(1 for before, now in zip(across, across[1:]) if before == across[0] != now) == 4
    # The check of a map's framing takes 8 levels off its corner for the map's ground.
    ground, street = sorted(color for _count, color in picture.getcolors())
    assert max(b - a for a, b in zip(ground, street)) <= 8


@pytest.mark.parametrize("basemap, asks", [({"source": "osmLight"}, True), (None, False)])
def test_a_dataflows_page_is_given_the_streets_only_when_a_map_of_it_draws_them(basemap, asks, monkeypatch):
    monkeypatch.setattr(stand_ins, "api_json", None)
    page = Page()
    with stand_ins.stand_ins_in_place(page, "http://stack", "a-token", _maps(basemap)):
        assert hasattr(page, "_handler") is asks
        if asks:
            assert page.ask(f"{STREETS}/14/4825/6160.png").body == drawn_tile()


# ---------------------------------------------------------------------------
# The comparison run
# ---------------------------------------------------------------------------

#: What ``/api/testing/dataset-paths`` answers for code that names nothing.
NOTHING = {"paths": {}, "formats": {}, "collections": {}, "mediaDir": None, "models": {}, "packageModules": None}


@pytest.fixture
def sent(monkeypatch):
    """What a comparison run sends the sandbox, whose answers are made-1, made-2..."""
    bodies = []

    def post(_url, **request):
        bodies.append(request["json"])
        output = {"path": f"made-{len(bodies)}", "dataType": "dataframe"}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {"output": output})

    monkeypatch.setattr(sandbox, "snapshot_artifact", lambda path: {"path": path})
    monkeypatch.setattr(requests, "post", post)
    return bodies


def test_the_comparison_run_runs_a_map_editor_and_hands_on_what_it_returns(monkeypatch, sent):
    monkeypatch.setattr(sandbox, "_catalog_resolution", lambda *_args, **_on_circles: NOTHING)
    nodes = [{"id": name, "type": f"curio.builtin/{kind}", "content": f"return {name!r}"} for name, kind in (
        ("loads", "data-loading"), ("edits", "edit-features"), ("reads", "python-computation"))]
    edges = [{"id": f"{above}-{below}", "source": above, "sourceHandle": "out", "target": below, "targetHandle": "in"}
             for above, below in (("loads", "edits"), ("edits", "reads"))]

    made = sandbox.execute_workflow_programmatically(
        parse_workflow_dict({"dataflow": {"nodes": nodes, "edges": edges}}))

    assert made == {"loads": {"path": "made-1"}, "edits": {"path": "made-2"}, "reads": {"path": "made-3"}}
    assert [body["file_path"] for body in sent] == ["", "made-1", "made-2"]


def test_the_comparison_run_hands_the_sandbox_the_tiles_of_each_node(monkeypatch, sent):
    """The input of a node goes with the question: the photo may come in there."""
    tiles = {PHOTO: {"store": "ab" * 32, "calls": {"a call": [[SIXTEEN[0], "jpg"]]}}}
    asked = []

    def resolved(code, _username, _node_type, **on_circles):
        asked.append(on_circles)
        return {**NOTHING, "tiles": tiles if "curio_load_tiles" in code else {}}

    monkeypatch.setattr(sandbox, "_catalog_resolution", resolved)

    sandbox.execute_workflow_programmatically(parse_workflow_dict(_dataflow(NAMED["a tag"])), username="alice")

    assert [body.get("tiles") for body in sent] == [None, tiles]
    assert asked == [{"filePath": "", "dataType": "", "inputSlots": []},
                     {"filePath": "made-1", "dataType": "dataframe", "inputSlots": [0]}]


def test_the_comparison_run_fails_with_the_words_a_node_would_say_when_it_gets_no_tiles(monkeypatch):
    answer = json.dumps({**NOTHING, "tiles": None, "tilesRefused": "This node loads 3 tiles at most."}).encode()
    monkeypatch.setattr(sandbox, "urlopen", lambda *_args, **_kwargs: io.BytesIO(answer))
    with pytest.raises(AssertionError, match="gets no map tiles: This node loads 3 tiles at most."):
        sandbox._catalog_resolution("return 1")

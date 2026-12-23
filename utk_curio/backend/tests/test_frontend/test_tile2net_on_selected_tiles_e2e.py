"""Tile2Net runs on the tiles of an aerial photo that a person selects on a map.

An Autark map draws the photo of a county, which comes as map tiles, and lets
people select them (docs/USAGE.md, "Select tiles on a map"). Tile2Net's Extract
Sidewalks reads the map's selection tag, ``tiles=[!! selection tiles !!]``, so it
finds sidewalks on the tiles selected and on no other. Here are:

- the photo, its map and Extract Sidewalks one after the other, as a person uses
  them: tiles selected, one dropped, and the dataflow opened again;
- tiles selected that do not come with Curio, which it downloads;
- a run on the server that no page follows;
- the sidewalks drawn over the photo, on the map that holds the selection;
- a chart of what Screen Tiles says of each tile, linked to the map;
- what Extract Sidewalks says while it has no tile, before it downloads anything.

No test downloads Tile2Net's weights, 578 MB. In all but the last, the code is the
one Extract Sidewalks comes with but for its model: a stand-in for the network
finds a straight sidewalk through the middle of each row of tiles, whatever the
photo shows. Curio's server downloads the weights before any run whose code loads
the model, so only the last test has that line, and its runs end before it.

No test reaches the photo's service: the page and Curio's server get the tiles
recorded of it. Those that Extract Sidewalks runs on come with Curio in all tests
but one. How tiles are selected is in ``test_autark_tile_selection_e2e.py`` and
``test_photo_tiles_select_e2e.py``, whose checks this module uses. The maps need
WebGPU, so these run on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
from collections import Counter
from contextlib import closing, suppress
from typing import TYPE_CHECKING

import numpy as np
import pytest
from playwright.sync_api import expect

from utk_curio.backend.tests._support.tiny_tile2net import PACKAGE
from utk_curio.common.tile_grid import Tile, tiles_of_ids

from .test_agent_view_pictures_e2e import _node
from .test_agent_widget_auto_run_e2e import EXECUTED
from .test_auto_run_e2e import _runs
from .test_autark_map_keys_e2e import _drawing, _layer
from .test_autark_tile_selection_e2e import (
    COLORS,
    EMPTY_TAG,
    MAP,
    PICTURE,
    READER,
    TAG,
    TILES,
    WHOLE,
    _add_the_tag,
    _are_lit,
    _at_rest,
    _at_zoom,
    _double_click,
    _holds,
    _ids,
    _ids_in,
    _map_of_the_picture,
    _read_in,
    _sign_in,
    _standing,
    _turn_the_wheel,
)
from .test_autark_tile_selection_shared_e2e import CHART, CHART_SPEC, TABLE, _bar, _bars_are_lit, _open_drawn
from .test_keyed_selection_between_charts_e2e import VEGA, _interaction
from .test_map_tiles_e2e import AUTARK, LOADING, PYTHON, WINDOW, TileRequests, _new_dataflow
from .test_photo_tiles_map_e2e import (
    CHICAGO,
    COOK,
    LOADER,
    STARTS_WITH,
    _add_photo,
    _asked_the_service_alone,
    _canvas_shows,
    _corner,
    _loads,
    _open_and_run,
    _place,
    _play_and_save,
    _spec,
)
from .test_photo_tiles_select_e2e import _are_lit_on_the_photo, _opens_on
from .test_selection_tags_e2e import _open_tab, _wait_for_tag_state
from .test_server_run_e2e import _latest_run, _wait_for_run_to_end
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    MapView,
    api_json,
    assert_autark_map_drawn,
    assert_nothing_over_autark_map,
    frame_nodes,
    no_host_but_the_stacks,
    node_locator,
    photo_service,
    photo_tiles_planted,
    play_node,
    play_node_and_wait_for_its_run,
    read_node_error_text,
    read_node_output_text,
    save_dataflow,
    save_node_closeup,
    set_node_code,
    take_out_photo_tiles,
    wait_for_node_run_to_end,
    watch_node_run,
)
from .utils.stand_ins import _downloads_on_first_use

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "tile2net-selected-tiles"

#: The two nodes of Tile2Net.
EXTRACT, SCREEN = "tiles-sidewalks", "tiles-screen"
#: Of the 16 tiles, the one a person drops first, the 15 left, and another of them.
DROPPED, PICKED = TILES[5], TILES[10]
KEPT = [tile for tile in TILES if tile != DROPPED]
#: The 16 tiles north of those, none of which comes with Curio.
NORTH = tiles_of_ids([Tile(WHOLE.z, WHOLE.x, WHOLE.y - 1).tile_id], TILES[0].z).listed(16)

# ---------------------------------------------------------------------------
# Tile2Net's nodes
# ---------------------------------------------------------------------------

#: The nodes that the package holds, each with its code and its widgets, by their ids.
TEMPLATES = {each["id"]: each
             for each in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]}
#: What the stand-in for the network prints for each window that it is run on.
RAN = "<<window>>"
#: The code of Extract Sidewalks with that stand-in for its model. In each row of
#: tiles the 16 rows of pixels in the middle are sidewalk, and the rest is
#: background: a straight line through the middle of each tile.
EXTRACT_CODE = f"""from unittest.mock import patch

import numpy as np
from tile2net_sidewalks import run_tile2net, segmentation


class StandIn:
    device = "cpu"

    def run(self, outputs, inputs):
        print("{RAN}")
        down = np.arange(1024) % 256
        sidewalk = (down >= 120) & (down < 136)
        logits = np.zeros((1, 4, 1024, 1024), dtype="float32")
        logits[0, 0, sidewalk] = 10
        logits[0, 3, ~sidewalk] = 10
        return [logits]


photo = curio_load_tiles(input_0, tiles=[!! selection {TAG} !!], zoom=19, most=16 * [!! max_windows !!])
with patch.object(segmentation, "_session", lambda path: StandIn()):
    return run_tile2net(photo, None, curio_output_file, max_windows=int([!! max_windows !!]))"""
#: A node that returns the ids of the tiles Extract Sidewalks ran on.
COVERED_CODE = 'return [!! input_0:coverage !!]["tile_id"].tolist()'


def _shipped(template: str) -> str:
    """The code that the package's node *template* comes with."""
    return (PACKAGE / TEMPLATES[template]["source"]).read_text(encoding="utf-8")


def _tile2net(node_id: str, template: str, x: int, code: str, *, tags: tuple = (), **more) -> dict:
    """The package's node *template*, which runs *code*, with the widgets it
    comes with and the selection *tags*."""
    return _node(node_id, f"{PACKAGE.name.partition('@')[0]}/{template}", x, code, metadata={
        "keywords": [], "widgets": TEMPLATES[template]["widgets"], **({"selections": list(tags)} if tags else {}),
    }, **more)


def _extract_sidewalks(tiles: list[Tile], x: int, **more) -> dict:
    """Extract Sidewalks on the stand-in, with the map's tag, which holds *tiles*."""
    return _tile2net(EXTRACT, "extract-sidewalks", x, EXTRACT_CODE, tags=({**EMPTY_TAG, "ids": _ids(tiles)},), **more)


def _with_tile2net(backend: str, token: str, spec: dict, photo: str | None = None) -> str:
    """The id of a new dataflow of *spec*, of the one signed in as *token*, with
    Tile2Net's package and *photo*, if any, added to it. That downloads no weights."""
    dataflow = _new_dataflow(backend, token, spec, photo)
    api_json(f"{backend}/api/packages/projects/{dataflow}/install", token, method="POST",
             payload={"dirName": PACKAGE.name}, timeout=120)
    return dataflow


#: The document that a map of the photo starts with, as a map holds it once
#: somebody has edited it. Until then the map is saved with none.
WRITTEN = json.dumps({"map": {"basemap": STARTS_WITH, "layerRefs": []}}, indent=2)


def _sidewalks_of_a_photo(
    backend: str, token: str, name: str, *, document: str = WRITTEN, tiles: tuple = (DROPPED,), **settings,
) -> str:
    """The id of the new dataflow *name*, with *settings*: the county's photo, the
    map it feeds, which is saved with *document*, Extract Sidewalks, which reads the
    photo from the map and the tiles from its tag, and the node that returns the
    tiles it ran on. The photo is loaded and saved, so the map draws as the dataflow
    is opened. The tag holds *tiles*, the tile DROPPED alone by default, and the map
    opens on them when its document has no camera."""
    added = _add_photo(backend, token, COOK)
    loader = _node(LOADER, LOADING, 0, _loads(added), saveOutputDataset=True)
    spec = _spec(name, [
        loader, _node(MAP, AUTARK, 700, document, width=500, height=400),
        _extract_sidewalks(list(tiles), 1250, y=560), _node(READER, PYTHON, 1800, COVERED_CODE),
    ], [(LOADER, MAP, "in"), (MAP, EXTRACT, "in"), (EXTRACT, READER, "in")])
    spec["dataflow"].update(settings)
    dataflow = _with_tile2net(backend, token, spec, added)
    _play_and_save(backend, token, dataflow, {"dataflow": {"nodes": [loader]}})
    return dataflow


def _tiles_here(backend: str, token: str) -> int:
    """How many tiles of the photo that the one signed in as *token* added Curio
    has, as the photo's page says."""
    endpoints = api_json(f"{backend}/api/datasets/catalog?format=endpoint", token)["items"]
    [photo] = [item["id"] for item in endpoints if item["origin"] == "imported"]
    return api_json(f"{backend}/api/discovery/collections/{photo}", token)["tilesHere"]["count"]


def _open_again(page, base: str, dataflow: str) -> None:
    """Save *dataflow*, which *page* shows, leave it, and open it until its map is drawn."""
    save_dataflow(page)
    page.goto(f"{base}/projects")
    page.wait_for_load_state("domcontentloaded")
    _open_drawn(page, base, dataflow, "owner", whose="the owner's, in the dataflow opened again,")


# ---------------------------------------------------------------------------
# The photo, its map and Extract Sidewalks
# ---------------------------------------------------------------------------

def _plays(page, node: str, when: str) -> None:
    """A person plays *node* *when*, and its run ends well."""
    frame_nodes(page, [node])
    ended = play_node_and_wait_for_its_run(page, node, node_type=PYTHON)
    assert ended == "done", f"{when}, the run of {node} failed: {read_node_error_text(node_locator(page, node))}"


def _finds_sidewalks_on(page, tiles: list[Tile], when: str) -> None:
    """Extract Sidewalks, played *when* its tag holds *tiles*, runs on one window
    of the photo and returns a row for each of them and for no other tile."""
    _holds(page, _ids(tiles), when, node=EXTRACT)
    _plays(page, EXTRACT, when)
    printed = read_node_output_text(page, EXTRACT)
    assert printed.count(RAN) == 1, f"{when}, Extract Sidewalks runs on {printed.count(RAN)} windows, not 1: {printed}"
    _plays(page, READER, when)
    covered = _ids_in(page.evaluate(_OUTPUT_ARTIFACT_JS, READER))
    assert covered == _ids(tiles), f"{when}, Extract Sidewalks ran on the tiles {covered}, not on {_ids(tiles)}"
    frame_nodes(page, [MAP, READER])


@pytest.mark.parametrize("document", [WRITTEN, ""], ids=["written", "nobody-has-edited"])
def test_extract_sidewalks_runs_on_the_tiles_a_person_selects_and_needs_a_run_again_once_one_is_dropped(
    app_frontend: "FrontendPage", current_server: str, page, document: str,
):
    """A double-click from farther out selects 16 tiles, and Extract Sidewalks
    finds sidewalks on them. Another one, from close up, drops a tile: the node now
    needs a run, and none starts by itself, though the dataflow runs its stale
    nodes when a widget changes. Played, it finds sidewalks on the other 15. The
    dataflow saved, left and opened again shows the 15 and what was found on them,
    with nothing to run until one more tile is dropped.

    All of it holds on a map whose document is written in it, and on one that nobody
    has edited, which Curio starts with that same document and saves with none."""
    backend, base = current_server, app_frontend.base_url
    token = _sign_in(page, base, backend, "sidewalk_finder")
    up_to_date = node_locator(page, EXTRACT).locator(EXECUTED)
    with photo_tiles_planted(backend, COOK, "photo", TILES), photo_service(page, COOK) as photo:
        before = photo.asked_by_the_backend(backend)
        dataflow = _sidewalks_of_a_photo(
            backend, token, "Sidewalks on selected tiles", document=document, autoRun=True)
        here = _tiles_here(backend, token)
        _open_drawn(page, base, dataflow, "owner", whose="the owner's")
        _double_click(page, DROPPED, zoom=17)
        when = "after a double-click from two zooms farther out"
        _are_lit_on_the_photo(page, photo, TILES, when)
        _finds_sidewalks_on(page, TILES, when)
        expect(up_to_date, "Extract Sidewalks ran, and is up to date").to_have_count(1, timeout=15000)

        runs = len(_runs(backend, token, dataflow))
        _double_click(page, DROPPED, zoom=19)
        when = "after a double-click on one tile from close up"
        _are_lit_on_the_photo(page, photo, KEPT, when)
        expect(up_to_date, "Extract Sidewalks needs a run once a tile is dropped").to_have_count(0, timeout=15000)
        _finds_sidewalks_on(page, KEPT, when)
        expect(up_to_date, "Extract Sidewalks ran again, and is up to date").to_have_count(1, timeout=15000)
        more = len(_runs(backend, token, dataflow)) - runs
        assert more == 2, f"since the tile was dropped, {more} runs started, not the 2 that the person asked for"
        since = Counter(photo.asked_by_the_backend(backend)) - Counter(before)
        assert not since, f"Curio's server downloaded {sorted(since)}, though the tiles selected come with Curio"
        brought = _tiles_here(backend, token) - here
        assert brought == len(TILES), f"the runs brought {brought} tiles of the photo, not the {len(TILES)} selected"

        _open_again(page, base, dataflow)
        when = "in the dataflow opened again"
        _opens_on(page, WHOLE, when)
        _are_lit_on_the_photo(page, photo, KEPT, when)
        _holds(page, _ids(KEPT), when, node=EXTRACT)
        expect(up_to_date, f"{when}, Extract Sidewalks needs no run").to_have_count(1, timeout=30000)
        more = len(_runs(backend, token, dataflow)) - runs - 2
        assert not more, f"{when}, {more} runs started, and nobody asked for one"
        saved = api_json(f"{backend}/api/projects/{dataflow}", token)["spec"]["dataflow"]["nodes"]
        kept = next(node["content"] for node in saved if node["id"] == MAP)
        assert json.loads(kept or "{}") == json.loads(document or "{}"), (
            f"{when}, the map holds a document that nobody wrote: {kept}")

        # The same place from close up, with the four tiles about its middle in view.
        _at_zoom(page, 18)
        _turn_the_wheel(page, MAP, 18, 19, by=-94)
        _double_click(page, PICKED, zoom=19)
        left, when = [tile for tile in KEPT if tile != PICKED], "once one more tile is dropped"
        _are_lit_on_the_photo(page, photo, left, when)
        _holds(page, _ids(left), when, node=EXTRACT)
        expect(up_to_date, f"{when}, Extract Sidewalks needs a run").to_have_count(0, timeout=15000)


def test_a_run_downloads_the_tiles_a_person_selects_that_do_not_come_with_curio(
    app_frontend: "FrontendPage", current_server: str, page, request,
):
    """A double-click selects 16 tiles that neither come with Curio nor were
    downloaded before. Played, Extract Sidewalks finds sidewalks on them, and
    Curio's server asked the photo's service for each of them once, and for no
    other tile."""
    backend, base = current_server, app_frontend.base_url
    take_out_photo_tiles(backend, COOK, "photo", NORTH)
    request.addfinalizer(lambda: take_out_photo_tiles(backend, COOK, "photo", NORTH))
    token = _sign_in(page, base, backend, "sidewalk_loader")
    # The middle of the map is on the line between these 16 tiles and the 16 of the other tests.
    camera = {"center": _corner(TILES[2]), "zoom": 17}
    document = json.dumps({"map": {"basemap": STARTS_WITH, "layerRefs": [], "camera": camera}}, indent=2)
    with photo_service(page, COOK) as photo:
        before = photo.asked_by_the_backend(backend)
        dataflow = _sidewalks_of_a_photo(backend, token, "Sidewalks on new tiles", document=document, tiles=())
        _open_drawn(page, base, dataflow, "owner", whose="the owner's")
        _double_click(page, NORTH[14], zoom=17)
        _finds_sidewalks_on(page, NORTH, "after a double-click north of the tiles that come with Curio")
        since = Counter(photo.asked_by_the_backend(backend)) - Counter(before)
        asked = sorted(photo.tile_asked(address).tile_id for address in since.elements())
        assert asked == _ids(NORTH), f"Curio's server downloaded {asked}, not each of {_ids(NORTH)} once"


def test_a_run_on_the_server_that_no_page_follows_finds_sidewalks_on_the_tiles_a_person_selected(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """A person selects 16 tiles, drops one of them, saves the dataflow and closes
    the page. A run on the server, which no page follows, then finds sidewalks on
    the other 15, in one window, and on no other tile."""
    backend, base = current_server, app_frontend.base_url
    with closing(browser.new_context(**WINDOW)) as owners:
        page = owners.new_page()
        token = _sign_in(page, base, backend, "sidewalk_leaver")
        with photo_service(page, COOK) as photo:
            dataflow = _sidewalks_of_a_photo(backend, token, "Sidewalks that a run on the server finds")
            _open_drawn(page, base, dataflow, "owner", whose="the owner's")
            _double_click(page, DROPPED, zoom=17)
            _holds(page, _ids(TILES), "after a double-click from two zooms farther out", node=EXTRACT)
            _double_click(page, DROPPED, zoom=19)
            when = "after a double-click on one tile from close up"
            _are_lit_on_the_photo(page, photo, KEPT, when)
            _holds(page, _ids(KEPT), when, node=EXTRACT)
            save_dataflow(page)

    started = api_json(f"{backend}/api/projects/{dataflow}/runs", token, method="POST", payload={})
    run = _wait_for_run_to_end(backend, token, dataflow)
    assert run["id"] == started["id"], f"the run that ended is {run['id']}, not {started['id']}, the one started here"
    found = next(step for step in run["steps"] if step["nodeId"] == EXTRACT)
    assert found["status"] == "ok", f"Extract Sidewalks ended in {found['status']}: {found['stderrTail']}"
    printed = found["stdoutTail"] or ""
    assert printed.count(RAN) == 1, f"Extract Sidewalks runs on {printed.count(RAN)} windows, not 1: {printed!r}"
    covered = _read_in(run)
    assert covered == _ids(KEPT), f"the run on the server found sidewalks on {covered}, not on {_ids(KEPT)}"


# ---------------------------------------------------------------------------
# The sidewalks over the photo
# ---------------------------------------------------------------------------

#: The layer of the sidewalks, in a yellow that is nowhere in the photo's tiles.
SIDEWALKS, YELLOW, WIDTH_M = "Sidewalks", (255, 212, 0), 4
LAYER = {"dataRef": "[!! input_1:pedestrian_network_map !!]", "title": SIDEWALKS, "color": "#ffd400", "width": WIDTH_M}


def _sidewalk_of(tile: Tile) -> tuple[float, float, float, float]:
    """Where the sidewalk in the middle of *tile* is drawn: its west, south, east
    and north in Web Mercator metres."""
    west, south, east, north = tile.metres
    middle = (south + north) / 2
    return west, middle - WIDTH_M / 2, east, middle + WIDTH_M / 2


#: Where the sidewalks of the 15 tiles are drawn.
LINES = [_sidewalk_of(tile) for tile in KEPT]


def _wrong_sidewalks(canvas: np.ndarray, view: MapView) -> list[str]:
    """What is wrong with the sidewalks on *canvas*, a map's that shows *view*: one
    crosses the middle of each of the 15 tiles, and none that of the one dropped."""
    told = []
    for tile in TILES:
        left, top, right, bottom = _place(tile.metres, view)
        # The middle row of the tile's pixels with the one to each side, without the ends where two lines may meet.
        row, end = int((top + bottom) / 2), (right - left) / 5
        middle = canvas[row - 1:row + 2, round(left + end):round(right - end)].astype(int)
        crossed = (np.abs(middle - YELLOW).max(axis=2) <= 14).any(axis=0).mean()
        should = 0 if tile == DROPPED else 1
        if crossed != should:
            told.append(f"a sidewalk is drawn over {crossed:.0%} of the middle of the tile {tile.tile_id}, "
                        f"not over {should:.0%} of it")
    return told


def test_the_sidewalks_lie_over_the_photo_on_the_map_whose_tiles_they_were_found_on(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Extract Sidewalks takes the photo from the node that loads it, and the map
    draws what it returns over the photo. The dataflow starts with 15 tiles in the
    map's tag. Run once, it shows a sidewalk over each of those tiles, with the 15
    selected, and Extract Sidewalks needs no other run. The sidewalks take no
    picks: a double-click on one drops the photo's tile under it, and another one
    selects it again."""
    backend, base = current_server, app_frontend.base_url
    token = _sign_in(page, base, backend, "sidewalk_drawer")
    with photo_service(page, COOK) as photo:
        added = _add_photo(backend, token, COOK)
        document = json.dumps({"map": {"basemap": STARTS_WITH, "layerRefs": [LAYER]}}, indent=2)
        spec = _spec("Sidewalks over their photo", [
            _node(LOADER, LOADING, 0, _loads(added)), _extract_sidewalks(KEPT, 0, y=560),
            _node(MAP, AUTARK, 700, document, width=500, height=400),
        ], [(LOADER, MAP, "in"), (LOADER, EXTRACT, "in"), (EXTRACT, MAP, "in_1")])

        def shows_the_sidewalks(when: str) -> None:
            _are_lit_on_the_photo(page, photo, KEPT, when, over=LINES)
            _canvas_shows(page, MAP, lambda canvas: _wrong_sidewalks(
                canvas, _standing(page, MAP, canvas.shape[1::-1])), when)
            layer = _layer(_drawing(page, MAP, _at_rest, f"{when}, the map has to draw every tile it needs"), SIDEWALKS)
            assert layer.get("type") == "polylines" and layer["highlighted"] == [], (
                f"{when}, the sidewalks should be a layer of lines with none picked: {layer}")

        _open_and_run(page, base, _with_tile2net(backend, token, spec, added), MAP)
        frame_nodes(page, [MAP])
        assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the sidewalks over the photo")
        _opens_on(page, WHOLE, "once the dataflow has run")
        shows_the_sidewalks("once the dataflow has run")
        expect(node_locator(page, EXTRACT).locator(EXECUTED), "the map drawn with the tiles it had asks for no run"
               ).to_have_count(1, timeout=15000)

        # From close up, the middle of a tile is the middle of its sidewalk.
        _at_zoom(page, 18)
        _turn_the_wheel(page, MAP, 18, 19, by=-94)
        _double_click(page, PICKED, zoom=19)
        when, left = "after a double-click on a sidewalk", [tile for tile in KEPT if tile != PICKED]
        _are_lit_on_the_photo(page, photo, left, when, over=LINES)
        _holds(page, _ids(left), when, node=EXTRACT)
        _double_click(page, PICKED, zoom=19)
        when = "after another double-click on that sidewalk"
        _holds(page, _ids(KEPT), when, node=EXTRACT)

        # Back where the map opened.
        _turn_the_wheel(page, MAP, 19, 17, by=732)
        _at_zoom(page, 17)
        shows_the_sidewalks(when)
        assert_nothing_over_autark_map(page, MAP)
        save_node_closeup(page, STEM, MAP, test_name="sidewalks-over-the-photo", still=True, sweep_toasts=True)


# ---------------------------------------------------------------------------
# A chart of the tiles
# ---------------------------------------------------------------------------

#: The tile in the north-west of a picture of 12 by 8, with the 16 in its middle.
#: Screen Tiles needs that many: seven blocks of 3 by 3 tiles, whole.
_CORNER = Tile(TILES[0].z, TILES[0].x - 4, TILES[0].y - 2)
_WEST, _SOUTH, _EAST, _NORTH = _CORNER.metres
#: A Python node's picture of them: 256 by 256 cells a tile, the 16 each in its
#: color and the others gray.
WIDE_PICTURE_CODE = f"""import numpy as np
import rasterio
from rasterio.transform import from_origin

colors = np.full((8, 12, 3), 200, dtype="uint8")
colors[2:6, 4:8] = np.array({COLORS}, dtype="uint8").reshape(4, 4, 3)
cells = colors.repeat(256, axis=0).repeat(256, axis=1)
cell = {(_EAST - _WEST) / 256!r}
path = curio_output_file("colors.tif")
with rasterio.open(path, "w", driver="GTiff", width=3072, height=2048, count=3, dtype="uint8", compress="deflate",
                   crs="EPSG:3857", transform=from_origin({_WEST!r}, {_NORTH!r}, cell, cell)) as made:
    made.write(cells.transpose(2, 0, 1))
return rasterio.open(path)"""
#: A node that returns what Screen Tiles says of the 16, in the order of their ids.
SCREENED_CODE = f"""tiles = [!! input_0:tiles !!]
return tiles[tiles["tile_id"].isin({_ids(TILES)})].sort_values("tile_id")"""


def test_a_chart_of_screen_tiles_table_and_the_map_each_light_the_tiles_picked_on_the_other(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Extract Sidewalks and Screen Tiles run on a whole picture, which a map draws
    too. A chart has a bar for each of the 16 tiles in its middle, from Screen
    Tiles' table, and an interaction edge joins it to the map. Tiles selected on the
    map light their bars. A click on a bar lights its tile on the map, and tiles
    selected on the map after it light their bars again."""
    backend, base = current_server, app_frontend.base_url
    whole_picture = EXTRACT_CODE.replace(f"[!! selection {TAG} !!]", "None")
    spec = _spec("A chart of screened tiles", [
        _node(PICTURE, PYTHON, 0, WIDE_PICTURE_CODE), _map_of_the_picture(),
        _tile2net(EXTRACT, "extract-sidewalks", 0, whole_picture, y=560),
        _tile2net(SCREEN, "screen-tiles", 0, _shipped("screen-tiles"), y=1120),
        _node(TABLE, PYTHON, 0, SCREENED_CODE, y=1680),
        _node(CHART, VEGA, 1800, CHART_SPEC.replace("trees", "sidewalk_pixels"), y=520),
    ], [(PICTURE, MAP, "in"), (PICTURE, EXTRACT, "in"), (PICTURE, SCREEN, "in"), (EXTRACT, SCREEN, "in_1"),
        (SCREEN, TABLE, "in"), (TABLE, CHART, "in")])
    spec["dataflow"]["edges"].append(_interaction(MAP, CHART))
    with no_host_but_the_stacks(page):
        token = _sign_in(page, base, backend, "sidewalk_charter")
        _open_and_run(page, base, _with_tile2net(backend, token, spec), MAP)
        frame_nodes(page, [MAP, CHART])
        assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture on a map linked to a chart")
        page.locator(f"#vega{CHART} canvas").first.wait_for(state="attached", timeout=60000)

        def both_light(tiles: list[Tile], when: str) -> None:
            _are_lit(page, tiles, when)
            _bars_are_lit(page, tiles, when)

        both_light([], "before anything is selected")
        _double_click(page, DROPPED, zoom=17)
        both_light(TILES, "after a double-click from two zooms farther out")
        _double_click(page, DROPPED, zoom=19)
        both_light(KEPT, "after a double-click on one tile from close up")

        page.mouse.click(*_bar(page, PICKED))
        frame_nodes(page, [MAP, CHART])
        _are_lit(page, [PICKED], "after a click on the bar of a tile")
        _double_click(page, DROPPED, zoom=17)
        both_light(TILES, "after a double-click on the map that is newer than the click on the chart")


# ---------------------------------------------------------------------------
# With no tile
# ---------------------------------------------------------------------------

#: What Extract Sidewalks says as it comes, and with a tag that holds nothing.
NONE_NAMED = ("No tile is named yet. Select tiles on a map of this photo, press Add selection in this node's Widgets "
              "tab, and put its tag after tiles=.")
NONE_SELECTED = "No tile is selected. Double-click tiles on the map, then run this node again."
#: How long a run that has nothing to do may take, on a busy runner too.
SOON_S = 25


def _says_at_once(page, backend: str, token: str, dataflow: str, words: str) -> None:
    """Extract Sidewalks, the node READER here, ends its run with *words* and
    nothing else, before its model's weights are downloaded for it. A run that
    does not end is stopped."""
    model, went_on = PACKAGE.name, "Extract Sidewalks went on to its model's weights, 578 MB, with no tile to run on"
    assert _downloads_on_first_use(backend, token, model), f"the weights of {model} are here before the node runs"
    frame_nodes(page, [READER])
    watch_node_run(page, READER)
    play_node(page, READER)
    try:
        ended = wait_for_node_run_to_end(page, READER, timeout_ms=SOON_S * 1000)
    except AssertionError:
        shown = read_node_output_text(page, READER)
        with suppress(Exception):  # A run that has just ended is not there to stop.
            run = _latest_run(backend, token, dataflow)["id"]
            api_json(f"{backend}/api/runs/{run}/cancel", token, method="POST", payload={}, dataflow=dataflow)
        raise AssertionError(f"{went_on}: {SOON_S} s after Play its run had not ended, and this test stopped it. "
                             f"It showed {shown!r}, and should have said at once: {words}") from None
    assert _downloads_on_first_use(backend, token, model), f"{went_on}: they are here now. It should have said: {words}"
    said = read_node_error_text(node_locator(page, READER))
    assert (ended, said) == ("error", words), f"Extract Sidewalks ended in {ended} and says {said!r}, not {words!r}"
    shown = read_node_output_text(page, READER)
    assert words in shown, f"under its code, Extract Sidewalks shows {shown!r}, not {words!r}"


def test_extract_sidewalks_says_at_once_that_it_has_no_tile_and_downloads_no_weights(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Extract Sidewalks has the code it comes with, which loads the model too, with
    the map's tag after ``tiles=``. The tiles a person selects are in the tag, and
    still are once the dataflow is saved, left and opened again. Run once they are
    all dropped, the node says so, at once and with nothing downloaded. With no tag
    in its code, as it comes, it says how to name tiles."""
    backend, base, code = current_server, app_frontend.base_url, _shipped("extract-sidewalks")
    token = _sign_in(page, base, backend, "sidewalk_starter")
    with photo_service(page, COOK) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        added = _add_photo(backend, token, COOK)
        loader = _node(LOADER, LOADING, 0, _loads(added), saveOutputDataset=True)
        camera = {"center": _corner(CHICAGO), "zoom": 17}
        document = json.dumps({"map": {"basemap": STARTS_WITH, "layerRefs": [], "camera": camera}}, indent=2)
        # The checks of a node with the map's tag are of the node READER.
        spec = _spec("Extract Sidewalks with no tile", [
            loader, _node(MAP, AUTARK, 700, document, width=500, height=400),
            _tile2net(READER, "extract-sidewalks", 1250, code, height=560),
        ], [(LOADER, MAP, "in"), (MAP, READER, "in")])
        dataflow = _with_tile2net(backend, token, spec, added)
        _play_and_save(backend, token, dataflow, {"dataflow": {"nodes": [loader]}})
        _open_drawn(page, base, dataflow, "owner", whose="the owner's")

        _add_the_tag(page)
        set_node_code(page, READER, code.replace("tiles=None", f"tiles=[!! selection {TAG} !!]"))
        frame_nodes(page, [MAP, READER])
        _double_click(page, WHOLE, zoom=17)
        _holds(page, _ids(TILES), "after a double-click from two zooms farther out")
        _open_again(page, base, dataflow)
        when = "in the dataflow opened again"
        _are_lit_on_the_photo(page, photo, TILES, when)
        _holds(page, _ids(TILES), when)

        # The node shows one tab at a time, so its code and its tag are a frame each.
        _open_tab(page, READER, "code")
        save_node_closeup(page, STEM, READER, test_name="extract-sidewalks-code", still=True, sweep_toasts=True)
        _open_tab(page, READER, "widgets")
        _wait_for_tag_state(page, READER, TAG, "16 selected", when)
        save_node_closeup(page, STEM, READER, test_name="extract-sidewalks-widgets", still=True, sweep_toasts=True)

        _open_tab(page, READER, "code")
        frame_nodes(page, [MAP, READER])
        _double_click(page, WHOLE, zoom=17)
        _holds(page, [], "after another double-click on the 16 tiles")
        _says_at_once(page, backend, token, dataflow, NONE_SELECTED)
        set_node_code(page, READER, code)
        _says_at_once(page, backend, token, dataflow, NONE_NAMED)
        _asked_the_service_alone(photo, asked, backend, before)

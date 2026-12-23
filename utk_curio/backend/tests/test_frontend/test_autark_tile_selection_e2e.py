"""A person selects map tiles on an Autark map, with no network.

A Python node makes a picture that lies on the 4 by 4 map tiles of zoom 19 in one
tile of zoom 17, each tile of one flat color of its own. An Autark map draws the
picture as map tiles, which Curio's own server gives it, and lets people select
them (``"isPick": true, "pickZoom": 19``: docs/USAGE.md, "Select tiles on a
map"). A second Python node returns what the map's selection tag holds,
``[!! selection tiles !!]``. So every scene makes all it needs: there is no photo,
no service and no file, and the page asks no host but the test stack's.

After each thing a person does, three readings must agree (``_are_selected``):
the tiles the map says are selected, the color of each of the 16 on its canvas,
and the ids the second node returns once it is run. Here are:

- the six steps of selecting: one tile, a block of them from farther out, one
  dropped from close up, Click switched off, and a map that selects none;
- the form that adds the tag;
- the map drawn again, and the dataflow opened again, with the tiles they had;
- what a selection runs: nothing;
- a selection that outlives the link its map's tiles came by.

Whom else a selection reaches, a linked chart, another person, an agent, a run on
the server and a dashboard, is in ``test_autark_tile_selection_shared_e2e.py``,
which uses this module's picture and its checks. The tiles of an aerial photo are
selected in ``test_photo_tiles_select_e2e.py``. The maps need WebGPU, so these
run on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import numpy as np
import pytest
from playwright.sync_api import expect

from utk_curio.common.tile_grid import Tile, tiles_of_ids

from .test_agent_view_pictures_e2e import _node
from .test_agent_widget_auto_run_e2e import EXECUTED
from .test_auto_run_e2e import READS_ID, _move_slider, _runs, _wait_for_output
from .test_auto_run_e2e import _spec as _with_a_slider
from .test_autark_map_keys_e2e import _VIEWS_JS, _drawing
from .test_autark_map_zoom_pick_e2e import _CANVAS_JS, _wait_for
from .test_map_tile_links_e2e import _account
from .test_map_tiles_e2e import AUTARK, PYTHON, TileRequests, _new_dataflow
from .test_photo_tiles_map_e2e import (
    RUN_MS,
    SQUARES,
    SQUARES_CODE,
    SQUARES_TITLE,
    _canvas_shows,
    _map,
    _open,
    _open_and_run,
    _pick,
    _press,
    _spec,
    _tiles_lit,
)
from .test_selection_tags_e2e import _TAG_IDS_JS, _open_tab, _panel, _wait_for_tag_state
from .test_server_run_e2e import _latest_run, _wait_for_run_to_end
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    MapView,
    api_json,
    assert_autark_map_drawn,
    frame_nodes,
    load_artifact_as_dict,
    no_host_but_the_stacks,
    node_locator,
    park_pointer,
    play_node_and_wait_for_its_run,
    read_node_error_text,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    stub_db_login,
    wait_for_changes_kept,
    wait_for_node_done,
    watch_node_run,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "autark-tile-selection"

#: The node that makes the picture, the map that draws it, and the node that
#: reads what is selected on the map.
PICTURE, MAP, READER = "tiles-picture", "tiles-map", "tiles-reader"
#: What the map calls the picture, and what the tag on the map is called.
TITLE, TAG = "Colors", "tiles"

# ---------------------------------------------------------------------------
# The picture, and the dataflow that draws it
# ---------------------------------------------------------------------------

#: The zoom of the tiles people select, the tile two zooms out that holds the
#: picture, and the picture's 16 tiles, row by row from the north-west.
ZOOM, WHOLE = 19, Tile(17, 33632, 48716)
TILES = tiles_of_ids([WHOLE.tile_id], ZOOM).listed(16)
#: The color of each of them. Any two are at least 100 apart in one channel, and
#: so is each from the color Autark lays over a selected tile.
COLORS = [
    (10, 10, 10), (245, 128, 128), (128, 10, 10), (245, 245, 128),
    (245, 128, 245), (128, 128, 10), (245, 10, 245), (128, 245, 10),
    (10, 10, 128), (128, 10, 245), (10, 128, 10), (10, 10, 245),
    (245, 128, 10), (10, 245, 10), (128, 10, 128), (245, 245, 10),
]
#: How far a channel in the middle of a tile may be from the color it should
#: have: a map tile is a WebP, which keeps colors nearly, not exactly.
NEAR = 8

_WEST, _SOUTH, _EAST, _NORTH = WHOLE.metres
#: A Python node's picture of them: 256 by 256 cells a tile.
PICTURE_CODE = f"""import numpy as np
import rasterio
from rasterio.transform import from_origin

colors = np.array({COLORS}, dtype="uint8").reshape(4, 4, 3)
cells = colors.repeat(256, axis=0).repeat(256, axis=1)
cell = {(_EAST - _WEST) / 1024!r}
path = curio_output_file("colors.tif")
with rasterio.open(path, "w", driver="GTiff", width=1024, height=1024, count=3, dtype="uint8",
                   crs="EPSG:3857", transform=from_origin({_WEST!r}, {_NORTH!r}, cell, cell)) as made:
    made.write(cells.transpose(2, 0, 1))
return rasterio.open(path)"""

#: A node that returns the ids the map's tag holds.
READER_CODE = f"return [!! selection {TAG} !!]"
#: That tag, as the node keeps it before anything is selected.
EMPTY_TAG = {"name": TAG, "node": MAP, "column": "tile_id", "ids": []}


def _map_of_the_picture(*, picks: bool = True, **more) -> dict:
    """The map. Its node is large enough that the map opens on all of the
    picture in its tiles of zoom 19. Unless it *picks*, its document lets nobody
    select them."""
    basemap = {"source": {"urlTemplate": "input_0", "attribution": ""}, "title": TITLE,
               **({"isPick": True} if picks else {}), "pickZoom": ZOOM}
    document = json.dumps({"map": {"basemap": basemap, "layerRefs": []}}, indent=2)
    return _node(MAP, AUTARK, 700, document, **{"width": 1000, "height": 1000, **more})


def _reader(code: str = READER_CODE, *, tagged: bool = True, **more) -> dict:
    """The node that returns what the map's tag holds, or runs another *code*.
    It has the tag once it is *tagged*."""
    return _node(READER, PYTHON, 1800, code,
                 metadata={"keywords": [], **({"selections": [EMPTY_TAG]} if tagged else {})}, **more)


def _picture_dataflow(name: str, mapped: dict | None = None, reader: dict | None = None, *, more: tuple = (),
                      fed: tuple = (), kept: bool = False, **settings) -> dict:
    """The dataflow *name*: the picture, the map it feeds and the node that
    reads the map's tag, with *more* nodes, each *fed* as :func:`_spec` takes
    them, and *settings* of the dataflow. A picture that is *kept* is saved with
    the dataflow, whose map then draws as it is opened."""
    picture = _node(PICTURE, PYTHON, 0, PICTURE_CODE, **({"saveOutputDataset": True} if kept else {}))
    spec = _spec(name, [picture, mapped or _map_of_the_picture(), reader or _reader(), *more],
                 [(PICTURE, MAP, "in"), *fed])
    spec["dataflow"].update(settings)
    return spec


# ---------------------------------------------------------------------------
# What a person does
# ---------------------------------------------------------------------------

def _sign_in(page, base: str, backend: str, who: str) -> str:
    """Sign a new account in on *page*. Returns its token."""
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, who)
    stub_db_login(page, base, backend, username=username, name=who.replace("_", " ").title())
    return token


def _open_the_form(page):
    """The form that adds a selection to the node that reads the map, opened in
    the node's Widgets tab."""
    frame_nodes(page, [READER])
    _open_tab(page, READER, "widgets")
    panel = _panel(page, READER)
    panel.get_by_role("button", name="Add selection", exact=True).click()
    form = panel.locator("[data-selection-form]")
    expect(form).to_be_visible(timeout=15000)
    return form


def _add_the_tag(page) -> None:
    """Add the map's tag to the node that reads it, as the form suggests it."""
    form = _open_the_form(page)
    expect(form.get_by_label("Selection view")).to_have_value(MAP)
    expect(form.get_by_label("Selection id column")).to_have_value("tile_id")
    expect(form.get_by_label("Selection tag name")).to_have_value(TAG)
    form.get_by_role("button", name="Add selection tag", exact=True).click()
    _wait_for_tag_state(page, READER, TAG, "Nothing selected", "Once the form has added the tag")


def _at_rest(drawn: dict) -> bool:
    """Whether the map *drawn* has every tile its view needs."""
    tiles = drawn.get("tiles") or {}
    return bool(tiles.get("settled")) and tiles["missing"] == 0


def _standing(page, node: str = MAP, size: tuple[int, int] | None = None) -> MapView:
    """What the map of *node* shows now, wherever a person took it, on a canvas
    of *size*, a width and a height: the one the page lays out, by default."""
    views = page.evaluate(_VIEWS_JS, node)
    assert views and views[0], f"the page tells no view of the map of {node}"
    return MapView.standing(views[0], *(size or page.evaluate(_CANVAS_JS, node)["laidOut"]))


def _turn_the_wheel(page, node: str, seen: int, zoom: int, *, by: int | None = None) -> None:
    """Turn the wheel over the middle of *node*'s map, which draws its tiles of
    zoom *seen*, a zoom closer to *zoom*, or *by* that many pixels."""
    canvas = page.locator(f"#autk-grammar-map-{node}").bounding_box()
    assert canvas, f"the map of {node} is not on the page"
    page.mouse.move(canvas["x"] + canvas["width"] / 2, canvas["y"] + canvas["height"] / 2)
    # A turn of 500 pixels doubles how high the camera is, and one of -250 halves it.
    page.mouse.wheel(0, by or (500 if seen > zoom else -250))
    _drawing(page, node, lambda now: now["tiles"]["zoom"] != seen,
             f"the wheel turned over the map toward zoom {zoom}, and it still draws its tiles of zoom {seen}")


def _at_zoom(page, zoom: int, *, node: str = MAP) -> MapView:
    """What the map shows once it draws its tiles of *zoom*, every one of them
    there. Which zoom it draws is read from the map, and the wheel is turned
    until it is that one."""
    for _turn in range(6):
        seen = _drawing(page, node, _at_rest, f"the map on its way to zoom {zoom} has to draw every tile it needs"
                        )["tiles"]["zoom"]
        if seen == zoom:
            return _standing(page, node)
        _turn_the_wheel(page, node, seen, zoom)
    raise AssertionError(f"six turns of the wheel did not bring the map to its tiles of zoom {zoom}: the last it drew "
                         f"were of zoom {seen}")


def _double_click(page, tile: Tile, *, zoom: int, node: str = MAP) -> None:
    """Double-click the middle of *tile* on the map, from where the map draws
    its tiles of *zoom*."""
    _pick(page, tile.metres, _at_zoom(page, zoom, node=node), node=node)


def _open_the_maps_menu(page, node: str = MAP) -> None:
    node_locator(page, node).locator('[id^="autkMapUi-"]').click()


# ---------------------------------------------------------------------------
# What is selected
# ---------------------------------------------------------------------------

def _ids(tiles: list[Tile]) -> list[str]:
    return sorted(tile.tile_id for tile in tiles)


def _tag(page, *, node: str = READER, name: str = TAG) -> list[str] | None:
    """The ids the tag *name* of *node* holds on this page, in order; None when
    it holds how many there are instead."""
    ids = page.evaluate(_TAG_IDS_JS, [node, name])
    return None if ids is None else sorted(ids)


def _holds(page, ids: list[str], when: str, *, node: str = READER, name: str = TAG) -> None:
    """The tag holds *ids*, within 30 s."""
    held = _wait_for(lambda: _tag(page, node=node, name=name), ids)
    assert held == ids, f"{when}, the tag {name} of {node} holds {held}, not {ids}"


def _ids_in(artifact: str | None) -> list[str]:
    """The ids the node that reads the tag returned, in order: *artifact* is
    what one of its runs kept."""
    assert artifact, "the node that reads the tag has returned nothing"
    stored = load_artifact_as_dict(artifact)
    assert stored["dataType"] == "list", f"the node that reads the tag returned no list: {str(stored)[:500]}"
    return sorted(item["data"] for item in stored["data"])


def _read_in(run: dict) -> list[str]:
    """The ids that node returned in *run*, one on the server."""
    step = next(each for each in run["steps"] if each["nodeId"] == READER)
    assert step["status"] == "ok", f"the node that reads the tag ended in {step['status']}: {step['stderrTail']}"
    return _ids_in(step["outputPath"])


def _middle(canvas: np.ndarray, view: MapView, tile: Tile) -> np.ndarray:
    """The mean color of the 9 by 9 pixels in the middle of *tile* on *canvas*,
    a map's that shows *view*."""
    west, south, east, north = tile.metres
    x, y = (int(at) for at in view.pixel((west + east) / 2, (south + north) / 2))
    pixels = canvas[max(y - 4, 0):y + 5, max(x - 4, 0):x + 5]
    assert pixels.shape == (9, 9, 3), (
        f"the middle of the tile {tile.tile_id} is off the map's canvas, at {(x, y)} of {canvas.shape[1]} by "
        f"{canvas.shape[0]} pixels")
    return pixels.reshape(-1, 3).mean(axis=0)


def _wrongly_lit(tiles: list[Tile], seen: np.ndarray, own: np.ndarray, ids: list[str], highlight: dict, *,
                 near: float = NEAR) -> list[str]:
    """Which of *tiles* do not have the color they should on a map: *seen* is
    the color of each there. A tile that is not selected has its *own* color. One
    of *ids*, those selected, has the color *highlight* laid over its own. How
    much of it is laid over a tile is measured on the tiles selected: it is the
    same for all of them, and enough to tell any tile selected from one that is
    not. A color is right when each channel of it is within *near*."""
    selected = np.array([tile.tile_id in ids for tile in tiles])
    over = np.array([highlight[channel] for channel in "rgb"], float) - own
    laid = 0.0
    if selected.any():
        laid = float(np.median(((seen - own) * over).sum(axis=1)[selected] / (over ** 2).sum(axis=1)[selected]))
        if np.abs(laid * over).max(axis=1).min() <= 2 * near:
            return [f"the tiles selected have {laid:.0%} of the color {highlight} laid over their own, too little to "
                    "tell them from the others"]
    should = own + laid * over * selected[:, None]
    return [
        f"the tile {tile.tile_id} is {tuple(one.round().astype(int).tolist())}, not "
        f"{tuple(other.round().astype(int).tolist())}, its color when it is {'' if lit else 'not '}selected"
        for tile, one, other, lit in zip(tiles, seen, should, selected) if np.abs(one - other).max() > near
    ]


def _wrong_colors(canvas: np.ndarray, view: MapView, ids: list[str], highlight: dict) -> list[str]:
    """Which of the picture's 16 tiles do not have the color they should on
    *canvas*, a map's that shows *view*, when *ids* are selected."""
    seen = np.array([_middle(canvas, view, tile) for tile in TILES])
    return _wrongly_lit(TILES, seen, np.array(COLORS, float), ids, highlight)


def _are_lit(page, tiles: list[Tile], when: str, *, node: str = MAP) -> None:
    """*tiles*, and no other, are selected on the map *when*: the map says so,
    and its canvas shows it."""
    ids = _ids(tiles)
    # A pointer left over the map can light the tile under it.
    park_pointer(page, bare=True)
    drawn = _drawing(page, node, lambda now: _at_rest(now) and _tiles_lit(now, TITLE, ZOOM) == ids,
                     f"{when}, the map should have {ids or 'no tile'} selected")
    _canvas_shows(page, node, lambda canvas: _wrong_colors(canvas, _standing(page, node, canvas.shape[1::-1]), ids,
                                                           drawn["highlightColor"]), when)


def _are_read(page, tiles: list[Tile], when: str) -> None:
    """The node that reads the map's tag returns the ids of *tiles*, and no
    other, once it is run *when*."""
    ids = _ids(tiles)
    _holds(page, ids, when)
    ended = play_node_and_wait_for_its_run(page, READER)
    assert ended == "done", (
        f"{when}, the node that reads the tag failed: {read_node_error_text(node_locator(page, READER))}")
    returned = _ids_in(page.evaluate(_OUTPUT_ARTIFACT_JS, READER))
    assert returned == ids, f"{when}, the node that reads the tag returned {returned}, not {ids}"


def _are_selected(page, tiles: list[Tile], when: str) -> None:
    """*tiles*, and no other, are selected *when*, by three readings: what the
    map says, what its canvas shows, and what a node that reads its tag
    returns."""
    _are_lit(page, tiles, when)
    _are_read(page, tiles, when)


# ---------------------------------------------------------------------------
# Selecting
# ---------------------------------------------------------------------------

def test_a_double_click_selects_the_tiles_a_map_draws_under_it_and_drops_them_again(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The six steps of a person who selects tiles of the picture. What is
    selected is checked after each of them, on the map, on its canvas and in
    what a node that reads the map's tag returns."""
    backend, base = current_server, app_frontend.base_url
    # The second tile from the west in the second row from the north, and the four that one tile of zoom 18 holds.
    tile, four = TILES[5], [TILES[0], TILES[1], TILES[4], TILES[5]]
    with no_host_but_the_stacks(page):
        token = _sign_in(page, base, backend, "tile_picker")
        spec = _picture_dataflow("Selecting map tiles", reader=_reader(tagged=False))
        _open(page, base, _new_dataflow(backend, token, spec), "owner")
        _add_the_tag(page)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        wait_for_node_done(page, MAP, node_type="autk-grammar")
        frame_nodes(page, [MAP, READER])
        assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture of 16 tiles")

        # 1. At the start nothing is selected.
        _are_selected(page, [], "before any double-click")

        # 2. A double-click on a tile selects that tile alone, and another one drops it.
        _double_click(page, tile, zoom=19)
        _are_selected(page, [tile], "after a double-click on a tile")
        _double_click(page, tile, zoom=19)
        _are_selected(page, [], "after another double-click on that tile")

        # 3. One zoom farther out a double-click selects 4 tiles, and two zooms out all 16, those selected already
        #    among them. Once all of them are, it drops them.
        _double_click(page, tile, zoom=18)
        _are_selected(page, four, "after a double-click from one zoom farther out")
        _double_click(page, tile, zoom=17)
        _are_selected(page, TILES, "after a double-click from two zooms out, with 4 tiles selected already")
        _double_click(page, tile, zoom=17)
        _are_selected(page, [], "after a double-click from two zooms out, with all 16 selected already")
        _double_click(page, tile, zoom=17)
        _are_selected(page, TILES, "after a double-click from two zooms out, with none selected already")

        # 4. Back at zoom 19 a double-click drops one tile and leaves 15.
        _double_click(page, tile, zoom=19)
        _are_selected(page, [other for other in TILES if other != tile], "after a double-click on one tile of the 16")

        # 5. Click switched off in the map's own menu, two presses on, leaves none.
        _open_the_maps_menu(page)
        _press(page, TITLE, now="Click", node=MAP)
        _press(page, TITLE, now="Hover + Click", node=MAP)
        _are_selected(page, [], "once Click is switched off in the map's menu")

        # 6. On the same map without isPick a double-click selects nothing.
        spec = _picture_dataflow("A map whose tiles nobody selects", _map_of_the_picture(picks=False))
        _open_and_run(page, base, _new_dataflow(backend, token, spec), MAP)
        frame_nodes(page, [MAP, READER])
        assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture on a map without isPick")
        _double_click(page, tile, zoom=19)
        _are_selected(page, [], "after a double-click on a map without isPick")
        # The double-click did reach the map: once its menu gives the picture Click, the next one, on another tile,
        # selects that tile, and no trace is left of the first.
        _open_the_maps_menu(page)
        _press(page, TITLE, now="Interaction only", node=MAP)
        _press(page, TITLE, now="Hover", node=MAP)
        _double_click(page, TILES[10], zoom=19)
        _are_lit(page, [TILES[10]], "after a double-click once Click is switched on in the map's menu")


def test_the_form_that_adds_a_selection_names_a_maps_tiles_by_their_id_before_the_map_is_drawn(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """In the Widgets tab of a node, Add selection offers the map whose tiles
    people select. Nothing has run yet, and the form is ready all the same: it
    identifies the tiles by ``tile_id``, the one choice there is, and suggests
    the name ``tiles`` for the tag."""
    backend, base = current_server, app_frontend.base_url
    token = _sign_in(page, base, backend, "tile_tagger")
    # The node is tall enough to show the form whole.
    spec = _picture_dataflow("A tag on a map's tiles", _map_of_the_picture(title="Colors of 16 tiles"),
                             _reader("return []", tagged=False, height=480))
    _open(page, base, _new_dataflow(backend, token, spec), "owner")
    form = _open_the_form(page)
    view, column = form.get_by_label("Selection view"), form.get_by_label("Selection id column")
    expect(view.locator("option")).to_have_count(1)
    expect(view).to_have_value(MAP)
    expect(form).to_contain_text("Identify the tiles by")
    expect(column.locator("option")).to_have_text(["tile_id"])
    expect(form.get_by_label("Selection tag name")).to_have_value(TAG)
    expect(form.locator("[data-selection-problem]")).to_have_count(0)
    expect(form.get_by_role("button", name="Add selection tag", exact=True)).to_be_enabled()
    save_node_closeup(page, STEM, READER, test_name="form", still=True, sweep_toasts=True)


# ---------------------------------------------------------------------------
# What stays
# ---------------------------------------------------------------------------

#: The node that makes squares, the map that draws them and picks them by their
#: rows, and the node that reads which are picked.
SHAPES, ROWS, ROWS_READER = "tiles-squares", "tiles-squares-map", "tiles-squares-reader"


def test_the_tiles_selected_come_back_when_the_map_is_drawn_again_and_when_the_dataflow_is_opened_again(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Four tiles taken from farther out and one more from close up. The map run
    again shows the five, and the node that read them has nothing new to run.
    The dataflow saved, left and opened again shows them once it is run, and the
    node reads them in that very run. A map that picks the rows of a layer, in
    the same dataflow, is drawn again with none, and its tag is emptied."""
    backend, base = current_server, app_frontend.base_url
    squares = {"layerRefs": [{"dataRef": "input_0", "title": SQUARES_TITLE, "getFnv": "number", "isPick": True}]}
    picked = {"name": "squares", "node": ROWS, "column": "number", "ids": []}
    spec = _picture_dataflow("Selected map tiles that stay", more=(
        _node(SHAPES, PYTHON, 0, SQUARES_CODE, y=1200), _map(ROWS, squares, y=1200),
        _node(ROWS_READER, PYTHON, 1400, "return [!! selection squares !!]", y=1200,
              metadata={"keywords": [], "selections": [picked]}),
    ), fed=((SHAPES, ROWS, "in"),))
    token = _sign_in(page, base, backend, "tile_keeper")
    dataflow = _new_dataflow(backend, token, spec)
    _open_and_run(page, base, dataflow, MAP, ROWS)

    frame_nodes(page, [ROWS, ROWS_READER])
    assert_autark_map_drawn(page, ROWS, timeout=120000, attach_as="squares picked by their rows")
    _pick(page, SQUARES[13], _standing(page, ROWS), node=ROWS)
    _holds(page, ["13"], "after a pick on a square", node=ROWS_READER, name="squares")

    frame_nodes(page, [MAP, READER])
    assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture before it is drawn again")
    five = [TILES[0], TILES[1], TILES[4], TILES[5], TILES[10]]
    _double_click(page, TILES[5], zoom=18)
    _double_click(page, TILES[10], zoom=19)
    _are_selected(page, five, "after a block of 4 from farther out and one more tile from close up")

    # The map drawn again.
    read = node_locator(page, READER).locator(EXECUTED)
    expect(read).to_have_count(1, timeout=15000)
    assert play_node_and_wait_for_its_run(page, MAP, node_type="autk-grammar") == "done"
    _are_lit(page, five, "on the map drawn again")
    _holds(page, _ids(five), "once the map is drawn again")
    expect(read, "the map drawn again with the tiles it had marks the node that read them as out of date"
           ).to_have_count(1)

    # A layer's rows, picked on a map drawn again, are not.
    frame_nodes(page, [ROWS, ROWS_READER])
    assert play_node_and_wait_for_its_run(page, ROWS, node_type="autk-grammar") == "done"
    _holds(page, [], "once the map of the squares is drawn again", node=ROWS_READER, name="squares")

    # The dataflow saved, left and opened again.
    save_dataflow(page)
    page.goto(f"{base}/projects")
    page.wait_for_load_state("domcontentloaded")
    _open_and_run(page, base, dataflow, MAP)
    returned = _read_in(_wait_for_run_to_end(backend, token, dataflow))
    assert returned == _ids(five), (
        f"the first run of the dataflow opened again read {returned}, not the {_ids(five)} it was saved with")
    frame_nodes(page, [MAP, READER])
    assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture in the dataflow opened again")
    _are_selected(page, five, "in the dataflow opened again and run")
    save_node_closeup(page, STEM, MAP, test_name="block-and-one", still=True, sweep_toasts=True)


def test_selecting_tiles_runs_nothing_and_marks_the_node_that_reads_them(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The dataflow runs its stale nodes automatically. A double-click on the
    map still runs nothing: it marks the node that reads the tag as needing a
    run, and no other. A slider moved after it, in a node apart, does start a
    run, which holds the slider's node alone: the double-click asked for none
    before it. The node that reads the tag runs when a person runs it."""
    backend, base = current_server, app_frontend.base_url
    slider = next(node for node in _with_a_slider()["dataflow"]["nodes"] if node["id"] == READS_ID)
    spec = _picture_dataflow("Selecting map tiles runs nothing", more=({**slider, "x": 1800, "y": 600},), autoRun=True)
    token = _sign_in(page, base, backend, "tile_runner")
    dataflow = _new_dataflow(backend, token, spec)
    _open_and_run(page, base, dataflow, MAP)
    frame_nodes(page, [MAP, READER])
    assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture in a dataflow that runs its stale nodes")
    done = {node: node_locator(page, node).locator(EXECUTED) for node in (PICTURE, MAP, READER, READS_ID)}
    for node, mark in done.items():
        expect(mark, f"{node} ran, and is up to date").to_have_count(1, timeout=15000)
        if node != READS_ID:
            watch_node_run(page, node)
    before = len(_runs(backend, token, dataflow))

    _double_click(page, TILES[5], zoom=19)
    _are_lit(page, [TILES[5]], "after a double-click on a tile")
    _holds(page, _ids([TILES[5]]), "after a double-click on a tile")
    expect(done[READER], "the node that reads the tag needs a run").to_have_count(0, timeout=15000)

    _move_slider(page, 1)
    _wait_for_output(page, READS_ID, "<<A 30>>", "After the slider moved from 2 to 3")
    more = len(_runs(backend, token, dataflow)) - before
    assert more == 1, f"the double-click and the slider started {more} runs, not the slider's one"
    ran = [step["nodeId"] for step in _latest_run(backend, token, dataflow)["steps"]]
    assert ran == [READS_ID], f"the run the slider started ran {ran}"
    started = [node for node in (PICTURE, MAP, READER)
               if page.evaluate("(id) => window.__curioNodeRunWatch[id].started", node)]
    assert not started, f"after the double-click, {started} ran"
    for node, mark in done.items():
        expect(mark, f"what {node} says of its run after the double-click").to_have_count(0 if node == READER else 1)

    frame_nodes(page, [MAP, READER])
    _are_read(page, [TILES[5]], "once a person runs the node that reads the tag")
    expect(done[READER], "the node that reads the tag has run").to_have_count(1, timeout=15000)


#: Moves the page's clock *hours* ahead and tells the page that its tab is shown
#: again, as a computer that slept does.
_SLEEP_JS = """(hours) => {
    const now = Date.now.bind(Date);
    Date.now = () => now() + hours * 3600000;
    document.dispatchEvent(new Event('visibilitychange'));
}"""


def _saved_tag(backend: str, token: str, dataflow: str, *, node: str = READER) -> dict:
    """The one selection tag of *node* as *dataflow* is saved: what it holds, and
    the tab that wrote it."""
    nodes = api_json(f"{backend}/api/projects/{dataflow}", token)["spec"]["dataflow"]["nodes"]
    tags = next(each for each in nodes if each["id"] == node)["metadata"].get("selections")
    assert tags and len(tags) == 1, f"{node} is saved with the tags {tags}"
    return tags[0]


def test_a_selection_outlives_the_link_its_maps_tiles_came_by(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The address of Curio's own map tiles is signed for eight hours. A page
    left open asks for another a few minutes before they end, and the map loads
    the picture again from it. The tiles selected are still lit, no tag was
    written, and a double-click selects as before."""
    backend, base = current_server, app_frontend.base_url
    token = _sign_in(page, base, backend, "tile_waiter")
    dataflow = _new_dataflow(backend, token, _picture_dataflow("Map tiles whose link is renewed"))
    asked = TileRequests(page)
    _open_and_run(page, base, dataflow, MAP)
    frame_nodes(page, [MAP, READER])
    assert_autark_map_drawn(page, MAP, timeout=120000, attach_as="the picture before its link is renewed")
    four = [TILES[0], TILES[1], TILES[4], TILES[5]]
    _double_click(page, TILES[5], zoom=18)
    _are_selected(page, four, "before the link is renewed")
    wait_for_changes_kept(page)
    held, links = _saved_tag(backend, token, dataflow), len(asked.tokens)
    assert links == 1, f"the map asked for its tiles by {links} links before any was due"

    page.evaluate(_SLEEP_JS, 7.95)
    _drawing(page, MAP, lambda now: len(asked.tokens) == 2 and _at_rest(now),
             "eight hours on, the map should draw every tile it needs by a second link")
    _are_lit(page, four, "once the link is renewed")
    _are_read(page, four, "once the link is renewed")
    wait_for_changes_kept(page)
    now = _saved_tag(backend, token, dataflow)
    assert now == held, f"the link renewed wrote the tag anew: it held {held}, and holds {now}"

    _double_click(page, TILES[10], zoom=19)
    _are_selected(page, [*four, TILES[10]], "after a double-click once the link is renewed")
    asked.all_from(backend, dataflow)

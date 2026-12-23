"""A person selects map tiles of an aerial photo on an Autark map.

A photo of the Discovery Catalog comes as map tiles, which a map asks the
photo's own service for. The document an Autark node starts with once the photo
feeds it lets people select those tiles, of the zoom that the photo's row names
(docs/USAGE.md, "Select tiles on a map"). Here are:

- the document the county's photo starts a map with, and 16 tiles of it, of zoom
  19, taken by one double-click from two zooms farther out;
- a map that opens on the tiles its selection tag holds, not on the whole
  county, with one of them dropped from close up, and the dataflow opened again;
- the photo of the USGS, which has no tile finer than zoom 16: those are the
  ones people select.

No test reaches a photo's service: ``photo_service`` answers it in the page with
the tiles recorded of it. What is selected is read from the map, from its
canvas, where the photo is lit in the tiles selected and nowhere else, and from
what a node that reads the map's tag returns. Each scene also asks both sides
whom the map asked: the page asked the service alone, and Curio's backend asked
it for nothing, since selecting a tile downloads none.

What else a person does with a selection is in
``test_autark_tile_selection_e2e.py``, on a picture of 16 tiles that needs no
service, whose checks this module uses. The maps need WebGPU, so these run on a
GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING

import numpy as np
import pytest

from utk_curio.common.tile_grid import Tile

from .test_agent_view_pictures_e2e import _node
from .test_autark_map_keys_e2e import _drawing
from .test_autark_map_zoom_pick_e2e import _wait_for
from .test_autark_tile_selection_e2e import (
    MAP,
    READER,
    TILES,
    WHOLE,
    _are_read,
    _at_rest,
    _at_zoom,
    _double_click,
    _holds,
    _ids,
    _reader,
    _sign_in,
    _standing,
    _turn_the_wheel,
    _wrongly_lit,
)
from .test_autark_tile_selection_shared_e2e import _open_drawn, _reader_of
from .test_map_tiles_e2e import AUTARK, LOADING, TileRequests, _new_dataflow
from .test_photo_tiles_map_e2e import (
    CHICAGO,
    COOK,
    LOADER,
    STARTS_WITH,
    USGS,
    USGS_CREDIT,
    WASHINGTON,
    _add_photo,
    _asked_the_service_alone,
    _canvas_shows,
    _corner,
    _draws_the_photo,
    _loads,
    _open,
    _play_and_save,
    _spec,
    _tiles_lit,
    _under_the_squares,
)
from .test_selection_tags_e2e import _open_tab
from .utils import (
    MapView,
    PhotoService,
    frame_nodes,
    node_locator,
    park_pointer,
    photo_service,
    play_node_and_wait_for_its_run,
    read_node_code,
    read_node_error_text,
    run_node_and_wait,
    save_dataflow,
    save_node_closeup,
    set_node_code,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "photo-tile-selection"

#: How far a channel of a tile's mean color may be from the one it should have. A
#: map that is a pixel off its place moves it less, and to select a tile of these
#: photos moves one of its channels by 16 or more.
NEAR = 6
#: The fewest pixels of a tile a canvas must show for its color to be checked.
FEWEST = 1000


def _start_a_map(page, base: str, backend: str, token: str, photo: PhotoService, *, on: Tile, picks: int,
                 size: tuple[int, int]) -> None:
    """Open a new dataflow in which *photo* feeds an Autark node with no
    document, of *size*, its width and its height. Once the photo is loaded, the
    node holds the document of a map on which people select tiles of zoom
    *picks*. That map is then drawn with a camera at zoom 17 on the north-west
    corner of the tile *on*, about which the photo's tiles were recorded."""
    added = _add_photo(backend, token, photo.source)
    width, height = size
    spec = _spec("Selecting tiles of a photo", [
        _node(LOADER, LOADING, 0, _loads(added)), _node(MAP, AUTARK, 700, "", width=width, height=height), _reader(),
    ], [(LOADER, MAP, "in")])
    _open(page, base, _new_dataflow(backend, token, spec, added), "owner")
    frame_nodes(page, [LOADER, MAP])
    _open_tab(page, MAP, "grammar")
    run_node_and_wait(page, LOADER, node_type="DATA_LOADING")
    document = {"map": {"basemap": {**STARTS_WITH, "pickZoom": picks}, "layerRefs": []}}
    held = _wait_for(lambda: json.loads(read_node_code(page, MAP) or "{}"), document, timeout_s=60)
    assert held == document, f"once {photo.source} is loaded, the Autark node starts with {held}, not {document}"

    document["map"]["camera"] = {"center": _corner(on), "zoom": 17}
    set_node_code(page, MAP, json.dumps(document, indent=2))
    ended = play_node_and_wait_for_its_run(page, MAP, node_type="autk-grammar")
    assert ended == "done", f"the map of {photo.source} failed: {read_node_error_text(node_locator(page, MAP))}"
    _open_tab(page, MAP, "output")
    frame_nodes(page, [MAP, READER])


def _opens_on(page, tile: Tile, when: str) -> None:
    """The map, which nobody has moved yet, shows *tile* in the middle of its
    canvas, as large as fits there."""
    view = _standing(page)
    fits = MapView.framed(tile.degrees, view.width, view.height)
    off = math.hypot(view.x - fits.x, view.y - fits.y) / fits.metres
    assert off < 3 and 0.98 < view.metres / fits.metres < 1.02, (
        f"{when}, the map shows {view.width * view.metres:,.0f} m from west to east, with its middle {off:,.0f} pixels "
        f"off, not {fits.width * fits.metres:,.0f} m about the middle of the tile {tile.tile_id}")


def _are_lit_on_the_photo(page, photo: PhotoService, tiles: list[Tile], when: str, *, over: tuple | list = ()) -> None:
    """*tiles*, and no other, are selected on the map of *photo* *when*: the map
    says so, and its canvas shows the photo, with the color of what is selected
    laid over those tiles and no other. Whatever else the map draws *over* the
    photo, each named by its west, south, east and north in Web Mercator metres,
    is left out."""
    ids, zoom = _ids(tiles), tiles[0].z
    # A pointer left over the map can light the tile under it.
    park_pointer(page, bare=True)
    drawn = _drawing(page, MAP, lambda now: _at_rest(now) and _tiles_lit(now, zoom=zoom) == ids,
                     f"{when}, the map should have {ids} selected")

    def wrong(canvas: np.ndarray) -> list[str]:
        view = _standing(page, MAP, canvas.shape[1::-1])
        bare = photo.seen(view, drawn["tiles"]["zoom"])[..., :3]
        columns, rows = view.tiles(zoom)
        free = ~_under_the_squares(view, over)
        shown, seen, own = [], [], []
        for y in np.unique(rows.astype(int)):
            for x in np.unique(columns.astype(int)):
                # A tenth of the tile is left out along each of its edges, where its outline is drawn.
                inside = (np.abs(rows - y - 0.5) < 0.4)[:, None] & (np.abs(columns - x - 0.5) < 0.4) & free
                if inside.sum() >= FEWEST:
                    shown.append(Tile(zoom, int(x), int(y)))
                    seen.append(canvas[inside].mean(axis=0))
                    own.append(bare[inside].mean(axis=0))
        return _wrongly_lit(shown, np.array(seen), np.array(own), ids, drawn["highlightColor"], near=NEAR)

    _canvas_shows(page, MAP, wrong, when)


# ---------------------------------------------------------------------------
# A photo whose tiles go closer than those people select
# ---------------------------------------------------------------------------

def test_a_countys_photo_starts_a_map_on_which_a_double_click_from_farther_out_takes_a_block_of_its_tiles(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The photo names zoom 19 as the one its tiles are read at, and the map
    it starts lets people select tiles of that zoom. From zoom 17 a double-click
    selects the 16 tiles that the one under the pointer holds, and the node that
    reads the map's tag returns them."""
    backend, base = current_server, app_frontend.base_url
    token = _sign_in(page, base, backend, "photo_picker")
    with photo_service(page, COOK) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        _start_a_map(page, base, backend, token, photo, on=CHICAGO, picks=19, size=(700, 560))
        _draws_the_photo(page, MAP, photo, lambda *size: MapView.zoomed(_corner(CHICAGO), 17, *size), 17,
                         what="the county's photo before any double-click")
        _double_click(page, WHOLE, zoom=17)
        when = "after a double-click from two zooms farther out"
        _are_lit_on_the_photo(page, photo, TILES, when)
        _are_read(page, TILES, when)
        _asked_the_service_alone(photo, asked, backend, before)
        save_node_closeup(page, STEM, MAP, test_name="block", still=True, sweep_toasts=True)


def test_a_map_of_a_photo_opens_on_the_tiles_selected_and_a_tile_dropped_from_close_up_stays_dropped(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The map has the document it started with, which says nowhere to look. Its
    tag holds one tile already, so the map opens on that tile, not on the whole
    county. A double-click from farther out adds the other 15 of a block of 16,
    and one from close up drops that first tile. The dataflow saved, left and
    opened again shows the 15, and its map opens on them."""
    backend, base = current_server, app_frontend.base_url
    tile = TILES[5]
    left = [other for other in TILES if other != tile]
    token = _sign_in(page, base, backend, "photo_keeper")
    with photo_service(page, COOK) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        added = _add_photo(backend, token, COOK)
        loader = _node(LOADER, LOADING, 0, _loads(added), saveOutputDataset=True)
        document = json.dumps({"map": {"basemap": STARTS_WITH, "layerRefs": []}}, indent=2)
        spec = _spec("Selected tiles of a photo", [
            loader, _node(MAP, AUTARK, 700, document, width=500, height=400), _reader_of([tile]),
        ], [(LOADER, MAP, "in")])
        dataflow = _new_dataflow(backend, token, spec, added)
        _play_and_save(backend, token, dataflow, {"dataflow": {"nodes": [loader]}})

        _open_drawn(page, base, dataflow, "owner", whose="the owner's")
        _opens_on(page, tile, "with one tile selected")
        _are_lit_on_the_photo(page, photo, [tile], "as the dataflow opens with one tile selected")
        _double_click(page, tile, zoom=17)
        _are_lit_on_the_photo(page, photo, TILES, "after a double-click from two zooms farther out")
        _double_click(page, tile, zoom=19)
        _are_lit_on_the_photo(page, photo, left, "after a double-click on one tile from close up")
        _holds(page, _ids(left), "after a double-click on one tile from close up")

        save_dataflow(page)
        page.goto(f"{base}/projects")
        page.wait_for_load_state("domcontentloaded")
        _open_drawn(page, base, dataflow, "owner", whose="the owner's, in the dataflow opened again,")
        _opens_on(page, WHOLE, "in the dataflow opened again")
        _are_lit_on_the_photo(page, photo, left, "in the dataflow opened again")
        _are_read(page, left, "in the dataflow opened again")

        # The same place from close up, with the four tiles about its middle in view.
        _at_zoom(page, 18)
        _turn_the_wheel(page, MAP, 18, 19, by=-94)
        _at_zoom(page, 19)
        _are_lit_on_the_photo(page, photo, left, "from close up, in the dataflow opened again")
        _asked_the_service_alone(photo, asked, backend, before)
        save_node_closeup(page, STEM, MAP, test_name="one-dropped", still=True, sweep_toasts=True)


# ---------------------------------------------------------------------------
# A photo with no finer tiles than those people select
# ---------------------------------------------------------------------------

def test_the_tiles_people_select_of_a_photo_whose_finest_zoom_is_16_are_of_that_zoom(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The USGS's photo names zoom 16, the finest it has, as the one its tiles
    are read at. A map closer than that draws those tiles, and a double-click
    selects the one under the pointer: ``16/18747/25073``."""
    backend, base = current_server, app_frontend.base_url
    token = _sign_in(page, base, backend, "usgs_picker")
    with photo_service(page, USGS) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        _start_a_map(page, base, backend, token, photo, on=WASHINGTON, picks=16, size=(600, 480))
        _draws_the_photo(page, MAP, photo, lambda *size: MapView.zoomed(_corner(WASHINGTON), 17, *size), 16,
                         what="the USGS's photo before any double-click", credit=USGS_CREDIT)
        # The middle of the tile is out of view. A tile of zoom 18 in its north-west corner is in it.
        _double_click(page, Tile(18, 4 * WASHINGTON.x, 4 * WASHINGTON.y), zoom=16)
        when = "after a double-click on a tile of zoom 16"
        _are_lit_on_the_photo(page, photo, [WASHINGTON], when)
        _are_read(page, [WASHINGTON], when)
        _asked_the_service_alone(photo, asked, backend, before)

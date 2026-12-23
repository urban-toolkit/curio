"""Autark maps stream an aerial photo straight from the service of its publisher.

A photo of the Discovery Catalog that comes as map tiles is added to the Data
Catalog with none of its pixels. A map whose basemap names the input it comes in
(``"urlTemplate": "input_0"``) asks the photo's own service for the tiles in
view, from the browser (docs/USAGE.md, "Map tiles from an endpoint"). Here are:

- the photo of a whole county and a block of it, for the dataflow's owner, for
  someone the dataflow is shared with, for a dashboard's visitor who is not
  signed in and for a hosted guest;
- the photo under a layer, on which the map opens;
- a photo whose service names a tile by its zoom, row and column, and one whose
  address a person typed in the document;
- a photo whose service is down, which leaves gaps and says nothing;
- the photo's button in the map's own menu, and a pick on the photo.

No test reaches a photo's service: ``photo_service`` answers it in the page with
the tiles recorded of it. Each scene reads the map as it is drawn: no tile it
needs is missing, its canvas shows the recorded tiles where they belong, and it
credits the publisher. Each also asks both sides whom the map asked: the page
asked the service alone, and Curio's backend asked the service for nothing.

Maps of images that Curio's own server gives the tiles of are in
``test_map_tiles_e2e.py``, whose helpers this module uses. The maps need WebGPU,
so these run on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import base64
import json
import math
import time
from collections import Counter
from contextlib import closing
from typing import TYPE_CHECKING

import allure
import numpy as np
import pytest
from playwright.sync_api import expect

from utk_curio.common.tile_grid import Tile

from .test_agent_view_pictures_e2e import _node
from .test_autark_camera_e2e import _ON_MAP_JS
from .test_autark_map_keys_e2e import _CREDITS_JS, _drawing, _layer
from .test_autark_views_e2e import _INTERACTIONS_JS
from .test_guests_and_an_editor_on_one_example_e2e import _authenticated, _example
from .test_map_tile_links_e2e import _account, _play
from .test_map_tiles_e2e import (
    _KEEP_TOASTS_JS,
    _OUTPUT_JS,
    AUTARK,
    LOADING,
    PYTHON,
    WINDOW,
    TileRequests,
    _new_dataflow,
    _open_dashboard,
    _pixels,
)
from .utils import (
    MapView,
    PhotoService,
    allow_guest_login_env,
    api_json,
    assert_autark_map_drawn,
    frame_nodes,
    install_session_cookie,
    named_dataflow,
    node_locator,
    photo_service,
    require_webgpu,
    run_all_and_wait,
    save_node_closeup,
    stub_db_login,
    unlike_the_photo,
    wait_for_node_done,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS
from .utils.photos import _from_to

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "photo-tiles"

#: The photos, by their sources, and whom each asks a map to credit. Cook
#: County's service takes the four edges of a tile, the USGS's its zoom, its row
#: and its column.
COOK, USGS = "source.cookcounty.aerial-imagery-2025@1", "source.usgs.imagery@1"
CREDIT = "Cook County GIS 2025 Imagery"
USGS_CREDIT = ("Map services and data available from U.S. Geological Survey, "
               "National Geospatial Program")

#: The node that loads the photo, and the two maps it feeds.
LOADER, COUNTY, BLOCK = "photo-loader", "photo-county", "photo-block"
#: The node that makes the squares, the map that draws them, and a second map of
#: them that is told what is picked on the first.
SHAPES, MAP, LINKED = "photo-squares", "photo-map", "photo-linked-map"

#: What a map shows where it draws nothing, when its document names no style.
BACKGROUND = (232, 239, 242)
#: How long a run of a dataflow may take, and an add from the Discovery Catalog.
RUN_MS, ADD_S = 300_000, 60

# ---------------------------------------------------------------------------
# What the maps show
# ---------------------------------------------------------------------------

#: The tiles whose north-west corners the maps' cameras are on: a corner in
#: Chicago with four recorded tiles of its zoom to each side of it, and one on
#: the National Mall, in Washington, with two.
CHICAGO, WASHINGTON = Tile(19, 134530, 194866), Tile(16, 18747, 25073)


def _corner(tile: Tile) -> list[float]:
    """The longitude and the latitude of *tile*'s north-west corner."""
    west, _south, _east, north = tile.degrees
    return [west, north]


_WEST, _NORTH = CHICAGO.metres[0], CHICAGO.metres[3]
#: Eighteen squares about that corner in Chicago, six from west to east and three
#: from north to south, each 20 m on a side, 30 m from the next column and 50 m
#: from the next row: their west, south, east and north, in Web Mercator metres.
SQUARES = [
    (_WEST - 85 + 30 * across, _NORTH + 40 - 50 * down, _WEST - 65 + 30 * across, _NORTH + 60 - 50 * down)
    for across in range(6) for down in range(3)
]
#: A node that makes a table of them, each with its number.
SQUARES_CODE = f"""import geopandas as gpd
from shapely.geometry import box

squares = {SQUARES}
return gpd.GeoDataFrame({{"number": range({len(SQUARES)})}}, geometry=[box(*edges) for edges in squares], crs="EPSG:3857")"""
#: What the maps call them. Each is colored by its number.
SQUARES_TITLE = "Squares"


def _on_the_squares(width: int, height: int) -> MapView:
    """The view of a map that opens on the squares."""
    wests, souths, easts, norths = zip(*SQUARES)
    (west, east), (south, north) = _from_to("EPSG:3857", "EPSG:4326").transform(
        [min(wests), max(easts)], [min(souths), max(norths)])
    return MapView.framed((west, south, east, north), width, height)


def _place(square: tuple, view: MapView) -> tuple[float, float, float, float]:
    """The left, the top, the right and the bottom of *square* on the canvas of
    *view*, in pixels."""
    west, south, east, north = square
    return *view.pixel(west, north), *view.pixel(east, south)


def _under_the_squares(view: MapView, squares: tuple | list = SQUARES) -> np.ndarray:
    """Which pixels of *view* one of *squares* may cover, its lines included."""
    covered = np.zeros((view.height, view.width), bool)
    for square in squares:
        left, top, right, bottom = _place(square, view)
        # One that reaches past the canvas is cut off at its edges.
        covered[max(math.floor(top) - 3, 0):max(math.ceil(bottom) + 3, 0),
                max(math.floor(left) - 3, 0):max(math.ceil(right) + 3, 0)] = True
    return covered


def _wrong_squares(canvas: np.ndarray, view: MapView) -> list[str]:
    """What is wrong with the squares on *canvas*, a map's at *view*: each is of
    one color inside its lines, and at least nine of the eighteen colors differ."""
    told, colors = [], set()
    for number, square in enumerate(SQUARES):
        left, top, right, bottom = _place(square, view)
        inside = canvas[math.ceil(top) + 4:math.floor(bottom) - 4, math.ceil(left) + 4:math.floor(right) - 4]
        spread = np.ptp(inside.reshape(-1, 3), axis=0)
        if spread.max() > 4:
            told.append(f"square {number}, at {(round(left), round(top))}: its colors differ by {spread.tolist()}")
        colors.add(tuple(inside.reshape(-1, 3).mean(axis=0).round().astype(int).tolist()))
    if len(colors) < 9:
        told.append(f"the {len(SQUARES)} squares have {len(colors)} colors: {sorted(colors)}")
    return told


# ---------------------------------------------------------------------------
# Dataflows
# ---------------------------------------------------------------------------

#: The basemap of the document an Autark node starts with when the county's photo
#: feeds it: a double click selects its tiles, of the zoom the photo's row says.
STARTS_WITH = {"source": {"urlTemplate": "input_0", "attribution": ""}, "isPick": True, "pickZoom": CHICAGO.z}


def _loads(photo: str) -> str:
    """The code of a Data Loading node that loads *photo*, a dataset's id."""
    return f'collection = curio_load_collection("{photo}")\n\nreturn collection\n'


def _map(node_id: str, shows: dict, x: int = 700, **more) -> dict:
    """An Autark node of one map, which *shows* that."""
    return _node(node_id, AUTARK, x, json.dumps({"map": shows}, indent=2), width=600, height=480, **more)


def _spec(name: str, nodes: list, fed: list, *, linked: tuple = ()) -> dict:
    """The dataflow *name* of *nodes*. Each of *fed* names a node, the one it
    feeds and the circle its output goes into. The two maps *linked*, if any,
    tell each other what is picked on them."""
    edges = [{"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "target": target,
              "sourceHandle": "out", "targetHandle": circle} for source, target, circle in fed]
    if linked:
        one, other = linked
        edges.append({"id": f"reactflow__edge-{one}in/out-{other}in/out", "type": "Interaction", "source": one,
                      "target": other, "sourceHandle": "in/out", "targetHandle": "in/out"})
    return {"name": name, "dataflow": {
        "name": name, "task": "", "description": "", "packages": [], "datasets": [], "nodes": nodes, "edges": edges,
    }}


def _county_and_block(name: str, photo: str) -> dict:
    """The dataflow *name*, whose Data Loading node feeds two maps of *photo*,
    which its dashboard shows side by side: one of the document an Autark node
    starts with, and one whose camera is on a block."""
    def tile(x: int) -> dict:
        return {"dashboardPinned": True, "dashboardX": x, "dashboardY": 0, "dashboardWidth": 600, "dashboardHeight": 480}

    camera = {"center": _corner(CHICAGO), "zoom": CHICAGO.z}
    return _spec(name, [
        _node(LOADER, LOADING, 0, _loads(photo), saveOutputDataset=True),
        _map(COUNTY, {"basemap": STARTS_WITH, "layerRefs": []}, **tile(0)),
        _map(BLOCK, {"basemap": STARTS_WITH, "layerRefs": [], "camera": camera}, y=560, **tile(640)),
    ], [(LOADER, COUNTY, "in"), (LOADER, BLOCK, "in")])


def _squares_over(name: str, photo: str, **more) -> dict:
    """The dataflow *name*, whose map draws the squares over *photo*, with
    *more* on the squares' layer."""
    layer = {"dataRef": "input_1", "title": SQUARES_TITLE, "getFnv": "number", **more}
    return _spec(name, [
        _node(LOADER, LOADING, 0, _loads(photo)), _node(SHAPES, PYTHON, 0, SQUARES_CODE, y=560),
        _map(MAP, {"basemap": STARTS_WITH, "layerRefs": [layer]}),
    ], [(LOADER, MAP, "in"), (SHAPES, MAP, "in_1")])


def _add_photo(backend: str, token: str, source: str) -> str:
    """The id of the photo of *source* in the Data Catalog of the one signed in
    as *token*, who adds it from the Discovery Catalog."""
    job = api_json(f"{backend}/api/discovery/sources/{source}/resources/photo/acquire", token, method="POST",
                   payload={})["jobId"]
    deadline = time.monotonic() + ADD_S
    while True:
        said = api_json(f"{backend}/api/discovery/jobs/{job}", token)
        if said["status"] == "completed":
            return said["dataset"]["id"]
        assert said["status"] not in ("failed", "refused", "cancelled"), f"the add ended: {said}"
        assert time.monotonic() < deadline, f"the add is not done after {ADD_S} s: {said}"
        time.sleep(0.2)


def _data_catalog(backend: str, token: str) -> set[str]:
    """The ids of all that the Data Catalog lists for the one signed in as *token*."""
    return {item["id"] for item in api_json(f"{backend}/api/datasets/catalog", token)["items"]}


def _play_and_save(backend: str, token: str, dataflow: str, spec: dict) -> None:
    """Play the nodes that feed the maps of *dataflow*, as its owner's canvas
    does, and save what they made, which whoever opens the dataflow then reads."""
    outputs = []
    for node in spec["dataflow"]["nodes"]:
        if node["type"] != AUTARK:
            made = _play(backend, token, dataflow, node["content"], node=node["id"])
            outputs.append({"node_id": node["id"], "filename": made["path"], "data_type": made["dataType"]})
    api_json(f"{backend}/api/projects/{dataflow}/outputs", token, method="POST", payload={"outputs": outputs},
             timeout=120)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def _open(page, base: str, dataflow: str, role: str) -> None:
    """Open the canvas of *dataflow*, and wait until its room names this tab its
    *role*, with the canvas bound to the dataflow's doc."""
    page.goto(f"{base}/dataflow/{dataflow}", timeout=120000)
    page.locator(".react-flow__node").first.wait_for(timeout=60000)
    page.locator(f'[data-curio-room-role="{role}"]').wait_for(state="attached", timeout=30000)
    page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
    require_webgpu(page)


def _open_and_run(page, base: str, dataflow: str, *maps: str) -> None:
    """Open *dataflow* as the one whose dataflow or copy it is, and run all of
    it, to the end of each of its *maps*."""
    _open(page, base, dataflow, "owner")
    run_all_and_wait(page, timeout_ms=RUN_MS)
    for node in maps:
        wait_for_node_done(page, node, node_type="autk-grammar")


def _canvas_shows(page, node: str, wrong, what: str) -> np.ndarray:
    """The canvas of *node*'s map, once *wrong*, which lists what is wrong with
    a canvas, finds nothing, within 30 s. One that is still wrong then is left
    in the report, as *what*."""
    deadline = time.monotonic() + 30
    while True:
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, node)
        assert url, f"{what}: the node {node} has no map"
        png = base64.b64decode(url.split(",", 1)[1])
        canvas = _pixels(png)
        told = wrong(canvas)
        if not told:
            return canvas
        if time.monotonic() >= deadline:
            allure.attach(png, name=f"{what}: the canvas that failed", attachment_type=allure.attachment_type.PNG)
            raise AssertionError(f"{what}: on its canvas of {canvas.shape[1]} by {canvas.shape[0]} pixels,\n"
                                 + "\n".join(told))
        page.wait_for_timeout(500)


def _draws_the_photo(page, node: str, photo: PhotoService, at, zoom: int, *, what: str, title: str = "Basemap",
                     credit: str = CREDIT, squares: bool = False, timeout: float = 60000) -> MapView:
    """The map of *node* draws *photo* as the map tiles *title*, in those of
    *zoom*, each of which the page asked the service for, and credits *credit*,
    with nothing of Curio's over it. *at* is the view the map opens at, made from
    its canvas's width and height, and is returned for this canvas. With
    *squares*, those lie over the photo, each in its place."""
    assert_autark_map_drawn(page, node, timeout=120000, attach_as=what)
    drawn = _drawing(page, node, lambda now: (now.get("tiles") or {}).get("settled"), f"{what}: tiles that settle",
                     timeout=timeout)
    tiles = drawn["tiles"]
    assert tiles["title"] == title and _layer(drawn, title).get("type") == "tiles", (
        f"{what}: the map draws the tiles of {tiles['title']!r}, not those of {title!r}")
    assert tiles["shown"] and tiles["missing"] == 0 and tiles["ready"] == tiles["selected"] > 0, f"{what}: {tiles}"

    def wrong(canvas: np.ndarray) -> list[str]:
        view = at(canvas.shape[1], canvas.shape[0])
        covered = _under_the_squares(view) if squares else None
        told = unlike_the_photo(canvas, photo.seen(view, zoom), BACKGROUND, covered=covered)
        return told + (_wrong_squares(canvas, view) if squares else [])

    canvas = _canvas_shows(page, node, wrong, what)
    view = at(canvas.shape[1], canvas.shape[0])
    columns, rows = (np.unique(each.astype(int)) for each in view.tiles(zoom))
    unasked = {f"{zoom}/{x}/{y}" for x in columns for y in rows} - set(photo.tiles)
    assert not unasked, f"{what}: the page did not ask the service for {sorted(unasked)}, which the map shows"
    credits = page.evaluate(_CREDITS_JS, node)
    assert credits and credit in credits, f"{what}: the map credits {credits!r}, not {credit!r}"
    return view


def _draws_the_county_and_the_block(page, photo: PhotoService, whose: str, *, on_a_canvas: bool = True) -> None:
    """The two maps of :func:`_county_and_block` draw *photo*, for *whose* page
    this is: one the whole county, the other the block."""
    maps = {
        COUNTY: (lambda *size: MapView.framed(photo.bounds, *size), 9, "the whole county"),
        BLOCK: (lambda *size: MapView.zoomed(_corner(CHICAGO), CHICAGO.z, *size), CHICAGO.z, "a block"),
    }
    for node, (at, zoom, shown) in maps.items():
        if on_a_canvas:
            frame_nodes(page, [node])
        _draws_the_photo(page, node, photo, at, zoom, what=f"{shown}, for {whose}")


def _asked_the_service_alone(photo: PhotoService, asked: TileRequests, backend: str, before: list[str]) -> None:
    """The page asked the photo's service, and no one else outside the stack,
    and asked Curio for no map tile. Nor did Curio's backend ask that service for
    anything since *before*, what it had asked it for by then."""
    assert photo.hosts == {photo.host}, f"the page asked {sorted(photo.hosts)}, not {photo.host} alone"
    elsewhere = sorted({address for address in asked.addresses if not address.startswith(photo.base)})
    assert not elsewhere, f"the page asked for map tiles that are not the service's: {elsewhere[:5]}"
    since = Counter(photo.asked_by_the_backend(backend)) - Counter(before)
    assert not since, f"Curio's backend asked the photo's service for {sorted(since)[:5]}"


# ---------------------------------------------------------------------------
# Who sees the photo
# ---------------------------------------------------------------------------

def test_a_photo_draws_whole_and_a_block_of_it_for_its_owner_from_its_service_alone(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The owner of a dataflow adds the photo and runs it. The map of the first
    document opens on the whole county, the one with a camera on a block, and
    every tile of both comes from the county's service."""
    backend, base = current_server, app_frontend.base_url
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "county_owner")
    stub_db_login(page, base, backend, username=username, name="County Owner")
    with photo_service(page, COOK) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        added = _add_photo(backend, token, COOK)
        spec = _county_and_block("A county's photo", added)
        _open_and_run(page, base, _new_dataflow(backend, token, spec, added), COUNTY, BLOCK)
        _draws_the_county_and_the_block(page, photo, "its owner")
        _asked_the_service_alone(photo, asked, backend, before)
        save_node_closeup(page, STEM, COUNTY, test_name="whole_county", still=True, sweep_toasts=True)


def test_someone_a_dataflow_is_shared_with_sees_its_photo_which_is_not_in_their_data_catalog(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """Another account opens the dataflow by its link. The photo is among the
    dataflow's datasets and not among their own, and both maps draw it for them
    as the page opens, from its service."""
    backend, base = current_server, app_frontend.base_url
    _name, token = _account(backend, "sharing_owner")
    reader, readers_token = _account(backend, "shared_with")
    with closing(browser.new_context(**WINDOW)) as readers:
        page = readers.new_page()
        with photo_service(page, COOK) as photo:
            before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
            added = _add_photo(backend, token, COOK)
            spec = _county_and_block("A county's photo, shared", added)
            dataflow = _new_dataflow(backend, token, spec, added)
            _play_and_save(backend, token, dataflow, spec)
            assert added in _data_catalog(backend, token), "the photo is not in its owner's Data Catalog"
            assert added not in _data_catalog(backend, readers_token), "the photo is in the reader's Data Catalog"

            stub_db_login(page, base, backend, username=reader, name="Shared With")
            _open(page, base, dataflow, "watcher")
            _draws_the_county_and_the_block(page, photo, "someone it is shared with")
            _asked_the_service_alone(photo, asked, backend, before)


def test_a_dashboards_visitor_who_is_not_signed_in_sees_the_photo(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """Both maps are on the dataflow's dashboard, and a visitor with no sign-in
    sees the photo on each, from its service."""
    backend = current_server
    _name, token = _account(backend, "dashboard_owner")
    with closing(browser.new_context(**WINDOW)) as visitor:
        page = visitor.new_page()
        with photo_service(page, COOK) as photo:
            before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
            added = _add_photo(backend, token, COOK)
            spec = _county_and_block("A county's photo on a dashboard", added)
            dataflow = _new_dataflow(backend, token, spec, added)
            _play_and_save(backend, token, dataflow, spec)

            _open_dashboard(page, app_frontend.base_url, dataflow)
            _draws_the_county_and_the_block(page, photo, "a dashboard's visitor", on_a_canvas=False)
            _asked_the_service_alone(photo, asked, backend, before)


def test_a_hosted_guest_sees_a_photo_they_added_themselves(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """A hosted guest adds the photo, which no other guest then has, and runs an
    example that loads it. Their own copy's maps draw it, from its service."""
    assert allow_guest_login_env(), "this stack turns guest login off, so it has no hosted guest"
    backend, base = current_server, app_frontend.base_url
    guest = _authenticated(backend, api_json(f"{backend}/api/auth/signin/guest", "", method="POST", payload={})["token"])
    with closing(browser.new_context(**WINDOW)) as guests:
        page = guests.new_page()
        with photo_service(page, COOK) as photo:
            before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
            added = _add_photo(backend, guest, COOK)
            example = _example(backend, True, _county_and_block("A county's photo for a guest", added))
            install_session_cookie(page, base, guest)
            _open_and_run(page, base, example, COUNTY, BLOCK)
            _draws_the_county_and_the_block(page, photo, "a hosted guest")
            assert named_dataflow(backend, guest, example) != example, "the guest's canvas works on the example itself"
            _asked_the_service_alone(photo, asked, backend, before)


# ---------------------------------------------------------------------------
# What a map draws of a photo
# ---------------------------------------------------------------------------

def test_a_map_of_a_layer_over_a_photo_opens_on_the_layer(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Eighteen squares lie over the photo of a county. The map opens on them,
    not on the county, and shows the photo around them."""
    backend, base = current_server, app_frontend.base_url
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "layer_owner")
    stub_db_login(page, base, backend, username=username, name="Layer Owner")
    with photo_service(page, COOK) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        added = _add_photo(backend, token, COOK)
        spec = _squares_over("Squares over a photo", added)
        _open_and_run(page, base, _new_dataflow(backend, token, spec, added), MAP)
        frame_nodes(page, [MAP])
        _draws_the_photo(page, MAP, photo, _on_the_squares, 19, what="squares over the photo", squares=True)
        _asked_the_service_alone(photo, asked, backend, before)
        save_node_closeup(page, STEM, MAP, test_name="squares_over_the_photo", still=True, sweep_toasts=True)


def test_a_photo_whose_service_names_a_tile_by_its_zoom_row_and_column_draws(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The USGS's service has no tile finer than zoom 16, and each is at an
    address of its zoom, its row and its column. A map closer than that draws the
    tiles of zoom 16, and credits the USGS in the words it asks for."""
    backend, base = current_server, app_frontend.base_url
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "usgs_owner")
    stub_db_login(page, base, backend, username=username, name="USGS Owner")
    with photo_service(page, USGS) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        added = _add_photo(backend, token, USGS)
        camera = {"center": _corner(WASHINGTON), "zoom": WASHINGTON.z + 1}
        starts_with = {**STARTS_WITH, "pickZoom": WASHINGTON.z}
        spec = _spec("A photo by zoom, row and column", [
            _node(LOADER, LOADING, 0, _loads(added)),
            _map(MAP, {"basemap": starts_with, "layerRefs": [], "camera": camera}),
        ], [(LOADER, MAP, "in")])
        _open_and_run(page, base, _new_dataflow(backend, token, spec, added), MAP)
        frame_nodes(page, [MAP])
        _draws_the_photo(page, MAP, photo, lambda *size: MapView.zoomed(camera["center"], camera["zoom"], *size),
                         WASHINGTON.z, what="a photo by zoom, row and column", credit=USGS_CREDIT)
        assert asked.addresses, "the page's requests to the USGS name no zoom, row and column"
        _asked_the_service_alone(photo, asked, backend, before)


def test_a_photo_whose_address_a_person_typed_with_the_blanks_for_a_tiles_edges_draws(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """A document names the county's service itself, by the address Curio would
    give the map, with blanks for a tile's edges. No photo is added, and the map
    draws it under the squares, with the credit the document gives."""
    backend, base, credit = current_server, app_frontend.base_url, "The county, typed by hand"
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "typing_owner")
    stub_db_login(page, base, backend, username=username, name="Typing Owner")
    with photo_service(page, COOK) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        assert "{bbox-epsg-3857}" in photo.address, f"the county's service takes no edges: {photo.address}"
        typed = {"source": {"urlTemplate": photo.address, "attribution": credit, "minZoom": 8, "maxZoom": 20}}
        layer = {"dataRef": "input_0", "title": SQUARES_TITLE, "getFnv": "number"}
        spec = _spec("A photo typed by hand", [
            _node(SHAPES, PYTHON, 0, SQUARES_CODE), _map(MAP, {"basemap": typed, "layerRefs": [layer]}),
        ], [(SHAPES, MAP, "in")])
        _open_and_run(page, base, _new_dataflow(backend, token, spec), MAP)
        frame_nodes(page, [MAP])
        _draws_the_photo(page, MAP, photo, _on_the_squares, 19, what="a photo typed by hand", credit=credit, squares=True)
        _asked_the_service_alone(photo, asked, backend, before)


# ---------------------------------------------------------------------------
# A service that is down
# ---------------------------------------------------------------------------

def test_a_photo_whose_service_is_down_leaves_gaps_with_no_message_and_draws_once_it_answers(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Every request for a tile fails. The map draws the squares over its bare
    background, its node is done, and nothing says so: no line at the node, no
    notice, nothing over the map. The map asks again by itself, so the photo
    comes once the service answers."""
    backend, base, what = current_server, app_frontend.base_url, "a photo whose service is down"
    page.emulate_media(reduced_motion="reduce")
    page.add_init_script(_KEEP_TOASTS_JS)
    username, token = _account(backend, "gaps_owner")
    stub_db_login(page, base, backend, username=username, name="Gaps Owner")
    with photo_service(page, COOK, answers=False) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        added = _add_photo(backend, token, COOK)
        spec = _squares_over("A photo with no answer", added)
        _open_and_run(page, base, _new_dataflow(backend, token, spec, added), MAP)
        frame_nodes(page, [MAP])
        assert_autark_map_drawn(page, MAP, timeout=120000, attach_as=what)
        tiles = _drawing(page, MAP, lambda now: now["tiles"] and now["tiles"]["missing"] == now["tiles"]["selected"] > 0,
                         f"{what}: every tile missing", timeout=60000)["tiles"]
        assert tiles["ready"] == 0 and not tiles["settled"], tiles

        deadline = time.monotonic() + 60
        while len(photo.tiles) == len(set(photo.tiles)):
            assert time.monotonic() < deadline, f"the map asked for no tile twice in 60 s: {photo.tiles}"
            page.wait_for_timeout(500)

        def wrong(canvas: np.ndarray) -> list[str]:
            view = _on_the_squares(canvas.shape[1], canvas.shape[0])
            no_photo = np.zeros((*canvas.shape[:2], 4), "uint8")
            return (unlike_the_photo(canvas, no_photo, BACKGROUND, covered=_under_the_squares(view))
                    + _wrong_squares(canvas, view))

        _canvas_shows(page, MAP, wrong, what)
        wait_for_node_done(page, MAP, node_type="autk-grammar")
        output = page.evaluate(_OUTPUT_JS, MAP)
        assert (output["code"], output["content"]) == ("success", ""), output
        said = page.evaluate("() => window.__curioSaid")
        assert said == [], f"the page's notices said {said}"

        photo.answers = True
        _draws_the_photo(page, MAP, photo, _on_the_squares, 19, what="the photo once its service answers", squares=True,
                         timeout=150000)
        _asked_the_service_alone(photo, asked, backend, before)


# ---------------------------------------------------------------------------
# The map's own menu, and picks
# ---------------------------------------------------------------------------

#: What the document calls the photo, and the modes a layer's button in the
#: map's menu goes through, a press at a time, then round again.
PHOTO_TITLE = "Aerial photo"
MODES = ("Interaction only", "Hover", "Click", "Hover + Click")


def _next(mode: str) -> str:
    return MODES[(MODES.index(mode) + 1) % len(MODES)]


def _is_in(page, layer: str, mode: str, *, node: str = MAP):
    """The button of *layer* in the open menu of *node*'s map, which says that
    the layer is in *mode* and what a press switches it to."""
    button = node_locator(page, node).get_by_role("button", name=f"{layer}: {mode}. Switch to {_next(mode)}", exact=True)
    expect(button).to_be_visible(timeout=15000)
    return button


def _press(page, layer: str, *, now: str, node: str = MAP) -> None:
    """Press the button of *layer*, in the mode *now*, which goes to the next.
    The menu makes its rows anew at each press."""
    _is_in(page, layer, now, node=node).click()
    _is_in(page, layer, _next(now), node=node)


def _pick(page, square: tuple, view: MapView, *, node: str = MAP) -> None:
    """Double click, as a pick on an Autark map is made, on the middle of
    *square*, its west, south, east and north in Web Mercator metres, on the map
    of *node*, whose canvas shows *view*."""
    left, top, right, bottom = _place(square, view)
    box = page.locator(f"#autk-grammar-map-{node}").bounding_box()
    assert box, "the map is not on the page"
    x = box["x"] + (left + right) / 2 * box["width"] / view.width
    y = box["y"] + (top + bottom) / 2 * box["height"] / view.height
    assert page.evaluate(_ON_MAP_JS, {"id": node, "x": x, "y": y}), f"something lies over the map at {(x, y)}"
    page.mouse.dblclick(x, y)


def _tiles_lit(drawn: dict, title: str = "Basemap", zoom: int = CHICAGO.z) -> list[str]:
    """The ids of the tiles lit in the map tiles *title* of the map *drawn*
    (:func:`_drawing`), in order. The map names each by its number: its row times
    the columns of *zoom*, the zoom its tiles are selected at, and its column."""
    numbers = _layer(drawn, title).get("highlighted") or []
    return sorted(Tile(zoom, number % 2 ** zoom, number // 2 ** zoom).tile_id for number in numbers)


def _rows_told(page, *, by: str = MAP, to: str = LINKED) -> list | None:
    """What the node *to* was told is picked on the map *by* it is linked to,
    None before it is told of any pick."""
    for told in page.evaluate(_INTERACTIONS_JS, to) or []:
        if told.get("nodeId") == by:
            return ((told.get("details") or {}).get("autk_selection") or {}).get("data")
    return None


def _is_told(page, rows: list, when: str) -> None:
    """The linked map is told that *rows* are picked, within 30 s."""
    deadline = time.monotonic() + 30
    while (told := _rows_told(page)) != rows:
        assert time.monotonic() < deadline, f"{when}, the linked map is told {told}, not {rows}"
        page.wait_for_timeout(250)


def test_the_photos_button_in_the_maps_menu_goes_through_its_modes_and_a_pick_on_the_photo_tells_its_tile_and_no_row(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """A pick on a square tells the linked map its row: the squares have the
    map's picks, though its photo's tiles can be selected too. The photo's button
    in the map's menu goes from Interaction only to Hover, to Click, which it
    takes from the squares with their pick, to Hover + Click, and round again. A
    pick on the photo lights a tile of it there, and tells the linked map that
    tile by its ``tile_id``, and none of the squares' rows."""
    backend, base = current_server, app_frontend.base_url
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "menu_owner")
    stub_db_login(page, base, backend, username=username, name="Menu Owner")
    with photo_service(page, COOK) as photo:
        before, asked = photo.asked_by_the_backend(backend), TileRequests(page)
        added = _add_photo(backend, token, COOK)
        titled = {"basemap": {**STARTS_WITH, "title": PHOTO_TITLE}, "layerRefs": [
            {"dataRef": "input_1", "title": SQUARES_TITLE, "getFnv": "number", "isPick": True}]}
        alone = {"layerRefs": [{"dataRef": "input_0", "title": SQUARES_TITLE, "getFnv": "number"}]}
        spec = _spec("A pick on a photo", [
            _node(LOADER, LOADING, 0, _loads(added)), _node(SHAPES, PYTHON, 0, SQUARES_CODE, y=560),
            _map(MAP, titled), _map(LINKED, alone, 1400),
        ], [(LOADER, MAP, "in"), (SHAPES, MAP, "in_1"), (SHAPES, LINKED, "in")], linked=(MAP, LINKED))
        _open_and_run(page, base, _new_dataflow(backend, token, spec, added), MAP, LINKED)
        frame_nodes(page, [MAP])
        view = _draws_the_photo(page, MAP, photo, _on_the_squares, 19, what="a photo to pick on", title=PHOTO_TITLE,
                                squares=True)

        # A square in the middle row, east of the menu.
        row = 13
        _pick(page, SQUARES[row], view)
        _is_told(page, [row], "once a square is picked")

        node_locator(page, MAP).locator('[id^="autkMapUi-"]').click()
        _is_in(page, SQUARES_TITLE, "Click")
        _press(page, PHOTO_TITLE, now="Interaction only")
        _press(page, PHOTO_TITLE, now="Hover")
        _is_in(page, SQUARES_TITLE, "Interaction only")
        _is_told(page, [], "once the photo has the picks")

        def lit(now: dict) -> list[str]:
            return _tiles_lit(now, PHOTO_TITLE)

        # The middle of that square is on the edge between two tiles: either may be the one a pick takes.
        under = [CHICAGO.tile_id, Tile(CHICAGO.z, CHICAGO.x, CHICAGO.y - 1).tile_id]
        _pick(page, SQUARES[row], view)
        tiles = lit(_drawing(page, MAP, lit, "a tile of the photo lit by a pick on it"))
        assert len(tiles) == 1 and tiles[0] in under, f"a pick on the photo lights {tiles}, not one tile of {under}"
        _is_told(page, [{"tile_id": tiles[0]}], "once a tile of the photo is picked")

        _press(page, PHOTO_TITLE, now="Click")
        _press(page, PHOTO_TITLE, now="Hover + Click")
        _drawing(page, MAP, lambda now: not lit(now), "no tile of the photo lit once it has no picks")
        _is_told(page, [], "once the photo has no picks")

        # The squares take the picks back, and a pick tells their rows again.
        _press(page, SQUARES_TITLE, now="Interaction only")
        _press(page, SQUARES_TITLE, now="Hover")
        _pick(page, SQUARES[row], view)
        _is_told(page, [row], "once the squares have the picks again")
        _asked_the_service_alone(photo, asked, backend, before)

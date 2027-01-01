"""Autark maps draw an image as map tiles, which the page's own backend serves.

A map whose basemap names an input (``"urlTemplate": "input_0"``) draws the
image of that input as map tiles, under its layers (docs/USAGE.md, "Large
rasters as map tiles"). Here the image is each kind an input can bring:

- the raster a Python node returns, under streets colored by their width;
- a small GeoTIFF a Data Loading node takes, alone and under its own credit;
- the drone photos of a raster collection, side by side, under their
  footprints and trees, and alone on Media's Mosaic Map, whose document names
  its input already;
- a GeoTIFF of 15,000 by 4,100 cells, more than an Autark map loads at its own
  size, which a Data Loading node takes too;
- a Python node's raster with a hole of cells with no data, along which no dark
  line runs, whether it is drawn as map tiles or as a layer.

The same map is drawn for another account that opens the dataflow by its link,
for a dashboard's visitor who is not signed in, whose page holds no raster, and
for a hosted guest on their own copy of an example, and an agent's picture of it
holds the image. A reader who may not have a collection's files, an editor's
that the owner has not added to the dataflow, sees its footprints and is told
why the photos are left out.

Each scene reads the map as it is drawn. Once its tiles have settled, none is
missing; the image's colors stand where they should, on as much of the canvas
as Curio frames an image on; the map credits it; and every tile came from this
worker's backend, on the path of the map's own dataflow. The address of a tile
holds a signed token, which neither the saved dataflow nor what an agent reads
of it may hold, and which no failure here prints.

What a link opens, and for whom, is asked over HTTP in
``test_map_tile_links_e2e.py``. The maps need WebGPU, so these run on a GPU
runner (``runner_split.py``).
"""

from __future__ import annotations

import base64
import json
import re
import time
from contextlib import closing
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import allure
import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import expect

from .test_agent_view_pictures_e2e import (
    PictureRequests,
    Room,
    _node,
    askers_card,
    kept_for_the_asker,
    look,
    open_chat,
    send,
    the_picture_sent,
)
from .test_autark_map_keys_e2e import _CREDITS_JS, _drawing, _layer
from .test_dashboard_raster_e2e import _serve_dashboards
from .test_guests_and_an_editor_on_one_example_e2e import _example
from .test_map_tile_links_e2e import _account, _ask, _invite, _own_collection, _play
from .test_package_roundtrip_e2e import _expand_package
from .test_server_run_e2e import _wait_for_run_to_end
from .utils import (
    CLOSEUP_MAX_DIFF_RATIO,
    CLOSEUP_PIXEL_THRESHOLD,
    REPO_ROOT,
    allow_guest_login_env,
    api_json,
    assert_autark_map_drawn,
    autark_map_framing,
    captured_agent_prompts,
    close_tools_palette,
    connect_nodes,
    dataset_widget_state,
    drag_to_canvas,
    frame_nodes,
    named_dataflow,
    node_locator,
    open_tools_palette,
    pin_node,
    play_node,
    play_node_and_wait_for_its_run,
    require_webgpu,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
    script_agent_replies,
    set_canvas_zoom,
    stub_db_login,
    wait_for_changes_kept,
    wait_for_dataflow_open,
    wait_for_node_code,
    wait_for_node_done,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "map-tiles"
AUTARK, PYTHON, LOADING = "curio.builtin/autk-grammar", "curio.builtin/python-computation", "curio.builtin/data-loading"
#: The node whose output the map draws as map tiles, the one whose table it
#: draws over them, and the map.
IMAGE, LAYER, MAP = "map-tiles-image", "map-tiles-layer", "map-tiles-map"
WINDOW = {"viewport": {"width": 1280, "height": 768}, "reduced_motion": "reduce"}

# ---------------------------------------------------------------------------
# The image of areas of one color each
# ---------------------------------------------------------------------------

#: The colors of the image's areas, three rows of four, all of one size. Any two
#: are far apart, and none is a gray, which the edges of a text can have.
AREAS = (
    ((200, 60, 40), (40, 150, 70), (40, 90, 200), (230, 200, 60)),
    ((120, 60, 150), (160, 170, 230), (30, 160, 170), (235, 110, 160)),
    ((120, 130, 30), (25, 35, 80), (240, 130, 40), (140, 225, 170)),
)
ROWS, COLUMNS = len(AREAS), len(AREAS[0])
#: How far a channel of a pixel may be from the color it should have: a map tile
#: is a WebP, which keeps colors nearly, not exactly, and a map scales it.
NEAR = 14

#: A Python node's raster of the areas: 640 by 480 cells of 1 m.
IMAGE_CODE = f"""import numpy as np
import rasterio
from rasterio.transform import from_origin

areas = np.array({AREAS}, dtype="uint8")
cells = areas.repeat(160, axis=0).repeat(160, axis=1)
path = curio_output_file("photo.tif")
with rasterio.open(path, "w", driver="GTiff", width=640, height=480, count=3, dtype="uint8",
                   crs="EPSG:3857", transform=from_origin(-9754000, 5147000, 1, 1)) as made:
    made.write(cells.transpose(2, 0, 1))
return rasterio.open(path)"""

#: A street on each border between two areas, 20 m wide from north to south and
#: 30 m wide from west to east.
STREETS_CODE = """import geopandas as gpd
from shapely.geometry import box

west, north = -9754000, 5147000
streets = [box(west + east - 10, north - 480, west + east + 10, north) for east in (160, 320, 480)]
streets += [box(west, north - south - 15, west + 640, north - south + 15) for south in (160, 320)]
return gpd.GeoDataFrame({"width": [20, 20, 20, 30, 30]}, geometry=streets, crs="EPSG:3857")"""
#: How far from a border every street reaches, in areas: 7 m, where the colors
#: of the two areas no longer run into each other.
ON_A_STREET = 7 / 160

#: The streets colored by their width, as the guide's example of map tiles does,
#: and in one dark color, with no legend.
BY_WIDTH = {"dataRef": "input_1", "getFnv": "width"}
DARK = {"dataRef": "input_1", "color": "#101010"}
#: What that example calls its image, and whom it credits.
TITLE, CREDIT = "Orthophoto", "Cook County"
#: What the node of that map is called, and what an agent on it answers.
MAP_TITLE, REPLY = "Streets over the photo", "It draws a photo of the county."

#: The raster of the largest scene, over 8,192 cells on a side.
WIDTH, HEIGHT = 15_000, 4_100
#: How long the first draw of a raster that large may take, with its smaller
#: copies made before it.
LARGEST_MS = 600_000


def _write_the_areas(path, *, width: int, height: int, cell: float, crs: str, corner: tuple, credit: str) -> None:
    """Write the image as a GeoTIFF of *width* by *height* cells, *cell* metres
    on a side, whose north-west corner is *corner* in *crs*, and whose tags
    credit *credit*. It is written 512 rows at a time, and compresses to a
    small file, each of its blocks being of a few colors."""
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.windows import Window

    areas, across = np.array(AREAS, "uint8"), np.arange(width) * COLUMNS // width
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=3, dtype="uint8", crs=crs,
        transform=from_origin(*corner, cell, cell), photometric="RGB", compress="DEFLATE",
        tiled=True, blockxsize=512, blockysize=512,
    ) as made:
        for top in range(0, height, 512):
            down = np.arange(top, min(top + 512, height)) * ROWS // height
            made.write(areas[down][:, across].transpose(2, 0, 1), window=Window(0, top, width, len(down)))
        made.update_tags(TIFFTAG_COPYRIGHT=credit)


def _place(drawn: np.ndarray, ratio: float) -> tuple[slice, slice]:
    """The rows and the columns of a map's canvas that an image *ratio* times as
    wide as it is high lies on, from the pixels that show it (*drawn*). The
    image is there whole, and as large as Curio frames it: with 8% to spare."""
    rows, columns = np.flatnonzero(drawn.any(axis=1)), np.flatnonzero(drawn.any(axis=0))
    assert len(rows), "the canvas shows nothing of the image"
    top, bottom, left, right = rows[0], rows[-1] + 1, columns[0], columns[-1] + 1
    high, wide = drawn.shape
    framed = min(wide / ratio, high) / 1.08
    assert (right - left, bottom - top) == pytest.approx((framed * ratio, framed), rel=0.05), (
        f"the image is drawn {right - left} by {bottom - top} pixels large on a canvas of {wide} by {high}, "
        f"not {framed * ratio:.0f} by {framed:.0f}")
    return slice(top, bottom), slice(left, right)


def _shows_the_areas(pixels: np.ndarray, *, ratio: float = COLUMNS / ROWS, streets: bool = False) -> None:
    """*pixels*, a map's canvas, show the image, *ratio* times as wide as it is
    high: each area where it lies, in its color, and, with *streets*, none of
    those colors on a street."""
    drawn = np.zeros(pixels.shape[:2], bool)
    for color in np.array(AREAS, "int16").reshape(-1, 3):
        drawn |= np.abs(pixels - color).max(axis=2) <= NEAR
    where = _place(drawn, ratio)
    place, drawn = pixels[where], drawn[where]
    high, wide = drawn.shape

    def at(row: float, column: float) -> tuple[int, int]:
        """The pixel *row* areas down and *column* areas across."""
        return int(row * high / ROWS), int(column * wide / COLUMNS)

    for row, line in enumerate(AREAS):
        for column, color in enumerate(line):
            middle = place[at(row + 0.5, column + 0.5)]
            assert np.abs(middle - color).max() <= NEAR, (
                f"the area {row + 1} down and {column + 1} across is {tuple(middle.tolist())}, not {color}")
    least = 0.7 if streets else 0.9
    assert drawn.mean() >= least, f"{drawn.mean():.0%} of the image's place has its colors, under {least:.0%}"
    if streets:
        crossed = [at(row + 0.5, column + side) for row in range(ROWS) for column in range(1, COLUMNS)
                   for side in (-ON_A_STREET, ON_A_STREET)]
        crossed += [at(row + side, column + 0.5) for row in range(1, ROWS) for column in range(COLUMNS)
                    for side in (-ON_A_STREET, ON_A_STREET)]
        bare = [pixel for pixel in crossed if drawn[pixel]]
        assert not bare, f"the image shows where a street lies, at {bare} of {(high, wide)}"


# ---------------------------------------------------------------------------
# An image with a hole
# ---------------------------------------------------------------------------

#: A Python node's raster of one color, 640 by 480 cells of 1 m, with a hole in
#: its middle: cells with no data, in a circle, whose edge crosses the pixels of
#: a map at every offset. No map tile lies in it whole.
SAND = (230, 200, 60)
HOLE_CODE = f"""import numpy as np
import rasterio
from rasterio.transform import from_origin

rows, columns = np.mgrid[:480, :640]
cells = np.full((480, 640, 3), {SAND}, dtype="uint8")
cells[(rows - 240) ** 2 + (columns - 320) ** 2 < 100 ** 2] = 0
path = curio_output_file("hole.tif")
with rasterio.open(path, "w", driver="GTiff", width=640, height=480, count=3, dtype="uint8", nodata=0,
                   crs="EPSG:3857", transform=from_origin(-9754000, 5147000, 1, 1)) as made:
    made.write(cells.transpose(2, 0, 1))
return rasterio.open(path)"""
#: The same raster as a layer of the map, in its own colors.
IN_ITS_COLORS = {"dataRef": "input_0", "rgbBands": ["band_1", "band_2", "band_3"]}


def _shows_no_dark_edge(pixels: np.ndarray) -> None:
    """*pixels*, a map's canvas, show the image, the map's ground in its hole,
    and along their edges nothing darker than both, in red, in which the two are
    as bright."""
    ground = pixels[0, 0]
    image, bare = (np.abs(pixels - color).max(axis=2) <= NEAR for color in (SAND, ground))
    high, wide = image.shape
    middle = high // 2, wide // 2
    assert image.mean() > 0.5 and bare[middle], (
        f"the image covers {image.mean():.0%} of the canvas, with {tuple(pixels[middle].tolist())} in its hole, "
        f"not {tuple(ground.tolist())}")
    edges, brightness = int((~(image | bare)).sum()), min(SAND[0], int(ground[0]))
    assert edges > 300, f"only {edges} pixels lie on an edge"
    dark = brightness - pixels[..., 0] > 2 * NEAR
    assert not dark.any(), (
        f"{int(dark.sum())} of the {edges} pixels on an edge are darker than the image and the map's ground: "
        f"{int(pixels[..., 0].min())} in red, not {brightness}")


# ---------------------------------------------------------------------------
# The drone photos of a collection
# ---------------------------------------------------------------------------

#: The two files of the collection, side by side from west to east, 32 by 32
#: cells of 0.5 m each (``scripts/build_example_storage.py``'s ``write_orthos``).
PHOTOS = [f"{REPO_ROOT}/docs/examples/data/storage/orthos/2024/tile_000{number}.tif" for number in (1, 2)]
#: Eighteen trees on the photos, each of a height of its own.
TREES_CODE = """import geopandas as gpd
from shapely.geometry import Point

west, north = 447600, 4636800
crowns = [Point(west + (i + 0.5) * 32 / 6, north - (j + 0.5) * 16 / 3).buffer(1) for i in range(6) for j in range(3)]
return gpd.GeoDataFrame({"height": range(1, 19)}, geometry=crowns, crs="EPSG:32616")"""

PHOTOS_TITLE, FOOTPRINTS, TREES = "Drone photos", "Footprints", "Trees"
#: The footprints' color, and how much of it is laid over what is under it.
YELLOW, LAID = (255, 212, 0), 0.25
#: The photos of the collection on input_0 under their footprints and the trees.
OVER_THE_PHOTOS = [
    {"dataRef": "input_0", "title": FOOTPRINTS, "color": "#ffd400", "opacity": LAID},
    {"dataRef": "input_1", "title": TREES, "getFnv": "height"},
]
#: Whom a collection's files are credited to: the source it was added from and
#: its publisher.
PHOTOS_CREDIT = "Example storage, Curio"
#: Media's map of a collection, by the name the rail gives it, and the document
#: it opens with.
MEDIA, MOSAIC_MAP = "curio.media@1", "curio.media/mosaic-map@1"
MOSAIC_DOCUMENT = Path(REPO_ROOT, "packages", MEDIA, "sources", "mosaic-map.json").read_text(encoding="utf-8")
#: Why the map of someone who may not have a collection's files leaves them out.
LEFT_OUT = (
    "The imagery of input_0 comes from a dataset you cannot read in this dataflow. "
    "Once the owner adds that dataset to the dataflow, everyone who opens the dataflow or its dashboard sees it.")


def _shows_the_photos(pixels: np.ndarray, *, photos: bool = True, footprints: bool = True) -> None:
    """*pixels*, a map's canvas, show the footprints laid over the photos, each
    on its side, or, with no *photos*, over the map's bare background. The trees
    and the lines around the footprints take a sixth of that place. With no
    *footprints*, the photos show alone, with nothing over them."""
    import rasterio

    background = pixels[0, 0]
    where = _place(np.abs(pixels - background).max(axis=2) > NEAR, 2)
    place = pixels[where]
    high, wide = place.shape[:2]
    under = background
    if photos:
        files = []
        for path in PHOTOS:
            with rasterio.open(path) as photo:
                files.append(photo.read().transpose(1, 2, 0))
        under = np.asarray(Image.fromarray(np.hstack(files)).resize((wide, high), Image.Resampling.BILINEAR))
    laid = LAID * np.array(YELLOW) + (1 - LAID) * under if footprints else under
    alike = (np.abs(place - laid).max(axis=2) <= NEAR).mean()
    least = 0.7 if footprints else 0.8
    what = f"the footprints over {'the photos' if photos else 'the bare map'}" if footprints else "the photos alone"
    assert alike >= least, f"{alike:.0%} of the image's place shows {what}, under {least:.0%}"


# ---------------------------------------------------------------------------
# Dataflows
# ---------------------------------------------------------------------------

def _map(called: str, layers: list, *, title: str | None = None, credit: str = "", **more) -> dict:
    """The map's node, *called* so: input_0 as map tiles, under *layers*."""
    basemap = {"source": {"urlTemplate": "input_0", "attribution": credit}, **({"title": title} if title else {})}
    document = json.dumps({"map": {"basemap": basemap, "layerRefs": layers}}, indent=2)
    return _node(MAP, AUTARK, 700, document, **{"title": called, "width": 600, "height": 480, **more})


def _spec(name: str, image: dict, mapped: dict, layer: dict | None = None) -> dict:
    """The dataflow *name*: the node *image* feeds the map *mapped* its input_0,
    and the node *layer*, if any, its input_1."""
    fed = [(image, "in")] + ([(layer, "in_1")] if layer else [])
    edges = [{"id": f"reactflow__edge-{node['id']}out-{MAP}{circle}", "source": node["id"], "target": MAP,
              "sourceHandle": "out", "targetHandle": circle} for node, circle in fed]
    return {"name": name, "dataflow": {
        "name": name, "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [*(node for node, _circle in fed), mapped], "edges": edges,
    }}


def _of_the_areas(name: str, layer: dict, **more) -> dict:
    """The dataflow *name*, whose map draws a Python node's raster of the areas
    under the streets, drawn as *layer*."""
    return _spec(
        name, _node(IMAGE, PYTHON, 0, IMAGE_CODE, saveOutputDataset=True),
        _map(MAP_TITLE, [layer], title=TITLE, credit=CREDIT, **more),
        _node(LAYER, PYTHON, 0, STREETS_CODE, y=520, saveOutputDataset=True),
    )


def _of_the_hole(name: str, *, as_tiles: bool) -> dict:
    """The dataflow *name*, whose map draws the image with a hole, as map tiles
    or as a layer."""
    layer = json.dumps({"map": {"layerRefs": [IN_ITS_COLORS]}}, indent=2)
    mapped = _map(name, []) if as_tiles else _node(MAP, AUTARK, 700, layer, title=name, width=600, height=480)
    return _spec(name, _node(IMAGE, PYTHON, 0, HOLE_CODE, saveOutputDataset=True), mapped)


def _photos_loader(collection: str, x: int = 0, **more) -> dict:
    """The Data Loading node that loads *collection*, the drone photos."""
    code = f'collection = curio_load_collection("{collection}")\n\nreturn collection\n'
    return _node(IMAGE, LOADING, x, code, saveOutputDataset=True, **more)


def _of_the_photos(name: str, collection: str, **more) -> dict:
    """The dataflow *name*, whose map draws the photos of *collection*."""
    return _spec(
        name, _photos_loader(collection),
        _map("Trees over the photos", OVER_THE_PHOTOS, title=PHOTOS_TITLE, **more),
        _node(LAYER, PYTHON, 0, TREES_CODE, y=520, saveOutputDataset=True),
    )


def _of_a_file(name: str, **more) -> dict:
    """The dataflow *name*, whose map draws the GeoTIFF its Data Loading node
    is given, alone, and credits whom the file does."""
    data = {"keywords": [], "widgets": [{"name": "data", "type": "dataset", "label": "Data", "default": ""}]}
    loader = _node(IMAGE, LOADING, 0, "data = curio_load_data([!! data !!])\nreturn data\n", metadata=data)
    return _spec(name, loader, _map("Photo of the county", [], **more))


def _new_dataflow(backend: str, token: str, spec: dict, collection: str | None = None) -> str:
    """The id of a new dataflow of *spec*, of the one signed in as *token*, with
    their *collection*, if any, among its datasets."""
    dataflow = api_json(f"{backend}/api/projects", token, method="POST",
                        payload={"name": spec["name"], "spec": {"dataflow": spec["dataflow"]}})["id"]
    if collection:
        api_json(f"{backend}/api/dataflows/{dataflow}/datasets/install", token, method="POST",
                 payload={"datasetId": collection})
    return dataflow


def _play_and_save(backend: str, token: str, dataflow: str, spec: dict) -> None:
    """Play the nodes that feed the map of *dataflow*, as its owner's canvas
    does, and save what they made."""
    outputs = []
    for node in spec["dataflow"]["nodes"]:
        if node["id"] != MAP:
            made = _play(backend, token, dataflow, node["content"], node=node["id"])
            outputs.append({"node_id": node["id"], "filename": made["path"], "data_type": made["dataType"]})
    api_json(f"{backend}/api/projects/{dataflow}/outputs", token, method="POST", payload={"outputs": outputs},
             timeout=120)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

class TileRequests:
    """The map tiles a page asks for: the address of each without its query, the
    tokens those queries hold, which no failure prints, and each answer's status
    and type."""

    def __init__(self, page):
        self.addresses: list[str] = []
        self.tokens: set[str] = set()
        self.answers: list[tuple[int, str]] = []
        page.on("request", lambda request: self.sent(request.url))
        page.on("response", lambda response: self.answered(
            response.url, response.status, response.headers.get("content-type", "")))

    @staticmethod
    def _names_a_tile(url: str) -> bool:
        """Whether *url* ends as any web map's tile does, whoever serves it."""
        return re.search(r"/\d+/\d+/\d+(\.\w+)?$", urlsplit(url).path) is not None

    def sent(self, url: str) -> None:
        if self._names_a_tile(url):
            asked = urlsplit(url)
            self.addresses.append(f"{asked.scheme}://{asked.netloc}{asked.path}")
            self.tokens.update(parse_qs(asked.query).get("t", []))

    def answered(self, url: str, status: int, kind: str) -> None:
        if self._names_a_tile(url):
            self.answers.append((status, kind))

    def all_from(self, backend: str, dataflow: str) -> None:
        """Every tile was asked for at *backend*, on the path of *dataflow*, and
        came as a WebP. An answer of 503 says to ask again."""
        path = f"{backend}/api/projects/{dataflow}/map-tiles/"
        tile = re.compile(re.escape(path) + r"\d+/\d+/\d+")
        elsewhere = sorted({address for address in self.addresses if not tile.fullmatch(address)})
        assert not elsewhere, f"the map asked for tiles that are not at {path}: {elsewhere[:5]}"
        came = [answer for answer in self.answers if answer[0] != 503]
        assert came and set(came) == {(200, "image/webp")}, (
            f"the {len(self.addresses)} tiles the map asked for were answered {sorted(set(self.answers))}")

    def in_none_of(self, text: str, what: str) -> None:
        """*text*, which is *what*, holds no part of a tile's token."""
        parts = {part for token in self.tokens for part in token.split(".") if len(part) > 8}
        assert parts, "the map's tiles have no token to look for"
        assert not any(part in text for part in parts), f"{what} holds a part of a map tile's signed address"


def _open(page, base: str, dataflow: str, role: str, *, holds: str = MAP) -> None:
    """Open the canvas of *dataflow*, which *holds* a node, and wait until its
    room names this tab its *role*, with the canvas bound to the dataflow's doc."""
    page.goto(f"{base}/dataflow/{dataflow}", timeout=120000)
    node_locator(page, holds).wait_for(timeout=60000)
    page.locator(f'[data-curio-room-role="{role}"]').wait_for(state="attached", timeout=30000)
    page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
    require_webgpu(page)


def _open_dashboard(page, base: str, dataflow: str) -> None:
    page.goto(f"{base}/dashboard/{dataflow}", wait_until="domcontentloaded")
    page.get_by_test_id("open-dataflow-link").wait_for(state="visible", timeout=45000)


def _play_the_map(page, *, node: str = MAP, timeout_ms: int = 180_000) -> None:
    """Play the map *node*, and the nodes that feed it first."""
    frame_nodes(page, [node])
    play_node(page, node)
    wait_for_node_done(page, node, node_type="autk-grammar", timeout_ms=timeout_ms)


def _pixels(png: bytes) -> np.ndarray:
    """The red, green and blue of *png*, by row and column."""
    return np.asarray(Image.open(BytesIO(png)).convert("RGB"), "int16")


def _canvas_shows(page, shows, what: str, *, node: str = MAP) -> None:
    """*shows*, a check of a canvas's pixels, passes on that of the map *node*
    within 30 s. One that does not leaves the canvas in the report, as *what*."""
    deadline = time.monotonic() + 30
    while True:
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, node)
        assert url, "the node has no map"
        png = base64.b64decode(url.split(",", 1)[1])
        try:
            return shows(_pixels(png))
        except AssertionError:
            if time.monotonic() >= deadline:
                allure.attach(png, name=f"{what}: the canvas that failed", attachment_type=allure.attachment_type.PNG)
                raise
        page.wait_for_timeout(500)


def _draws_map_tiles(page, title: str, *, node: str = MAP) -> None:
    """The map *node* draws the tiles of the image *title*, every one it needs,
    once they have settled. Tiles that were all refused settle too, and are
    missing."""
    drawn = _drawing(page, node, lambda now: (now.get("tiles") or {}).get("settled"), "map tiles that settle",
                     timeout=60000)
    tiles, layers = drawn["tiles"], [(layer["id"], layer["type"]) for layer in drawn["layers"]]
    assert tiles["title"] == title and (title, "tiles") in layers, (
        f"the map draws the tiles of {tiles['title']!r} among {layers}, not those of {title!r}")
    assert tiles["shown"] and tiles["missing"] == 0 and tiles["ready"] == tiles["selected"] > 0, tiles


def _shows_the_image(page, shows, asked: TileRequests, backend: str, dataflow: str, *, what: str,
                     title: str = TITLE, credit: str = CREDIT, node: str = MAP) -> None:
    """The map *node* shows its image, which passes *shows*, as the map tiles
    *title* that *backend* served on the path of *dataflow*, framed on it and
    credited to *credit*, with nothing of Curio's over it."""
    assert_autark_map_drawn(page, node, timeout=120000, attach_as=what)
    _draws_map_tiles(page, title, node=node)
    _canvas_shows(page, shows, what, node=node)
    problem = autark_map_framing(page, node)
    assert problem is None, problem
    credits = page.evaluate(_CREDITS_JS, node)
    assert credits and credit in credits, f"the map credits {credits!r}, not {credit!r}"
    asked.all_from(backend, dataflow)


def _give_the_file(page, path) -> str:
    """Give the Data Loading node the file at *path*, by its Choose file, and
    return the id of the dataset of the Data Catalog it becomes."""
    frame_nodes(page, [IMAGE])
    box = node_locator(page, IMAGE).locator("[data-dataset-drop]")
    box.wait_for(state="visible", timeout=30000)
    with page.expect_file_chooser(timeout=15000) as chooser:
        box.get_by_text("Choose file", exact=True).click()
    chooser.value.set_files(str(path))
    expect(box).to_have_attribute("data-dataset-drop", "set", timeout=180000)
    wait_for_changes_kept(page)
    dataset = str(dataset_widget_state(page, IMAGE)["value"])
    assert dataset.startswith("imported."), dataset
    return dataset


# ---------------------------------------------------------------------------
# Whose image it is
# ---------------------------------------------------------------------------

def _inputs_named(text: str) -> set[str]:
    """What each ``urlTemplate`` in *text* names, whether *text* is JSON or
    holds JSON as a string of its own. Of an address, what comes before its
    query, where a token would be."""
    return set(re.findall(r'\\*"urlTemplate\\*"\s*:\s*\\*"([^"\\?]*)', text))


def test_a_python_nodes_raster_draws_as_map_tiles_whose_address_nothing_keeps(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """A Python node's raster draws as map tiles under the streets, which hide
    it where they lie. While it does, the saved dataflow, and what an agent on
    the map reads of the dataflow and of the map's node, still name the input,
    ``"urlTemplate": "input_0"``, and hold nothing of a tile's address."""
    spec = _of_the_areas("Map tiles of a raster", BY_WIDTH)
    with closing(Room(app_frontend.base_url, current_server, browser, spec)) as room:
        page = room.person("map_tiles_owner_e2e", "Map Tiles Owner", owns=True)
        dataflow, token = room.project_id, room.tokens[room.owner]
        room.attach(MAP)
        asked = TileRequests(page)
        _open(page, app_frontend.base_url, dataflow, "owner")
        _play_the_map(page)
        _shows_the_image(page, lambda pixels: _shows_the_areas(pixels, streets=True), asked, current_server, dataflow,
                         what="a Python node's raster as map tiles")
        save_node_closeup(page, STEM, MAP, test_name="python_raster", still=True, sweep_toasts=True)

        save_dataflow(page)
        saved = api_json(f"{current_server}/api/projects/{dataflow}", token, raw=True).decode("utf-8")
        asked.in_none_of(saved, "the saved dataflow")
        named = _inputs_named(saved)
        assert named == {"input_0"}, f"the saved map draws the tiles of {named}"

        reads = {"dataflow.read": {"include": ["content"]}, "node.read": {"nodeId": MAP}}
        calls = [{"text": "", "toolCalls": [{"name": name, "arguments": told}]} for name, told in reads.items()]
        script_agent_replies(current_server, *calls, REPLY, dataflow=dataflow, native_tools=True, pictures=True)
        chat = open_chat(page, MAP)
        send(chat, "Which image does this map draw?")
        expect(chat.get_by_text(REPLY)).to_be_visible(timeout=90000)
        sent = captured_agent_prompts(current_server, dataflow=dataflow)
        asked.in_none_of(json.dumps(sent), "what the agent's model was sent")
        # The model is asked again after each read, with what every read so far answered.
        answers = [[_inputs_named(str(message["content"])) for message in messages if message.get("role") == "tool"]
                   for messages in sent]
        named = dict(zip(reads, max(answers, key=len)))
        assert named == {name: {"input_0"} for name in reads}, f"the map an agent reads draws the tiles of {named}"
        _draws_map_tiles(page, TITLE)


def test_a_geotiff_a_data_loading_node_takes_draws_alone_under_its_own_credit(
    app_frontend: "FrontendPage", current_server: str, page, tmp_path,
):
    """A small GeoTIFF, given to a Data Loading node by its Choose file, draws
    as map tiles with no layer over it. The document credits no one, so the map
    credits whom the file's own copyright tag names."""
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(current_server, "file_owner")
    stub_db_login(page, app_frontend.base_url, current_server, username=username, name="File Owner")
    dataflow = _new_dataflow(current_server, token, _of_a_file("Map tiles of a GeoTIFF"))
    _write_the_areas(tmp_path / "county-photo.tif", width=640, height=480, cell=1, crs="EPSG:32616",
                     corner=(447600, 4636800), credit="Example County, 2024")

    asked = TileRequests(page)
    _open(page, app_frontend.base_url, dataflow, "owner")
    _give_the_file(page, tmp_path / "county-photo.tif")
    _play_the_map(page)
    _shows_the_image(page, _shows_the_areas, asked, current_server, dataflow, title="Basemap",
                     credit="Example County, 2024", what="a GeoTIFF of the Data Catalog as map tiles")
    save_node_closeup(page, STEM, MAP, test_name="geotiff", still=True, sweep_toasts=True)


@pytest.mark.parametrize("as_tiles", [True, False], ids=["as-map-tiles", "as-a-layer"])
def test_no_dark_line_runs_along_the_cells_with_no_data_of_a_raster(
    app_frontend: "FrontendPage", current_server: str, page, as_tiles: bool,
):
    """A Python node's raster with a hole of cells with no data, as map tiles
    and as a layer. The hole's edge fades into the map's ground, and so does the
    edge of the tiles' image: neither is drawn darker than what lies on both its
    sides."""
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(current_server, "hole_owner")
    stub_db_login(page, app_frontend.base_url, current_server, username=username, name="Hole Owner")
    dataflow = _new_dataflow(current_server, token, _of_the_hole("A raster with a hole", as_tiles=as_tiles))
    _open(page, app_frontend.base_url, dataflow, "owner")
    _play_the_map(page)
    what = f"a raster with a hole as {'map tiles' if as_tiles else 'a layer'}"
    assert_autark_map_drawn(page, MAP, timeout=120000, attach_as=what)
    if as_tiles:
        _draws_map_tiles(page, "Basemap")
    _canvas_shows(page, _shows_no_dark_edge, what)


def test_a_collections_photos_draw_side_by_side_for_whoever_opens_the_dataflow_or_its_dashboard(
    app_frontend: "FrontendPage", current_server: str, page, browser,
):
    """The two photos of a collection of the owner's, which the dataflow lists,
    draw as one image under their footprints and the trees, credited to the
    source they came from. Another account that opens the dataflow by its link
    sees them as its canvas opens, before anything is saved. The map is on the
    dashboard, so a visitor who is not signed in sees the photos there too."""
    backend = current_server
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "photos_owner")
    collection = _own_collection(backend, token)
    spec = _of_the_photos("Map tiles of a collection", collection, dashboardPinned=True)
    dataflow = _new_dataflow(backend, token, spec, collection)

    stub_db_login(page, app_frontend.base_url, backend, username=username, name="Photos Owner")
    asked = TileRequests(page)
    _open(page, app_frontend.base_url, dataflow, "owner")
    _play_the_map(page)
    _shows_the_image(page, _shows_the_photos, asked, backend, dataflow, title=PHOTOS_TITLE, credit=PHOTOS_CREDIT,
                     what="a collection's photos as map tiles")
    save_node_closeup(page, STEM, MAP, test_name="collection", still=True, sweep_toasts=True)

    with closing(browser.new_context(**WINDOW)) as reader:
        seen = reader.new_page()
        readers_name, _token = _account(backend, "photos_reader")
        stub_db_login(seen, app_frontend.base_url, backend, username=readers_name, name="Photos Reader")
        asked = TileRequests(seen)
        _open(seen, app_frontend.base_url, dataflow, "watcher")
        frame_nodes(seen, [MAP])
        _shows_the_image(seen, _shows_the_photos, asked, backend, dataflow, title=PHOTOS_TITLE, credit=PHOTOS_CREDIT,
                         what="a collection's photos for another account that opens the dataflow")

    kept = {output["node_id"] for output in save_dataflow(page).get("outputs") or []}
    assert {IMAGE, LAYER} <= kept, f"the save kept the outputs of {sorted(kept)}, which the dashboard's map reads"

    with closing(browser.new_context(**WINDOW)) as visitor:
        seen = visitor.new_page()
        asked = TileRequests(seen)
        _open_dashboard(seen, app_frontend.base_url, dataflow)
        _shows_the_image(seen, _shows_the_photos, asked, backend, dataflow, title=PHOTOS_TITLE, credit=PHOTOS_CREDIT,
                         what="a collection's photos on a dashboard, not signed in")


def test_medias_mosaic_map_draws_the_photos_of_a_collection_connected_to_it_with_nothing_written(
    app_frontend: "FrontendPage", current_server: str, page, browser,
):
    """Media's Mosaic Map, dragged from the rail's Node Catalog, opens with its
    own document, which names its input. Connected to a collection and played as
    it opened, it draws the two photos as one image with nothing over them. Its
    owner pins it to the dashboard, where a visitor who is not signed in sees
    the photos too."""
    backend, base = current_server, app_frontend.base_url
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "mosaic_owner")
    collection = _own_collection(backend, token)
    name = "Mosaic Map of a collection"
    dataflow = _new_dataflow(backend, token, {"name": name, "dataflow": {
        "name": name, "task": "", "description": "", "packages": [MEDIA, "curio.rasterization@1"], "datasets": [],
        "nodes": [_photos_loader(collection, x=300, y=300)], "edges": [],
    }}, collection)

    stub_db_login(page, base, backend, username=username, name="Mosaic Owner")
    asked = TileRequests(page)
    _open(page, base, dataflow, "owner", holds=IMAGE)
    wait_for_dataflow_open(page)
    open_tools_palette(page, "packages")
    media = page.locator(f'#packages-palette [data-pkg-palette-coords~="{MEDIA}"]')
    # An account without the packages a dataflow lists gets them as it opens it.
    media.wait_for(state="visible", timeout=120000)
    _expand_package(media)
    # Half size, so the two nodes and the connection between them fit.
    set_canvas_zoom(page, 0.5)
    mosaic = drag_to_canvas(page, media.locator(f'[data-pkg-template-id="{MOSAIC_MAP}"]'), at=(700, 150))
    close_tools_palette(page, "packages")
    wait_for_node_code(page, mosaic, MOSAIC_DOCUMENT)
    set_canvas_zoom(page, 0.5)
    connect_nodes(page, IMAGE, mosaic)
    _play_the_map(page, node=mosaic)

    def the_photos_alone(pixels: np.ndarray) -> None:
        _shows_the_photos(pixels, footprints=False)

    _shows_the_image(page, the_photos_alone, asked, backend, dataflow, title="Basemap", credit=PHOTOS_CREDIT,
                     what="a collection's photos on Mosaic Map", node=mosaic)
    save_node_closeup(page, STEM, mosaic, test_name="mosaic_map", still=True, sweep_toasts=True)
    pin_node(page, mosaic)
    kept = {output["node_id"] for output in save_dataflow(page).get("outputs") or []}
    assert IMAGE in kept, f"the save kept the outputs of {sorted(kept)}, which the dashboard's map reads"
    saved = api_json(f"{backend}/api/projects/{dataflow}", token)["spec"]["dataflow"]["nodes"]
    assert [node["content"] for node in saved if node["id"] == mosaic] == [MOSAIC_DOCUMENT], saved

    with closing(browser.new_context(**WINDOW)) as visitor:
        seen = visitor.new_page()
        asked = TileRequests(seen)
        _open_dashboard(seen, base, dataflow)
        _shows_the_image(seen, the_photos_alone, asked, backend, dataflow, title="Basemap", credit=PHOTOS_CREDIT,
                         what="a collection's photos on Mosaic Map on a dashboard, not signed in", node=mosaic)


# ---------------------------------------------------------------------------
# Who sees it
# ---------------------------------------------------------------------------

#: Keeps the text of every toast the page shows, from its start on.
_KEEP_TOASTS_JS = """
window.__curioSaid = [];
new MutationObserver(() => {
    for (const toast of document.querySelectorAll('[aria-label="Notifications"] .toast')) {
        if (!window.__curioSaid.includes(toast.textContent)) window.__curioSaid.push(toast.textContent);
    }
}).observe(document, {childList: true, subtree: true, characterData: true});
"""
#: What a node keeps of its last run.
_OUTPUT_JS = "(id) => window.__curio_reactFlow.getNodes().find((node) => node.id === id).data.output"


def test_a_reader_who_may_not_have_a_collections_files_sees_its_footprints_and_why_the_photos_are_left_out(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """An editor runs the dataflow, which loads a collection of the editor's own
    that the owner has not added to it. Another account opens the dataflow by
    its link. The reader's map draws the footprints and the trees over a bare
    background, asks for no tile, and ends well: a notice and the node's note
    say why the photos are left out, and nothing lies over the map."""
    backend = current_server
    _name, owner = _account(backend, "photos_owner")
    editors_name, editor = _account(backend, "photos_editor")
    collection = _own_collection(backend, editor)
    dataflow = _new_dataflow(backend, owner, _of_the_photos("Map tiles for a reader", collection))
    _invite(backend, owner, dataflow, editors_name)
    api_json(f"{backend}/api/projects/{dataflow}/runs", editor, method="POST", payload={})
    run = _wait_for_run_to_end(backend, editor, dataflow)
    ran = {step["nodeId"]: step["status"] for step in run["steps"]}
    assert ran[IMAGE] == ran[LAYER] == "ok", run

    with closing(browser.new_context(**WINDOW)) as readers:
        readers.add_init_script(_KEEP_TOASTS_JS)
        page = readers.new_page()
        username, _token = _account(backend, "photos_reader")
        stub_db_login(page, app_frontend.base_url, backend, username=username, name="Photos Reader")
        asked = TileRequests(page)
        _open(page, app_frontend.base_url, dataflow, "watcher")
        frame_nodes(page, [MAP])

        def both(drawn: dict) -> bool:
            return {FOOTPRINTS, TREES} <= {layer["id"] for layer in drawn["layers"]}

        # The map draws the editor's results as the page opens. Then the reader runs it.
        _drawing(page, MAP, both, "the footprints and the trees as the page opens", timeout=120000)
        ended = play_node_and_wait_for_its_run(page, MAP, node_type="autk-grammar", timeout_ms=120000)
        assert ended == "done", f"the reader's run of the map ended in {ended}"
        what = "a collection's footprints without its photos"
        assert_autark_map_drawn(page, MAP, timeout=60000, attach_as=what)
        drawn = _drawing(page, MAP, both, "the footprints and the trees")
        assert not drawn["tiles"] and not _layer(drawn, PHOTOS_TITLE), f"the reader's map draws {drawn}"
        _canvas_shows(page, lambda pixels: _shows_the_photos(pixels, photos=False), what)

        assert asked.addresses == [], f"the reader's map asked for tiles: {sorted(set(asked.addresses))[:5]}"
        output = page.evaluate(_OUTPUT_JS, MAP)
        assert (output["code"], output["content"]) == ("success", LEFT_OUT), output
        said = page.evaluate("() => window.__curioSaid")
        assert any(LEFT_OUT in toast for toast in said), f"the page's notices said {said}"
        save_node_closeup(page, STEM, MAP, test_name="reader", still=True, sweep_toasts=True)


def test_a_dashboards_visitor_sees_the_raster_which_the_page_does_not_hold(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """A dashboard's page comes with its own data. Its map draws the raster only
    as map tiles, so the page holds no raster, whether its server writes the data
    in it or it asks for it, and a visitor who is not signed in sees the image."""
    backend = current_server
    _name, token = _account(backend, "dashboard_owner")
    spec = _of_the_areas("Map tiles on a dashboard", BY_WIDTH, dashboardPinned=True)
    dataflow = _new_dataflow(backend, token, spec)
    _play_and_save(backend, token, dataflow, spec)

    with closing(browser.new_context(**WINDOW)) as visitor:
        page = visitor.new_page()
        asked = TileRequests(page)
        _open_dashboard(page, _serve_dashboards(backend), dataflow)
        written = page.locator("script#curio-dashboard-payload")
        assert written.count() == 1, "the page server wrote no data in the page"
        answered = _ask(f"{backend}/api/projects/{dataflow}/dashboard")
        for held in (json.loads(written.text_content()), answered.said()):
            assert IMAGE in {output["node_id"] for output in held["outputRefs"]}, held["outputRefs"]
            assert held["rasters"] == [], f"the page holds {len(held['rasters'])} rasters"

        _shows_the_image(page, lambda pixels: _shows_the_areas(pixels, streets=True), asked, backend, dataflow,
                         what="a raster as map tiles on a dashboard")
        save_workflow_test_screenshot(
            page, STEM, test_name="dashboard", pixel_threshold=CLOSEUP_PIXEL_THRESHOLD,
            max_diff_ratio=CLOSEUP_MAX_DIFF_RATIO, clip_selector=f'.react-flow__node[data-id="{MAP}"]',
            sweep_toasts=True, closeup=True)


def test_a_hosted_guest_draws_the_raster_from_their_own_copy(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """A hosted guest plays an example's map on its canvas. The tiles are of the
    raster their own play made, so each is asked for on the path of their own
    copy, not the example's."""
    assert allow_guest_login_env(), "this stack turns guest login off, so it has no hosted guest"
    example = _example(current_server, True, _of_the_areas("Map tiles for a guest", BY_WIDTH))
    with closing(browser.new_context(**WINDOW)) as guests:
        page = guests.new_page()
        asked = TileRequests(page)
        _open(page, app_frontend.base_url, example, "owner")
        _play_the_map(page)
        token = next(cookie["value"] for cookie in guests.cookies() if cookie["name"] == "session_token")
        copy = named_dataflow(current_server, token, example)
        assert copy != example, "the guest's canvas works on the example itself"
        _shows_the_image(page, lambda pixels: _shows_the_areas(pixels, streets=True), asked, current_server, copy,
                         what="a raster as map tiles for a hosted guest")
        save_node_closeup(page, STEM, MAP, test_name="guest", still=True, sweep_toasts=True)


def test_an_agents_picture_of_the_map_holds_its_image(
    app_frontend: "FrontendPage", current_server: str, browser,
):
    """An agent on the map asks for its picture (view.picture). The one its
    model is shown, and the owner's chat keeps, holds the image with every area
    in its color, under the streets."""
    spec = _of_the_areas("Agent picture of map tiles", DARK)
    with closing(Room(app_frontend.base_url, current_server, browser, spec)) as room:
        page = room.person("map_tiles_picture_e2e", "Map Tiles Asker", owns=True)
        room.attach(MAP)
        pictures, asked = PictureRequests(page), TileRequests(page)
        _open(page, app_frontend.base_url, room.project_id, "owner")
        _play_the_map(page)
        _shows_the_image(page, lambda pixels: _shows_the_areas(pixels, streets=True), asked, current_server,
                         room.project_id, what="a map of map tiles an agent looks at")
        save_node_closeup(page, STEM, MAP, test_name="agent", still=True, sweep_toasts=True)

        script_agent_replies(current_server, look(MAP), REPLY, dataflow=room.project_id,
                             native_tools=True, pictures=True)
        chat = open_chat(page, MAP)
        send(chat, "What does the map show?")
        expect(chat.get_by_text(REPLY)).to_be_visible(timeout=90000)
        picture = the_picture_sent(room, pictures.said)
        kept = kept_for_the_asker(room, askers_card(chat, picture, MAP_TITLE), picture, others=())
        allure.attach(kept, name="the agent's picture", attachment_type=allure.attachment_type.PNG)
        _shows_the_areas(_pixels(kept), streets=True)


# ---------------------------------------------------------------------------
# A raster no map loads at its own size
# ---------------------------------------------------------------------------

@pytest.mark.xdist_group("map-tiles-large-raster")
def test_a_raster_of_15000_by_4100_cells_a_data_loading_node_takes_draws_as_map_tiles(
    app_frontend: "FrontendPage", current_server: str, page, tmp_path,
):
    """A map loads a raster of up to 8,192 cells on a side. A GeoTIFF of 15,000
    by 4,100, given to a Data Loading node, draws whole as map tiles, from the
    smaller copies the server makes of it while the node says it runs."""
    backend, path = current_server, tmp_path / "large-photo.tif"
    page.emulate_media(reduced_motion="reduce")
    username, token = _account(backend, "large_owner")
    stub_db_login(page, app_frontend.base_url, backend, username=username, name="Large Raster Owner")
    dataflow = _new_dataflow(backend, token, _of_a_file("Map tiles of a large raster", width=900, height=360))
    _write_the_areas(path, width=WIDTH, height=HEIGHT, cell=0.3, crs="EPSG:3857", corner=(-9754000, 5147000),
                     credit="Example County, 2024")

    asked = TileRequests(page)
    dataset = None
    try:
        _open(page, app_frontend.base_url, dataflow, "owner")
        dataset = _give_the_file(page, path)
        _play_the_map(page, timeout_ms=LARGEST_MS)
        _shows_the_image(page, lambda pixels: _shows_the_areas(pixels, ratio=WIDTH / HEIGHT), asked, backend, dataflow,
                         title="Basemap", credit="Example County, 2024", what="a large raster as map tiles")
        save_node_closeup(page, STEM, MAP, test_name="large_raster", still=True, sweep_toasts=True)
    finally:
        page.goto("about:blank")
        api_json(f"{backend}/api/projects/{dataflow}", token, method="DELETE")
        if dataset:
            api_json(f"{backend}/api/datasets/{dataset}", token, method="DELETE")
        path.unlink(missing_ok=True)

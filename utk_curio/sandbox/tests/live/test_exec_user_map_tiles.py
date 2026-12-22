"""Map tiles on a stack as the deploy ships it, where each read that makes them
runs as the system account of the account it is for (``app/map_tiles.py``,
``isolation/accounts.py``).

- A raster a node returned is drawn, a large one once its levels are made, by
  reads that open the files they are given. No run of a node, not even one of the
  same account, lists or opens the folder those are kept in.
- A layer over a file that only one account may open is drawn for that account
  alone, whichever account opens it first.
- A GeoTIFF whose tags name another file is drawn from its own file alone, for
  every account, whichever opens it first.
- A path written beside the ids of a collection's files opens nothing.

Everything goes over the sandbox's HTTP API, as its backend asks it. The job
installs only pytest, so a node reads what a tile shows, and nothing here imports
from the project. ``test_map_tile_routes.py`` holds what else the routes answer.
"""
from __future__ import annotations

import base64
import json
import os
import textwrap
import time
import urllib.error
import urllib.request
import uuid

import pytest

# As in test_exec_user_boundary.py: not CURIO_SANDBOX_TOKEN, which the parent
# conftest pops for the whole session.
BASE_URL = os.environ.get("CURIO_LIVE_SANDBOX_URL", "").rstrip("/")
TOKEN = os.environ.get("CURIO_LIVE_SANDBOX_TOKEN", "")

#: Where the stack was launched inside its container.
LAUNCH_DIR = os.environ.get("CURIO_LIVE_LAUNCH_DIR", "/app")

#: The storage keys of two accounts, user ids as the backend writes them. The
#: stack's database holds neither.
ACCOUNT, ANOTHER = "990005", "990006"

#: The session their outputs are made and opened under.
SESSION = "map-tiles-live"

#: The exec-user stack, which a run leaves out unless CURIO_LIVE_SANDBOX_URL
#: names its sandbox (utk_curio/backend/tests/places.py).
pytestmark = pytest.mark.exec_user_stack

#: The committed example collection of four rasters, two by two in one place,
#: and where a run of a node has its index and its files, as the backend tells
#: it. All ship in the image.
COLLECTION = "data.curio.storage-orthos"
INDEX = f"{LAUNCH_DIR}/datasets/{COLLECTION}@1/data/index.parquet"
FILES = {"kind": "rasters", "root": f"{LAUNCH_DIR}/docs/examples/data/storage"}

#: A function for a node's code: a raster of one color, a value for each band.
WRITES_A_RASTER = """
import os

import numpy as np
import rasterio
from rasterio.transform import from_origin

def write(path, color, width=256, height=256):
    cells = np.stack([np.full((height, width), value, "uint8") for value in color])
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=len(color), dtype="uint8",
        crs="EPSG:3857", transform=from_origin(-9754000.0, 5147000.0, 10.0, 10.0),
    ) as raster:
        raster.write(cells)
    return path
"""

#: A node that leaves a gray raster in its account's work folder, which no other
#: account may pass through, and a layer over it that any may read, and prints
#: the layer's path.
LEAVES_A_LAYER = WRITES_A_RASTER + """
cells, layer = write(os.path.abspath("NAME.tif"), [90]), os.path.abspath("NAME.vrt")
with open(layer, "w") as handle:
    handle.write(
        '<VRTDataset rasterXSize="256" rasterYSize="256"><SRS>EPSG:3857</SRS>'
        "<GeoTransform>-9754000, 10, 0, 5147000, 0, -10</GeoTransform>"
        '<VRTRasterBand dataType="Byte" band="1"><SimpleSource>'
        '<SourceFilename relativeToVRT="0">' + cells + "</SourceFilename><SourceBand>1</SourceBand>"
        "</SimpleSource></VRTRasterBand></VRTDataset>"
    )
os.chmod(layer, 0o644)
print(layer)
"""

#: A node that leaves a red raster in its account's work folder, and a large blue
#: one that any may read, whose tags name the red one as the file its smaller
#: copies are in, and prints the blue one's path.
LEAVES_A_TAGGED_RASTER = WRITES_A_RASTER + """
red, blue = os.path.abspath("NAME-red.tif"), os.path.abspath("NAME.tif")
write(red, [220, 30, 30], 1050, 350)
write(blue, [30, 120, 210], 2100, 700)
with rasterio.open(blue, "r+") as raster:
    raster.update_tags(ns="OVERVIEWS", OVERVIEW_FILE=red)
os.chmod(blue, 0o644)
print(blue)
"""

#: A node that prints what it is answered when it lists and opens what is kept
#: for map tiles, and the source KEY of them, by name.
TRIES_WHAT_IS_KEPT = f"""
import json, os
folder = "{LAUNCH_DIR}/.curio/data/map-tiles"
kept = folder + "/KEY/"
def tried(attempt):
    try:
        attempt()
    except PermissionError:
        return "refused"
    except OSError as error:
        return type(error).__name__
    return "done"
print(json.dumps({{
    "folder": tried(lambda: os.listdir(folder)), "source": tried(lambda: os.listdir(kept)),
    "description": tried(lambda: open(kept + "source.json").read()),
    "levels": tried(lambda: open(kept + "overviews.tif", "rb").read()),
    "written": tried(lambda: open(kept + "record.json", "a")),
}}))
"""

#: A node that prints the format and one pixel of a picture.
READS_A_PIXEL = """
import base64, io, json
from PIL import Image
with Image.open(io.BytesIO(base64.b64decode("PICTURE"))) as picture:
    print(json.dumps([picture.format, *picture.convert("RGBA").getpixel((ACROSS, DOWN))]))
"""


def _ask(method, path, body=None, headers=None, *, timeout=180):
    """The status and the bytes of one answer of the sandbox."""
    request = urllib.request.Request(
        BASE_URL + path, method=method, data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Curio-Sandbox-Token": TOKEN, **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def _played(code, **more):
    """The id of the output of a Python node of :data:`ACCOUNT` whose code is
    *code*, and what it printed."""
    status, raw = _ask("POST", "/exec", {
        "code": textwrap.indent(code.strip("\n"), "    ") + "\n", "file_path": "",
        "nodeType": "curio.builtin/python-computation", "dataType": "", "user_key": ACCOUNT, "session_id": SESSION,
        **more,
    })
    assert status == 200, raw[:2000]
    reply = json.loads(raw)
    assert not reply.get("stderr"), f"the node failed:\n{reply['stderr']}"
    return (reply.get("output") or {}).get("path"), "\n".join(reply.get("stdout") or [])


def _open(output, account=ACCOUNT, **body):
    """The status and the answer of the opening of *output* for *account*."""
    status, raw = _ask(
        "POST", "/map-tiles/open", {"fileName": output, "address": account, **body},
        {"X-Curio-Account": account, "X-Curio-Session": SESSION},
    )
    return status, json.loads(raw)


def _ready(output, **body):
    """The answer of the opening of *output* once it is ready."""
    end = time.monotonic() + 120
    status, answer = _open(output, **body)
    while status == 202 and time.monotonic() < end:
        time.sleep(0.5)
        status, answer = _open(output, **body)
    assert (status, answer.get("state")) == (200, "ready"), answer
    return answer


def _pixel(answer, across=0.5, down=0.5, out=0):
    """The red, green, blue and alpha that the map tiles of the source *answer*
    describes show there, as parts of its width and its height, *out* zooms out
    of its deepest."""
    west, south, east, north = answer["bounds"]
    zoom, half = answer["maxZoom"] - out, 20037508.342789244
    side = 2 * half / 2 ** zoom
    column = (west + across * (east - west) + half) / side
    row = (half - north + down * (north - south)) / side
    status, picture = _ask("GET", f"/map-tiles/tile?z={zoom}&x={int(column)}&y={int(row)}", headers={
        "X-Curio-Map-Tiles": answer["key"], "X-Curio-Map-Tiles-Address": ACCOUNT,
    })
    assert status == 200, picture[:2000]
    code = READS_A_PIXEL.replace("ACROSS", str(int(column % 1 * 256))).replace("DOWN", str(int(row % 1 * 256)))
    # The picture last: its letters may spell another word that is replaced.
    _output, printed = _played(code.replace("PICTURE", base64.b64encode(picture).decode("ascii")))
    kind, *pixel = json.loads(printed)
    assert kind == "WEBP", kind
    return pixel


def _near(pixel, color):
    """Whether *pixel* is *color* as a WebP keeps it, and solid."""
    return pixel[3] == 255 and max(abs(one - other) for one, other in zip(pixel, color)) <= 6


@pytest.mark.parametrize("width, height, first", [(256, 256, 200), (2100, 700, 202)], ids=["small", "large"])
def test_a_raster_is_drawn_and_no_run_of_a_node_reaches_what_is_kept_of_it(width, height, first):
    """The run is of the account the raster was drawn for. A large one's levels
    are made, and read, for no account."""
    output, _printed = _played(
        WRITES_A_RASTER
        + f'return rasterio.open(write(curio_output_file("city.tif"), [30, 120, 210], {width}, {height}))\n')

    status, answer = _open(output)
    assert status == first, answer
    ready = _ready(output)

    assert ready["key"] == answer["key"] and _near(_pixel(ready), (30, 120, 210))
    _output, printed = _played(TRIES_WHAT_IS_KEPT.replace("KEY", ready["key"]))
    assert json.loads(printed) == dict.fromkeys(("folder", "source", "description", "levels", "written"), "refused")


@pytest.mark.parametrize("order", [(ACCOUNT, ANOTHER), (ANOTHER, ACCOUNT)], ids=["its-own-first", "another-first"])
def test_a_layer_over_an_accounts_own_file_is_drawn_for_that_account_alone(order):
    """Another account opens the layer itself, and not the file it reads."""
    name = f"private-{uuid.uuid4().hex}"
    _output, layer = _played(LEAVES_A_LAYER.replace("NAME", name))

    answers = {account: _open("1700000000000_abcdef01", account, savedPath=layer) for account in order}

    assert answers[ANOTHER] == (422, {
        "error": "unreadable", "message": f"it reads {name}.tif, which cannot be opened for this account",
    })
    status, answer = answers[ACCOUNT]
    assert (status, answer.get("state")) == (200, "ready"), answer
    assert _near(_pixel(answer), (90, 90, 90))


@pytest.mark.parametrize("order", [(ACCOUNT, ANOTHER), (ANOTHER, ACCOUNT)], ids=["its-own-first", "another-first"])
def test_a_geotiff_whose_tags_name_another_file_is_drawn_from_its_own_for_each_account(order):
    """In its own blue, near and far, whichever account opens it first."""
    _output, blue = _played(LEAVES_A_TAGGED_RASTER.replace("NAME", f"tagged-{uuid.uuid4().hex}"))

    for account in order:
        answer = _ready("1700000000000_abcdef01", account=account, savedPath=blue)
        seen = {out: _pixel(answer, out=out) for out in (0, 4)}
        assert all(_near(pixel, (30, 120, 210)) for pixel in seen.values()), (account, seen)


def test_a_path_planted_beside_a_collections_file_ids_opens_nothing():
    """The rows a node loaded are opened by their ids: with the path of a yellow
    raster, and its no-data value, on each of them, they are the source they
    were."""
    loads = f'files = curio_load_collection("{COLLECTION}")\n'
    has = {"dataset_paths": {COLLECTION: INDEX}, "collections": {COLLECTION: FILES}}
    plain, _printed = _played(loads + "return files\n", **has)
    planted, _printed = _played(
        WRITES_A_RASTER + loads
        + 'return files.assign(path=write(os.path.abspath("yellow.tif"), [240, 230, 20]), nodata=0.0)\n', **has)
    where = {
        "collections": {COLLECTION: FILES}, "indexes": {COLLECTION: INDEX},
        "opensAs": {"account": ACCOUNT, "owners": []},
    }

    assert _open(planted) == (200, {"state": "collections", "collections": [COLLECTION]})
    answer = _ready(planted, **where)

    assert answer == _ready(plain, **where)
    assert answer["collections"] == [COLLECTION]
    # In the middle of the first of the two places.
    pixel = _pixel(answer, 0.25)
    assert pixel[3] == 255 and not _near(pixel, (240, 230, 20)), pixel

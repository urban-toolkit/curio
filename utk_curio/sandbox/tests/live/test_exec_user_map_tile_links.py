"""Links to map tiles on a stack as the deploy ships it, where each account's
runs and reads are made as a system account of its own: what each reader of a
dataflow is drawn (``backend/app/projects/map_tiles.py``).

- An owner and an editor they invited each play a node that writes a raster of
  one color, whose credit names the system account it was written as. Each of
  them draws both, as do an account that opened the dataflow's link and a viewer
  of the dashboard, who has no account, and the viewer one that a run they
  started wrote, as the owner's system account.
- A layer the owner made reads a file that only the owner's system account may
  open. Whoever opens the dataflow or its dashboard draws it, whoever asks
  first: a result is read as the account whose run made it. So a layer the
  editor made over that file is drawn for nobody, the owner among them.

Everything goes over HTTP to the stack's backend, as a page and its map ask it:
nothing here imports from the project, and the job installs only pytest, so a
node reads what the tiles show. ``test_exec_user_map_tiles.py`` asks the sandbox
the same with no backend.
"""
from __future__ import annotations

import base64
import json
import math
import os
import time
import urllib.error
import urllib.request
import uuid
from typing import NamedTuple

import pytest

BACKEND_URL = os.environ.get("CURIO_E2E_BACKEND_URL", "").rstrip("/")

#: The exec-user stack, which a run leaves out unless CURIO_LIVE_SANDBOX_URL
#: names its sandbox (utk_curio/backend/tests/places.py).
pytestmark = pytest.mark.exec_user_stack


@pytest.fixture(autouse=True)
def _the_stacks_backend():
    """Every test here calls the stack's backend: one that runs without
    ``CURIO_E2E_BACKEND_URL`` fails, naming it."""
    if not BACKEND_URL:
        pytest.fail("CURIO_E2E_BACKEND_URL is unset: these tests call the exec-user stack's backend",
                    pytrace=False)


CODE = "curio.builtin/python-computation"
VIEW = "curio.builtin/vis-simple"
RUN_TOKEN_HEADER = "X-Curio-Run-Token"

#: The system account of the account whose user id is n is this and n
#: (``isolation/accounts.py``).
FIRST_SYSTEM_ACCOUNT = 2_000_000

SHADES = {"red": (200, 60, 40), "green": (40, 150, 70), "blue": (40, 90, 200)}

#: The code of the dataflow's node: a raster of the shade picked, whose credit,
#: which a link to its map tiles gives, names the system account it runs as.
WRITES_A_RASTER = f"""import os

import numpy as np
import rasterio
from rasterio.transform import from_origin

color = {SHADES}[[!! shade !!]]
path = curio_output_file("one-color.tif")
with rasterio.open(path, "w", driver="GTiff", width=256, height=256, count=3, dtype="uint8",
                   crs="EPSG:3857", transform=from_origin(-9754000, 5147000, 10, 10)) as raster:
    raster.write(np.stack([np.full((256, 256), value, "uint8") for value in color]))
    raster.update_tags(TIFFTAG_COPYRIGHT="Written as " + str(os.getuid()))
return rasterio.open(path)"""

#: The gray of a layer's raster.
GRAY = (90, 90, 90)

#: The code of a node that leaves a gray raster in its account's work folder,
#: which no other account may pass through, and prints its path.
LEAVES_A_RASTER = """import os

import numpy as np
import rasterio
from rasterio.transform import from_origin

cells = os.path.abspath("NAME.tif")
with rasterio.open(cells, "w", driver="GTiff", width=256, height=256, count=1, dtype="uint8",
                   crs="EPSG:3857", transform=from_origin(-9754000, 5147000, 10, 10)) as raster:
    raster.write(np.full((1, 256, 256), 90, "uint8"))
print("LEFT " + cells)
"""

#: The end of a node's code that returns a layer over the raster at ``cells``.
RETURNS_A_LAYER = """import rasterio

layer = curio_output_file("layer.vrt")
with open(layer, "w") as handle:
    handle.write(
        '<VRTDataset rasterXSize="256" rasterYSize="256"><SRS>EPSG:3857</SRS>'
        "<GeoTransform>-9754000, 10, 0, 5147000, 0, -10</GeoTransform>"
        '<VRTRasterBand dataType="Byte" band="1"><SimpleSource>'
        '<SourceFilename relativeToVRT="0">' + cells + "</SourceFilename><SourceBand>1</SourceBand>"
        "</SimpleSource></VRTRasterBand></VRTDataset>"
    )
return rasterio.open(layer)"""

#: The code of a node that prints the format of each of some pictures, and the
#: red, green, blue and alpha of one of its pixels.
READS_PIXELS = """import base64
import io
import json

from PIL import Image

seen = []
for column, row, picture in json.loads('PICTURES'):
    with Image.open(io.BytesIO(base64.b64decode(picture))) as tile:
        seen.append([tile.format, *tile.convert("RGBA").getpixel((column, row))])
print("SEEN " + json.dumps(seen))
return len(seen)"""


def _call(method: str, path: str, body=None, headers=None):
    """``(status, content type, body bytes)`` of one request to the stack's
    backend."""
    request = urllib.request.Request(
        BACKEND_URL + path, method=method, data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            return response.status, response.headers.get_content_type(), response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.headers.get_content_type(), error.read()


def _json(method: str, path: str, body=None, headers=None, *, expect: int = 200):
    status, _type, raw = _call(method, path, body, headers)
    assert status == expect, f"{method} {path} answered {status}: {raw[:500]!r}"
    return json.loads(raw)


def _answer(method: str, path: str, body=None, headers=None):
    """What :func:`_call` answers for a link or a tile: a 503 says to ask again
    in a moment, and is asked again for two minutes."""
    end = time.monotonic() + 120
    answer = _call(method, path, body, headers)
    while answer[0] == 503 and time.monotonic() < end:
        time.sleep(0.5)
        answer = _call(method, path, body, headers)
    return answer


# -- accounts, their dataflow and what its node writes ----------------------------

class Account(NamedTuple):
    """An account of the stack: its username, the system account its runs and
    its reads are made as, and the header its requests carry."""

    username: str
    uid: int
    headers: dict


def _sign_up(who: str) -> Account:
    name = f"map_tiles_{who}_{uuid.uuid4().hex[:10]}"
    body = _json("POST", "/api/auth/signup", {
        "name": name, "username": name, "password": f"Curio-live-{uuid.uuid4().hex}",
        "email": f"{name}@ci.invalid",
    }, expect=201)
    return Account(name, FIRST_SYSTEM_ACCOUNT + body["user"]["id"], {"Authorization": f"Bearer {body['token']}"})


def _shared_dataflow(owner: Account, editor: Account) -> str:
    """A dataflow of *owner*, which *editor* is invited to: its raster node,
    pinned with its Shade, feeds a pinned Simple View. Its id."""
    def node(node_id: str, node_type: str, x: int, content: str, widgets: list) -> dict:
        return {
            "id": node_id, "type": node_type, "x": x, "y": 0, "in": "DEFAULT", "out": "DEFAULT",
            "goal": "", "content": content, "dashboardPinned": True,
            "metadata": {"keywords": [], "widgets": widgets},
        }

    shade = {
        "name": "shade", "type": "choice", "label": "Shade", "default": "red",
        "options": {"choices": list(SHADES), "display": "radio"},
    }
    name = "Map tiles as each account"
    dataflow = _json("POST", "/api/projects", {"name": name, "spec": {"dataflow": {
        "name": name, "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [node("raster", CODE, 0, WRITES_A_RASTER, [shade]), node("view", VIEW, 700, "", [])],
        "edges": [{"id": "reactflow__edge-rasterout-viewin", "source": "raster", "target": "view"}],
    }}}, owner.headers, expect=201)["id"]
    _json("POST", f"/api/projects/{dataflow}/editors", {"username": editor.username}, owner.headers, expect=201)
    return dataflow


def _reply(account: Account, dataflow: str, node_id: str, code: str) -> dict:
    """The reply to a Play of *code* as the node *node_id*, as the canvas of
    *account* sends it: every line indented as a function's body."""
    reply = _json("POST", "/processPythonCode", {
        "code": "".join(f"    {line}\n" for line in code.split("\n")), "nodeType": CODE,
        "nodeId": node_id, "dataflowId": dataflow, "input": None,
    }, account.headers)
    assert (reply.get("output") or {}).get("path"), f"the play of {node_id} made nothing: {str(reply)[:1500]}"
    return reply


def _play(account: Account, dataflow: str, code: str) -> str:
    """The raster that a Play of the dataflow's raster node by *account* made:
    the name it is stored by."""
    return _reply(account, dataflow, "raster", code)["output"]["path"]


def _in_shade(shade: str) -> str:
    """The raster node's code as a canvas plays it with *shade* picked."""
    return WRITES_A_RASTER.replace("[!! shade !!]", json.dumps(shade))


def _save(owner: Account, dataflow: str, output: str) -> None:
    """Save *output* as the raster node's, as the owner's canvas does: whoever
    opens the dataflow or its dashboard reads it from then on."""
    _json("POST", f"/api/projects/{dataflow}/outputs", {
        "outputs": [{"node_id": "raster", "filename": output, "data_type": "raster"}],
    }, owner.headers)


def _viewers_run(dataflow: str, shade: str) -> tuple:
    """A viewer with no account picks *shade* on the dashboard: the raster that
    the run's step wrote, and the header the run is followed with."""
    runs = f"/api/projects/{dataflow}/dashboard/runs"
    started = _json("POST", runs, {"values": {"raster": {"shade": shade}}}, expect=202)
    follows = {RUN_TOKEN_HEADER: started["token"]}
    status, _type, stream = _call("GET", f"{runs}/{started['runId']}/stream", headers=follows)
    assert status == 200, stream[:500]
    events = []
    for block in stream.decode("utf-8").strip().split("\n\n"):
        kind = block.split("\n", 1)[0].removeprefix("event: ")
        events.append((kind, json.loads(block.split("data: ", 1)[1])))
    finished = [told for kind, told in events if kind == "step_finished" and told.get("nodeId") == "raster"]
    assert finished and (finished[0].get("output") or {}).get("path"), f"the viewer's run made nothing: {events}"
    return finished[0]["output"]["path"], follows


# -- links and what their tiles show ----------------------------------------------

def _linked(page: str, output: str, headers=None) -> tuple:
    """The status and the answer of *page*, a dataflow's canvas or its
    dashboard, that is asked for a link to *output*."""
    status, _type, raw = _answer("POST", f"/api/projects/{page}/map-tiles", {"fileName": output, "part": None}, headers)
    return status, json.loads(raw)


def _tile(link: dict) -> list:
    """The tile of *link* that holds the middle of what it covers, at the
    deepest zoom, as a map asks for it, with no sign-in: that point's column
    and row in it, and its picture in base64."""
    west, south, east, north = link["bounds"]
    zoom = link["maxZoom"]

    def from_the_top(latitude: float) -> float:
        return (1 - math.asinh(math.tan(math.radians(latitude))) / math.pi) / 2 * 2 ** zoom

    x = ((west + east) / 2 + 180) / 360 * 2 ** zoom
    y = (from_the_top(north) + from_the_top(south)) / 2
    address = link["urlTemplate"]
    for name, number in (("{z}", zoom), ("{x}", int(x)), ("{y}", int(y))):
        address = address.replace(name, str(number))
    status, kind, picture = _answer("GET", address)
    assert (status, kind) == (200, "image/webp"), f"a tile answered {status}, {kind}: {picture[:500]!r}"
    side = link["tileSize"]
    return [int(x % 1 * side), int(y % 1 * side), base64.b64encode(picture).decode("ascii")]


def _printed(reply: dict, mark: str) -> str:
    """What the node whose run answered *reply* printed after *mark*, at the
    start of one line."""
    printed = reply.get("stdout")
    text = "\n".join(printed) if isinstance(printed, list) else str(printed or "")
    lines = [line for line in text.splitlines() if line.startswith(mark)]
    assert len(lines) == 1, f"the node printed no line of {mark!r}: {str(reply)[:1500]}"
    return lines[0].removeprefix(mark)


def _pixels(account: Account, dataflow: str, tiles: list) -> list:
    """The red, green, blue and alpha that each of *tiles* (:func:`_tile`)
    shows, read by a node that *account* plays."""
    reply = _reply(account, dataflow, "reader", READS_PIXELS.replace("PICTURES", json.dumps(tiles)))
    seen = json.loads(_printed(reply, "SEEN "))
    assert [kind for kind, *_pixel in seen] == ["WEBP"] * len(tiles), seen
    return [pixel for _kind, *pixel in seen]


def _near(pixel: list, color: tuple) -> bool:
    """Whether *pixel* is *color* as a WebP keeps it, and solid."""
    return pixel[3] == 255 and max(abs(one - other) for one, other in zip(pixel, color)) <= 6


def test_an_owner_an_editor_and_a_dashboards_viewer_each_draw_what_their_system_accounts_wrote():
    """And another account that opened the dataflow's link. Two accounts are
    two system accounts, and a viewer's run is the owner's: the credit of each
    link says which one wrote its raster."""
    owner, editor, reader = _sign_up("owner"), _sign_up("editor"), _sign_up("reader")
    dataflow = _shared_dataflow(owner, editor)
    dashboard = f"{dataflow}/dashboard"

    owners = _play(owner, dataflow, _in_shade("red"))
    asked = {"the owner, their own": (_linked(dataflow, owners, owner.headers), "red", owner)}
    _save(owner, dataflow, owners)
    editors = _play(editor, dataflow, _in_shade("blue"))
    viewers, follows = _viewers_run(dataflow, "green")
    asked |= {
        "the editor, the owner's": (_linked(dataflow, owners, editor.headers), "red", owner),
        "the editor, their own": (_linked(dataflow, editors, editor.headers), "blue", editor),
        "the owner, the editor's": (_linked(dataflow, editors, owner.headers), "blue", editor),
        "another account, the owner's": (_linked(dataflow, owners, reader.headers), "red", owner),
        "another account, the editor's": (_linked(dataflow, editors, reader.headers), "blue", editor),
        "a viewer, the owner's": (_linked(dashboard, owners), "red", owner),
        "a viewer, the editor's": (_linked(dashboard, editors), "blue", editor),
        "a viewer, their run's": (_linked(dashboard, viewers, follows), "green", owner),
    }

    for who, ((status, link), _shade, wrote) in asked.items():
        assert (status, link.get("attribution")) == (200, f"Written as {wrote.uid}"), (who, link)
    pixels = _pixels(owner, dataflow, [_tile(link) for (_status, link), _shade, _wrote in asked.values()])
    for (who, (_answered, shade, _wrote)), pixel in zip(asked.items(), pixels):
        assert _near(pixel, SHADES[shade]), f"{who}, in {shade}, is drawn as {pixel}"


@pytest.mark.parametrize("order", [("owner", "editor"), ("editor", "owner")], ids=["owner-first", "editor-first"])
def test_a_layer_over_a_file_of_the_owners_alone_is_drawn_for_everyone_but_one_an_editor_made_for_nobody(order):
    """A result is read as the account whose run made it, whoever asks: the
    two, each of them twice, an account that opened the dataflow's link and a
    viewer of the dashboard, a card of which shows the layer. The owner's
    layer opens the owner's file for them all. One the editor made over that
    file opens it for none of them, after the owner's was drawn for each."""
    accounts = {who: _sign_up(who) for who in (*order, "reader")}
    owner, editor = accounts["owner"], accounts["editor"]
    dataflow = _shared_dataflow(owner, editor)
    name = f"private-{uuid.uuid4().hex}"
    made = _reply(owner, dataflow, "raster", LEAVES_A_RASTER.replace("NAME", name) + RETURNS_A_LAYER)

    def answers(layer: str) -> list:
        """What each of them is answered for a link to *layer*, in turn."""
        return [
            _linked(f"{dataflow}/dashboard", layer) if who == "viewer"
            else _linked(dataflow, layer, accounts[who].headers)
            for who in (*order, *order, "reader", "viewer")
        ]

    drawn = answers(made["output"]["path"])
    assert [status for status, _link in drawn] == [200] * 6, drawn
    pixels = _pixels(owner, dataflow, [_tile(link) for _status, link in drawn])
    assert all(_near(pixel, GRAY) for pixel in pixels), pixels

    cells = _printed(made, "LEFT ")
    editors = _play(editor, dataflow, f"cells = {cells!r}\n" + RETURNS_A_LAYER)
    assert answers(editors) == [(422, {
        "error": "unreadable", "message": f"it reads {name}.tif, which cannot be opened for this account",
    })] * 6

"""Links to map tiles, and the tiles behind them, asked for over HTTP as a map
asks for them, with no map drawn (``backend/app/projects/map_tiles.py``).

A page asks for a link to a raster a node made. Its map then asks for each
tile by the link's address alone, with no sign-in and no header. Those who may
draw a dataflow's raster each get a link and a tile here, and each tile is a
WebP in the color its raster was written in: the owner, an editor they
invited, a visitor of the dashboard who is not signed in, and a hosted guest
on their own copy of an example. Those who may not are refused: a stranger who
names an output nobody saved, someone who opens a dataflow and names files
only its owner and editors read, a guest who names another guest's output, and
whoever uses a link on the path of another dataflow. Every answer, a refusal
too, comes with one ``Access-Control-Allow-Origin`` (:func:`_ask`).

e2e-desktop's stack runs 2 backend processes (``CURIO_E2E_BACKEND_PROCESSES``)
behind a router, which sends a request to the process that owns the dataflow
it names. A dataflow's id says which process that is (``shard_of``), and a
process asked to run the dashboard of a dataflow it does not own says which
one it is (:func:`_answered_by`).

The tiles of a process that fails, and what each process logs, are
``test_projects/test_map_tiles_logs.py``'s and
``test_scripts/test_backend_router_nginx.py``'s.
"""

from __future__ import annotations

import io
import json
import math
import re
import time
import uuid
from dataclasses import dataclass
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from utk_curio.common.backend_processes import ROUTE_HEADER, shard_of

from .test_guests_and_an_editor_on_one_example_e2e import (
    _example,
    _guests_off_the_examples_process,
    _processes,
)
from .utils import api_json, named_dataflow, stub_db_user

pytestmark = pytest.mark.accounts

NAME = "Map tile links"
CODE, VIEW = "curio.builtin/python-computation", "curio.builtin/vis-simple"
#: The node that returns a raster, the view that reads it, and the node that
#: takes the raster's file away.
MAKES, SHOWS, REMOVES = "map-tile-links-raster", "map-tile-links-view", "map-tile-links-removal"
#: The colors of the rasters here, each raster of one color: far enough apart
#: that no tile of one passes for a tile of another.
BRICK, LEAF, WATER = (200, 60, 40), (40, 150, 70), (40, 90, 200)
#: How far a channel of a tile may be from its raster's: a WebP keeps colors
#: nearly, not exactly.
NEAR = 6

#: How long an answer, or a job, may take.
PATIENCE_S = 120.0

#: The example storage's orthophotos, which an account adds from the Discovery
#: Catalog: a narrowed add is a collection of the account's own, where the
#: shipped collection of the same files is in every account's Data Catalog.
ORTHOPHOTOS = "source.curio.example-storage@1/resources/orthos"
ONE_YEAR = {"year": ["2024"]}
#: The cell in the middle of the first of that year's two files, which are
#: side by side and of one size, by its place in the two of them, and its
#: color (``scripts/build_example_storage.py``'s ``write_orthos``). The cells
#: beside it differ from it by 7, so a tile's pixel is near it by a few cells.
MIDDLE_OF_THE_FIRST, ITS_COLOR, A_FEW_CELLS = (0.25, 0.5), (112, 142, 128), 24


# ---------------------------------------------------------------------------
# Asking the backend
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Answer:
    """What the backend answered: its status, its headers and its body."""

    status: int
    headers: Message
    body: bytes

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def said(self) -> dict:
        return json.loads(self.body)


def _ask(url: str, *, token: str | None = None, names: str | None = None, sent: dict | None = None) -> Answer:
    """What the backend answers a ``GET`` of *url*, or a ``POST`` of *sent* as
    JSON: with the sign-in *token* and the dataflow *names* in the header the
    router reads, when given, and neither when not, as a map asks for a tile.
    A 503 says to ask again in a moment, and is asked again until
    :data:`PATIENCE_S` is over. Whatever the answer, it comes with one
    ``Access-Control-Allow-Origin``: a browser hands a page of another origin
    no answer that has none, nor one that has two."""
    headers = {"Content-Type": "application/json"} if sent is not None else {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if names is not None:
        headers[ROUTE_HEADER] = names
    asked = Request(url, data=json.dumps(sent).encode("utf-8") if sent is not None else None, headers=headers)
    deadline = time.monotonic() + PATIENCE_S
    while True:
        try:
            with urlopen(asked, timeout=PATIENCE_S) as response:
                answer = Answer(response.status, response.headers, response.read())
        except HTTPError as refused:
            with refused:
                answer = Answer(refused.code, refused.headers, refused.read())
        origins = answer.headers.get_all("Access-Control-Allow-Origin")
        assert origins == ["*"], f"{urlsplit(url).path} answered {answer.status} with the origins {origins}"
        if answer.status != 503 or time.monotonic() >= deadline:
            return answer
        time.sleep(0.5)


def _canvas(dataflow: str) -> str:
    """Where the canvas of *dataflow* asks for a link."""
    return f"/api/projects/{dataflow}/map-tiles"


def _dashboard(dataflow: str) -> str:
    """Where the dashboard of *dataflow* asks for a link, signed in or not."""
    return f"/api/projects/{dataflow}/dashboard/map-tiles"


def _asked_for(backend: str, route: str, output: dict, **asking) -> Answer:
    """What *route* answers a page that asks it for a link to *output*."""
    return _ask(backend + route, sent={"fileName": output["path"], "part": None}, **asking)


def _link(backend: str, route: str, output: dict, **asking) -> dict:
    """The link to *output* that *route* gives a page that asks for one."""
    answer = _asked_for(backend, route, output, **asking)
    assert answer.status == 200, f"{route} answered {answer.status}: {answer.text()[:500]}"
    return answer.said()


def _tile(link: dict, across: float = 0.5, down: float = 0.5) -> tuple[str, int, int]:
    """The tile of the deepest zoom of *link* that holds the point *across*
    and *down* of the way over what the link covers: its address, as a map
    fills the link's template in, and that point's column and row in it."""
    west, south, east, north = link["bounds"]
    zoom, side = link["maxZoom"], link["tileSize"]

    def from_the_left(longitude: float) -> float:
        return (longitude + 180) / 360 * 2 ** zoom

    def from_the_top(latitude: float) -> float:
        return (1 - math.asinh(math.tan(math.radians(latitude))) / math.pi) / 2 * 2 ** zoom

    x = from_the_left(west) + (from_the_left(east) - from_the_left(west)) * across
    y = from_the_top(north) + (from_the_top(south) - from_the_top(north)) * down
    address = link["urlTemplate"]
    for name, number in (("{z}", zoom), ("{x}", int(x)), ("{y}", int(y))):
        address = address.replace(name, str(number))
    return address, int(x % 1 * side), int(y % 1 * side)


def _draws(backend: str, link: dict, color: tuple, *, at: tuple = (0.5, 0.5), near: int = NEAR,
           names: str | None = None) -> None:
    """The tile of *link* at the point *at* of what it covers, by default its
    middle, is a WebP that has *color* there, *near* it in each channel. A map
    asks for it with no sign-in, and names no dataflow in a header; a test
    that sends it to another process does (*names*)."""
    address, column, row = _tile(link, *at)
    answer = _ask(backend + address, names=names)
    kind = answer.headers.get_content_type()
    assert (answer.status, kind) == (200, "image/webp"), f"a tile answered {answer.status}, {kind}: {answer.text()[:500]}"
    with Image.open(io.BytesIO(answer.body)) as picture:
        assert (picture.format, picture.size) == ("WEBP", (link["tileSize"], link["tileSize"]))
        *drawn, alpha = picture.convert("RGBA").getpixel((column, row))
    assert alpha == 255 and max(abs(one - other) for one, other in zip(drawn, color)) <= near, (
        f"the tile's pixel is {drawn} with alpha {alpha}, not {color} within {near}")


def _refused(answer: Answer, status: int, code: str) -> None:
    """*answer* refuses with *status* and *code*, and says why."""
    said = answer.said() if answer.headers.get_content_type() == "application/json" else {}
    assert (answer.status, said.get("error")) == (status, code), f"answered {answer.status}: {answer.text()[:500]}"
    assert said.get("message"), said


# ---------------------------------------------------------------------------
# Accounts, dataflows and what their nodes make
# ---------------------------------------------------------------------------

def _account(backend: str, who: str) -> tuple[str, str]:
    """A new account of the test's own: its username and its sign-in."""
    username = f"map_tile_links_{who}_{uuid.uuid4().hex[:8]}"
    return username, stub_db_user(backend, username=username, name=f"Map tile links, {who}")["token"]


def _spec(*, pinned: bool = True) -> dict:
    """A dataflow whose Python node, MAKES, feeds a view, which its dashboard
    shows when *pinned*. A play sends its node's code, so none is held here."""
    def node(node_id: str, node_type: str, x: int, **more) -> dict:
        return {
            "id": node_id, "type": node_type, "x": x, "y": 0, "in": "DEFAULT", "out": "DEFAULT",
            "goal": "", "metadata": {"keywords": []}, "content": "", **more,
        }

    return {
        "dataflow": {
            "name": NAME, "task": "", "description": "", "packages": [], "datasets": [],
            "nodes": [node(MAKES, CODE, 0), node(SHOWS, VIEW, 700, dashboardPinned=pinned)],
            "edges": [{"id": f"reactflow__edge-{MAKES}out-{SHOWS}in", "source": MAKES, "target": SHOWS}],
        },
    }


def _dataflow(backend: str, token: str, *, pinned: bool = True) -> str:
    """A new dataflow of the one signed in as *token*: its id."""
    return api_json(f"{backend}/api/projects", token, method="POST",
                    payload={"name": NAME, "spec": _spec(pinned=pinned)})["id"]


def _two_dataflows(backend: str, token: str) -> tuple[str, str]:
    """Two new dataflows of the one signed in as *token*, each of a backend
    process of its own on a stack that runs several."""
    processes = _processes()
    first = _dataflow(backend, token)
    for _ in range(32):
        second = _dataflow(backend, token)
        if processes == 1 or shard_of(second, processes) != shard_of(first, processes):
            return first, second
    raise AssertionError(f"33 new dataflows are all of process {shard_of(first, processes)} of {processes}")


def _writes(color: tuple) -> str:
    """The code of a node that writes a GeoTIFF of 256 by 256 cells of 10 m,
    each of *color*, and returns it."""
    return f"""import numpy as np
import rasterio
from rasterio.transform import from_origin

path = curio_output_file("one-color.tif")
with rasterio.open(path, "w", driver="GTiff", width=256, height=256, count=3, dtype="uint8",
                   crs="EPSG:3857", transform=from_origin(-9754000, 5147000, 10, 10)) as made:
    made.write(np.full((256, 256, 3), {color}, dtype="uint8").transpose(2, 0, 1))
return rasterio.open(path)"""


def _play(backend: str, token: str, dataflow: str, code: str, *, node: str = MAKES, reads: dict | None = None,
          names: str | None = None) -> dict:
    """The output that a play of *code* as *node* of *dataflow* made, given
    *reads*, as the canvas of the one signed in as *token* plays it: the name
    it is stored by and its type. A hosted guest's canvas *names* their own
    copy of the dataflow."""
    reply = api_json(
        f"{backend}/processPythonCode", token, method="POST", timeout=PATIENCE_S, dataflow=names or dataflow,
        payload={
            # Every line indented, as the body of a function: how a canvas sends it.
            "code": "".join(f"    {line}\n" for line in code.split("\n")),
            "nodeType": CODE, "nodeId": node, "dataflowId": dataflow, "input": reads,
        },
    )
    output = reply.get("output") or {}
    assert output.get("path"), f"the play of {node} made nothing: {str(reply)[:1500]}"
    return {"path": output["path"], "dataType": output["dataType"]}


def _save(backend: str, token: str, dataflow: str, output: dict) -> None:
    """Save *output* as what MAKES made, as the owner's canvas saves it: from
    then on whoever opens *dataflow* reads it, and its dashboard shows it."""
    api_json(
        f"{backend}/api/projects/{dataflow}/outputs", token, method="POST", timeout=PATIENCE_S,
        payload={"outputs": [{"node_id": MAKES, "filename": output["path"], "data_type": output["dataType"]}]},
    )


def _invite(backend: str, token: str, dataflow: str, username: str) -> None:
    api_json(f"{backend}/api/projects/{dataflow}/editors", token, method="POST", payload={"username": username})


def _answered_by(backend: str, dataflow: str, *, names: str | None = None) -> int:
    """The number of the backend process that answers a request on the path of
    *dataflow*, with no header, as a map asks for a tile, or with one that
    names *names*. A process runs the dashboards of its own dataflows alone:
    any other one refuses (421), naming the process that owns *dataflow* and
    itself. Every card's output is saved, so nothing is run."""
    processes = _processes()
    owner = shard_of(dataflow, processes)
    answer = _ask(f"{backend}/api/projects/{dataflow}/dashboard/runs", sent={"values": {}}, names=names)
    if answer.status == 200:
        return owner
    refusal = re.search(
        rf"Dataflow {dataflow} belongs to backend process {owner}, and this is process (\d+) of {processes}\b",
        answer.text(),
    )
    assert answer.status == 421 and refusal, f"a dashboard's run answered {answer.status}: {answer.text()[:500]}"
    return int(refusal[1])


# ---------------------------------------------------------------------------
# Who draws a dataflow's raster
# ---------------------------------------------------------------------------

def test_an_owner_an_editor_and_a_dashboards_visitor_each_draw_a_dataflows_raster(current_server):
    """The owner draws what their play made, before anything is saved. Once it
    is saved, an editor they invited draws it on their canvas, and a visitor
    who is not signed in on the dashboard. The editor draws what a play of
    their own made too. So it is for a dataflow of each backend process."""
    backend = current_server
    _name, owner = _account(backend, "owner")
    editors_name, editor = _account(backend, "editor")

    for dataflow, color in zip(_two_dataflows(backend, owner), (BRICK, LEAF)):
        made = _play(backend, owner, dataflow, _writes(color))
        _draws(backend, _link(backend, _canvas(dataflow), made, token=owner), color)

        _save(backend, owner, dataflow, made)
        _invite(backend, owner, dataflow, editors_name)
        _draws(backend, _link(backend, _canvas(dataflow), made, token=editor), color)
        _draws(backend, _link(backend, _dashboard(dataflow), made), color)

        editors_own = _play(backend, editor, dataflow, _writes(WATER))
        _draws(backend, _link(backend, _canvas(dataflow), editors_own, token=editor), WATER)

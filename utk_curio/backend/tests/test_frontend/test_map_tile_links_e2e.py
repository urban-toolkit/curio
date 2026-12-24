"""Links to map tiles, and the tiles behind them, asked for over HTTP as a map
asks for them, with no map drawn (``backend/app/projects/map_tiles.py``).

A page asks for a link to a raster a node made. Its map then asks for each
tile by the link's address alone, with no sign-in and no header. Those who may
draw a dataflow's raster each get a link and a tile here, and each tile is a
WebP in the color its raster was written in: the owner, an editor they
invited, another account that opens the dataflow by its link, a visitor of the
dashboard who is not signed in, and a hosted guest on their own copy of an
example. Those who may not are refused: whoever names what another account's
play left on its own canvas alone, or files of an editor's that the owner has
not added to the dataflow, a guest who names another guest's output, and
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
from urllib.parse import parse_qs, urlencode, urlsplit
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


def _tile(link: dict, across: float = 0.5, down: float = 0.5, *, zoom: int | None = None) -> tuple[str, int, int]:
    """The tile of *zoom*, by default the deepest of *link*, that holds the
    point *across* and *down* of the way over what the link covers: its
    address, as a map fills the link's template in, and that point's column
    and row in it."""
    west, south, east, north = link["bounds"]
    zoom, side = link["maxZoom"] if zoom is None else zoom, link["tileSize"]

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


def _draws(backend: str, link: dict, color: tuple, *, at: tuple = (0.5, 0.5), zoom: int | None = None,
           near: int = NEAR, names: str | None = None) -> None:
    """The tile of *link* at the point *at* of what it covers, by default its
    middle, and at *zoom*, by default the deepest, is a WebP that has *color*
    there, *near* it in each channel. A map asks for it with no sign-in, and
    names no dataflow in a header; a test that sends it to another process
    does (*names*)."""
    address, column, row = _tile(link, *at, zoom=zoom)
    answer = _ask(backend + address, names=names)
    kind = answer.headers.get_content_type()
    assert (answer.status, kind) == (200, "image/webp"), (
        f"a tile answered {answer.status}, {kind}: {answer.text()[:500]}")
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
          names: str | None = None, timeout: float = PATIENCE_S) -> dict:
    """The output that a play of *code* as *node* of *dataflow* made, given
    *reads*, as the canvas of the one signed in as *token* plays it: the name
    it is stored by and its type. A hosted guest's canvas *names* their own
    copy of the dataflow."""
    reply = api_json(
        f"{backend}/processPythonCode", token, method="POST", timeout=timeout, dataflow=names or dataflow,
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


def _pin(backend: str, token: str, dataflow: str) -> None:
    """Pin SHOWS to the dashboard of *dataflow*, whose owner is signed in as
    *token*: from then on whoever opens the dashboard sees what MAKES made."""
    spec = api_json(f"{backend}/api/projects/{dataflow}", token)["spec"]
    for node in spec["dataflow"]["nodes"]:
        node["dashboardPinned"] = node["id"] == SHOWS
    api_json(f"{backend}/api/projects/{dataflow}", token, method="PUT", payload={"spec": spec})


def _answered_by(backend: str, dataflow: str, *, names: str | None = None) -> int:
    """The number of the backend process that answers a request on the path of
    *dataflow*, with no header, as a map asks for a tile, or with one that
    names *names*. A process runs the dashboards of its own dataflows alone:
    any other one refuses (421), naming the process that owns *dataflow* and
    itself. The one that owns it refuses a request that names another dataflow
    too, as one of a page opened under another sign-in (409). Every card's
    output is saved, so nothing is run."""
    processes = _processes()
    owner = shard_of(dataflow, processes)
    answer = _ask(f"{backend}/api/projects/{dataflow}/dashboard/runs", sent={"values": {}}, names=names)
    named_another = names not in (None, dataflow) and answer.status == 409
    if answer.status == 200 or (named_another and answer.said().get("code") == "opened-as-another"):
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
    """What a play of the owner made draws before anything is saved: for the
    owner and an editor they invited, each on their canvas, and for a visitor
    who is not signed in, on the dashboard. It draws for them once it is saved
    too, and so does what a play of the editor made. So it is for a dataflow
    of each backend process."""
    backend = current_server
    _name, owner = _account(backend, "owner")
    editors_name, editor = _account(backend, "editor")

    for dataflow, color in zip(_two_dataflows(backend, owner), (BRICK, LEAF)):
        everyone = ((_canvas(dataflow), owner), (_canvas(dataflow), editor), (_dashboard(dataflow), None))
        _invite(backend, owner, dataflow, editors_name)
        made = _play(backend, owner, dataflow, _writes(color))
        for route, token in everyone:
            _draws(backend, _link(backend, route, made, token=token), color)
        _save(backend, owner, dataflow, made)
        for route, token in everyone:
            _draws(backend, _link(backend, route, made, token=token), color)

        editors = _play(backend, editor, dataflow, _writes(WATER))
        for route, token in everyone:
            _draws(backend, _link(backend, route, editors, token=token), WATER)


def test_a_hosted_guest_draws_their_own_copys_raster_and_no_other_guest_gets_a_link_to_it(current_server):
    """Two hosted guests each play a node of one example, which makes each a
    copy of their own. A page of theirs names the example in its path and the
    copy in its header, and its link is on the path of the copy, which here
    belongs to another backend process than the example's: each guest draws
    what their own play made.

    The second guest names the first one's output, as their own canvas would,
    with the first one's copy in the header, on the path of that copy, and on
    the example's dashboard, and each time is told it is not there. The first
    one's link opens nothing on the path of the second one's copy."""
    backend = current_server
    example = _example(backend, True, _spec())
    guests = _guests_off_the_examples_process(backend, example, _processes(), 2)
    copies = [named_dataflow(backend, guest, example) for guest in guests]
    assert len({example, *copies}) == 3, f"the copies of {example}: {copies}"

    made, links = [], []
    for guest, copy, color in zip(guests, copies, (BRICK, LEAF)):
        made.append(_play(backend, guest, example, _writes(color), names=copy))
        links.append(_link(backend, _canvas(example), made[-1], token=guest, names=copy))
        path = urlsplit(links[-1]["urlTemplate"]).path
        assert path.startswith(f"/api/projects/{copy}/map-tiles/"), f"{path} is not of the copy {copy}"
        _draws(backend, links[-1], color)

    firsts, seconds = copies
    for route, names in (
        (_canvas(example), seconds), (_canvas(example), firsts), (_canvas(firsts), firsts),
        (_dashboard(example), seconds),
    ):
        _refused(_asked_for(backend, route, made[0], token=guests[1], names=names), 404, "not-found")
    _refused(_ask(backend + _tile(links[0])[0].replace(firsts, seconds)), 403, "link-refused")


# ---------------------------------------------------------------------------
# Who does not
# ---------------------------------------------------------------------------

def test_a_stranger_draws_what_the_owners_play_made_and_nobody_else_what_theirs_did(current_server):
    """An account the owner did not invite opens the dataflow by its link. It
    draws what the owner's play made, before that is saved and after. What a
    play of its own made is on its canvas alone: it is not there for the
    owner, nor for another account. The dashboard, no card of which reads the
    node, gives nobody a link to either, saved or not."""
    backend = current_server
    _name, owner = _account(backend, "owner")
    _name, stranger = _account(backend, "stranger")
    _name, another = _account(backend, "another")
    dataflow = _dataflow(backend, owner, pinned=False)
    made = _play(backend, owner, dataflow, _writes(BRICK))
    strangers = _play(backend, stranger, dataflow, _writes(LEAF))

    def as_it_should_be() -> None:
        for token in (owner, stranger, another):
            _draws(backend, _link(backend, _canvas(dataflow), made, token=token), BRICK)
        _draws(backend, _link(backend, _canvas(dataflow), strangers, token=stranger), LEAF)
        for token in (owner, another):
            _refused(_asked_for(backend, _canvas(dataflow), strangers, token=token), 404, "not-found")
        for output in (made, strangers):
            _refused(_asked_for(backend, _dashboard(dataflow), output), 404, "not-found")

    as_it_should_be()
    _save(backend, owner, dataflow, made)
    as_it_should_be()


def test_a_link_opens_on_the_path_of_its_own_dataflow_alone_whichever_process_answers(current_server):
    """A request that names a dataflow in its path alone, as a map's does,
    goes to the backend process that owns it, and one whose header names the
    other dataflow here goes to the other process. Both processes draw a tile
    of each link, since one key signs the links of all. On the path of the
    other dataflow each refuses the same tile."""
    backend, processes = current_server, _processes()
    _name, owner = _account(backend, "owner")
    first, second = _two_dataflows(backend, owner)
    links = {}
    for dataflow, color in ((first, BRICK), (second, LEAF)):
        made = _play(backend, owner, dataflow, _writes(color))
        _save(backend, owner, dataflow, made)
        links[dataflow] = _link(backend, _canvas(dataflow), made, token=owner), color

    for dataflow, other in ((first, second), (second, first)):
        assert _answered_by(backend, dataflow) == shard_of(dataflow, processes)
        assert _answered_by(backend, dataflow, names=other) == shard_of(other, processes)
        link, color = links[dataflow]
        _draws(backend, link, color)
        _draws(backend, link, color, names=other)

        on_the_others_path = backend + _tile(link)[0].replace(dataflow, other)
        _refused(_ask(on_the_others_path), 403, "link-refused")
        _refused(_ask(on_the_others_path, names=dataflow), 403, "link-refused")


def _own_collection(backend: str, token: str) -> str:
    """The id of a raster collection that the one signed in as *token* adds
    from the Discovery Catalog, and that no other account has."""
    job = api_json(f"{backend}/api/discovery/sources/{ORTHOPHOTOS}/acquire", token, method="POST",
                   payload={"filters": ONE_YEAR})["jobId"]
    deadline = time.monotonic() + PATIENCE_S
    while True:
        said = api_json(f"{backend}/api/discovery/jobs/{job}", token)
        if said["status"] == "completed":
            return said["dataset"]["id"]
        assert said["status"] not in ("failed", "refused", "cancelled"), f"the add ended: {said}"
        assert time.monotonic() < deadline, f"the add is not done after {PATIENCE_S:g} s: {said}"
        time.sleep(0.2)


def _reads_the_rows(backend: str, dataflow: str, table: dict, token: str) -> None:
    """The canvas of *dataflow* gives the one signed in as *token* the first
    rows of *table*."""
    rows = _ask(f"{backend}/api/projects/{dataflow}/outputs/get-preview?{urlencode({'fileName': table['path']})}",
                token=token)
    assert rows.status == 200, f"the table's rows answered {rows.status}: {rows.text()[:500]}"


def _draws_the_first(backend: str, route: str, table: dict, token: str | None) -> None:
    """*route* gives the one signed in as *token*, or nobody signed in, a link
    to the files of the collection *table* names, and its tile draws the first."""
    _draws(backend, _link(backend, route, table, token=token), ITS_COLOR, at=MIDDLE_OF_THE_FIRST, near=A_FEW_CELLS)


def test_whoever_opens_a_dataflow_draws_the_files_of_a_collection_its_owner_added(current_server):
    """A node returns the table of a raster collection of the owner's own,
    which the dataflow lists. The owner, an editor they invited and another
    account that opens the dataflow each draw its files, before the table is
    saved and after. A visitor of the dashboard is told no card reads it, and
    draws its files once the owner pins the view that does."""
    backend = current_server
    _name, owner = _account(backend, "owner")
    editors_name, editor = _account(backend, "editor")
    _name, reader = _account(backend, "reader")
    dataflow = _dataflow(backend, owner, pinned=False)
    collection = _own_collection(backend, owner)
    api_json(f"{backend}/api/dataflows/{dataflow}/datasets/install", owner, method="POST",
             payload={"datasetId": collection})
    _invite(backend, owner, dataflow, editors_name)
    table = _play(backend, owner, dataflow, f'return curio_load_collection("{collection}")')

    for token in (owner, editor, reader):
        _draws_the_first(backend, _canvas(dataflow), table, token)
    _save(backend, owner, dataflow, table)
    for token in (owner, editor, reader):
        _draws_the_first(backend, _canvas(dataflow), table, token)

    _reads_the_rows(backend, dataflow, table, reader)
    _refused(_asked_for(backend, _dashboard(dataflow), table), 404, "not-found")
    _pin(backend, owner, dataflow)
    _draws_the_first(backend, _dashboard(dataflow), table, None)


def test_nobody_but_an_editor_draws_the_files_of_their_collection_until_the_owner_adds_it(current_server):
    """An editor's play returns the table of a raster collection of the
    editor's own, which the dataflow does not list. The owner and another
    account that opens the dataflow read the table, and are refused its files,
    as a visitor of the dashboard is, one of whose cards reads it. Once the
    owner adds the collection the editor asks for, all of them draw its
    files."""
    backend = current_server
    _name, owner = _account(backend, "owner")
    editors_name, editor = _account(backend, "editor")
    _name, reader = _account(backend, "reader")
    dataflow = _dataflow(backend, owner)
    collection = _own_collection(backend, editor)
    _invite(backend, owner, dataflow, editors_name)
    table = _play(backend, editor, dataflow, f'return curio_load_collection("{collection}")')

    _draws_the_first(backend, _canvas(dataflow), table, editor)
    everyone_else = ((_canvas(dataflow), owner), (_canvas(dataflow), reader), (_dashboard(dataflow), None))
    for token in (owner, reader):
        _reads_the_rows(backend, dataflow, table, token)
    for route, token in everyone_else:
        _refused(_asked_for(backend, route, table, token=token), 403, "collection-not-readable")

    requests = f"{backend}/api/dataflows/{dataflow}/datasets/requests"
    asked = api_json(requests, editor, method="POST", payload={"datasetId": collection, "add": True})["request"]
    api_json(f"{requests}/{asked['proposalId']}/apply", owner, method="POST", payload={}, timeout=PATIENCE_S)
    for route, token in everyone_else:
        _draws_the_first(backend, route, table, token)


# ---------------------------------------------------------------------------
# What the monitor lists
# ---------------------------------------------------------------------------

def _listed_without_its_token(backend: str, status: int, address: str) -> None:
    """A page reports to the monitor that the tile at *address* answered
    *status*, as it reports an error it leaves uncaught, and the monitor lists
    the report, with the tile's path. No answer of the monitor's errors holds
    a part of the token of *address*, once every backend process sent its
    part. A report past the monitor's budget gets the same answer as one it
    keeps, so a report it does not list is sent again."""
    words = f"Map tile {uuid.uuid4().hex} answered {status}"
    url = backend + address
    report = {"message": f"{words}: {url}", "stack": f"Error: {words}\n    at draw ({url}:1:1)", "url": url}
    token = parse_qs(urlsplit(address).query)["t"][0]
    parts = [part for part in token.split(".") if part]
    assert len(parts) == 3, "a token is what it says, when it was signed, and its signature"

    deadline = time.monotonic() + PATIENCE_S
    while True:
        assert _ask(f"{backend}/api/monitor/errors/client", sent=report).status == 204
        answer = _ask(f"{backend}/api/monitor/errors")
        assert answer.status == 200, answer.text()[:500]
        listed = answer.text()
        assert not any(part in listed for part in parts), f"the monitor's errors hold a token, after a {status}"
        said = answer.said()
        ours = [entry for entry in said["errors"] if words in entry["summary"]]
        if ours and not (said.get("backendProcesses") or {}).get("missing"):
            break
        assert time.monotonic() < deadline, (
            f"after {PATIENCE_S:g} s the monitor lists {len(ours)} reports of ours, of {said.get('backendProcesses')}")
        time.sleep(2)
    for told in (ours[0]["summary"], ours[0]["detail"], ours[0]["context"]["url"]):
        assert urlsplit(address).path in told, ours[0]


def test_the_monitors_errors_hold_no_token_of_a_tile_that_was_refused_or_is_gone(current_server):
    """Anyone reads the monitor's errors, and whoever holds a link's token
    draws what it opens. A tile is refused on the path of another dataflow,
    a 403, then is gone with its raster's file, a 404, and neither leaves its
    token there, though a page reports each with the tile's address."""
    backend = current_server
    _name, owner = _account(backend, "owner")
    dataflow, other = _two_dataflows(backend, owner)
    made = _play(backend, owner, dataflow, _writes(BRICK))
    link = _link(backend, _canvas(dataflow), made, token=owner)
    _draws(backend, link, BRICK)

    drawn = _tile(link)[0]
    refused = drawn.replace(dataflow, other)
    _refused(_ask(backend + refused), 403, "link-refused")
    _listed_without_its_token(backend, 403, refused)

    # A node of this stack runs in the sandbox's own process, so it can take
    # the stored file of its input away, as a sweep of the store does.
    _play(backend, owner, dataflow, "import os\n\nos.remove(input_0.name)\nreturn 1", node=REMOVES, reads=made)
    _refused(_ask(backend + drawn), 404, "gone")
    _refused(_ask(backend + drawn), 404, "not-found")
    _listed_without_its_token(backend, 404, drawn)

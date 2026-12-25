"""Playwright E2E: a dashboard's visitor sees a Python node's raster that reaches the map behind an Autark node.

An Autark node that only draws passes its input on as it came. One that loads
or computes hands on an output of its own: its tables, and each raster of its
input, by the Python node's output that holds it (``adapters/node/autkHandOn.ts``).
The map after it draws that raster on its owner's canvas, and for whoever opens
the dashboard.

Each map here draws the image of ``test_map_tiles_e2e.py`` under that module's
streets, which lie on the borders between the image's areas. The image comes:

- out of a tuple, behind a node that computes on the streets, as a layer;
- out of a tuple, behind a node that loads a table of its own, as map tiles;
- through a Data Pool, behind a node that computes on its other input, as a
  layer;
- behind two nodes in a row that compute, as a layer, once a visitor picked
  another value of the control that changes it, and the saved one again;
- behind the same two nodes, as map tiles, before such a pick and after it;
- out of a tuple, behind a node that computes, as map tiles, where a hosted
  guest changed the Python node in their own copy of an example;
- out of a tuple, behind a node that computes, as a layer, on the dashboard of
  a saved copy, which has no image until the visitor's page has it made again.

The owner's canvas, or the guest's, draws the map first. Then a browser with no
sign-in, or the guest's, opens the dashboard as the hosted stacks serve it. Its
map must show the same image under the same streets, and its card no error; a
failure says what that card held.

The maps need WebGPU, so these run on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from utk_curio.backend.app.common.signed_links import without_tokens

from .test_agent_view_pictures_e2e import _node
from .test_autark_map_keys_e2e import _DRAWING_JS, _drawing, _feature, _layer, _source, _square
from .test_dashboard_page_e2e import (
    POOL as ROWS_POOL,
    PRODUCER,
    ROWS_PRODUCER_CODE,
    _enter,
    _pick,
    _pool_shows,
    _project,
    _serve_hosted,
    _starts_a_run,
    _Visitor,
    _with_choice,
)
from .test_guests_and_an_editor_on_one_example_e2e import _example
from .test_map_tiles_e2e import (
    AUTARK,
    CREDIT,
    IMAGE,
    IMAGE_CODE,
    LAYER,
    MAP,
    MAP_TITLE,
    PYTHON,
    STREETS_CODE,
    TITLE,
    TileRequests,
    _KEEP_TOASTS_JS,
    _canvas_shows,
    _open,
    _play_the_map,
    _shows_the_areas,
    _shows_the_image,
)
from .utils import (
    allow_guest_login_env,
    api_json,
    assert_autark_map_drawn,
    assert_map_scale,
    named_dataflow,
    require_webgpu,
    run_node_and_wait,
    save_dataflow,
    set_node_code,
    wait_for_changes_kept,
    wait_for_node_run_to_end,
    wait_for_node_settled,
    watch_node_run,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

#: The Autark nodes the image goes through, and the Data Pool.
FIRST, SECOND, POOL = "handed-on-first", "handed-on-second", "handed-on-pool"
STREETS = "Streets"

# ---------------------------------------------------------------------------
# What the nodes hold
# ---------------------------------------------------------------------------

#: The image, for the code after it.
IMAGE_MADE = IMAGE_CODE.replace("return ", "image = ")
#: A tuple of the streets and the image.
BOTH_CODE = STREETS_CODE.replace("return ", "streets = ") + f"\n{IMAGE_MADE}\nreturn streets, image\n"
#: The same tuple, its image mirrored from west to east.
MIRRORED_CODE = BOTH_CODE.replace("cells = ", "areas = areas[:, ::-1]\ncells = ")
#: The same tuple, its image mirrored so when the node's choice says so.
EITHER_WAY_CODE = BOTH_CODE.replace(
    "cells = ", 'areas = areas[:, ::-1] if [!! shown !!] == "mirrored" else areas\ncells = ')

#: A node that loads a block of its own, which the image lies in, and draws the
#: streets of its input on it.
OWN_BLOCK = {
    "data": [_source("block", [_feature(_square(-9754010, 5146510, 660), name="Block")], coordinateFormat="EPSG:3857")],
    "map": {"layerRefs": [{"dataRef": "block"}, {"dataRef": "input_0"}]},
}


def _on_the_layer(column: str) -> dict:
    """A map that draws the image on input_1 as a layer, under the streets on
    input_0, colored by *column*."""
    return {"layerRefs": [
        {"dataRef": "input_1", "title": TITLE, "rgbBands": ["band_1", "band_2", "band_3"]},
        {"dataRef": "input_0", "title": STREETS, "getFnv": column},
    ]}


def _on_map_tiles(column: str) -> dict:
    """A map that draws the image on input_1 as map tiles, under the streets on
    input_0, colored by *column*."""
    return {
        "basemap": {"source": {"urlTemplate": "input_1", "attribution": CREDIT}, "title": TITLE},
        "layerRefs": [{"dataRef": "input_0", "title": STREETS, "getFnv": column}],
    }


def _doubles(column: str, into: str) -> dict:
    """A node that computes twice *column* of the streets on input_0, as *into*."""
    return {"compute": [{
        "dataRef": "input_0", "attributes": {"v": f"properties.{column}"},
        "outputColumnName": into, "wgslFunction": ["return v * 2.0;"],
    }]}


def _autark(node_id: str, x: int, document: dict, **more) -> dict:
    return _node(node_id, AUTARK, x, json.dumps(document, indent=2), **more)


def _map(x: int, view: dict) -> dict:
    """The map's node, pinned to the dashboard."""
    return _autark(MAP, x, {"map": view}, title=MAP_TITLE, width=600, height=480, dashboardPinned=True)


def _wire(source: str, target: str, circle: str = "in") -> dict:
    """The connection from *source* to an input *circle* of *target*."""
    return {"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "target": target,
            "sourceHandle": "out", "targetHandle": circle}


def _dataflow(name: str, nodes: list, wires: list) -> dict:
    """The dataflow *name* of *nodes*, joined by *wires*."""
    return {"name": name, "dataflow": {
        "name": name, "task": "", "description": "", "packages": [], "datasets": [], "nodes": nodes, "edges": wires,
    }}


# ---------------------------------------------------------------------------
# The owner's canvas and the visitor's page
# ---------------------------------------------------------------------------

#: What the card of a map holds: its status, its error, what stands in the
#: map's place and what its node said of the drawing; and of each raster a
#: dashboard's page came with, its place and why it is not there, if it is not.
_CARD_JS = """(id) => {
    const card = document.querySelector('.react-flow__node[data-id="' + id + '"]');
    const marked = card?.querySelector('[data-curio-node-status]');
    const node = window.__curio_reactFlow?.getNodes().find((one) => one.id === id);
    const carried = document.querySelector('script#curio-dashboard-payload');
    return {
        status: marked?.getAttribute('data-curio-node-status') ?? null,
        error: marked?.getAttribute('data-curio-node-error') ?? null,
        notice: card?.querySelector('[data-curio-node-empty]')?.textContent ?? null,
        note: node?.data?.output?.content ?? null,
        rasters: carried && JSON.parse(carried.textContent).rasters?.map(
            ({ filename, part, status, message }) => ({ filename, part, status, message })),
    };
}"""


def _plays(page, app_frontend: "FrontendPage", current_server: str, name: str, nodes: list, wires: list) -> str:
    """Play the map of a new dataflow *name* on its owner's canvas, and the nodes
    before it, and return the dataflow's id."""
    session = _enter(page, app_frontend, current_server, prefix="handed_on", spec=_dataflow(name, nodes, wires))
    require_webgpu(page)
    _play_the_map(page)
    return session["project"]["id"]


def _told(page) -> str:
    """What the card of *page*'s map holds, for a failure to say."""
    try:
        return f"\nThe map's card: {json.dumps(page.evaluate(_CARD_JS, MAP))}"
    except Exception as exc:  # noqa: BLE001 - the story is told with what can be read
        return f"\nThe map's card could not be read: {exc}"


def _canvas_draws(page, shows, whose: str) -> None:
    """The map on the canvas of *whose* passes *shows*. A failure says what its
    card held."""
    try:
        shows()
    except AssertionError as exc:
        raise AssertionError(without_tokens(f"{whose} map: {exc}{_told(page)}")) from None


def _owner_sees(page, shows, feeds: str) -> dict:
    """The owner's map passes *shows*, and the save keeps the output of *feeds*,
    the node before it. Leaves the canvas, and returns what the map's card held."""
    _canvas_draws(page, shows, "the owner's")
    kept = {output["node_id"] for output in save_dataflow(page)["outputs"]}
    assert feeds in kept, f"the save kept the outputs of {sorted(kept)}, not that of {feeds}, which the map draws"
    card = page.evaluate(_CARD_JS, MAP)
    # Off the canvas: it can still save on its way out.
    page.goto("about:blank")
    return card


def _shows_the_layers(page, ends: tuple[int, int], what: str, *, mirrored: bool = False) -> None:
    """The map shows the image as a layer, *mirrored* or not, under the streets,
    colored from the first of *ends* to the second."""
    _drawing(page, MAP, lambda drawn: _layer(drawn, STREETS), what)
    _canvas_shows(page, lambda pixels: _shows_the_areas(pixels[:, ::-1] if mirrored else pixels, streets=True), what)
    assert_autark_map_drawn(page, MAP, attach_as=what)
    assert_map_scale(page, MAP, STREETS, ends)


def _shows_the_tiles(page, asked: TileRequests, backend: str, dataflow: str, ends: tuple[int, int], what: str,
                     *, mirrored: bool = False) -> None:
    """The map shows the image, *mirrored* or not, as map tiles that *backend*
    served on the path of *dataflow*, under the streets, colored from the first
    of *ends* to the second."""
    _shows_the_image(page, lambda pixels: _shows_the_areas(pixels[:, ::-1] if mirrored else pixels, streets=True),
                     asked, backend, dataflow, what=what)
    assert_map_scale(page, MAP, STREETS, ends)


class _MapVisitor(_Visitor):
    """A visitor of a dashboard with the map. A failure says first what the
    map's card held, and prints no token of a map tile's address."""

    def __init__(self, browser, current_server: str):
        #: Each start of a run the page asked for: what it sent, and the layers
        #: its map drew by then.
        self.starts: list[tuple[dict, list[str]]] = []
        super().__init__(browser, current_server)

    def _to_backend(self, route, request) -> None:
        if _starts_a_run(request):
            drawn = self.page.evaluate(_DRAWING_JS, MAP) or {}
            self.starts.append((request.post_data_json, [layer["id"] for layer in drawn.get("layers", [])]))
        super()._to_backend(route, request)

    def story(self) -> str:
        return without_tokens(_told(self.page) + super().story())

    def picks(self, choice: str) -> None:
        """Pick *choice* of the image's control, and wait until the server kept
        what the page made of the second node, or refused what it made of
        either."""
        def ends_the_pages_steps(answer) -> bool:
            return answer.request.method == "POST" and "/steps/" in answer.url and (
                answer.status != 200 or answer.url.endswith(f"/steps/{SECOND}"))

        def check() -> None:
            with self.page.expect_response(ends_the_pages_steps, timeout=120000):
                _pick(self.page, IMAGE, choice).check()

        self.waits_for("the run of the value picked", check)

    def sees(self, shows, owners: dict) -> None:
        """The map ends its drawing and passes *shows*, and its card holds no
        error and says of the drawing what the owner's (*owners*) did."""
        def check() -> None:
            ended = wait_for_node_settled(self.page, MAP, timeout_ms=120000)
            assert ended == "done", f"the map's drawing ended in {ended}"
            shows()
            card = self.page.evaluate(_CARD_JS, MAP)
            assert (card["error"], card["notice"], card["note"]) == (None, None, owners["note"]), (
                "the map's card says more than its owner's did")

        self.waits_for("the visitor's map", check)


# ---------------------------------------------------------------------------
# The tests
# ---------------------------------------------------------------------------

def test_a_visitor_sees_a_raster_layer_behind_a_node_that_computes(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    """A Python node returns the streets and the image, and an Autark node
    doubles the streets' width. The visitor's map draws the image that node
    handed on, under the streets colored by the width it computed."""
    dataflow = _plays(page, app_frontend, current_server, "Raster behind a compute", [
        _node(IMAGE, PYTHON, 0, BOTH_CODE),
        _autark(FIRST, 700, _doubles("width", "doubled")),
        _map(1400, _on_the_layer("doubled")),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, MAP)])
    owners = _owner_sees(page, lambda: _shows_the_layers(page, (40, 60), "the owner's map"), FIRST)

    with closing(_MapVisitor(browser, current_server)) as visitor:
        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), dataflow)
        visitor.sees(lambda: _shows_the_layers(visitor.page, (40, 60), "the visitor's map"), owners)


def test_a_visitor_sees_a_raster_as_map_tiles_behind_a_node_that_loads(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    """A Python node returns the streets and the image, and an Autark node draws
    the streets on a table of its own. The visitor's map draws the image that
    node handed on as map tiles of this stack's backend, under the streets."""
    asked = TileRequests(page)
    dataflow = _plays(page, app_frontend, current_server, "Map tiles behind a loader", [
        _node(IMAGE, PYTHON, 0, BOTH_CODE),
        _autark(FIRST, 700, OWN_BLOCK),
        _map(1400, _on_map_tiles("width")),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, MAP)])
    owners = _owner_sees(page, lambda: _shows_the_tiles(
        page, asked, current_server, dataflow, (20, 30), "the owner's map tiles"), FIRST)

    with closing(_MapVisitor(browser, current_server)) as visitor:
        visitors = TileRequests(visitor.page)
        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), dataflow)
        visitor.sees(lambda: _shows_the_tiles(
            visitor.page, visitors, current_server, dataflow, (20, 30), "the visitor's map tiles"), owners)


def test_a_visitor_sees_a_raster_a_data_pool_hands_a_node_that_computes(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    """The image comes in a list, through a Data Pool, to the second input of an
    Autark node that doubles the width of the streets on its first. The
    visitor's map draws it from its place in that list, under the streets."""
    dataflow = _plays(page, app_frontend, current_server, "Raster through a Data Pool", [
        _node(LAYER, PYTHON, 0, STREETS_CODE),
        _node(IMAGE, PYTHON, 0, IMAGE_MADE + "\nreturn [image]\n", y=520),
        _node(POOL, "curio.builtin/data-pool", 700, "", y=520),
        _autark(FIRST, 1400, _doubles("width", "doubled")),
        _map(2100, _on_the_layer("doubled")),
    ], [_wire(LAYER, FIRST), _wire(IMAGE, POOL), _wire(POOL, FIRST, "in_1"), _wire(FIRST, MAP)])
    owners = _owner_sees(page, lambda: _shows_the_layers(page, (40, 60), "the owner's map"), FIRST)

    with closing(_MapVisitor(browser, current_server)) as visitor:
        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), dataflow)
        visitor.sees(lambda: _shows_the_layers(visitor.page, (40, 60), "the visitor's map"), owners)


def test_a_visitor_sees_the_raster_of_the_value_they_pick_behind_two_nodes_that_compute(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    """The Python node's choice is on the dashboard and mirrors the image, and
    two Autark nodes in a row double the streets' width. The visitor picks the
    other value: their page runs both nodes, one after the other, and the map
    draws the mirrored image under the streets. Once they pick the first value
    again, it draws the image the owner saved."""
    either = _with_choice(_node(IMAGE, PYTHON, 0, EITHER_WAY_CODE), "shown", "Shown", ["plain", "mirrored"])
    dataflow = _plays(page, app_frontend, current_server, "Raster of a value picked", [
        either,
        _autark(FIRST, 700, _doubles("width", "doubled")),
        _autark(SECOND, 1400, _doubles("doubled", "fourfold")),
        _map(2100, _on_the_layer("fourfold")),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, SECOND), _wire(SECOND, MAP)])
    owners = _owner_sees(page, lambda: _shows_the_layers(page, (80, 120), "the owner's map"), SECOND)

    with closing(_MapVisitor(browser, current_server)) as visitor:
        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), dataflow)
        visitor.waits_for("the map the page opened with", lambda: _drawing(
            visitor.page, MAP, lambda drawn: _layer(drawn, STREETS), "the saved streets"))
        visitor.picks("mirrored")
        visitor.sees(lambda: _shows_the_layers(
            visitor.page, (80, 120), "the visitor's map of the value picked", mirrored=True), owners)

        watch_node_run(visitor.page, MAP)
        _pick(visitor.page, IMAGE, "plain").check()
        visitor.waits_for("the map's drawing of the value saved", lambda: wait_for_node_run_to_end(
            visitor.page, MAP, timeout_ms=120000))
        visitor.sees(lambda: _shows_the_layers(
            visitor.page, (80, 120), "the visitor's map of the value saved"), owners)


def test_a_visitor_sees_map_tiles_of_the_value_they_pick_behind_two_nodes_that_compute(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    """The same choice and the same two Autark nodes, and the image as map
    tiles. The visitor's page opens with the image the owner saved. Once they
    pick the other value and their page has run both nodes, the map draws the
    tiles of the mirrored image."""
    asked = TileRequests(page)
    either = _with_choice(_node(IMAGE, PYTHON, 0, EITHER_WAY_CODE), "shown", "Shown", ["plain", "mirrored"])
    dataflow = _plays(page, app_frontend, current_server, "Map tiles of a value picked", [
        either,
        _autark(FIRST, 700, _doubles("width", "doubled")),
        _autark(SECOND, 1400, _doubles("doubled", "fourfold")),
        _map(2100, _on_map_tiles("fourfold")),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, SECOND), _wire(SECOND, MAP)])
    owners = _owner_sees(page, lambda: _shows_the_tiles(
        page, asked, current_server, dataflow, (80, 120), "the owner's map tiles"), SECOND)

    with closing(_MapVisitor(browser, current_server)) as visitor:
        visitors = TileRequests(visitor.page)
        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), dataflow)
        visitor.sees(lambda: _shows_the_tiles(
            visitor.page, visitors, current_server, dataflow, (80, 120), "the map tiles the page opened with"), owners)
        # The map has no canvas while it asks for its new tiles, so it is looked
        # at again once the drawing that follows the pick has ended.
        watch_node_run(visitor.page, MAP)
        visitor.picks("mirrored")
        visitor.waits_for("the map's drawing of the value picked", lambda: wait_for_node_run_to_end(
            visitor.page, MAP, timeout_ms=120000))
        visitor.sees(lambda: _shows_the_tiles(
            visitor.page, visitors, current_server, dataflow, (80, 120), "the map tiles of the value picked",
            mirrored=True), owners)


def test_a_hosted_guest_sees_map_tiles_of_the_raster_their_own_copy_makes_behind_a_node_that_computes(
    app_frontend: "FrontendPage", current_server: str, browser, monkeypatch,
):
    """An example's Python node returns the streets and the image, and an Autark
    node doubles the streets' width. On their canvas a hosted guest changes the
    Python node, which mirrors the image now, in their own copy alone. The
    example's dashboard in their browser runs that copy: its map draws the tiles
    of the mirrored image, on the path of the copy."""
    assert allow_guest_login_env(), "this stack turns guest login off, so it has no hosted guest"
    example = _example(current_server, True, _dataflow("Map tiles of a guest's copy", [
        _node(IMAGE, PYTHON, 0, BOTH_CODE),
        _autark(FIRST, 700, _doubles("width", "doubled")),
        _map(1400, _on_map_tiles("doubled")),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, MAP)]))

    with closing(_MapVisitor(browser, current_server)) as guest:
        canvas = guest.ctx.new_page()
        asked = TileRequests(canvas)
        _open(canvas, app_frontend.base_url, example, "owner")
        set_node_code(canvas, IMAGE, MIRRORED_CODE)
        wait_for_changes_kept(canvas)
        _play_the_map(canvas)
        token = next(cookie["value"] for cookie in guest.ctx.cookies() if cookie["name"] == "session_token")
        copy = named_dataflow(current_server, token, example)
        assert copy != example, "the guest's canvas works on the example itself"
        _canvas_draws(canvas, lambda: _shows_the_tiles(
            canvas, asked, current_server, copy, (40, 60), "the map tiles on the guest's canvas", mirrored=True),
            "the guest's")
        card = canvas.evaluate(_CARD_JS, MAP)
        canvas.close()

        guests = TileRequests(guest.page)
        guest.opens(_serve_hosted(app_frontend, current_server, monkeypatch), example)
        guest.sees(lambda: _shows_the_tiles(
            guest.page, guests, current_server, copy, (40, 60), "the map tiles on the guest's dashboard",
            mirrored=True), card)


def test_a_visitor_of_a_saved_copy_sees_the_raster_their_page_has_made_again(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    """An Autark node of a dataflow doubles the streets' width and hands the
    image on. The owner saves a copy of it from a tab where the Python node
    that makes the image was made anew: the copy has the Autark node's saved
    output, and nothing of that Python node. The page of a
    visitor of the copy draws the streets first. Then it starts one run by
    itself, for that output, and its map draws the image under the streets.
    Once the visitor changed another control, whose run names that output too,
    the map draws it still. No notice shows."""
    session = _enter(page, app_frontend, current_server, prefix="handed_on", spec=_dataflow("Raster of a copy", [
        _node(IMAGE, PYTHON, 0, BOTH_CODE, saveOutputDataset=False),
        _autark(FIRST, 700, _doubles("width", "doubled")),
        _map(1400, _on_the_layer("doubled")),
        _with_choice(_node(PRODUCER, PYTHON, 0, ROWS_PRODUCER_CODE, y=520), "rows", "Rows", ["three", "five"]),
        _node(ROWS_POOL, "curio.builtin/data-pool", 700, "", y=520, dashboardPinned=True),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, MAP), _wire(PRODUCER, ROWS_POOL)]))
    require_webgpu(page)
    run_node_and_wait(page, PRODUCER, node_type="python-computation")
    _play_the_map(page)
    owners = _owner_sees(page, lambda: _shows_the_layers(page, (40, 60), "the owner's map"), FIRST)
    dataflow, token = session["project"]["id"], session["token"]
    kept = _project(current_server, token, dataflow)
    # The same code under another id: a copy brings each node's own result.
    anew = f"{IMAGE}-anew"
    for node in kept["spec"]["dataflow"]["nodes"]:
        node["id"] = anew if node["id"] == IMAGE else node["id"]
    for edge in kept["spec"]["dataflow"]["edges"]:
        edge["source"] = anew if edge["source"] == IMAGE else edge["source"]
    copy = api_json(f"{current_server}/api/projects", token, method="POST", payload={
        "name": "Raster of a copy (copy)", "spec": kept["spec"], "outputs": kept["outputs"], "copy_of": dataflow,
    })
    saved = {output["node_id"]: output["filename"] for output in copy["outputs"]}
    assert set(saved) == {FIRST, PRODUCER}, f"the copy has the saved outputs of {sorted(saved)}"

    with closing(_MapVisitor(browser, current_server)) as visitor:
        visitor.page.add_init_script(_KEEP_TOASTS_JS)
        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), copy["id"])
        visitor.waits_for("the image made again", lambda: _drawing(
            visitor.page, MAP, lambda drawn: _layer(drawn, TITLE), "the image made again"))
        visitor.sees(lambda: _shows_the_layers(visitor.page, (40, 60), "the visitor's map"), owners)
        # The run, then the start that hands in what the page made of the Autark node.
        visitor.waits_for_runs(2)
        by_itself = [(sent.get("again"), STREETS in drawn, TITLE in drawn)
                     for sent, drawn in visitor.starts if "browserOutputs" not in sent]
        assert by_itself == [([saved[FIRST]], True, False)], (
            f"the page asked by itself for {by_itself}, not one time for {saved[FIRST]}, once its map had drawn "
            f"the streets{visitor.story()}")

        watch_node_run(visitor.page, MAP)
        _pick(visitor.page, PRODUCER, "five").check()
        visitor.waits_for("the rows of the value picked", lambda: _pool_shows(visitor.page, 5))
        named = [sent.get("again") for sent, _drawn in visitor.starts]
        assert named == [[saved[FIRST]]] * len(named), (
            f"the page's starts asked for {named}, not each for {saved[FIRST]}{visitor.story()}")
        visitor.waits_for("the map's drawing after the pick", lambda: wait_for_node_run_to_end(
            visitor.page, MAP, timeout_ms=120000))
        visitor.sees(lambda: _shows_the_layers(visitor.page, (40, 60), "the visitor's map after the pick"), owners)
        said = visitor.page.evaluate("() => window.__curioSaid")
        assert said == [], f"the page's notices said {said}{visitor.story()}"

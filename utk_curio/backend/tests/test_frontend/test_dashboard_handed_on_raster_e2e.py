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
  another value of the control that changes it.

The owner's canvas draws the map first. Then a browser with no sign-in opens
the dashboard as the hosted stacks serve it. Its map must show the same image
under the same streets, and its card no error; a failure says what that card
held.

The maps need WebGPU, so these run on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from utk_curio.backend.app.common.signed_links import without_tokens

from .test_agent_view_pictures_e2e import _node
from .test_autark_map_keys_e2e import _drawing, _feature, _layer, _source, _square
from .test_dashboard_page_e2e import _enter, _pick, _serve_hosted, _Visitor, _with_choice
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
    _canvas_shows,
    _play_the_map,
    _shows_the_areas,
    _shows_the_image,
)
from .utils import (
    assert_autark_map_drawn,
    assert_map_scale,
    require_webgpu,
    save_dataflow,
    wait_for_node_settled,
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
#: The same tuple, its image mirrored from west to east when the node's choice says so.
EITHER_WAY_CODE = BOTH_CODE.replace(
    "cells = ", 'areas = areas[:, ::-1] if [!! shown !!] == "mirrored" else areas\ncells = ')

#: A node that loads a block of its own, which the image lies in, and draws the
#: streets of its input on it.
OWN_BLOCK = {
    "data": [_source("block", [_feature(_square(-9754010, 5146510, 660), name="Block")], coordinateFormat="EPSG:3857")],
    "map": {"layerRefs": [{"dataRef": "block"}, {"dataRef": "input_0"}]},
}
#: A map that draws the image on input_1 as map tiles, under the streets on input_0.
ON_MAP_TILES = {
    "basemap": {"source": {"urlTemplate": "input_1", "attribution": CREDIT}, "title": TITLE},
    "layerRefs": [{"dataRef": "input_0", "title": STREETS, "getFnv": "width"}],
}


def _on_the_layer(column: str) -> dict:
    """A map that draws the image on input_1 as a layer, under the streets on
    input_0, colored by *column*."""
    return {"layerRefs": [
        {"dataRef": "input_1", "title": TITLE, "rgbBands": ["band_1", "band_2", "band_3"]},
        {"dataRef": "input_0", "title": STREETS, "getFnv": column},
    ]}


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
    session = _enter(page, app_frontend, current_server, prefix="handed_on", spec={"dataflow": {
        "name": name, "task": "", "description": "", "packages": [], "datasets": [], "nodes": nodes, "edges": wires,
    }})
    require_webgpu(page)
    _play_the_map(page)
    return session["project"]["id"]


def _told(page) -> str:
    """What the card of *page*'s map holds, for a failure to say."""
    try:
        return f"\nThe map's card: {json.dumps(page.evaluate(_CARD_JS, MAP))}"
    except Exception as exc:  # noqa: BLE001 - the story is told with what can be read
        return f"\nThe map's card could not be read: {exc}"


def _owner_sees(page, shows, feeds: str) -> dict:
    """The owner's map passes *shows*, and the save keeps the output of *feeds*,
    the node before it. Leaves the canvas, and returns what the map's card held."""
    try:
        shows()
    except AssertionError as exc:
        raise AssertionError(without_tokens(f"the owner's map: {exc}{_told(page)}")) from None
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


class _MapVisitor(_Visitor):
    """A visitor of a dashboard with the map. A failure says first what the
    map's card held, and prints no token of a map tile's address."""

    def story(self) -> str:
        return without_tokens(_told(self.page) + super().story())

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
        _map(1400, ON_MAP_TILES),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, MAP)])

    def shows(on, tiles: TileRequests, what: str) -> None:
        _shows_the_image(on, lambda pixels: _shows_the_areas(pixels, streets=True), tiles, current_server, dataflow,
                         what=what)
        assert_map_scale(on, MAP, STREETS, (20, 30))

    owners = _owner_sees(page, lambda: shows(page, asked, "the owner's map tiles"), FIRST)

    with closing(_MapVisitor(browser, current_server)) as visitor:
        visitors = TileRequests(visitor.page)
        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), dataflow)
        visitor.sees(lambda: shows(visitor.page, visitors, "the visitor's map tiles"), owners)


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
    draws the mirrored image under the streets."""
    either = _with_choice(_node(IMAGE, PYTHON, 0, EITHER_WAY_CODE), "shown", "Shown", ["plain", "mirrored"])
    dataflow = _plays(page, app_frontend, current_server, "Raster of a value picked", [
        either,
        _autark(FIRST, 700, _doubles("width", "doubled")),
        _autark(SECOND, 1400, _doubles("doubled", "fourfold")),
        _map(2100, _on_the_layer("fourfold")),
    ], [_wire(IMAGE, FIRST), _wire(FIRST, SECOND), _wire(SECOND, MAP)])
    owners = _owner_sees(page, lambda: _shows_the_layers(page, (80, 120), "the owner's map"), SECOND)

    with closing(_MapVisitor(browser, current_server)) as visitor:
        def ends_the_pages_steps(answer) -> bool:
            """The server kept what the page made of the second node, or refused what it made of either."""
            return answer.request.method == "POST" and "/steps/" in answer.url and (
                answer.status != 200 or answer.url.endswith(f"/steps/{SECOND}"))

        def picks() -> None:
            with visitor.page.expect_response(ends_the_pages_steps, timeout=120000):
                _pick(visitor.page, IMAGE, "mirrored").check()

        visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), dataflow)
        visitor.waits_for("the map the page opened with", lambda: _drawing(
            visitor.page, MAP, lambda drawn: _layer(drawn, STREETS), "the saved streets"))
        visitor.waits_for("the run of the value picked", picks)
        visitor.sees(lambda: _shows_the_layers(
            visitor.page, (80, 120), "the visitor's map of the value picked", mirrored=True), owners)

"""Example 41 as a person uses it: the sidewalks of Chicago's South Loop.

The example (``docs/examples/41-tile2net-south-loop-sidewalks.json``) opens with
256 tiles of Cook County's aerial photo selected on a map. Tile2Net finds the
sidewalks in them and draws the pedestrian network, which four analyses, a map
with a plot and an export read. Here are:

- the blocks, still selected once the dataflow ran and once it is opened again,
  when no node asks for a run;
- the plot beside the network's map, its axes' titles whole, and a box over some of its dots, which lights their
  lines on the map;
- the walk between two places, which keeps to the network, and a walk to another;
- the dashboard, for a visitor with no sign-in;
- the file that the Data Export downloads;
- the numbers in the walkthrough, beside those of a run here.

Each runs on what was recorded of the model and of the photo
(``stand_ins_in_place``), so no test downloads Tile2Net's weights or reaches the
photo's service. The maps need WebGPU, so these run on a GPU runner
(``runner_split.py``).
"""

from __future__ import annotations

import contextlib
import copy
import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_agent_widget_auto_run_e2e import EXECUTED
from .test_auto_run_e2e import _runs
from .test_autark_map_keys_e2e import _drawing
from .test_autark_map_zoom_pick_e2e import _STATE_JS
from .test_autark_tile_selection_e2e import _at_rest, _sign_in
from .test_dashboard_page_e2e import _runs_started, _serve_hosted, _step_outputs, _Visitor
from .test_data_export_e2e import _download, _download_button, _zip_contents
from .test_map_tile_links_e2e import _account
from .test_map_tiles_e2e import PYTHON
from .test_photo_tiles_map_e2e import COOK, RUN_MS, _open, _open_and_run, _tiles_lit
from .test_server_run_e2e import _latest_run, _wait_for_run_to_end
from .test_tile2net_on_selected_tiles_e2e import _with_tile2net
from .test_widget_tags_e2e import _open_tab, _panel
from .utils import (
    REPO_ROOT,
    api_json,
    assert_autark_map_drawn,
    assert_autark_plot_drawn,
    assert_in_view,
    brush_area,
    frame_nodes,
    load_artifact_as_dict,
    node_locator,
    park_pointer,
    photo_service,
    run_node_and_wait_for_the_maps_it_feeds,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
    stand_ins_in_place,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "tile2net-south-loop"
EXAMPLE = Path(REPO_ROOT, "docs", "examples", "41-tile2net-south-loop-sidewalks.json")
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
SPEC = {"name": FLOW["name"], "dataflow": FLOW}
WALKTHROUGH = EXAMPLE.with_suffix(".md").read_text(encoding="utf-8")

PICKER, EXTRACT, LABELS, WALK = "block-picker", "sidewalks", "loop-labels", "loop-walk"
EXPORT, OSM_MAP, NETWORK_MAP = "network-file", "osm-map", "network-map"
MAPS = (PICKER, "model-view", OSM_MAP, NETWORK_MAP)
#: The inputs of the network's map that hold its lines, with their labels, and the walk.
LINES, STEPS = "input_2", "input_3"
#: The ids of the tiles it opens with selected.
BLOCKS = sorted(next(node for node in FLOW["nodes"] if node["id"] == EXTRACT)["metadata"]["selections"][0]["ids"])
#: The walk's other end, as its widget calls it, and the place picked there.
WALK_TO, LOGAN = "Walk to", "Logan Monument"
#: The dots that the walkthrough draws its box over have this many labels or more.
MANY = 8
#: The titles of the axes of the plot beside the network's map.
AXIS_TITLES = json.loads(next(node for node in FLOW["nodes"] if node["id"] == NETWORK_MAP)["content"])["plot"]["axisLabels"]

# ---------------------------------------------------------------------------
# The walkthrough's numbers
# ---------------------------------------------------------------------------

#: What nodes print, as the walkthrough repeats it, and a name for each number.
PRINTED = (
    r"(?P<network_lines>[\d,]+) lines, (?P<network_km>[\d.]+) km, in (?P<network_parts>\d+) parts, "
    r"with (?P<dangling_ends>\d+) dangling ends",
    r"(?P<percent_near_openstreetmap>\d+)% of Tile2Net's [\d.]+ km lie within 5 m of OpenStreetMap's lines",
    r"(?P<percent_near_tile2net>\d+)% of OpenStreetMap's (?P<openstreetmap_km>[\d.]+) km "
    r"lie within 5 m of Tile2Net's lines",
    r"(?P<labels_near_a_line>\d+) of the (?P<labels_in_the_blocks>\d+) labels in the blocks lie within 10 m of a line",
    r"to Congress Plaza Garden: (?P<walk_m>\d+) m, (?P<walk_detour>[\d.]+) times the straight line",
    rf"[Tt]o {LOGAN}(?::| the walk is) (?P<logan_walk_m>\d+) m, "
    r"(?P<logan_walk_detour>[\d.]+) times the straight line",
)
#: What the walkthrough says of the tables that Extract Sidewalks returns.
RETURNED = (
    r"The example opens with (?P<tiles>\d+) tiles selected",
    r"the areas of (?P<sidewalk_areas>\d+) sidewalks and (?P<crosswalk_areas>\d+) crosswalks",
)
#: How far a number of the walkthrough may lie from a run's, and those that no machine moves.
CLOSE, EXACT = 0.02, ("tiles", "labels_in_the_blocks")


def _numbers(text: str, sentences: tuple[str, ...]) -> dict[str, float]:
    """The numbers of *text* in each of *sentences*, by their names there."""
    text, numbers = " ".join(text.split()), {}
    for sentence in sentences:
        found = re.search(sentence, text)
        assert found, f"nothing reads {sentence!r}: {text[-1000:]}"
        numbers.update({name: float(number.replace(",", "")) for name, number in found.groupdict().items()})
    return numbers


# ---------------------------------------------------------------------------
# The example, run
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Example:
    """The example as a dataflow of one account: its backend, the account's token and its id."""

    backend: str
    token: str
    dataflow: str

    def runs(self) -> int:
        """How many runs it had."""
        return len(_runs(self.backend, self.token, self.dataflow))

    def steps(self) -> dict[str, dict]:
        """The steps of its last run, by their nodes."""
        return {step["nodeId"]: step for step in _latest_run(self.backend, self.token, self.dataflow)["steps"]}

    def output(self, node: str) -> dict:
        """What *node* returned in the last run: a table as GeoJSON, or its parts by their names."""
        step = self.steps()[node]
        assert step["status"] == "ok", f"{node} ended in {step['status']}: {step['stderrTail']}"
        return load_artifact_as_dict(step["outputPath"])["data"]


@contextlib.contextmanager
def _run_by(page, base: str, backend: str, who: str) -> Iterator[_Example]:
    """The example, which a new account, *who*, opened on *page* and ran to its end."""
    token = _sign_in(page, base, backend, who)
    with stand_ins_in_place(page, backend, token, SPEC):
        example = _Example(backend, token, _with_tile2net(backend, token, SPEC))
        _open_and_run(page, base, example.dataflow, *MAPS)
        yield example


def _blocks_are_selected(page, when: str) -> None:
    """The block picker lights the tiles that the example opens with, and no other, *when*."""
    park_pointer(page, bare=True)
    _drawing(page, PICKER, lambda now: _at_rest(now) and _tiles_lit(now) == BLOCKS,
             f"the map does not light the {len(BLOCKS)} tiles selected {when}")


def _nothing_asks_for_a_run(page, when: str) -> None:
    """Every node says *when* that it ran as it is now, a view once it has
    drawn: the two rasters of ``model-view`` take longest."""
    for node in FLOW["nodes"]:
        done = node_locator(page, node["id"]).locator(EXECUTED)
        expect(done, f"{node['id']} asks for a run {when}").to_have_count(1, timeout=120000)


def _the_network_shows(page, table: str, holds, what: str) -> None:
    """*holds* comes to be true of what the network's map draws and lights of *table*
    (``window.__curio_mapState``); a failure names *what* was to show."""
    deadline = time.monotonic() + 60
    while True:
        layer = (page.evaluate(_STATE_JS, NETWORK_MAP) or {}).get(table)
        if layer and holds(layer):
            return
        assert time.monotonic() < deadline, f"the network's map does not show {what}: {json.dumps(layer)[:1000]}"
        page.wait_for_timeout(250)


def _the_network_shows_the_walk(page, walk: list[dict], where: str) -> None:
    """The network's map draws every step of *walk*, the one *where*."""
    _the_network_shows(page, STEPS, lambda layer: layer["drawn"] == len(walk),
                       f"the {len(walk)} steps of the walk {where}")


# ---------------------------------------------------------------------------
# The blocks
# ---------------------------------------------------------------------------


def test_the_blocks_are_selected_and_no_node_asks_for_a_run_once_it_ran_or_when_it_is_opened_again(
    app_frontend: "FrontendPage", current_server: str, page,
):
    base = app_frontend.base_url
    with _run_by(page, base, current_server, "block_picker") as example:
        frame_nodes(page, [PICKER])
        _blocks_are_selected(page, "after Run All")
        _nothing_asks_for_a_run(page, "after Run All")
        runs = example.runs()

        save_dataflow(page)
        page.goto(f"{base}/projects")
        page.wait_for_load_state("domcontentloaded")
        _open(page, base, example.dataflow, "owner")
        frame_nodes(page, [PICKER])
        assert_autark_map_drawn(page, PICKER, timeout=120000, attach_as="the blocks in the dataflow opened again")
        _blocks_are_selected(page, "in the dataflow opened again")
        _nothing_asks_for_a_run(page, "in the dataflow opened again")
        assert example.runs() == runs, "opening the dataflow again ran it"
        save_node_closeup(page, STEM, PICKER, test_name="blocks", still=True, sweep_toasts=True)


# ---------------------------------------------------------------------------
# A box in the plot
# ---------------------------------------------------------------------------

# The middle of each dot of a plot, in the order of the rows that the dots stand for.
_DOTS_JS = """(plot) => [...document.querySelectorAll(plot + ' circle.autkMark')].map((dot) => {
    const box = dot.getBoundingClientRect();
    return [box.x + box.width / 2, box.y + box.height / 2];
})"""


# How far each title of a plot's axes reaches past the edge of the plot, in the plot's own pixels: none where 0 or less.
_TITLES_PAST_JS = """(plot) => {
    const svg = document.querySelector(plot + ' svg'), edge = svg.getBoundingClientRect();
    return Object.fromEntries([...svg.querySelectorAll('.axis-label')].map((title) => {
        const box = title.getBoundingClientRect();
        const past = Math.max(edge.left - box.left, box.right - edge.right, edge.top - box.top, box.bottom - edge.bottom);
        return [title.textContent, past * svg.clientWidth / edge.width];
    }));
}"""


def _box_over(dots: list, inside: list[bool], area: dict) -> tuple[tuple[float, float], tuple[float, float]]:
    """Two corners of a box in a plot's *area* that holds the *dots* which are *inside*,
    all above the others: right of them, midway to the highest dot outside, and
    the area's own top left."""
    held = [dot for dot, of_them in zip(dots, inside) if of_them]
    highest_outside = min(y for (_x, y), of_them in zip(dots, inside) if not of_them)
    return ((max(x for x, _y in held) + 10, (max(y for _x, y in held) + highest_outside) / 2),
            (area["x"] + 1, area["y"] + 1))


def test_a_box_over_the_dots_with_most_labels_lights_their_lines_on_the_map_and_no_other(
    app_frontend: "FrontendPage", current_server: str, page,
):
    with _run_by(page, app_frontend.base_url, current_server, "label_reader") as example:
        rows = [line["properties"] for line in example.output(LABELS)["features"]]
        most = sorted(row["segment_id"] for row in rows if row["labels"] >= MANY)
        assert most, f"no line has {MANY} labels or more"
        frame_nodes(page, [NETWORK_MAP])
        assert_autark_map_drawn(page, NETWORK_MAP, timeout=120000)
        assert_autark_plot_drawn(page, NETWORK_MAP)
        plot = f"#autk-grammar-plot-{NETWORK_MAP}"
        # Drawn on the canvas zoomed out to the whole dataflow, in Autark's own margins, each title still shows whole.
        titles = page.evaluate(_TITLES_PAST_JS, plot)
        assert set(titles) == set(AXIS_TITLES) and max(titles.values()) <= 0, (
            f"the titles of the plot's axes reach these pixels past its edges: {titles}")
        dots, area = page.evaluate(_DOTS_JS, plot), brush_area(page, plot)
        assert area and len(dots) == len(rows), f"the plot draws {len(dots)} dots for {len(rows)} lines"

        start, end = _box_over(dots, [row["labels"] >= MANY for row in rows], area)
        page.mouse.move(*assert_in_view(page, *start, "the box's bottom right"))
        page.mouse.down()
        page.mouse.move(*assert_in_view(page, *end, "the box's top left"), steps=12)
        page.mouse.up()
        _the_network_shows(page, LINES, lambda layer: sorted(line["segment_id"] for line in layer["lit"]) == most,
                           f"the {len(most)} lines with {MANY} labels or more lit, and no other")
        save_node_closeup(page, STEM, NETWORK_MAP, test_name="box", still=True, sweep_toasts=True)


# ---------------------------------------------------------------------------
# The walk
# ---------------------------------------------------------------------------


def _off_the_network(walk: list[dict], lines: list[dict]) -> float:
    """How far from *lines* the corner of *walk* that is farthest from them lies, in metres."""
    import geopandas as gpd
    import shapely

    network = gpd.GeoDataFrame.from_features(lines, crs=4326)
    utm = network.estimate_utm_crs()
    corners = gpd.GeoDataFrame.from_features(walk, crs=4326).to_crs(utm).get_coordinates().to_numpy()
    return float(shapely.distance(shapely.points(corners), network.to_crs(utm).union_all()).max())


def _keeps_to_the_network(walk: list[dict], lines: list[dict], metres: float) -> None:
    """*walk* lies on *lines*, to the few centimetres that its steps are cut to, and is about *metres* long."""
    off = _off_the_network(walk, lines)
    assert off < 0.05, f"a corner of the walk lies {off:.2f} m from the network"
    length = sum(step["properties"]["length_m"] for step in walk)
    assert length == pytest.approx(metres, rel=CLOSE), f"the walk is {length:.0f} m, not the walkthrough's {metres:.0f}"


def test_the_walk_keeps_to_the_network_and_another_place_picked_runs_it_alone(
    app_frontend: "FrontendPage", current_server: str, page,
):
    said = _numbers(WALKTHROUGH, PRINTED)
    with _run_by(page, app_frontend.base_url, current_server, "walker") as example:
        lines = example.output(EXTRACT)["pedestrian_network"]["data"]["features"]
        walk = example.output(WALK)["features"]
        _keeps_to_the_network(walk, lines, said["walk_m"])
        _the_network_shows_the_walk(page, walk, "to Congress Plaza Garden")

        runs = example.runs()
        frame_nodes(page, [WALK])
        _open_tab(page, WALK, "widgets")
        _panel(page, WALK).get_by_label(WALK_TO, exact=True).select_option(label=LOGAN)
        done = node_locator(page, WALK).locator(EXECUTED)
        expect(done, "a walk to another place needs a run").to_have_count(0, timeout=15000)
        drew = run_node_and_wait_for_the_maps_it_feeds(page, WALK, [NETWORK_MAP], node_type=PYTHON)
        assert drew == {NETWORK_MAP: "done"}, f"with another walk, the network's map ended in {drew}"
        ran = [node for node, step in example.steps().items() if step["role"] == "run"]
        assert (example.runs() - runs, ran) == (1, [WALK]), "the other walk ran more than its node"

        other = example.output(WALK)["features"]
        assert len(other) != len(walk), f"the walk to {LOGAN} has the {len(walk)} steps of the one before"
        _keeps_to_the_network(other, lines, said["logan_walk_m"])
        _the_network_shows_the_walk(page, other, f"to {LOGAN}")
        save_node_closeup(page, STEM, NETWORK_MAP, test_name="walk", still=True, sweep_toasts=True)


# ---------------------------------------------------------------------------
# The dashboard
# ---------------------------------------------------------------------------


def test_a_visitor_with_no_sign_in_sees_what_the_owners_run_kept_and_another_place_runs_the_walk_alone(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    with _run_by(page, app_frontend.base_url, current_server, "dashboard_owner") as example:
        walk = example.output(WALK)["features"]
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        hosted = _serve_hosted(app_frontend, current_server, monkeypatch)
        visitor = _Visitor(browser, current_server)

        def shows_the_owners_run() -> None:
            for node in (PICKER, OSM_MAP, NETWORK_MAP):
                assert_autark_map_drawn(visitor.page, node, timeout=120000, attach_as=f"a visitor's {node}")
            assert_autark_plot_drawn(visitor.page, NETWORK_MAP)
            _blocks_are_selected(visitor.page, "on the dashboard")
            _the_network_shows_the_walk(visitor.page, walk, "to Congress Plaza Garden")

        try:
            with photo_service(visitor.page, COOK) as photo:
                visitor.opens(hosted, example.dataflow)
                visitor.waits_for("what the owner's run kept", shows_the_owners_run)
                assert _runs_started(visitor.asked) == [], "the dashboard ran to show what is kept" + visitor.story()
                assert photo.tiles, "the visitor's maps asked for no tile of the photo" + visitor.story()

                tile = node_locator(visitor.page, WALK).locator("[data-widget-controls]")
                tile.get_by_label(WALK_TO, exact=True).select_option(label=LOGAN)
                visitor.waits_for_runs(1, timeout_ms=RUN_MS)
                ran = _step_outputs(visitor)
                assert [list(run) for run in ran] == [[WALK]], f"another place ran {ran}" + visitor.story()
                other = load_artifact_as_dict(ran[0][WALK])["data"]["features"]
                assert len(other) != len(walk), f"the walk to {LOGAN} has the {len(walk)} steps of the one before"
                visitor.waits_for("the walk to another place",
                                  lambda: _the_network_shows_the_walk(visitor.page, other, f"to {LOGAN}"))
                park_pointer(visitor.page)
                save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
        finally:
            visitor.close()


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------


def test_the_export_downloads_as_many_lines_and_areas_as_the_run_made(
    app_frontend: "FrontendPage", current_server: str, page, tmp_path,
):
    with _run_by(page, app_frontend.base_url, current_server, "file_taker") as example:
        made = {f"{part}.geojson": len(held["data"]["features"])
                for part, held in example.output(EXTRACT).items() if held["dataType"] == "geodataframe"}
        for part in ("pedestrian_network", "sidewalk_polygons", "crossing_polygons"):
            assert made.get(f"{part}.geojson"), f"the run made no {part}: {made}"
        runs = example.runs()
        frame_nodes(page, [EXPORT])
        expect(_download_button(page, EXPORT)).to_have_text("Download south-loop.zip", timeout=30000)
        name, body = _download(page, EXPORT, tmp_path)
        assert (name, _zip_contents(body)[2]) == ("south-loop.zip", made)
        assert example.runs() == runs, "the download ran the dataflow again"
        save_node_closeup(page, STEM, EXPORT, test_name="export", still=True, sweep_toasts=True)


# ---------------------------------------------------------------------------
# The numbers
# ---------------------------------------------------------------------------


def _with_both_walks() -> dict:
    """The example with a second walk, the one to Logan Monument, beside its own."""
    spec = copy.deepcopy(SPEC)
    nodes, edges = spec["dataflow"]["nodes"], spec["dataflow"]["edges"]
    walk = copy.deepcopy(next(node for node in nodes if node["id"] == WALK))
    walk["id"] = "logan-walk"
    next(widget for widget in walk["metadata"]["widgets"] if widget["label"] == WALK_TO)["value"] = LOGAN
    nodes.append(walk)
    edges += [{**edge, "id": f"{edge['id']}-logan", "target": walk["id"]} for edge in edges if edge["target"] == WALK]
    return spec


def test_the_walkthrough_prints_the_numbers_of_a_run(current_server: str, page, record_property):
    """The walkthrough's numbers are within 2% of what the nodes of a run here print
    and return, for what they count moves a little with the machine and its
    libraries. The tiles and the labels in the blocks, which no machine moves, are
    the walkthrough's exactly. The run's numbers are kept with the test's result."""
    _name, token = _account(current_server, "walkthrough_reader")
    with stand_ins_in_place(page, current_server, token, SPEC):
        example = _Example(current_server, token, _with_tile2net(current_server, token, _with_both_walks()))
        # Reading the dataflow adds the datasets it names to the account, as opening it does.
        api_json(f"{current_server}/api/projects/{example.dataflow}", token)
        api_json(f"{current_server}/api/projects/{example.dataflow}/runs", token, method="POST", payload={})
        steps = _wait_for_run_to_end(current_server, token, example.dataflow, timeout_s=RUN_MS / 1000)["steps"]
    failed = {step["nodeId"]: step["stderrTail"] for step in steps if step["status"] == "error"}
    assert not failed, f"nodes of the run failed: {failed}"

    tables = example.output(EXTRACT)
    here = _numbers("\n".join(step["stdoutTail"] or "" for step in steps), PRINTED)
    here |= {name: len(tables[part]["data"]["features"]) for name, part in
             (("tiles", "coverage"), ("sidewalk_areas", "sidewalk_polygons"), ("crosswalk_areas", "crossing_polygons"))}
    for name, number in here.items():
        record_property(name, f"{number:g}")
    said = _numbers(WALKTHROUGH, PRINTED + RETURNED)
    assert said == pytest.approx(here, rel=CLOSE)
    assert {name: said[name] for name in EXACT} == {name: here[name] for name in EXACT}

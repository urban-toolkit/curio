"""Example 42 as a person uses it: a review of the sidewalk map Tile2Net draws of Chicago's West Loop.

The example (``docs/examples/42-west-loop-sidewalk-review.json``) draws the
model's network on the county's aerial photo. A plot beside the map has a line
for each map tile that the example's screen measured, and a Map Editor keeps what
a person finds and mends. Here are:

- a brush in the plot, which lights its tiles on the map, and a double-click on
  the map, which lights the lines of the tiles it takes in the plot;
- a finding drawn on the map, its form filled in, and what Commit edits hands on:
  the tiles that a brush lights stay lit meanwhile, and the map stays on the page;
- a line taken out of the network and put back, in the file that the Data Export
  downloads;
- the dashboard, for a visitor with no sign-in;
- the one output that two runs of the Map Editor leave in the Data Catalog;
- the Network Fixer, an agent, which finds places where the network's lines do not
  join, selects them on the map, mends them as edits of the Map Editor, and turns
  on its Save output.

The scenes share one dataflow of one account, and each opens it with the code it
ships with, so Tile2Net runs once for all of them. Which tiles and lines there
are, and how many, is read from the run, and which of them the agent works on,
from what its check of the network answers.

They run on what was recorded of the model and of the photo
(``stand_ins_in_place``), so no test downloads Tile2Net's weights or reaches the
photo's service. The agent answers on Curio's scripted model. The map and the plot
need WebGPU, so these run on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from playwright.sync_api import expect

from utk_curio.common.tile_grid import Tile, tile_of_id

from .test_agent_network_check_e2e import AGENT, AGENT_NAME, _answer_read, _call, _lines_to_select
from .test_agent_view_select_e2e import Dataflow
from .test_auto_run_e2e import _runs
from .test_autark_map_keys_e2e import _drawing
from .test_autark_map_zoom_pick_e2e import _wait_for
from .test_autark_tile_selection_e2e import _at_rest, _at_zoom, _sign_in, _standing
from .test_dashboard_page_e2e import _catalog_ids, _runs_started, _serve_hosted, _Visitor
from .test_data_export_e2e import _download
from .test_map_editor_layer_names_e2e import _wait_for_drawn
from .test_map_edits_e2e import (
    _DRAWN_PARTS_JS,
    _MAP_STATE_JS,
    _SHOWN_JS,
    _back_to_layers,
    _commit,
    _edited_map,
    _edits_of,
    _handed_layers,
    _map,
    _shown_throughout,
    _wait_for_count_of_edits,
    _wait_for_selection,
)
from .test_map_edits_e2e import _open as _open_layer
from .test_map_network_tools_e2e import _SCREEN_AT_JS
from .test_photo_tiles_map_e2e import COOK, _open_and_run, _pick, _tiles_lit
from .test_tile2net_on_selected_tiles_e2e import _with_tile2net
from .test_tile2net_south_loop_e2e import _Example
from .test_widget_tags_e2e import _open_tab
from .utils import (
    INTERACTION_VIEWPORT,
    REPO_ROOT,
    MapView,
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    at_fraction,
    brush_area,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    park_pointer,
    photo_service,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
    stand_ins_in_place,
    wait_for_changes_kept,
)
from .utils.photos import _from_to

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STEM = "west-loop-review"
EXAMPLE = Path(REPO_ROOT, "docs", "examples", "42-west-loop-sidewalk-review.json")
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
SPEC = {"name": FLOW["name"], "dataflow": FLOW}

SIDEWALKS, TILES, AREAS, EDITOR = "west-loop-sidewalks", "screened-tiles", "drawn-areas", "fixed-network"
MAP, PLOT, LINES, EXPORT = "tile-review", "tile-plot", "fixed-lines", "network-file"
#: The Map Editor's layers of the network's lines and of a person's findings, and the column that names a line.
NETWORK, FINDINGS, KEY = "input_0", "findings", "segment_id"
#: The Map Editor's name, and its code as the example ships it.
NAME, SHIPPED = next((node["title"], node["content"]) for node in FLOW["nodes"] if node["id"] == EDITOR)

#: The axis of the plot that is brushed, and those on its left and right.
AXIS, BESIDE = "unsupported_pixels", ("strip_pixels", "flagged")
#: The plot's lines, one for each tile measured, and the color of one that is lit, the plot's ``highlightColor``.
PLOTTED, LIT = f"#autk-grammar-plot-{PLOT} path.autkMark", "rgb(41, 98, 255)"

#: The zoom of the photo's tiles that the map draws from close up, where the lines of a street stand apart. The tiles
#: that people select are a zoom finer, four to each of these.
CLOSE = 18
#: The least room, in pixels, that a brush's lower end has (``_end_of_a_brush``), and that a line to click has between
#: its middle and every other line.
BRUSH_ROOM, LINE_ROOM = 2, 12
#: The time, in milliseconds, that the map or the plot has to draw, or to show what a person did to it.
SHOWN_MS = 120_000

#: Where the agent mends the network: the middle of the map then, a longitude and a latitude in the northwest of the
#: area, and its zoom, at which a line of a few metres shows.
STREETS, STREETS_ZOOM = (-87.66442, 41.88633), 17.2
#: The most places of each kind that the agent mends there, and what the check's summary calls them.
MENDS = {"end": 3, "crossing": 2, "touch": 2, "duplicate": 1}
CALLED = {"end": "ends that stop short", "crossing": "crossings with no shared corner",
          "touch": "ends on a line with no corner there", "duplicate": "lines drawn twice"}
#: What the agent says at the end of each turn.
CHECKED = "The sidewalks do not join in the places I counted."
SELECTED = "I selected the lines of the places I would mend here, and those of a part that is cut off."
FIXED = "I mended them, and left the part as it is."
SAVED = "Fewer places are left, and the next run keeps the network in your Data Catalog."

# ---------------------------------------------------------------------------
# The example, run
# ---------------------------------------------------------------------------


@pytest.fixture(scope="class")
def reviewed(workflow_page, workflow_frontend: "FrontendPage", current_server: str) -> Iterator[_Example]:
    """The example as the dataflow of one account, which every scene opens, with
    what CI lacks of it in place."""
    workflow_page.set_viewport_size(INTERACTION_VIEWPORT)
    token = _sign_in(workflow_page, workflow_frontend.base_url, current_server, "west_loop_reviewer")
    with stand_ins_in_place(workflow_page, current_server, token, SPEC):
        yield _Example(current_server, token, _with_tile2net(current_server, token, SPEC))


def _open_as_it_ships(page, base: str, example: _Example) -> None:
    """Open the example with the code it ships with, whatever the scene before
    left in it, and run it. Of all its runs so far, one ran Tile2Net."""
    # Off the canvas first: it can still save on its way out.
    page.goto("about:blank")
    dataflow = f"{example.backend}/api/projects/{example.dataflow}"
    api_json(dataflow, example.token, method="PUT", payload={"spec": SPEC})
    _open_and_run(page, base, example.dataflow, MAP, PLOT)
    nodes = api_json(dataflow, example.token)["spec"]["dataflow"]["nodes"]
    code = next(node["content"] for node in nodes if node["id"] == EDITOR)
    assert _edits_of(code) == _edits_of(SHIPPED), f"the Map Editor opened with edits it does not ship with:\n{code}"

    runs = [api_json(f"{example.backend}/api/runs/{run['id']}", example.token, dataflow=example.dataflow)
            for run in _runs(example.backend, example.token, example.dataflow)]
    ran = [step for run in runs for step in run["steps"]
           if (step["nodeId"], step["role"], step["reusedMadeAt"]) == (SIDEWALKS, "run", None)]
    assert len(ran) == 1, f"Tile2Net ran {len(ran)} times in the example's {len(runs)} runs"


def _measured(example: _Example) -> list[dict]:
    """What the screen says of each tile it measured: the rows that the plot draws."""
    rows = [tile["properties"] for tile in example.output(TILES)["features"]]
    return [row for row in rows if row["unresolved"] == 0]


def _handed_to_the_map(example: _Example) -> dict[str, int]:
    """How many features of each table the last run handed the map, by the name the map reads it by."""
    fixed = {name: len(layer["features"]) for name, layer in _handed_layers(example.output(EDITOR)).items()}
    return {**fixed, "input_2": len(example.output(AREAS)["features"])}


def _ids(lines: list[dict]) -> list[str]:
    """The ids of *lines*, in order."""
    return sorted(line["properties"][KEY] for line in lines)


def _in_the_file(page, tmp_path) -> list[dict]:
    """The lines in the file that the Data Export downloads."""
    frame_nodes(page, [EXPORT])
    name, body = _download(page, EXPORT, tmp_path)
    assert name == "west-loop-network.geojson"
    return json.loads(body)["features"]


def _exported(page, tmp_path) -> list[str]:
    """The ids of the lines in the file that the Data Export downloads, in order."""
    return _ids(_in_the_file(page, tmp_path))


def _commit_the_edits(page) -> None:
    """Commit edits in the Map Editor, which runs it and the three nodes below it."""
    _commit(page, EDITOR, [EDITOR, LINES], [MAP], below=3)


# ---------------------------------------------------------------------------
# The plot
# ---------------------------------------------------------------------------

# The ids of the tiles whose lines a plot draws in a color, in order.
_LINES_IN_JS = """([lines, color]) => [...document.querySelectorAll(lines)]
    .filter((line) => getComputedStyle(line).stroke === color).map((line) => line.__data__.tile_id).sort()"""


def _end_of_a_brush(rows: list[dict], climb: float | None = None) -> tuple[float, float, list[str]]:
    """Where a brush over the high end of AXIS can end: its height, the room it
    has, both as shares of the axis, and the ids of the tiles it holds, two or
    more. It ends halfway between two values of *rows*, and its room is what parts
    it from them. The end with the most is taken.

    With *climb*, a line whose own value lies below the end also passes over it
    beside the axis, to show that a brush holds the lines whose value it covers
    and no line that only passes it. A line on its way up to an axis beside makes
    *climb* of that way within the strip about its axis that a brush is dragged
    in, and the room is then at most what the highest of them stands over the
    end."""
    values = np.array([[row[column] for column in (AXIS, *BESIDE)] for row in rows], float)
    heights = (values - values.min(axis=0)) / np.ptp(values, axis=0)
    order = np.argsort(-heights[:, 0])
    stands, beside = heights[order, 0], heights[order, 1:].max(axis=1)
    ends = (stands[1:-1] + stands[2:]) / 2
    rooms = stands[1:-1] - ends
    if climb is not None:
        reaches = np.maximum(stands, stands + climb * (beside - stands))
        highest_from = np.maximum.accumulate(reaches[::-1])[::-1]
        rooms = np.minimum(rooms, highest_from[2:] - ends)
    last = int(rooms.argmax()) + 1
    return float(ends[last - 1]), float(rooms.max()), sorted(rows[at]["tile_id"] for at in order[:last + 1])


def _axis(page, column: str) -> dict:
    """The strip about the axis of *column* that a brush is dragged in: its box on the page."""
    strip = brush_area(page, f'#autk-grammar-plot-{PLOT} [autkBrushId="{column}"]')
    assert strip, f"the plot has no axis for {column}"
    return strip


def _brush_the_high_end(page, rows: list[dict], *, passed: bool = False) -> list[str]:
    """Drag a brush over the high end of AXIS, up past its top, in the plot of
    *rows*: with *passed*, one that a line it does not hold passes over beside the
    axis (``_end_of_a_brush``). Returns the ids of the tiles it holds."""
    lines = page.locator(PLOTTED)
    expect(lines, "the plot has a line for each tile measured").to_have_count(len(rows), timeout=SHOWN_MS)
    dismiss_toasts(page)
    strip = _axis(page, AXIS)
    climb = strip["width"] / 2 / (_axis(page, BESIDE[1])["x"] - strip["x"])
    end, room, held = _end_of_a_brush(rows, climb if passed else None)
    assert room * strip["height"] >= BRUSH_ROOM, (
        f"no brush on {AXIS} ends clear of the lines' values{', where a line passes it' if passed else ''}: "
        f"the most room is {room * strip['height']:.1f} px, below {held}")
    middle = strip["x"] + strip["width"] / 2
    page.mouse.move(*assert_in_view(page, middle, strip["y"] + (1 - end) * strip["height"], "the brush's lower end"))
    page.mouse.down()
    page.mouse.move(*assert_in_view(page, middle, strip["y"] - 14, "a place above the axis"), steps=12)
    page.mouse.up()
    return held


def _take_the_brush_off(page) -> None:
    """Click AXIS outside the brush that ``_brush_the_high_end`` left on it."""
    frame_nodes(page, [PLOT])
    strip = _axis(page, AXIS)
    page.mouse.click(strip["x"] + strip["width"] / 2, strip["y"] + strip["height"] - 3)


def _are_lit(page, tiles: list[str], rows: list[dict], when: str) -> None:
    """*when*, the map lights *tiles* and no other, and the plot of *rows* the
    lines of those of them that it has."""
    # A pointer left over the map can light the tile under it.
    park_pointer(page, bare=True)
    _drawing(page, MAP, lambda now: _at_rest(now) and _tiles_lit(now) == tiles,
             f"{when}, the map should light {tiles or 'no tile'}")
    lines = sorted({row["tile_id"] for row in rows}.intersection(tiles))
    lit = _wait_for(lambda: page.evaluate(_LINES_IN_JS, [PLOTTED, LIT]), lines, timeout_s=SHOWN_MS / 1000)
    assert lit == lines, f"{when}, the plot lights the lines of {lit}, not of {lines}"


# ---------------------------------------------------------------------------
# The map
# ---------------------------------------------------------------------------


def _from_close(page) -> MapView:
    """What the map shows once the wheel, turned over its middle, brought it to the photo's tiles of zoom CLOSE."""
    frame_nodes(page, [MAP])
    assert_autark_map_drawn(page, MAP, timeout=SHOWN_MS)
    return _at_zoom(page, CLOSE, node=MAP)


def _tile_to_pick(rows: list[dict], view: MapView) -> tuple[Tile, list[str]]:
    """The tile of zoom CLOSE nearest the middle of *view* that holds a tile of
    *rows*, and the ids of the four that a double-click on it takes."""
    across, down = view.tiles(CLOSE)
    middle = across.mean(), down.mean()
    tile = min({Tile(CLOSE, each.x // 2, each.y // 2) for each in (tile_of_id(row["tile_id"]) for row in rows)},
               key=lambda each: math.dist((each.x + 0.5, each.y + 0.5), middle))
    return tile, sorted(Tile(CLOSE + 1, 2 * tile.x + east, 2 * tile.y + south).tile_id
                        for east in (0, 1) for south in (0, 1))


def _line_alone(lines: list[dict], view: MapView) -> tuple[str, tuple[float, float]]:
    """A line of *lines*, in the map's own metres, that a click takes alone: its
    id and its middle. Of the lines whose middle is well inside *view*, it is the
    one whose middle is farthest from every other line."""
    import geopandas as gpd

    network = gpd.GeoDataFrame.from_features(lines)
    middles = network.interpolate(0.5, normalized=True)
    inside = middles[((middles.x - view.x).abs() < 0.3 * view.width * view.metres)
                     & ((middles.y - view.y).abs() < 0.3 * view.height * view.metres)]
    room, at = max(((network.geometry.drop(at).distance(middle).min() / view.metres, at)
                    for at, middle in inside.items()), default=(0, None))
    assert room >= LINE_ROOM, f"of the {len(inside)} lines well inside the map, the one most alone has {room:.1f} px"
    return network[KEY][at], (middles[at].x, middles[at].y)


def _click_the_map(page, x: float, y: float) -> None:
    """Click the map at a point of the page where it shows, with nothing over it."""
    assert page.evaluate(_SHOWN_JS, [_map(MAP), *assert_in_view(page, x, y, "a point of the map")]), (
        f"something lies over the map at {(x, y)}")
    page.mouse.click(x, y)


# ---------------------------------------------------------------------------
# The agent
# ---------------------------------------------------------------------------


def _with_the_fixer(example: _Example) -> Dataflow:
    """The Network Fixer on the canvas of the example, for its account to ask."""
    fixer = Dataflow("", example.backend, None, STEM, AGENT, AGENT_NAME)
    fixer.project_id, fixer.tokens[fixer.owner] = example.dataflow, example.token
    fixer.attach_agent()
    return fixer


def _asked(fixer: Dataflow, page, message: str, *replies: str):
    """The agent's chat once it answered *message* with *replies*, the last of them its words."""
    panel = fixer.ask(page, message, *replies)
    expect(panel.get_by_text(replies[-1], exact=True)).to_be_visible(timeout=SHOWN_MS)
    return panel


def _close_the_chat(panel) -> None:
    panel.get_by_role("button", name="Close chat").click()
    expect(panel).to_be_hidden(timeout=10000)


def _at_the_streets(page) -> MapView:
    """What the map shows once one turn of the wheel brought it from the view it
    opens with to STREETS, at STREETS_ZOOM.

    A turn takes the camera toward the place under the pointer, which stays where
    it is on the canvas, so the pointer goes to the place that both views show at
    the same point. A turn of 500 pixels goes as far as the camera is high."""
    frame_nodes(page, [MAP])
    assert_autark_map_drawn(page, MAP, timeout=SHOWN_MS)
    _drawing(page, MAP, _at_rest, "the map has to draw every tile of the view it opens with")
    now = _standing(page, MAP)
    wanted = MapView.zoomed(STREETS, STREETS_ZOOM, now.width, now.height)
    nearer = 1 - wanted.metres / now.metres
    across, down = (wanted.x - now.x) / now.metres / nearer, (now.y - wanted.y) / now.metres / nearer
    # How high the camera is, in pixels: it sees 45 degrees from the canvas's bottom to its top.
    high = now.height / 2 / math.tan(math.pi / 8)
    canvas = page.locator(_map(MAP)).bounding_box()
    assert canvas, "the map is not on the page"
    at = at_fraction(canvas, (0.5 + across / now.width, 0.5 + down / now.height))
    assert page.evaluate(_SHOWN_JS, [_map(MAP), *at]), f"something lies over the map at {at}"
    page.mouse.move(*at)
    page.mouse.wheel(0, -500 * nearer * math.hypot(high, across, down) / high)
    _drawing(page, MAP, lambda drawn: _at_rest(drawn) and drawn["tiles"]["zoom"] == round(STREETS_ZOOM),
             f"one turn of the wheel has to bring the map to its tiles of zoom {round(STREETS_ZOOM)}")
    return _standing(page, MAP)


def _places_shown(problems: list[dict], view: MapView) -> tuple[list[dict], dict]:
    """Of the places of *problems* that lie well inside *view*, in the check's
    order, those the agent mends and the one it leaves. It mends the first of each
    kind, as many as MENDS says, but none that shares a line with another place it
    names. It leaves the first part cut off from the rest whose lines the check
    names in full."""
    def shown(problem: dict) -> bool:
        across, down = view.pixel(*_from_to("EPSG:4326", "EPSG:3857").transform(*problem["at"]))
        return 0.04 < across / view.width < 0.96 and 0.04 < down / view.height < 0.96

    there = [problem for problem in problems if shown(problem)]
    left = next((each for each in there if each["kind"] == "part" and len(each["lines"]) == each["count"]), None)
    assert left, f"{view} shows no part cut off from the rest: {there}"
    mended, lines = [], set(_lines_to_select([left]))
    for each in there:
        its = set(_lines_to_select([each]))
        if sum(one["kind"] == each["kind"] for one in mended) < MENDS.get(each["kind"], 0) and not its & lines:
            mended.append(each)
            lines |= its
    assert {each["kind"] for each in mended} == MENDS.keys(), f"{view} shows no place to mend of some kind: {there}"
    return mended, left


def _told(answer: dict) -> dict:
    """The numbers in the summary that a check's *answer* has for the user: the
    problems, the lines in them, all the lines, and the problems of each kind
    there is, by what the summary calls it."""
    said = re.search(r"found ([\d,]+) problems in ([\d,]+) of the ([\d,]+) lines \(([^)]+)\)", answer["summary"])
    assert said, answer["summary"]
    problems, in_problems, lines = (int(number.replace(",", "")) for number in said.group(1, 2, 3))
    kinds = {called: int(number.replace(",", "")) for called, number in re.findall(r"([a-z][a-z ]+): ([\d,]+)", said[4])}
    return {"problems": problems, "in problems": in_problems, "lines": lines, "kinds": kinds}


def _fix_of(problem: dict) -> dict:
    """What the agent asks for to mend the place *problem*, by the names the check
    gives its lines: an end moves onto the line it stops short of, two lines are cut
    where they cross, a line gets a corner where others end on it, and the shorter
    of two lines drawn twice goes."""
    fix = {"end": "snap", "touch": "snap", "crossing": "split", "duplicate": "remove"}[problem["kind"]]
    return {"fix": fix, **{name: problem[name] for name in ("line", "to") if name in problem}}


def _lit(page) -> dict[str, list[str]]:
    """What the map lights, by the table it is in: each line by its id."""
    state = page.evaluate(_MAP_STATE_JS, MAP) or {}
    return {table: sorted(str(row.get(KEY)) for row in layer["lit"])
            for table, layer in state.items() if layer["lit"]}


def _network_drawn(page) -> list[str]:
    """The ids of the network's lines that the map draws, in order."""
    drawn = page.evaluate(_DRAWN_PARTS_JS, {"id": MAP, "table": NETWORK, "key": KEY, "part": "f_type"})
    return sorted(line for line, _kind in drawn or [])


def _farthest_off(lines: list[dict], fixes: list[dict]) -> float:
    """How far, in the map's metres, a line of *lines*, in longitude and latitude,
    lies from where *fixes*, edits of the Map Editor, draw it: the most of any line
    they draw."""
    import geopandas as gpd
    from shapely.geometry import shape

    shapes = {fix.get("id") or fix["ids"][0]: shape(fix["geometry"]) for fix in fixes if "geometry" in fix}
    drawn = gpd.GeoSeries(shapes, crs="EPSG:3395")
    there = gpd.GeoDataFrame.from_features(lines, crs="EPSG:4326").set_index(KEY).geometry[drawn.index]
    return float(there.to_crs(drawn.crs).hausdorff_distance(drawn).max())


# ---------------------------------------------------------------------------
# The scenes
# ---------------------------------------------------------------------------


class TestTheSidewalkReview:
    """Each scene opens the dataflow of :func:`reviewed` as it ships."""

    def test_a_brush_in_the_plot_lights_its_tiles_on_the_map_and_a_double_click_there_lights_lines_in_the_plot(
        self, reviewed: _Example, workflow_frontend: "FrontendPage", workflow_page,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, reviewed)
        rows = _measured(reviewed)
        frame_nodes(page, [PLOT, MAP])
        assert_autark_map_drawn(page, MAP, timeout=SHOWN_MS)
        _are_lit(page, _brush_the_high_end(page, rows, passed=True), rows, "once the high end of an axis is brushed")
        save_node_closeup(page, STEM, MAP, test_name="brush", still=True, sweep_toasts=True)

        _take_the_brush_off(page)
        _are_lit(page, [], rows, "once the brush is off")

        view = _from_close(page)
        tile, taken = _tile_to_pick(rows, view)
        for lit, when in ((taken, "after a double-click on the map"), ([], "after another at the same place")):
            _pick(page, tile.metres, view, node=MAP)
            _are_lit(page, lit, rows, when)

    def test_a_finding_drawn_on_the_map_is_there_before_any_run_and_commit_edits_hands_it_on_with_its_words(
        self, reviewed: _Example, workflow_frontend: "FrontendPage", workflow_page, tmp_path,
    ):
        from shapely.geometry import Point, shape

        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, reviewed)
        lines, shown, runs = _exported(page, tmp_path), _handed_to_the_map(reviewed), reviewed.runs()
        # The tiles that a brush lights, which say where to look, stay lit while the finding is drawn and after it.
        # The view the map opens with shows them and the finding together.
        rows = _measured(reviewed)
        frame_nodes(page, [PLOT, MAP])
        brushed = _brush_the_high_end(page, rows)
        _are_lit(page, brushed, rows, "once the high end of an axis is brushed")
        view = _standing(page, MAP)
        words = {"verdict": "Mapping issue", "discrepancy": "Missing or broken", "condition": "Shadows",
                 "observation": "A shadow hides the sidewalk here, and no line follows it.",
                 "tile_id": _tile_to_pick(rows, view)[1][0]}

        frame_nodes(page, [EDITOR, MAP])
        dismiss_toasts(page)
        edit = node_locator(page, EDITOR)
        _open_layer(page, EDITOR, "add", FINDINGS)
        expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "draw", timeout=SHOWN_MS)
        _are_lit(page, brushed, rows, "while Add areas is open")
        canvas = page.locator(_map(MAP)).bounding_box()
        assert canvas, "the map is not on the page"
        for points, corner in enumerate(((0.4, 0.42), (0.6, 0.42), (0.6, 0.58), (0.4, 0.58)), 1):
            _click_the_map(page, *at_fraction(canvas, corner))
            expect(edit.get_by_test_id("interaction-drawn")).to_contain_text(f"{points} point", timeout=SHOWN_MS)
        edit.get_by_test_id("interaction-finish").click()
        form = edit.get_by_test_id("interaction-property-form")
        form.locator(f'input[type="radio"][value="{words["verdict"]}"]').check()
        for name in ("discrepancy", "condition"):
            form.get_by_test_id(f"interaction-field-{name}").select_option(words[name])
        for name in ("observation", "tile_id"):
            form.get_by_test_id(f"interaction-field-{name}").fill(words[name])
        with _shown_throughout(page, MAP, "the finding's add"):
            form.get_by_test_id("interaction-form-submit").click()
            _wait_for_drawn(page, {MAP: {**shown, FINDINGS: shown[FINDINGS] + 1}}, "with a finding drawn")
        assert reviewed.runs() == runs, "the finding ran something before Commit edits"
        _are_lit(page, brushed, rows, "with the finding drawn")
        save_node_closeup(page, STEM, MAP, test_name="finding", still=True, sweep_toasts=True)
        frame_nodes(page, [EDITOR, MAP])
        _back_to_layers(page, EDITOR)
        _are_lit(page, brushed, rows, "once Add areas is closed")
        _take_the_brush_off(page)
        _are_lit(page, [], rows, "once the brush is off")

        _commit_the_edits(page)
        findings = _handed_layers(reviewed.output(EDITOR))[FINDINGS]["features"]
        found = [finding for finding in findings if finding["properties"].items() >= words.items()]
        assert (len(findings), len(found)) == (shown[FINDINGS] + 1, 1), [each["properties"] for each in findings]
        assert shape(found[0]["geometry"]).contains(Point(view.x, view.y)), (
            f"the area handed on, {found[0]['geometry']}, is not the one drawn about {(view.x, view.y)}")
        assert _exported(page, tmp_path) == lines, "the finding changed the lines of the file"

    def test_a_line_taken_out_of_the_network_leaves_the_file_one_shorter_and_undo_puts_it_back(
        self, reviewed: _Example, workflow_frontend: "FrontendPage", workflow_page, tmp_path,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, reviewed)
        lines, shown = _exported(page, tmp_path), _handed_to_the_map(reviewed)
        view = _from_close(page)
        line, middle = _line_alone(_handed_layers(reviewed.output(EDITOR))[NETWORK]["features"], view)

        frame_nodes(page, [EDITOR, MAP])
        dismiss_toasts(page)
        edit = node_locator(page, EDITOR)
        _open_layer(page, EDITOR, "remove", NETWORK)
        expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "select", timeout=SHOWN_MS)
        at = page.evaluate(_SCREEN_AT_JS, {"id": MAP, "xy": list(middle), "by": [0, 0]})
        assert at, "the map does not say where it shows the line"
        _click_the_map(page, at["x"], at["y"])
        expect(edit).to_contain_text("1 line picked.", timeout=SHOWN_MS)
        _wait_for_selection(page, EDITOR, MAP, [line], "a click on a line of the map", KEY)
        edit.get_by_test_id("interaction-remove-picked").click()
        _wait_for_drawn(page, {MAP: {**shown, NETWORK: shown[NETWORK] - 1}}, "with a line taken out")
        _commit_the_edits(page)
        left = _exported(page, tmp_path)
        assert (len(left), left) == (len(lines) - 1, [each for each in lines if each != line])
        save_node_closeup(page, STEM, EDITOR, test_name="line", still=True, sweep_toasts=True)

        edit.get_by_test_id("interaction-undo").click()
        _commit_the_edits(page)
        assert _exported(page, tmp_path) == lines

    def test_a_visitor_with_no_sign_in_sees_what_the_owners_run_kept_and_a_brush_lights_tiles_with_no_run(
        self, reviewed: _Example, workflow_frontend: "FrontendPage", workflow_page, browser, monkeypatch,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, reviewed)
        rows, shown = _measured(reviewed), _handed_to_the_map(reviewed)
        save_dataflow(page)
        # Off the canvas first: it can still save on its way out.
        page.goto("about:blank")
        hosted = _serve_hosted(workflow_frontend, reviewed.backend, monkeypatch)
        visitor = _Visitor(browser, reviewed.backend)

        def shows_the_owners_run() -> None:
            assert_autark_map_drawn(visitor.page, MAP, timeout=SHOWN_MS, attach_as="a visitor's map")
            _wait_for_drawn(visitor.page, {MAP: shown}, "on the dashboard")

        def brushes() -> None:
            _are_lit(visitor.page, _brush_the_high_end(visitor.page, rows), rows, "once a visitor brushed the plot")

        try:
            with photo_service(visitor.page, COOK) as photo:
                visitor.opens(hosted, reviewed.dataflow)
                visitor.waits_for("what the owner's run kept", shows_the_owners_run)
                visitor.waits_for("a visitor's brush", brushes)
                assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()
                assert photo.tiles, "the visitor's map asked for no tile of the photo" + visitor.story()
                save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
        finally:
            visitor.close()

    def test_two_runs_of_the_map_editor_leave_one_output_in_the_data_catalog(
        self, reviewed: _Example, workflow_frontend: "FrontendPage", workflow_page,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, reviewed)
        first = reviewed.steps()[EDITOR]
        frame_nodes(page, [EDITOR])
        _open_tab(page, EDITOR, "output")
        node_locator(page, EDITOR).get_by_label("Use edit 1", exact=True).uncheck()
        _commit_the_edits(page)
        second = reviewed.steps()[EDITOR]
        assert second["reusedMadeAt"] is None, "the Map Editor handed on a kept output, though its edits changed"
        kept = [item for item in _catalog_ids(reviewed.backend, reviewed.token, reviewed.dataflow)
                if item.endswith(f".{EDITOR}")]
        assert len(kept) == 1, f"the Data Catalog lists {kept} for the Map Editor's runs"
        assert [first["installedDatasetId"], second["installedDatasetId"]] == kept * 2
        save_node_closeup(page, STEM, EDITOR, test_name="saved", still=True, sweep_toasts=True)

    def test_the_network_fixer_mends_the_network_in_the_map_editor_and_turns_on_its_save_output(
        self, reviewed: _Example, workflow_frontend: "FrontendPage", workflow_page, tmp_path,
    ):
        page = workflow_page
        _open_as_it_ships(page, workflow_frontend.base_url, reviewed)
        shown = _handed_to_the_map(reviewed)
        shipped = _ids(_handed_layers(reviewed.output(EDITOR))[NETWORK]["features"])
        # The Map Editor's Save output is on in the example, and here the agent is to turn it on.
        frame_nodes(page, [EDITOR])
        saves = node_locator(page, EDITOR).locator(f"input#save-output-{EDITOR}")
        expect(saves).to_be_checked()
        node_locator(page, EDITOR).locator(f"label:has(input#save-output-{EDITOR})").click()
        expect(saves).not_to_be_checked()
        wait_for_changes_kept(page)
        fixer = _with_the_fixer(reviewed)
        view, runs = _at_the_streets(page), reviewed.runs()

        # 1. The agent checks the network, and selects on the map the lines of the places there.
        _asked(fixer, page, "Check the sidewalk network.", _call("network.check", {"nodeId": MAP}), CHECKED)
        before = _answer_read(fixer)
        first = _told(before)
        assert (before["layer"], before["key"], first["lines"]) == (NETWORK, KEY, len(shipped)), before
        there = {"nodeId": MAP, "layer": before["layer"]}
        mended, left = _places_shown(before["problems"], view)
        lines = _lines_to_select([*mended, left])
        panel = _asked(
            fixer, page, "Select the places that you would mend here, and one that you would leave.",
            _call("view.select", {**there, "values": lines}), SELECTED,
        )
        lit = _wait_for(lambda: _lit(page), {NETWORK: lines}, timeout_s=SHOWN_MS / 1000)
        assert lit == {NETWORK: lines}, f"the map lights {lit}, not the lines that the agent selected, {lines}"
        _close_the_chat(panel)
        save_node_closeup(page, STEM, MAP, test_name="selected", still=True, sweep_toasts=True)

        # 2. It mends them in one call: a row for each, and edits of the Map Editor that the map draws before any run.
        why = f"are {left['metres']:g} m from the nearest line, too far to join without a look at the street"
        panel = _asked(
            fixer, page, "Mend them, and leave the part that is cut off.",
            _call("network.fix", {**there, "fixes": [_fix_of(each) for each in mended],
                                  "left": [{"lines": left["lines"], "why": why}]}), FIXED,
        )
        change = f"Change: {len(mended)} fixes in {NAME}"
        card = panel.get_by_role("group", name=change, exact=True)
        rows = [re.compile(rf"\b{each.get('line', each['to'])}\b.*Undo$") for each in mended]
        expect(card.get_by_role("listitem")).to_have_text(rows)
        expect(card).to_contain_text(f"Left as they are: {left['lines'][0]}")
        expect(card).to_contain_text(f"{why}.")
        said = card.get_by_text(re.compile(rf"^\d+ edits in its list, each labelled {AGENT_NAME}\.$")).inner_text()
        own = _edits_of(SHIPPED)[0]
        code, _keywords = _wait_for_count_of_edits(page, EDITOR, len(own) + int(said.split()[0]), "the agent's fixes")
        edits = _edits_of(code)[0]
        fixes = edits[len(own):]
        assert edits[:len(own)] == own, "the fixes changed the edits that the example ships with"
        assert all(fix["label"].startswith(f"{AGENT_NAME}, ") for fix in fixes), fixes
        added = {fix["id"] for fix in fixes if fix["op"] == "add"}
        gone = {line for fix in fixes if fix["op"] == "remove" for line in fix["ids"]}
        network = sorted({*shipped, *added} - gone)
        _wait_for_drawn(page, {MAP: {**shown, NETWORK: len(network)}}, "with the network mended")
        assert _network_drawn(page) == network, "the map does not draw the lines that the fixes leave"
        assert reviewed.runs() == runs, "the fixes ran something before Commit edits"
        card.scroll_into_view_if_needed()
        save_workflow_test_screenshot(page, STEM, test_name="fixes", fit_reactflow=False, sweep_toasts=True,
                                      clip_selector=f'[role="group"][aria-label="{change}"]')

        # 3. It checks again and saves: fewer places of each kind it mended are left, and the Save output is on.
        panel = _asked(
            fixer, page, "Check it again, then save it.", _call("network.check", {"nodeId": MAP}),
            _call("network.fix", {**there, "save": True}), SAVED,
        )
        after = _answer_read(fixer)
        again = _told(after)
        assert again["lines"] == len(network), after
        for kind, called in CALLED.items():
            ended = sum(each["kind"] == kind for each in mended)
            assert again["kinds"].get(called, 0) <= first["kinds"][called] - ended, (
                f"{ended} of kind {kind} were mended: {first['kinds']} before, {again['kinds']} after")
        still = [each for each in after["problems"] for one in mended
                 if (each["kind"], each.get("line"), each.get("to")) == (one["kind"], one.get("line"), one.get("to"))]
        assert not still, f"the check still finds places that the agent mended: {still}"
        expect(panel.locator("[data-curio-network-check]").last).to_contain_text(
            f"Network check: {again['problems']:,} problems in {again['in problems']:,} lines")
        turned_on = panel.get_by_role("group", name=f"Change: Turned on Save output of {NAME}", exact=True)
        expect(turned_on).to_be_visible()
        expect(saves).to_be_checked(timeout=30000)
        _close_the_chat(panel)

        # 4. Commit edits hands the network on the map to the file and, by the node's name, to the Data Catalog.
        _open_tab(page, EDITOR, "output")
        _commit_the_edits(page)
        exported = _in_the_file(page, tmp_path)
        assert _ids(exported) == network == _network_drawn(page), "the file and the map do not hold the same lines"
        off = _farthest_off(exported, fixes)
        assert off < 0.01, f"a line that the agent mended lies {off:.2f} m from there in the file"
        kept = f"{reviewed.backend}/api/datasets/{reviewed.steps()[EDITOR]['installedDatasetId']}"
        assert api_json(kept, reviewed.token)["title"] == NAME
        saved = json.loads(api_json(f"{kept}/download?dataflowId={reviewed.dataflow}", reviewed.token, raw=True))
        assert _ids(_handed_layers(saved)[NETWORK]["features"]) == network, "the Data Catalog holds another network"

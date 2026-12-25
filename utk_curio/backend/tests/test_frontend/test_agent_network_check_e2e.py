"""Playwright E2E: the Network Fixer checks the network of sidewalks an Autark
map draws, and every tab's map lights the lines that do not join.

A loader hands sixteen sidewalks, each named by its ``segment_id``, to a Map
Editor whose one edit is a seventeenth that Ana drew. The Map Editor feeds an
Autark map it is linked to, whose layer is written as a chip,
``[!! input_0:input_0 !!]``, which each tab reads as the table ``input_0``,
and picks the lines by their ``segment_id``. The lines fail to join in five
places: Ana's own stops 2 m short of another, two paths cross with no corner
there, a path ends on a sidewalk with no corner there, a line runs along
another, and two lines are joined to nothing else. Bob, an editor she invited,
has the dataflow open too, and each of them ran it.

Ana asks the Network Fixer. On Curio's scripted model it calls
``network.check`` on the map, then ``view.select`` with the ten lines of those
five places. The answer the model reads says in words what there is to tell her,
and names exactly those lines, Ana's own among them, which the loader does not
hand on. Her chat shows the check's card, a row for each of the five kinds, and
the maps of both tabs light the ten lines and no other, over the badge that says
whose selection it is.

In a second dataflow the lines are roads: an Autark node loads them from an
extract of OpenStreetMap that comes with Curio, and another draws them. South
Racine Avenue crosses the Eisenhower Expressway there, on a bridge. Autark hands
on each road's tags, so the check counts no crossing at the four places where
their lines cross, and says so.

Both fail without a WebGPU adapter, so they run on test-gpu (runner_split.py).
"""

from __future__ import annotations

import json
import re

import pytest
from playwright.sync_api import expect

from .test_agent_view_select_e2e import EDITOR_NAME, OWNER_NAME, Dataflow, _edge, _node, badge_of
from .test_map_edits_e2e import EDIT_TYPE, MAP_TYPE, NOTE, RUN_MS, _assert_framed, _wait_for_lit
from .test_map_network_tools_e2e import _at
from .utils import captured_agent_prompts, require_webgpu, run_all_and_wait, save_node_closeup

pytestmark = pytest.mark.accounts

AGENT, AGENT_NAME = "agent.curio.network-fixer@1", "Network Fixer"
FRAMES = "agent-network-check"
WALKS, EDIT, MAP = "check-walks", "check-edit", "check-map"
#: The map's one layer, as its tab reads the chip it is written as, and the
#: column that names its lines.
LAYER, KEY = "input_0", "segment_id"

#: The sidewalks the loader hands on, by their corners on the grid: a step
#: east is about 41 m and a step north about 44 m.
CORNERS = {
    # Three blocks whose lines all join.
    "w01": ((0, 0), (4, 0)), "w02": ((4, 0), (8, 0)), "w03": ((8, 0), (12, 0)),
    "w04": ((0, 6), (4, 6)), "w05": ((4, 6), (8, 6)), "w06": ((8, 6), (12, 6)),
    "w07": ((0, 0), (0, 6)), "w08": ((4, 0), (4, 3), (4, 6)), "w09": ((8, 0), (8, 6)), "w10": ((12, 0), (12, 6)),
    # Two paths that cross with no corner there.
    "w11": ((4, 0), (8, 6)), "w12": ((4, 6), (8, 0)),
    # A path from a corner of w08 that ends on w07, which has no corner there.
    "w13": ((0, 3), (4, 3)),
    # A line that runs along w04, 0.9 m from it.
    "w14": ((1, 6.02), (3, 6.02)),
    # Two lines that join each other and nothing else.
    "w15": ((5, 8), (8, 8)), "w16": ((8, 8), (11, 8)),
}
LINES = {segment: [_at(*corner) for corner in corners] for segment, corners in CORNERS.items()}
#: The line Ana drew in the Map Editor, from a corner to 2 m short of w10.
DRAWN, DRAWN_LINE = "new-1", [_at(8, 0), _at(11.95, 3)]
#: The lines of the five places, which the agent selects.
WRONG = ["new-1", "w04", "w07", "w10", "w11", "w12", "w13", "w14", "w15", "w16"]
#: The card's rows, one for each kind of problem, and what each counts.
ROWS = {
    "Ends that stop short": 1, "Crossings with no shared corner": 1, "Ends on a line with no corner there": 1,
    "Lines drawn twice": 1, "Parts cut off from the rest": 1,
}

WALKS_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import LineString\n"
    "# Each sidewalk: its segment_id and its corners.\n"
    "lines = {\n"
    + "".join(f"    {segment!r}: {corners!r},\n" for segment, corners in LINES.items())
    + "}\n"
    "return gpd.GeoDataFrame(\n"
    f'    {{"{KEY}": list(lines), "f_type": ["sidewalk"] * len(lines)}},\n'
    "    geometry=[LineString(corners) for corners in lines.values()],\n"
    "    crs=4326,\n"
    ")\n"
)
#: The Map Editor's code as the node writes it for Ana's line.
EDIT_CODE = NOTE + "return curio_edit_features(input_0, [\n    " + json.dumps({
    "op": "add", "id": DRAWN, "geometry": {"type": "LineString", "coordinates": DRAWN_LINE}, "crs": "EPSG:4326",
    "values": {"f_type": "sidewalk"},
}) + f',\n], key="{KEY}", layer="{LAYER}")\n'
MAP_SPEC = json.dumps({"map": {"layerRefs": [
    {"dataRef": "[!! input_0:input_0 !!]", "title": "Sidewalks", "isPick": True, "selectFields": [KEY]},
]}}, indent=2)

#: The second dataflow: the node that loads the roads of a box of the West Loop, and the map of them.
ROADS, ROAD_MAP = "check-roads", "check-road-map"
ROADS_SPEC = json.dumps({"data": [{
    "type": "osm", "pbfFileUrl": "docs/examples/data/west_loop.osm.pbf",
    "queryArea": {"bbox": [-87.6593, 41.8746, -87.6548, 41.8836]},
    "outputTableName": "table_osm", "autoLoadLayers": {"layers": ["roads"]},
}]}, indent=2)
ROAD_MAP_SPEC = json.dumps({"map": {"layerRefs": [
    {"dataRef": "[!! input_0:table_osm_roads !!]", "title": "Roads", "isPick": True, "selectFields": ["osm_id"]},
]}}, indent=2)
#: The card's rows for the roads, and what each counts.
ROAD_ROWS = {
    "Ends that stop short": 0, "Crossings with no shared corner": 0, "Ends on a line with no corner there": 0,
    "Lines drawn twice": 1, "Parts cut off from the rest": 8,
}


def _spec() -> dict:
    """The loader feeding the Map Editor, which feeds the map, the two linked."""
    def node(node_id, node_type, x, content, title):
        return {
            "id": node_id, "type": node_type, "x": x, "y": 0, "content": content, "title": title,
            "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
        }

    def edge(source, target):
        return {"id": f"e-{source}-{target}", "source": source, "target": target,
                "sourceHandle": "out", "targetHandle": "in"}

    return {"dataflow": {
        "name": "The Network Fixer checks a network", "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [
            node(WALKS, "curio.builtin/data-loading", 0, WALKS_CODE, "Sidewalks"),
            node(EDIT, EDIT_TYPE, 700, EDIT_CODE, "Map Editor"),
            node(MAP, MAP_TYPE, 1400, MAP_SPEC, "Sidewalk map"),
        ],
        "edges": [
            edge(WALKS, EDIT), edge(EDIT, MAP),
            {"id": f"i-{EDIT}-{MAP}", "type": "Interaction", "source": EDIT, "target": MAP,
             "sourceHandle": "in/out", "targetHandle": "in/out"},
        ],
    }}


def _roads_spec() -> dict:
    """The Autark node that loads the roads, feeding the map of them."""
    return {"dataflow": {
        "name": "The Network Fixer checks roads", "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [_node(ROADS, MAP_TYPE, 0, 0, ROADS_SPEC), _node(ROAD_MAP, MAP_TYPE, 700, 0, ROAD_MAP_SPEC)],
        "edges": [_edge(ROADS, ROAD_MAP)],
    }}


def _call(tool: str, params: dict) -> str:
    """The model's reply that calls *tool* with *params*, as the fenced protocol carries it."""
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": tool, "params": params}}) + "\n```"


def _answer_read(dataflow) -> dict:
    """What ``network.check`` answered, as the model's next request holds it."""
    frame = "[tool result] network.check: ok\n"
    read = [message["content"] for messages in captured_agent_prompts(dataflow.backend, dataflow=dataflow.project_id)
            for message in messages if str(message.get("content")).startswith(frame)]
    assert read, "the model never read an answer of network.check"
    answer, _end = json.JSONDecoder().raw_decode(read[0][len(frame):])
    return answer


def _lines_to_select(problems: list[dict]) -> list[str]:
    """The lines *problems* name, but not the line a part cut off from the rest is nearest to."""
    named = {line for problem in problems for line in problem.get("lines", [])}
    return sorted(named | {problem[name] for problem in problems for name in ("line", "to")
                           if name in problem and (problem["kind"], name) != ("part", "to")})


@pytest.fixture()
def dataflow(app_frontend, current_server: str, browser):
    opened = Dataflow(app_frontend.base_url, current_server, browser, "network_check", AGENT, AGENT_NAME)
    try:
        yield opened
    finally:
        opened.close()


def test_the_network_fixer_checks_a_network_and_every_tabs_map_lights_its_lines(dataflow):
    ana = dataflow.person(dataflow.owner, OWNER_NAME, spec=_spec())
    dataflow.attach_agent()
    bob = dataflow.person(dataflow.editor, EDITOR_NAME)
    dataflow.invite(dataflow.editor)
    tabs = ((ana, "owner", "Ana's map"), (bob, "editor", "Bob's map"))
    for page, role, whose in tabs:
        dataflow.open(page, role, (WALKS, EDIT, MAP))
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        _assert_framed(page, MAP)
        _wait_for_lit(page, MAP, [], f"{whose}, before anything was selected", LAYER, KEY)

    panel = dataflow.ask(
        ana, "Check the network of sidewalks and select the lines that need work.",
        _call("network.check", {"nodeId": MAP}), _call("view.select", {"nodeId": MAP, "values": WRONG}),
        "The sidewalks do not join in five places, and I selected their ten lines on the map.",
    )

    # The card in Ana's chat counts the places of each kind, and the change below it selects their lines.
    check = panel.locator("[data-curio-network-check]")
    expect(check).to_contain_text(f"Network check: 5 problems in {len(WRONG)} lines", timeout=90000)
    for row, count in ROWS.items():
        expect(check.get_by_role("listitem").filter(has_text=row)).to_have_text(re.compile(rf"{count}$"))
    change = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    expect(change.get_by_text(re.compile(rf"^Selected {len(WRONG)} segments in "))).to_be_visible(timeout=60000)

    # The model read the last results with Ana's edit, and exactly the lines it then selected.
    answer = _answer_read(dataflow)
    assert {key: answer[key] for key in ("nodeId", "layer", "key", "selects")} == {
        "nodeId": MAP, "layer": LAYER, "key": KEY, "selects": KEY}
    assert answer["summary"] == (
        "At a tolerance of 3 m, the check found 5 problems in 10 of the 17 lines (ends that stop short: 1, crossings with "
        "no shared corner: 1, ends on a line with no corner there: 1, lines drawn twice: 1, parts cut off from the rest: "
        "1). Parts cut off from the rest that reach the edge of the data, where the network may go on outside it: 1 of 1. "
        "Checked on the dataflow's last results, with the edits switched on in Map Editor (1).")
    assert _lines_to_select(answer["problems"]) == WRONG, answer["problems"]

    # Both tabs' maps light those lines and no other. Bob's badge also says how
    # many of them his own map holds; Ana's, who asked, says so only when some are missing.
    for page, _role, whose in tabs:
        _wait_for_lit(page, MAP, WRONG, f"{whose}, after the agent's selection", LAYER, KEY)
    for page, held in ((ana, ""), (bob, f", {len(WRONG)} here")):
        expect(badge_of(page, MAP)).to_have_text(
            re.compile(rf"^{AGENT_NAME}, asked by Ana: {len(WRONG)} segments{held}\s*Clear$"), timeout=15000)

    # The chat closed, so nothing of it is over the map.
    panel.get_by_role("button", name="Close chat").click()
    expect(panel).to_be_hidden(timeout=10000)
    save_node_closeup(ana, FRAMES, MAP, test_name="lit-lines", still=True, sweep_toasts=True)


def test_a_street_on_a_bridge_does_not_cross_the_expressway_below_it_in_the_roads_autark_loads(dataflow):
    ana = dataflow.person(dataflow.owner, OWNER_NAME, spec=_roads_spec())
    dataflow.attach_agent()
    dataflow.open(ana, "owner", (ROADS, ROAD_MAP))
    require_webgpu(ana)
    run_all_and_wait(ana, timeout_ms=RUN_MS)
    _assert_framed(ana, ROAD_MAP)

    said = "One road is drawn twice, and eight parts are cut off at the edge of the data."
    panel = dataflow.ask(ana, "Check the roads.", _call("network.check", {"nodeId": ROAD_MAP}), said)
    expect(panel.get_by_text(said, exact=True)).to_be_visible(timeout=90000)

    # Her card counts no crossing.
    check = panel.locator("[data-curio-network-check]")
    expect(check).to_contain_text("Network check: 9 problems in 13 lines")
    for row, count in ROAD_ROWS.items():
        expect(check.get_by_role("listitem").filter(has_text=row)).to_have_text(re.compile(rf"\D{count}$"))

    # The model read the roads by the name and the id Autark gives them, and what their tags set aside.
    answer = _answer_read(dataflow)
    assert {key: answer[key] for key in ("nodeId", "layer", "key", "selects")} == {
        "nodeId": ROAD_MAP, "layer": "table_osm_roads", "key": "osm_id", "selects": "osm_id"}
    assert answer["summary"] == (
        "At a tolerance of 3 m, the check found 9 problems in 13 of the 179 lines (lines drawn twice: 1, parts cut off from "
        "the rest: 8). Not counted, since the two lines are on different levels, such as a bridge over a street, by their "
        "layer, bridge: crossings: 4, ends: 0, lines beside each other: 0. Parts cut off from the rest that reach the edge "
        "of the data, where the network may go on outside it: 8 of 8. Ends near no other line, not at the network's edge: "
        "35. Checked on the dataflow's last results.")

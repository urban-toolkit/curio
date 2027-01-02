import ast
import contextlib
import os
import re
import json
import math
import time
from dataclasses import dataclass
from urllib.parse import quote

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect

from utk_curio.common.tile_grid import Tile

# from .utils import (
    # save_workflow_test_screenshot,
    # get_shared_data_dir,
    # load_dot_data,
    # strip_volatile_keys,
    # execute_workflow_programmatically,
    # dot_data_to_vega_values,
    # save_expected_svg,
    # compare_svg_structure,
# )
from .utils import (
    PROBE_JS,
    wait_for_probe,
    INTERACTION_MIN_CHANGED_PIXELS,
    INTERACTION_RESTORED_RATIO,
    INTERACTION_SHOWN_TIMEOUT_MS,
    INTERACTION_VIEWPORT,
    CLOSEUP_PIXEL_THRESHOLD,
    _compare_images,
    _wait_for_map_tiles,
    _wait_for_no_node_running,
    _wait_for_reactflow_ready,
    assert_autark_drawing_fits,
    assert_autark_map_drawn,
    assert_autark_plot_drawn,
    AUTK_MAP_MIN_FRAMED_SPAN,
    autark_map_framing,
    autark_panes,
    assert_editor_panes_clear_of_markers,
    assert_in_view,
    assert_raster_darkest_in,
    assert_map_legend,
    at_fraction,
    bar_boxes,
    brush_area,
    brush_log,
    brush_mismatches,
    canvas_painted_at_shown_zoom,
    capture_node,
    changed_pixels,
    dismiss_toasts,
    drawing_kept,
    drawing_selector,
    AUTK_PLOT_HIGHLIGHT,
    _LIT_MARKS_JS,
    frame_nodes,
    keep_drawing,
    leave_every_node,
    lit_marks,
    mark_point,
    save_interaction_frame,
    save_node_closeup,
    save_dataflow_and_settle_header,
    save_workflow_test_screenshot,
    assert_vega_canvas_rendered,
    assert_vega_charts_fit,
    assert_vega_plot_holds_under_the_pointer,
    assert_vega_titles_whole,
    assert_vega_node_empty_state,
    load_artifact_as_dict,
    execute_workflow_programmatically,
    snapshot_artifact,
    artifact_differences,
    dump_browser_log,
    node_execution_timeout_ms,
    play_node,
    read_node_error_text,
    tiles_under,
    wait_for_node_capture,
    wait_for_node_done,
    wait_for_node_settled,
    wait_for_node_still,
    wait_for_run_guard_released,
    wait_for_tab_offered,
    watch_brush,
    ZOOMED_OUT,
    zoom_in_on,
)
from .utils import _OUTPUT_ARTIFACT_JS, REPO_ROOT, frame_node, node_locator
from .conftest import WORKFLOW_FILES
from .runner_split import TORCH_RE
from .test_player_linked_by_time_e2e import _KEEP_CANVAS_JS, _SAME_CANVAS_JS, _SEEK_JS
from .test_solve_takes_shipped_maps_e2e import assert_solve_takes_them, maps_below_a_step
from .workflow_spec import NodeSpec, CODE_EDITOR_TYPES, parse_workflow


def _dataflow_of(path) -> dict:
    with open(path, encoding="utf-8") as file:
        return json.load(file)


#: The workflows with a map or a plot whose tables only the output of a step says.
MAPS_BELOW_A_STEP = [os.path.basename(path) for path in WORKFLOW_FILES
                     if maps_below_a_step(_dataflow_of(os.path.join(REPO_ROOT, path)))]

#: Of these, the one whose step hands its map more than Solve reads of an output:
#: downtown Chicago's OpenStreetMap layers, whole.
MORE_THAN_SOLVE_READS = "chicago-loop-layers.json"

#: The canvas's smallest node, by its box: framed alone it is whole, and so is every other.
_SMALLEST_NODE_JS = """() => window.__curio_reactFlow.getNodes()
    .reduce((least, node) => (node.width * node.height < least.width * least.height ? node : least)).id"""

#: The names over charts and maps that run out of the window, on a canvas zoomed out.
_NAMES_PAST_THE_WINDOW_JS = """() => [...document.querySelectorAll('[data-curio-caption-of]')]
    .filter((el) => el.getBoundingClientRect().right > window.innerWidth).map((el) => el.textContent)"""

"""
This test file is to test the loading of workflow files in the frontend.
To watch the browser (see the menu open): run with --headed, e.g.
"""


def test_load_workflow_files(workflow_files):
    """
    This test is to check that the workflow files can be loaded from the /tests folder,
    Test if they have the expected structure (nodes and edges).
    The test will fail if the workflow file has no nodes or edges
    """
    assert len(workflow_files) > 0, f"No workflow files found in folder: {workflow_files}"
    #  assert filenames are unique
    assert len(workflow_files) == len(set(workflow_files)), "Workflow files have duplicate filenames"

    # For each workflow file print the Nodes and Edges count
    for workflow_file in workflow_files:
        with open(workflow_file, "r", encoding="utf-8") as f:
            workflow_data = f.read()
            workflow_data = json.loads(workflow_data)
            print(f"Processing workflow file: {workflow_file}")
            nodes_count = len(workflow_data['dataflow']['nodes'])
            edges_count = len(workflow_data['dataflow']['edges'])

            print(f"{os.path.basename(workflow_file)}: {nodes_count} nodes, {edges_count} edges")
            # Edges are not required: single-node autk-grammar workflows are
            # self-contained and have zero edges by design.
            assert nodes_count > 0, f"Workflow file {workflow_file} has no nodes"



# ---------------------------------------------------------------------------
# Test class
# ---------------------------------------------------------------------------

#: Grammar nodes (VIS_VEGA, AUTK_GRAMMAR) that are *supposed* to have nothing
#: on their canvas, keyed by workflow then node id. A ``None`` reason means the spec compiled and drew a
#: real but markless chart (an empty frame, an all-null geometry column); a
#: string means the spec could not be drawn at all and the node body is expected
#: to say so, using that ``data-curio-node-empty`` reason.
#:
#: A view that draws nothing ends in Error with an ``empty-render`` verdict, so
#: these nodes are expected to error with that verdict, and their canvas or
#: empty-state marker is still checked. Everything not listed here still has to
#: draw and finish Done.
EXPECTED_EMPTY = {
    "13-vega-lite-geometry-columns.json": {
        "5b98d1d6-9332-5fb1-a149-c8f607025a42": "geometry-unresolved",
        "1340a3df-26a8-53db-8de3-dc04db64d6fc": "geometry-ambiguous",
    },
    "14-vega-lite-crs-and-geometry-types.json": {
        "f5626141-f328-514e-be15-779e1cf43cbc": None,  # an empty frame
        "e789669d-c845-5d49-a4ec-ae2212a535ad": None,  # every geometry null
    },
    # The same DataFrame with no geometry column, refused by both grammars.
    "17-autark-geodataframe-maps.json": {
        "08f7511f-03d0-5df3-b25e-1d7fbec33101": "geometry-unresolved",  # Autark
        "dbda2a2f-5ff1-5ce4-a88b-d4599ffa254f": "geometry-unresolved",  # Vega-Lite
    },
}

#: Maps whose drawing covers less of the area they are framed on than
#: ``autark_map_framing`` takes by default, by node id, with the share their
#: drawing still spans. Example 24's height mosaic is framed on its raster,
#: SCOUT's four zoom-16 tiles, like the shadow map on the same grid, but its
#: ground cells are 0 m, which its layer's transfer function draws clear, so
#: only the buildings show: about 54% of the map's height, 9% before the map
#: opened framed (CI run 37559438022). Example 43's view from a place found
#: stands there through a lens of 35 degrees. The view it is framed at is fit
#: for that lens and drawn through a map's own, of 45, so what it draws spans
#: 68% (CI run 52912758956). Example 46's two maps of what a tower changes look
#: at its lot, so they are framed on a line around all they draw with the lot in
#: the middle, and most of that city lies north of it: 69% of the map's height
#: (CI run 52875929798). Example 51's two maps of trip ends are framed on the
#: whole city, the outer parts of which hold few trips and draw in the palest
#: yellow or not at all: what shows is 61% of the map's width (CI run
#: 53025707280). Their cameras then stand over what is asked about.
FRAMED_DRAWING_SPAN = {
    "ebac4811-abcc-50fe-a61a-cc9c9ac8c011": 0.5,
    "standing-view": 0.65,
    "wide-changes": 0.65,
    "slender-changes": 0.65,
    "end-maps": 0.5,
}


@dataclass(frozen=True)
class Interaction:
    """A gesture on one drawn node, and the node it should light up.

    *gesture* is one of:
    - ``hover``, the pointer held over a mark of a Vega chart;
    - ``pick``, a double-click on an Autark map (a pick toggles, so a second
      one on the same spot takes it back);
    - ``brush``, a drag across a Vega interval selection or an Autark plot's
      brush, from ``span[0]`` to ``span[1]`` as fractions of the area the
      marks take.
    The mark is the marked pixel of the source's drawing nearest *at*, given as
    fractions of the part of that drawing in view.

    *min_lit* is the share of an Autark plot's marks a brush on it has to
    light. A brush that lights most of a plot makes its pair's after frames
    far from the before ones, so an interaction that stops reaching fails by
    much more than the budget.
    """
    slug: str
    source: str
    target: str
    gesture: str
    at: tuple = (0.5, 0.5)
    span: tuple = ((0.25, 0.25), (0.75, 0.75))
    min_lit: float = 0.0


GESTURES = ("hover", "pick", "brush")

VEGA_AUTARK_BARS = "node12"
VEGA_AUTARK_MAP = "13d263ce-2e82-4e87-bc69-117b06a8a65b"
EXAMPLE_17_BARS = "dfdcf935-96c9-5dcf-bb44-90376fbafad8"
EXAMPLE_17_MAP = "eb39411d-d742-52c8-93aa-1424997ead25"
EXAMPLE_09_SCATTER = "3334485c-50ad-4adf-9574-45f8a9704860"
EXAMPLE_09_MAP = "6c4aa6a8-45eb-480e-bb3d-3fd54d13325b"
EXAMPLE_08_SCATTER = "niteroi-plot"
EXAMPLE_08_MAP = "niteroi-map"
EXAMPLE_11_HISTOGRAM = "pbf-plot"
EXAMPLE_11_MAP = "pbf-map"
EXAMPLE_40_CHART = "height-chart"
EXAMPLE_40_MAP = "building-map"

#: Map Editor (#662) runs the code its edits are written in behind its own play
#: button, but ``NodeSpec.has_play_button`` is False for it, so the canvas
#: tests play it by its type: example 06's is played and must end Done like
#: any other.
EDIT_FEATURES = "curio.builtin/edit-features"


def _plays(node: NodeSpec) -> bool:
    """Whether the canvas gives *node* a play button that the run clicks."""
    return node.has_play_button or node.type == EDIT_FEATURES


#: The column of its output a node that runs torch says the device it ran on in.
DEVICE_COLUMN = "device"


def _torch_devices(spec, expected_map) -> dict[str, list]:
    """The devices each node of *spec* whose code imports torch says it ran on,
    read from the programmatic run's snapshot of its output; none for a node
    whose output has no device column."""
    devices = {}
    for node in spec.nodes:
        if not TORCH_RE.search(node.content or ""):
            continue
        table = (expected_map.get(node.id) or {}).get("table")
        if table is None or DEVICE_COLUMN not in table.schema.names:
            devices[node.id] = []
            continue
        devices[node.id] = sorted(set(table.column(DEVICE_COLUMN).to_pylist()))
    return devices


def _linked_maps(spec, node_id: str) -> list[str]:
    """The Autark maps the Map Editor node *node_id* feeds on a data edge and is
    linked to by an Interaction edge: the ones it edits on."""
    types = {n.id: n.type for n in spec.nodes}
    fed = {e["target"] for e in spec.edges if e["source"] == node_id and e.get("type") != "Interaction"}
    linked = {
        e["target"] if e["source"] == node_id else e["source"]
        for e in spec.edges if e.get("type") == "Interaction" and node_id in (e["source"], e["target"])
    }
    return sorted(m for m in fed & linked if types.get(m) == "AUTK_GRAMMAR")


def _assert_lever_map_drew(page, spec, node_id: str) -> None:
    """A Map Editor node that ran edits on the Autark map it feeds and is linked
    to: its body names that map and lists the layers it is fed, with no notice
    in their place, and the map drew, before any frame is taken of them."""
    maps = _linked_maps(spec, node_id)
    assert len(maps) == 1, f"Map Editor node {node_id} feeds and is linked to the maps {maps}, not one"
    (map_id,) = maps
    body = page.locator(f'.react-flow__node[data-id="{node_id}"] [data-edit-body="{node_id}"]')
    with contextlib.suppress(PlaywrightTimeoutError):
        body.locator('[data-testid="interaction-layers"]').wait_for(state="attached", timeout=90000)
    linked_to = body.get_attribute("data-edit-map") if body.count() else None
    notices = body.locator("[data-curio-node-empty]").all_inner_texts()
    assert linked_to == map_id, f"Map Editor node {node_id} edits on {linked_to!r}, not the map it is linked to, {map_id}"
    assert body.locator('[data-testid="interaction-layers"]').count() == 1 and not notices, (
        f"Map Editor node {node_id} lists no layers to edit: {notices}"
    )
    assert_autark_map_drawn(page, map_id, timeout=60000, attach_as=f"the map {node_id} edits on")

#: Interactions compared before and after, keyed by workflow, in the order
#: they run. Each frames its two nodes together, so a hover held on one still
#: shows while the other is captured. See ``test_node_interaction``.
INTERACTIONS = {
    # A bar chart and an Autark map, linked through a Data Pool.
    "interaction-vega-autark.json": (
        Interaction("bar-hover", source=VEGA_AUTARK_BARS, target=VEGA_AUTARK_MAP, gesture="hover"),
        Interaction("map-pick", source=VEGA_AUTARK_MAP, target=VEGA_AUTARK_BARS, gesture="pick"),
    ),
    # The same pair joined directly, with no Data Pool between them.
    "17-autark-geodataframe-maps.json": (
        Interaction("bar-hover", source=EXAMPLE_17_BARS, target=EXAMPLE_17_MAP, gesture="hover"),
        Interaction("map-pick", source=EXAMPLE_17_MAP, target=EXAMPLE_17_BARS, gesture="pick"),
    ),
    # A Vega-Lite interval brush on a scatter, and an Autark map, joined directly.
    # A pick lights one point of 6,085, and most tracts' points are in the
    # scatter's dense band, drawn under thousands of others: in a sweep of 80
    # picks across the map, most changed fewer pixels than a gesture has to
    # (CI run 36809892522). This one, near the map's left edge, lights a tract
    # with gt_65 232, right of the band, where its point is alone (50 pixels).
    # The spot moves when the map's size or framing does: once the map kept
    # clear of the port markers (#631), the old spot lit nothing, and a new
    # sweep of 85 picks found the same tract there (CI run 37154691120). Once
    # the map opened framed on all its tracts (#773), a sweep of 97 picks
    # found 15 spots that light a point; this one, upper right, lights 50
    # pixels, as do its two neighbours in the sweep (CI run 37560369552).
    "09-heterogeneous-data-linked-views.json": (
        Interaction("scatter-brush", source=EXAMPLE_09_SCATTER, target=EXAMPLE_09_MAP, gesture="brush"),
        Interaction("map-pick", source=EXAMPLE_09_MAP, target=EXAMPLE_09_SCATTER, gesture="pick",
                    at=(0.76, 0.22)),
    ),
    # Autark to Autark: a histogram brush and a building map, through a pool.
    # No pick the other way: at the pair's 86% zoom a building is a few
    # pixels, so a pick that lands changes 1 to 9 of the map's pixels, and two
    # of six probes landed on none (CI run 36796749223).
    "interaction-autark.json": (
        Interaction("plot-brush", source="ia-plot", target="ia-map", gesture="brush"),
    ),
    # An Autark scatter's 2D brush and an Autark map, joined directly. The
    # roads crowd the right of the plot (intercept 27 to 35 of 0 to 35, most
    # of them above an angle of 0), so the brush spans that crowd across and
    # its upper two thirds down, and has to light at least half the roads. It
    # gets no road pick: a road is a few pixels, and the one point it lights
    # (1 of 8524, CI run 36805909584) hides under the others.
    "08-autark-spatial-join-regression.json": (
        Interaction("scatter-brush", source=EXAMPLE_08_SCATTER, target=EXAMPLE_08_MAP,
                    gesture="brush", span=((0.70, 0.02), (0.995, 0.70)), min_lit=0.5),
    ),
    # Autark to Autark, joined directly with no Data Pool: a building height
    # histogram and the map of those buildings, each in its own node. The brush
    # covers the three lowest bars, where most buildings are, so most of the map
    # lights up. No pick the other way, for interaction-autark's
    # reason: a pick that lands on one building changes a few of the map's pixels.
    "11-autark-pbf-loading.json": (
        Interaction("plot-brush", source=EXAMPLE_11_HISTOGRAM, target=EXAMPLE_11_MAP,
                    gesture="brush", span=((0.02, 0.5), (0.3, 0.5))),
    ),
    # A Vega-Lite bar chart of the Loop's tallest buildings and an Autark map
    # of them in 3D, joined directly and keyed by the buildings' id: a pick on
    # a building turns its bar red. The chart selects on a click, which no
    # gesture here makes; example 40's own test clicks a bar.
    "40-loop-tallest-buildings-linked-views.json": (
        Interaction("map-pick", source=EXAMPLE_40_MAP, target=EXAMPLE_40_CHART, gesture="pick"),
    ),
}


def _linked(spec, a: str, b: str) -> bool:
    """Whether an Interaction edge joins *a* and *b*, directly or through one Data Pool."""
    def ends(edge):
        return {edge["source"], edge["target"]}

    links = [ends(e) for e in spec.edges if e.get("type") == "Interaction"]
    if {a, b} in links:
        return True
    pools = {n.id for n in spec.nodes if n.type == "DATA_POOL"}
    return any({a, pool} in links and {b, pool} in links for pool in pools)


def test_interaction_table_matches_the_dataflows():
    """Every INTERACTIONS step names two drawing nodes of its dataflow that an
    Interaction edge links, and a gesture its source can take, so an edited
    example cannot leave the table pointing at nothing."""
    from .conftest import WORKFLOW_FILES
    from .utils import REPO_ROOT

    paths = {os.path.basename(p): os.path.join(REPO_ROOT, p) for p in WORKFLOW_FILES}
    for workflow, steps in INTERACTIONS.items():
        assert workflow in paths, f"{workflow} is not in conftest.WORKFLOW_FILES, so it never runs"
        spec = parse_workflow(paths[workflow])
        nodes = {n.id: n for n in spec.nodes}
        for step in steps:
            where = f"{workflow} {step.slug}"
            assert step.gesture in GESTURES, f"{where}: unknown gesture {step.gesture!r}"
            for node_id in (step.source, step.target):
                assert node_id in nodes, f"{where}: no node {node_id}"
                assert nodes[node_id].type in ("VIS_VEGA", "AUTK_GRAMMAR"), (
                    f"{where}: {node_id} is a {nodes[node_id].type}, which draws nothing")
            assert _linked(spec, step.source, step.target), (
                f"{where}: no Interaction edge joins {step.source} and {step.target}")
            source = json.loads(nodes[step.source].content or "{}")
            selects = [p.get("select") for p in source.get("params") or []]
            if step.gesture == "pick":
                layers = (source.get("map") or {}).get("layerRefs") or []
                assert any(layer.get("isPick") for layer in layers), (
                    f"{where}: {step.source} has no isPick layer to pick")
            elif step.gesture == "hover":
                ons = [s.get("on") for s in selects if isinstance(s, dict)]
                assert "pointerover" in ons, (
                    f"{where}: {step.source} has no selection made on pointerover")
            else:
                intervals = [s for s in selects
                             if s == "interval" or (isinstance(s, dict) and s.get("type") == "interval")]
                events = (source.get("plot") or {}).get("events") or []
                assert intervals or any(e.startswith("brush") for e in events), (
                    f"{where}: {step.source} has no interval selection or plot brush")


#: How long test_bar_hover_taken_back_when_the_map_draws_late holds the target
#: map's drawing, from just before the double-click that takes the hover back.
#: Framing the pair and the captures before the wait took 12.7 s on a loaded
#: runner (CI run 37728560442), so a wait of 15 s ended 27.7 s into a 30 s hold.
MAP_DRAWING_HELD_MS = 60000

# Holds the drawing of one map canvas: while held, its WebGPU context refuses
# to hand out its texture, so autk-map's frame for that map stops before it
# draws (autk-map catches the refusal) and the layer's changes stay pending.
# The hold ends at the first frame the map asks for once `ms` have passed, so
# it needs no timer. The record of the hold is kept on window.
_HOLD_MAP_DRAWING_JS = """({ canvas, ms }) => {
    const proto = GPUCanvasContext.prototype;
    if (!proto.__curioTakeTexture) {
        proto.__curioTakeTexture = proto.getCurrentTexture;
        proto.getCurrentTexture = function (...args) {
            const hold = window.__curioMapDrawingHold;
            if (hold && !hold.released && this.canvas && this.canvas.id === hold.canvas) {
                if (performance.now() - hold.started < hold.ms) {
                    hold.refused += 1;
                    throw new DOMException('drawing held by the test', 'InvalidStateError');
                }
                hold.released = true;
                hold.heldFor = Math.round(performance.now() - hold.started);
            }
            return proto.__curioTakeTexture.apply(this, args);
        };
    }
    window.__curioMapDrawingHold = { canvas, ms, started: performance.now(), refused: 0, released: false };
}"""

_MAP_DRAWING_HOLD_JS = """() => {
    const hold = window.__curioMapDrawingHold;
    return hold && { ...hold, elapsed: Math.round(performance.now() - hold.started) };
}"""

_UNHOLD_MAP_DRAWING_JS = """() => {
    const proto = GPUCanvasContext.prototype;
    if (proto.__curioTakeTexture) {
        proto.getCurrentTexture = proto.__curioTakeTexture;
        delete proto.__curioTakeTexture;
    }
    window.__curioMapDrawingHold = null;
}"""


#: Example 31, SAM 3 along the SideSeeing walk, and the nodes its own test reads.
EXAMPLE_31 = "31-sideseeing-objects-along-a-walk.json"
WALK_TRACKING = "walk-tracking"
WALK_OVERLAY = "walk-overlay"
WALK_OBJECTS = "walk-objects"
WALK_SWIMLANE = "walk-swimlane"
WALK_POINTS = "walk-points"
WALK_MAP = "walk-map"
WALK_VIDEO = f'.react-flow__node[data-id="{WALK_OVERLAY}"] video'
#: Where the test seeks the overlay to, then back to. CI's stand-in for the
#: walk is 8 s long, and its GPS track's three fixes are 4.5 to 6.7 s in.
WALK_SEEK_S, WALK_SEEK_BACK_S = 7.0, 5.0

#: Example 34, an Autark heatmap of park access, and the nodes its own test reads.
EXAMPLE_34 = "34-autark-park-access-heatmap.json"
PARK_ACCESS_MAP = "park-access-map"
PARK_ACCESS_SHARES = "park-access-shares"
#: The classes of the Python step's table: how many parks are within reach.
PARK_ACCESS_CLASSES = ["none", "1", "2 to 4", "5 to 9", "10 or more"]

#: Examples 36 and 37, Niterói's green share and its park area within reach
#: against its summer heat, the nodes and columns their own tests read, and
#: the file their temperatures come from and the parks 36 sums.
EXAMPLE_36 = "36-autark-green-share-summer-heat.json"
GREEN_HEAT_MAP = "green-heat-map"
GREEN_HEAT_CELLS = "green-heat-cells"
GREEN_HEAT_SCATTER = "green-heat-scatter"
GREEN_SHARE = "green share"
EXAMPLE_37 = "37-autark-park-area-summer-heat.json"
PARK_AREA_MAP = "park-area-map"
PARK_AREA_CELLS = "park-area-cells"
PARK_AREA_SCATTER = "park-area-scatter"
PARK_AREA_WITHIN_500_M = "park area within about 500 m (km²)"
SUMMER_2020_2024 = "summer temperature, 2020 to 2024 (°C)"
NITEROI_SUMMERS = ("docs", "examples", "data", "niteroi_lst_verao_2001_2024.tif")
NITEROI_PARKS = ("docs", "examples", "data", "niteroi_parks.geojson")

#: Example 39, where sidewalk problems cluster in the Loop, and the nodes its
#: own test reads: the Python step that keeps the Loop's problem labels, the
#: data node that bins them into a heatmap, the map of the heatmap and the
#: Python step that lists its cells; the label types the first step keeps, and
#: the columns of the cells' table.
EXAMPLE_39 = "39-autark-sidewalk-problems-heatmap.json"
LOOP_PROBLEMS = "loop-problems"
PROBLEM_HEATMAP = "problem-heatmap"
PROBLEM_MAP = "problem-map"
PROBLEM_CELLS = "problem-cells"
PROBLEM_TYPES = {"NoCurbRamp", "NoSidewalk", "Obstacle", "SurfaceProblem"}
PROBLEM_LABELS = "problem labels within about 100 m"
MEAN_SEVERITY = "mean severity"
#: Project Sidewalk's severity scale, as its API documents a label's severity:
#: "1 (Low), 2 (Medium), or 3 (High)", or none. The labels hold only those.
SEVERITY_SCALE = (1, 3)

#: Example 40, the Loop's tallest buildings in a chart and a map linked by
#: their id, and what its own test reads beside the two views
#: (EXAMPLE_40_CHART, EXAMPLE_40_MAP): the Python step that keeps the
#: buildings at its slider's minimum height, the slider, the column both views
#: select by, and the Data Catalog's file of the buildings the step loads.
EXAMPLE_40 = "40-loop-tallest-buildings-linked-views.json"
TALL_BUILDINGS = "tall-buildings"
MIN_HEIGHT = "min_height"
BUILDING_ID = "building_id"
LOOP_BUILDINGS = ("datasets", "data.scout.loop-buildings@1", "data", "loop-buildings.geojson")

#: Example 33, SAM 3 on the same walk's frames and the walk cut into blocks,
#: and the nodes its own test reads.
EXAMPLE_33 = "33-sideseeing-frames-segments-blocks.json"
FRAME_SEGMENTS = "frame-segments"
FRAMES_ON_WALK = "frames-on-walk"
WALK_CUTS = "walk-cuts"
WALK_BLOCKS = "walk-blocks"
BLOCK_SHARES = "block-shares"
BLOCK_CARDS = "block-cards"
FRAMES_MAP = "frames-map"
BLOCK_VIDEO = f'.react-flow__node[data-id="{BLOCK_CARDS}"] video'
#: Where the test seeks the first block to, then back to, in the block's own
#: time. On CI's stand-ins the walk's three fixes pass West Madison Street's
#: corner 5.7 s in, so the walk is cut once there, and its one block runs to
#: the 8 s clip's end, holding the frame sampled at 6 s.
BLOCK_SEEK_S, BLOCK_SEEK_BACK_S = 1.0, 0.2


def _empty_cell(value) -> bool:
    """Whether a stored cell holds nothing: None, or a float NaN."""
    return value is None or (isinstance(value, float) and math.isnan(value))


def _same_cell(a, b) -> bool:
    """Whether two stored cells hold the same value, an empty one (None or
    NaN) the same as another empty one."""
    return a == b or (_empty_cell(a) and _empty_cell(b))


def _play_name(part: dict) -> str:
    """The name Simple View's card of *part*, a part of a longer file (a row
    with ``t_s``), gives its Play: its name, and where it starts in that
    file, to the millisecond with no trailing zeros, as ImageCardGrid's
    ``playLabel`` says it ("Play video.mp4 from 5.7 s")."""
    start = f"{round(float(part['t_s']), 3):.3f}".rstrip("0").rstrip(".")
    return f"Play {part['name']} from {start} s"


# Keeps each Vega view by the element it draws in, from the next view built
# on (as test_scenario_inputs_e2e.py's init script does at a page's start).
_KEEP_VEGA_VIEWS_JS = """() => {
    const module = window.__curio_vega;
    if (!module || !module.View) return false;
    if (!module.View.prototype.__curioKeepsViews) {
        const initialize = module.View.prototype.initialize;
        module.View.prototype.initialize = function (element, ...rest) {
            const id = typeof element === "string" ? element.replace(/^#/, "") : element && element.id;
            if (id) (window.__curioVegaViews = window.__curioVegaViews || {})[id] = this;
            return initialize.call(this, element, ...rest);
        };
        module.View.prototype.__curioKeepsViews = true;
    }
    return true;
}"""

# The object ids of the bars a Vega-Lite chart lights: its rows flagged
# `interacted`, which its color condition reads.
_VEGA_LIT_IDS_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    return view.data("input_0").filter((t) => t.interacted === "1").map((t) => t.object_id);
}"""

# The t_s of the features an Autark map lights on the layer that picks, as
# autk-map holds the layer (adapters/node/autkMapState.ts).
_MAP_LIT_T_S_JS = """async (id) => {
    const state = window.__curio_mapState ? await window.__curio_mapState(id) : null;
    if (!state) return null;
    const picks = Object.values(state).filter((table) => table.pick);
    if (picks.length !== 1) return { picks: picks.length };
    return { lit: picks[0].lit.map((p) => p.t_s), drawn: picks[0].drawn };
}"""

# The values of *key* of the rows a Vega-Lite chart lights: its rows flagged
# `interacted`, which its color condition reads.
_VEGA_LIT_KEYS_JS = """([id, key]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    return view.data("input_0").filter((t) => t.interacted === "1").map((t) => t[key]);
}"""

# The values of *key* of the features an Autark map lights on the layer that
# picks, as autk-map holds the layer (adapters/node/autkMapState.ts).
_MAP_LIT_KEYS_JS = """async ([id, key]) => {
    const state = window.__curio_mapState ? await window.__curio_mapState(id) : null;
    if (!state) return null;
    const picks = Object.values(state).filter((table) => table.pick);
    if (picks.length !== 1) return { picks: picks.length };
    return { lit: picks[0].lit.map((p) => p[key]) };
}"""

# The middle of the mark of a Vega-Lite chart whose row holds *value* in *key*,
# a bar or a cell unless *type* names another mark, such as a "symbol", in
# window coordinates, from the chart's view as it lays the chart out now,
# as _VEGA_POINTER_PATH_JS (utils/node_drawings.py) places a mark: an item's
# bounds are in its group's coordinates, and the canvas draws the root group
# at the view's origin plus its padding, scaled as the canvas is. Null while
# the chart draws no such mark.
_VEGA_MARK_MIDDLE_JS = """([id, key, value, type = "rect"]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    const canvas = document.querySelector(`#vega${id} canvas`);
    if (!view || !canvas || !canvas.offsetWidth || !canvas.offsetHeight) return null;
    const box = canvas.getBoundingClientRect();
    const sx = box.width / canvas.offsetWidth, sy = box.height / canvas.offsetHeight;
    const pad = view.padding(), origin = view.origin();
    let middle = null;
    const visit = (mark, dx, dy) => {
        if (!mark || middle) return;
        if (mark.marktype === type && mark.role === "mark") {
            const item = (mark.items || []).find((it) => it.datum && String(it.datum[key]) === String(value));
            const b = item && item.bounds;
            if (b && b.x2 > b.x1 && b.y2 > b.y1) {
                middle = [box.left + (pad.left + origin[0] + dx + (b.x1 + b.x2) / 2) * sx,
                          box.top + (pad.top + origin[1] + dy + (b.y1 + b.y2) / 2) * sy];
            }
            return;
        }
        if (mark.marktype === "group") {
            for (const group of mark.items || []) {
                for (const child of group.items || []) visit(child, dx + (group.x || 0), dy + (group.y || 0));
            }
        }
    };
    visit(view.scenegraph().root, 0, 0);
    return middle;
}"""

# How many points a scatter draws under its brush, the interval select *select*,
# how many of those are red, and how many red points it draws beyond the brush.
# No point is under a brush that is not drawn.
_BRUSHED_AND_RED_POINTS_JS = """([id, select]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    const ranges = Object.entries(view.signal(select) || {});
    const isUnder = (row) => ranges.length > 0 && ranges.every(
        ([field, ends]) => row[field] >= Math.min(...ends) && row[field] <= Math.max(...ends));
    const seen = { under: 0, red_under: 0, red_beyond: 0 };
    const visit = (mark) => {
        if (mark.marktype === "group") {
            for (const group of mark.items || []) (group.items || []).forEach(visit);
        } else if (mark.marktype === "symbol" && mark.role === "mark") {
            for (const point of mark.items || []) {
                const under = isUnder(point.datum), red = point.stroke === "red";
                if (under) seen.under += 1;
                if (red) seen[under ? "red_under" : "red_beyond"] += 1;
            }
        }
    };
    visit(view.scenegraph().root);
    return seen;
}"""

# Whether the element at a point of the window is the one *selector* names,
# so a click there reaches it.
_ON_TOP_JS = "([selector, x, y]) => document.elementFromPoint(x, y) === document.querySelector(selector)"

# Where the overlay's player stands, and what it plays.
_PLAYER_JS = """(selector) => {
    const video = document.querySelector(selector);
    return video && { src: video.currentSrc, readyState: video.readyState, duration: video.duration };
}"""


def _stored_rows(page, node_id: str, key: str | None = None) -> list[dict]:
    """The rows of *node_id*'s saved output as the sandbox stores them: a
    table's, or a layer's features' properties; of a dict of frames, those of
    the frame under *key*."""
    artifact = page.evaluate(_OUTPUT_ARTIFACT_JS, node_id)
    assert artifact, f"{node_id} shows no saved output"
    stored = load_artifact_as_dict(artifact)
    if key is not None:
        assert stored["dataType"] == "dict" and key in stored["data"], (
            f"{node_id} saved a {stored['dataType']} with no {key!r}")
        stored = stored["data"][key]
    data = stored["data"]
    if stored["dataType"] == "geodataframe":
        return [feature["properties"] for feature in data["features"]]
    assert stored["dataType"] == "dataframe", f"{node_id} saved a {stored['dataType']}"
    columns = {name: list(values.values()) if isinstance(values, dict) else list(values)
               for name, values in data.items()}
    count = len(next(iter(columns.values()), []))
    return [{name: values[index] for name, values in columns.items()} for index in range(count)]


def _niteroi_summers_of(cells: list[dict]):
    """The 2020 to 2024 summer temperatures of examples 36's and 37's cells on
    Niterói's land, as an array, once each is checked against the GeoTIFF the
    data node loads: about 140 cells of its 330, each the mean of the file's
    bands 20 to 24 at its row and column, to the hundredth."""
    import numpy as np
    import rasterio

    from .utils import REPO_ROOT

    assert 100 <= len(cells) <= 220, len(cells)
    with rasterio.open(os.path.join(REPO_ROOT, *NITEROI_SUMMERS)) as tif:
        summers = tif.read([20, 21, 22, 23, 24]).mean(axis=0)
    for cell in cells:
        expected = float(summers[int(cell["row"]), int(cell["column"])])
        assert abs(cell[SUMMER_2020_2024] - expected) <= 0.006, (cell, expected)
    return np.array([cell[SUMMER_2020_2024] for cell in cells], dtype=float)


def _assert_scatter_holds_under_the_pointer(page, node_id: str, where: str) -> None:
    """The scatter of examples 36 and 37 keeps its size while the pointer
    moves over it, and shows its titles whole.

    Its y title, "Mean summer surface temperature, 2020 to 2024 (°C)", and its
    title are longer than the plot of a node's default box. A fitted chart is
    laid out again on every update, a hover among them, and its titles once
    stuck out past the plot and took their room from it at each layout: the
    chart shrank under the pointer, move after move. A fitted chart's titles
    are now limited to its plot, and the example gives its scatter a box that
    holds them whole. Its view is kept from the page's start
    (``KEEP_VEGA_VIEWS_INIT``, in ``workflow_page``)."""
    frame_nodes(page, [node_id])
    dismiss_toasts(page)
    assert_vega_plot_holds_under_the_pointer(page, node_id, where)
    assert_vega_titles_whole(page, where, [node_id])


def _code_settings(spec, node_id: str) -> dict:
    """A node's settings, by name: its widgets' values, which a run writes in
    for their chips, and the constants its code tab sets at its top."""
    from utk_curio.backend.app.execution.code_references import REFERENCE_RE, effective_value

    node = next(node for node in spec.nodes if node.id == node_id)
    code = REFERENCE_RE.sub("None", node.content)
    body = ast.parse("def node(input_0):\n" + "\n".join("    " + line for line in code.splitlines())).body[0].body
    return {
        **{widget["name"]: effective_value(widget) for widget in node.widgets},
        **{
            statement.targets[0].id: ast.literal_eval(statement.value)
            for statement in body if isinstance(statement, ast.Assign) and isinstance(statement.targets[0], ast.Name)
        },
    }


def _wait_until(page, read, expected, what: str, timeout_ms: int = 30000):
    """Read *read()* until it gives *expected*, or fail naming *what*."""
    deadline = time.monotonic() + timeout_ms / 1000
    found = read()
    while found != expected and time.monotonic() < deadline:
        page.wait_for_timeout(200)
        found = read()
    assert found == expected, f"{what}: {found!r}, not {expected!r}"


class TestWorkflowCanvas:
    """End-to-end checks for each workflow loaded into the ReactFlow canvas.

    The class-scoped ``loaded_workflow`` fixture uploads the workflow once.
    All five test methods share the same browser page and parsed spec
    via ``self.page`` and ``self.spec``.
    """

    # -- helpers -----------------------------------------------------------

    def _node_locator(self, node: NodeSpec):
        """Return a Playwright ``Locator`` for a ReactFlow node element."""
        return self.page.locator(f'.react-flow__node[data-id="{node.id}"]')

    def _save_screenshot(self, request):
        """Persist canvas screenshot (see ``save_workflow_test_screenshot``)
        and dump the captured browser console/pageerror log alongside it.

        The browser log is the only window into autk's caught exceptions
        (autkBehaviorFactory swallows them into React state without ever
        calling ``console.error``), so we always write it, not just on
        failure, while we're debugging the rendering issue.

        The dataflow is saved first, once no node is running, and the frame
        waits for the header to show that save: the save icon, the automatic
        category chips and the Data Catalog count only change when a save
        lands (issue #584).
        """
        _wait_for_no_node_running(self.page)
        save_dataflow_and_settle_header(self.page)
        save_workflow_test_screenshot(
            self.page,
            self.spec.filepath,
            test_name=request.function.__name__,
            # Expected-empty views leave an error toast each; keep them out of
            # the capture.
            sweep_toasts=bool(self._expected_empty()),
        )
        log_entries = getattr(self.page, "_curio_browser_log", None) or []
        autk_errors = getattr(self.__class__, "_autk_error_texts", None) or {}
        webgpu_diag = getattr(self.page, "_curio_webgpu_diagnostics", None) or \
            getattr(self.__class__, "_webgpu_diagnostics_cache", None)
        if log_entries or autk_errors or webgpu_diag:
            dump_browser_log(
                self.spec.filepath,
                request.function.__name__,
                list(log_entries),
                autk_errors=dict(autk_errors),
                webgpu_diagnostics=webgpu_diag,
            )

    # AUTK_GRAMMAR nodes render via WebGPU when they carry a map/plot. The data
    # section runs in the backend sandbox (autk-db over local PBF). There is no
    # WebGPU tolerance: an autk node that errors is a hard failure. The browser
    # must provide WebGPU (the parent ``tests/conftest.py`` points
    # ``executable_path`` at system Chrome precisely so it does).
    _WEBGPU_DIAGNOSTIC_TYPES = {"AUTK_GRAMMAR"}

    def _webgpu_diagnostics(self) -> dict:
        """Return a verbose dump of the browser's WebGPU state — adapter
        info, features, fallback flag, and the result of actually creating
        a device. Cached on the class so it runs once per browser session.

        Purely diagnostic: it distinguishes *no adapter* from *adapter exists
        but device creation fails* — both surface as AUTK Errors but need
        different fixes. We log this dict once per session and attach it to
        the failure dump so the failure mode is visible in pytest output.
        """
        cached = getattr(self.__class__, "_webgpu_diagnostics_cache", None)
        if cached is not None:
            return cached
        try:
            wait_for_probe(self.page)
            diagnostics = self.page.evaluate(
                """async () => {
                    const out = {
                        userAgent: navigator.userAgent,
                        url: location.href,
                        isSecureContext: window.isSecureContext,
                        hasNavigatorGpu: !!navigator.gpu,
                    };
                    if (!navigator.gpu) return out;
                    try {
                        // Asked by the app's own probe (utils/webgpu.py), which
                        // waits for a drawn frame and asks again after a null;
                        // then once more for the adapter's details.
                        const probed = await (PROBE_JS)();
                        out.adapterFrame = probed.frame;
                        out.adapterAnswers = probed.answers;
                        const adapter = probed.adapter ? await navigator.gpu.requestAdapter() : null;
                        if (!adapter) {
                            out.adapter = null;
                            if (probed.adapter) out.adapterAnswers.push("null when asked again for its details");
                            return out;
                        }
                        // Prefer the synchronous `adapter.info` property
                        // (populated in current Chrome); fall back to the
                        // deprecated requestAdapterInfo() for older builds.
                        let info = adapter.info || null;
                        if (!info) {
                            try {
                                info = adapter.requestAdapterInfo
                                    ? await adapter.requestAdapterInfo()
                                    : null;
                            } catch (e) { info = { error: String(e) }; }
                        }
                        out.adapter = {
                            info: info ? {
                                vendor: info.vendor,
                                architecture: info.architecture,
                                device: info.device,
                                description: info.description,
                            } : null,
                            features: [...adapter.features],
                            isFallbackAdapter: adapter.isFallbackAdapter,
                        };
                        try {
                            const device = await adapter.requestDevice();
                            out.device = { ok: !!device };
                        } catch (e) {
                            out.device = { error: String(e) };
                        }
                    } catch (e) {
                        out.requestAdapterError = String(e);
                    }
                    return out;
                }""".replace("PROBE_JS", PROBE_JS),
            )
        except Exception as exc:
            diagnostics = {"probeError": str(exc)}
        self.__class__._webgpu_diagnostics_cache = diagnostics
        # Log once per session so pytest -s shows it in the test output AND
        # also persist it to disk so it ends up in the browser_log.txt file
        # (pytest stdout is easy to lose; the on-disk file always shows up).
        if not getattr(self.__class__, "_webgpu_diagnostics_logged", False):
            print(f"\n[webgpu-diagnostics] {json.dumps(diagnostics, indent=2)}")
            self.__class__._webgpu_diagnostics_logged = True
            # Stash on the page so dump_browser_log can include it.
            self.page._curio_webgpu_diagnostics = diagnostics  # type: ignore[attr-defined]
        self._assert_hardware_webgpu(diagnostics)
        return diagnostics

    @staticmethod
    def _assert_hardware_webgpu(diagnostics: dict) -> None:
        """When ``CURIO_REQUIRE_HARDWARE_WEBGPU=1`` (the self-hosted GPU
        runner), fail fast if the browser did not get a *real hardware*
        WebGPU adapter — so a misconfigured runner (e.g. a stray
        ``VK_ICD_FILENAMES`` pinning Mesa lavapipe, or a missing NVIDIA Vulkan
        ICD) can't silently run the 06/07 compute examples on software and
        pass for the wrong reason. The hardware launch path
        (``CURIO_WEBGPU_BACKEND=hardware``) passes no SwiftShader flag, so a
        GPU-less host yields a *null* adapter here rather than a software one.
        """
        if os.environ.get("CURIO_REQUIRE_HARDWARE_WEBGPU") != "1":
            return
        adapter = diagnostics.get("adapter")
        info = (adapter or {}).get("info") or {}
        desc = " ".join(
            str(info.get(k, "")) for k in ("vendor", "architecture", "device", "description")
        ).lower()
        is_software = any(s in desc for s in ("llvmpipe", "swiftshader", "lavapipe", "software"))
        device = diagnostics.get("device")
        device_ok = isinstance(device, dict) and device.get("ok") is True
        dump = json.dumps(diagnostics)
        assert adapter is not None, (
            "CURIO_REQUIRE_HARDWARE_WEBGPU=1 but requestAdapter() returned no adapter "
            f"(WebGPU unavailable on the GPU runner). Diagnostics: {dump}"
        )
        assert adapter.get("isFallbackAdapter") is not True, (
            "CURIO_REQUIRE_HARDWARE_WEBGPU=1 but the WebGPU adapter is a software "
            f"fallback (isFallbackAdapter=true). Diagnostics: {dump}"
        )
        assert not is_software, (
            "CURIO_REQUIRE_HARDWARE_WEBGPU=1 but the WebGPU adapter looks like a software "
            f"renderer ({desc!r}). Ensure VK_ICD_FILENAMES is unset and the NVIDIA Vulkan "
            f"ICD is installed. Diagnostics: {dump}"
        )
        assert device_ok, (
            "CURIO_REQUIRE_HARDWARE_WEBGPU=1 but requestDevice() did not succeed. "
            f"Diagnostics: {dump}"
        )

    def _read_code_node_error_text(self, node_el) -> str | None:
        """See ``utils.read_node_error_text``. Kept as a method because
        ``_capture_autk_error`` and the failure paths below read better
        alongside the other ``self._`` diagnostics."""
        return read_node_error_text(node_el)

    def _capture_autk_error(self, node, node_el) -> None:
        """Print the autk error text to pytest output and stash it on the
        class so the post-test screenshot helper can include it in the
        browser log file.

        Grammar nodes have no readable error tab (the behavior's catch only
        toasts and sets node state), so the literal err.message reaches us via
        the ``console.error('[autk-grammar] node error: …')`` the behavior
        emits — scan the captured browser console for it as well.
        """
        text = self._read_code_node_error_text(node_el)
        if not text:
            log_entries = getattr(self.page, "_curio_browser_log", None) or []
            console_errors = [
                e.get("text", "") for e in log_entries
                if e.get("type") == "error" or e.get("kind") == "pageerror"
            ]
            if console_errors:
                text = " | ".join(console_errors[-5:])
        store = getattr(self.__class__, "_autk_error_texts", None)
        if store is None:
            store = {}
            self.__class__._autk_error_texts = store
        store[node.id] = text or "(could not read error tab)"
        print(
            f"\n[autk-error] node {node.id} ({node.type}): "
            f"{text or '(could not read error tab)'}"
        )

    def _expected_empty(self) -> dict:
        """This workflow's ``EXPECTED_EMPTY`` entries, keyed by node id."""
        return EXPECTED_EMPTY.get(os.path.basename(self.spec.filepath), {})

    def _drawing_autark_nodes(self) -> list[NodeSpec]:
        """The Autark nodes whose grammar draws a map or a plot.

        Read from the spec, not the page, so a node that never created its
        canvas is still on the list. A spec is read as a run reads it, its
        references resolved: one that places a widget as a value
        (``"height_factor": [!! height_factor !!]``) is not JSON until then.
        """
        drawing = []
        for node in self.spec.nodes:
            if node.type != "AUTK_GRAMMAR" or node.id in self._expected_empty():
                continue
            grammar = json.loads(self.spec.node_code(node, "json") if node.content else "{}")
            if "map" in grammar or "plot" in grammar:
                drawing.append(node)
        return drawing

    def _autark_views(self, node: NodeSpec, kind: str) -> range:
        """The places of the maps (*kind* ``map``) or plots (``plot``) an Autark
        node's document names: one for one written as an object, each of a
        list."""
        grammar = json.loads(self.spec.node_code(node, "json") if node.content else "{}")
        if kind not in grammar:
            return range(0)
        return range(len(grammar[kind])) if isinstance(grammar[kind], list) else range(1)

    def _photo_tiles_under(self, node: NodeSpec, view: int) -> list[Tile]:
        """See ``utils.tiles_under``, of map number *view* of an Autark node."""
        maps = json.loads(self.spec.node_code(node, "json"))["map"]
        with open(self.spec.filepath, encoding="utf-8") as handle:
            return tiles_under(json.load(handle), maps[view] if isinstance(maps, list) else maps)

    def _closeup_nodes(self) -> list[NodeSpec]:
        """The nodes compared on their own, up close, after the run: each
        Autark map or plot (``_drawing_autark_nodes``), then each Vega-Lite
        chart, in spec order. A chart that is supposed to have nothing on its
        canvas (``EXPECTED_EMPTY``) is left out, as such a map is."""
        return self._drawing_autark_nodes() + [
            node for node in self.spec.nodes
            if node.type == "VIS_VEGA" and node.id not in self._expected_empty()
        ]

    def _node_execution_timeout_ms(self, node: NodeSpec) -> int:
        """See ``utils.node_execution_timeout_ms``."""
        return node_execution_timeout_ms(node.type)

    def _execute_all_playable_nodes(self):
        """Click *play* on every node that has a play button (topological order)
        and wait for each to finish.  Skips if already executed for the
        current workflow (guards against repeated calls across tests that
        share the same class-scoped page)."""
        if getattr(self.__class__, '_executed_workflow', None) == self.spec.filepath:
            return
        # Where this workflow's run starts in the page's console log, which
        # the class's workflows share.
        self.__class__._run_log_start = len(getattr(self.page, "_curio_browser_log", None) or [])
        # Fire WebGPU diagnostics once per session for any autk-grammar
        # workflow so the adapter/device dump is in the log whether or not a
        # node later errors. Diagnostic only — there is no tolerance; an autk
        # node that errors fails the test. The probe is cached on the class.
        if any(n.type in self._WEBGPU_DIAGNOSTIC_TYPES for n in self.spec.nodes):
            self._webgpu_diagnostics()
        # Give React a chance to bind onClick handlers on every play button
        # before we start firing clicks. ``loaded_workflow`` only waits for
        # node count, not for handler attachment, so without this settle the
        # very first ``play_btn.click(force=True)`` of the workflow is
        # occasionally dropped on the floor.
        try:
            self.page.locator("svg.fa-circle-play").first.wait_for(state="visible", timeout=5000)
        except PlaywrightTimeoutError:
            pass  # all-passive workflow — no play buttons present
        for node in self.spec.topo_sorted_nodes():
            node_el = self._node_locator(node)
            node_el.scroll_into_view_if_needed()

            # if Pool node, wait for its data table to show
            if node.type == "DATA_POOL":
                zoom_in_on(self.page, node.id)
                data_table = node_el.locator("td.MuiTableCell-root")
                # The pool shows data from an upstream node; for autk-grammar
                # examples that data section parses city-scale PBFs server-side,
                # which can run well past the default 30s on a busy host.
                # Env-tunable so the GPU runner can grant a larger budget.
                data_table.first.wait_for(
                    state="visible",
                    timeout=int(os.environ.get("CURIO_E2E_DATAPOOL_TIMEOUT_MS", "30000")),
                )
                assert data_table.count() >= 1, (
                    f"DataPool node {node.id} ({node.type}) is missing its "
                    f"data table"
                )

            if not _plays(node):
                continue

            play_node(self.page, node.id)

            if node.id in self._expected_empty():
                status = wait_for_node_settled(self.page, node.id, node_type=node.type)
                detail = read_node_error_text(node_el) or ""
                assert status == "error" and detail.startswith("rendered nothing"), (
                    f"Node {node.id} ({node.type}): expected an empty-render "
                    f"verdict, got {status!r}: {detail}"
                )
                wait_for_run_guard_released(
                    self.page, timeout_ms=node_execution_timeout_ms("AUTK_GRAMMAR")
                )
                continue

            # Wait for success, or fail with the node's own error text. A
            # node that never settles is a hard timeout failure - there is
            # no tolerance and no retry (all data is local/deterministic).
            try:
                wait_for_node_done(self.page, node.id, node_type=node.type)
            except AssertionError:
                # Capture the autk Error tab text (and the once-per-session
                # WebGPU diagnostics) so the failure dump shows the literal
                # err.message — the usual reason an autk node fails.
                if node.type == "AUTK_GRAMMAR":
                    self._capture_autk_error(node, node_el)
                raise
            # Play also re-ran this node's stale ancestors, and a node that
            # already showed Done settles before that run reaches it. Wait for
            # the run itself, so the next node and the checks after this loop
            # see the chain finished.
            wait_for_run_guard_released(
                self.page, timeout_ms=node_execution_timeout_ms("AUTK_GRAMMAR")
            )

            # verify the inline output area shows a Jupyter-style counter.
            # Grammar nodes (VIS_VEGA / AUTK_GRAMMAR) render their result via a
            # ``contentComponent`` / output tab rather than the inline code
            # counter, so this only applies to "code" category nodes (their
            # success is already proven by the status attribute above).
            if node.category == "code":
                zoom_in_on(self.page, node.id)
                # A loader with a menu opens on its Widgets tab, and its output
                # shows on its Code tab, which test_node_type_and_content
                # leaves open when it runs first.
                code_tab = node_el.locator('.nav-link[data-rr-ui-event-key="code"]')
                if node.type in CODE_EDITOR_TYPES and "active" not in (code_tab.get_attribute("class") or ""):
                    # On the tab itself: a forced click can land on the tool rail over it.
                    code_tab.dispatch_event("click")
                output_area = node_el.locator("[data-curio-node-output]").filter(
                    has_text=re.compile(r"\[\d+\]:")
                ).first
                output_area.wait_for(state="visible", timeout=10000)
        self.__class__._executed_workflow = self.spec.filepath

    # -- 1. Node & edge counts --------------------------------------------

    def test_node_and_edge_count(self, loaded_workflow, request):
        """The canvas must contain the exact number of nodes and edges
        declared in the workflow JSON."""
        # Guard against a brief React re-render cycle after workflow upload
        self.page.wait_for_function(
            f"document.querySelectorAll('.react-flow__node').length >= {self.spec.nodes_count}",
            timeout=15000,
        )
        node_els = self.page.locator(".react-flow__node")
        edge_els = self.page.locator(".react-flow__edge")

        wf_name = os.path.basename(self.spec.filepath)
        assert node_els.count() == self.spec.nodes_count, (
            f"[{wf_name}] Expected {self.spec.nodes_count} nodes, "
            f"found {node_els.count()}"
        )
        assert edge_els.count() == self.spec.edges_count, (
            f"[{wf_name}] Expected {self.spec.edges_count} edges, "
            f"found {edge_els.count()}"
        )
        # self._save_screenshot(request)

    # -- 2. Node positions (relative ordering) -----------------------------

    def test_node_positions(self, loaded_workflow, request):
        """Every node must be rendered on the canvas, and relative
        x-positions from the JSON specification must be preserved
        (``fitView`` rescales but keeps the layout)."""
        self.page.wait_for_function(
            f"document.querySelectorAll('.react-flow__node').length >= {self.spec.nodes_count}",
            timeout=15000,
        )
        # Every box from one frame, after the view has settled. The app fits
        # the view on a timer after a load, and boxes read one by one could
        # straddle that fit: the first node measured under the identity
        # transform, the next after it, which reorders nodes that are in
        # order. Only a slower machine hit the window (ubuntu-latest did).
        _wait_for_reactflow_ready(self.page)
        boxes = self.page.evaluate(
            """() => [...document.querySelectorAll('.react-flow__node')].map((el) => {
                const r = el.getBoundingClientRect();
                return [el.dataset.id, r.x, r.y, r.width, r.height];
            })"""
        )
        positions: dict[str, tuple[float, float]] = {}

        for node in self.spec.nodes:
            found = [b for b in boxes if b[0] == node.id]
            assert len(found) == 1, (
                f"Node {node.id} ({node.type}) not found on canvas"
            )
            _, x, y, width, height = found[0]
            assert width > 0 and height > 0, (
                f"Node {node.id} ({node.type}) has no bounding box (not visible)"
            )
            positions[node.id] = (x, y)

        # Verify relative x-ordering: if node A.x < B.x in the spec, then
        # A should also appear to the left of (or at the same x as) B on
        # the canvas.
        sorted_by_spec_x = sorted(self.spec.nodes, key=lambda n: n.x)
        for i in range(len(sorted_by_spec_x) - 1):
            a = sorted_by_spec_x[i]
            b = sorted_by_spec_x[i + 1]
            if a.x < b.x:
                assert positions[a.id][0] <= positions[b.id][0], (
                    f"Node {a.id} (spec x={a.x:.1f}) should be left of "
                    f"{b.id} (spec x={b.x:.1f}), but canvas x "
                    f"{positions[a.id][0]:.1f} > {positions[b.id][0]:.1f}"
                )
        # self._save_screenshot(request)

    # -- 3. Node type & content (code / grammar / datapool) ----------------

    def test_node_type_and_content(self, loaded_workflow, request):
        """Each node must render the correct editor widget for its category:

        * **code** nodes  – a Monaco code editor (``.monaco-editor``)
        * **grammar** nodes – a JSON grammar editor (``#grammarJsonEditor*``)
        * **datapool** nodes – the data-tabs element (``#data-tabs``)
        * **passive** nodes – just the node container (no editor expected)
        """
        self.page.wait_for_function(
            f"document.querySelectorAll('.react-flow__node').length >= {self.spec.nodes_count}",
            timeout=15000,
        )
        for node in self.spec.nodes:
            node_el = self._node_locator(node)
            node_el.scroll_into_view_if_needed()
            assert node_el.count() == 1, (
                f"Node {node.id} ({node.type}) not found on canvas"
            )

            if node.category == "code":

                # 1. Check that the inline output area (below the Monaco editor)
                #    is present and shows the initial "No output yet" placeholder.
                output_area = node_el.locator("[data-curio-node-output]").filter(
                    has_text=re.compile(r"\[[ ]\]:")
                )
                assert output_area.count() >= 1, (
                    f"Code node {node.id} ({node.type}) is missing its "
                    f"inline output area"
                )
                no_output_text = node_el.locator("[data-curio-node-output]").filter(
                    has_text="No output yet"
                )
                assert no_output_text.count() >= 1, (
                    f"Code node {node.id} ({node.type}) inline output area "
                    f"is missing 'No output yet' placeholder"
                )
                
                if node.type in CODE_EDITOR_TYPES:
                    zoom_in_on(self.page, node.id)
                    # 2. Check if the code tab is rendered
                    code_tab = node_el.locator(
                        '.nav-link[data-rr-ui-event-key="code"]'
                    )

                    assert code_tab.count() >= 1, (
                        f"Code node {node.id} ({node.type}) is missing its "
                        f"code tab"
                    )
                    # 3. Click on the code tab (if not already active) and wait for the editor
                    is_active = "active" in (code_tab.get_attribute("class") or "")
                    if not is_active:
                        # On the tab itself: a forced click can land on the tool rail over it.
                        code_tab.wait_for(state="visible", timeout=3000)
                        code_tab.dispatch_event("click")
                    editor = node_el.locator(".monaco-editor")
                    editor.first.wait_for(state="visible", timeout=5000)
                    assert editor.count() >= 1, (
                        f"Code node {node.id} ({node.type}) is missing its "
                        f"Monaco editor"
                    )

                    # Verify the code loaded into the Monaco editor matches the
                    # workflow JSON content.  Monaco renders code as a complex
                    # DOM tree (view-lines / spans), so we read the value via
                    # the Monaco JS API instead of matching DOM text.
                    if node.content.strip():
                        editor_value = self.page.evaluate(
                            """(nodeId) => {
                                const nodeEl = document.querySelector(
                                    `.react-flow__node[data-id="${nodeId}"]`
                                );
                                if (!nodeEl) return null;
                                const editorEl = nodeEl.querySelector('.monaco-editor');
                                if (!editorEl) return null;
                                const editors = window.monaco?.editor?.getEditors?.() || [];
                                const match = editors.find(
                                    e => editorEl.contains(e.getDomNode())
                                );
                                return match ? match.getValue() : null;
                            }""",
                            node.id,
                        )
                        assert editor_value is not None, (
                            f"Code node {node.id} ({node.type}): could not "
                            f"read Monaco editor value via JS API"
                        )
                        # Normalize line endings: workflow/OS may use \r\n, editor uses \n
                        expected = node.content.strip().replace("\r\n", "\n").replace("\r", "\n")
                        actual = editor_value.strip().replace("\r\n", "\n").replace("\r", "\n")
                        assert expected in actual, (
                            f"Code node {node.id} ({node.type}): editor "
                            f"content does not contain the expected code.\n"
                            f"  Expected (snippet): {expected[:120]}\n"
                            f"  Actual   (snippet): {actual[:120]}"
                        )

            elif node.category == "grammar":
                # 1. Check if the output tab is present
                output_tab = node_el.locator(
                    '.nav-link[data-rr-ui-event-key="output"]'
                )
                assert output_tab.count() >= 1, (
                    f"Grammar node {node.id} ({node.type}) is missing its "
                    f"output tab"
                )

                # 2. Check if the grammar tab is rendered
                grammar_tab = node_el.locator(
                    '.nav-link[data-rr-ui-event-key="grammar"]'
                )

                assert grammar_tab.count() >= 1, (
                    f"Grammar node {node.id} ({node.type}) is missing its "
                    f"grammar tab"
                )
                # 3. Click on the grammar tab (if not already active) and
                #    wait for the grammar editor to be rendered.
                #    On wide multi-node dashboards (e.g. 24-node ex.04) some
                #    nodes sit far off the visible viewport even after
                #    fitView, so ``click(force=True)`` lands on coords that
                #    React Flow's CSS transform has shifted out of the
                #    captured pointer region — the click is silently dropped
                #    and the tab never activates. ``dispatch_event("click")``
                #    fires a synthetic event directly on the element, bypassing
                #    coordinate translation entirely (same trick we use for
                #    Play in ``utils.play_node``).
                is_active = "active" in (grammar_tab.get_attribute("class") or "")
                if not is_active:
                    grammar_tab.first.dispatch_event("click")
                self.page.wait_for_function(
                    """({ nodeId, eventKey }) => {
                        const nodeEl = document.querySelector(
                            `.react-flow__node[data-id="${nodeId}"]`
                        );
                        if (!nodeEl) return false;
                        const tab = nodeEl.querySelector(
                            `.nav-link[data-rr-ui-event-key="${eventKey}"]`
                        );
                        return !!tab && tab.classList.contains("active");
                    }""",
                    arg={"nodeId": node.id, "eventKey": "grammar"},
                    timeout=30000,
                )

                grammar_editor = node_el.locator(
                    f'[id="grammarJsonEditor{node.id}"], '
                    f'[id="vega-editor_{node.id}"]'
                )
                zoom_in_on(self.page, node.id)
                grammar_editor.first.wait_for(state="visible", timeout=15000)
                assert grammar_editor.count() >= 1, (
                    f"Grammar node {node.id} ({node.type}) is missing its "
                    f"grammar editor"
                )
                # TODO: check if the grammar is rendered inside the editor
                # Verify the json loaded into the grammar editor matches the
                # workflow JSON content. 
                # Grammar editor renders a JSONEditorReact component.

            elif node.category == "datapool":
                # DataPoolContent renders a custom <Nav variant="tabs"> tagged
                # with data-testid="data-pool-tabs" inside the NodeEditor output
                # pane (the old react-bootstrap "#data-tabs-tab-0" auto-id was
                # removed in the data-pool refactor, commit 76326a8).
                data_tabs = node_el.locator('[data-testid="data-pool-tabs"]')
                assert data_tabs.count() >= 1, (
                    f"DataPool node {node.id} ({node.type}) is missing "
                    f"its data-pool tabs"
                )

            else:
                # passive nodes (VIS_SIMPLE, COMMENTS, …): just verify the
                # resizable container rendered
                resizable = node_el.locator(f'[id="{node.id}resizable"]')
                assert resizable.count() >= 1, (
                    f"Passive node {node.id} ({node.type}) is missing its "
                    f"resizable container"
                )
        self._save_screenshot(request)

    # # -- 4. Node execution (play button) -----------------------------------

    def test_node_execution(self, loaded_workflow, request):
        """Click the play button on each executable node in topological
        order and verify that the output status shows *Done*.

        Before touching the browser, the workflow is executed
        programmatically (in-process, seeded) to produce expected DuckDB
        artifacts.  After the browser run, artifact content is compared as
        stored (``snapshot_artifact``: tables over Arrow, lists and dicts by
        their stored JSON, never the JSON envelope, which took example 09 to
        14 GiB). A VIS_VEGA node must draw marks, or show what EXPECTED_EMPTY
        says it shows, and each chart, map and plot that draws is compared on
        its own, up close.
        """
        expected_map = execute_workflow_programmatically(
            self.spec, seed=42, username=getattr(self, "username", None)
        )

        # A node that runs torch says in its output's device column what it ran
        # on; in test-gpu's container, which has the GPU, that must be cuda.
        devices = _torch_devices(self.spec, expected_map)
        if devices:
            # The job's log lists them (conftest.py's pytest_terminal_summary).
            request.node.user_properties.append(
                ("torch_devices", f"{os.path.basename(self.spec.filepath)}: {devices}"))
            missing = sorted(node_id for node_id, found in devices.items() if not found)
            assert not missing, (
                f"{os.path.basename(self.spec.filepath)}: the torch nodes {missing} say in no "
                f"'{DEVICE_COLUMN}' column of their output which device they ran on"
            )
            if os.environ.get("CURIO_E2E_REQUIRE_CUDA") == "1":
                off = {node_id: found for node_id, found in devices.items() if found != ["cuda"]}
                assert not off, (
                    f"{os.path.basename(self.spec.filepath)}: torch nodes ran on {off}, not cuda, "
                    "in the container that has the GPU (CURIO_E2E_REQUIRE_CUDA=1)"
                )

        self._execute_all_playable_nodes()

        # A view below the last node that ran draws on its own once the new
        # input reaches it: after that node reports Done and after its run
        # released the run guard. On a loaded machine that draw outlasted the
        # 10 s "Done" check below (workflow 09, linked views). Let the canvas go
        # idle first, as the captures do; a node that never stops fails here,
        # named, and any node still running is noted in the report.
        _wait_for_no_node_running(self.page, report_as="running after the last Play")
        # The node whose tab a click opened last is still selected. It can fill
        # the window, which then has no empty canvas to click: the whole
        # dataflow first. Then every node whole, its header and its output there
        # to read, the pointer on none of them.
        _wait_for_reactflow_ready(self.page)
        leave_every_node(self.page)
        frame_nodes(self.page, [self.page.evaluate(_SMALLEST_NODE_JS)])
        expect(self.page.locator(ZOOMED_OUT)).to_have_count(0)

        # A batched Autark compute reads every feature of its layer.
        # autk-grammar logs "[autk-grammar] batched compute ..." only when it
        # leaves features out: those past its cap, or those missing a
        # ``required`` path (#757).
        log = getattr(self.page, "_curio_browser_log", None) or []
        left_out = [
            entry.get("text", "") for entry in log[getattr(self.__class__, "_run_log_start", 0):]
            if "[autk-grammar] batched compute" in entry.get("text", "")
        ]
        assert not left_out, (
            f"{os.path.basename(self.spec.filepath)}: a batched compute left features out: " + "; ".join(left_out)
        )

        for node in self.spec.nodes:
            if not _plays(node):
                continue

            node_el = self._node_locator(node)
            # wait for the done span to be visible (an expected-empty view
            # errored with its verdict, checked in _execute_all_playable_nodes)
            if node.id not in self._expected_empty():
                # Success from the status attribute, failing with the node's own
                # error text; the text check below is then only a copy check.
                wait_for_node_done(self.page, node.id, node_type=node.type)
                done_span = node_el.locator("span").filter(
                    has_text=re.compile(r"^Done$")
                )
                done_span.first.wait_for(state="visible", timeout=10000)
                assert done_span.count() >= 1, (
                    f"Node {node.id} ({node.type}) output is not 'Done' "
                    f"after full workflow execution"
                )

            # ---------------------------------------------------------------
            # Check output area (inline for code nodes; output tab for grammar)
            # ---------------------------------------------------------------

            if node.category == "code":
                # Since commit d8050b0 code nodes no longer have a separate output
                # tab – the execution result is shown inline inside CodeEditor as
                # the "[data-curio-node-output]" div with a Jupyter-style "[N]:" counter.
                # This covers every code node (DATA_LOADING, PYTHON_COMPUTATION,
                # JS_COMPUTATION, …); autk nodes are
                # category "grammar" and handled in the branch below.
                output_area = node_el.locator("[data-curio-node-output]").filter(
                    has_text=re.compile(r"\[\d+\]:")
                )
                output_area.first.wait_for(state="visible", timeout=10000)
                assert output_area.count() >= 1, (
                    f"Code node {node.id} ({node.type}) is missing its "
                    f"inline output counter after execution"
                )

                # CodeEditor writes "Saved to file: {artifact_id}" in the inline
                # output (no .data extension with DuckDB).  Extract the artifact_id
                # and compare content against the programmatic run.
                data_output = node_el.locator("[data-curio-node-output]").filter(
                    has_text=re.compile(r"Saved to file:\s\w+_\w+")
                )
                if data_output.count() >= 1 and node.id in expected_map:
                    artifact_id = data_output.first.evaluate(
                        r"""(el) => {
                            const match = el.textContent.match(/Saved to file:\s(\w+_\w+)/);
                            return match ? match[1] : null;
                        }"""
                    )
                    if artifact_id is not None:
                        differences = artifact_differences(
                            snapshot_artifact(artifact_id), expected_map[node.id]
                        )
                        if differences:
                            raise AssertionError(
                                f"Node {node.id} ({node.type}) data content "
                                f"does not match programmatic execution: "
                                + "; ".join(differences[:10])
                            )

            elif node.category == "grammar":
                # Grammar nodes (VIS_VEGA) keep a dedicated output tab
                # because they pass outputId to NodeEditor.
                output_tab = node_el.locator(
                    '.nav-link[data-rr-ui-event-key="output"]'
                )
                wait_for_tab_offered(self.page, node.id, "output")
                assert output_tab.count() >= 1, (
                    f"Grammar node {node.id} ({node.type}) is missing its "
                    f"output tab"
                )
                if output_tab.count() >= 1:
                    # After execution NodeEditor auto-switches to the output tab.
                    is_active = "active" in (output_tab.get_attribute("class") or "")
                    if not is_active:
                        output_tab.click(force=True)
                        output_tab.wait_for(state="visible", timeout=3000)
                    assert is_active, (
                        f"Grammar node {node.id} ({node.type}) output tab "
                        f"is not active after execution"
                    )

                    # OutputContent (computation-tabs) may still appear for some
                    # grammar nodes that use contentComponent instead of outputId.
                    computation_tabs = node_el.locator("#computation-tabs-tab-0")

                    if computation_tabs.count() >= 1:
                        active_pane = node_el.locator(".tab-pane.active")
                        assert active_pane.count() >= 1, (
                            f"Grammar node {node.id} ({node.type}) output "
                            f"area has no active tab-pane"
                        )
                        tab_content = active_pane.locator(".tab-content")
                        tab_content.wait_for(state="visible", timeout=3000)
                        assert tab_content.count() >= 1, (
                            f"Grammar node {node.id} ({node.type}) output "
                            f"area is missing .tab-content"
                        )
                        output_heading = tab_content.locator("h6").filter(
                            has_text="Output"
                        )
                        output_heading.first.wait_for(state="visible", timeout=10000)
                        assert output_heading.count() >= 1, (
                            f"Grammar node {node.id} ({node.type}) is missing its "
                            f"output heading"
                        )
                        no_output_msg = tab_content.locator("div").filter(
                            has_text="No output available."
                        )
                        no_output_msg.first.wait_for(state="hidden", timeout=10000)
                        assert no_output_msg.count() == 0, (
                            f"Grammar node {node.id} ({node.type}) still shows "
                            f"'No output available.'"
                        )
                        # DuckDB: output shows "Saved to file: {artifact_id}" (no .data)
                        output_content = tab_content.locator("div").filter(
                            has_text=re.compile(r"Saved to file:\s\w+_\w+")
                        )
                        output_content.first.wait_for(state="visible", timeout=10000)
                        assert output_content.count() >= 1, (
                            f"Grammar node {node.id} ({node.type}) is missing its "
                            f"output content"
                        )
                        artifact_id = output_content.first.evaluate(
                            r"""(el) => {
                                const match = el.textContent.match(/Saved to file:\s(\w+_\w+)/);
                                return match ? match[1] : null;
                            }"""
                        )
                        assert artifact_id is not None, (
                            f"Grammar node {node.id} ({node.type}) is missing its artifact id"
                        )
                        # Verify the artifact is accessible from DuckDB
                        load_artifact_as_dict(artifact_id)

                    # ----------------------------------------------------------
                    # Test created Vega-Lite visualizations (canvas renderer)
                    # ----------------------------------------------------------
                    # Vega-Lite renders to a <canvas> (commit 3a2a14a switched the
                    # renderer from SVG to canvas for performance). A canvas is a
                    # bitmap with no DOM structure to compare, so instead of the
                    # old SVG structural diff we verify the chart actually
                    # rendered: the canvas exists, has a non-zero backing size,
                    # and drew non-blank content (the upstream data turned into
                    # marks). Visual regressions are still caught by the
                    # full-page frame (``_save_screenshot``) and by the chart's
                    # own close-up after it.
                    # The probe and its poll live in ``utils`` so the per-dataset
                    # suite asserts Vega rendering the same way this one does.
                    if node.type == "VIS_VEGA":
                        expected = EXPECTED_EMPTY.get(
                            os.path.basename(self.spec.filepath), {}
                        )
                        if node.id in expected:
                            reason = expected[node.id]
                            if reason is None:
                                # Draws a real but markless chart.
                                assert_vega_canvas_rendered(
                                    self.page, node.id, expect_blank=True
                                )
                            else:
                                assert_vega_node_empty_state(
                                    self.page, node.id, reason
                                )
                        else:
                            assert_vega_canvas_rendered(self.page, node.id)
                    elif node.id in EXPECTED_EMPTY.get(os.path.basename(self.spec.filepath), {}):
                        # An Autark map that cannot draw its input says why in
                        # its body, as a Vega chart does.
                        reason = EXPECTED_EMPTY[os.path.basename(self.spec.filepath)][node.id]
                        marker = node_el.locator(f'[data-curio-node-empty="{reason}"]')
                        marker.first.wait_for(state="attached", timeout=30000)
                        assert (marker.first.inner_text() or "").strip(), (
                            f"Autark node {node.id}: reported {reason!r} but "
                            f"rendered no message for the user to read"
                        )

        # ---- VIS_SIMPLE content verification -----------------------------------
        # VIS_SIMPLE has no play button so the loop above skips it.  After all
        # upstream code nodes have finished, VIS_SIMPLE reads its input and
        # shows it on its Output tab, which it opens on (its Widgets tab holds
        # its Time column): a table, a card per row with its images, or the
        # text of any other value.  The read and an image's fetch are async,
        # so wait for the content, then verify it makes sense for the mode.
        for node in self.spec.nodes:
            if node.type != "VIS_SIMPLE":
                continue
            node_el = self._node_locator(node)
            output_tab = node_el.locator(
                '.nav-link[data-rr-ui-event-key="output"]'
            )
            assert output_tab.count() >= 1, (
                f"VIS_SIMPLE node {node.id} has no Output tab"
            )
            assert "active" in (output_tab.first.get_attribute("class") or ""), (
                f"VIS_SIMPLE node {node.id} is not on its Output tab"
            )
            active_pane = node_el.locator(".tab-pane.active")
            active_pane.first.wait_for(state="visible", timeout=5000)

            # table mode → MUI TableCell; image mode → <img> elements; text
            # mode → the value's text.
            content = active_pane.locator(
                "td.MuiTableCell-root, th.MuiTableCell-root, img, [data-curio-node-text]"
            )
            with contextlib.suppress(Exception):
                content.first.wait_for(state="attached", timeout=30000)
            assert content.count() >= 1, (
                f"VIS_SIMPLE node {node.id}: its Output tab shows neither "
                f"table cells, images nor text"
            )

        # A Map Editor node lists its layers, linked to the map it edits on,
        # which drew.
        for node in self.spec.nodes:
            if node.type == EDIT_FEATURES:
                _assert_lever_map_drew(self.page, self.spec, node.id)

        # Every code and grammar node shows an editor and at least one marker.
        assert_editor_panes_clear_of_markers(
            self.page,
            expect_some=any(n.category in ("code", "grammar") for n in self.spec.nodes),
        )
        # Each plot a document names is drawn. autk-grammar draws a plot only
        # into the pane its node hands it, and passes over one it has no pane
        # for without a word.
        for node in self._drawing_autark_nodes():
            for view in self._autark_views(node, "plot"):
                assert_autark_plot_drawn(self.page, node.id, view=view)
        # Each map that draws its image as map tiles has every one its view needs.
        assert _wait_for_map_tiles(self.page), "a map never got every map tile its view needs"
        self._save_screenshot(request)
        # The frame fits the whole dataflow, zoomed out when it is large: no
        # name over a chart or a map runs out of the window.
        assert self.page.evaluate(_NAMES_PAST_THE_WINDOW_JS) == []

        # Each Vega-Lite chart shows whole in its node, nothing past the node's
        # right or bottom edge. A chart whose spec sets its own size keeps it,
        # with its axes, title and legend around it (#1097), so the example
        # gives its node the room.
        assert_vega_charts_fit(
            self.page,
            os.path.basename(self.spec.filepath),
            [node.id for node in self.spec.nodes if node.type == "VIS_VEGA"],
        )
        # Nor does any cut a title short. A chart fitted to its node limits its
        # titles to its plot, so that a title longer than the plot cannot
        # shrink it under the pointer, and the example gives its node the room.
        assert_vega_titles_whole(
            self.page,
            os.path.basename(self.spec.filepath),
            [node.id for node in self.spec.nodes if node.type == "VIS_VEGA"],
        )

        # A map, plot or chart that drew nothing leaves a blank node, which in
        # the full-page frame above can stay under the budget. Each one is also
        # compared on its own, up close: an Autark map or plot after checking it
        # fills its node, a Vega-Lite chart after checking it drew marks, as the
        # interaction steps check it. Each frame waits until two captures of
        # its node in a row agree, as an interaction's target does. Each view
        # of an Autark node of several views is compared up close on its own
        # too, its pane after the node.
        for node in self._closeup_nodes():
            if node.type == "VIS_VEGA":
                self._assert_drawn(node.id)
            else:
                assert_autark_drawing_fits(self.page, node.id)
            panes = [] if node.type == "VIS_VEGA" else autark_panes(self.page, node.id)
            for view in [None, *panes]:
                save_node_closeup(
                    self.page,
                    self.spec.filepath,
                    node.id,
                    view=view,
                    test_name=f"{request.function.__name__}_closeup_{node.id}" + (f"_{view}" if view else ""),
                    sweep_toasts=bool(self._expected_empty()),
                    still=True,
                )

        # Each map opens framed on the layers it draws (#773): not a speck in
        # the middle of the map, nor a crop past its edges. That is every
        # Autark map, the one a Map Editor node edits on among them; a map its
        # document's camera turns is read at the view it was framed at, then
        # its turn, one its camera centers as it opens, and one over an aerial
        # photo by the photo's tiles that the dataflow reads. Checked once
        # every close-up is taken, and for every map before failing on one.
        maps = [
            node.id for node in self._drawing_autark_nodes()
            if "map" in json.loads(self.spec.node_code(node, "json"))
        ]
        for node in self.spec.nodes:
            if node.type == EDIT_FEATURES:
                assert set(_linked_maps(self.spec, node.id)) <= set(maps), (
                    f"the map Map Editor node {node.id} edits on is not among the maps checked: {maps}"
                )
        # Each map of a node, by its place among the node's maps.
        map_views = [
            (node, view) for node in self._drawing_autark_nodes() for view in self._autark_views(node, "map")
        ]
        unframed = [
            problem for problem in (
                autark_map_framing(self.page, node.id, view=view,
                                   min_span=FRAMED_DRAWING_SPAN.get(node.id, AUTK_MAP_MIN_FRAMED_SPAN),
                                   photo_tiles=self._photo_tiles_under(node, view))
                for node, view in map_views
            ) if problem
        ]
        assert not unframed, "\n".join(unframed)

    # -- 5. Interactions ---------------------------------------------------

    @pytest.mark.only_workflows(*INTERACTIONS)
    def test_node_interaction(self, loaded_workflow, request):
        """Each INTERACTIONS step lights up its target, and both of its nodes
        are compared before and after it.

        The frames show how a highlight looks. What the test asserts itself is
        that there was one: the target's capture changed, it still draws into
        the element it had (a selection highlights, it never redraws), and
        taking the gesture back puts it back as it was.
        """
        self._execute_all_playable_nodes()
        viewport = self.page.viewport_size
        self.page.set_viewport_size(INTERACTION_VIEWPORT)
        try:
            # Every capture of a step, framed or in memory, with the canvas
            # painted the same way (see canvas_painted_at_shown_zoom).
            with canvas_painted_at_shown_zoom(self.page):
                for step in INTERACTIONS[os.path.basename(self.spec.filepath)]:
                    self._interact(step, request.function.__name__)
        finally:
            if viewport:
                self.page.set_viewport_size(viewport)

    def _assert_drawn(self, node_id: str) -> None:
        node = next(n for n in self.spec.nodes if n.id == node_id)
        if node.type == "VIS_VEGA":
            assert_vega_canvas_rendered(self.page, node_id)
        elif "map" in json.loads(node.content or "{}"):
            assert_autark_map_drawn(self.page, node_id)

    def _wait_for_target(self, step: Interaction, done):
        """Capture *step*'s target until ``done(capture)`` holds: what a gesture,
        or taking it back, shows on the target. A map shows it only in a frame
        drawn after it, so this waits as long as an Autark node may run
        (``INTERACTION_SHOWN_TIMEOUT_MS``). Returns ``(capture, held)``."""
        return wait_for_node_capture(self.page, step.target, done, timeout_ms=INTERACTION_SHOWN_TIMEOUT_MS)

    def _interact(self, step: Interaction, test_name: str) -> None:
        page = self.page
        where = f"{step.slug}: a {step.gesture} on {step.source}"

        def frame(phase: str, role: str) -> None:
            node_id = step.source if role == "source" else step.target
            save_interaction_frame(
                page,
                self.spec.filepath,
                node_id,
                test_name=f"{test_name}_{step.slug}_{phase}_{node_id}",
                interaction={
                    "workflow": os.path.basename(self.spec.filepath),
                    "step": step.slug, "gesture": step.gesture, "phase": phase,
                    "role": role, "node": node_id,
                    "source": step.source, "target": step.target,
                },
            )

        # Before the gesture, while the pointer may still move: an error toast
        # stays until it is closed (example 17's two refusing nodes leave one
        # each, over the bar chart), and the frames never sweep, so that a
        # held hover is not let go. With no node selected, the gesture's own
        # selection of the source leaves the target's header as it is.
        dismiss_toasts(page)
        leave_every_node(page)
        frame_nodes(page, [step.source, step.target])
        _wait_for_no_node_running(page)
        for node_id in (step.source, step.target):
            self._assert_drawn(node_id)
        drawing = drawing_selector(page, step.target)
        assert drawing, f"{where}: its target {step.target} drew nothing"
        keep_drawing(page, drawing)
        before = wait_for_node_still(page, step.target)
        source_before = capture_node(page, step.source)
        frame("before", "source")
        frame("before", "target")

        source_drawing = drawing_selector(page, step.source)
        assert source_drawing, f"{where}: {step.source} drew nothing"
        on_vega = source_drawing.startswith("#vega")
        if step.gesture == "brush":
            area = brush_area(page, source_drawing)
            assert area, f"{where}: no marks on {step.source} to brush across"
            page.mouse.move(*at_fraction(area, step.span[0]))
            page.mouse.down()
            page.mouse.move(*at_fraction(area, step.span[1]), steps=8)
            page.mouse.up()
        else:
            point = mark_point(page, source_drawing, step.at)
            assert point, f"{where}: no mark near {step.at} of what {step.source} drew"
            if step.gesture == "hover":
                page.mouse.move(point["x"], point["y"])
            else:
                page.mouse.dblclick(point["x"], point["y"])
        if step.gesture != "hover":
            # A pick or a brush stays, so the pair can be framed again, as it was.
            frame_nodes(page, [step.source, step.target])

        after, reached = self._wait_for_target(
            step, lambda capture: changed_pixels(before, capture) > INTERACTION_MIN_CHANGED_PIXELS)
        # The source's own change says whether the gesture landed at all, and an
        # Autark plot's lit marks whether the selection reached it unseen.
        lit = None if reached else page.evaluate(
            _LIT_MARKS_JS, {"selector": drawing, "highlight": AUTK_PLOT_HIGHLIGHT})
        assert reached, (
            f"{where} left {step.target} as it was "
            f"({changed_pixels(before, after)} pixels changed; the source "
            f"changed by {changed_pixels(source_before, capture_node(page, step.source))}"
            + (f"; {lit['lit']} of its {lit['total']} plot marks lit" if lit and lit['total'] else "")
            + ")"
        )
        wait_for_node_still(page, step.target)
        assert drawing_kept(page, drawing), (
            f"{where} redrew {step.target} instead of highlighting it"
        )
        if step.gesture == "brush" and not on_vega:
            # The marks lit are the ones under the brush, the selection having
            # come back to the plot if a pool links them (#536).
            wrong = brush_mismatches(page, source_drawing)
            assert wrong is not None, f"{where} left no brush on {step.source}"
            assert not wrong, f"{where} lit the wrong marks: " + ", ".join(
                f"{w['label']} {'lit outside the brush' if w['lit'] else 'unlit under it'}" for w in wrong)
        if step.min_lit:
            counts = lit_marks(page, source_drawing, at_least=step.min_lit)
            assert counts and counts["total"], f"{where}: {step.source} shows no plot marks"
            assert counts["lit"] >= step.min_lit * counts["total"], (
                f"{where} lit {counts['lit']} of {step.source}'s {counts['total']} marks, "
                f"under the {step.min_lit:.0%} the step is meant to cover"
            )
        frame("after", "target")
        frame("after", "source")

        # Take it back. Vega-Lite clears a point or interval selection on a
        # double-click anywhere in the view, its padding too; the pointer
        # leaving the canvas, or moving over that padding, keeps it (CI run
        # 36790868222). A pick on the same spot takes the pick back, and a
        # click on a d3 brush's overlay, away from the brush, clears it.
        if on_vega:
            box = page.locator(source_drawing).first.bounding_box()
            page.mouse.dblclick(*assert_in_view(
                page, box["x"] + box["width"] - 2, box["y"] + 2,
                f"taking back {where}: the corner of {step.source}'s chart"))
        elif step.gesture == "pick":
            page.mouse.dblclick(point["x"], point["y"])
        else:
            # Away from the brush: a click inside it starts a move instead.
            area = brush_area(page, source_drawing)
            reaches_right = max(step.span[0][0], step.span[1][0]) > 0.9
            page.mouse.click(*at_fraction(area, (0.03 if reaches_right else 0.97, 0.5)))
        frame_nodes(page, [step.source, step.target])
        _, restored = self._wait_for_target(
            step, lambda capture: _compare_images(capture, before, CLOSEUP_PIXEL_THRESHOLD).ratio
            <= INTERACTION_RESTORED_RATIO)
        assert restored, f"taking back {where} left {step.target} highlighted"

    @pytest.mark.only_workflows("17-autark-geodataframe-maps.json")
    def test_bar_hover_taken_back_when_the_map_draws_late(self, loaded_workflow):
        """Taking the bar hover back shows on the map once the map draws again,
        however late that is.

        The page clears the map's highlight a fraction of a second after the
        double-click, and the map shows it in the next frame it draws. On a
        loaded GPU runner that frame can come long after (#763): in CI run
        37724810297 the highlight was cleared 0.1 s after the double-click, and
        reading the target map back waited 20 to 35 s for the frames queued
        before it.
        This test holds the target map's drawing from just before the
        double-click for MAP_DRAWING_HELD_MS: its canvas refuses autk-map its
        texture, so autk-map draws no frame of it and the canvas keeps showing
        the hover. The take-back has to show once the hold ends.
        """
        page = self.page
        step = next(s for s in INTERACTIONS[os.path.basename(self.spec.filepath)] if s.slug == "bar-hover")
        self._execute_all_playable_nodes()
        viewport = page.viewport_size
        page.set_viewport_size(INTERACTION_VIEWPORT)
        try:
            with canvas_painted_at_shown_zoom(page):
                dismiss_toasts(page)
                leave_every_node(page)
                frame_nodes(page, [step.source, step.target])
                _wait_for_no_node_running(page)
                for node_id in (step.source, step.target):
                    self._assert_drawn(node_id)
                before = wait_for_node_still(page, step.target)
                bars = drawing_selector(page, step.source)
                assert bars, f"{step.source} drew no chart"
                point = mark_point(page, bars, step.at)
                assert point, f"no bar near {step.at} of {step.source}'s chart"
                page.mouse.move(point["x"], point["y"])
                _, lit = self._wait_for_target(
                    step, lambda capture: changed_pixels(before, capture) > INTERACTION_MIN_CHANGED_PIXELS)
                assert lit, f"the bar hover left {step.target} as it was"
                wait_for_node_still(page, step.target)

                page.evaluate(_HOLD_MAP_DRAWING_JS, {
                    "canvas": f"autk-grammar-map-{step.target}", "ms": MAP_DRAWING_HELD_MS})
                box = page.locator(bars).first.bounding_box()
                page.mouse.dblclick(*assert_in_view(
                    page, box["x"] + box["width"] - 2, box["y"] + 2,
                    f"the corner of {step.source}'s chart"))
                frame_nodes(page, [step.source, step.target])
                while_held = capture_node(page, step.target)
                hold = page.evaluate(_MAP_DRAWING_HOLD_JS)
                _, restored = self._wait_for_target(
                    step, lambda capture: _compare_images(capture, before, CLOSEUP_PIXEL_THRESHOLD).ratio
                    <= INTERACTION_RESTORED_RATIO)
                hold_end = page.evaluate(_MAP_DRAWING_HOLD_JS)
        finally:
            page.evaluate(_UNHOLD_MAP_DRAWING_JS)
            if viewport:
                page.set_viewport_size(viewport)

        # The hold was real: the map asked for frames and got none, and the
        # canvas still showed the hover after the double-click.
        assert not hold["released"] and hold_end["refused"] > 0, (
            f"the map's drawing was not held while the hover was taken back ({hold_end}), "
            "so this test proves nothing")
        assert _compare_images(while_held, before, CLOSEUP_PIXEL_THRESHOLD).ratio > INTERACTION_RESTORED_RATIO, (
            "the map showed the take-back while its drawing was held, so this test proves nothing")
        assert restored, (
            f"taking back the bar hover left {step.target} highlighted: "
            + (f"the map drew again {hold_end['heldFor']} ms after the hold began, and still showed the hover"
               if hold_end["released"] else
               f"the wait gave up {hold_end['elapsed']} ms into the {MAP_DRAWING_HELD_MS} ms hold, "
               f"before the map drew again ({hold_end['refused']} of its frames refused)"))

    @pytest.mark.only_workflows("09-heterogeneous-data-linked-views.json")
    def test_the_scatter_shows_the_newest_selection_made_in_it_or_on_the_map(self, loaded_workflow):
        """Example 09's scatter, linked straight to the map of the same tracts,
        shows the selection made last in either.

        A brush turns the points under it red, and no other. A pick on the map
        adds the picked tract's point to them. Another brush shows its own
        points in place of all of those, and once it is cleared no point is
        red. The points the map had told stayed red beside the new brush, and
        once it was cleared.
        """
        page = self.page
        pair = [EXAMPLE_09_SCATTER, EXAMPLE_09_MAP]
        scatter = f"#vega{EXAMPLE_09_SCATTER} canvas"
        self._execute_all_playable_nodes()

        def wait_for(shown, what: str) -> None:
            """Read the scatter's points until *shown* holds of them, or fail naming *what*."""
            deadline = time.monotonic() + 30
            while True:
                points = page.evaluate(_BRUSHED_AND_RED_POINTS_JS, [EXAMPLE_09_SCATTER, "clickSelect"])
                if points and shown(points):
                    return
                assert time.monotonic() < deadline, f"{what}, the scatter shows {points!r}"
                page.wait_for_timeout(200)

        def none_red(points: dict) -> bool:
            return points["red_under"] == points["red_beyond"] == 0

        def all_red_under_the_brush(points: dict) -> bool:
            return points["red_under"] == points["under"] > 0

        def only_the_brushed(points: dict) -> bool:
            return all_red_under_the_brush(points) and points["red_beyond"] == 0

        def brush(start: tuple, end: tuple) -> None:
            frame_nodes(page, pair)
            area = brush_area(page, scatter)
            assert area, "the scatter has no points to brush across"
            page.mouse.move(*at_fraction(area, start))
            page.mouse.down()
            page.mouse.move(*at_fraction(area, end), steps=8)
            page.mouse.up()

        viewport = page.viewport_size
        page.set_viewport_size(INTERACTION_VIEWPORT)
        try:
            with canvas_painted_at_shown_zoom(page):
                dismiss_toasts(page)
                frame_nodes(page, pair)
                _wait_for_no_node_running(page)
                for node_id in pair:
                    self._assert_drawn(node_id)
                wait_for(none_red, "Before any selection")

                brush((0.03, 0.3), (0.16, 0.7))
                wait_for(only_the_brushed, "After a brush")

                # The tract test_node_interaction picks, whose point is alone.
                frame_nodes(page, pair)
                tract = mark_point(page, f"#autk-grammar-map-{EXAMPLE_09_MAP}", (0.76, 0.22))
                assert tract, "the map shows no tract to pick"
                page.mouse.dblclick(tract["x"], tract["y"])
                wait_for(lambda points: all_red_under_the_brush(points) and points["red_beyond"] > 0,
                         "After a pick on the map")

                brush((0.28, 0.3), (0.42, 0.7))
                wait_for(only_the_brushed, "After another brush")

                # Vega-Lite clears a brush on a double-click in its view.
                frame_nodes(page, pair)
                box = page.locator(scatter).first.bounding_box()
                page.mouse.dblclick(*assert_in_view(
                    page, box["x"] + box["width"] - 2, box["y"] + 2, "the corner of the scatter"))
                wait_for(lambda points: points["under"] == 0 and none_red(points), "Once the brush is cleared")
        finally:
            if viewport:
                page.set_viewport_size(viewport)

    @pytest.mark.only_workflows("interaction-autark.json")
    def test_plot_brush_started_between_bars(self, loaded_workflow):
        """A second brush on the histogram, pressed in the gap between two bars,
        keeps its rectangle and lights the bars under it.

        The press itself covers no bar, so the plot's selection is empty for a
        moment, and the pool clears the first brush's rows and sends that back.
        The brush being drawn must not be taken away by it, even when the
        pointer holds still before letting go.
        """
        page = self.page
        self._execute_all_playable_nodes()
        viewport = page.viewport_size
        page.set_viewport_size(INTERACTION_VIEWPORT)
        try:
            dismiss_toasts(page)
            frame_nodes(page, ["ia-plot", "ia-map"])
            _wait_for_no_node_running(page)
            plot = drawing_selector(page, "ia-plot")
            assert plot, "ia-plot drew nothing"
            area = brush_area(page, plot)
            assert area, "ia-plot has no brush overlay"

            # A first brush, with its rows back through the pool.
            page.mouse.move(*at_fraction(area, (0.25, 0.5)))
            page.mouse.down()
            page.mouse.move(*at_fraction(area, (0.75, 0.5)), steps=8)
            page.mouse.up()
            assert brush_mismatches(page, plot) == [], "the first brush did not light its bars"

            # A second one, pressed between the first two bars, over the next three.
            bars = bar_boxes(page, plot)
            assert len(bars) > 4, f"ia-plot drew {len(bars)} bars"
            gap_x = (bars[0]["right"] + bars[1]["left"]) / 2
            assert bars[1]["left"] - bars[0]["right"] >= 2, "no gap between the first two bars"
            y = area["y"] + area["height"] / 2
            end_x = (bars[3]["left"] + bars[3]["right"]) / 2
            page.mouse.move(gap_x, y)
            watch_brush(page, plot)
            page.mouse.down()
            page.mouse.move(end_x, y, steps=8)
            page.wait_for_timeout(1500)
            page.mouse.up()
            wrong = brush_mismatches(page, plot)
            log = brush_log(page)
            down = next(e["t"] for e in log if e["what"] == "mousedown")
            up = next(e["t"] for e in log if e["what"] == "mouseup")
            vanished = [e["t"] - down for e in log if down < e["t"] < up and not e["shown"]]
            assert not vanished, (
                f"the second brush, pressed between two bars, vanished {vanished[0]} ms "
                "into the drag, while the pointer was still drawing it")
            assert wrong is not None, (
                "the second brush, pressed between two bars, was gone once the pointer let go")
            assert not wrong, "the second brush lit the wrong bars: " + ", ".join(
                f"{w['label']} {'lit outside the brush' if w['lit'] else 'unlit under it'}" for w in wrong)
        finally:
            if viewport:
                page.set_viewport_size(viewport)

    @pytest.mark.only_workflows(EXAMPLE_31)
    def test_the_walks_player_lights_its_objects_and_fixes_up_to_where_it_stands(self, loaded_workflow, request):
        """Example 31 as it ships, on CI's stand-ins (``utils/stand_ins.py``):
        the tiny SAM 3 planted as fetched, and the walk's 8 s recorded clip and
        three GPS fixes, cached for the account.

        Track Objects gives two tables: ``videos``, the walk as its overlay,
        one video that starts at ``t_s`` 0 and shows a frame every
        ``every_seconds``, which Simple View plays through the media route in
        its first tab; and ``tracks``, one row per object. Objects gives one
        row per object of those tracks, read by their key, which keep the
        module's invariants, and ``t_s``, its first sighting. The player's
        range lights exactly the bars and the
        fixes whose ``t_s`` it holds, read from the nodes' own outputs: none
        before the overlay plays, and after a seek to 7 s and back to 5 s,
        fewer fixes than at 7 s. The tiny SAM 3 takes its objects in its first
        frame, so every bar lights at any seek past 0, and only the fixes tell
        a seek back. The map is never drawn again for the range.

        Frames, each after the checks of what it shows: the map and the
        swimlane before the overlay plays and at 5 s, and the overlay's card
        at 5 s with its video hidden, whose picture the tiny model's random
        weights draw otherwise on each GPU.
        """
        page = self.page
        self._execute_all_playable_nodes()
        settings = _code_settings(self.spec, WALK_TRACKING)
        labels, every = settings["labels"], settings["every_seconds"]

        # The overlay: the walk as one video that starts where the walk does,
        # a frame every every_seconds.
        (overlay,) = _stored_rows(page, WALK_TRACKING, "videos")
        assert (overlay["kind"], overlay["t_s"]) == ("video", 0.0), overlay
        frames = round(overlay["duration_s"] / every)
        assert frames >= 2 and overlay["fps"] == round(1 / every, 3), overlay
        # One row per object of its tracks, as Objects reads them: Track
        # Objects' own tracks table, each row with its t_s.
        objects = _stored_rows(page, WALK_OBJECTS)
        tracks = _stored_rows(page, WALK_TRACKING, "tracks")
        assert [{key: value for key, value in row.items() if key != "t_s"} for row in objects] == tracks, (
            objects, tracks)
        counts = {label: int(overlay[label.replace(" ", "_") + "_objects"]) for label in labels}
        # In the job's results, to compare what the tiny SAM 3 finds on each GPU.
        request.node.user_properties.append(("walk_objects", json.dumps(counts, sort_keys=True)))
        assert objects, "Track Objects followed no object, so no bar could light"
        assert counts == {label: sum(row["label"] == label for row in objects) for label in labels}, counts
        assert sum(counts.values()) == len(objects) == len({row["object_id"] for row in objects}), objects
        for row in objects:
            assert row["t_s"] == row["start_s"] <= row["end_s"] < overlay["duration_s"], row
            assert all(abs(t / every - round(t / every)) < 1e-6 for t in (row["start_s"], row["end_s"])), row
            assert 1 <= row["frames"] <= frames, row
        fixes = sorted(round(point["t_s"], 6) for point in _stored_rows(page, WALK_POINTS))

        def walked(at: float) -> list[float]:
            return [t for t in fixes if t <= at]

        def seen(at: float) -> list[int]:
            return sorted(row["object_id"] for row in objects if row["t_s"] <= at)

        # A seek back lights fewer fixes than the seek before it, and some.
        assert 0 < len(walked(WALK_SEEK_BACK_S)) < len(walked(WALK_SEEK_S)), fixes

        def map_lit():
            state = page.evaluate(_MAP_LIT_T_S_JS, WALK_MAP)
            if not state or "lit" not in state or state["drawn"] != len(fixes):
                return state
            return sorted(round(t, 6) for t in state["lit"])

        def bars_lit():
            ids = page.evaluate(_VEGA_LIT_IDS_JS, WALK_SWIMLANE)
            return None if ids is None else sorted(ids)

        # The swimlane drawn again with its view kept, whose rows' flags say
        # which bars its color condition lights.
        assert page.evaluate(_KEEP_VEGA_VIEWS_JS), "the page holds no Vega module"
        play_node(page, WALK_SWIMLANE)
        wait_for_node_done(page, WALK_SWIMLANE, node_type="VIS_VEGA")
        wait_for_run_guard_released(page, timeout_ms=node_execution_timeout_ms("VIS_VEGA"))
        dismiss_toasts(page)
        map_canvas = f"#autk-grammar-map-{WALK_MAP}"
        assert page.evaluate(_KEEP_CANVAS_JS, map_canvas), f"the map has no canvas {map_canvas}"

        _wait_until(page, map_lit, [], "Before the overlay plays, the map lights the fixes at")
        _wait_until(page, bars_lit, [], "Before the overlay plays, the swimlane lights the objects")
        save_node_closeup(page, self.spec.filepath, WALK_MAP, test_name="walk_map_before_playing", sweep_toasts=True)
        save_node_closeup(page, self.spec.filepath, WALK_SWIMLANE, test_name="walk_swimlane_before_playing",
                          sweep_toasts=True)

        # The overlay plays through the media route: the link its card asks
        # for the overlay's file is what the player plays.
        frame_node(page, WALK_OVERLAY)
        link = f"/api/datasets/{overlay['dataset_id']}/media/{quote(str(overlay['file_id']), safe='')}/link"
        with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.split("?")[0].endswith(link), timeout=60000,
        ) as asked:
            node_locator(page, WALK_OVERLAY).get_by_role("button", name=_play_name(overlay), exact=True).click()
        assert asked.value.ok, f"the overlay's link answered {asked.value.status}"
        url = asked.value.json()["url"]
        page.wait_for_function(
            "(selector) => { const v = document.querySelector(selector); return !!v && v.readyState >= 1; }",
            arg=WALK_VIDEO, timeout=60000,
        )
        page.evaluate("(selector) => document.querySelector(selector).pause()", WALK_VIDEO)
        player = page.evaluate(_PLAYER_JS, WALK_VIDEO)
        assert player["src"].endswith(url), f"the player plays {player['src']}, not the link {url}"
        assert abs(player["duration"] - overlay["duration_s"]) < 0.1, (player, overlay["duration_s"])

        def seek(at: float) -> None:
            stands = page.evaluate(_SEEK_JS, [WALK_VIDEO, at])
            assert stands == at, f"a seek to {at} s left the player at {stands} s"

        seek(WALK_SEEK_S)
        _wait_until(page, map_lit, walked(WALK_SEEK_S), f"At {WALK_SEEK_S} s, the map lights the fixes at")
        _wait_until(page, bars_lit, seen(WALK_SEEK_S), f"At {WALK_SEEK_S} s, the swimlane lights the objects")
        seek(WALK_SEEK_BACK_S)
        _wait_until(page, map_lit, walked(WALK_SEEK_BACK_S),
                    f"Back at {WALK_SEEK_BACK_S} s, the map lights the fixes at")
        _wait_until(page, bars_lit, seen(WALK_SEEK_BACK_S),
                    f"Back at {WALK_SEEK_BACK_S} s, the swimlane lights the objects")
        assert page.evaluate(_SAME_CANVAS_JS, map_canvas), "the map was drawn again for the player's range"

        save_node_closeup(page, self.spec.filepath, WALK_MAP, test_name="walk_map_at_5_s", sweep_toasts=True)
        save_node_closeup(page, self.spec.filepath, WALK_SWIMLANE, test_name="walk_swimlane_at_5_s",
                          sweep_toasts=True)
        page.evaluate("(selector) => { document.querySelector(selector).style.visibility = 'hidden'; }", WALK_VIDEO)
        try:
            save_node_closeup(page, self.spec.filepath, WALK_OVERLAY, test_name="walk_overlay_at_5_s",
                              sweep_toasts=True)
        finally:
            page.evaluate("(selector) => { document.querySelector(selector).style.visibility = ''; }", WALK_VIDEO)
        assert page.evaluate(_SAME_CANVAS_JS, map_canvas), "the map was drawn again for its frames"

    @pytest.mark.only_workflows(EXAMPLE_34)
    def test_the_park_access_heatmap_is_drawn_and_reaches_python_with_varied_cells(self, loaded_workflow):
        """Example 34 as it ships: its heatmap counts, for each of its 900
        cells, the parks within about 150 m of the cell's center, from none to
        dozens. The map draws it over the streets beside its layer menu and
        its legend, titled as the heatmap's layer, and the Python step reads it
        as a raster: its shares of the area by parks within reach cover the
        whole area and spread over at least four of their five classes, so the
        cells hold real, varied counts, not one value."""
        page = self.page
        self._execute_all_playable_nodes()

        assert_autark_map_drawn(page, PARK_ACCESS_MAP, timeout=60000, attach_as="the park access heatmap")
        heatmap = next(json.loads(node.content) for node in self.spec.nodes
                       if node.id == PARK_ACCESS_MAP)["map"]["layerRefs"][-1]
        assert_map_legend(page, PARK_ACCESS_MAP, heatmap["title"])
        shares = _stored_rows(page, PARK_ACCESS_SHARES)
        assert [row["parks within about 150 m"] for row in shares] == PARK_ACCESS_CLASSES, shares
        values = [row["share of the area"] for row in shares]
        assert abs(sum(values) - 1) <= 0.005, shares
        assert sum(value > 0 for value in values) >= 4 and max(values) < 1, shares

    @pytest.mark.only_workflows(EXAMPLE_36)
    def test_niteroi_cells_take_their_heat_from_the_geotiff_and_their_green_share_from_the_parks(
            self, loaded_workflow, record_property):
        """Example 36 as it ships: its data node loads Niterói's layers and its
        summer land surface temperature from the repository's GeoTIFF. The map
        draws the summer of 2024, and the Python step gives each cell on
        Niterói's land, about 140 of the file's 330, its mean summer
        temperature from 2020 to 2024, the file's own values to the hundredth,
        and the share of its area the parks layer covers, from 0 to 1 and
        varying from cell to cell; the scatter draws them. The regression
        line's slope and the correlation are recorded as the run's
        properties."""
        import numpy as np

        page = self.page
        self._execute_all_playable_nodes()

        assert_autark_map_drawn(page, GREEN_HEAT_MAP, timeout=60000, attach_as="the summer of 2024 under the parks")
        assert_vega_canvas_rendered(page, GREEN_HEAT_SCATTER)
        _assert_scatter_holds_under_the_pointer(page, GREEN_HEAT_SCATTER, "Example 36's scatter")
        cells = _stored_rows(page, GREEN_HEAT_CELLS)
        heat = _niteroi_summers_of(cells)
        green = np.array([cell[GREEN_SHARE] for cell in cells], dtype=float)
        assert ((green >= 0) & (green <= 1)).all() and len(np.unique(green)) >= 20, sorted(set(green.tolist()))[:30]
        record_property("cells_on_land", len(cells))
        record_property("slope_c_per_share", round(float(np.polyfit(green, heat, 1)[0]), 3))
        record_property("correlation", round(float(np.corrcoef(green, heat)[0, 1]), 3))

    @pytest.mark.only_workflows(EXAMPLE_37)
    def test_niteroi_cells_take_their_heat_from_the_geotiff_and_their_park_area_from_the_heatmaps_sum(
            self, loaded_workflow, record_property):
        """Example 37 as it ships: its data node loads Niterói's layers, its
        summer land surface temperature from the repository's GeoTIFF and its
        parks with their areas from the repository's GeoJSON, and sums their
        areas within about 500 m in a heatmap. The map draws that heatmap, and
        the Python step gives each cell on Niterói's land, about 140 of the
        file's 330, its mean summer temperature from 2020 to 2024, the file's
        own values to the hundredth, and the mean of the heatmap's sums in it,
        in km²: never more than all the file's parks together, and varying from
        cell to cell; the scatter draws them. The regression line's slope and
        the correlation are recorded as the run's properties."""
        import numpy as np

        from .utils import REPO_ROOT

        page = self.page
        self._execute_all_playable_nodes()

        assert_autark_map_drawn(page, PARK_AREA_MAP, timeout=60000, attach_as="the park area within reach")
        assert_vega_canvas_rendered(page, PARK_AREA_SCATTER)
        _assert_scatter_holds_under_the_pointer(page, PARK_AREA_SCATTER, "Example 37's scatter")
        cells = _stored_rows(page, PARK_AREA_CELLS)
        heat = _niteroi_summers_of(cells)
        with open(os.path.join(REPO_ROOT, *NITEROI_PARKS), encoding="utf-8") as handle:
            all_parks = sum(park["properties"]["area"] for park in json.load(handle)["features"]) / 1e6
        area = np.array([cell[PARK_AREA_WITHIN_500_M] for cell in cells], dtype=float)
        assert (area >= 0).all() and area.max() <= all_parks and len(np.unique(area)) >= 20, (
            all_parks, sorted(set(area.tolist()))[:30],
        )
        record_property("cells_on_land", len(cells))
        record_property("slope_c_per_km2", round(float(np.polyfit(area, heat, 1)[0]), 3))
        record_property("correlation", round(float(np.corrcoef(area, heat)[0, 1]), 3))

    @pytest.mark.only_workflows(EXAMPLE_39)
    def test_the_loops_problem_labels_are_binned_drawn_and_listed_by_cell(self, loaded_workflow, record_property):
        """Example 39 as it ships: its Python step keeps Project Sidewalk's
        problem labels in the Loop's box, and its Autark data node bins them,
        the table of its input, into a heatmap whose cells count the labels
        within about 100 m of their center. The map draws the counts in reds
        beside its layer menu: its legend, titled as its layer, runs from 0 to
        the greatest count, and its darkest pixels lie in a cell that holds
        it. The Python step lists
        each cell that holds labels once, the most first: each count a whole
        number no greater than the labels kept, each mean severity on Project
        Sidewalk's scale, 1 to 3, where the labels have one, and empty where
        none does. The labels kept, the cells that hold labels and the greatest
        count with its place are recorded as the run's properties, which the
        walkthrough states, as soon as they are read."""
        page = self.page
        self._execute_all_playable_nodes()

        documents = {node.id: json.loads(node.content) for node in self.spec.nodes
                     if node.id in (PROBLEM_HEATMAP, PROBLEM_MAP)}
        grid = documents[PROBLEM_HEATMAP]["data"][1]["grid"]
        rows, columns = grid["rows"], grid["columns"]
        title = documents[PROBLEM_MAP]["map"]["layerRefs"][0]["title"]

        kept = _stored_rows(page, LOOP_PROBLEMS)
        cells = _stored_rows(page, PROBLEM_CELLS)
        record_property("labels_kept", len(kept))
        record_property("cells_with_labels", len(cells))
        record_property("cells", rows * columns)
        record_property("cells_with_no_severity", sum(_empty_cell(cell[MEAN_SEVERITY]) for cell in cells))
        record_property("peak_labels", cells[0][PROBLEM_LABELS] if cells else None)
        record_property("peak_cell", json.dumps(cells[0] if cells else None))
        record_property("top_cells", json.dumps(cells[:8]))

        assert_autark_map_drawn(page, PROBLEM_MAP, timeout=60000, attach_as="the problem labels' heatmap")
        kept_types = {label["label_type"] for label in kept}
        assert kept and kept_types <= PROBLEM_TYPES, sorted(kept_types)
        counts = [cell[PROBLEM_LABELS] for cell in cells]
        places = [(int(cell["row"]), int(cell["column"])) for cell in cells]
        assert 0 < len(cells) < rows * columns, (len(cells), rows, columns)
        assert all(float(count).is_integer() and 1 <= count <= len(kept) for count in counts), counts
        assert counts == sorted(counts, reverse=True), counts
        assert len(set(places)) == len(places), places
        assert all(0 <= row < rows and 0 <= column < columns for row, column in places), places
        low, high = SEVERITY_SCALE
        severities = [cell[MEAN_SEVERITY] for cell in cells if not _empty_cell(cell[MEAN_SEVERITY])]
        off_the_scale = [severity for severity in severities if not low <= severity <= high]
        assert severities and not off_the_scale, f"mean severities off Project Sidewalk's {low} to {high}: {off_the_scale}"

        # The map shows its layer menu and its legend, which runs from no label
        # to the greatest count, and the darkest of the map's pixels lie in a
        # cell that holds it.
        peak = cells[0]
        assert_map_legend(page, PROBLEM_MAP, title, (0, peak[PROBLEM_LABELS]))
        assert_raster_darkest_in(
            page, PROBLEM_MAP, rows, columns,
            [place for place, count in zip(places, counts) if count == counts[0]],
            attach_as="the heatmap's greatest cell",
        )

    @pytest.mark.only_workflows(EXAMPLE_40)
    def test_the_tallest_buildings_light_each_other_in_the_chart_and_on_the_map(
            self, loaded_workflow, record_property):
        """Example 40 as it ships: its Python step keeps the Loop's buildings
        at least as tall as its Minimum height, 100 m to start with, the
        tallest first and a tie by id, as the Data Catalog's file holds them.
        The chart draws them, and the map draws them in 3D under its legend,
        titled as its layer, over its fixed range. The two views are linked
        both ways by the buildings' id: a click on the tallest building's bar
        lights that building alone, in the chart and on the map, and so does a
        pick on a building of the map; each is taken back after. The buildings
        kept are recorded as the run's properties, which the walkthrough
        states, as soon as they are read."""
        from utk_curio.backend.app.execution.code_references import effective_value

        from .utils import REPO_ROOT

        page = self.page
        self._execute_all_playable_nodes()

        step = next(node for node in self.spec.nodes if node.id == TALL_BUILDINGS)
        minimum = next(effective_value(widget) for widget in step.widgets if widget["name"] == MIN_HEIGHT)
        with open(os.path.join(REPO_ROOT, *LOOP_BUILDINGS), encoding="utf-8") as handle:
            buildings = [feature["properties"] for feature in json.load(handle)["features"]]
        expected = sorted(
            ((int(building[BUILDING_ID]), round(float(building["height"]), 6))
             for building in buildings if float(building["height"]) >= minimum),
            key=lambda pair: (-pair[1], pair[0]),
        )
        kept = [(int(row[BUILDING_ID]), round(float(row["height"]), 6)) for row in _stored_rows(page, TALL_BUILDINGS)]
        record_property("minimum_height", minimum)
        record_property("buildings_kept", len(kept))
        record_property("tallest", json.dumps(kept[:6]))
        record_property("shortest_kept", json.dumps(kept[-1:]))
        assert kept and kept == expected, (
            f"the step kept {kept!r}, not the buildings of {minimum} m or more, the tallest first: {expected!r}"
        )

        assert_vega_canvas_rendered(page, EXAMPLE_40_CHART)
        assert_autark_map_drawn(page, EXAMPLE_40_MAP, timeout=60000, attach_as="the tallest buildings in 3D")
        layer = next(json.loads(node.content) for node in self.spec.nodes
                     if node.id == EXAMPLE_40_MAP)["map"]["layerRefs"][0]
        assert_map_legend(page, EXAMPLE_40_MAP, layer["title"], tuple(layer["colorMapRange"]))

        def map_lit():
            state = page.evaluate(_MAP_LIT_KEYS_JS, [EXAMPLE_40_MAP, BUILDING_ID])
            return sorted(state["lit"]) if state and "lit" in state else state

        def bars_lit():
            ids = page.evaluate(_VEGA_LIT_KEYS_JS, [EXAMPLE_40_CHART, BUILDING_ID])
            return None if ids is None else sorted(ids)

        _wait_until(page, map_lit, [], "the map lights before any click")
        _wait_until(page, bars_lit, [], "the chart lights before any pick")

        # A click on the tallest building's bar lights that building alone, in
        # the chart it was made in too.
        tallest = kept[0][0]
        chart = f"#vega{EXAMPLE_40_CHART} canvas"
        frame_node(page, EXAMPLE_40_CHART)
        dismiss_toasts(page)
        middle = page.evaluate(_VEGA_MARK_MIDDLE_JS, [EXAMPLE_40_CHART, BUILDING_ID, tallest])
        assert middle, f"the chart draws no bar for building {tallest}"
        x, y = assert_in_view(page, *middle, f"building {tallest}'s bar")
        assert page.evaluate(_ON_TOP_JS, [chart, x, y]), f"something covers building {tallest}'s bar"
        page.mouse.click(x, y)
        _wait_until(page, map_lit, [tallest], f"the map lights, after a click on building {tallest}'s bar")
        _wait_until(page, bars_lit, [tallest], f"the chart lights, after a click on building {tallest}'s bar")
        # Vega-Lite clears a point selection on a double-click in its view.
        box = page.locator(chart).first.bounding_box()
        page.mouse.dblclick(*assert_in_view(
            page, box["x"] + box["width"] - 2, box["y"] + 2, "the corner of the chart"))
        _wait_until(page, map_lit, [], "the map lights, once the click is taken back")
        _wait_until(page, bars_lit, [], "the chart lights, once the click is taken back")

        # A pick on a building of the map lights its bar alone in the chart.
        canvas = f"#autk-grammar-map-{EXAMPLE_40_MAP}"
        frame_node(page, EXAMPLE_40_MAP)
        dismiss_toasts(page)
        point = mark_point(page, canvas, (0.5, 0.5))
        assert point, "the map shows no building to pick"
        x, y = assert_in_view(page, point["x"], point["y"], "a building of the map")
        assert page.evaluate(_ON_TOP_JS, [canvas, x, y]), "something covers the building to pick"
        page.mouse.dblclick(x, y)
        deadline = time.monotonic() + 30
        picked = map_lit()
        while not (isinstance(picked, list) and len(picked) == 1) and time.monotonic() < deadline:
            page.wait_for_timeout(200)
            picked = map_lit()
        assert isinstance(picked, list) and len(picked) == 1, f"a pick on the map lights {picked!r}, not one building"
        _wait_until(page, bars_lit, picked, f"the chart lights, after a pick on building {picked[0]}")
        # A pick on the same spot takes it back.
        page.mouse.dblclick(x, y)
        _wait_until(page, map_lit, [], "the map lights, once the pick is taken back")
        _wait_until(page, bars_lit, [], "the chart lights, once the pick is taken back")

    @pytest.mark.only_workflows(EXAMPLE_33)
    def test_a_blocks_player_lights_the_frames_from_its_start_to_where_it_stands(self, loaded_workflow):
        """Example 33 as it ships, on CI's stand-ins (``utils/stand_ins.py``):
        the tiny SAM 3 planted as fetched, and the walk's 8 s recorded clip and
        three GPS fixes, cached for the account.

        Segment Images gives one row per frame Sample Video Frames sampled,
        and each is placed on the walk. The walk is cut where its fixes first
        pass a street corner, and Split Video makes a block of each cut, a
        video whose ``t_s`` is its first frame in the walk's time, within a
        frame of the cut, with the cut's columns. Each block's shares count
        the frames whose ``t_s`` it holds. The block's player lights on the
        map exactly the frames from the block's ``t_s`` to where it stands, in
        the walk's time, read from the nodes' own outputs: none before it
        plays, some after a seek to 1 s into the block, and fewer after a seek
        back to 0.2 s. On CI's stand-ins the one block starts 5.7 s into the
        walk, so a player that read the block's own time from 0 would light
        other frames. The map is never drawn again for the range.

        Frames, each after the checks of what it shows: the map before the
        block plays and at 1 s into it, and the block's card at 1 s with its
        video hidden, whose picture is wherever the browser's seek landed.
        """
        page = self.page
        self._execute_all_playable_nodes()

        # The frames, each placed on the walk at its t_s.
        frames = _stored_rows(page, FRAME_SEGMENTS)
        assert frames, "Segment Images gave no frame"
        placed = sorted(round(point["t_s"], 6) for point in _stored_rows(page, FRAMES_ON_WALK))
        assert placed == sorted(round(row["t_s"], 6) for row in frames), placed
        # One block per cut, from within a frame of it, keeping its columns.
        cuts = _stored_rows(page, WALK_CUTS)
        blocks = sorted(_stored_rows(page, WALK_BLOCKS), key=lambda row: row["block"])
        assert cuts and [row["block"] for row in blocks] == list(range(1, len(cuts) + 1)), (cuts, blocks)
        for cut, block in zip(cuts, blocks):
            assert block["kind"] == "video" and block["t_s"] < block["end_s"], block
            assert abs(block["t_s"] - cut["t_s"]) < 1 / block["fps"], (cut, block)
            assert all(_same_cell(block[key], cut[key]) for key in ("street", "from", "to")), (cut, block)
        # Each block's share of frames showing a label, of the frames it holds.
        labels = _code_settings(self.spec, FRAME_SEGMENTS)["labels"]
        shares = _stored_rows(page, BLOCK_SHARES)
        assert len(shares) == len(blocks) * len(labels), shares
        for block in blocks:
            inside = [row for row in frames if block["t_s"] <= row["t_s"] < block["end_s"]]
            for label in labels:
                (share,) = [row for row in shares if row["block"] == block["block"] and row["label"] == label]
                seen = sum(row[label.replace(" ", "_") + "_objects"] > 0 for row in inside)
                assert share["frames"] == len(inside), (block, share)
                expected = 100 * seen / len(inside) if inside else 0.0
                assert abs(share["share"] - expected) <= 0.05 + 1e-9, (block, label, share, expected)

        block = blocks[0]

        def lit_at(at: float) -> list[float]:
            return [t for t in placed if block["t_s"] <= t <= block["t_s"] + at]

        # The seek lights some frames, the seek back fewer, and a player that
        # read the block's own time from 0 would light others.
        assert 0 < len(lit_at(BLOCK_SEEK_S)), (block["t_s"], placed)
        assert len(lit_at(BLOCK_SEEK_BACK_S)) < len(lit_at(BLOCK_SEEK_S)), (block["t_s"], placed)
        assert lit_at(BLOCK_SEEK_S) != [t for t in placed if t <= BLOCK_SEEK_S], (block["t_s"], placed)

        def map_lit():
            state = page.evaluate(_MAP_LIT_T_S_JS, FRAMES_MAP)
            if not state or "lit" not in state or state["drawn"] != len(placed):
                return state
            return sorted(round(t, 6) for t in state["lit"])

        map_canvas = f"#autk-grammar-map-{FRAMES_MAP}"
        assert page.evaluate(_KEEP_CANVAS_JS, map_canvas), f"the map has no canvas {map_canvas}"
        _wait_until(page, map_lit, [], "Before the block plays, the map lights the frames at")
        save_node_closeup(page, self.spec.filepath, FRAMES_MAP, test_name="frames_map_before_playing",
                          sweep_toasts=True)

        # The block plays through the media route: the link its card asks for
        # the block's file is what the player plays.
        frame_node(page, BLOCK_CARDS)
        link = f"/api/datasets/{block['dataset_id']}/media/{quote(str(block['file_id']), safe='')}/link"
        with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.split("?")[0].endswith(link), timeout=60000,
        ) as asked:
            node_locator(page, BLOCK_CARDS).get_by_role("button", name=_play_name(block), exact=True).click()
        assert asked.value.ok, f"the block's link answered {asked.value.status}"
        url = asked.value.json()["url"]
        page.wait_for_function(
            "(selector) => { const v = document.querySelector(selector); return !!v && v.readyState >= 1; }",
            arg=BLOCK_VIDEO, timeout=60000,
        )
        page.evaluate("(selector) => document.querySelector(selector).pause()", BLOCK_VIDEO)
        player = page.evaluate(_PLAYER_JS, BLOCK_VIDEO)
        assert player["src"].endswith(url), f"the player plays {player['src']}, not the link {url}"
        assert abs(player["duration"] - block["duration_s"]) < 0.1, (player, block["duration_s"])

        def seek(at: float) -> None:
            stands = page.evaluate(_SEEK_JS, [BLOCK_VIDEO, at])
            assert stands == at, f"a seek to {at} s left the player at {stands} s"

        seek(BLOCK_SEEK_S)
        _wait_until(page, map_lit, lit_at(BLOCK_SEEK_S),
                    f"At {BLOCK_SEEK_S} s into block 1, the map lights the frames at")
        save_node_closeup(page, self.spec.filepath, FRAMES_MAP, test_name="frames_map_at_1_s", sweep_toasts=True)
        page.evaluate("(selector) => { document.querySelector(selector).style.visibility = 'hidden'; }", BLOCK_VIDEO)
        try:
            save_node_closeup(page, self.spec.filepath, BLOCK_CARDS, test_name="block_card_at_1_s",
                              sweep_toasts=True)
        finally:
            page.evaluate("(selector) => { document.querySelector(selector).style.visibility = ''; }", BLOCK_VIDEO)
        seek(BLOCK_SEEK_BACK_S)
        _wait_until(page, map_lit, lit_at(BLOCK_SEEK_BACK_S),
                    f"Back at {BLOCK_SEEK_BACK_S} s into block 1, the map lights the frames at")
        assert page.evaluate(_SAME_CANVAS_JS, map_canvas), "the map was drawn again for the player's range"

    @pytest.mark.only_workflows(*MAPS_BELOW_A_STEP)
    def test_solve_takes_each_map_whose_tables_a_step_made(self, loaded_workflow, current_server):
        """Solve this node takes each map and plot as it ships, once the steps
        above it ran here, and knows the tables of all but those below an Autark
        node that computes, which only a browser makes, and below the one step
        that hands on too much. Last of the class: a node Solve worked on shows
        its agent, which no frame before it does."""
        # A file is loaded as a new dataflow, which its first save gives an id.
        project_id = save_dataflow_and_settle_header(self.page)["id"]
        self._execute_all_playable_nodes()
        _wait_for_no_node_running(self.page)
        maps = maps_below_a_step(_dataflow_of(self.spec.filepath))

        known = assert_solve_takes_them(current_server, self.token, project_id, maps)

        read = os.path.basename(self.spec.filepath) != MORE_THAN_SOLVE_READS
        assert known == {node_id for node_id, there in maps.items() if there and read}, (
            f"of the maps and plots {maps}, Solve knew the tables of {known}")

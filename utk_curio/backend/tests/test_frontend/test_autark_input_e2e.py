"""Playwright E2E: the Autark node reads its input the way the Vega-Lite node does.

A fresh Autark node opens empty; wired to a loader it says the loader has not
run, and when the loader runs it fills with a starter document chosen from the
input (``utils/autkDefaultSpec.ts``). An input it cannot draw is refused with the
reason, in the node body and in its error, instead of an empty map under a green
Done. A layer autk-db refuses, here for a polygon that collapses on its 1 cm
grid, gives autk-db's reason alone, with no CRS advice (#899), and a map that
only draws that layer, which goes without autk-db, draws it. A DataFrame with
a geometry column is drawn. A node with several inputs draws a layer from each
(#662), and a layer chip on an input of one frame with no layer name draws that
frame, whatever the chip names. A table the document does not draw, loaded
first, would clip the one it draws, so only the tables it names are loaded (#886).
A table is drawn at its place whatever coordinate system its node's code put it
in, and one in a system no authority has a code for is refused in words.

The first test needs no WebGPU. The others run the Autark node, which does: they
fail without an adapter.

The two refusal tests also run ``held``: the map is still drawing the loader's
rows on its own when its Play is clicked, and the Play's run reaches the map
late (``_MAP_DRAWS_FIRST_JS``), the order run 46179807052 had. Another test
holds that drawing until the Play's run has reached the map
(``_OVERTAKEN_DRAWING_JS``): the run ends once the Play's own drawing hands on.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_input_e2e.py -v
"""

from __future__ import annotations

import json
import time
from io import BytesIO
from typing import TYPE_CHECKING

import allure
import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .utils import (
    CLOSEUP_PIXEL_THRESHOLD,
    _AUTK_MAP_PIXELS_JS,
    _compare_images,
    assert_autark_map_drawn,
    changed_pixels,
    node_locator,
    play_node,
    play_node_and_wait_for_its_run,
    read_node_error_text,
    require_owner_view,
    require_webgpu,
    run_all_and_wait,
    run_node_and_wait,
    run_node_and_wait_for_the_maps_it_feeds,
    set_node_code,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
    webgpu_adapter,
)
from .utils.images import _image_to_png_bytes
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

LOADER_ID = "autk-input-loader"
AUTK_ID = "autk-input-map"
MAP_ON_INPUT = json.dumps({"map": {"layerRefs": [{"dataRef": "input_0"}]}}, indent=2)
#: The same map in a workspace the document sets up, which autk-db holds: a map
#: that only draws its input goes without it (adapters/node/autkDrawnDirectly.ts).
MAP_ON_A_GRID = json.dumps(
    {"workspaces": [{"coordinateFormat": "EPSG:3395", "precisionGrid": 0.01}], **json.loads(MAP_ON_INPUT)}, indent=2,
)

GDF_LOADER = (
    "import geopandas as gpd\n"
    "from shapely.geometry import Point\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    '    {"pop": [1, 2, 3]},\n'
    "    geometry=[Point(-87.63, 41.88), Point(-87.62, 41.89), Point(-87.61, 41.87)],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)
# The same loader with other points: the overtaken case changes the loader's
# code to this, so the map's Play runs the loader again.
GDF_LOADER_EDITED = (
    "import geopandas as gpd\n"
    "from shapely.geometry import Point\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    '    {"pop": [4, 5, 6]},\n'
    "    geometry=[Point(-87.64, 41.88), Point(-87.63, 41.89), Point(-87.62, 41.87)],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)
DF_WITHOUT_GEOMETRY = (
    "import pandas as pd\n"
    "\n"
    'return pd.DataFrame({"zone": ["n", "s"], "pop": [1, 2]})\n'
)
DF_WITH_GEOMETRY = (
    "import geopandas as gpd\n"
    "import pandas as pd\n"
    "from shapely.geometry import Point\n"
    "\n"
    "gdf = gpd.GeoDataFrame(\n"
    '    {"pop": [1, 2]},\n'
    "    geometry=[Point(-87.63, 41.88), Point(-87.62, 41.89)],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
    "return pd.DataFrame(gdf)\n"
)

# Three footprints as a table holds them, every row with every column: one with
# a height, one with only building:levels (its height null), one with neither.
# 2 km squares, so they fill much of the view autk-map opens on (its camera
# starts 10 km above the data).
_FOOTPRINTS = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    "gdf = gpd.GeoDataFrame(\n"
    '    {"building": ["yes", "yes", "yes"],\n'
    '     "height": [30.0, None, None],\n'
    '     "building:levels": [None, 8.0, None]},\n'
    "    geometry=[box(-87.700, 41.870, -87.676, 41.888),\n"
    "              box(-87.670, 41.870, -87.646, 41.888),\n"
    "              box(-87.640, 41.870, -87.616, 41.888)],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)
# The line a Discovery OpenStreetMap Buildings download's loader ends with.
TYPED_BUILDINGS = _FOOTPRINTS + 'gdf.metadata = {"layerType": "buildings"}\nreturn gdf\n'
UNTYPED_BUILDINGS = _FOOTPRINTS + "return gdf\n"

# A 10 x 10 grid of cells, each with its own value, so the map draws many
# colours (``assert_autark_map_drawn`` wants more than 8).
GRID_LOADER = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    "cells, pop = [], []\n"
    "for i in range(10):\n"
    "    for j in range(10):\n"
    "        x, y = -87.70 + 0.006 * i, 41.86 + 0.006 * j\n"
    "        cells.append(box(x, y, x + 0.005, y + 0.005))\n"
    "        pop.append(i * 10 + j)\n"
    'return gpd.GeoDataFrame({"pop": pop}, geometry=cells, crs="EPSG:4326")\n'
)

# The grid above in each coordinate system a map below reads it in: degrees, UTM
# zone 16 as a PROJ text, which holds no code, ArcGIS's US Albers by ESRI's code,
# and a weather model's own, on a sphere, which no authority has a code for.
GRID_SYSTEMS = {
    "degrees": "EPSG:4326",
    "utm": "+proj=utm +zone=16 +datum=WGS84 +units=m",
    "albers": "ESRI:102003",
    "sphere": "+proj=lcc +lat_1=38.5 +lat_2=38.5 +lat_0=38.5 +lon_0=-97.5 +a=6371229 +b=6371229 +units=m",
}
# The ground under the grid, in degrees. autk-db cuts every later table of a map
# to the first it loads, so of a grid placed anywhere else nothing is left.
GROUND_LOADER = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    'return gpd.GeoDataFrame({"pop": [0]}, geometry=[box(-87.705, 41.855, -87.636, 41.924)], crs="EPSG:4326")\n'
)

# The grid above in two cities, Sao Paulo's as "a", first, and Chicago's as "b"
# (Renzo's repro in #886). autk-db makes the first table it loads the
# workspace's extent and crop layer, so a map of "b" handed "a" as well draws
# nothing.
TWO_CITIES_LOADER = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    "cities = {}\n"
    'for name, (x0, y0) in [("a", (-46.66, -23.58)), ("b", (-87.70, 41.86))]:\n'
    "    cells, pop = [], []\n"
    "    for i in range(10):\n"
    "        for j in range(10):\n"
    "            x, y = x0 + 0.006 * i, y0 + 0.006 * j\n"
    "            cells.append(box(x, y, x + 0.005, y + 0.005))\n"
    "            pop.append(i * 10 + j)\n"
    '    cities[name] = gpd.GeoDataFrame({"pop": pop}, geometry=cells, crs="EPSG:4326")\n'
    "return cities\n"
)

# A box and a polygon with no area: its three points lie on one line, so it
# collapses on autk-db's 1 cm grid whatever the CRS (Renzo's repro in #899).
FLAT_POLYGON_LOADER = (
    "import geopandas as gpd\n"
    "from shapely.geometry import Polygon, box\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    '    {"pop": [1, 2]},\n'
    "    geometry=[box(-87.70, 41.87, -87.69, 41.88),\n"
    "              Polygon([(-87.68, 41.87), (-87.675, 41.87), (-87.67, 41.87)])],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)

_GRAMMAR_EDITOR_JS = """(nodeId) => {
    const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
    const ed = editors.find((e) => {
        const model = e.getModel();
        const path = model && model.uri && model.uri.path;
        return !!path && path.includes(`grammar-${nodeId}`);
    });
    return ed ? ed.getValue() : null;
}"""


def _pairs_spec(pairs: list[tuple[str, str, str, str]]) -> dict:
    """One Data Loading node feeding one Autark node per row of *pairs*:
    ``(loader_id, loader_code, autark_id, autark_content)``."""
    node = lambda node_id, node_type, x, y, content: {  # noqa: E731
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }
    nodes, edges = [], []
    for row, (loader_id, loader_code, autark_id, autark_content) in enumerate(pairs):
        nodes += [
            node(loader_id, "curio.builtin/data-loading", 0, 520 * row, loader_code),
            node(autark_id, "curio.builtin/autk-grammar", 645, 520 * row, autark_content),
        ]
        edges.append({
            "id": f"reactflow__edge-{loader_id}out-{autark_id}in",
            "source": loader_id,
            "target": autark_id,
        })
    return {
        "dataflow": {
            "name": "Autark input",
            "task": "",
            "timestamp": 1789193389280,
            "provenance_id": "Autark input",
            "nodes": nodes,
            "edges": edges,
        }
    }


def _spec(loader_code: str, autark_content: str) -> dict:
    return _pairs_spec([(LOADER_ID, loader_code, AUTK_ID, autark_content)])


def _open(page, app_frontend, current_server, *, username: str, spec: dict) -> None:
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Autark Input",
        username=username,
        project_name="Autark input",
        project_spec=spec,
    )
    require_owner_view(page)
    for node in spec["dataflow"]["nodes"]:
        node_locator(page, node["id"]).wait_for(state="visible", timeout=45000)


def _empty_reason(page, node_id: str) -> str | None:
    return node_locator(page, node_id).locator("[data-curio-node-empty]").first.get_attribute(
        "data-curio-node-empty", timeout=15000,
    )


def _open_output(page, node_id: str) -> None:
    # A finished run already shows the Output pane, and the node's outcome
    # banner can sit over the tab, so click only when it is not the active one.
    tab = node_locator(page, node_id).locator('.nav-link[data-rr-ui-event-key="output"]').first
    tab.wait_for(state="visible", timeout=15000)
    if "active" not in (tab.get_attribute("class") or ""):
        tab.dispatch_event("click")


#: How long the held case keeps the map's own drawing waiting for its input
#: when no Play of the map comes first.
OWN_DRAW_HOLD_MS = 8000

#: How long after the Play's run starts the held case lets it reach the map.
LATE_PLAY_RUN_MS = 10000

#: The longest the held case keeps a Play clicked before the map's own drawing
#: asks for its input.
HELD_CLICK_MS = 30000

# Before the app's own scripts, for the held case: the order run 46179807052
# had, made to happen every time. Running the loader hands the map its rows,
# and once that run ends the map draws them on its own (UniversalNode's draw of
# an input that lands), outside any run. A Play of the map is a second run.
#
# 1. A Play of *map* clicked before that drawing asks for its input is held
#    until it does: the map is drawing when its Play reaches the app.
# 2. That drawing's read of its input, a read of an output while no run holds
#    the run guard, is held until the page asks the server for the Play's run
#    (or OWN_DRAW_HOLD_MS), then answered 503, as is every read of an output
#    until the Play's run reaches the map. The drawing refuses its input as
#    "0 rows arrived", which tells it apart from the Play's own refusal.
# 3. The Play's run's stream is held until LATE_PLAY_RUN_MS after it started:
#    the map shows its own drawing's refusal all that time.
#
# window.__curioTestMapDrawsFirst records what was held, for the guard below.
_MAP_DRAWS_FIRST_JS = r"""(map, ownDrawHoldMs, latePlayRunMs, heldClickMs) => {
    if (window.top !== window) return;
    const state = window.__curioTestMapDrawsFirst = {
        heldClicks: 0, heldReads: 0, refusedReads: 0, playRunHeld: false,
    };
    const realFetch = window.fetch.bind(window);
    const runActive = () => !!document.querySelector('[data-run-active="true"]');
    let phase = 'own-draw';
    let readSeen = false;
    let heldClick = null;
    let dispatching = false;
    let playClicked = false;
    let playStartedAt = null;
    const reads = [];
    const refused = () => {
        state.refusedReads += 1;
        return new Response('held by the test', { status: 503 });
    };
    const refuseTheOwnDraw = () => {
        if (phase !== 'own-draw') return;
        phase = 'refused';
        reads.splice(0).forEach((answer) => answer(refused()));
    };
    const releaseTheClick = () => {
        const play = heldClick;
        heldClick = null;
        if (!play) return;
        dispatching = true;
        try {
            play.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
        } finally {
            dispatching = false;
        }
    };

    window.addEventListener('click', (event) => {
        const play = event.target && event.target.closest
            && event.target.closest(`.react-flow__node[data-id="${map}"] svg.fa-circle-play`);
        if (!play) return;
        if (dispatching || readSeen || phase !== 'own-draw') {
            playClicked = true;
            return;
        }
        event.stopImmediatePropagation();
        event.preventDefault();
        if (heldClick) return;
        heldClick = play;
        state.heldClicks += 1;
        setTimeout(releaseTheClick, heldClickMs);
    }, true);

    window.fetch = (input, init) => {
        const url = typeof input === 'string' ? input : String((input && input.url) || input || '');
        const method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
        if (/\/outputs\/get\?/.test(url)) {
            if (phase === 'own-draw' && !runActive()) {
                state.heldReads += 1;
                if (!readSeen) {
                    readSeen = true;
                    setTimeout(refuseTheOwnDraw, ownDrawHoldMs);
                    setTimeout(releaseTheClick, 0);
                }
                return new Promise((answer) => reads.push(answer));
            }
            if (phase === 'refused') return Promise.resolve(refused());
        }
        if (playClicked && playStartedAt === null && method === 'POST'
            && /\/api\/projects\/[^/?]+\/runs$/.test(url)) {
            playStartedAt = Date.now();
            refuseTheOwnDraw();
        } else if (playStartedAt !== null && phase === 'refused'
            && /\/api\/runs\/[^/?]+\/stream/.test(url)) {
            state.playRunHeld = true;
            return new Promise((resolve, reject) => {
                setTimeout(() => {
                    phase = 'play';
                    realFetch(input, init).then(resolve, reject);
                }, Math.max(0, playStartedAt + latePlayRunMs - Date.now()));
            });
        }
        return realFetch(input, init);
    };
}"""


def _map_draws_first_script(map_id: str) -> str:
    """``_MAP_DRAWS_FIRST_JS`` as an init script for the map node *map_id*."""
    return (
        f"({_MAP_DRAWS_FIRST_JS})({json.dumps(map_id)}, {OWN_DRAW_HOLD_MS}, "
        f"{LATE_PLAY_RUN_MS}, {HELD_CLICK_MS});"
    )


def _assert_the_map_drew_first(page) -> None:
    """The held case held what it plays: the map's own drawing asked for its
    input and was refused it, and the Play's run reached the map late. Without
    these the case would pass without the order run 46179807052 had."""
    held = page.evaluate("() => window.__curioTestMapDrawsFirst || null")
    assert held and held["heldReads"] >= 1 and held["refusedReads"] >= 1 and held["playRunHeld"], (
        f"the held case did not hold the steps it plays: {held!r}"
    )


#: How long after the Play's run reaches the map the overtaken case lets the
#: map's own drawing read its input: by then the Play's document waits behind
#: that drawing.
OVERTAKEN_RELEASE_MS = 500

#: The longest the overtaken case holds the map's own drawing waiting for the
#: Play's run to reach the map. Past it the held reads answer, and the test
#: fails at once, naming a Play that never reached the map.
OVERTAKEN_HOLD_MS = 30000

# Before the app's own scripts, for the overtaken case: the order dev 0.17.448
# showed when #1662 was checked there, made to happen every time. Running the
# loader hands the map its rows, and once that run ends the map draws them on
# its own, outside any run. A Play of the map is a second run.
#
# 1. Once a run has ended, every read of an output made while no run holds the
#    run guard is held, for OVERTAKEN_HOLD_MS at most: the map's own drawing of
#    the loader's rows waits for its input, under way.
# 2. The test plays the map. Once the Play's run reaches the map, its
#    `triggerExec` goes up (read through window.__curio_reactFlow), and
#    OVERTAKEN_RELEASE_MS later the held reads answer: the drawing under way
#    ends while the Play's own drawing waits behind it.
# 3. Each read of an output is recorded, with the file it reads, when it was
#    asked and when it was answered. Each time the run guard comes down, what
#    the map shows then is recorded, and so is each status the map shows.
#
# window.__curioTestOvertaken records it all, for the checks below.
_OVERTAKEN_DRAWING_JS = r"""(map, releaseMs, holdMs) => {
    if (window.top !== window) return;
    const state = window.__curioTestOvertaken = {
        heldReads: 0, triggerAtHold: null, triggerSeenAt: null, releasedAt: null,
        holdTimedOut: false, reads: [], guardDowns: [], statuses: [],
    };
    const realFetch = window.fetch.bind(window);
    const mapNode = `.react-flow__node[data-id="${map}"]`;
    const runActive = () => !!document.querySelector('[data-run-active="true"]');
    const statusOf = () => {
        const el = document.querySelector(`${mapNode} [data-curio-node-status]`);
        return el ? el.getAttribute('data-curio-node-status') : null;
    };
    const triggerOf = () => {
        const flow = window.__curio_reactFlow;
        const node = flow && flow.getNode(map);
        return node && node.data ? (node.data.triggerExec || 0) : null;
    };
    let runsEnded = 0;
    let phase = 'before';
    const held = [];
    const release = () => {
        if (phase === 'released') return;
        phase = 'released';
        state.releasedAt = Date.now();
        held.splice(0).forEach((answer) => answer());
    };
    const waitForThePlay = () => {
        const poll = setInterval(() => {
            const trigger = triggerOf();
            if (trigger === null || trigger <= state.triggerAtHold) return;
            clearInterval(poll);
            state.triggerSeenAt = Date.now();
            setTimeout(release, releaseMs);
        }, 20);
        setTimeout(() => {
            if (phase === 'released' || state.triggerSeenAt !== null) return;
            clearInterval(poll);
            state.holdTimedOut = true;
            release();
        }, holdMs);
    };
    new MutationObserver((records) => {
        for (const record of records) {
            if (record.attributeName === 'data-run-active') {
                if (record.oldValue !== 'true') continue;
                runsEnded += 1;
                state.guardDowns.push({ at: Date.now(), map: statusOf(), trigger: triggerOf() });
            } else if (record.target.closest && record.target.closest(mapNode)) {
                const status = record.target.getAttribute('data-curio-node-status');
                const last = state.statuses[state.statuses.length - 1];
                if (!last || last.status !== status) state.statuses.push({ at: Date.now(), status });
            }
        }
    }).observe(document, {
        subtree: true, attributes: true, attributeOldValue: true,
        attributeFilter: ['data-run-active', 'data-curio-node-status'],
    });
    window.fetch = (input, init) => {
        const url = typeof input === 'string' ? input : String((input && input.url) || input || '');
        if (!/\/outputs\/get\?/.test(url)) return realFetch(input, init);
        const file = new URL(url, window.location.href).searchParams.get('fileName');
        const read = { file, askedAt: Date.now(), answeredAt: null, held: false };
        state.reads.push(read);
        const answer = () => realFetch(input, init).then((response) => {
            read.answeredAt = Date.now();
            return response;
        });
        if (phase !== 'released' && runsEnded > 0 && !runActive()) {
            read.held = true;
            state.heldReads += 1;
            if (phase === 'before') {
                phase = 'holding';
                state.triggerAtHold = triggerOf();
                waitForThePlay();
            }
            return new Promise((resolve, reject) => {
                held.push(() => answer().then(resolve, reject));
            });
        }
        return answer();
    };
}"""

# True once the map draws its input on its own, outside any run, and that
# drawing waits for its input (`_OVERTAKEN_DRAWING_JS`).
_OWN_DRAWING_WAITS_JS = """(map) => {
    const state = window.__curioTestOvertaken;
    const el = document.querySelector(`.react-flow__node[data-id="${map}"] [data-curio-node-status]`);
    return !!state && state.heldReads > 0 && state.releasedAt === null
        && !!el && el.getAttribute('data-curio-node-status') === 'running';
}"""

# True once the run guard has come down after the Play's run reached the map,
# or the hold ran out with no Play reaching the map.
_PLAY_RUN_ENDED_JS = """() => {
    const state = window.__curioTestOvertaken;
    if (!state) return false;
    if (state.holdTimedOut) return true;
    return state.triggerSeenAt !== null
        && state.guardDowns.some((down) => down.at >= state.triggerSeenAt);
}"""


def _overtaken_drawing_script(map_id: str) -> str:
    """``_OVERTAKEN_DRAWING_JS`` as an init script for the map node *map_id*."""
    return (
        f"({_OVERTAKEN_DRAWING_JS})({json.dumps(map_id)}, {OVERTAKEN_RELEASE_MS}, "
        f"{OVERTAKEN_HOLD_MS});"
    )


def _overtaken_record(page) -> dict:
    return page.evaluate("() => window.__curioTestOvertaken || null")


def test_a_fresh_autark_node_fills_from_its_input(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _open(page, app_frontend, current_server, username="autark_input_starter", spec=_spec(GDF_LOADER, ""))
    node_locator(page, AUTK_ID).locator(".monaco-editor").first.wait_for(state="attached", timeout=30000)

    # An edge alone carries no schema: nothing is written, and the body says
    # what a Vega-Lite chart says in the same place.
    before = page.evaluate(_GRAMMAR_EDITOR_JS, AUTK_ID)
    assert before is None or before.strip() in ("", "{}"), f"filled before its input ran: {before!r}"
    _open_output(page, AUTK_ID)
    assert _empty_reason(page, AUTK_ID) == "upstream-not-run"

    run_node_and_wait(page, LOADER_ID, node_type="DATA_LOADING", timeout_ms=120000)
    page.wait_for_function(
        "(nodeId) => { const v = (" + _GRAMMAR_EDITOR_JS + ")(nodeId); return !!v && v.includes('layerRefs'); }",
        arg=AUTK_ID,
        timeout=60000,
    )
    starter = json.loads(page.evaluate(_GRAMMAR_EDITOR_JS, AUTK_ID))
    assert starter == {
        "map": {"layerRefs": [{
            "dataRef": "input_0",
            "title": "pop",
            "getFnv": "pop",
            "getFnvType": "quantitative",
            "colorMapInterpolator": "interpolateViridis",
        }]},
    }, starter


@pytest.mark.parametrize("play_run", ["prompt", "held"])
def test_a_dataframe_without_geometry_is_refused_with_the_reason(
    app_frontend: "FrontendPage", current_server: str, page, play_run,
):
    """*play_run* ``held`` plays the order run 46179807052 had
    (``_MAP_DRAWS_FIRST_JS``): the map is drawing the loader's rows on its own
    when its Play is clicked, and the Play's run reaches the map late."""
    if play_run == "held":
        page.add_init_script(_map_draws_first_script(AUTK_ID))
    _open(page, app_frontend, current_server, username="autark_input_refused",
          spec=_spec(DF_WITHOUT_GEOMETRY, MAP_ON_INPUT))
    require_webgpu(page)

    # The loader's run hands the map its rows, which the map draws on its own,
    # and the Play is a second run of it: each wait is for the run it names.
    run_node_and_wait_for_the_maps_it_feeds(page, LOADER_ID, [AUTK_ID], node_type="DATA_LOADING", timeout_ms=120000)
    status = play_node_and_wait_for_its_run(page, AUTK_ID, node_type="autk-grammar", timeout_ms=120000)
    assert status == "error", "an input with no geometry must not end in Done"

    error = read_node_error_text(node_locator(page, AUTK_ID)) or ""
    assert "input_0 has no geometry column" in error, error
    assert "not at fault" in error, error
    _open_output(page, AUTK_ID)
    assert _empty_reason(page, AUTK_ID) == "geometry-unresolved"
    if play_run == "held":
        _assert_the_map_drew_first(page)


@pytest.mark.parametrize("play_run", ["prompt", "held"])
def test_a_polygon_that_collapses_on_the_grid_is_refused_with_autk_dbs_reason_alone(
    app_frontend: "FrontendPage", current_server: str, page, play_run,
):
    """#899: autk-db refuses a layer when one of its polygons collapses on the
    workspace's 1 cm grid, which the document here sets up. The node's error is
    autk-db's message under the layer's name. It carries no CRS advice, since
    the coordinates are the degrees the frame declares; autk-grammar 4.4.0 added
    that advice to every load error.

    *play_run* ``held`` plays the order run 46179807052 had, as the test above
    does."""
    if play_run == "held":
        page.add_init_script(_map_draws_first_script(AUTK_ID))
    _open(page, app_frontend, current_server, username="autark_input_grid",
          spec=_spec(FLAT_POLYGON_LOADER, MAP_ON_A_GRID))
    adapter = webgpu_adapter(page)
    assert adapter, f"running an Autark node needs a WebGPU adapter, which CI's GPU job has: {adapter}"

    run_node_and_wait_for_the_maps_it_feeds(page, LOADER_ID, [AUTK_ID], node_type="DATA_LOADING", timeout_ms=120000)
    status = play_node_and_wait_for_its_run(page, AUTK_ID, node_type="autk-grammar", timeout_ms=120000)
    assert status == "error", "a polygon that collapses on autk-db's grid must not end in Done"

    error = read_node_error_text(node_locator(page, AUTK_ID)) or ""
    assert 'Failed to load GeoJSON layer "input_0"' in error, error
    assert "collapses or invalidates a geometry in input_0" in error, error
    assert "coordinateFormat" not in error, error
    if play_run == "held":
        _assert_the_map_drew_first(page)


def test_a_map_that_only_draws_a_layer_draws_it_beside_a_polygon_with_no_area(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The same layer on a map that only draws its input, which goes without
    autk-db: the polygon with no area takes nothing from the box beside it. The
    map ends in Done, with both rows on it."""
    _open(page, app_frontend, current_server, username="autark_input_flat",
          spec=_spec(FLAT_POLYGON_LOADER, MAP_ON_INPUT))
    require_webgpu(page)

    run_node_and_wait_for_the_maps_it_feeds(page, LOADER_ID, [AUTK_ID], node_type="DATA_LOADING", timeout_ms=120000)
    status = play_node_and_wait_for_its_run(page, AUTK_ID, node_type="autk-grammar", timeout_ms=120000)
    assert status == "done", f"the map did not draw: {read_node_error_text(node_locator(page, AUTK_ID))}"
    state = page.evaluate("(id) => window.__curio_mapState(id)", AUTK_ID)
    assert (state["input_0"]["drawn"], state["input_0"]["rows"]) == (2, 2), state


def test_a_play_that_reaches_the_map_while_it_draws_its_input_ends_once_its_own_drawing_hands_on(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The map's own drawing of the loader's rows is under way when its
    Play's run reaches it (``_OVERTAKEN_DRAWING_JS``), the order dev 0.17.448
    showed. The loader's code changes while the map draws, so the Play's run
    runs the loader again and hands the map new rows, which the Play's own
    drawing reads. The drawing under way still hands on what it drew, but the
    run ends once the Play's own drawing has handed on: the run's guard comes
    down after that drawing's read of the new rows was answered, with the map
    already showing Done. Dev ended the run on the overtaken drawing's hand-on,
    while the map still showed it runs."""
    page.add_init_script(_overtaken_drawing_script(AUTK_ID))
    _open(page, app_frontend, current_server, username="autark_input_overtaken",
          spec=_spec(GDF_LOADER, MAP_ON_INPUT))
    adapter = webgpu_adapter(page)
    assert adapter, f"drawing an Autark map needs a WebGPU adapter, which CI's GPU job has: {adapter}"

    # The loader's run hands the map its rows. Once it ends, the map's own
    # drawing of them waits for its input.
    run_node_and_wait(page, LOADER_ID, node_type="DATA_LOADING", timeout_ms=120000)
    try:
        page.wait_for_function(_OWN_DRAWING_WAITS_JS, arg=AUTK_ID, timeout=60000, polling=100)
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the map's own drawing of the loader's rows never waited for its input: {_overtaken_record(page)!r}"
        ) from None

    # The loader's code changes, which runs nothing, and the map is played
    # while its own drawing is under way: the Play's run runs the loader again.
    set_node_code(page, LOADER_ID, GDF_LOADER_EDITED)
    play_node(page, AUTK_ID)
    try:
        page.wait_for_function(_PLAY_RUN_ENDED_JS, timeout=120000, polling=100)
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the Play's run did not end after it reached the map: {_overtaken_record(page)!r}"
        ) from None
    record = _overtaken_record(page)
    assert not record["holdTimedOut"], (
        f"the Play's run did not reach the map within {OVERTAKEN_HOLD_MS} ms of the map's own drawing waiting "
        f"for its input: the click on the map's Play was dropped, or its run never got to the map: {record!r}"
    )
    status = wait_for_node_settled(page, AUTK_ID, node_type="autk-grammar", timeout_ms=120000)

    record = _overtaken_record(page)
    # The case held what it plays: the drawing under way read its input only
    # after the Play's run had reached the map.
    assert record["heldReads"] >= 1 and record["triggerSeenAt"] is not None and record["releasedAt"] is not None, (
        f"the map's own drawing was not under way when its Play's run reached it: {record!r}"
    )
    # The map read two files: the loader's first rows, in its own drawing,
    # held until the Play's run reached it, then the rows the Play's run made,
    # in the Play's own drawing.
    files = list(dict.fromkeys(read["file"] for read in record["reads"]))
    assert len(files) == 2 and any(read["held"] for read in record["reads"] if read["file"] == files[0]), (
        f"the map did not read the loader's first rows in its own drawing and the Play's rows in the Play's: "
        f"{record!r}"
    )
    # The Play's own drawing starts once the drawing under way has ended, so it
    # reads the Play's rows after the hold let that drawing read its own.
    played_reads = [
        read for read in record["reads"]
        if read["file"] == files[1] and read["askedAt"] >= record["releasedAt"] and read["answeredAt"]
    ]
    assert played_reads, f"the Play's own drawing never read the rows the Play's run handed the map: {record!r}"
    ends = [down for down in record["guardDowns"] if down["at"] >= record["triggerSeenAt"]]
    assert len(ends) == 1, f"the run guard came down {len(ends)} times after the Play reached the map: {record!r}"
    assert ends[0]["at"] >= min(read["answeredAt"] for read in played_reads), (
        "the Play's run ended before the Play's own drawing had read the rows the run handed the map: "
        f"it ended on the drawing it overtook: {record!r}"
    )
    assert ends[0]["map"] == "done", (
        f"the Play's run ended while the map showed {ends[0]['map']!r}, before its own drawing had handed on: "
        f"{record!r}"
    )
    detail = read_node_error_text(node_locator(page, AUTK_ID)) if status == "error" else ""
    assert status == "done", f"the Play's drawing did not draw the loader's new rows: {detail}"


def test_a_dataframe_with_a_geometry_column_is_drawn(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _open(page, app_frontend, current_server, username="autark_input_dataframe",
          spec=_spec(DF_WITH_GEOMETRY, MAP_ON_INPUT))
    require_webgpu(page)

    run_all_and_wait(page, timeout_ms=180000)
    status = wait_for_node_settled(page, AUTK_ID, node_type="autk-grammar", timeout_ms=120000)
    detail = read_node_error_text(node_locator(page, AUTK_ID)) if status == "error" else ""
    assert status == "done", f"the map did not draw: {detail}"


def _map_image(page, node_id: str, read: str = _AUTK_MAP_PIXELS_JS):
    import base64

    from PIL import Image

    url = page.evaluate(read, node_id)
    if not url:
        return None
    return Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")


def _footprints_drawn(page, node_id: str, *, timeout: float = 30000):
    """The map canvas once the footprints show: more than 5% of it unlike its
    corner, which is background. (Three flat boxes hold too few colours for
    ``assert_autark_map_drawn``, which is made for whole maps.)"""
    deadline = time.monotonic() + timeout / 1000
    image, drawn = None, 0.0
    while True:
        image = _map_image(page, node_id)
        if image is not None:
            background = image.getpixel((0, 0))
            unlike = sum(1 for pixel in image.get_flattened_data()
                         if max(abs(a - b) for a, b in zip(pixel, background)) > 6)
            drawn = unlike / (image.width * image.height)
        if drawn > 0.05 or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(500)
    assert image is not None, f"Autark node {node_id} has no map canvas"
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    allure.attach(buffer.getvalue(), name=f"{node_id}: canvas pixels", attachment_type=allure.attachment_type.PNG)
    assert drawn > 0.05, f"Autark node {node_id}: only {drawn:.1%} of its map canvas shows anything"
    return image


def test_a_frame_that_names_its_layer_buildings_draws_every_building(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """A Discovery OpenStreetMap Buildings download's loader names the frame's
    layer (``gdf.metadata``), and the map draws it as buildings, not as the
    polygons it draws the same rows as without it. Every building stands: the
    one with only building:levels, whose height the table holds as null, and
    the one with no height at all."""
    typed_map, untyped_map = "autk-buildings-typed", "autk-buildings-untyped"
    culled: list[str] = []
    page.on("console", lambda message: culled.append(message.text)
            if "no valid height metadata" in message.text or "Invalid Building Layer" in message.text
            else None)
    _open(page, app_frontend, current_server, username="autark_input_buildings", spec=_pairs_spec([
        ("loader-buildings-typed", TYPED_BUILDINGS, typed_map, MAP_ON_INPUT),
        ("loader-buildings-untyped", UNTYPED_BUILDINGS, untyped_map, MAP_ON_INPUT),
    ]))
    require_webgpu(page)

    run_all_and_wait(page, timeout_ms=180000)
    drawn = {}
    for node_id in (typed_map, untyped_map):
        status = wait_for_node_settled(page, node_id, node_type="autk-grammar", timeout_ms=120000)
        detail = read_node_error_text(node_locator(page, node_id)) if status == "error" else ""
        assert status == "done", f"{node_id} did not draw: {detail}"
        drawn[node_id] = _footprints_drawn(page, node_id)

    # autk-map says so when it drops a building for want of a height.
    assert culled == [], culled
    # The same rows, the same camera: only the layer they are drawn as differs
    # (autk-map's buildings colour and shading against its polygons colour).
    typed, untyped = drawn[typed_map], drawn[untyped_map]
    share = changed_pixels(untyped, typed, threshold=6) / (typed.width * typed.height)
    assert share > 0.01, (
        f"the map drew the frame named buildings as it drew the plain one: {share:.2%} of its pixels differ"
    )


def test_a_map_draws_a_layer_from_each_of_its_inputs(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """#662: an Autark node takes several edges, and its document reads each
    input as the table ``input_<k>``, written as the chip ``[!! input_k !!]``.
    One loader's footprints feed two maps; a second loader, the same footprints
    named buildings, feeds the second map's second circle. That map draws both
    layers, so it differs from the map of the first input alone, which has the
    same footprints and the same camera."""
    alone, both = "autk-inputs-alone", "autk-inputs-both"
    plain, buildings = "loader-inputs-plain", "loader-inputs-buildings"
    node = lambda node_id, node_type, x, y, content: {  # noqa: E731
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }
    edge = lambda source, target, handle: {  # noqa: E731
        "id": f"reactflow__edge-{source}out-{target}{handle}",
        "source": source, "target": target, "targetHandle": handle,
    }
    spec = {"dataflow": {
        "name": "Autark inputs", "task": "", "timestamp": 1789193389280, "provenance_id": "Autark inputs",
        "nodes": [
            node(plain, "curio.builtin/data-loading", 0, 0, UNTYPED_BUILDINGS),
            node(buildings, "curio.builtin/data-loading", 0, 520, TYPED_BUILDINGS),
            node(alone, "curio.builtin/autk-grammar", 645, 0,
                 '{"map": {"layerRefs": [{"dataRef": [!! input_0 !!]}]}}'),
            node(both, "curio.builtin/autk-grammar", 645, 520,
                 '{"map": {"layerRefs": [{"dataRef": [!! input_0 !!]}, {"dataRef": [!! input_1 !!]}]}}'),
        ],
        "edges": [edge(plain, alone, "in"), edge(plain, both, "in"), edge(buildings, both, "in_1")],
    }}
    _open(page, app_frontend, current_server, username="autark_inputs_two", spec=spec)
    adapter = webgpu_adapter(page)
    assert adapter, f"drawing an Autark map needs a WebGPU adapter, which CI's GPU job has: {adapter}"

    run_all_and_wait(page, timeout_ms=180000)
    drawn = {}
    for node_id in (alone, both):
        status = wait_for_node_settled(page, node_id, node_type="autk-grammar", timeout_ms=120000)
        detail = read_node_error_text(node_locator(page, node_id)) if status == "error" else ""
        assert status == "done", f"{node_id} did not draw: {detail}"
        drawn[node_id] = _footprints_drawn(page, node_id)

    share = changed_pixels(drawn[alone], drawn[both], threshold=6) / (drawn[both].width * drawn[both].height)
    assert share > 0.01, (
        f"the map of two inputs drew what the map of the first input draws: {share:.2%} of its pixels differ"
    )


#: More colours than the ground alone gives a map, and fewer than the grid's 100 cells.
GRID_COLOURS = 50

#: The most of a map of the grid that may differ from the first one, a share of
#: its pixels: a tenth of a close-up's budget (``CLOSEUP_MAX_DIFF_RATIO``), which
#: is for a frame another run drew, maybe on another GPU. One run draws these.
GRID_MAX_DIFF_RATIO = 0.005


def _grid_picture(page, node_id: str, *, timeout: float = 30000):
    """The map canvas, read in the frame that renders it, once the grid shows on
    it (more than ``GRID_COLOURS`` colours) or *timeout* is over."""
    deadline = time.monotonic() + timeout / 1000
    while True:
        image = _map_image(page, node_id, _AUTK_MAP_PIXELS_IN_FRAME_JS)
        assert image is not None, f"Autark node {node_id} has no map canvas"
        if len(set(image.get_flattened_data())) > GRID_COLOURS or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(500)
    allure.attach(_image_to_png_bytes(image), name=f"{node_id}: canvas pixels", attachment_type=allure.attachment_type.PNG)
    return image


def test_a_table_in_any_coordinate_system_is_drawn_at_its_place_or_refused_in_words(
    app_frontend: "FrontendPage", current_server: str, page, record_property,
):
    """A node's code can hand a map a table in any coordinate system geopandas
    reads (``GRID_SYSTEMS``). One map, of the grid over ground in degrees, is
    drawn from the grid in degrees, in the system a PROJ text names and in
    ESRI's, and the pictures are the same within ``GRID_MAX_DIFF_RATIO``; the
    share of each that differs is recorded on the test (``record_property``). A
    map of the grid in a system with no code, which autk-db cannot place, says
    so and what to do. Every problem is named at the end."""
    ground = "loader-systems-ground"
    maps = {name: f"autk-systems-{name}" for name in GRID_SYSTEMS}
    grid = {
        "dataRef": "input_1",
        "getFnv": "pop",
        "getFnvType": "quantitative",
        "colorMapInterpolator": "interpolateViridis",
    }
    over_ground = json.dumps({"map": {"layerRefs": [{"dataRef": "input_0"}, grid]}}, indent=2)
    alone = json.dumps({"map": {"layerRefs": [grid]}}, indent=2)
    node = lambda node_id, node_type, x, y, content: {  # noqa: E731
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }
    edge = lambda source, target, handle: {  # noqa: E731
        "id": f"reactflow__edge-{source}out-{target}{handle}",
        "source": source, "target": target, "targetHandle": handle,
    }
    nodes, edges = [node(ground, "curio.builtin/data-loading", 0, 0, GROUND_LOADER)], []
    for row, (name, system) in enumerate(GRID_SYSTEMS.items(), start=1):
        loader = f"loader-systems-{name}"
        nodes += [
            node(loader, "curio.builtin/data-loading", 0, 520 * row, f'{GRID_LOADER.rstrip()}.to_crs("{system}")\n'),
            node(maps[name], "curio.builtin/autk-grammar", 645, 520 * row, alone if name == "sphere" else over_ground),
        ]
        edges += [edge(ground, maps[name], "in"), edge(loader, maps[name], "in_1")]
    _open(page, app_frontend, current_server, username="autark_input_systems", spec={"dataflow": {
        "name": "Autark systems", "task": "", "timestamp": 1789193389280, "provenance_id": "Autark systems",
        "nodes": nodes, "edges": edges,
    }})
    adapter = webgpu_adapter(page)
    assert adapter, f"drawing an Autark map needs a WebGPU adapter, which CI's GPU job has: {adapter}"

    run_all_and_wait(page, timeout_ms=180000)
    ended = {
        name: wait_for_node_settled(page, map_id, node_type="autk-grammar", timeout_ms=120000)
        for name, map_id in maps.items()
    }
    said = {
        name: (read_node_error_text(node_locator(page, maps[name])) or "") if status == "error" else ""
        for name, status in ended.items()
    }
    assert ended["degrees"] == "done", f"the map of the grid in degrees did not draw: {said['degrees']}"
    first = _grid_picture(page, maps["degrees"])
    colours = len(set(first.get_flattened_data()))
    assert colours > GRID_COLOURS, f"the map of the grid in degrees holds {colours} colours, too few for its 100 cells"

    problems = []
    for name in ("utm", "albers"):
        if ended[name] == "error":
            problems.append(f"the map of the grid in {GRID_SYSTEMS[name]} did not draw: {said[name]}")
            continue
        apart = _compare_images(_grid_picture(page, maps[name]), first, CLOSEUP_PIXEL_THRESHOLD).ratio
        record_property(f"share_of_the_{name}_map_unlike_the_one_in_degrees", round(apart, 5))
        if apart > GRID_MAX_DIFF_RATIO:
            problems.append(f"{apart:.2%} of the map of the grid in {GRID_SYSTEMS[name]} differs from that in degrees")
    refusal = (
        "input_1 is in a CRS with no name or code, so Autark cannot place it. "
        "Reproject it with to_crs(4326) in the node that makes it."
    )
    if refusal not in said["sphere"]:
        problems.append(f"the map of the grid with no code ended {ended['sphere']!r} and said {said['sphere']!r}")
    assert not problems, "; ".join(problems)


def test_a_layer_chip_draws_the_one_frame_its_input_carries(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """#662: a layer chip in an Autark document works as it does in code. An
    input that carries one frame with no layer name, here the GeoDataFrame a
    Python node returns, is that layer whatever the chip names, so
    ``[!! input_0:anything !!]`` names the table the frame is read by and the
    map draws the grid."""
    chip_map = json.dumps({"map": {"layerRefs": [{
        "dataRef": "[!! input_0:anything !!]",
        "getFnv": "pop",
        "getFnvType": "quantitative",
        "colorMapInterpolator": "interpolateViridis",
    }]}}, indent=2)
    _open(page, app_frontend, current_server, username="autark_input_layer_chip",
          spec=_spec(GRID_LOADER, chip_map))
    adapter = webgpu_adapter(page)
    assert adapter, f"drawing an Autark map needs a WebGPU adapter, which CI's GPU job has: {adapter}"

    run_all_and_wait(page, timeout_ms=180000)
    status = wait_for_node_settled(page, AUTK_ID, node_type="autk-grammar", timeout_ms=120000)
    detail = read_node_error_text(node_locator(page, AUTK_ID)) if status == "error" else ""
    assert status == "done", f"the map did not draw its input through the layer chip: {detail}"
    assert_autark_map_drawn(page, AUTK_ID, timeout=60000, attach_as="a GeoDataFrame through a layer chip")


def test_a_table_the_document_does_not_draw_leaves_the_others_whole(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """#886: a Python node returns two cities' cells, ``a`` first, and the
    Autark node's map draws ``b`` alone. autk-db makes the first table it loads
    the workspace's extent and the first polygon table its crop layer, and
    clips every later table to them, so the node hands autk-db only the tables
    its document names, and the map draws ``b``."""
    b_only = json.dumps({"map": {"layerRefs": [{
        "dataRef": "b",
        "getFnv": "pop",
        "getFnvType": "quantitative",
        "colorMapInterpolator": "interpolateViridis",
    }]}}, indent=2)
    # A Python node returns the dict, as Renzo's map data node does.
    spec = _spec(TWO_CITIES_LOADER, b_only)
    for node in spec["dataflow"]["nodes"]:
        if node["id"] == LOADER_ID:
            node["type"] = "curio.builtin/python-computation"
    _open(page, app_frontend, current_server, username="autark_input_two_cities", spec=spec)
    adapter = webgpu_adapter(page)
    assert adapter, f"drawing an Autark map needs a WebGPU adapter, which CI's GPU job has: {adapter}"

    run_all_and_wait(page, timeout_ms=180000)
    status = wait_for_node_settled(page, AUTK_ID, node_type="autk-grammar", timeout_ms=120000)
    detail = read_node_error_text(node_locator(page, AUTK_ID)) if status == "error" else ""
    assert status == "done", f"the map of b did not draw: {detail}"
    assert_autark_map_drawn(page, AUTK_ID, timeout=60000, attach_as="b, beside a table it does not draw")

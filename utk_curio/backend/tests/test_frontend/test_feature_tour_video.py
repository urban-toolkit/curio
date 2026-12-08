"""Record a narrated screencast of Curio's features in the e2e Chromium.

This is not a regression test. It reuses the e2e harness because that harness
already knows how to boot the whole stack (``curio_servers``), how to launch the
browser the AUTK/WebGPU nodes need (``browser_type_launch_args`` points at the
system Chrome), and how to drive the canvas without fighting React Flow. What it
produces is a video, not an assertion.

It is skipped unless ``CURIO_TOUR=1``, so a normal ``pytest test_frontend/`` run
never spends ten minutes recording.

Run::

    # from utk_curio/backend, with PYTHONPATH=<repo root>
    CURIO_TOUR=1 pytest tests/test_frontend/test_feature_tour_video.py -s --headed

Environment:

===========================  ==================================================
``CURIO_TOUR=1``             required; otherwise the module skips
``CURIO_TOUR_SCENES``        comma-separated scene ids to record (default: all)
``CURIO_TOUR_OUT``           output directory (default ``.curio/tour/``)
``CURIO_TOUR_SPEED``         pacing multiplier, >1 is faster (default 1.0)
``CURIO_TOUR_CAPTIONS=0``    record without captions, chapter cards or chip
``CURIO_TOUR_RING=0``        no spotlight ring around what the cursor points at
``CURIO_TOUR_HALO=0``        no pulse under the cursor on a click
===========================  ==================================================

Stills: a scene can call ``ctx.tour.still(name)`` to save a PNG screenshot of
that moment to ``<out>/stills/<name>.png``; the marks file records when.

Scene ids, in order: see ``SCENES`` at the bottom of this file. Naming a scene
that starts from another scene's work records that one too (``NEEDS``).

The AI provider:

The ``apisettings`` scene types a base URL, an API key and a model into API
Settings on camera, and ``agentrun`` then asks a real question of that endpoint.
Curio ships no provider of its own, and the account the tour signs up starts
with none, so this is not decoration: without it every agent surface refuses to
run.

**The endpoint and the key are never in the repository.** Both are read from
``.curio/tour-provider.json`` (``.curio/`` is gitignored), or from
``CURIO_TOUR_LLM_BASE_URL`` and ``CURIO_TOUR_LLM_API_KEY``; the model comes from
the same file or ``CURIO_TOUR_LLM_MODEL``, else the constant below. The
``apisettings`` scene types the endpoint on camera (the key shows as dots), so
a recording to publish uses an endpoint that may be shown::

    {"baseUrl": "https://…/", "model": "…", "apiKey": "sk-…"}

Without both an endpoint and a key, the two scenes that need a live provider
show their surface, say so in a caption and skip the call - a recording of an
agent erroring is worse than one that admits it is unconfigured.

A scene that raises is reported and the tour carries on to the next one, so a
single broken step still yields a usable video. The test then fails at the end
with the list of scenes that broke - the recording is a deliverable either way,
but a silently truncated tour is not. ``agentrun`` is the one scene that talks
to a remote model, so it is also the one most likely to be the scene that broke.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import traceback
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Callable

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from .test_scenario_drop_e2e import _toast
from .test_scenarios_canvas_e2e import _box
from .test_selection_tags_e2e import _drag_selection_tag_to_line_end, _open_tab, _panel
from utk_curio.backend.tests._support.ui_test_package import UI_TEST_PACKAGE, UI_TEST_PACKAGE_NAME

from .tour import REPO_ROOT, VIDEO_SIZE, Tour, finalize_video, out_dir, speed
from .utils import (
    _post_json,
    accept_confirm_dialog,
    api_json,
    assert_in_view,
    at_fraction,
    brush_area,
    brush_mismatches,
    CANVAS_DROP_TARGET,
    _DRAG_TO_CANVAS_JS,
    canvas_nodes,
    catalog_test_package,
    edge_client_point,
    close_tools_palette,
    connect_nodes,
    dismiss_toasts,
    drag_to_canvas,
    drag_builtin_to_canvas,
    frame_node,
    in_project_card,
    lit_marks,
    mark_point,
    node_locator,
    open_tools_palette,
    play_node,
    run_node_and_wait,
    save_dataflow,
    set_node_code,
    stub_db_login,
    take_agents_out,
    wait_for_drawer_closed,
    wait_for_node_done,
    wait_for_projects_page,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("CURIO_TOUR") != "1",
    reason="feature-tour recording only runs with CURIO_TOUR=1",
)

# ---------------------------------------------------------------------------
# Fixtures for the tour: content the scenes lean on
# ---------------------------------------------------------------------------

USER_NAME = "Ada Urbanist"
USER_LOGIN = "ada_urbanist"
USER_PASSWORD = "curio-tour-2026"

# The CSV hub dataset the authoring e2e tests use: three rows, two numeric
# columns, and a generated loader that only needs pandas - so the "run it" beat
# is a couple of seconds rather than a geopandas import.
DATASET_ID = "data.utk.acs-neighborhood-profile"
DATASET_TITLE = "ACS Neighborhood Profile"

# The only package a tour may install: it declares no python dependencies, so
# nothing shells out to pip mid-recording. A test package, planted in the
# catalog for its scene and taken out after it.
PKG_DIR = UI_TEST_PACKAGE
PKG_NAME = UI_TEST_PACKAGE_NAME

DRAWER_DATA = '[data-curio-dataset-catalog-drawer="true"]'
DRAWER_NODES = '[data-curio-node-catalog-drawer="true"]'
DRAWER_AGENTS = '[data-curio-agent-catalog-drawer="true"]'
CARD = 'article:not([role="status"])'

# ---------------------------------------------------------------------------
# The AI provider the tour configures on camera
# ---------------------------------------------------------------------------
#
# Typed into API Settings by ``scene_api_settings`` rather than pre-set with the
# launcher's --llm-* flags, because adding an LLM configuration through the
# interface is one of the things the video exists to show. The account the tour
# signs up starts with none, which is also why the panel's "No LLM configuration
# answers this run" line is on screen to be read.
#
# The key renders as dots: the field is type="password" (LlmConfigEditor.tsx).
#
# The endpoint and its key are read from ``.curio/tour-provider.json``
# (``.curio/`` is gitignored), or from ``CURIO_TOUR_LLM_BASE_URL`` and
# ``CURIO_TOUR_LLM_API_KEY``, so neither is ever committed. Without both, the
# scenes that need a live provider say so on camera and skip their live half
# rather than recording an agent that visibly errors.
PROVIDER_FILE = os.path.join(REPO_ROOT, ".curio", "tour-provider.json")

_DEFAULT_MODEL = "gemma4"

# Agents the tour adds to the dataflow. The order matters on screen:
#   researcher       attaches to a node and is the one that answers live;
#   node-builder     is the only built-in that accepts a connection target,
#                    which is the gesture this branch added;
#   dataflow-builder declares requiresAgents, so its Add button counts the
#                    agents it requires.
AGENT_EXPLAINER = "agent.curio.researcher@1"
AGENT_CONNECTION = "agent.curio.node-builder@1"
AGENT_BUILDER = "agent.curio.dataflow-builder@1"
# The agent the Node Builder requires, which adding the Node Builder brings.
AGENT_FINDER = "agent.curio.dataset-finder@1"

AGENT_SEARCH_PLACEHOLDER = "Search agents, publishers, tags…"

# What the dataflow is for, in the words a user would use. Persisted into the
# spec as ``dataflow.task`` and composed into every agent's prompt.
DATAFLOW_GOAL = (
    "Compare income per capita across neighborhoods and flag the outliers."
)

TRANSFORM_TILE = "#tile-python-computation"
LOADER_TYPE = "curio.builtin/data-loading"
TRANSFORM_TYPE = "curio.builtin/python-computation"

# The quickstart scene is docs/QUICK-START.md on camera, with its code and spec.
LOADING_TILE = "#tile-data-loading"
VEGA_TILE = "#tile-vis-vega"
QUICKSTART_CODE = (
    "import pandas as pd\n\n"
    "d = {'a': [\"A\", \"B\", \"C\", \"D\", \"E\", \"F\", \"G\", \"H\", \"I\"], "
    "'b': [28, 55, 43, 91, 81, 53, 19, 87, 52]}\n"
    "df = pd.DataFrame(data=d)\n\n"
    "return df\n"
)
QUICKSTART_SPEC = json.dumps(
    {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "mark": "bar",
        "encoding": {
            "x": {"field": "a", "type": "nominal", "axis": {"labelAngle": 0}},
            "y": {"field": "b", "type": "quantitative", "stack": None},
        },
    },
    indent=2,
)

POS_LOADER = (150, 150)
POS_TRANSFORM = (760, 150)

TRANSFORM_CODE = (
    "df = input_0\n"
    'df["income_per_capita"] = (df["median_income"] / df["population"]).round(2)\n'
    'print(df.sort_values("median_income", ascending=False).to_string(index=False))\n'
    "return df\n"
)

EXAMPLE_LINKED = os.path.join(
    REPO_ROOT, "docs", "examples", "03-vega-lite-linked-temporal-charts.json",
)
# What the saveload scene loads back: a published example small enough to fit
# the frame without zooming out.
EXAMPLE_SAVELOAD = os.path.join(
    REPO_ROOT, "docs", "examples", "01-vega-lite-chained-transforms.json",
)
# The notebook the jupyter scene imports. The project it becomes is named after
# the file.
NOTEBOOK = os.path.join(REPO_ROOT, "docs", "examples", "dataflows", "test_notebook.ipynb")
EXAMPLE_INTERACTION = os.path.join(
    REPO_ROOT, "docs", "examples", "dataflows", "interaction-vega-simple.json",
)
EXAMPLE_AUTARK = os.path.join(
    REPO_ROOT, "docs", "examples", "11-autark-pbf-loading.json",
)
# Its three nodes: the loader, a brushable histogram of building heights, and
# the map that highlights the buildings a brush covers.
AUTARK_LOAD = "pbf-load"
AUTARK_PLOT = "pbf-plot"
AUTARK_MAP = "pbf-map"
# What the heat scene runs: Milan's heat exposure, from a thermal raster, a
# weather feed and census tracts to a map and two linked charts.
EXAMPLE_HEAT = os.path.join(
    REPO_ROOT, "docs", "examples", "09-heterogeneous-data-linked-views.json",
)
# The heat scene's still is larger than the video frame, so the views stay
# legible when the guide shows it at half a page wide.
STILL_SIZE = {"width": 1920, "height": 1200}

# What the catalogs scene shows on the guide's home page: example 17's downtown
# Chicago chain, a loader, a transformation, an Autark map and a Vega-Lite
# chart, with agents attached to its nodes, a connection and the canvas.
EXAMPLE_GEO = os.path.join(
    REPO_ROOT, "docs", "examples", "17-autark-geodataframe-maps.json",
)
GEO_LOADER = "b4bf489f-0c68-5c14-9461-ba8bfa2bb5c0"
GEO_TRANSFORM = "7651188c-d864-5de0-acde-54376c0be3a0"
GEO_MAP = "82f3f32b-33f8-5ead-abdf-d3fc43edd0cc"
GEO_CHART = "b5bf05fa-42ff-577f-9b2e-ca62a0e625cc"
# Where each of the four sits: the loader and the transformation in a row, the
# map and the chart stacked after them. Connections leave a node's right side
# and enter the next one's left, so a stacked loader and transformation would
# be joined by a wire looping under both.
GEO_LAYOUT = {
    GEO_LOADER: (0, 260),
    GEO_TRANSFORM: (640, 260),
    GEO_MAP: (1280, 0),
    GEO_CHART: (1280, 520),
}
# In the example the Vega-Lite node draws the ZIPs again as a map. Here it is a
# chart of the same column the Autark map colours by, in the same colours.
GEO_CHART_SPEC = json.dumps(
    {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "description": "Each downtown ZIP's area.",
        "mark": {"type": "bar", "cornerRadiusEnd": 2},
        "encoding": {
            "y": {"field": "zip", "type": "nominal", "sort": "-x", "title": "ZIP"},
            "x": {"field": "area_km2", "type": "quantitative", "title": "Area (km2)"},
            "color": {
                "field": "area_km2", "type": "quantitative",
                "scale": {"scheme": "viridis"}, "legend": None,
            },
        },
    },
    indent=2,
)
GEO_GOAL = "Map and chart the size of downtown Chicago's ZIP codes."
# Every catalog agent is added, so the rail counts four; these are the
# attachments, each where it works.
GEO_AGENTS = [
    "agent.curio.researcher@1", "agent.curio.node-builder@1",
    "agent.curio.dataset-finder@1", "agent.curio.dataflow-builder@1",
]
GEO_ATTACH = [
    ("agent.curio.dataset-finder@1", {"kind": "node", "targetId": GEO_LOADER}),
    ("agent.curio.node-builder@1", {"kind": "node", "targetId": GEO_TRANSFORM}),
    ("agent.curio.researcher@1", {"kind": "node", "targetId": GEO_MAP}),
    (
        "agent.curio.node-builder@1",
        {"kind": "connection", "targetId": f"reactflow__edge-{GEO_TRANSFORM}out-{GEO_CHART}in"},
    ),
    ("agent.curio.dataflow-builder@1", {"kind": "canvas"}),
    ("agent.curio.researcher@1", {"kind": "canvas"}),
]


def _log(message: str) -> None:
    """Print without letting the console's codec fail the run.

    A Playwright timeout message can quote page text that a cp1252 stdout
    cannot encode, and the resulting UnicodeEncodeError would replace the real
    failure.
    """
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    # flush: a tour run is long, and redirected stdout would otherwise hold the
    # scene log until the process exits.
    print(
        message.encode(encoding, "replace").decode(encoding, "replace"),
        flush=True,
    )


def _load_provider() -> tuple[str, str, str]:
    """``(baseUrl, model, apiKey)`` from the local file, then the environment.
    Only the model has a default: the endpoint and the key are "" when neither
    names them."""
    data: dict = {}
    try:
        with open(PROVIDER_FILE, encoding="utf-8") as handle:
            data = json.load(handle) or {}
    except FileNotFoundError:
        pass  # no local file: the environment applies
    except (OSError, ValueError) as exc:
        _log(f"[tour] ignoring unreadable {PROVIDER_FILE}: {exc}")
    return (
        str(data.get("baseUrl") or os.environ.get("CURIO_TOUR_LLM_BASE_URL") or ""),
        str(data.get("model") or os.environ.get("CURIO_TOUR_LLM_MODEL") or _DEFAULT_MODEL),
        str(data.get("apiKey") or os.environ.get("CURIO_TOUR_LLM_API_KEY") or ""),
    )


LLM_BASE_URL, LLM_MODEL, LLM_API_KEY = _load_provider()
#: Whether the agent scenes run for real: only with both an endpoint and a key.
LIVE_PROVIDER = bool(LLM_BASE_URL and LLM_API_KEY)
#: What of the provider is missing, in the words of the messages that say so.
MISSING_PROVIDER = " and ".join(
    part for part, value in (("endpoint", LLM_BASE_URL), ("key", LLM_API_KEY)) if not value
)


@dataclass
class Ctx:
    """Everything a scene needs, threaded through the scene registry."""

    page: object
    tour: Tour
    frontend: str
    backend: str
    state: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Shared beats
# ---------------------------------------------------------------------------


def _fit_view(page, padding: float = 0.22) -> None:
    """Frame the whole graph, the same way the screenshot helper does."""
    page.evaluate(
        """(padding) => {
            const fit = window.__curio_fitViewWithMenuOffset;
            if (typeof fit === 'function') {
                fit({ padding, duration: 600, includeHiddenNodes: true });
            }
        }""",
        padding,
    )
    page.wait_for_timeout(900)


def _reset_zoom(page) -> None:
    """Put the pane back to zoom 1 before dropping nodes.

    ``drag_to_canvas`` positions drops in screen pixels, so the canvas-space gap
    between two drops depends on the current zoom. The node geometry the offsets
    were chosen for (525x350, ~610px apart) only holds at zoom 1.
    """
    page.evaluate(
        """() => {
            const rf = window.__curio_reactFlow;
            if (!rf) return;
            const vp = rf.getViewport();
            if (Math.abs(vp.zoom - 1) < 0.01) return;
            rf.setViewport({ x: vp.x, y: vp.y, zoom: 1 }, { duration: 300 });
        }"""
    )
    page.wait_for_timeout(400)


def _menu(page, label: str):
    """Top-bar dropdown trigger (``File menu``, ``View menu``, ...)."""
    return page.get_by_role("button", name=f"{label} menu", exact=True)


def _load_example(ctx: Ctx, path: str, *, expected_nodes: int) -> None:
    """File > Load dataflow, on camera.

    Deliberately not ``utils.upload_workflow``: that helper hides the left tool
    rail so it cannot drift into a screenshot baseline, which is exactly the
    chrome a viewer needs to see here.
    """
    page, tour = ctx.page, ctx.tour
    tour.click(_menu(page, "File"), force=True)
    load = page.get_by_role("button", name="Load dataflow", exact=True)
    load.wait_for(state="visible", timeout=15000)
    tour.focus(load, hold=500)
    with page.expect_file_chooser() as chooser:
        # See utils.upload_workflow: the role locator names the row's button.
        load.click()
    chooser.value.set_files(path)
    page.wait_for_function(
        "(n) => document.querySelectorAll('.react-flow__node').length >= n",
        arg=expected_nodes,
        timeout=90000,
    )
    tour.beat(900)
    _fit_view(page)


def _new_dataflow_from_menu(ctx: Ctx) -> None:
    """File > New dataflow, accepting the unsaved-changes guard."""
    page, tour = ctx.page, ctx.tour
    tour.click(_menu(page, "File"), force=True)
    tour.click(page.get_by_role("button", name="New dataflow", exact=True))
    # The guard is an in-app modal now, which the page's native "dialog"
    # handler never sees. It only appears when an autosave is still pending,
    # so its absence is not an error.
    guard = page.get_by_role("dialog", name="Discard unsaved changes?")
    try:
        guard.wait_for(state="visible", timeout=1500)
    except PlaywrightTimeoutError:
        pass
    else:
        tour.click(guard.get_by_role("button", name="Discard and continue", exact=True))
    page.wait_for_url("**/dataflow/new", timeout=20000)
    page.wait_for_timeout(1200)


def _play_all(
    ctx: Ctx, *, timeout_ms: int = 240000,
    settle: list[tuple[str, str]] | None = None,
) -> None:
    """Press the rail's Run-all button and wait for every node to settle, or
    only for the (node id, node type) pairs in *settle*.

    The button sits at the foot of the left rail, under three catalog dropdowns,
    and the rail does not scroll. If the frame is ever too short for all of it,
    a real click fails with "Element is outside of the viewport" and takes the
    whole scene with it. The recording frame is sized to fit (``VIDEO_SIZE``),
    but fall back to a dispatched click rather than lose the scene if the rail
    grows again - the same synthetic-event route ``utils.play_node`` already
    uses for the per-node play buttons.
    """
    page, tour = ctx.page, ctx.tour
    button = page.locator('#tools-menu button[data-tooltip="Run all nodes"]')
    try:
        tour.click(button, force=True, hold=400)
    except PlaywrightError as exc:
        if "outside of the viewport" not in str(exc):
            raise
        _log(
            "[tour] Run-all is below the fold; dispatching the click instead. "
            "The left rail is taller than the frame."
        )
        tour.click(button, dispatch=True, hold=400)
    if settle:
        # Only the nodes the scene names: the every-node check below waits
        # for each node on the canvas to show done or error.
        for node_id, node_type in settle:
            wait_for_node_done(page, node_id, node_type=node_type, timeout_ms=timeout_ms)
        page.wait_for_timeout(1500)
        return
    page.wait_for_function(
        """() => {
            const nodes = [...document.querySelectorAll('.react-flow__node')];
            if (!nodes.length) return false;
            return nodes.every((n) => {
                const el = n.querySelector('[data-curio-node-status]');
                if (!el) return false;
                const s = el.getAttribute('data-curio-node-status');
                return s === 'done' || s === 'error';
            });
        }""",
        timeout=timeout_ms,
    )
    page.wait_for_timeout(1500)


def _node_ids_by_type(page, node_type: str) -> list[str]:
    fragment = node_type.rsplit("/", 1)[-1]
    return [
        n["id"] for n in canvas_nodes(page)
        if fragment in (n["nodeType"] or "")
    ]


def _center_on(page, node_id: str, *, zoom: float = 0.9) -> None:
    """Pan the canvas so one node fills the frame."""
    page.evaluate(
        """({ nodeId, zoom }) => {
            const rf = window.__curio_reactFlow;
            if (!rf) return;
            const node = rf.getNodes().find((n) => n.id === nodeId);
            if (!node) return;
            const w = node.width || node.measured?.width || 525;
            const h = node.height || node.measured?.height || 350;
            rf.setCenter(node.position.x + w / 2, node.position.y + h / 2, {
                zoom, duration: 700,
            });
        }""",
        {"nodeId": node_id, "zoom": zoom},
    )
    page.wait_for_timeout(1000)


def _close_data_drawer(page) -> None:
    page.locator(DRAWER_DATA).locator("header").get_by_role(
        "button", name="Close Data Catalog drawer"
    ).click()
    expect(page.locator(DRAWER_DATA)).to_have_count(0, timeout=8000)


#: The configuration editor's inputs, by their labels. A new configuration's
#: editor is the only one open, so its fields are unambiguous.
_EDITOR = '[data-testid="llm-config-editor"]'


def _editor_field(page, label):
    return page.locator(_EDITOR).get_by_label(label)


def _open_api_settings(ctx: Ctx) -> None:
    """Open API Settings from the top bar.

    The bar is ``GlobalPageHeader`` on every page, so the scene can share a run
    with the canvas scenes whichever landing page ``CURIO_TOUR_SCENES`` picks:
    on the canvas the pill opens a drawer, from a section page it goes to the
    settings page.
    """
    page, tour = ctx.page, ctx.tour
    bar = page.locator("header[data-curio-menu-bar]")
    button = bar.get_by_role("button", name="API Settings", exact=True)
    if button.count():
        tour.click(button)
        expect(
            page.get_by_role("heading", name="API Settings", level=2)
        ).to_be_visible(timeout=15000)
    else:
        tour.click(bar.get_by_role("link", name="API Settings", exact=True))
        expect(
            page.get_by_role("heading", name="API Settings", level=1)
        ).to_be_visible(timeout=15000)


def _close_api_settings(ctx: Ctx) -> None:
    """Close the drawer, or go back from the settings page."""
    page, tour = ctx.page, ctx.tour
    closer = page.get_by_role("button", name="Close API Settings", exact=True)
    if closer.count():
        tour.click(closer)
        expect(page.locator('[data-curio-settings-drawer="true"]')).to_have_count(0, timeout=15000)
    else:
        page.go_back()
        expect(
            page.get_by_role("heading", name="API Settings", level=1)
        ).to_have_count(0, timeout=15000)


# ---------------------------------------------------------------------------
# Agent beats
# ---------------------------------------------------------------------------


def _open_agent_drawer(ctx: Ctx):
    """The top bar's Agent Catalog button, returning the drawer dialog.

    ``exact=True`` on the bar's button is load-bearing: the left rail's palette
    trigger is also named "Agent Catalog", so a substring match is ambiguous
    and Playwright's strict mode fails the scene.
    """
    page, tour = ctx.page, ctx.tour
    tour.click(page.get_by_role("button", name="Agent Catalog", exact=True))
    root = page.locator(DRAWER_AGENTS)
    root.wait_for(state="attached", timeout=15000)
    # Readiness is aria-hidden, not visibility: until the rAF flips it, every
    # role query inside the subtree returns zero matches.
    expect(root).to_have_attribute("aria-hidden", "false", timeout=10000)
    drawer = page.get_by_role("dialog").filter(
        has=page.get_by_role("heading", name="Agent Catalog", exact=True)
    )
    expect(drawer).to_be_visible(timeout=10000)
    return drawer


def _agent_card(drawer, coord: str):
    return drawer.locator(f'article[data-agent-coord="{coord}"]')


def _dataflow_id(page) -> str | None:
    """The id of the dataflow the canvas has open, or None before its first save."""
    match = re.search(r"/dataflow/([0-9a-f-]{36})", page.url)
    return match.group(1) if match else None


def _add_agent(ctx: Ctx, drawer, coord: str, *, hold: float = 1200):
    """Click a card's Add to project and wait for the install to land.

    The button label varies - an agent declaring ``requiresAgents`` reads
    "Add to project (+1 required)" - so it is matched by prefix and the
    confirmation is the flip to "Remove from project" rather than the label.
    """
    page, tour = ctx.page, ctx.tour
    card = _agent_card(drawer, coord)
    expect(card).to_have_count(1, timeout=20000)
    card.scroll_into_view_if_needed()
    tour.focus(card, hold=hold)
    add = card.get_by_role("button", name=re.compile(r"^Add to project"))
    tour.click(add)
    with page.expect_response(
        lambda r: "/api/agents/projects/" in r.url
        and r.url.endswith("/install")
        and r.request.method == "POST" and r.ok,
        timeout=60000,
    ):
        # Adding confirms first now (#196), listing any required agents.
        accept_confirm_dialog(
            page, title=re.compile(r"^Add "), button="Add to project"
        )
    expect(
        card.get_by_role("button", name="Remove from project", exact=True)
    ).to_be_visible(timeout=25000)
    return card


def _agent_row(page, coord: str):
    """A row in the left-rail Agent palette - the thing you drag to attach."""
    return page.locator(f'#agents-palette [data-agent-coord="{coord}"]')


def _drag_agent_to(ctx: Ctx, coord: str, point) -> None:
    """Drag an agent palette row onto a point and dispatch the drop.

    Reuses the e2e suite's HTML5 drag payload rather than Playwright's
    ``drag_to()``, which is unreliable against native drags. The drop is always
    dispatched on the canvas pane, because that is where ``handleDrop`` lives;
    what decides node vs connection vs canvas is the *coordinate*, hit-tested by
    ``pickNodeAtPoint`` (flow space) and then ``pickEdgeAtPoint``
    (``elementFromPoint``, screen space) in ``MainCanvas.handleDrop``.

    *point* may be an ``(x, y)`` pair or a zero-argument callable returning one.
    Pass a callable for anything whose position depends on the current layout:
    this helper spends over a second on cursor choreography and scrolls the
    palette row into view before it drops, and a coordinate measured before all
    that can be stale by the time it is used - which does not raise, it just
    resolves to a different target and attaches the agent somewhere else.

    Deliberately not ``drag_to_canvas``: that helper asserts a new node appeared,
    and an agent drop creates an attachment rather than a node.
    """
    page, tour = ctx.page, ctx.tour
    row = _agent_row(page, coord)
    row.wait_for(state="visible", timeout=20000)
    row.scroll_into_view_if_needed()
    # Show the viewer where the drag is going before it happens; the synthetic
    # cursor is the only pointer in the frame.
    tour.focus(row, hold=700)
    resolved = point() if callable(point) else point
    assert resolved, "no drop point resolved for the agent drag"
    client_x, client_y = resolved
    tour.point_at(client_x, client_y, hold=520)
    result = page.evaluate(
        _DRAG_TO_CANVAS_JS,
        {
            "source": row.element_handle(),
            "targetSelector": CANVAS_DROP_TARGET,
            "clientX": client_x,
            "clientY": client_y,
        },
    )
    assert result == "ok", f"agent drag failed: {result}"


def _expect_attach_toast(ctx: Ctx, where: str) -> None:
    """Wait for an attach toast and assert it names *where*.

    Which toast appears is exactly what distinguishes the three drop targets, so
    it is the assertion worth making. Matching any of them first - rather than
    only the expected one - turns "the drop silently resolved to the canvas"
    into a message that says so, instead of a timeout that looks identical to
    the feature being broken.

    The three attaches happen within a few seconds of each other and a toast
    outlives that, so the region is swept afterwards. Without it the second
    assertion reads the *first* attach's toast and reports the wrong target -
    which is indistinguishable from the drop having genuinely hit the wrong
    thing, and sent me looking at React Flow geometry that turned out to be
    correct all along.
    """
    page, tour = ctx.page, ctx.tour
    # Read the notifications region rather than matching the success wording.
    # The failure path is showToast(e?.message || "Attach failed.") in
    # MainCanvas.handleDrop, so a rejected attach carries the *server's*
    # message - which no pattern written from the happy path will match, and
    # the assertion then dies of a 45s timeout that says nothing.
    toast = page.locator('[aria-label="Notifications"] .toast').first
    toast.wait_for(state="visible", timeout=45000)
    actual = " ".join((toast.text_content() or "").split())
    assert f"attached to {where}." in actual, (
        f"expected an attach to {where}, but the app said: {actual!r}"
    )
    # Hold it long enough to read before clearing it.
    tour.beat(1100)
    dismiss_toasts(page)


def _node_client_point(page, node_id: str) -> tuple[float, float]:
    """The centre of a node in viewport coordinates."""
    box = node_locator(page, node_id).bounding_box()
    assert box, f"node {node_id} has no layout box"
    return (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def _empty_canvas_point(page) -> tuple[float, float] | None:
    """A visibly empty spot on the pane, in viewport coordinates.

    "Empty" has to mean empty to the viewer as well as to ``handleDrop``. A
    point under the open agent palette would still attach to the canvas - the
    palette is not a node and not an edge, so both hit-tests miss and the drop
    falls through to the canvas branch - but on camera it would read as dropping
    the agent onto the palette it came from. So this rejects any candidate whose
    topmost element is not the React Flow pane itself.
    """
    point = page.evaluate(
        """() => {
            const pane = document.querySelector('.curio-canvas-drop-target');
            if (!pane) return null;
            const box = pane.getBoundingClientRect();
            // Lower half, right of the rail, working inwards from the corner.
            const xs = [0.62, 0.72, 0.52, 0.82];
            const ys = [0.82, 0.74, 0.88, 0.66];
            for (const fy of ys) {
                for (const fx of xs) {
                    const x = box.left + box.width * fx;
                    const y = box.top + box.height * fy;
                    const hit = document.elementFromPoint(x, y);
                    if (!hit || !hit.closest) continue;
                    if (hit.closest('.react-flow__node')) continue;
                    if (hit.closest('.react-flow__edge')) continue;
                    // The pane, its background layer or the selection layer -
                    // anything still inside the flow and not on top of it.
                    if (!hit.closest('.react-flow')) continue;
                    return [x, y];
                }
            }
            return null;
        }"""
    )
    if not point:
        return None
    return (point[0], point[1])


def _edge_client_point(page) -> tuple[float, float] | None:
    """The tour's view of the shared sampler, logging why when it finds nothing.

    The sampler itself moved to ``utils/canvas_authoring.py`` so the connection-affordance module
    can ask the same question this scene does (#296): which point on this curve
    would ``pickEdgeAtPoint`` actually resolve to an edge.
    """
    return edge_client_point(page, on_miss=lambda why: _log(
        f"[tour] no usable point on the edge: {why}"
    ))


# ---------------------------------------------------------------------------
# Scenes
# ---------------------------------------------------------------------------


def scene_intro(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    page.goto(f"{ctx.frontend}/auth/signin")
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(1200)
    tour.chapter(
        "urban toolkit",
        "Curio",
        "A dataflow framework for collaborative urban visual analytics: "
        "code, grammars and GUI in one provenance-aware canvas.",
        hold=4200,
    )
    tour.say(
        "Everything in this tour runs locally",
        "Backend, sandbox and frontend, driven through a real browser.",
        hold=2600,
    )
    tour.hush()


def scene_signup(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter("01", "Accounts and projects", "Sign up, then organise your work.")
    page.goto(f"{ctx.frontend}/auth/signup")
    page.wait_for_load_state("domcontentloaded")
    page.get_by_text("Create an account").wait_for(timeout=30000)
    tour.say(
        "Curio is multi-user",
        "Every dataflow, dataset and installed package is scoped to an account.",
        hold=2400,
    )
    tour.type_into(page.get_by_label("Name", exact=True), USER_NAME)
    tour.type_into(page.get_by_label("Username"), USER_LOGIN)
    tour.type_into(page.get_by_label("Password", exact=True), USER_PASSWORD, delay=35)
    tour.type_into(page.get_by_label("Confirm Password"), USER_PASSWORD, delay=35)
    tour.hush()
    tour.click(page.get_by_role("button", name="Create account"))
    page.wait_for_url("**/projects", timeout=40000)
    wait_for_projects_page(page, timeout=15000)
    tour.beat(1200)


def scene_projects(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.say(
        "The projects workspace",
        "Dataflows as cards, with search, sorting and a grid or list view.",
        hold=2600,
    )
    tour.focus(page.get_by_placeholder("Search projects…"), hold=900)
    tour.focus(page.get_by_role("button", name="List", exact=True), hold=500)
    tour.click(page.get_by_role("button", name="List", exact=True))
    tour.click(page.get_by_role("button", name="Grid", exact=True))
    tour.say(
        "Bring a notebook with you",
        "Import a Jupyter notebook and Curio converts its cells into a dataflow.",
        hold=2400,
    )
    tour.focus(page.get_by_role("button", name="Import Jupyter notebook"), hold=1200)
    tour.hush()


def scene_api_settings(ctx: Ctx) -> None:
    """Add an LLM configuration, for real, before anything needs it.

    Placed before the canvas because the account the tour just signed up has no
    configuration, and without a deployment default every agent surface is
    refused until one is added. Doing it here also means the panel's "No LLM
    configuration answers this run" line is true and on screen.
    """
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "02", "API Settings",
        "Your default LLM configuration answers every AI surface in Curio.",
    )
    if not LIVE_PROVIDER:
        _log(
            f"[tour] no provider configured (missing: {MISSING_PROVIDER}); recording "
            f"the panel without filling it in. Put both in {PROVIDER_FILE}, or set "
            "CURIO_TOUR_LLM_BASE_URL and CURIO_TOUR_LLM_API_KEY, to record the "
            "agent scenes for real."
        )
        _open_api_settings(ctx)
        tour.say(
            "Point Curio at a provider",
            "OpenAI, Anthropic, Gemini, or any OpenAI-compatible endpoint.",
            hold=3000,
        )
        tour.hush()
        _close_api_settings(ctx)
        return

    _open_api_settings(ctx)
    tour.say(
        "Per-account, not per-dataflow",
        "Every key in one list; your default answers the agents and chat.",
        hold=2600,
    )
    section = page.get_by_test_id("api-keys-tab")
    tour.click(section.get_by_role("button", name="Add configuration", exact=True))
    editor = page.locator(_EDITOR)
    expect(editor).to_be_visible(timeout=15000)
    tour.type_into(_editor_field(page, "Label"), "Lab server", delay=42)

    # Custom is the only tab that renders Base URL; it saves as the
    # openai_compatible provider kind.
    tour.click(editor.get_by_role("button", name="Custom", exact=True))
    tour.say(
        "Any OpenAI-compatible endpoint",
        "Ollama, LM Studio, vLLM, Groq, Azure - or a lab's own inference server.",
        hold=2600,
    )

    tour.type_into(_editor_field(page, "Base URL"), LLM_BASE_URL, delay=42)

    # type="password", so the recording shows dots rather than the secret.
    tour.type_into(_editor_field(page, re.compile(r"^API key")), LLM_API_KEY, delay=42)
    tour.say(
        "A key belongs to its configuration",
        "Never returned to the browser once saved, and never sent to another endpoint.",
        hold=2400,
    )

    # Ask the endpoint what it serves rather than typing a name from memory -
    # a model the endpoint does not have surfaces much later as a failed agent
    # run, not as a wrong value in this box.
    tour.say(
        "Ask the endpoint what it serves",
        "Curio queries the base URL above and offers what comes back.",
        hold=2800,
    )
    fetch = editor.get_by_role("button", name=re.compile(r"^(Fetch|Refresh) models"))
    with page.expect_response(
        lambda r: r.url.endswith("/api/agents/provider-models")
        and r.request.method == "POST",
        timeout=60000,
    ) as listed:
        tour.click(fetch)
    assert listed.value.ok, (
        f"listing models failed: HTTP {listed.value.status} - "
        "check the base URL and key typed above"
    )
    expect(editor.get_by_text(re.compile(r"^From this endpoint"))).to_be_visible(timeout=20000)
    tour.type_into(_editor_field(page, "Model"), LLM_MODEL, delay=42)
    tour.beat(900)

    make_default = _editor_field(page, "Make this my default")
    expect(make_default).to_be_checked()
    tour.focus(make_default, hold=1200)
    tour.say(
        "The first one becomes your default",
        "Change the default, or add another configuration, at any time.",
        hold=2600,
    )

    tour.hush()
    # Assert on the POST and on the row it adds, not on a transient message:
    # the request surfaces a failed save instead of letting it read as a slow
    # one, and the row is the durable proof on screen.
    with page.expect_response(
        lambda r: r.url.endswith("/api/agents/llm/configs")
        and r.request.method == "POST",
        timeout=45000,
    ) as saved:
        tour.click(editor.get_by_role("button", name="Add configuration", exact=True))
    assert saved.value.status == 201, (
        f"saving the configuration failed: {saved.value.status} {saved.value.text()}"
    )
    expect(editor).to_have_count(0, timeout=20000)
    row = section.get_by_role("row").filter(has_text="Lab server")
    expect(row).to_contain_text("Default", timeout=15000)
    expect(row).to_contain_text("saved")
    tour.focus(row, hold=1500)
    tour.say(
        "The key is saved, and never sent back",
        "The list only knows that one exists.",
        hold=3000,
    )
    tour.click(page.get_by_role("tab", name="Agent configuration", exact=True))
    expect(page.get_by_test_id("llm-active")).to_contain_text("Lab server", timeout=15000)
    tour.focus(page.get_by_test_id("llm-active"), hold=1500)
    tour.hush()
    _close_api_settings(ctx)
    # If the drawer was the way in (canvas), put it back so the next scene
    # starts on a clean canvas rather than behind a panel it did not open.
    closer = page.get_by_role("button", name="Close Agent Catalog drawer")
    if closer.count():
        closer.first.click()
        expect(page.locator(DRAWER_AGENTS)).to_have_count(0, timeout=8000)
    tour.hush()


def scene_canvas(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter("03", "The dataflow canvas", "Where analysis is authored.")
    tour.click(page.get_by_role("button", name="+ New Dataflow"))
    page.wait_for_url("**/dataflow/**", timeout=20000)
    page.wait_for_timeout(2000)
    tour.say(
        "One canvas, several abstraction levels",
        "Python and JavaScript code, declarative grammars, and GUI widgets.",
        hold=2600,
    )
    tour.focus(page.locator("#tools-menu"), hold=1600)
    tour.say(
        "The built-in nodes, under Built-in on the rail",
        "Loading, computation, pooling, maps, charts.",
        hold=2600,
    )
    # The tiles are drawn only while the Built-in palette is open.
    open_tools_palette(page, "builtin")
    for tile, label in (
        ("#tile-data-loading", "Data Loading"),
        ("#tile-python-computation", "Python Computation"),
        ("#tile-data-pool", "Data Pool"),
        ("#tile-autk-grammar", "Autark: 2D and 3D maps, GPU compute"),
        ("#tile-vis-vega", "Vega-Lite charts"),
    ):
        locator = page.locator(tile)
        if not locator.count():
            continue
        tour.say(label, hold=200)
        # Into view first, in case the palette's tile area scrolls.
        locator.scroll_into_view_if_needed()
        tour.focus(locator, hold=800)
    tour.hush()
    close_tools_palette(page, "builtin")
    tour.say(
        "The top bar for the rest",
        "File, View and Share, then the six catalogs.",
        hold=2200,
    )
    for label in ("File", "View", "Share"):
        tour.click(_menu(page, label), force=True, hold=1100)
        # Escape closes a bar menu, so there is no second click to close it.
        page.keyboard.press("Escape")
    for name in ("Node", "Data", "Agent", "Discovery", "Model", "Scenario"):
        tour.focus(page.get_by_role("button", name=f"{name} Catalog", exact=True), hold=500)
    tour.hush()


def scene_data_catalog(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "04", "The Data Catalog",
        "Datasets are first-class: browse, add, import your own, publish.",
    )
    palette = open_tools_palette(page, "datasets")
    tour.say(
        "Every dataflow carries its datasets",
        "The rail lists what this dataflow can load; the catalog is the library.",
        hold=2600,
    )
    browse = palette.get_by_role("button", name="Browse Data Catalog +")
    tour.click(browse, force=True)

    root = page.locator(DRAWER_DATA)
    root.wait_for(state="attached", timeout=15000)
    expect(root).to_have_attribute("aria-hidden", "false", timeout=10000)
    drawer = page.get_by_role("dialog").filter(
        has=page.get_by_role("heading", name="Data Catalog", exact=True)
    )
    expect(drawer).to_be_visible(timeout=10000)
    tour.say(
        "CSV, GeoJSON, Parquet, GeoTIFF, Shapefile, OSM PBF",
        "Published datasets, your imports, and outputs computed by other nodes.",
        hold=3000,
    )

    card = drawer.locator(f'{CARD}[data-dataset-id="{DATASET_ID}"]')
    expect(card).to_have_count(1, timeout=20000)
    tour.focus(card, hold=1400)
    tour.hush()
    add = card.get_by_role("button", name="Add to project", exact=True)
    tour.click(add)
    with page.expect_response(
        lambda r: "/datasets/install" in r.url
        and r.request.method == "POST" and r.ok,
        timeout=60000,
    ):
        accept_confirm_dialog(
            page, title=re.compile(r"^Add "), button="Add to project"
        )
    expect(
        drawer.locator(f'{CARD}[data-dataset-id="{DATASET_ID}"]').get_by_role(
            "button", name="Remove from project", exact=True
        )
    ).to_be_visible(timeout=25000)
    tour.say(
        "Added to this dataflow",
        "Installed into the account's store and pinned to the dataflow spec.",
        hold=2400,
    )
    tour.hush()
    _close_data_drawer(page)
    row = page.locator(f'#datasets-palette [data-dataset-id="{DATASET_ID}"]')
    expect(row).to_have_count(1, timeout=20000)
    tour.focus(row, hold=1200)
    ctx.state["dataset_row"] = row


def scene_build(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter("05", "Authoring a dataflow", "Drag, wire, write, run.")

    row = ctx.state.get("dataset_row")
    if row is None:
        row = open_tools_palette(page, "datasets").locator(
            f'[data-dataset-id="{DATASET_ID}"]'
        )
    tour.say(
        "Drag a dataset onto the canvas",
        "Curio writes the loader for you, in the right format for the file.",
        hold=2600,
    )
    tour.focus(row, hold=700)
    _reset_zoom(page)
    pane = page.locator(".curio-canvas-drop-target").bounding_box()
    if pane:
        tour.point_at(pane["x"] + POS_LOADER[0] + 240, pane["y"] + POS_LOADER[1] + 40)
    loader_id = drag_to_canvas(page, row, at=POS_LOADER)
    tour.beat(1400)
    tour.hush()
    # The palette strip sits over the pane; from here on the graph is the point.
    # No fitView here, deliberately: fitting a single node zooms the pane right
    # in, and the next drop - whose offset is in screen pixels - then lands on
    # top of this node instead of 610px to its right, which makes connect_nodes
    # fail with the output handle covered by the other node's editor.
    close_tools_palette(page, "datasets")

    tour.say(
        "A Data Loading node, already coded",
        "pandas.read_csv against the installed copy, returning a DataFrame.",
        hold=3000,
    )
    tour.say(
        "Now a transformation to consume it",
        "Built-in node types drag off the same rail.",
        hold=2200,
    )
    _reset_zoom(page)
    transform_id = drag_builtin_to_canvas(page, TRANSFORM_TILE, at=POS_TRANSFORM)
    tour.beat(900)
    _fit_view(page)

    tour.say(
        "Connect them",
        "The upstream result arrives in the next node as `input_0`.",
        hold=2000,
    )
    connect_nodes(page, loader_id, transform_id)
    tour.beat(1200)
    tour.hush()

    tour.say(
        "Write the analysis",
        "Each code node is a Monaco editor running in a sandboxed process.",
        hold=2400,
    )
    _center_on(page, transform_id, zoom=0.95)
    set_node_code(page, transform_id, TRANSFORM_CODE)
    tour.beat(1600)

    tour.say("Run the loader", "", hold=1200)
    _center_on(page, loader_id, zoom=0.9)
    tour.hush()
    play = node_locator(page, loader_id).locator("svg.fa-circle-play")
    tour.focus(play, hold=400)
    run_node_and_wait(page, loader_id, node_type=LOADER_TYPE)
    tour.beat(1500)

    tour.say(
        "Play a node and its ancestors run first",
        "Results are cached as DuckDB artifacts and passed down the edges.",
        hold=2600,
    )
    _center_on(page, transform_id, zoom=0.9)
    tour.hush()
    output = run_node_and_wait(page, transform_id, node_type=TRANSFORM_TYPE)
    tour.beat(2400)
    _log(f"[tour] transformation output: {output[:200]}")
    _fit_view(page)
    ctx.state["loader_id"] = loader_id
    ctx.state["transform_id"] = transform_id

    tour.say(
        "Save it",
        "Auto-save, an unsaved-changes guard, and a save-status indicator.",
        hold=2200,
    )
    tour.click(_menu(page, "File"), force=True)
    save = page.get_by_role("button", name="Save dataflow", exact=True)
    save.wait_for(state="visible", timeout=10000)
    with page.expect_response(
        lambda r: "/api/projects" in r.url
        and r.request.method in ("POST", "PUT") and r.ok,
        timeout=40000,
    ):
        tour.click(save)
    save.wait_for(state="hidden", timeout=30000)
    tour.hush()


def scene_lineage(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "06", "Dataset lineage",
        "Outputs become inputs, and Curio remembers who made what.",
    )
    tour.click(page.get_by_role("button", name="Data Catalog", exact=True))
    root = page.locator(DRAWER_DATA)
    root.wait_for(state="attached", timeout=15000)
    expect(root).to_have_attribute("aria-hidden", "false", timeout=10000)
    drawer = page.get_by_role("dialog").filter(
        has=page.get_by_role("heading", name="Data Catalog", exact=True)
    )
    card = drawer.locator(f'{CARD}[data-dataset-id="{DATASET_ID}"]')
    expect(card).to_have_count(1, timeout=20000)
    tour.click(card.locator(f'button[aria-label^="View {DATASET_TITLE} ("]'))

    tabs = page.get_by_role("navigation", name="Dataset detail sections")
    expect(tabs).to_be_visible(timeout=20000)
    tour.say(
        "Every dataset has a detail panel",
        "Schema, preview, provenance and downstream usage.",
        hold=2600,
    )
    tour.click(tabs.get_by_role("button", name="Lineage", exact=True))
    center = page.locator('section[aria-label="Dataset content"]')
    expect(
        center.get_by_role("heading", name=re.compile(r"^Dataflows"))
    ).to_be_visible(timeout=15000)
    tour.say(
        "Consumed by the node we just wired",
        "The graph is read back from the saved dataflow, not hand-maintained.",
        hold=3200,
    )
    tour.hush()
    tour.beat(1200)
    page.locator('button[aria-label="Close"]:not([data-dismiss="toast"])').click()
    expect(tabs).to_have_count(0, timeout=10000)
    _close_data_drawer(page)


def scene_node_catalog(ctx: Ctx) -> None:
    with catalog_test_package(ctx.backend, PKG_DIR):
        _add_a_package_from_the_node_catalog(ctx)


def _add_a_package_from_the_node_catalog(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "07", "The Node Catalog",
        "Every node lives in a versioned, shareable package.",
    )
    palette = open_tools_palette(page, "packages")
    tour.click(
        palette.get_by_role("button", name=re.compile(r"^Browse Node Catalog")),
        force=True,
    )
    drawer = page.get_by_role("dialog").filter(
        has=page.get_by_role("heading", name="Node Catalog", exact=True)
    )
    expect(drawer).to_be_visible(timeout=15000)
    tour.say(
        "Built-ins, community packages, and your own",
        "Mix them freely in one dataflow; a lockfile pins the exact set.",
        hold=3000,
    )
    search = drawer.get_by_placeholder("Search packages, publishers, tags…")
    tour.type_into(search, PKG_NAME, delay=90)
    tour.beat(1200)

    card = drawer.locator(f'article[data-pkg-dir="{PKG_DIR}"]')
    expect(card).to_have_count(1, timeout=15000)
    tour.focus(card, hold=1500)
    tour.say("Add it to the dataflow", "", hold=1000)
    tour.hush()
    with page.expect_response(
        lambda r: r.url.endswith("/api/packages/resolve"), timeout=40000
    ):
        card.get_by_role("button", name="Add to project", exact=True).click()
    dialog = page.get_by_role("dialog").filter(
        has=page.get_by_role("heading", name=f'Add "{PKG_NAME}"', exact=True)
    )
    expect(dialog).to_be_visible(timeout=15000)
    tour.say(
        "Dependencies are resolved before anything is installed",
        "Python and JS requirements are read from the package manifest.",
        hold=2800,
    )
    confirm = dialog.get_by_role("button", name="Add to project", exact=True)
    tour.hush()
    with page.expect_response(
        lambda r: "/api/packages/projects/" in r.url
        and r.url.endswith("/install")
        and r.request.method == "POST" and r.ok,
        timeout=60000,
    ):
        tour.click(confirm)
    expect(dialog).to_have_count(0, timeout=40000)
    expect(
        card.get_by_role("button", name="Remove from project", exact=True)
    ).to_be_visible(timeout=25000)
    tour.say("Installed", "No reload: the palette re-renders in place.", hold=2000)
    tour.hush()
    drawer.locator("header").get_by_role(
        "button", name="Close Node Catalog drawer"
    ).click()
    expect(page.locator(DRAWER_NODES)).to_have_count(0, timeout=8000)
    new_row = page.locator(f'#packages-palette [data-pkg-palette-coords~="{PKG_DIR}"]')
    expect(new_row).to_have_count(1, timeout=25000)
    tour.focus(new_row, hold=2000)
    tour.say(
        "Its nodes are now draggable",
        "Authoring your own works the same way: Save as package node.",
        hold=2600,
    )
    tour.hush()
    close_tools_palette(page, "packages")


def scene_libraries(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.say(
        "Python libraries, managed from the canvas",
        "Curio detects imports a dataflow needs and installs them per account.",
        hold=2600,
    )
    tour.click(_menu(page, "File"), force=True)
    tour.click(page.get_by_role("button", name="Installed libraries", exact=True))
    expect(
        page.get_by_role("heading", name="Installed libraries")
    ).to_be_visible(timeout=20000)
    tour.beat(2600)
    tour.hush()
    page.get_by_role("button", name="Close", exact=True).first.click()
    expect(
        page.get_by_role("heading", name="Installed libraries")
    ).to_have_count(0, timeout=10000)


def scene_agent_catalog(ctx: Ctx) -> None:
    """The third catalog, alongside the Node and Data ones."""
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "08", "The Agent Catalog",
        "The third catalog: the assistants you attach to a dataflow.",
    )
    # Every dataflow starts with the agents Curio adds by default, so the four
    # this scene adds (the Node Builder brings the Dataset Finder) are taken
    # out of it through the API before the drawer shows them: each card then
    # offers Add. A dataflow never saved has no lockfile and its cards read the
    # account's agents, so there they are taken out of all its projects.
    take_agents_out(
        ctx.backend, _session_token(page),
        (AGENT_EXPLAINER, AGENT_CONNECTION, AGENT_FINDER, AGENT_BUILDER),
        project_id=_dataflow_id(page),
    )
    # The rail's agent palette read the lockfile when the dataflow opened. It
    # reads it again on the signal the drawer sends after an Add, so its count
    # starts from none here and each Add below raises it.
    page.evaluate("() => window.dispatchEvent(new Event('curio:agent-catalog-refresh'))")
    drawer = _open_agent_drawer(ctx)
    tour.say(
        "Nodes, data - and agents",
        "Four ship built in, each a versioned package like any other.",
        hold=2900,
    )
    tour.say(
        "Five categories",
        "node, canvas, data, evaluate and package - each with its own colour.",
        hold=2700,
    )

    search = drawer.get_by_placeholder(AGENT_SEARCH_PLACEHOLDER)
    tour.type_into(search, "explain", delay=85)
    tour.beat(1200)
    _add_agent(ctx, drawer, AGENT_EXPLAINER)
    tour.say("Added to this dataflow", "", hold=1300)

    search.fill("")
    tour.beat(700)
    tour.type_into(search, "connection", delay=85)
    tour.beat(900)
    _add_agent(ctx, drawer, AGENT_CONNECTION)

    search.fill("")
    tour.beat(700)
    tour.type_into(search, "builder", delay=85)
    tour.beat(900)
    tour.say(
        "Agents can require other agents",
        "Its Add button counts the agents it requires: the closure comes with it.",
        hold=3000,
    )
    _add_agent(ctx, drawer, AGENT_BUILDER, hold=1800)
    tour.hush()

    settings = drawer.get_by_role("button", name=re.compile("API Settings"))
    if settings.count():
        tour.focus(settings.first, hold=1500)
        tour.say(
            "The provider lives one click away",
            "This cog opens API Settings on the model each agent runs on.",
            hold=2600,
        )
        tour.hush()

    drawer.get_by_role("button", name="Close Agent Catalog drawer").click()
    expect(page.locator(DRAWER_AGENTS)).to_have_count(0, timeout=8000)

    # The palette re-reads the lockfile off a window event, with no reload.
    palette = open_tools_palette(page, "agents")
    row = _agent_row(page, AGENT_EXPLAINER)
    expect(row).to_have_count(1, timeout=25000)
    tour.focus(palette, hold=1200)
    tour.say(
        "Added is not attached",
        "The palette holds what this dataflow may use. Attaching binds one to a target.",
        hold=3000,
    )
    tour.hush()


def scene_agent_attach(ctx: Ctx) -> None:
    """Attach to a node, to a connection, and to the canvas."""
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "09", "Attaching an agent",
        "A node, a connection, or the whole canvas.",
    )
    _reset_zoom(page)
    _fit_view(page, padding=0.3)
    open_tools_palette(page, "agents")

    transform_id = ctx.state.get("transform_id")
    if transform_id is None:
        candidates = _node_ids_by_type(page, TRANSFORM_TYPE)
        transform_id = candidates[0] if candidates else None
    assert transform_id, "no transformation node on the canvas to attach to"

    # 1. onto a node
    tour.say(
        "Drop it on a node",
        "The agent binds to that node, with its own chat and its own settings.",
        hold=2800,
    )
    _drag_agent_to(
        ctx, AGENT_EXPLAINER, lambda: _node_client_point(page, transform_id)
    )
    _expect_attach_toast(ctx, "the node")
    tour.hush()

    # 2. onto the connection between the two nodes
    if _edge_client_point(page):
        tour.say(
            "Or on the connection itself",
            "An agent that reasons about what flows between two nodes.",
            hold=2800,
        )
        _drag_agent_to(ctx, AGENT_CONNECTION, lambda: _edge_client_point(page))
        _expect_attach_toast(ctx, "the connection")
        tour.hush()
    else:
        _log("[tour] no edge interaction path found; skipping the connection attach")

    # 3. onto empty canvas
    tour.say(
        "Or on the canvas",
        "A canvas agent sees the whole dataflow rather than one node.",
        hold=2800,
    )
    _drag_agent_to(ctx, AGENT_BUILDER, lambda: _empty_canvas_point(page))
    _expect_attach_toast(ctx, "the canvas")
    tour.hush()

    close_tools_palette(page, "agents")

    # The goal is the Goal line under the header of every agent's chat: the
    # Dataflow Builder's, just attached, here.
    builder = page.get_by_role(
        "button", name=re.compile(r"^Open chat with Dataflow Builder")
    ).first
    builder.wait_for(state="visible", timeout=20000)
    tour.click(builder)
    panel = page.get_by_role("dialog", name=re.compile(r"^Chat with "))
    add = panel.get_by_role("button", name="Add what this dataflow is for")
    add.wait_for(state="visible", timeout=20000)
    tour.say(
        "Tell them what the dataflow is for",
        "One sentence, shared with every agent and saved with the dataflow.",
        hold=2900,
    )
    tour.click(add)
    goal = panel.get_by_label("Dataflow goal")
    goal.wait_for(state="visible", timeout=20000)
    tour.type_into(goal, DATAFLOW_GOAL, delay=32)
    goal.press("Enter")
    tour.beat(900)
    tour.click(panel.get_by_label("Close chat"))
    tour.hush()
    ctx.state["agent_node_id"] = transform_id


def scene_agent_run(ctx: Ctx) -> None:
    """Ask an attached agent a real question and wait for a real answer."""
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "10", "Running an agent",
        "A live model, answering about this dataflow.",
    )
    badge = page.get_by_role(
        "button", name=re.compile(r"^Open chat with Researcher")
    ).first
    badge.wait_for(state="visible", timeout=20000)
    tour.click(badge)

    panel = page.get_by_role("dialog", name=re.compile(r"^Chat with "))
    expect(panel).to_be_visible(timeout=20000)
    tour.say(
        "Every attachment is its own conversation",
        "Its own transcript, its own editable opening instruction.",
        hold=2800,
    )

    intent = panel.get_by_role("button", name="Edit initial intent")
    if intent.count():
        tour.focus(intent.first, hold=1400)
    tour.hush()

    composer = panel.get_by_label(re.compile(r"^Message "))
    tour.type_into(composer, "What does this node compute, and why?", delay=38)
    tour.hush()

    if not LIVE_PROVIDER:
        # Show the surface, but do not send: with no provider the reply would be
        # an error bubble, and filming that is worse than filming nothing.
        _log(f"[tour] no provider configured (missing: {MISSING_PROVIDER}); skipping the live agent run")
        tour.say(
            "Add an LLM configuration in API Settings to run it",
            "Curio ships no endpoint of its own, so nothing is called until you set one.",
            hold=3000,
        )
        tour.hush()
        close_chat = panel.get_by_label("Close chat")
        if close_chat.count():
            tour.click(close_chat.first)
        return

    # Watch every call the run makes, not just the first one to come back.
    # The panel opens an SSE stream (/run/stream) that answers 200 and then
    # carries the failure down the stream, and falls back to the plain /run,
    # which is where a provider failure actually shows up as a status. Asserting
    # on the first response alone let a run that 502'd record as a success -
    # the ledger said `"status": "error", "usage": null` while the scene passed.
    run_calls: list = []

    def _record(response) -> None:
        if "/attachments/" in response.url and "/run" in response.url:
            run_calls.append(response)

    page.on("response", _record)

    # A live provider: gate on the request completing, not on any wording.
    # 180s because a cold remote model can be slow and a truncated wait would
    # read on camera as the feature being broken.
    try:
        with page.expect_response(
            lambda r: "/attachments/" in r.url and "/run" in r.url,
            timeout=180000,
        ) as run:
            tour.click(panel.get_by_label("Send"))
        reply = run.value
    except PlaywrightTimeoutError:
        _log("[tour] agent run did not return in time; continuing the take")
        tour.say("The agent is still thinking", "", hold=1200)
        reply = None

    if reply is not None:
        tour.say(
            "Answered by the endpoint configured in API Settings",
            "No key, no answer - Curio ships no provider of its own.",
            hold=3200,
        )
        # Let the reply stream in and be visible rather than cutting on arrival,
        # and give the non-streaming fallback time to land before judging.
        tour.beat(4200)

    page.remove_listener("response", _record)

    failed = [r for r in run_calls if not r.ok]
    if failed:
        first = failed[0]
        # Not the body: a gateway's error text can name the servers behind it.
        raise AssertionError(
            "the agent run failed, so this scene would record a broken agent: "
            f"HTTP {first.status} from {first.url}\n"
            "Check the provider in API Settings - a rejected key, an unreachable "
            "base URL and a model the endpoint does not serve all land here."
        )
    assert run_calls, "the agent run made no request at all"
    # A configured-but-unusable provider is reported in the panel rather than as
    # a status, so check the surface the viewer is actually looking at too.
    blocked = panel.get_by_text(re.compile("No AI provider is configured", re.I))
    assert blocked.count() == 0, (
        "the agent surface reports no configured provider; API Settings did "
        "not take effect for this account"
    )

    tour.hush()
    close_chat = panel.get_by_label("Close chat")
    if close_chat.count():
        tour.click(close_chat.first)
    tour.beat(700)


def scene_linked_views(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "11", "Visualization",
        "Vega-Lite views driven by real urban data, run end to end.",
    )
    _new_dataflow_from_menu(ctx)
    tour.say(
        "Load a published example",
        "Chicago speed-camera violations: load, aggregate, two linked views.",
        hold=2600,
    )
    _load_example(ctx, EXAMPLE_LINKED, expected_nodes=4)
    tour.say(
        "Play All runs the graph in topological order",
        "400k rows are trimmed at load, aggregated, then handed to both charts.",
        hold=3000,
    )
    tour.hush()
    _play_all(ctx)
    tour.say(
        "Two views from one computation",
        "A bar chart per camera and a total-by-year line, fed by the same node.",
        hold=3200,
    )
    tour.hush()
    _fit_view(page, padding=0.12)
    tour.beat(2000)
    ctx.state["vega_ids"] = _node_ids_by_type(page, "vis-vega")


def scene_dashboard(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.say(
        "Pin the views you want to present",
        "Pinned views make a dashboard: a page of its own, with its own link.",
        hold=2600,
    )
    for node_id in (ctx.state.get("vega_ids") or _node_ids_by_type(page, "vis-vega"))[:2]:
        # Found by its accessible name, as the walkthroughs find it
        # (walkthroughs/robustness.py, dashboard-page-renders-pinned-charts). The icon
        # classes this used to match changed, and the scene then pinned nothing.
        pin = node_locator(page, node_id).get_by_role("button", name="Pin to dashboard").first
        if not pin.count():
            _log(f"[tour] no dashboard pin control on {node_id}")
            continue
        tour.click(pin, hold=700)
    tour.hush()

    # Pins live in the saved spec, and the dashboard renders what is on disk.
    with page.expect_response(
        lambda r: "/api/projects" in r.url
        and r.request.method in ("POST", "PUT") and r.ok,
        timeout=40000,
    ):
        tour.click(page.locator("[data-curio-save-state]").first, force=True)
    match = re.search(r"/dataflow/([0-9a-f-]{36})", page.url)
    if not match:
        _log(f"[tour] no saved dataflow to open a dashboard for: {page.url}")
        return
    project_id = match.group(1)

    tour.click(page.get_by_test_id("share-menu-btn"), force=True)
    tour.focus(page.get_by_test_id("open-dashboard-link"), hold=1400)
    # The menu opens the dashboard in a new tab. A recording follows one page,
    # so the tour opens it in this one; the tab itself is covered by
    # test_dashboard_page_e2e.py.
    tour.click(page.get_by_test_id("share-menu-btn"), force=True)
    page.goto(f"{page.url.split('/dataflow/')[0]}/dashboard/{project_id}")
    page.get_by_test_id("open-dataflow-link").wait_for(state="visible", timeout=45000)
    tour.beat(3200)
    tour.say(
        "The same dataflow, presented",
        "Charts draw from the saved outputs, with nothing to press. Share the link.",
        hold=2600,
    )
    tour.hush()
    tour.click(page.get_by_test_id("open-dataflow-link"))
    page.wait_for_selector(".react-flow__node", timeout=45000)
    tour.beat(1200)
    _fit_view(page)


def scene_provenance(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "12", "Provenance",
        "Curio tracks how a dataflow got to be the way it is.",
    )
    tour.click(_menu(page, "View"))
    tour.click(page.get_by_test_id("provenance-menu-item"))
    tour.beat(1500)
    tour.say(
        "Versions of the dataflow, as a graph",
        hold=3200,
    )
    tour.hush()
    page.keyboard.press("Escape")
    tour.beat(900)
    for label in ("Close", "close"):
        button = page.get_by_role("button", name=label, exact=True)
        if button.count():
            with suppress(Exception):
                button.first.click(timeout=2500)
                break


def scene_interaction(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "13", "Linked interactions",
        "A selection in one view is data the rest of the graph can read.",
    )
    _new_dataflow_from_menu(ctx)
    _load_example(ctx, EXAMPLE_INTERACTION, expected_nodes=3)
    tour.say(
        "Loader, Data Pool, Vega-Lite view",
        "The pool fans one result out and collects interaction state back.",
        hold=2800,
    )
    tour.hush()
    _play_all(ctx)

    vega_ids = _node_ids_by_type(page, "vis-vega")
    if not vega_ids:
        return
    _center_on(page, vega_ids[0], zoom=1.0)
    tour.say(
        "Hovering a bar writes back into the data",
        "The interaction becomes a column every downstream node can use.",
        hold=2800,
    )
    # Sweep the pointer across the plot rather than clicking marks: the Vega
    # view is one canvas, so every mark shares its bounding box and hovering
    # "each mark" would hover the same pixel five times. Walking x across the
    # plotting area is what actually fires pointerover on successive bars.
    # The chart itself, inside its Vega mount (``"vega" + nodeId``, as the
    # dashboard walkthrough finds it). A bare "canvas, svg" in the node matches
    # the first icon in its title bar instead.
    plot = page.locator(f"#vega{vega_ids[0]}").locator("canvas, svg.marks").first
    box = plot.bounding_box()
    if box:
        y = box["y"] + box["height"] * 0.7
        left = box["x"] + box["width"] * 0.22
        right = box["x"] + box["width"] * 0.88
        for index in range(5):
            x = left + (right - left) * index / 4
            tour.point_at(x, y, hold=200)
            page.mouse.move(x, y)
            tour.beat(1100)
    tour.beat(1500)
    tour.hush()


def scene_autark(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "14", "Autark: maps and GPU compute",
        "One declarative UrbanSpec for data loading, WGSL compute and rendering.",
    )
    _new_dataflow_from_menu(ctx)
    _load_example(ctx, EXAMPLE_AUTARK, expected_nodes=3)
    tour.say(
        "An OSM extract, parsed in Curio's sandbox",
        "autk-db reads a local .pbf; no tile server, no Overpass call.",
        hold=3000,
    )
    tour.hush()
    # Each node is waited for by itself, so one that fails stops the scene
    # instead of passing for settled.
    _play_all(ctx, settle=[(n, "autk-grammar") for n in (AUTARK_LOAD, AUTARK_PLOT, AUTARK_MAP)])
    tour.say(
        "A histogram and a map, linked",
        "Brushing building heights highlights those buildings on the WebGPU map.",
        hold=3000,
    )
    tour.hush()
    # The two views, plot above map, as large as the frame's height allows,
    # with the loader beside them: clear of the left rail and the dataflow's
    # title, and above the bottom strip the guide crops away.
    _frame_nodes(
        page, [AUTARK_LOAD, AUTARK_PLOT, AUTARK_MAP], (180, 125, 1260, 755), max_zoom=1.0,
    )
    plot = f"#autk-grammar-plot-{AUTARK_PLOT}"
    area = brush_area(page, plot)
    assert area, "the histogram drew no brush overlay"
    # The span the interaction test brushes on this example: the lowest bars,
    # where most of the buildings are.
    _drag_on_camera(
        ctx,
        assert_in_view(page, *at_fraction(area, (0.02, 0.5)), "the brush's start"),
        assert_in_view(page, *at_fraction(area, (0.3, 0.5)), "the brush's end"),
    )
    wrong = brush_mismatches(page, plot)
    assert wrong is not None, "the brush did not stay on the histogram"
    assert not wrong, f"the brush on the histogram lit the wrong bars: {wrong}"
    lit = lit_marks(page, plot, at_least=0.01)
    assert lit and lit["lit"], f"the brush on the histogram lit no bars: {lit}"
    # The real pointer leaves the plot, which shows its header's buttons while
    # hovered, for the empty canvas under the loader. The tour's cursor moves
    # to the water beside the island, off the buildings and the legend.
    loader = node_locator(page, AUTARK_LOAD).bounding_box()
    if loader:
        page.mouse.move(loader["x"] + loader["width"] / 2, loader["y"] + loader["height"] + 60)
    canvas = page.locator(f"#autk-grammar-map-{AUTARK_MAP}").bounding_box()
    if canvas:
        tour.point_at(canvas["x"] + canvas["width"] * 0.2, canvas["y"] + canvas["height"] * 0.45, hold=900)
    tour.beat(4500)


def _fit_nodes(page, node_ids: list[str], padding: float = 0.06) -> None:
    """Frame only these nodes."""
    page.evaluate(
        """({ ids, padding }) => {
            const rf = window.__curio_reactFlow;
            if (!rf) return;
            rf.fitView({ nodes: ids.map((id) => ({ id })), padding, duration: 600 });
        }""",
        {"ids": node_ids, "padding": padding},
    )
    page.wait_for_timeout(1200)


def _node_positions(page) -> dict[str, tuple[float, float]]:
    """Every node's canvas position."""
    return {
        n["id"]: (n["x"], n["y"])
        for n in page.evaluate(
            """() => window.__curio_reactFlow.getNodes().map((n) => ({
                id: n.id, x: n.position.x, y: n.position.y,
            }))"""
        )
    }


def _drag_node_by(page, node_id: str, dx: float, dy: float) -> None:
    """Drag a node by its header, *dx* and *dy* in canvas units, with the mouse.

    Not ``setNodes``: see utils, a store write is pushed back on the next render.

    Across first, then up or down, a few pixels at a time. Autark pans a map on
    any move of a pressed pointer over its canvas, even one that was not
    pressed there (autk-map's ``pointerMove``), and a big step lets the pointer
    run ahead of the node it drags: a straight drag of the heat scene's scatter
    plot up past the map's corner panned the map.
    """
    zoom = page.evaluate("() => window.__curio_reactFlow.getViewport().zoom")
    box = node_locator(page, node_id).bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + 15 * zoom
    page.mouse.move(x, y)
    page.mouse.down()
    for leg_x, leg_y in ((dx * zoom, 0.0), (0.0, dy * zoom)):
        steps = max(1, math.ceil(max(abs(leg_x), abs(leg_y)) / 6))
        for i in range(1, steps + 1):
            page.mouse.move(x + leg_x * i / steps, y + leg_y * i / steps)
            page.wait_for_timeout(20)
        x, y = x + leg_x, y + leg_y
    page.mouse.up()
    page.wait_for_timeout(600)


@contextmanager
def _maps_ignore_the_pointer(page):
    """No Autark map canvas takes pointer events while inside.

    For a drag that only passes over a map, such as an edge drawn across one:
    autk-map pans its camera on any move of a pressed pointer over its canvas,
    even one pressed elsewhere (see ``_drag_node_by``), and the pan can carry
    the whole drawing out of view. Back on leaving, for picks and brushes."""
    js = """(value) => {
        for (const el of document.querySelectorAll('[id^="autk-grammar-map-"]')) {
            el.style.pointerEvents = value;
        }
    }"""
    page.evaluate(js, "none")
    try:
        yield
    finally:
        page.evaluate(js, "")


def _frame_nodes(
    page, node_ids: list[str], box: tuple[int, int, int, int], max_zoom: float | None = None,
) -> None:
    """Pan and zoom so these nodes fill *box* (left, top, right, bottom, in page
    pixels), zoomed in no further than *max_zoom*: above 1 a map's canvas is
    stretched."""
    page.evaluate(
        """({ ids, box, maxZoom }) => {
            const rf = window.__curio_reactFlow;
            const nodes = rf.getNodes().filter((n) => ids.includes(n.id));
            const x0 = Math.min(...nodes.map((n) => n.position.x));
            const y0 = Math.min(...nodes.map((n) => n.position.y));
            const x1 = Math.max(...nodes.map((n) => n.position.x + (n.width || 525)));
            const y1 = Math.max(...nodes.map((n) => n.position.y + (n.height || 350)));
            const [left, top, right, bottom] = box;
            const zoom = Math.min(
                (right - left) / (x1 - x0), (bottom - top) / (y1 - y0), maxZoom ?? Infinity,
            );
            const pane = document.querySelector('.react-flow').getBoundingClientRect();
            rf.setViewport({
                x: left - pane.left + ((right - left) - (x1 - x0) * zoom) / 2 - x0 * zoom,
                y: top - pane.top + ((bottom - top) - (y1 - y0) * zoom) / 2 - y0 * zoom,
                zoom,
            }, { duration: 600 });
        }""",
        {"ids": node_ids, "box": list(box), "maxZoom": max_zoom},
    )
    page.wait_for_timeout(1200)


def scene_heat(ctx: Ctx) -> None:
    """The Milan heat example, run end to end, for the guide's home page.

    Only when CURIO_TOUR_SCENES names it: the still is taken at a larger
    viewport than the video's, which would show as a jump in the full tour.
    """
    page, tour = ctx.page, ctx.tour
    _new_dataflow_from_menu(ctx)
    _load_example(ctx, EXAMPLE_HEAT, expected_nodes=_example_node_count(EXAMPLE_HEAT))
    tour.hush()
    maps = _node_ids_by_type(page, "autk-grammar")
    charts = _node_ids_by_type(page, "vis-vega")
    _play_all(
        ctx, timeout_ms=420000,
        settle=[(i, "autk-grammar") for i in maps] + [(i, "vis-vega") for i in charts],
    )
    page.set_viewport_size(STILL_SIZE)
    page.wait_for_timeout(1500)
    # The dataflow ends in a column of views. Moving the scatter plot beside the
    # map makes a block that fills a wide frame: the gt_65 projection (the Data
    # Transformation in the map's column) and its box plot above, the map and
    # the scatter plot below.
    at = _node_positions(page)
    scatter, boxplot = sorted(charts, key=lambda i: at[i][0])
    projection = next(
        i for i in _node_ids_by_type(page, "python-computation")
        if abs(at[i][0] - at[maps[0]][0]) < 1
    )
    block = [projection, boxplot] + maps + [scatter]
    _fit_nodes(page, block)
    _drag_node_by(
        page, scatter,
        at[boxplot][0] - at[scatter][0], at[maps[0]][1] - at[scatter][1],
    )
    # Clear of the left rail, the dataflow's title and the version line, which
    # the guide crops away.
    _frame_nodes(page, block, (230, 140, 1870, 1160))
    tour.beat(2500)
    tour.still("heat-views")
    page.set_viewport_size(VIDEO_SIZE)
    page.wait_for_timeout(1000)


def _geo_spec() -> dict:
    """Example 17 cut to the four nodes the catalogs still shows."""
    with open(EXAMPLE_GEO, encoding="utf-8") as fh:
        spec = json.load(fh)
    flow = spec["dataflow"]
    flow["nodes"] = [n for n in flow["nodes"] if n["id"] in GEO_LAYOUT]
    flow["edges"] = [
        e for e in flow["edges"] if e["source"] in GEO_LAYOUT and e["target"] in GEO_LAYOUT
    ]
    for node in flow["nodes"]:
        node["x"], node["y"] = GEO_LAYOUT[node["id"]]
        if node["id"] == GEO_CHART:
            node["content"] = GEO_CHART_SPEC
    flow["name"] = "Downtown Chicago ZIPs"
    flow["task"] = GEO_GOAL
    spec["name"] = flow["name"]
    return spec


def _still_marks(page, name: str) -> None:
    """Write where the still's nodes and agent badges are, in page pixels, next to
    ``<name>.png``, so the guide can highlight them."""
    marks = page.evaluate(
        """(ids) => {
            const box = (el) => {
                if (!el) return null;
                const b = el.getBoundingClientRect();
                return { x: b.x, y: b.y, w: b.width, h: b.height };
            };
            const named = (b) => b.getAttribute('aria-label') || b.title || '';
            return {
                nodes: Object.fromEntries(Object.entries(ids).map(([key, id]) =>
                    [key, box(document.querySelector(`.react-flow__node[data-id="${id}"]`))])),
                badges: [...document.querySelectorAll('button')]
                    .filter((b) => named(b).startsWith('Open chat with '))
                    .map((b) => ({ agent: named(b).slice('Open chat with '.length), ...box(b) })),
                edgeBadges: [...document.querySelectorAll('[data-curio-edge-badges]')].map(box),
                dock: box(document.querySelector('[role="toolbar"][aria-label="Canvas agents"]')),
                rail: box(document.querySelector('#tools-menu')),
            };
        }""",
        {"load": GEO_LOADER, "transform": GEO_TRANSFORM, "map": GEO_MAP, "chart": GEO_CHART},
    )
    stills = os.path.join(out_dir(), "stills")
    os.makedirs(stills, exist_ok=True)
    with open(os.path.join(stills, f"{name}.json"), "w", encoding="utf-8") as fh:
        json.dump(marks, fh, indent=2)


def scene_catalogs(ctx: Ctx) -> None:
    """A small dataflow run end to end with agents attached, for the guide's
    home page: a loader, a transformation, an Autark map and a Vega-Lite chart.

    Only when CURIO_TOUR_SCENES names it, like scene_heat. The project is seeded
    rather than loaded, because an attachment is checked against the saved spec
    and the agents are attached over the API before the page opens it.
    """
    page, tour = ctx.page, ctx.tour
    spec = _geo_spec()
    project = _post_json(
        f"{ctx.backend}/api/testing/stub-project",
        {"username": USER_LOGIN, "name": spec["name"], "spec": spec},
    )
    token = _session_token(page)
    base = f"{ctx.backend}/api/agents/projects/{project['id']}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    for coord in GEO_AGENTS:
        installed = page.request.post(f"{base}/install", headers=headers, data={"coord": coord})
        assert installed.ok, f"installing {coord}: {installed.status} {installed.text()}"
    for coord, target in GEO_ATTACH:
        attached = page.request.post(
            f"{base}/attachments", headers=headers, data={"coord": coord, "target": target},
        )
        assert attached.ok, f"attaching {coord}: {attached.status} {attached.text()}"

    page.goto(f"{ctx.frontend}/dataflow/{project['id']}")
    page.wait_for_load_state("domcontentloaded")
    page.locator("#tools-menu").wait_for(state="visible", timeout=45000)
    page.wait_for_function(
        "() => document.querySelectorAll('.react-flow__node').length >= 4", timeout=45000,
    )
    tour.hush()
    _play_all(ctx, timeout_ms=300000, settle=[(GEO_MAP, "autk-grammar"), (GEO_CHART, "vis-vega")])
    page.set_viewport_size(STILL_SIZE)
    page.wait_for_timeout(1500)
    # Clear of the left rail, the dataflow's title and the agent bar above, and
    # of the version line the guide crops away; the badges hang below the nodes.
    _frame_nodes(page, list(GEO_LAYOUT), (230, 190, 1870, 1110))
    tour.beat(2500)
    _still_marks(page, "catalogs")
    tour.still("catalogs")
    page.set_viewport_size(VIDEO_SIZE)
    page.wait_for_timeout(1000)


# ---------------------------------------------------------------------------
# The guide's scenario, widget and SCOUT pages
# ---------------------------------------------------------------------------
#
# Each of these scenes runs only when CURIO_TOUR_SCENES names it, and works on
# the account's copies of shipped dataflows, so the stack must be started with
# the examples (pytest --with-examples), which also installs the SCOUT packages.

# Example 06: three scenarios over one loader and its Data Pool.
WHATIF_NAME = "Back Bay road sunlight when buildings change"
WHATIF_DATA = "whatif-data"
WHATIF_POOL = "whatif-pool"
WHATIF_EDIT = "whatif-towers-edit"
WHATIF_MAPS = ["whatif-baseline-map", "whatif-modified-map", "whatif-towers-map"]
#: The nodes that compare its scenarios, each with its type: the Vega-Lite
#: package's Bars of the mean sunlight, and the Python node that takes each
#: road's sunlight change.
WHATIF_COMPARES = [("whatif-compare-chart", "bars"), ("whatif-compare-difference", "python-computation")]
WHATIF_BASELINE = "s-baseline"
WHATIF_BASELINE_NODES = ["whatif-baseline-compute", "whatif-baseline-map"]
WHATIF_TWICE = "s-twice"
DRAWER_SCENARIOS = '[data-curio-scenario-catalog-drawer="true"]'

# Example 24: SCOUT's Chicago Loop buildings, their height mosaic and Deep
# Umbra's summer shadow, each on an Autark map.
SHADOW_NAME = "SCOUT shadow model on Chicago Loop buildings"
SHADOW_MAPS = {
    "buildings": "e1b607c4-51b5-5b82-bf4a-0227284def51",
    "mosaic": "ebac4811-abcc-50fe-a61a-cc9c9ac8c011",
    "summer": "6cef8611-e3ec-52d4-9caf-aa5d6cff3d6a",
}
SHADOW_STATS = "8a914e39-4cb1-535d-9a8b-19b45f6be288"

# Example 17: downtown Chicago's ZIP codes from one loader, on an Autark map
# whose ZIP codes a double-click picks. The selectiontag scene adds a Python
# node that reads the picked ZIP code through a selection tag.
ZIPS_NAME = "Autark GeoDataFrame maps"
ZIPS_LOADER = GEO_LOADER
ZIPS_MAP = "eb39411d-d742-52c8-93aa-1424997ead25"
ZIPS_BARS = "dfdcf935-96c9-5dcf-bb44-90376fbafad8"
PICKED_CODE = (
    "picked = \n"
    'zips = input_0[input_0["zip"].isin(picked)]\n'
    'print("Picked:", ", ".join(zips["zip"]))\n'
    "return zips\n"
)
CODE_TYPE = "curio.builtin/python-computation"

# The function the nodefromfunction scene makes a node of.
FUNCTION_CHOICE = "model.scout.deep-umbra@1|deep_umbra|season_factor"


def _session_token(page) -> str:
    return page.evaluate(
        "() => (document.cookie.match(/(?:^|; )session_token=([^;]*)/) || [])[1] || ''"
    )


def _account_project(ctx: Ctx, name: str) -> str:
    """The id of the account's copy of a shipped dataflow. The first listing
    seeds the copies, and a listing soon after can still lack some of them, so
    it is asked again until the copy is there."""
    deadline = time.monotonic() + 180
    while True:
        listed = api_json(f"{ctx.backend}/api/projects", _session_token(ctx.page), timeout=120)
        found = [p["id"] for p in listed if p.get("name") == name]
        if found or time.monotonic() > deadline:
            break
        ctx.page.wait_for_timeout(3000)
    assert found, (
        f"the account has no {name!r}; start the stack with the examples "
        f"(pytest --with-examples): {sorted(p.get('name') or '' for p in listed)}"
    )
    return found[0]


def _empty_project(ctx: Ctx, name: str) -> str:
    """A new, empty project named *name*."""
    spec = {
        "name": name,
        "dataflow": {
            "name": name, "nodes": [], "edges": [], "task": "",
            "timestamp": 0, "provenance_id": name,
        },
    }
    return _post_json(
        f"{ctx.backend}/api/testing/stub-project",
        {"username": USER_LOGIN, "name": name, "spec": spec},
    )["id"]


def _open_project(ctx: Ctx, project_id: str, node_ids: list[str]) -> None:
    page = ctx.page
    page.goto(f"{ctx.frontend}/dataflow/{project_id}")
    page.wait_for_load_state("domcontentloaded")
    page.locator("#tools-menu").wait_for(state="visible", timeout=45000)
    page.wait_for_function("() => !!window.__curio_reactFlow", timeout=45000)
    for node_id in node_ids:
        node_locator(page, node_id).wait_for(state="attached", timeout=45000)
    page.wait_for_timeout(1500)


def _still_with_boxes(ctx: Ctx, name: str, selectors: dict[str, str]) -> None:
    """``tour.still(name)``, with the page boxes of *selectors* written next to
    it as ``<name>.json``, so the guide can crop the still to them."""
    boxes = ctx.page.evaluate(
        """(selectors) => Object.fromEntries(Object.entries(selectors).map(([key, sel]) => {
            const el = document.querySelector(sel);
            if (!el) return [key, null];
            const b = el.getBoundingClientRect();
            return [key, { x: b.x, y: b.y, w: b.width, h: b.height }];
        }))""",
        selectors,
    )
    stills = os.path.join(out_dir(), "stills")
    os.makedirs(stills, exist_ok=True)
    with open(os.path.join(stills, f"{name}.json"), "w", encoding="utf-8") as fh:
        json.dump(boxes, fh, indent=2)
    ctx.tour.still(name)


def _node_box(node_id: str) -> str:
    return f'.react-flow__node[data-id="{node_id}"]'


def _frame_with_boxes(page, node_ids: list[str], box: tuple[int, int, int, int]) -> None:
    """Pan and zoom, at most to 1, so the shown nodes among *node_ids* and every
    collapsed scenario's box fill *box* (left, top, right, bottom, in page
    pixels). A box is not a React Flow node, so it is read from the page."""
    page.evaluate(
        """({ ids, box }) => {
            const rf = window.__curio_reactFlow;
            const vp = rf.getViewport();
            const pane = document.querySelector('.react-flow').getBoundingClientRect();
            const rects = rf.getNodes()
                .filter((n) => ids.includes(n.id) && !(n.style && n.style.display === 'none'))
                .map((n) => [n.position.x, n.position.y,
                             n.position.x + (n.width || 525), n.position.y + (n.height || 350)]);
            for (const el of document.querySelectorAll('[data-scenario-box]')) {
                const r = el.getBoundingClientRect();
                const x = (r.left - pane.left - vp.x) / vp.zoom;
                const y = (r.top - pane.top - vp.y) / vp.zoom;
                rects.push([x, y, x + r.width / vp.zoom, y + r.height / vp.zoom]);
            }
            const x0 = Math.min(...rects.map((r) => r[0])), y0 = Math.min(...rects.map((r) => r[1]));
            const x1 = Math.max(...rects.map((r) => r[2])), y1 = Math.max(...rects.map((r) => r[3]));
            const [left, top, right, bottom] = box;
            const zoom = Math.min((right - left) / (x1 - x0), (bottom - top) / (y1 - y0), 1);
            rf.setViewport({
                x: left - pane.left + ((right - left) - (x1 - x0) * zoom) / 2 - x0 * zoom,
                y: top - pane.top + ((bottom - top) - (y1 - y0) * zoom) / 2 - y0 * zoom,
                zoom,
            }, { duration: 600 });
        }""",
        {"ids": node_ids, "box": list(box)},
    )
    page.wait_for_timeout(1200)


def _drag_on_camera(ctx: Ctx, start, end, *, dragging: str | None = None) -> None:
    """A mouse drag from *start* to *end*, with the tour's cursor following
    it: ``page.mouse`` does not move the overlay's cursor. *dragging* is a
    selector that is attached once a drag and drop has begun, which the
    pointer first moves a little to start. Without it, the drag runs straight
    from *start*, as a brush does."""
    page, tour = ctx.page, ctx.tour
    tour.point_at(*start, hold=600)
    page.mouse.move(*start)
    page.mouse.down()
    x, y = start
    if dragging:
        for i in range(1, 7):
            x, y = start[0] - 40 * i / 6, start[1] + 10 * i / 6
            page.mouse.move(x, y)
            tour.point_at(x, y, hold=40)
        page.locator(dragging).wait_for(state="attached", timeout=5000)
    begin = (x, y)
    steps = 30
    for i in range(1, steps + 1):
        x = begin[0] + (end[0] - begin[0]) * i / steps
        y = begin[1] + (end[1] - begin[1]) * i / steps
        page.mouse.move(x, y)
        tour.point_at(x, y, hold=40)
    tour.beat(300)
    page.mouse.up()


def scene_scenarios(ctx: Ctx) -> None:
    """Example 06 run and saved, its scenarios in the Scenario Catalog drawer's
    In project tab, and one of them collapsed into a box. The save is what the
    Scenario Catalog shows and what a drop copies, so scenariocatalog and
    scenariodrop come after this one."""
    page, tour = ctx.page, ctx.tour
    project = _account_project(ctx, WHATIF_NAME)
    ctx.state["whatif"] = project
    _open_project(ctx, project, [WHATIF_DATA, *WHATIF_MAPS])
    tour.hush()
    _play_all(
        ctx, timeout_ms=600000,
        settle=[(m, "autk-grammar") for m in WHATIF_MAPS]
        + [(WHATIF_EDIT, "edit-features")]
        + WHATIF_COMPARES,
    )
    save_dataflow(page)
    page.set_viewport_size(STILL_SIZE)
    page.wait_for_timeout(1500)
    # Framed before the drawer opens over the canvas's right side.
    _fit_view(page, padding=0.06)

    tour.click(page.get_by_role("button", name="Scenario Catalog", exact=True))
    drawer = page.locator(f'{DRAWER_SCENARIOS}[aria-hidden="false"]')
    drawer.wait_for(state="visible", timeout=15000)
    tour.click(drawer.get_by_role("button", name=re.compile(r"^In project")))
    card = in_project_card(page, WHATIF_BASELINE)
    card.wait_for(state="visible", timeout=15000)
    # Pointing at a scenario's card marks its fixed context on the canvas.
    tour.focus(card, hold=600)
    box = card.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 24)
    tour.beat(1500)
    _still_with_boxes(ctx, "scenarios-in-project", {"drawer": f"{DRAWER_SCENARIOS} aside"})

    # Baseline, collapsed into one box that lists its context and outcomes. Its
    # box is drawn where its first node stood, clear of the other scenarios.
    page.keyboard.press("Escape")
    wait_for_drawer_closed(page, DRAWER_SCENARIOS)
    tour.click(page.get_by_test_id(f"scenario-collapse-{WHATIF_BASELINE}"))
    collapsed = _box(page, WHATIF_BASELINE)
    collapsed.wait_for(state="attached", timeout=10000)
    _frame_with_boxes(page, [WHATIF_POOL], (230, 140, 1870, 1160))
    collapsed.wait_for(state="visible", timeout=10000)
    page.wait_for_function(
        """(id) => {
            const rows = document.querySelectorAll(`[data-scenario-box="${id}"] [data-scenario-row]`);
            return rows.length > 0 && [...rows].every((row) => row.textContent.includes("Done"));
        }""",
        arg=WHATIF_BASELINE,
        timeout=15000,
    )
    tour.beat(1500)
    _still_with_boxes(ctx, "scenario-collapsed", {
        "box": f'[data-scenario-box="{WHATIF_BASELINE}"]', "pool": _node_box(WHATIF_POOL),
    })
    # Expanded again in place by a double-click, and saved as it shipped.
    collapsed.dblclick()
    node_locator(page, WHATIF_BASELINE_NODES[-1]).wait_for(state="visible", timeout=10000)
    save_dataflow(page)
    page.set_viewport_size(VIDEO_SIZE)
    page.wait_for_timeout(1000)


def scene_scenario_catalog(ctx: Ctx) -> None:
    """The Scenario Catalog page: every scenario of the account, one selected,
    and its details."""
    page, tour = ctx.page, ctx.tour
    project = ctx.state.get("whatif") or _account_project(ctx, WHATIF_NAME)
    page.goto(f"{ctx.frontend}/projects")
    page.wait_for_load_state("domcontentloaded")
    wait_for_projects_page(page, timeout=30000)
    tour.beat(800)
    tabs = page.get_by_role("navigation", name="Main sections")
    tour.click(tabs.get_by_role("link", name="Scenario Catalog", exact=True))
    card = page.locator(f'article[data-scenario-key="{project}/{WHATIF_BASELINE}"]')
    card.wait_for(state="visible", timeout=30000)
    tour.beat(2000)
    tour.still("scenario-catalog")

    tour.click(card.locator("h2"))
    page.get_by_role("button", name="Open source project").wait_for(state="visible", timeout=15000)
    tour.beat(2500)
    tour.still("scenario-catalog-selected")

    # Taller, so the details show all three lists.
    page.set_viewport_size(STILL_SIZE)
    tour.click(card.get_by_role("button", name="View details", exact=True))
    details = page.locator(f'[role="dialog"] [data-scenario-key="{project}/{WHATIF_BASELINE}"]')
    details.wait_for(state="visible", timeout=15000)
    expect(details).to_contain_text("Shared outcomes", timeout=15000)
    tour.beat(2500)
    _still_with_boxes(ctx, "scenario-details", {"dialog": '[role="dialog"]:has([data-scenario-key])'})
    page.keyboard.press("Escape")
    page.set_viewport_size(VIDEO_SIZE)
    tour.beat(800)


def scene_scenario_drop(ctx: Ctx) -> None:
    """Twice as tall, dragged from the canvas's Scenario Catalog drawer into a
    new, empty dataflow, where it arrives collapsed with its results."""
    page, tour = ctx.page, ctx.tour
    source = ctx.state.get("whatif") or _account_project(ctx, WHATIF_NAME)
    _open_project(ctx, _empty_project(ctx, "Shadow comparison"), [])
    tour.beat(1000)
    tour.click(page.get_by_role("button", name="Scenario Catalog", exact=True))
    drawer = page.locator(DRAWER_SCENARIOS)
    drawer.wait_for(state="visible", timeout=15000)
    card = drawer.locator(f'[data-scenario-key="{source}/{WHATIF_TWICE}"]')
    card.wait_for(state="visible", timeout=30000)
    card.scroll_into_view_if_needed()
    tour.beat(1800)
    tour.still("scenario-drawer")

    card_box = card.bounding_box()
    pane = page.locator(CANVAS_DROP_TARGET).bounding_box()
    _drag_on_camera(
        ctx,
        (card_box["x"] + card_box["width"] / 2, card_box["y"] + 20),
        (pane["x"] + 320, pane["y"] + 240),
        dragging=f'{DRAWER_SCENARIOS}[data-dragging="true"]',
    )
    _toast(page, f'Added "Twice as tall" from {WHATIF_NAME}.')
    tour.beat(2000)
    page.keyboard.press("Escape")
    wait_for_drawer_closed(page, DRAWER_SCENARIOS)
    box = page.locator("[data-scenario-box]").first
    box.wait_for(state="visible", timeout=15000)
    page.wait_for_function(
        """() => {
            const rows = document.querySelectorAll('[data-scenario-box] [data-scenario-row]');
            return rows.length > 0 && [...rows].every((row) => row.textContent.includes("Done"));
        }""",
        timeout=15000,
    )
    # The drop re-fits the view to the nodes that show, the Data Loading node
    # alone here, which leaves the box out of view; frame both.
    _frame_with_boxes(page, [n["id"] for n in canvas_nodes(page)], (230, 160, 1250, 760))
    tour.beat(2500)
    _still_with_boxes(ctx, "scenario-dropped", {"box": "[data-scenario-box]"})


def scene_shadows(ctx: Ctx) -> None:
    """Example 24 run end to end, each map as it opens, framed on the Loop."""
    page, tour = ctx.page, ctx.tour
    project = _account_project(ctx, SHADOW_NAME)
    _open_project(ctx, project, list(SHADOW_MAPS.values()))
    tour.hush()
    _play_all(
        ctx, timeout_ms=600000,
        settle=[(m, "autk-grammar") for m in SHADOW_MAPS.values()] + [(SHADOW_STATS, "raster-calculator")],
    )
    page.set_viewport_size(STILL_SIZE)
    page.wait_for_timeout(1500)
    for name, node_id in SHADOW_MAPS.items():
        _center_on(page, node_id, zoom=1.0)
        canvas = page.locator(f"#autk-grammar-map-{node_id}").bounding_box()
        assert canvas, f"the {name} map has no canvas"
        middle = (canvas["x"] + canvas["width"] / 2, canvas["y"] + canvas["height"] / 2)
        # Without a press, moving the pointer over a map does not pan it.
        page.mouse.move(*middle)
        tour.point_at(*middle, hold=200)
        page.mouse.move(20, STILL_SIZE["height"] - 20)
        tour.beat(1500)
        _still_with_boxes(ctx, f"shadows-{name}", {"node": _node_box(node_id)})
    _fit_view(page, padding=0.04)
    tour.beat(2000)
    _still_with_boxes(ctx, "shadows-overview", {
        name: _node_box(node_id) for name, node_id in {**SHADOW_MAPS, "stats": SHADOW_STATS}.items()
    })
    page.set_viewport_size(VIDEO_SIZE)
    page.wait_for_timeout(1000)


def scene_selection_tag(ctx: Ctx) -> None:
    """Example 17 run, a Python node added that reads the ZIP code picked on
    its first Autark map through a selection tag, a pick, and the node run."""
    page, tour = ctx.page, ctx.tour
    _open_project(ctx, _account_project(ctx, ZIPS_NAME), [ZIPS_LOADER, ZIPS_MAP])
    tour.hush()
    _play_all(ctx, timeout_ms=300000, settle=[(ZIPS_MAP, "autk-grammar"), (ZIPS_BARS, "vis-vega")])

    # The new node goes above and right of the map, where the canvas is empty,
    # and reads the loader's ZIP codes.
    at = _node_positions(page)[ZIPS_MAP]
    page.evaluate(
        "([x, y]) => window.__curio_reactFlow.setViewport({ x: 300 - x, y: 650 - y, zoom: 1 })",
        [at[0], at[1]],
    )
    page.wait_for_timeout(800)
    reader = drag_builtin_to_canvas(page, "#tile-python-computation", at=(300 + 645, 650 - 415))
    _fit_nodes(page, [ZIPS_LOADER, reader])
    dismiss_toasts(page)
    # The edge is drawn from the loader, below and left of the map, to the
    # reader above and right of it, straight across the map: a drag that
    # would pan the ZIP codes out of view.
    with _maps_ignore_the_pointer(page):
        connect_nodes(page, ZIPS_LOADER, reader)
    frame_node(page, reader, zoom=1.0)
    set_node_code(page, reader, PICKED_CODE)

    # A selection tag on the map, by ZIP code, dragged into the code.
    _open_tab(page, reader, "widgets")
    panel = _panel(page, reader)
    tour.click(panel.get_by_role("button", name="Add selection", exact=True))
    panel.get_by_label("Selection view").select_option(ZIPS_MAP)
    column = panel.get_by_label("Selection id column")
    column.wait_for(state="visible", timeout=15000)
    column.select_option("zip")
    tour.focus(panel.get_by_label("Selection tag name"), hold=400)
    panel.get_by_label("Selection tag name").fill("zips")
    tour.click(panel.get_by_role("button", name="Add selection tag"))
    panel.locator('[data-selection-row="zips"]').wait_for(state="visible", timeout=10000)
    _open_tab(page, reader, "code")
    # The tag is under Selections, which the header shows closed.
    tour.click(
        node_locator(page, reader).locator('[data-widget-strip] [data-strip-category="selections"]'),
        dispatch=True,
    )
    _drag_selection_tag_to_line_end(page, reader, "zips")
    page.wait_for_function(
        """(id) => {
            const el = document.querySelector(`.react-flow__node[data-id="${id}"] .monaco-editor`);
            const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
            const ed = editors.find((e) => el && el.contains(e.getDomNode()));
            return !!ed && ed.getValue().includes("[!! selection zips !!]");
        }""",
        arg=reader,
        timeout=10000,
    )

    # A ZIP code picked on the map with a double-click.
    page.set_viewport_size(STILL_SIZE)
    page.wait_for_timeout(1000)
    _frame_nodes(page, [ZIPS_MAP, reader], (230, 140, 1870, 1160), max_zoom=1.0)
    point = mark_point(page, f"#autk-grammar-map-{ZIPS_MAP}", at=(0.3, 0.7))
    assert point, "the map drew nothing to pick"
    tour.point_at(point["x"], point["y"], hold=500)
    page.mouse.dblclick(point["x"], point["y"])
    page.wait_for_function(
        """(id) => {
            const el = document.querySelector(`.react-flow__node[data-id="${id}"] [data-selection-state="zips"]`);
            return !!el && /^[0-9,]+ selected$/.test(el.textContent);
        }""",
        arg=reader,
        timeout=15000,
    )
    run_node_and_wait(page, reader, node_type=CODE_TYPE)
    page.mouse.move(20, STILL_SIZE["height"] - 20)
    tour.beat(1500)
    boxes = {"map": _node_box(ZIPS_MAP), "reader": _node_box(reader)}
    _still_with_boxes(ctx, "selection-tag", boxes)
    _open_tab(page, reader, "widgets")
    tour.beat(1200)
    _still_with_boxes(ctx, "selection-tag-widgets", boxes)
    page.set_viewport_size(VIDEO_SIZE)
    page.wait_for_timeout(1000)


def scene_node_from_function(ctx: Ctx) -> None:
    """The Node Catalog drawer's "New node from a Python function" dialog, for
    SCOUT Shadow's season_factor, its season given by a text widget."""
    page, tour = ctx.page, ctx.tour
    project = _empty_project(ctx, "Shadow functions")
    _open_project(ctx, project, [])
    # Tall enough for the whole dialog, down to its package fields.
    page.set_viewport_size(STILL_SIZE)
    with page.expect_response(
        lambda r: f"/api/packages/projects/{project}" in r.url and r.request.method == "GET",
        timeout=30000,
    ):
        tour.click(page.get_by_role("button", name="Node Catalog", exact=True))
    drawer = page.get_by_role("dialog").filter(has=page.get_by_role("heading", name="Node Catalog", exact=True))
    expect(drawer).to_be_visible(timeout=10000)
    tour.beat(800)
    tour.click(drawer.get_by_role("button", name="New node from a Python function"))
    dialog = page.locator("[data-node-from-function]")
    expect(dialog).to_be_visible(timeout=10000)
    choice = dialog.locator("#node-from-function-choice")
    expect(choice.locator(f'option[value="{FUNCTION_CHOICE}"]')).to_have_count(1, timeout=30000)
    tour.focus(choice, hold=500)
    choice.select_option(FUNCTION_CHOICE)
    row = dialog.locator('[data-function-parameter="season"]')
    use = row.get_by_label("What season is given")
    tour.focus(use, hold=500)
    use.select_option("widget")
    tour.click(row.get_by_role("button", name="Edit widget"))
    form = row.locator("[data-widget-form]")
    form.get_by_label("Widget default").fill("winter")
    tour.click(form.get_by_role("button", name="Save widget"))
    expect(row).to_contain_text("Text, starting at winter")
    tour.focus(dialog.locator("#node-from-function-new-package-name"), hold=400)
    dialog.locator("#node-from-function-new-package-name").fill("Shadow functions")
    dialog.locator("[data-node-from-function-body]").evaluate("(el) => el.scrollTo(0, 0)")
    page.mouse.move(20, STILL_SIZE["height"] - 20)
    tour.beat(1500)
    _still_with_boxes(ctx, "node-from-function", {"dialog": "[data-node-from-function]"})
    tour.click(dialog.get_by_role("button", name="Cancel"))
    # The drawer too: its scrim covers the top bar, so left open it takes the
    # next scene's first click there (quickstart's File menu) and only closes.
    drawer.locator("header").get_by_role(
        "button", name="Close Node Catalog drawer"
    ).click()
    expect(page.locator(DRAWER_NODES)).to_have_count(0, timeout=8000)
    page.set_viewport_size(VIDEO_SIZE)


def scene_catalog_pages(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    tour.chapter(
        "15", "Catalogs as pages",
        "The same catalogs, browsable outside any single dataflow.",
    )
    page.goto(f"{ctx.frontend}/catalog/nodes")
    page.wait_for_load_state("domcontentloaded")
    tour.beat(2600)
    tour.say(
        "Every package on this deployment",
        "Descriptions, licenses, READMEs, permissions and versions.",
        hold=2800,
    )
    tour.scroll(700, steps=7)
    tour.hush()
    page.goto(f"{ctx.frontend}/catalog/data")
    page.wait_for_load_state("domcontentloaded")
    tour.beat(2200)
    tour.say(
        "And every dataset",
        "Publish your own so the whole deployment can build on it.",
        hold=2800,
    )
    tour.scroll(700, steps=7)
    tour.hush()

    # Every catalog agent is in all the account's projects from the start, so
    # the first one no other agent requires is taken out of all of them,
    # through the API, before the page shows it: its details then offer Add to
    # all projects.
    token = _session_token(page)
    entries = api_json(f"{ctx.backend}/api/agents/catalog", token)["items"]
    required = {row["coord"] for entry in entries for row in entry.get("requiresAgents") or []}
    coord = next(entry["dirName"] for entry in entries if entry["dirName"] not in required)
    take_agents_out(ctx.backend, token, [coord])

    page.goto(f"{ctx.frontend}/catalog/agents")
    page.wait_for_load_state("domcontentloaded")
    expect(
        page.get_by_role("heading", name="Agent Catalog")
    ).to_be_visible(timeout=30000)
    tour.beat(1800)
    tour.say(
        "And every agent",
        "Filter by status or category, read the full detail, keep one for later.",
        hold=3000,
    )
    for name in ("In my account", "Published", "All agents"):
        button = page.get_by_role("button", name=name, exact=True)
        if button.count():
            tour.click(button.first, hold=900)
    tour.hush()

    card = page.locator(f'article[data-agent-coord="{coord}"]')
    expect(card).to_have_count(1, timeout=20000)
    tour.click(card, hold=1200)
    # The details beside the grid are the selected agent's alone, so they hold
    # the page's one Add to all projects.
    add = page.get_by_role("button", name="Add to all projects", exact=True)
    expect(add).to_be_visible(timeout=15000)
    tour.focus(add, hold=1600)
    tour.say(
        "Account-level, on purpose",
        "This page cannot add to a dataflow: adding is relative to one, and it has none.",
        hold=3200,
    )
    tour.hush()


_SET_GRAMMAR_JS = r"""({ nodeId, text }) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    const pane = nodeEl && nodeEl.querySelector(".tab-pane.active");
    const editorEl = pane && pane.querySelector(".monaco-editor");
    if (!editorEl) return "no editor in the active tab";
    const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
    const match = editors.find((e) => editorEl.contains(e.getDomNode()));
    if (!match) return "no monaco instance owns the grammar editor";
    match.setValue(text);
    return match.getValue() === text ? "ok" : "not set";
}"""


def _set_node_grammar(ctx: Ctx, node_id: str, text: str) -> None:
    """Open a grammar node's Grammar tab on camera and replace its specification.

    ``utils.set_node_code`` does the same for the Code tab: Monaco's ``setValue``
    fires the change handler a keystroke would, while typing JSON into the editor
    comes back re-indented and with doubled brackets.
    """
    page, tour = ctx.page, ctx.tour
    tab = node_locator(page, node_id).locator('.nav-link[data-rr-ui-event-key="grammar"]').first
    tab.wait_for(state="visible", timeout=15000)
    if "active" not in (tab.get_attribute("class") or ""):
        tour.click(tab, hold=500)
    node_locator(page, node_id).locator(".tab-pane.active .monaco-editor").first.wait_for(
        state="visible", timeout=15000,
    )
    result = page.evaluate(_SET_GRAMMAR_JS, {"nodeId": node_id, "text": text})
    assert result == "ok", f"could not set the grammar of node {node_id}: {result}"


def _rename_dataflow(ctx: Ctx, name: str) -> None:
    """Click the canvas title and type a new name, as the rename walkthrough does."""
    page, tour = ctx.page, ctx.tour
    title = page.locator("h1").first
    title.wait_for(state="visible", timeout=30000)
    tour.click(title, hold=400)
    box = page.locator("input[type='text']").last
    box.wait_for(state="visible", timeout=10000)
    box.fill("")
    box.press_sequentially(name, delay=55 / tour.pace)
    box.press("Enter")
    tour.beat(700)


def scene_quickstart(ctx: Ctx) -> None:
    """docs/QUICK-START.md: a Data Loading node, a Vega-Lite node, a bar chart."""
    page, tour = ctx.page, ctx.tour
    _new_dataflow_from_menu(ctx)
    tour.beat(900)
    _rename_dataflow(ctx, "My first dataflow")
    tour.still("quickstart-blank-canvas")
    tour.say(
        "Start from a blank canvas",
        "Click Built-in on the left rail and drag a node out.",
        hold=2400,
    )
    _reset_zoom(page)
    open_tools_palette(page, "builtin")
    loader_tile = page.locator(LOADING_TILE)
    # Into view first, in case the palette's tile area scrolls.
    loader_tile.scroll_into_view_if_needed()
    tour.focus(loader_tile, hold=600)
    loader_id = drag_to_canvas(page, loader_tile, at=POS_LOADER)
    # Closed again, so its panel covers none of the canvas the scene works on.
    close_tools_palette(page, "builtin")
    tour.beat(900)
    tour.say("Write a few lines of pandas", "Whatever the code returns flows to the next node.", hold=2200)
    set_node_code(page, loader_id, QUICKSTART_CODE)
    tour.beat(900)
    tour.focus(node_locator(page, loader_id).locator("svg.fa-circle-play"), hold=500)
    run_node_and_wait(page, loader_id, node_type=LOADER_TYPE)
    tour.beat(1200)
    tour.still("quickstart-data-loading")
    tour.hush()

    tour.say(
        "Add a Vega-Lite node and connect it",
        "Then give it a specification in its Grammar tab.",
        hold=2400,
    )
    _reset_zoom(page)
    open_tools_palette(page, "builtin")
    vega_tile = page.locator(VEGA_TILE)
    vega_tile.scroll_into_view_if_needed()
    tour.focus(vega_tile, hold=600)
    vega_id = drag_to_canvas(page, vega_tile, at=POS_TRANSFORM)
    close_tools_palette(page, "builtin")
    tour.beat(900)
    _fit_view(page)
    connect_nodes(page, loader_id, vega_id)
    tour.beat(900)
    _set_node_grammar(ctx, vega_id, QUICKSTART_SPEC)
    tour.beat(1200)
    tour.focus(node_locator(page, vega_id).locator("svg.fa-circle-play"), hold=500)
    # Not run_node_and_wait: that reads the node's text output, and a chart has none.
    play_node(page, vega_id)
    wait_for_node_done(page, vega_id, node_type="vis-vega", timeout_ms=120000)
    tour.beat(1800)
    _fit_view(page, padding=0.12)
    tour.beat(900)
    tour.still("quickstart-bar-chart")
    tour.hush()


def scene_collaboration(ctx: Ctx) -> None:
    """Two people in one dataflow, seen from the owner's screen.

    The second person drives a context of their own that is not recorded: the
    video shows what the owner sees when someone joins, adds a node and types
    in a node's code.
    """
    page, tour = ctx.page, ctx.tour
    if "/dataflow/" in page.url:
        _new_dataflow_from_menu(ctx)
    else:
        page.goto(f"{ctx.frontend}/dataflow/new")
        page.wait_for_load_state("domcontentloaded")
        page.locator("#tools-menu").wait_for(state="visible", timeout=45000)
    tour.beat(900)
    _rename_dataflow(ctx, "Shared dataflow")
    _reset_zoom(page)
    loader_id = drag_builtin_to_canvas(page, LOADING_TILE, at=POS_LOADER)
    set_node_code(page, loader_id, QUICKSTART_CODE)
    tour.beat(700)
    with page.expect_response(
        lambda r: "/api/projects" in r.url and r.request.method in ("POST", "PUT") and r.ok,
        timeout=40000,
    ):
        tour.click(page.locator("[data-curio-save-state]").first, force=True)
    page.wait_for_url(re.compile(r".*/dataflow/[0-9a-f-]{36}"), timeout=30000)
    project_id = re.search(r"/dataflow/([0-9a-f-]{36})", page.url).group(1)
    # Ben's chip, in the dock at the top of the canvas, once he is here.
    ben = page.locator('[role="group"][aria-label="People here"] button[aria-label^="Ben Planner"]')

    other = page.context.browser.new_context(viewport=VIDEO_SIZE)
    try:
        page2 = other.new_page()
        page2.emulate_media(reduced_motion="reduce")
        stub_db_login(
            page2, frontend_url=ctx.frontend, backend_url=ctx.backend,
            username="ben_planner", name="Ben Planner", password=USER_PASSWORD,
        )
        page2.goto(f"{ctx.frontend}/dataflow/{project_id}")
        page2.wait_for_selector(".react-flow__node", timeout=45000)
        ben.wait_for(state="visible", timeout=30000)
        tour.say(
            "Someone else opens the same dataflow",
            "Their chip joins the row at the top of the canvas.",
            hold=2400,
        )
        tour.focus(ben, hold=1400)
        tour.still("collaboration-users")

        # Ben adds a node, and it appears on this canvas.
        _reset_zoom(page2)
        drag_builtin_to_canvas(page2, VEGA_TILE, at=POS_TRANSFORM)
        page.wait_for_function(
            "() => document.querySelectorAll('.react-flow__node').length >= 2", timeout=30000,
        )
        tour.beat(1500)
        _fit_view(page)
        tour.beat(900)

        # Ben edits the loader's code: this canvas shows his lock, and each
        # keystroke as he types it, with his cursor in his color.
        node_locator(page2, loader_id).locator(".view-lines").first.click()
        page2.keyboard.press("ControlOrMeta+End")
        page2.keyboard.press("Enter")
        page2.keyboard.type("# checked by Ben", delay=40)
        page.wait_for_function(
            """() => (window.monaco ? window.monaco.editor.getModels() : [])
                .some((model) => model.getValue().includes('# checked by Ben'))""",
            timeout=30000,
        )
        node_locator(page, loader_id).locator(".yRemoteSelectionHead").first.wait_for(
            state="attached", timeout=30000)
        tour.beat(1800)
        tour.still("collaboration-lock")
        tour.focus(node_locator(page, loader_id).locator(".view-lines").first, hold=1400)
        tour.still("collaboration-typing", cursor=True)
    finally:
        other.close()
    tour.hush()


def _example_node_count(path: str) -> int:
    with open(path, encoding="utf-8") as handle:
        return len(json.load(handle)["dataflow"]["nodes"])


def scene_saveload(ctx: Ctx) -> None:
    """File > Save dataflow as downloads the dataflow; File > Load dataflow opens one."""
    page, tour = ctx.page, ctx.tour
    tour.say(
        "Keep a dataflow as a file",
        "Save dataflow as downloads it as JSON, to archive or to send to someone.",
        hold=2600,
    )
    tour.click(_menu(page, "File"), force=True)
    save_as = page.get_by_role("button", name="Save dataflow as", exact=True)
    save_as.wait_for(state="visible", timeout=10000)
    tour.focus(save_as, hold=900)
    tour.still("saveload-file-menu", cursor=True)
    with page.expect_download(timeout=20000) as download:
        tour.click(save_as)
    _log(f"[tour] saved {download.value.suggested_filename}")
    tour.hush()

    tour.say(
        "Open one back",
        "Load dataflow reads a saved file, such as one of the published examples.",
        hold=2600,
    )
    _new_dataflow_from_menu(ctx)
    _load_example(ctx, EXAMPLE_SAVELOAD, expected_nodes=_example_node_count(EXAMPLE_SAVELOAD))
    tour.beat(1200)
    tour.still("saveload-loaded")
    tour.hush()


def scene_jupyter(ctx: Ctx) -> None:
    """Import a notebook as a new dataflow, open it, and export it back as a notebook."""
    page, tour = ctx.page, ctx.tour
    if "/projects" not in page.url:
        page.goto(f"{ctx.frontend}/projects")
        page.wait_for_load_state("domcontentloaded")
        wait_for_projects_page(page, timeout=30000)
    tour.say(
        "Bring a notebook with you",
        "Import Jupyter notebook turns its code cells into the nodes of a new dataflow.",
        hold=2600,
    )
    button = page.get_by_role("button", name="Import Jupyter notebook")
    tour.focus(button, hold=700)
    with page.expect_file_chooser() as chooser:
        button.click()
    chooser.value.set_files(NOTEBOOK)
    name = os.path.splitext(os.path.basename(NOTEBOOK))[0]
    card = page.locator("[data-project-id]").filter(has_text=name).first
    card.wait_for(state="visible", timeout=30000)
    tour.click(card, hold=900)
    tour.still("jupyter-imported")
    tour.click(page.get_by_role("button", name="Open dataflow", exact=True))
    page.wait_for_url("**/dataflow/**", timeout=30000)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    tour.beat(1200)
    _fit_view(page)
    tour.still("jupyter-dataflow")
    tour.hush()

    tour.say(
        "And back out",
        "Export as notebook writes any dataflow as an .ipynb, one cell per node.",
        hold=2600,
    )
    tour.click(_menu(page, "File"), force=True)
    export = page.get_by_role("button", name="Export as notebook", exact=True)
    export.wait_for(state="visible", timeout=10000)
    tour.focus(export, hold=900)
    with page.expect_download(timeout=20000) as download:
        tour.click(export)
    _log(f"[tour] exported {download.value.suggested_filename}")
    tour.hush()
    # The next scene (apisettings) opens its panel from the projects page.
    page.goto(f"{ctx.frontend}/projects")
    page.wait_for_load_state("domcontentloaded")
    wait_for_projects_page(page, timeout=30000)


def scene_data_discovery(ctx: Ctx) -> None:
    """The Discovery Catalog page and one portal's details. No search, so no portal is contacted."""
    page, tour = ctx.page, ctx.tour
    page.goto(f"{ctx.frontend}/catalog/discovery")
    page.wait_for_load_state("domcontentloaded")
    expect(page.get_by_role("heading", name="Discovery Catalog")).to_be_visible(timeout=30000)
    tour.beat(1800)
    tour.say(
        "Open data portals, reachable from Curio",
        "Each card is a portal this deployment can search and download from.",
        hold=2800,
    )
    tour.still("discovery-catalog")
    tour.focus(page.get_by_label("Search every portal"), hold=1200)
    card = page.locator("article[data-discovery-source]").first
    details = card.get_by_role("button", name="View details", exact=True)
    if details.count():
        tour.click(details, hold=1600)
        tour.still("discovery-source")
        page.keyboard.press("Escape")
        tour.beat(600)
    tour.hush()


def scene_monitor(ctx: Ctx) -> None:
    """The /monitor page: every instance's own health, on a public page."""
    page, tour = ctx.page, ctx.tour
    page.goto(f"{ctx.frontend}/monitor")
    page.wait_for_load_state("domcontentloaded")
    page.locator("#mon-deployment").wait_for(state="visible", timeout=30000)
    # The charts fill from the first samples.
    tour.beat(3000)
    tour.say(
        "Every instance reports its own health",
        "Deployment, hardware, execution, accounts, storage and errors, on one page.",
        hold=2800,
    )
    tour.still("monitor")
    tour.scroll(700, steps=7)
    tour.beat(800)
    tour.hush()


def scene_outro(ctx: Ctx) -> None:
    page, tour = ctx.page, ctx.tour
    page.goto(f"{ctx.frontend}/projects")
    page.wait_for_load_state("domcontentloaded")
    wait_for_projects_page(page, timeout=20000)
    tour.beat(1800)
    tour.say(
        "Reproducible and shareable",
        "Dataflows fork, export as .curio.zip or a notebook, and share by URL.",
        hold=3000,
    )
    tour.hush()
    tour.chapter(
        "curio.urbantk.org",
        "Curio",
        "Docs, examples and hosted instances at curio.urbantk.org.",
        hold=4200,
    )
    page.evaluate("() => window.__curioTour && window.__curioTour.clearAll()")
    tour.beat(800)


#: Ordered scene registry. Ids are what ``CURIO_TOUR_SCENES`` selects.
SCENES: list[tuple[str, Callable[[Ctx], None]]] = [
    ("intro", scene_intro),
    ("signup", scene_signup),
    ("projects", scene_projects),
    ("jupyter", scene_jupyter),
    ("apisettings", scene_api_settings),
    ("canvas", scene_canvas),
    ("datacatalog", scene_data_catalog),
    ("build", scene_build),
    ("lineage", scene_lineage),
    ("nodecatalog", scene_node_catalog),
    ("libraries", scene_libraries),
    ("agentcatalog", scene_agent_catalog),
    ("agentattach", scene_agent_attach),
    ("agentrun", scene_agent_run),
    # Before linkedviews, which opens a new dataflow: the lineage and agent
    # scenes still use the one build made.
    ("saveload", scene_saveload),
    ("linkedviews", scene_linked_views),
    ("dashboard", scene_dashboard),
    ("provenance", scene_provenance),
    ("interaction", scene_interaction),
    ("autark", scene_autark),
    # Only when CURIO_TOUR_SCENES names them (NAMED_ONLY).
    ("heat", scene_heat),
    ("catalogs", scene_catalogs),
    ("shadows", scene_shadows),
    # In this order: scenarios runs and saves example 06, which the other two
    # show and drag.
    ("scenarios", scene_scenarios),
    ("scenariocatalog", scene_scenario_catalog),
    ("scenariodrop", scene_scenario_drop),
    ("selectiontag", scene_selection_tag),
    ("nodefromfunction", scene_node_from_function),
    # Late, because it opens a dataflow of its own and the scenes before it
    # build on the one they share.
    ("quickstart", scene_quickstart),
    ("catalogpages", scene_catalog_pages),
    ("discovery", scene_data_discovery),
    ("monitor", scene_monitor),
    ("collaboration", scene_collaboration),
    ("outro", scene_outro),
]


#: Scenes that assume a dataflow canvas is already open. Used only to decide
#: where a partial re-record has to start from. ``apisettings`` is deliberately
#: absent: it runs on /projects, where the header that opens the panel lives.
CANVAS_SCENES = {
    "datacatalog", "build", "saveload", "lineage", "nodecatalog", "libraries",
    "agentcatalog", "agentattach", "agentrun",
    "linkedviews", "dashboard", "provenance", "interaction", "autark", "heat", "catalogs",
    "quickstart",
    "collaboration",
}


#: Scenes the full tour leaves out, recorded only when CURIO_TOUR_SCENES names
#: them: each takes stills for the guide. heat and catalogs take theirs at a
#: larger viewport than the video's, which would show as a jump in the full
#: tour, and the rest need the examples (pytest --with-examples).
NAMED_ONLY = {
    "heat", "catalogs", "shadows", "scenarios", "scenariocatalog", "scenariodrop",
    "selectiontag", "nodefromfunction",
}


#: Scenes that start from another scene's work, each mapped to that scene,
#: which CURIO_TOUR_SCENES then records too. build drags the dataset that
#: datacatalog adds, and the datasets palette lists only the open dataflow's.
NEEDS = {"build": "datacatalog"}


def _selected_scenes() -> list[tuple[str, Callable[[Ctx], None]]]:
    wanted = os.environ.get("CURIO_TOUR_SCENES")
    if not wanted:
        return [(name, fn) for name, fn in SCENES if name not in NAMED_ONLY]
    names = [n.strip() for n in wanted.split(",") if n.strip()]
    known = {name for name, _ in SCENES}
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(
            f"unknown scene(s) {unknown}; valid ids: {[n for n, _ in SCENES]}"
        )
    names += [NEEDS[n] for n in names if n in NEEDS]
    return [(name, fn) for name, fn in SCENES if name in names]


def _warm_up(browser, frontend: str) -> None:
    """Pay webpack-dev-server's first-compile cost off camera.

    The very first request to the frontend can spend fifteen seconds serving a
    blank document while the bundle compiles. In a recording that is fifteen
    seconds of white, so it happens in a throwaway context before the one that
    is being recorded exists.
    """
    context = browser.new_context(viewport=VIDEO_SIZE)
    page = context.new_page()
    try:
        page.goto(f"{frontend}/auth/signin", timeout=120000)
        page.wait_for_load_state("domcontentloaded")
        with suppress(Exception):
            page.get_by_text("Sign in", exact=False).first.wait_for(timeout=60000)
    finally:
        context.close()


def test_record_feature_tour(frontend_server: str, current_server: str, browser):
    """Drive the whole feature set once, recording it as a single take."""
    scenes = _selected_scenes()
    raw_dir = os.path.join(out_dir(), "raw")
    os.makedirs(raw_dir, exist_ok=True)
    # Playwright names its recordings page@<hash>.webm and the finalizer deletes
    # the one it saved, but a killed run leaves its own behind. Clear only that
    # pattern, in a directory this test owns.
    for stale in os.listdir(raw_dir):
        if stale.startswith("page@") and stale.endswith(".webm"):
            with suppress(OSError):
                os.remove(os.path.join(raw_dir, stale))

    _warm_up(browser, frontend_server)

    context = browser.new_context(
        viewport=VIDEO_SIZE,
        record_video_dir=raw_dir,
        record_video_size=VIDEO_SIZE,
    )
    page = context.new_page()
    # The drawers slide with translate3d and the providers read
    # prefers-reduced-motion through useSyncExternalStore, so a panel is only
    # reachable once the transition is collapsed. The tour's own pacing supplies
    # the sense of movement instead.
    page.emulate_media(reduced_motion="reduce")
    # Unsaved-changes guards would otherwise block File > New dataflow with a
    # native confirm no one can answer.
    page.on("dialog", lambda d: d.accept())

    tour = Tour(page, pace=speed())
    ctx = Ctx(page=page, tour=tour, frontend=frontend_server, backend=current_server)

    # Recording a subset (CURIO_TOUR_SCENES) still has to start from a signed-in
    # browser, and re-running the signup form would collide with the account the
    # full tour creates. The DB stub gets there without spending screen time on
    # it, and is skipped when the signup scene is going to do it for real.
    selected = {name for name, _ in scenes}
    if not selected & {"intro", "signup"}:
        session = stub_db_login(
            page,
            frontend_url=frontend_server,
            backend_url=current_server,
            username=USER_LOGIN,
            name=USER_NAME,
            password=USER_PASSWORD,
            project_name="Feature Tour",
            # Without a spec the canvas is titled with the harness default,
            # "StubbedWorkflow", which then sits in every frame of the video.
            project_spec={
                "name": "Feature Tour",
                "dataflow": {
                    "name": "Feature Tour", "nodes": [], "edges": [], "task": "",
                    "timestamp": 0, "provenance_id": "Feature Tour",
                },
            },
        )
        # Land where the first selected scene expects to be: the canvas scenes
        # assume a dataflow is already open, and dropping them on /projects
        # fails 30 seconds later on a menu that page does not have.
        if selected & CANVAS_SCENES and "canvas" not in selected:
            page.goto(f"{frontend_server}/dataflow/{session['project']['id']}")
            page.wait_for_load_state("domcontentloaded")
            page.locator("#tools-menu").wait_for(state="visible", timeout=45000)
        else:
            page.goto(f"{frontend_server}/projects")
            page.wait_for_load_state("domcontentloaded")
            wait_for_projects_page(page, timeout=30000)

    failures: list[tuple[str, str]] = []
    for name, scene in scenes:
        _log(f"[tour] scene: {name}")
        tour.mark(name, "start")
        try:
            scene(ctx)
            tour.mark(name, "end")
        except Exception:  # noqa: BLE001 - one bad scene must not lose the take
            tour.mark(name, "failed")
            failures.append((name, traceback.format_exc()))
            _log(f"[tour] scene {name} FAILED:\n{traceback.format_exc()}")
            # A still of the moment it broke localises the failure much faster
            # than the locator message on its own.
            with suppress(Exception):
                page.screenshot(path=os.path.join(out_dir(), f"failed-{name}.png"))
            with suppress(Exception):
                tour.hush()
                page.keyboard.press("Escape")

    page.close()
    context.close()
    written = finalize_video(page, stem="curio-feature-tour")
    # Where each scene starts and ends in the video, to cut one clip per scene.
    marks = os.path.join(out_dir(), "curio-feature-tour.marks.json")
    tour.write_marks(marks)
    for kind, path in {**written, "marks": marks}.items():
        _log(f"[tour] wrote {kind}: {path}")

    assert written, "no video was recorded"
    if failures:
        summary = "\n\n".join(f"--- {name} ---\n{tb}" for name, tb in failures)
        pytest.fail(
            f"{len(failures)} of {len(scenes)} scenes failed; the recording at "
            f"{written.get('mp4') or written.get('webm')} is missing them.\n\n"
            f"{summary}"
        )

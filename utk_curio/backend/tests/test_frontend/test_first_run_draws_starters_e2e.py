"""Playwright E2E: a run draws a chart and an Autark map that nobody has written.

A chart or a map whose editor is empty shows a starter, which the tab chooses
from its input (``hook/useStarterSpec``).

1. **Run All right after a chart and a map are dropped and wired.** Nothing has
   run, so the cells and the run reach each node together, before its starter is
   chosen: the page holds the read each starter is chosen from until the run has
   reached both. The run waits for the starter and draws it
   (``components/editing/NodeEditor``): each node ends done, and each is still
   saved with no document.
2. **A Play of a node below a map.** The map only hands its cells on, so the
   server runs the node below it, and the tab then draws the map, which was
   never drawn (``providers/flow/serverRunSteps``). The node below runs once,
   and its result stays in use.

Both draw a map, which needs WebGPU: without an adapter they fail.

The same cases, without a browser:
``universalNodeRunWhileItsStarterIsChosen.test.tsx`` and ``serverRun.test.tsx``.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_first_run_draws_starters_e2e.py -v
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_restored_input_draws_e2e import GRID_CODE, _is_saved_with_no_document, _open
from .test_solve_over_starter_e2e import CHART_AT, LOADER_AT, MAP_AT, ZOOM, _shows_starter
from .utils import (
    api_json,
    assert_autark_map_drawn,
    assert_vega_canvas_rendered,
    connect_nodes,
    drag_builtin_to_canvas,
    frame_nodes,
    node_locator,
    read_node_error_text,
    read_node_output_text,
    require_webgpu,
    run_all_and_wait,
    run_node_and_wait,
    set_canvas_zoom,
    settled_viewport,
    wait_for_changes_kept,
    wait_for_dataflow_open,
    wait_for_node_settled,
    wait_for_run_guard_released,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

LOADER, MAP, PYTHON = (f"curio.builtin/{name}" for name in ("data-loading", "autk-grammar", "python-computation"))

COUNT_CODE = "print(f'<<cells {len(input_0)}>>')\nreturn len(input_0)\n"

#: The mark a node's header shows once it ran, which a node out of date has not.
EXECUTED = '[data-curio-node-icon] [data-tooltip="Executed"]'

#: Before the app's own scripts: every preview of an output is held in the page
#: until the run has reached both nodes the loader feeds (their ``triggerExec``
#: goes up), and half a second more, but no longer than HOLD_MS. A server that
#: answers a preview quickly has the starters chosen before the run comes. Held
#: here, not with ``page.route``, which this thread could not answer while it
#: waits for the run.
HOLD_MS = 60000
_RUN_COMES_FIRST_JS = r"""(loader, holdMs) => {
    if (window.top !== window) return;
    const realFetch = window.fetch.bind(window);
    const state = window.__curioTestRunComesFirst = { heldReads: 0, timedOut: false };
    const pause = (ms) => new Promise((next) => setTimeout(next, ms));
    const reachedBoth = () => {
        const flow = window.__curio_reactFlow;
        const nodes = flow ? flow.getNodes() : [];
        return nodes.filter(({ id, data }) => id !== loader && data && data.triggerExec > 0).length >= 2;
    };
    window.fetch = async (input, init) => {
        const url = typeof input === 'string' ? input : String((input && input.url) || input || '');
        if (/\/get-preview\?/.test(url)) {
            state.heldReads += 1;
            const until = Date.now() + holdMs;
            while (!reachedBoth() && Date.now() < until) await pause(50);
            if (!reachedBoth()) state.timedOut = true;
            await pause(500);
        }
        return realFetch(input, init);
    };
}"""


def _spec(name: str, *chain: tuple[str, str, str], at: tuple[float, float] = (0, 0)) -> dict:
    """The nodes of *chain*, each an id, a type and its content, one feeding the next."""
    nodes = [
        {"id": node_id, "type": node_type, "x": at[0] + 700 * i, "y": at[1], "content": content,
         "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []}}
        for i, (node_id, node_type, content) in enumerate(chain)
    ]
    edges = [
        {"id": f"e-{above['id']}-{below['id']}", "source": above["id"], "target": below["id"],
         "sourceHandle": "out", "targetHandle": "in"}
        for above, below in zip(nodes, nodes[1:])
    ]
    return {"dataflow": {"name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
                         "nodes": nodes, "edges": edges}}


def _is_done(page, node_id: str, what: str) -> None:
    status = wait_for_node_settled(page, node_id, timeout_ms=60000)
    detail = read_node_error_text(node_locator(page, node_id)) if status == "error" else ""
    assert status == "done", f"{what} ended {status}: {detail}"


def test_run_all_draws_a_chart_and_a_map_just_dropped_and_wired(
    app_frontend: "FrontendPage", current_server: str, page,
):
    cells = "first-run-cells"
    page.add_init_script(f"({_RUN_COMES_FIRST_JS})({json.dumps(cells)}, {HOLD_MS});")
    session = _open(page, app_frontend, current_server, username="first_run_dropped",
                    spec=_spec("First run", (cells, LOADER, GRID_CODE), at=(LOADER_AT[0] / ZOOM, LOADER_AT[1] / ZOOM)))
    require_webgpu(page)
    # The canvas fits the dataflow it opens; the view is set after that.
    wait_for_dataflow_open(page)
    settled_viewport(page)

    set_canvas_zoom(page, ZOOM)
    chart = drag_builtin_to_canvas(page, "#tile-vis-vega", at=CHART_AT)
    set_canvas_zoom(page, ZOOM)
    mapped = drag_builtin_to_canvas(page, "#tile-autk-grammar", at=MAP_AT)
    set_canvas_zoom(page, ZOOM)
    connect_nodes(page, cells, chart)
    connect_nodes(page, cells, mapped)

    run_all_and_wait(page, timeout_ms=240000)

    held = page.evaluate("() => window.__curioTestRunComesFirst")
    assert held["heldReads"] >= 2 and not held["timedOut"], f"a starter was chosen before the run came: {held}"
    _is_done(page, chart, "the chart")
    _is_done(page, mapped, "the map")
    frame_nodes(page, [chart])
    assert_vega_canvas_rendered(page, chart, timeout=60000)
    frame_nodes(page, [mapped])
    assert_autark_map_drawn(page, mapped, timeout=60000, attach_as="after the first Run All")
    wait_for_changes_kept(page)
    for node_id in (chart, mapped):
        _is_saved_with_no_document(current_server, session, node_id, "once the run drew it")


def test_a_play_below_a_map_nobody_has_written_draws_the_map_and_runs_the_node_once(
    app_frontend: "FrontendPage", current_server: str, page,
):
    cells, mapped, count = "below-cells", "below-map", "below-count"
    session = _open(page, app_frontend, current_server, username="first_run_below",
                    spec=_spec("Below a map", (cells, LOADER, GRID_CODE), (mapped, MAP, ""), (count, PYTHON, COUNT_CODE)))
    require_webgpu(page)

    # The map shows the document Curio starts it with, and waits for a run.
    run_node_and_wait(page, cells, node_type="DATA_LOADING", timeout_ms=120000)
    _shows_starter(page, mapped, "layerRefs")
    expect(node_locator(page, mapped).locator("[data-curio-node-status]").first).to_have_attribute(
        "data-curio-node-status", "idle")

    run_node_and_wait(page, count, node_type="PYTHON", timeout_ms=120000)
    wait_for_run_guard_released(page, timeout_ms=60000)

    _is_done(page, mapped, "the map above the played node")
    frame_nodes(page, [mapped])
    assert_autark_map_drawn(page, mapped, timeout=60000, attach_as="after a Play below it")

    # One run for each Play, and what the map handed on once drawn asks for no other.
    runs = api_json(f"{current_server}/api/projects/{session['project']['id']}/runs?limit=50", session["token"])["runs"]
    assert [run["targetNodeId"] for run in runs] == [count, cells], runs
    assert "<<cells 100>>" in read_node_output_text(page, count)
    expect(node_locator(page, count).locator(EXECUTED)).to_have_count(1)

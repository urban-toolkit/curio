"""Playwright E2E: runs gathered by a Simple View reach Ensembles' two nodes whole, whoever runs them.

Two Python nodes make a run of a simulation each: a raster of its rain, and a
row that names the run. A Simple View gathers them, so an edge adds a run, with
no code. An Ensemble Map and an Ensemble Over Time, with the code their package
ships, take what it hands on as a list of two runs, and a table shows what both
gave: the rain in one cell, and over how many runs.

The list has to arrive so in each way a node runs, since each hands the inputs
on by a path of its own:

- the owner's Run All, and Run this node;
- an automatic run, after a widget of the Ensemble Map changes, and after one of
  a run's node, above the Simple View;
- a dashboard visitor's run, after the same two changes.

What the nodes compute is ``test_packages/test_ensembles_package.py``'s.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_ensembles_e2e.py -v
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_auto_run_e2e import _set_auto_run
from .test_dashboard_page_e2e import _enter, _pick, _runs_started, _save, _serve_hosted, _Visitor, _with_choice
from .test_widget_tags_e2e import _open_tab, _panel
from .utils import (
    REPO_ROOT,
    dismiss_toasts,
    node_locator,
    play_node_and_wait_for_its_run,
    run_all_and_wait,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

ENSEMBLES = Path(REPO_ROOT, "packages", "curio.ensembles@1")
PYTHON, VIEW, POOL = "curio.builtin/python-computation", "curio.builtin/vis-simple", "curio.builtin/data-pool"

#: A node that makes one run: its rain, the same in both cells, and the row about it.
A_RUN = '''import numpy as np
import rasterio
from rasterio.transform import from_origin

rain = %(rain)s
path = curio_output_file("rain.tif")
with rasterio.open(path, "w", driver="GTiff", width=2, height=1, count=1, dtype="float32", crs="EPSG:32633",
                   transform=from_origin(500000, 5000000, 1000, 1000)) as made:
    made.write(np.full((1, 1, 2), rain, "float32"))
    made.update_tags(1, time="2001-01-01T03:00:00+05:30")
return {"rain": rasterio.open(path), "about": {"run": "%(run)s"}}
'''
#: What both nodes gave, a row each: the rain, and the runs it stands on.
BOTH = '''rain, runs = input_0["rain"].read()[:, 0, 0]
group = input_1["groups"].iloc[0]
return pd.DataFrame({
    "node": ["map", "over time"],
    "rain": [f"{rain:g} mm", f"{group['value']:g} mm"],
    "runs": [f"{runs:g} runs", f"{group['runs']} runs"],
})
'''


def _node(node_id: str, node_type: str, x: int, y: int, content: str = "") -> dict:
    return {"id": node_id, "type": node_type, "x": x, "y": y, "in": "DEFAULT", "out": "DEFAULT", "goal": "",
            "metadata": {"keywords": []}, "content": content}


def _of_the_package(template_id: str, x: int, y: int) -> dict:
    """A new node of the package, its Measure shown as radio buttons."""
    manifest = json.loads((ENSEMBLES / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [template for template in manifest["templates"] if template["id"] == template_id]
    node = _node(template_id, f"curio.ensembles/{template_id}", x, y,
                 (ENSEMBLES / template["source"]).read_text(encoding="utf-8"))
    node["metadata"]["widgets"] = [
        {**widget, "options": {**widget["options"], "display": "radio"}} if widget["name"] == "measure" else widget
        for widget in template["widgets"]]
    return node


def _edge(source: str, target: str, circle: str = "in") -> dict:
    return {"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "target": target,
            "sourceHandle": "out", "targetHandle": circle}


def _spec(name: str) -> dict:
    weather = '{"dry": 3, "wet": 40}[[!! weather !!]]'
    nodes = [
        _node("run-a", PYTHON, 0, 0, A_RUN % {"run": "a", "rain": "5"}),
        _with_choice(_node("run-b", PYTHON, 0, 800, A_RUN % {"run": "b", "rain": weather}),
                     "weather", "Weather", ["dry", "wet"]),
        _node("runs", VIEW, 700, 0),
        {**_of_the_package("ensemble-map", 1400, 0), "dashboardPinned": True},
        _of_the_package("ensemble-over-time", 700, 800),
        _node("both", PYTHON, 2100, 0, BOTH),
        {**_node("table", POOL, 1400, 800), "dashboardPinned": True},
    ]
    edges = [
        _edge("run-a", "runs"), _edge("run-b", "runs", "in_1"),
        _edge("runs", "ensemble-map"), _edge("runs", "ensemble-over-time"),
        _edge("ensemble-map", "both"), _edge("ensemble-over-time", "both", "in_1"), _edge("both", "table"),
    ]
    return {"dataflow": {"name": name, "task": "", "description": "", "packages": [ENSEMBLES.name], "datasets": [],
                         "nodes": nodes, "edges": edges}}


def _shows(page, on_the_map: str, over_time: str) -> None:
    """The table shows the rain each node gave, over both runs."""
    rows = node_locator(page, "table").locator("table").first.locator("tbody tr")
    for at, cells in enumerate((("map", on_the_map, "2 runs"), ("over time", over_time, "2 runs"))):
        for cell in cells:
            expect(rows.nth(at).locator("td").filter(has_text=re.compile(rf"^\s*{re.escape(cell)}\s*$"))).to_have_count(
                1, timeout=90000)


def _choose(page, node_id: str, choice: str) -> None:
    """A person's pick in the node's Widgets tab."""
    _open_tab(page, node_id, "widgets")
    _panel(page, node_id).get_by_role("radio", name=choice, exact=True).check()


def _run_once(page, app_frontend, current_server, name: str) -> dict:
    """The dataflow open in a new account, which gets the package as it opens, and run."""
    page.emulate_media(reduced_motion="reduce")
    session = _enter(page, app_frontend, current_server, prefix="ensembles", spec=_spec(name))
    for node_id in ("ensemble-map", "ensemble-over-time"):
        node_locator(page, node_id).locator("[data-curio-node-output]").wait_for(state="attached", timeout=120000)
    dismiss_toasts(page)
    run_all_and_wait(page, timeout_ms=300000)
    wait_for_node_done(page, "both", node_type=PYTHON, timeout_ms=120000)
    _shows(page, "4 mm", "4 mm")
    return session


def test_both_nodes_take_the_runs_on_a_run_all_on_run_this_node_and_by_themselves(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _run_once(page, app_frontend, current_server, "Ensembles of two runs")
    _choose(page, "ensemble-map", "maximum")
    assert play_node_and_wait_for_its_run(page, "both", node_type=PYTHON, timeout_ms=120000) == "done"
    _shows(page, "5 mm", "4 mm")

    _set_auto_run(page, True)
    dismiss_toasts(page)
    _choose(page, "ensemble-map", "mean")
    _shows(page, "4 mm", "4 mm")
    _choose(page, "run-b", "wet")
    _shows(page, "22.5 mm", "22.5 mm")


def test_both_nodes_take_the_runs_when_a_dashboards_visitor_changes_a_control(
    app_frontend: "FrontendPage", current_server: str, page, browser, monkeypatch,
):
    project_id = _run_once(page, app_frontend, current_server, "Ensembles for a visitor")["project"]["id"]
    _save(page)
    page.goto("about:blank")
    hosted = _serve_hosted(app_frontend, current_server, monkeypatch)
    visitor = _Visitor(browser, current_server)
    try:
        visitor.opens(hosted, project_id)
        visitor.waits_for("the saved table", lambda: _shows(visitor.page, "4 mm", "4 mm"))
        _pick(visitor.page, "ensemble-map", "maximum").check()
        visitor.waits_for("the map's maximum", lambda: _shows(visitor.page, "5 mm", "4 mm"))
        visitor.waits_for_runs(1)
        _pick(visitor.page, "run-b", "wet").check()
        visitor.waits_for("a run changed", lambda: _shows(visitor.page, "40 mm", "22.5 mm"))
        visitor.waits_for_runs(2)
        assert len(_runs_started(visitor.asked)) == 2, visitor.story()
    finally:
        visitor.close()

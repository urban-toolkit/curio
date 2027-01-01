"""Playwright E2E: WRF Settings, the node of ``curio.weather-simulations@1``, from its document to the nodes below it.

The dataflow is the one that the package's README writes: a Python node gives an
event, its dates and its three boxes, and WRF Settings holds the document of an
ensemble of five runs. A Simple View and an Autark map show what comes out.

1. A person types a quote where the boundary layer of a run goes, and sees the
   schemes, each with what it is called in full, whole. They pick MYJ, which WRF
   does not run with the surface layer of that run. The node stops: it names the
   run and the one that comes from it, and says which surface layer MYJ runs
   with, in no line of Python.
2. With the README's document, Run All sets the five runs up. The Simple View
   shows each in full, with what it has from the run it comes from, and the map
   draws the three domains over the boxes.

What the editor does with any package's grammar is in
``test_package_documents_e2e.py``, and the numbers that the node gives are in
``test_packages/test_weather_simulations_package.py``. No weather model runs.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import pytest
from playwright.sync_api import expect

from .test_autark_view_impact_e2e import _autark, _node, _open
from .test_package_documents_e2e import _output, _suggested, _type_at, _wait_until_checked
from .utils import (
    REPO_ROOT,
    assert_autark_map_drawn,
    dismiss_toasts,
    node_locator,
    play_node,
    read_node_code,
    run_all_and_wait,
    set_node_code,
    wait_for_node_done,
    wait_for_node_settled,
    zoom_in_on,
)

pytestmark = pytest.mark.accounts

PACKAGE = Path(REPO_ROOT, "packages", "curio.weather-simulations@1")
EVENT, SETTINGS, RUNS, DOMAINS = "wrf-event", "wrf-settings", "wrf-runs", "wrf-domains"
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
LOADS = re.search(r"```python\n(.*?)```", README, re.DOTALL)[1]
DOCUMENT = re.search(r"```json\n(.*?)```", README, re.DOTALL)[1]
#: The run whose boundary layer a person writes.
LINE = '"name": "mrf", "from": "root", "physics": { "boundaryLayer": '
#: The schemes, and what each is called in full, in the order of the rules.
LAYERS = json.loads((PACKAGE / "grammars" / "wrf-ensemble.schema.json").read_text(encoding="utf-8"))[
    "$defs"]["physics"]["properties"]["boundaryLayer"]


def _picture(page, name: str, node_id: str | None, right: int = 0, below: int = 0, scale: float = 2) -> None:
    """A picture of a node and what is around it, or of the whole window, drawn larger."""
    import base64
    import os

    folder = os.path.join(os.environ.get("CURIO_E2E_FAILURE_DIR", "ci-report/failures"), "pictures")
    os.makedirs(folder, exist_ok=True)
    box = node_locator(page, node_id).bounding_box() if node_id else {"x": 12, "y": 12, **{k: v - 24 for k, v in page.viewport_size.items()}}
    clip = {"x": box["x"] - 12, "y": box["y"] - 12, "width": box["width"] + 24 + right, "height": box["height"] + 24 + below, "scale": scale}
    shot = page.context.new_cdp_session(page).send("Page.captureScreenshot", {"format": "png", "clip": clip})
    with open(os.path.join(folder, f"{name}.png"), "wb") as handle:
        handle.write(base64.b64decode(shot["data"]))


def _dataflow() -> dict:
    """The event, WRF Settings with no scheme yet where :data:`LINE` ends, and what is below it."""
    assert DOCUMENT.count(f'{LINE}"MRF"') == 1
    drawn = {"map": {"layerRefs": [
        {"dataRef": "[!! input_1:boxes !!]", "title": "As drawn", "color": "#8fa3b8", "opacity": 0.3, "stroke": "#5f7387"},
        {"dataRef": "[!! input_0:domains !!]", "title": "Cell, in m", "getFnv": "resolution", "opacity": 0.5, "stroke": "#111827", "legend": True},
    ]}}
    nodes = [
        _node(EVENT, "curio.builtin/python-computation", 0, 0, LOADS, title="Event"),
        _node(SETTINGS, "curio.weather-simulations/wrf-settings", 700, 0, DOCUMENT.replace(f'{LINE}"MRF"', LINE), title="WRF Settings"),
        _node(RUNS, "curio.builtin/vis-simple", 1400, 0, "", title="Runs"),
        _autark(DOMAINS, 1400, 500, drawn, title="Domains"),
    ]
    feeds = ((EVENT, SETTINGS, "in"), (SETTINGS, RUNS, "in"), (SETTINGS, DOMAINS, "in"), (EVENT, DOMAINS, "in_1"))
    edges = [{"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": circle}
             for source, target, circle in feeds]
    return {"dataflow": {"name": "Runs of a storm", "task": "", "packages": [PACKAGE.name], "datasets": [], "nodes": nodes, "edges": edges}}


def test_an_ensemble_from_its_document_to_its_runs_and_domains(app_frontend, current_server, page):
    _open(page, app_frontend, current_server, _dataflow(), f"wrf_{uuid.uuid4().hex[:8]}")
    # A new account gets the package as the dataflow opens.
    node_locator(page, SETTINGS).locator(".monaco-editor").first.wait_for(state="attached", timeout=120000)
    dismiss_toasts(page)

    _wait_until_checked(page, SETTINGS)
    _type_at(page, SETTINGS, LINE, '"')
    shown = _suggested(page, SETTINGS, [f'"{name}"' for name in LAYERS["enum"]])
    _picture(page, "1-the-schemes", SETTINGS, right=300, below=80)
    assert [row["means"] for row in shown] == LAYERS["enumDescriptions"]
    for _ in range(LAYERS["enum"].index("MYJ")):
        page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    assert read_node_code(page, SETTINGS) == DOCUMENT.replace(f'{LINE}"MRF"', f'{LINE}"MYJ"')

    play_node(page, SETTINGS)
    assert wait_for_node_settled(page, SETTINGS) == "error"
    expect(_output(page, SETTINGS)).to_contain_text(
        "mrf, mrf-bmj: WRF does not run MYJ with the surface layer MM5. It runs with Janjic", timeout=30000)
    _picture(page, "2-a-pair-that-wrf-refuses", SETTINGS)
    expect(_output(page, SETTINGS)).not_to_contain_text("Traceback")

    set_node_code(page, SETTINGS, DOCUMENT)
    run_all_and_wait(page, timeout_ms=300000)
    for node_id, node_type in ((SETTINGS, ""), (RUNS, "VIS_SIMPLE"), (DOMAINS, "autk-grammar")):
        wait_for_node_done(page, node_id, node_type=node_type, timeout_ms=120000)
    expect(_output(page, SETTINGS)).to_contain_text("5 runs set up: root, wsm6, mrf, mrf-bmj, damped. Nothing was started.")

    zoom_in_on(page, SETTINGS)
    _picture(page, "3-the-runs-are-set-up", SETTINGS)
    zoom_in_on(page, RUNS)
    view = node_locator(page, RUNS)
    expect(view.locator('[data-testid="simple-view-tabs"] .nav-link')).to_have_text(["runs", "domains", "files"], timeout=60000)
    rows = [row.split("\t")[:5] for row in view.locator("tbody tr").all_inner_texts()]
    assert [(run, came, cumulus, layer) for run, came, _rain, cumulus, layer in rows if run.startswith("mrf")] == [
        ("mrf", "root", "Kain-Fritsch", "MRF"), ("mrf-bmj", "mrf", "BMJ", "MRF")], rows
    assert len(rows) == 5

    zoom_in_on(page, DOMAINS)
    assert_autark_map_drawn(page, DOMAINS, timeout=60000)
    import os

    from .utils import frame_nodes, park_pointer
    from .utils.images import _capture_element, _capture_full_page

    folder = os.path.join(os.environ.get("CURIO_E2E_FAILURE_DIR", "ci-report/failures"), "pictures")
    for name, node_id in (("4-every-run-in-full", RUNS), ("5-the-domains", DOMAINS)):
        frame_nodes(page, [node_id])
        park_pointer(page)
        page.wait_for_timeout(1500)
        _capture_element(page, f'.react-flow__node[data-id="{node_id}"]').save(os.path.join(folder, f"{name}.png"))
    frame_nodes(page, [EVENT, SETTINGS, RUNS, DOMAINS])
    park_pointer(page)
    page.wait_for_timeout(1500)
    _capture_full_page(page).save(os.path.join(folder, "6-the-canvas.png"))

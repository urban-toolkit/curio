"""A Simple View shows an Autark node's tables as a Data Pool does (komar41's #1329, case 7).

Example 06's loader feeds its Data Pool, and here a Simple View too. Playing
the loader loads five OpenStreetMap tables: the view shows a tab per table,
named after it, the same tabs as the pool, and its first table's rows.

Nothing here draws: the loader, the pool and the view need no WebGPU.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from playwright.sync_api import expect

import pytest

from .utils import (
    REPO_ROOT,
    _wait_for_reactflow_ready,
    node_locator,
    play_node,
    require_owner_view,
    stub_login_and_enter_workflow,
    wait_for_node_done,
)

pytestmark = pytest.mark.accounts

EXAMPLE = Path(REPO_ROOT) / "docs" / "examples" / "06-back-bay-road-sunlight.json"
DATA = "whatif-data"
POOL = "whatif-pool"
VIEW = "whatif-view"
LAYERS = ["table_osm_surface", "table_osm_parks", "table_osm_water", "table_osm_roads", "table_osm_buildings"]


def _with_a_view(spec: dict) -> dict:
    """Example 06, with a Simple View the loader feeds, below its pool."""
    flow = spec["dataflow"]
    pool = next(node for node in flow["nodes"] if node["id"] == POOL)
    flow["nodes"].append({
        "id": VIEW, "type": "curio.builtin/vis-simple", "x": pool["x"], "y": pool["y"] + 700,
        "content": "", "out": "DEFAULT", "in": "DEFAULT", "metadata": {"keywords": []},
    })
    flow["edges"].append({"id": f"reactflow__edge-{DATA}out-{VIEW}in", "source": DATA, "target": VIEW})
    return spec


def test_a_simple_view_shows_example_06s_tables_as_its_pool_does(app_frontend, current_server, page):
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Example 06 tables",
        username=f"svt_tables_{uuid.uuid4().hex[:10]}",
        project_name="Example 06 tables in a Simple View",
        project_spec=_with_a_view(json.loads(EXAMPLE.read_text(encoding="utf-8"))),
    )
    require_owner_view(page)
    _wait_for_reactflow_ready(page)
    for node_id in (DATA, POOL, VIEW):
        node_locator(page, node_id).wait_for(state="visible", timeout=45000)

    play_node(page, DATA)
    wait_for_node_done(page, DATA, node_type="autk-grammar", timeout_ms=180000)

    expect(node_locator(page, POOL).locator('[data-testid="data-pool-tabs"] .nav-link')).to_have_text(
        LAYERS, timeout=60000,
    )
    view = node_locator(page, VIEW)
    expect(view.locator('[data-testid="simple-view-tabs"] .nav-link')).to_have_text(LAYERS, timeout=60000)
    expect(view.locator('[data-testid="simple-view-tabs"] .nav-link.active')).to_have_text(LAYERS[0])
    # The open table's rows, in the table the pool shows a tab in.
    expect(view.locator('table[aria-label="tabular preview"] tbody tr').first).to_be_visible(timeout=30000)
    expect(view.locator("[data-curio-node-text]")).to_have_count(0)

"""A Simple View shows an Autark node's tables as a Data Pool does (komar41's #1329, case 7).

Example 06's loader feeds its Data Pool, and here a Simple View too. Playing
the loader loads five OpenStreetMap tables: the view shows a tab per table,
named after it, the same tabs as the pool, the first one open. That first
table, the surface, is one row, the area's land, with no property to show. Its
roads table, opened in both, shows its rows in the pool and in the view, with
the same columns but the flags the pool sets.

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
    dismiss_toasts,
    node_locator,
    play_node,
    require_owner_view,
    stub_login_and_enter_workflow,
    wait_for_node_done,
    zoom_in_on,
)

pytestmark = pytest.mark.accounts

EXAMPLE = Path(REPO_ROOT) / "docs" / "examples" / "06-back-bay-road-sunlight.json"
DATA = "whatif-data"
POOL = "whatif-pool"
VIEW = "whatif-view"
#: Back Bay's layers, then the point that brings its clock.
LAYERS = ["table_osm_surface", "table_osm_parks", "table_osm_water", "table_osm_roads", "table_osm_buildings", "place"]
#: A table with columns to show.
ROADS = "table_osm_roads"
POOL_TABS = '[data-testid="data-pool-tabs"] .nav-link'
VIEW_TABS = '[data-testid="simple-view-tabs"] .nav-link'
#: The table a pool shows a tab in, which the view shows a table's tab in too.
TABLE = 'table[aria-label="tabular preview"]'
ROWS = f"{TABLE} tbody tr"
HEADERS = f"{TABLE} thead th"
#: The flag a pool sets on each row it shows.
FLAGS = "interacted"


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

    pool = node_locator(page, POOL)
    view = node_locator(page, VIEW)
    expect(pool.locator(POOL_TABS)).to_have_text(LAYERS, timeout=60000)
    expect(view.locator(VIEW_TABS)).to_have_text(LAYERS, timeout=60000)
    expect(view.locator(f"{VIEW_TABS}.active")).to_have_text(LAYERS[0])
    # The open table's one row, in the table the pool shows a tab in. The
    # surface is the area's land, a polygon with no property, and a table shows
    # a frame's properties, never its geometry: the row has no cell to show, so
    # it is there but not visible, where the pool's shows its flag.
    expect(view.locator(ROWS)).to_have_count(1, timeout=30000)
    expect(pool.locator(ROWS)).to_have_count(1)
    expect(view.locator("[data-curio-node-text]")).to_have_count(0)

    # The roads, opened in both: their rows, with the pool's columns.
    dismiss_toasts(page)
    zoom_in_on(page, POOL)
    pool.locator(POOL_TABS).nth(LAYERS.index(ROADS)).click()
    expect(pool.locator(ROWS).first).to_be_visible(timeout=30000)
    zoom_in_on(page, VIEW)
    view.locator(VIEW_TABS).nth(LAYERS.index(ROADS)).click()
    expect(pool.locator(f"{POOL_TABS}.active")).to_have_text(ROADS)
    expect(view.locator(f"{VIEW_TABS}.active")).to_have_text(ROADS)
    expect(view.locator(ROWS).first).to_be_visible(timeout=30000)
    columns = [name for name in pool.locator(HEADERS).all_text_contents() if name != FLAGS]
    assert columns, f"the pool's {ROADS} tab shows no column but its {FLAGS} flags"
    expect(view.locator(HEADERS)).to_have_text(columns)
    expect(view.locator(ROWS)).to_have_count(pool.locator(ROWS).count())
    expect(view.locator("[data-curio-node-text]")).to_have_count(0)

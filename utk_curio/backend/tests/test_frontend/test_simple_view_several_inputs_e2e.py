"""Playwright E2E: Simple View shows several inputs as tabs (komar41's #1329, case 7).

Simple View takes several inputs, a circle each, as a Data Pool does, and shows
them as the pool shows them: a tab per table, above the open tab's rows. Two
Data Loading nodes feed one Simple View, on its first circle and its second.
Once both have run, the view shows two tabs: under the first, the first node's
rows; under the second, the second node's.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_simple_view_several_inputs_e2e.py -v
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import (
    dismiss_toasts,
    node_locator,
    play_node,
    require_owner_view,
    stub_login_and_enter_workflow,
    wait_for_node_done,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

TREES = "svt-trees"
STATIONS = "svt-stations"
VIEW = "svt-view"

TREES_CODE = (
    "import pandas as pd\n"
    "\n"
    "return pd.DataFrame({\"species\": [\"oak\", \"elm\"], \"height\": [12, 9]})\n"
)

STATIONS_CODE = (
    "import pandas as pd\n"
    "\n"
    "return pd.DataFrame({\"station\": [\"Clark/Lake\"], \"lines\": [6]})\n"
)

#: The view's tabs.
TABS = '[data-testid="simple-view-tabs"] .nav-link'


def _node(node_id: str, node_type: str, x: int, y: int, content: str = "") -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "out": "DEFAULT", "in": "DEFAULT", "metadata": {"keywords": []},
    }


def _edge(source: str, target: str, handle: str = "in") -> dict:
    return {
        "id": f"reactflow__edge-{source}out-{target}{handle}",
        "source": source, "sourceHandle": "out", "target": target, "targetHandle": handle,
    }


def _spec() -> dict:
    return {
        "dataflow": {
            "nodes": [
                _node(TREES, "curio.builtin/data-loading", 0, 0, TREES_CODE),
                _node(STATIONS, "curio.builtin/data-loading", 0, 450, STATIONS_CODE),
                _node(VIEW, "curio.builtin/vis-simple", 620, 200),
            ],
            "edges": [
                _edge(TREES, VIEW, "in"),
                _edge(STATIONS, VIEW, "in_1"),
            ],
            "name": "Simple View of two inputs",
            "task": "Shows two tables in one Simple View, a tab each.",
            "packages": [],
        }
    }


@pytest.fixture()
def view_canvas(app_frontend: "FrontendPage", current_server, page):
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Simple View Tabs",
        username=f"svt_{uuid.uuid4().hex[:10]}",
        project_name="Simple View of two inputs",
        project_spec=_spec(),
    )
    require_owner_view(page)
    node_locator(page, VIEW).wait_for(state="visible", timeout=45000)
    dismiss_toasts(page)
    return page


def test_two_inputs_show_as_two_tabs_each_with_its_rows(view_canvas):
    page = view_canvas

    play_node(page, TREES)
    wait_for_node_done(page, TREES, node_type="DATA_LOADING", timeout_ms=120000)
    play_node(page, STATIONS)
    wait_for_node_done(page, STATIONS, node_type="DATA_LOADING", timeout_ms=120000)

    wait_for_node_settled(page, VIEW, node_type="VIS_SIMPLE", timeout_ms=120000)
    view = node_locator(page, VIEW)
    expect(view.locator(TABS)).to_have_text(["Tab 1", "Tab 2"], timeout=60000)
    view.get_by_text("oak", exact=True).first.wait_for(state="visible", timeout=30000)
    expect(view.locator("tbody tr")).to_have_count(2)
    assert "Clark/Lake" not in view.inner_text()

    view.locator(TABS).nth(1).click()
    view.get_by_text("Clark/Lake", exact=True).first.wait_for(state="visible", timeout=30000)
    expect(view.locator("tbody tr")).to_have_count(1)
    assert "oak" not in view.inner_text()

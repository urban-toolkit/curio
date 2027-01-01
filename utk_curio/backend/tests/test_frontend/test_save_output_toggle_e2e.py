"""Playwright E2E for #445: only nodes that can save an output offer to.

Vega-Lite and Simple View nodes pass their input through and never save it, so
the Save output they had did nothing. A node that computes a dataset has it in
its menu.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_save_output_toggle_e2e.py -v
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import expect

import pytest

from .utils import (
    drag_builtin_to_canvas,
    node_locator,
    node_menu_setting,
    require_owner_view,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

ANALYSIS_TILE = "#tile-python-computation"
VEGA_TILE = "#tile-vis-vega"
SIMPLE_TILE = "#tile-vis-simple"


def test_view_nodes_have_no_save_output_and_computing_nodes_keep_it(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Toggle User",
        username="toggle_user",
        project_name="Save toggle",
    )
    require_owner_view(page)

    analysis = drag_builtin_to_canvas(page, ANALYSIS_TILE, at=(150, 150))
    vega = drag_builtin_to_canvas(page, VEGA_TILE, at=(760, 150))
    simple = drag_builtin_to_canvas(page, SIMPLE_TILE, at=(150, 600))

    # Play mounts with the editor, and Save output comes with it: once a node
    # has it, its menu is whole.
    for node_id in (analysis, vega):
        expect(node_locator(page, node_id).locator("svg.fa-circle-play")).to_be_visible(timeout=15000)
    expect(node_locator(page, simple)).to_be_visible(timeout=15000)
    # The computing node's is the control for this check; the e2e stack turns
    # it on for every new node.
    assert node_menu_setting(page, analysis, "Save output") is not None
    assert node_menu_setting(page, vega, "Save output") is None
    assert node_menu_setting(page, simple, "Save output") is None

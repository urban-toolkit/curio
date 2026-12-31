"""Playwright E2E: a node's PACKAGE button shows where the node comes from.

A renamed node no longer says what it was. Its PACKAGE button opens the palette
that lists it, and brings its row into view:

1. for a node of a node package, the Node Catalog palette at the node's own row,
   with its package's section open;
2. for a model's node, the Model Catalog palette at its model.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_package_button_e2e.py -v
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_saved_package_nodes_e2e import _node, _spec
from .utils import node_locator, require_owner_view, stub_login_and_enter_workflow

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

CHART, MODEL = "renamed-chart", "renamed-model"
#: Each node's palette, and the item its row there names. The chart is near the
#: end of a section of 15 rows, which opens closed.
ROWS = {
    CHART: ("Package templates", "curio.vega-lite/lollipops@1"),
    MODEL: ("Model palette", "model.curio.ddrnet23-slim"),
}


def _renamed() -> dict:
    return _spec("Renamed nodes", [
        _node(CHART, "curio.vega-lite/lollipops", "Park area in shade", (0, 0)),
        _node(MODEL, "model.curio.ddrnet23-slim/image-segmentation", "Street photos", (700, 0)),
    ], [], packages=["curio.vega-lite@1", "model.curio.ddrnet23-slim@1"])


def test_the_package_button_brings_the_nodes_row_into_view(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Package Button",
        username="package_button_e2e",
        project_name="Renamed nodes",
        project_spec=_renamed(),
    )
    require_owner_view(page)

    # Both are looked at before the test fails, so its message names each one.
    problems = []
    for node_id, (palette, item) in ROWS.items():
        node_locator(page, node_id).get_by_role("button", name=re.compile("^Open package ")).click(timeout=45000)
        row = page.get_by_role("region", name=palette).locator(f'[data-palette-item="{item}"]')
        try:
            expect(row).to_be_in_viewport(ratio=1, timeout=10000)
        except AssertionError:
            seen = "is there and hidden" if row.count() else "is not there"
            problems.append(f"after PACKAGE on {node_id}, the row of {item} in the {palette} palette {seen}")
    assert not problems, "\n".join(problems)

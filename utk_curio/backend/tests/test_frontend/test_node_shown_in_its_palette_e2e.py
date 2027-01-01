"""Playwright E2E: a node's menu shows where the node comes from.

A renamed node keeps its icon, and its type under its name. Its menu brings back
the tile or row it was dragged from: the palette that lists it opens, scrolls to
it and marks it:

1. for a node of a node package, **Show in Node Catalog**, at the node's own row,
   with its package's section open;
2. for a model's node, **Show in Model Catalog**, at its model, whose row shows
   the icon of each of its nodes;
3. for one of Curio's own, **Show in Built-in nodes**, at its tile.

And the canvas stays where it is.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_node_shown_in_its_palette_e2e.py -v
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_saved_package_nodes_e2e import _node, _spec
from .utils import (
    REPO_ROOT,
    choose_in_node_menu,
    node_locator,
    require_owner_view,
    settled_viewport,
    stub_login_and_enter_workflow,
    zoom_in_on,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

CHART, MODEL, PYTHON = "renamed-chart", "renamed-model", "renamed-python"
#: Each node: its type, the row of its menu, the palette it opens, and the item
#: its row or tile there names. The chart is near the end of a section of 15
#: rows, which opens closed.
NODES = {
    CHART: ("curio.vega-lite/lollipops", "Show in Node Catalog", "Package templates", "curio.vega-lite/lollipops@1"),
    MODEL: ("model.curio.ddrnet23-slim/image-segmentation", "Show in Model Catalog", "Model palette",
            "model.curio.ddrnet23-slim"),
    PYTHON: ("curio.builtin/python-computation", "Show in Built-in nodes", "Built-in palette",
             "curio.builtin/python-computation@1"),
}


def _icon_of(node_type: str) -> str:
    """The icon *node_type*'s manifest names, as Font Awesome names it on the page."""
    package, template = node_type.split("/")
    manifest = json.loads((Path(REPO_ROOT) / "packages" / f"{package}@1" / "manifest.json").read_text(encoding="utf-8"))
    (found,) = [t for t in manifest["templates"] if t["id"] == template]
    return found["iconRef"].split(":")[1]


def _renamed() -> dict:
    return _spec("Renamed nodes", [
        _node(CHART, NODES[CHART][0], "Park area in shade", (0, 0)),
        _node(MODEL, NODES[MODEL][0], "Street photos", (700, 0)),
        _node(PYTHON, NODES[PYTHON][0], "Open-air parks", (1400, 0)),
    ], [], packages=["curio.vega-lite@1", "model.curio.ddrnet23-slim@1"])


def test_a_nodes_menu_brings_its_row_into_view_and_marks_it(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Shown In Its Palette",
        username="node_in_its_palette_e2e",
        project_name="Renamed nodes",
        project_spec=_renamed(),
    )
    require_owner_view(page)
    for node_id, (node_type, *_rest) in NODES.items():
        node_locator(page, node_id).locator(
            f'.curio-node-header [data-curio-node-icon] svg[data-icon="{_icon_of(node_type)}"]'
        ).wait_for(state="attached", timeout=45000)

    # Each is looked at before the test fails, so its message names every one.
    problems = []
    for node_id, (node_type, label, palette, item) in NODES.items():
        zoom_in_on(page, node_id)
        view = settled_viewport(page)
        choose_in_node_menu(page, node_id, label)
        row = page.get_by_role("region", name=palette).locator(f'[data-palette-item="{item}"]')
        try:
            expect(row).to_be_in_viewport(ratio=1, timeout=10000)
            expect(row).to_have_attribute("data-curio-revealed", "true")
        except AssertionError:
            seen = "is there and hidden, or not marked" if row.count() else "is not there"
            problems.append(f"after {label} on {node_id}, {item} in the {palette} {seen}")
            continue
        marked = page.locator('[data-curio-revealed="true"]')
        if marked.count() != 1:
            problems.append(f"after {label} on {node_id}, {marked.count()} rows are marked")
        # The palette and the node show the one icon the manifest names.
        if row.locator(f'svg[data-icon="{_icon_of(node_type)}"]').count() != 1:
            problems.append(f"{item} in the {palette} does not show the icon of {node_type}")
        if settled_viewport(page) != view:
            problems.append(f"{label} on {node_id} moved the canvas")
    assert not problems, "\n".join(problems)

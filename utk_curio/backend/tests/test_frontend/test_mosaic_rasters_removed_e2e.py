"""Playwright E2E: a saved Mosaic Rasters node says what to use instead.

Media is installed and no longer has the node, so it opens as the "Removed node
type" card. Under what every such card says stands what Media's manifest says
of the node (``removed``), which the card's tooltip says too. The frame is the
card's close-up.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_mosaic_rasters_removed_e2e.py -v
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from playwright.sync_api import expect

import pytest

from .test_compare_scenarios_removed_e2e import _node, _opened_as
from .utils import (
    REPO_ROOT,
    api_json,
    node_locator,
    require_owner_view,
    save_node_closeup,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

MEDIA = "curio.media@1"
#: The type a saved Mosaic Rasters node carries.
MOSAIC_TYPE = "curio.media/mosaic-rasters@1"
MOSAIC = "mosaic-gone-mosaic"
SPEC = {"dataflow": {
    "name": "Mosaic Rasters removed e2e", "task": "", "description": "", "packages": [MEDIA], "datasets": [],
    "nodes": [_node(MOSAIC, MOSAIC_TYPE, "", 0)], "edges": [],
}}


def test_a_saved_mosaic_rasters_node_says_what_to_use_instead(
    app_frontend: "FrontendPage", current_server: str, page,
):
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Mosaic Gone",
        username="mosaic_rasters_removed_e2e",
        project_name=SPEC["dataflow"]["name"],
        project_spec=SPEC,
    )
    require_owner_view(page)
    store = [p.get("dirName") for p in api_json(f"{current_server}/api/packages", session["token"])["packages"]]
    assert MEDIA in store, f"{MEDIA} is not in the account's store {store}: start the stack --with-examples"
    assert _opened_as(page, MOSAIC) == "removed type"

    manifest = json.loads((Path(REPO_ROOT) / "packages" / MEDIA / "manifest.json").read_text(encoding="utf-8"))
    [instead] = [entry["message"] for entry in manifest["removed"] if entry["id"] == "mosaic-rasters"]
    card = node_locator(page, MOSAIC).get_by_test_id("removed-node-type")
    expect(card).to_contain_text(f"This dataflow asks for {MOSAIC_TYPE}, which Media no longer has.")
    expect(card).to_contain_text(instead)
    expect(card).to_have_attribute("data-tooltip", f"No installed package provides {MOSAIC_TYPE}. {instead}")
    expect(card.get_by_role("button")).to_have_count(0)
    save_node_closeup(page, "mosaic-rasters-removed", MOSAIC, test_name="card", sweep_toasts=True)

"""Playwright E2E: a per-node setting saved in a spec is live after the load.

``loadTrill`` read ``metadata.spatialJoin`` off every spec node and then handed
it to a node factory that builds ``node.data`` from an explicit option list the
setting was not on, so the Spatial Join's setting survived every save and died
on every load (#262). ``metadata.simpleVis`` (#276) took the same path. Since
#576 the Spatial Join's settings are its operation and its output, and now
its two widgets, Operation and Output, which its code reads: a join saved
before that, with no code and its settings at ``metadata.spatialJoin``, opens
with its template's code and those settings in its widgets.

This asks the loaded node, not the file: right after the canvas opens, the
control on the Spatial Join must already read the persisted value. No run is
needed, which keeps it cheap enough to sit next to the unit tests in spirit.

The node settings modal's config (``metadata.packageTemplateConfig``, #412) is
the same kind of setting: it decides which editor tabs a node shows, and only
its label used to be saved.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_node_settings_survive_load_e2e.py -v
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from .utils import (
    REPO_ROOT,
    api_json,
    close_node_menu,
    node_locator,
    open_node_menu,
    require_owner_view,
    save_dataflow,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

#: The Spatial Join's code, its template's source.
JOIN_SOURCE = os.path.join(REPO_ROOT, "packages", "curio.builtin@1", "sources", "spatial-join.py")

JOIN_ID = "settings-join"
CONFIGURED_ID = "settings-configured"
PLAIN_ID = "settings-plain"


def _spec() -> dict:
    return {
        "dataflow": {
            "name": "Settings survive a load",
            "task": "",
            "timestamp": 1789193389280,
            "provenance_id": "Settings survive a load",
            "nodes": [
                {
                    "id": JOIN_ID,
                    "type": "curio.builtin/spatial-join",
                    "x": 0,
                    "y": 0,
                    "content": "",
                    "in": "DEFAULT",
                    "out": "DEFAULT",
                    "goal": "",
                    "metadata": {"keywords": [], "spatialJoin": {"predicate": "within", "output": "counts"}},
                }
            ],
            "edges": [],
        }
    }


#: The code and the widgets' values a canvas node holds, read off React Flow's store.
_NODE_CODE_AND_VALUES_JS = """(id) => {
    const node = window.__curio_reactFlow.getNodes().find((n) => n.id === id);
    const widgets = (node && node.data && node.data.widgets) || [];
    return {
        code: node && node.data ? node.data.code : null,
        values: Object.fromEntries(widgets.map((w) => [w.name, w.value === undefined ? null : w.value])),
        oldSettingGone: node && node.data ? node.data.spatialJoin === undefined : null,
    };
}"""


def test_the_spatial_join_settings_are_live_after_the_load(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    """#576: the operation and the output, as the spec saved them before the
    join had code, in its two widgets, and the template's code beside them."""

    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Settings Load",
        username="settings_survive_load",
        project_name="Settings survive a load",
        project_spec=_spec(),
    )
    require_owner_view(page)

    # It opens on its controls: the two widgets its code reads.
    control = node_locator(page, JOIN_ID).locator('select[aria-label="Operation"]')
    control.wait_for(state="visible", timeout=45000)
    assert control.input_value() == "within", (
        "the Spatial Join opened with "
        f"{control.input_value()!r} although the spec persisted 'within': the "
        "setting was dropped between the saved join and its widget"
    )

    # The second setting rides in the same metadata object and must survive too.
    output = node_locator(page, JOIN_ID).locator('select[aria-label="Output"]')
    output.wait_for(state="visible", timeout=15000)
    assert output.input_value() == "counts", output.input_value()

    with open(JOIN_SOURCE, encoding="utf-8") as handle:
        source = handle.read()
    held = page.evaluate(_NODE_CODE_AND_VALUES_JS, JOIN_ID)
    assert held == {"code": source, "values": {"operation": "within", "output": "counts"}, "oldSettingGone": True}, held

    # The server reads it so too: what a run, an agent or a dashboard reads.
    saved = api_json(f"{current_server}/api/projects/{session['project']['id']}", session["token"])["spec"]
    join = next(n for n in saved["dataflow"]["nodes"] if n["id"] == JOIN_ID)
    assert join["content"] == source
    assert "spatialJoin" not in join["metadata"], join["metadata"]
    assert {w["name"]: w.get("value") for w in join["metadata"]["widgets"]} == {
        "operation": "within", "output": "counts",
    }, join["metadata"]["widgets"]


def _python_node(node_id: str, x: int, metadata: dict) -> dict:
    return {
        "id": node_id,
        "type": "curio.builtin/python-computation",
        "x": x,
        "y": 0,
        "content": "return input_0",
        "in": "DEFAULT",
        "out": "DEFAULT",
        "goal": "",
        "metadata": metadata,
    }


def _config_spec() -> dict:
    # Two Python nodes, whose template offers Provenance in its menu. One turned
    # it off in the node settings modal; the other never opened the modal, so it
    # shows that the menu has it where it is on.
    return {
        "dataflow": {
            "name": "Node config survives a load",
            "task": "",
            "timestamp": 1789193389280,
            "provenance_id": "Node config survives a load",
            "nodes": [
                _python_node(
                    CONFIGURED_ID,
                    0,
                    {"keywords": [], "packageTemplateConfig": {"hasProvenance": False}},
                ),
                _python_node(PLAIN_ID, 700, {"keywords": []}),
            ],
            "edges": [],
        }
    }


def _menu_rows(page, node_id: str) -> list[str]:
    rows = open_node_menu(page, node_id).get_by_role("menuitem").all_inner_texts()
    close_node_menu(page)
    return rows


def _assert_provenance_follows_the_config(page, when: str) -> None:
    # The Code tab first: Provenance comes to the menu with the node's editor.
    for node_id in (CONFIGURED_ID, PLAIN_ID):
        node_locator(page, node_id).locator('.nav-link[data-rr-ui-event-key="code"]').first.wait_for(
            state="visible", timeout=45000)
    assert "Provenance" in _menu_rows(page, PLAIN_ID), f"{when}, no node's menu has Provenance"
    assert "Provenance" not in _menu_rows(page, CONFIGURED_ID), (
        f"{when}, the node's menu has Provenance although its saved node "
        "settings turned it off: metadata.packageTemplateConfig did not reach "
        "node.data.packageTemplateConfig"
    )


def test_the_node_settings_config_is_live_after_the_load_and_survives_a_save(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Config Load",
        username="node_config_survives_load",
        project_name="Node config survives a load",
        project_spec=_config_spec(),
    )
    require_owner_view(page)
    project_id = session["project"]["id"]

    _assert_provenance_follows_the_config(page, "Right after the load")

    # The canvas writes it back on a save, as the spec stores it...
    save_dataflow(page)
    saved = api_json(f"{current_server}/api/projects/{project_id}", session["token"])["spec"]
    by_id = {n["id"]: n for n in saved["dataflow"]["nodes"]}
    assert by_id[CONFIGURED_ID]["metadata"].get("packageTemplateConfig") == {
        "hasProvenance": False
    }, by_id[CONFIGURED_ID]["metadata"]
    assert "packageTemplateConfig" not in by_id[PLAIN_ID].get("metadata", {})

    # ...and the reopened dataflow still has the button off. Left and reopened
    # rather than reloaded in place, so nothing survives in component state.
    page.goto(f"{app_frontend.base_url}/projects")
    page.wait_for_load_state("domcontentloaded")
    page.goto(f"{app_frontend.base_url}/dataflow/{project_id}")
    _assert_provenance_follows_the_config(page, "After a save and reopen")

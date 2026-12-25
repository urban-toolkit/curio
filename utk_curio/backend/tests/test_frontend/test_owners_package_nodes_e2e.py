"""Playwright E2E: an invited editor works with the nodes of the owner's package.

Ana's dataflow has a node of Flood tools, a package of her own whose one node
has a widget. Bob, whom she invited to edit the dataflow, has no copy of that
package:

1. He drags its node from the Packages palette, once with Ana's tab open and
   once with it closed: the new node opens with the code and the widget it
   opens with on Ana's canvas. With her tab open, both tabs hold the code once.
   When she saved the package again after his tab opened, the node opens with
   what she saved.
2. He saves Ana's node into a package of his own. The package is in his account
   alone, and the node stays hers: it is of her package in his tab, in hers and
   on the server, with the settings and the widget's value it had, and her
   dataflow opened again draws it.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_owners_package_nodes_e2e.py -v
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_agent_view_select_e2e import Dataflow, wait_for_editors_changes_kept
from .test_package_roundtrip_e2e import (
    _expand_package,
    _package_anchor,
    _save_into_package,
    _template_row,
    uninstall_packages,  # noqa: F401 - a fixture of these tests
)
from .test_saved_package_nodes_e2e import CARD, _node, _spec
from .utils import (
    api_json,
    canvas_node_type,
    drag_to_canvas,
    node_locator,
    open_tools_palette,
    read_node_code,
    wait_for_changes_kept,
    wait_for_node_code,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

#: Ana's package and its one node, and her node of it on the canvas.
FLOOD_TOOLS = "test.flood-tools"
FLOOD_DIR = f"{FLOOD_TOOLS}@1"
DEPTH = f"{FLOOD_TOOLS}/depth"
LABEL = "Flood depth"
CODE = "return [!! limit !!] * 2\n"
LIMIT = {"name": "limit", "type": "number", "label": "Limit", "default": 2}
HERS = "owners-depth"

#: What Ana's package holds once she saves it again.
NEW_CODE = "return [!! limit !!] * 3\n"
NEW_LIMIT = {**LIMIT, "default": 7}

#: The widgets of a node on the canvas: each one's name and value.
_WIDGETS_JS = """(id) => {
    const node = window.__curio_reactFlow.getNodes().find((n) => n.id === id);
    return ((node && node.data.widgets) || []).map((w) => [w.name, w.value ?? w.default]);
}"""


def _flood_tools(code: str = CODE, limit: dict = LIMIT) -> dict:
    """The draft Ana's package is built from: its node's *code* and widget."""
    return {
        "manifest": {
            "id": FLOOD_TOOLS, "version": "1.0.0", "name": "Flood tools", "publisher": "Ana",
            "description": "The depth of a flood.", "license": "MIT", "permissions": [],
            "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
            "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": "depth", "label": LABEL, "category": "computation", "engine": "python", "editor": "code",
                "behavior": "code", "hasCode": True, "hasWidgets": True, "hasGrammar": False, "widgets": [limit],
                "inputPorts": [], "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
                "source": "sources/depth.py",
            }],
        },
        "sources": {"depth": {"filename": "depth.py", "code": code}},
    }


def _anas_dataflow() -> dict:
    node = _node(HERS, DEPTH, "Depth", (0, 0), CODE)
    node["metadata"]["widgets"] = [{**LIMIT, "value": 5}]
    return _spec("An invited editor and the owner's package", [node], [])


@pytest.fixture()
def shared(app_frontend: "FrontendPage", current_server: str, browser, uninstall_packages):  # noqa: F811
    """Ana's dataflow, which has her package, open in her tab and in Bob's."""
    flow = Dataflow(app_frontend.base_url, current_server, browser, "owners_package")
    try:
        ana = flow.person(flow.owner, "Ana", spec=_anas_dataflow())
        token = flow.tokens[flow.owner]
        api_json(f"{current_server}/api/packages/factory/install", token, method="POST", payload=_flood_tools())
        uninstall_packages(token, FLOOD_DIR)
        api_json(f"{current_server}/api/packages/projects/{flow.project_id}/install", token, method="POST",
                 payload={"dirName": FLOOD_DIR})
        bob = flow.person(flow.editor, "Bob")
        flow.invite(flow.editor)
        flow.open(ana, "owner", (HERS,))
        flow.open(bob, "editor", (HERS,))
        yield flow, ana, bob
    finally:
        flow.close()


def _served(flow) -> dict:
    """What Ana's node is, as the server serves her dataflow."""
    spec = api_json(f"{flow.backend}/api/projects/{flow.project_id}", flow.tokens[flow.owner])["spec"]
    node = next(node for node in spec["dataflow"]["nodes"] if node["id"] == HERS)
    metadata = node["metadata"]
    return {
        "type": node["type"], "title": node.get("title"), "content": node["content"],
        "widgets": metadata.get("widgets"), "settings": metadata.get("packageTemplateConfig"),
    }


def _types(ana, bob) -> dict[str, str]:
    """What Ana's node is a node of, in each tab."""
    return {who: str(canvas_node_type(page, HERS)) for who, page in (("Ana", ana), ("Bob", bob))}


def _held(flow, username: str) -> set[str]:
    """The packages in *username*'s account."""
    rows = api_json(f"{flow.backend}/api/packages", flow.tokens[username])["packages"]
    return {row["dirName"] for row in rows}


@pytest.mark.parametrize("anas_tab", ["open", "closed", "saved-again"])
def test_a_new_node_of_the_owners_package_opens_with_its_code_and_widget_for_her_editor(shared, anas_tab):
    flow, ana, bob = shared
    assert FLOOD_DIR not in _held(flow, flow.editor), "Bob's account has Ana's package"
    if anas_tab != "open":
        ana.close()
    open_tools_palette(bob, "packages")
    tiles = _package_anchor(bob, FLOOD_DIR)
    _expand_package(tiles)
    code, limit = CODE, LIMIT
    if anas_tab == "saved-again":
        # Bob's palette lists the package as it was: nothing tells his tab that
        # Ana saved it again, with her own tab closed.
        code, limit = NEW_CODE, NEW_LIMIT
        api_json(f"{flow.backend}/api/packages/factory/install", flow.tokens[flow.owner], method="POST",
                 payload={**_flood_tools(code, limit), "replace": True})
    node = drag_to_canvas(bob, _template_row(tiles, LABEL), at=(680, 60))
    assert canvas_node_type(bob, node).startswith(DEPTH)
    wait_for_node_code(bob, node, code)
    assert bob.evaluate(_WIDGETS_JS, node) == [["limit", limit["default"]]]

    if anas_tab == "open":
        # An open tab whose account has the package writes a new node's code
        # too: a moment after both tabs hold it, each holds it once.
        wait_for_node_code(ana, node, CODE)
        wait_for_editors_changes_kept(bob, ana)
        bob.wait_for_timeout(2000)
        for page in (ana, bob):
            assert read_node_code(page, node) == CODE
            assert page.evaluate(_WIDGETS_JS, node) == [["limit", 2]]


def test_the_owners_node_stays_hers_when_her_editor_saves_it_into_a_package_of_his_own(
    shared, uninstall_packages,  # noqa: F811
):
    flow, ana, bob = shared
    wait_for_changes_kept(ana)
    before = _served(flow)
    of_hers = _types(ana, bob)
    assert of_hers["Bob"].startswith(DEPTH), of_hers

    package = _save_into_package(bob, HERS, new_package="Bob tools")
    uninstall_packages(flow.tokens[flow.editor], package)
    wait_for_editors_changes_kept(bob, ana)
    assert _types(ana, bob) == of_hers
    assert _served(flow) == before
    assert package in _held(flow, flow.editor)
    assert package not in _held(flow, flow.owner)

    # Ana opens her dataflow again: the node is drawn, with its code.
    flow.open(ana, "owner", (HERS,))
    wait_for_node_code(ana, HERS, CODE)
    assert _types(ana, bob) == of_hers
    expect(node_locator(ana, HERS).locator(CARD)).to_have_count(0)

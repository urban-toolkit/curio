"""Playwright E2E: a node of the owner's package, for someone who has only the
dataflow's link.

Ana's dataflow holds Rainfall, whose widget says how many hours it rained;
Depth, a node of her package Flood tools, below it; and Depth doubled below
that. She ran it. Bob opens it from its link. His account has no Flood tools,
so Depth's code never runs for him:

1. Run this node shows him Depth's stored result while nothing changed, by a
   Shift+click too, and says nothing of running its code again.
2. He changes Rainfall's hours and presses Run All. Depth says which package it
   needs and how to get it, under its last result, and its header reads Needs a
   package. The node below reads Not run, and says why.
3. With the hours as they were, Run All shows Depth's stored result again.

Another dataflow of hers has an Autark node that loads wells above Depth. The
page compiles its document with its own bundle, whose text is never the
server's. Bob's Run All, with nothing changed, shows the stored result of each
node and asks the sandbox for nothing; and once a Shift+click loaded the wells
again, Depth still shows its stored result. Nothing here draws a map.

Whatever Depth says of the package it needs shows whole in a node of the usual
size, with the button to a catalog that has it, and in the page's font.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_link_package_nodes_e2e.py -v
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_agent_view_select_e2e import Dataflow
from .test_one_font_e2e import _check_surface, _DrawnFonts, _fonts_settled
from .test_package_roundtrip_e2e import uninstall_packages  # noqa: F401 - a fixture of these tests
from .test_run_all_reuse_e2e import REUSED, _run_this_node, _wait_for_output
from .test_saved_package_nodes_e2e import PLAY, _edge, _node, _package_id, _spec
from .test_widget_tags_e2e import _set_number
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    SandboxRuns,
    api_json,
    end_routes,
    frame_nodes,
    node_locator,
    play_node,
    read_node_output_text,
    run_all_and_wait,
    wait_for_node_done,
    wait_for_run_guard_released,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

RAIN, DEPTH, BELOW = "link-rain", "link-depth", "link-below"
NODES = (RAIN, DEPTH, BELOW)
PYTHON = "curio.builtin/python-computation"
HOURS = {"name": "hours", "type": "number", "label": "Hours", "default": 3}
RAIN_CODE = "hours = [!! hours !!]\nreturn hours * 10\n"
DEPTH_CODE = (
    "from flood_helpers import depth\n\n"
    "metres = depth(input_0)\n"
    "print(f'<<depth {metres}>>')\n"
    "return metres\n"
)
BELOW_CODE = "print(f'<<below {input_0 * 2}>>')\nreturn input_0 * 2\n"
LOADER = "link-wells"
#: An Autark document that only loads data, its rows in it. Python reads its one table as a list of one.
WELLS = {"data": [{"type": "geojson", "outputTableName": "wells", "geojsonObject": {
    "type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-87.64, 41.87]}, "properties": {"well": 1}},
    ],
}}]}
#: The output a node reads on its canvas.
_INPUT_JS = "(id) => window.__curio_reactFlow.getNodes().find((n) => n.id === id).data.input?.path"

FLOOD_TOOLS = "test.flood-tools@1"
#: What Depth says to Bob once something above it changed: only Ana has its package.
NEEDS = (
    "This node has to run again, since its code or something above it changed. It needs Flood tools, which only "
    "this dataflow's owner has. Ask them to invite you to edit the dataflow, or to export the package for you to "
    "import."
)
NOT_RUN = '"Depth", the node feeding this one, needs a package. Open it to see which.'


def _flood_tools() -> dict[str, str]:
    """The files of Ana's package: its one node, and the function that node calls."""
    port = [{"cardinality": "1", "types": ["VALUE"]}]
    manifest = {
        "$schema": "https://raw.githubusercontent.com/urban-toolkit/curio/main/docs/schemas/node-package.v4.json",
        "id": _package_id(FLOOD_TOOLS), "name": "Flood tools", "version": "1.0.0",
        "description": "Test package: how deep the water stands after some rain.",
        "publisher": "Curio tests", "license": "MIT", "permissions": [], "createdAt": "2026-12-01T12:00:00Z",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
        "dependencies": {"js": {}, "packages": {}, "python": {}},
        "templates": [{
            "id": "depth", "label": "Flood depth", "description": "The depth of the water, in metres.",
            "category": "computation", "engine": "python", "editor": "code", "behavior": "code",
            "hasCode": True, "hasWidgets": False, "hasGrammar": False, "icon": None,
            "inputPorts": port, "outputPorts": port, "source": "sources/depth.py",
        }],
    }
    return {
        "manifest.json": json.dumps(manifest, indent=2),
        "sources/depth.py": DEPTH_CODE,
        "sources/flood_helpers.py": "def depth(rain):\n    return rain / 4\n",
    }


def _anas_dataflow() -> dict:
    rain = _node(RAIN, PYTHON, "Rainfall", (0, 0), RAIN_CODE)
    rain["metadata"]["widgets"] = [HOURS]
    return _spec("A flood, from its link", [
        rain,
        _node(DEPTH, f"{_package_id(FLOOD_TOOLS)}/depth", "Depth", (650, 0), DEPTH_CODE),
        _node(BELOW, PYTHON, "Depth doubled", (1300, 0), BELOW_CODE),
    ], [_edge(RAIN, DEPTH), _edge(DEPTH, BELOW)], packages=[FLOOD_TOOLS])


def _anas_wells() -> dict:
    return _spec("Wells, from their link", [
        _node(LOADER, "curio.builtin/autk-grammar", "Wells", (0, 0), json.dumps(WELLS, indent=2)),
        _node(DEPTH, f"{_package_id(FLOOD_TOOLS)}/depth", "Depth", (650, 0),
              DEPTH_CODE.replace("depth(input_0)", "depth(30 * len(input_0))")),
        _node(BELOW, PYTHON, "Depth doubled", (1300, 0), BELOW_CODE),
    ], [_edge(LOADER, DEPTH), _edge(DEPTH, BELOW)], packages=[FLOOD_TOOLS])


@pytest.fixture()
def flow(request, app_frontend: "FrontendPage", current_server: str, browser, uninstall_packages):  # noqa: F811
    """Ana's dataflow, the one a test names or Rainfall's, with Flood tools in
    her account and in no catalog."""
    def in_the_catalog(action: str, **more) -> None:
        api_json(f"{current_server}/api/testing/catalog-package", "unused", method="POST", timeout=60.0,
                 payload={"action": action, "dirName": FLOOD_TOOLS, **more})

    shared = Dataflow(app_frontend.base_url, current_server, browser, "link_package")
    try:
        shared.ana = shared.person(shared.owner, "Ana", spec=getattr(request, "param", _anas_dataflow)())
        token = shared.tokens[shared.owner]
        # Her account takes it from the shared catalog, which then lacks it.
        in_the_catalog("plant", files=_flood_tools())
        try:
            uninstall_packages(token, FLOOD_TOOLS)
            api_json(f"{current_server}/api/packages/projects/{shared.project_id}/install", token, method="POST",
                     payload={"dirName": FLOOD_TOOLS}, timeout=60.0)
        finally:
            in_the_catalog("remove")
        yield shared
    finally:
        shared.close()


def _header(page, node_id: str):
    return node_locator(page, node_id).locator(".curio-node-header")


def test_someone_with_only_the_link_gets_a_package_nodes_stored_result_or_what_it_needs(flow):
    ana = flow.ana
    flow.open(ana, "owner", NODES)
    run_all_and_wait(ana, timeout_ms=180000)
    _wait_for_output(ana, BELOW, "<<below 15.0>>", "After Ana's Run All")
    made = {node_id: ana.evaluate(_OUTPUT_ARTIFACT_JS, node_id) for node_id in NODES}
    assert all(made.values()), f"a node shows no result after Ana's Run All: {made}"

    bob = flow.person(flow.editor, "Bob")
    held = api_json(f"{flow.backend}/api/packages", flow.tokens[flow.editor])["packages"]
    assert FLOOD_TOOLS not in {row["dirName"] for row in held}, "Bob's account has Ana's package"
    flow.open(bob, "watcher", NODES)
    _wait_for_output(bob, DEPTH, made[DEPTH], "Ana's dataflow, opened from its link")

    # 1. Nothing changed: Run this node shows him the stored result.
    play = node_locator(bob, DEPTH).locator(PLAY)
    expect(play).to_have_count(1)
    # Its tooltip is its name alone, with nothing of a Shift+click.
    expect(play).to_have_attribute("data-tooltip", play.get_attribute("aria-label"))
    runs = SandboxRuns(bob)
    for again in (False, True):
        _run_this_node(bob, DEPTH, again=again)
        shown = read_node_output_text(bob, DEPTH)
        assert REUSED in shown and "same code, inputs and datasets." in shown and made[DEPTH] in shown, shown
        assert "Shift+click" not in shown and "<<depth" not in shown, shown
    assert runs.stop() == [], "Bob's Run this node computed a node"

    # 2. He changes the widget above it, and runs every node.
    _set_number(bob, RAIN, "Hours", 6)
    runs = SandboxRuns(bob)
    run_all_and_wait(bob, timeout_ms=180000)
    depth = node_locator(bob, DEPTH)
    words = depth.locator("[data-curio-missing-module]")
    expect(words).to_have_text(NEEDS, timeout=30000)
    expect(words.locator("strong")).to_have_text("Flood tools")
    expect(_header(bob, DEPTH)).to_contain_text("Needs a package")
    expect(_header(bob, DEPTH)).not_to_contain_text(re.compile("Done|Error"))
    expect(depth.locator('[data-tooltip="Executed"]')).to_have_count(0)
    shown = read_node_output_text(bob, DEPTH)
    assert made[DEPTH] in shown, f"Depth's last result went: {shown!r}"
    expect(_header(bob, BELOW)).to_contain_text("Not run")
    expect(_header(bob, BELOW)).not_to_contain_text(re.compile("Done|Error"))
    expect(bob.get_by_test_id(f"node-outcome-{BELOW}")).to_contain_text(NOT_RUN)
    assert runs.stop() == [RAIN], "only the node Bob changed has code to run for him"

    # 3. The widget as it was: every node shows what Ana's run made.
    _set_number(bob, RAIN, "Hours", 3)
    runs = SandboxRuns(bob)
    run_all_and_wait(bob, timeout_ms=180000)
    expect(words).to_have_count(0, timeout=30000)
    for node_id in NODES:
        _wait_for_output(bob, node_id, made[node_id], "After Bob set the hours back")
        expect(_header(bob, node_id)).to_contain_text("Done")
    assert runs.stop() == [], "with the hours as they were, Bob's Run All computed a node"


@pytest.mark.parametrize("flow", [_anas_wells], indirect=True, ids=["an-autark-loader"])
def test_someone_with_only_the_link_gets_the_stored_results_below_a_loader_the_page_compiles(flow):
    ana, nodes = flow.ana, (LOADER, DEPTH, BELOW)
    flow.open(ana, "owner", nodes)
    run_all_and_wait(ana, timeout_ms=180000)
    _wait_for_output(ana, BELOW, "<<below 15.0>>", "After Ana's Run All")
    made = {node_id: ana.evaluate(_OUTPUT_ARTIFACT_JS, node_id) for node_id in nodes}
    assert all(made.values()), f"a node shows no result after Ana's Run All: {made}"

    bob = flow.person(flow.editor, "Bob")
    flow.open(bob, "watcher", nodes)
    _wait_for_output(bob, DEPTH, made[DEPTH], "Ana's dataflow, opened from its link")

    # Nothing changed: Run All shows him each stored result, the wells' too.
    runs = SandboxRuns(bob, javascript=True)
    run_all_and_wait(bob, timeout_ms=180000)
    for node_id in (DEPTH, BELOW):
        _wait_for_output(bob, node_id, REUSED, "After Bob's Run All, with nothing changed")
        assert made[node_id] in read_node_output_text(bob, node_id)
    expect(_header(bob, LOADER)).to_contain_text("Done")
    assert bob.evaluate(_INPUT_JS, DEPTH) == made[LOADER], "Depth reads other wells than those Ana's run loaded"
    assert runs.stop() == [], "with nothing changed, Bob's Run All computed a node"

    # Opened again, his page holds no wells yet: a Shift+click loads them once more, as they were.
    flow.open(bob, "watcher", nodes)
    _wait_for_output(bob, DEPTH, made[DEPTH], "The dataflow, opened from its link again")
    runs = SandboxRuns(bob, javascript=True)
    with bob.expect_response(
        lambda reply: reply.request.method == "POST" and reply.url.endswith("/processJavaScriptCode"), timeout=180000,
    ) as loaded:
        play_node(bob, LOADER, again=True)
    assert loaded.value.ok, f"the loader's run was refused: {loaded.value.status}"
    wait_for_run_guard_released(bob, timeout_ms=180000)
    wait_for_node_done(bob, LOADER, node_type="autk-grammar", timeout_ms=60000)
    assert bob.evaluate(_INPUT_JS, DEPTH) not in (None, made[LOADER]), "the Shift+click loaded no wells"

    _run_this_node(bob, DEPTH)
    shown = read_node_output_text(bob, DEPTH)
    assert REUSED in shown and made[DEPTH] in shown, f"below wells loaded again as they were, Depth shows {shown!r}"
    assert runs.stop() == [LOADER], "Run this node on Depth computed a node"


#: What Depth may need, and how Bob gets it: the kind of the package, its name,
#: where it is to be had (``missingModule``), and words only that case says.
CASES = [
    ("node", "Flood tools", "owner", "export the package for you to import"),
    ("model", "SAM 3", "owner", "export the model for you to import"),
    ("node", "Flood tools", "guest", "every guest shares one account"),
    ("node", "Flood tools", "catalog", "Add it on the Node Catalog page"),
    ("model", "SAM 3", "catalog", "Add it on the Model Catalog page"),
]
#: A node's output box: how tall its content is, how much of it shows, and
#: whether the box ends inside the node.
_OUTPUT_BOX_JS = """(id) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const box = node.querySelector("[data-curio-node-output]");
    return {
        needs: box.scrollHeight, shows: box.clientHeight,
        inside: box.getBoundingClientRect().bottom <= node.getBoundingClientRect().bottom + 1,
    };
}"""


def test_a_node_of_the_usual_size_shows_all_it_says_of_its_package_in_the_pages_font(flow):
    """The server's answers are made up here, one to a case: the words, and how
    they show, are the page's."""
    bob = flow.person(flow.editor, "Bob")
    flow.open(bob, "watcher", NODES)
    answers = {
        node_id: {"stdout": [], "stderr": "", "output": {"path": f"1789193389280_{node_id}", "dataType": "float"}}
        for node_id in (RAIN, DEPTH)
    }

    def answer(route) -> None:
        node_id = json.loads(route.request.post_data or "{}").get("nodeId")
        route.fulfill(status=200, content_type="application/json", body=json.dumps(answers[node_id]))

    bob.route("**/processPythonCode", answer)
    drawn = _DrawnFonts(bob)
    failures: list[str] = []
    try:
        # A result first, which stays above the words, as after a run that worked.
        _run_this_node(bob, DEPTH)
        frame_nodes(bob, [DEPTH])
        _fonts_settled(bob)
        words = node_locator(bob, DEPTH).locator("[data-curio-missing-module]")
        for kind, name, whose, says in CASES:
            answers[DEPTH] = {
                "stdout": [], "stderr": "", "output": {"path": "", "dataType": ""},
                "missingModule": {
                    "module": "", "distribution": None, "installable": False, "reason": "package-needed", "detail": None,
                    "package": {"id": _package_id(FLOOD_TOOLS), "kind": kind, "name": name},
                    "why": "changed", "from": whose,
                },
            }
            play_node(bob, DEPTH)
            expect(words).to_contain_text(says, timeout=30000)
            expect(words.get_by_role("button")).to_have_count(1 if whose == "catalog" else 0)
            case = f"what Depth says of {name}, from the {whose}"
            box = bob.evaluate(_OUTPUT_BOX_JS, DEPTH)
            if box["needs"] > box["shows"] + 1 or not box["inside"]:
                failures.append(f"{case}: it is cut, {box}")
            _check_surface(bob, drawn, case, f'.react-flow__node[data-id="{DEPTH}"] [data-curio-node-output]', failures)
    finally:
        drawn.detach()
        end_routes(bob)
    assert not failures, "\n".join(failures)

"""Playwright E2E: an Autark node that only loads data, and what is below it,
for someone whose runs are the page's: a person with only the dataflow's link,
and whoever opens one of Curio's.

Ana's dataflow holds Wells, the loader; Depth, a node of her package Flood
tools, below it; and Depth doubled below that. She ran it. Bob opens it from
its link, as in test_link_package_nodes_e2e.py, whose package and accounts
these are. The page compiles the loader's document with its own bundle, whose
text is never the server's.

With nothing changed, his Run All shows the stored result of each node and asks
the sandbox for nothing. Once a Shift+click loaded the wells again, Depth still
shows its stored result.

Curio's dataflow loads the streets of a shipped file, as those Curio ships do.
Curio's account ran it, as a deploy does. The Run All of an account, which
joins no room there, and that of a hosted guest use its results.

Nothing here draws a map, but a file that names Autark runs on the GPU runner
(runner_split.py), where the stack has one backend process. The tests of
test_link_package_nodes_e2e.py run on stacks of two.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_link_autark_loader_e2e.py -v
"""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

from .test_link_package_nodes_e2e import (  # noqa: F401 - flow is a fixture of this test
    BELOW,
    BELOW_CODE,
    DEPTH,
    DEPTH_CODE,
    FLOOD_TOOLS,
    PYTHON,
    _header,
    flow,
)
from .test_package_roundtrip_e2e import uninstall_packages  # noqa: F401 - a fixture flow takes
from .test_run_all_reuse_e2e import REUSED, _ran_as_curio, _run_this_node, _wait_for_output
from .test_saved_package_nodes_e2e import _edge, _node, _package_id, _spec
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    SandboxRuns,
    node_locator,
    play_node,
    read_node_output_text,
    run_all_and_wait,
    stub_db_login,
    wait_for_node_done,
    wait_for_run_guard_released,
)

pytestmark = pytest.mark.accounts

LOADER = "link-wells"
#: An Autark document that only loads data, its rows in it. Python reads its one table as a list of one.
WELLS = {"data": [{"type": "geojson", "outputTableName": "wells", "geojsonObject": {
    "type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-87.64, 41.87]}, "properties": {"well": 1}},
    ],
}}]}
#: The output a node reads on its canvas.
_INPUT_JS = "(id) => window.__curio_reactFlow.getNodes().find((n) => n.id === id).data.input?.path"


def _anas_wells() -> dict:
    return _spec("Wells, from their link", [
        _node(LOADER, "curio.builtin/autk-grammar", "Wells", (0, 0), json.dumps(WELLS, indent=2)),
        _node(DEPTH, f"{_package_id(FLOOD_TOOLS)}/depth", "Depth", (650, 0),
              DEPTH_CODE.replace("depth(input_0)", "depth(30 * len(input_0))")),
        _node(BELOW, PYTHON, "Depth doubled", (1300, 0), BELOW_CODE),
    ], [_edge(LOADER, DEPTH), _edge(DEPTH, BELOW)], packages=[FLOOD_TOOLS])


@pytest.mark.parametrize("flow", [_anas_wells], indirect=True, ids=["an-autark-loader"])
def test_someone_with_only_the_link_gets_the_stored_results_below_a_loader_the_page_compiles(flow):  # noqa: F811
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


#: Streets Curio ships, in the shape its own examples load them.
STREETS = {"data": [{
    "type": "osm", "pbfFileUrl": "docs/examples/data/lower_mnt.osm.pbf", "outputTableName": "wall_st",
    "queryArea": {"bbox": [-74.0128, 40.7012, -74.0062, 40.7093]}, "autoLoadLayers": {"layers": ["roads"]},
}]}


@pytest.mark.parametrize("who", ["an-account", "a-hosted-guest"])
def test_a_run_all_on_one_of_curios_uses_the_streets_it_loaded(app_frontend, current_server: str, page, who: str):
    dataflow, made = _ran_as_curio(current_server, "Curio's streets", _spec("Curio's streets", [
        _node(LOADER, "curio.builtin/autk-grammar", "Streets", (0, 0), json.dumps(STREETS, indent=2)),
        _node(BELOW, PYTHON, "Tables", (650, 0), "print(f'<<{len(input_0)}>>')\nreturn len(input_0)"),
    ], [_edge(LOADER, BELOW)]))
    if who == "an-account":
        stub_db_login(page, frontend_url=app_frontend.base_url, backend_url=current_server,
                      username="curios_streets_bob", name="Bob")
    page.goto(f"{app_frontend.base_url}/dataflow/{dataflow}")
    expect(page.get_by_test_id("curios-message")).to_be_visible(timeout=60000)
    node_locator(page, LOADER).wait_for(state="visible", timeout=45000)
    _wait_for_output(page, BELOW, made[BELOW], "Curio's dataflow, opened")

    runs = SandboxRuns(page, javascript=True)
    run_all_and_wait(page, timeout_ms=180000)

    _wait_for_output(page, BELOW, REUSED, "After the Run All, with nothing changed")
    assert page.evaluate(_INPUT_JS, BELOW) == made[LOADER], "the node below reads other streets than Curio's"
    assert runs.stop() == [], "with nothing changed, the Run All computed a node"

"""Playwright E2E: a node saved as a package node works as the node it came from.

**Save as package node** makes a node of a person's own package from one node of
a canvas. The copy is all of that node, on the canvas it was saved from, on one
it is dragged to, and for whoever the dataflow is shared with:

1. A Simple View, a Data Pool, a Data Summary, a Map Editor, a Note and a
   JavaScript node are saved, then the dataflow runs: each copy draws or hands on
   what the built-in one does. The Note's and the pool's tiles, dragged from the
   Packages palette, do too, and so does every copy once the dataflow is opened
   again. Each tile has the icon of the node it is a copy of.
2. A Spatial Join is saved into a package of its own: its code still finds the
   functions of the package it came from.
3. An agent sees the picture of a saved chart, and selects in it.
4. Someone the dataflow is shared with, whose account has none of its owner's
   packages, sees her chart drawn, with Play. Play on her Python copy shows
   them the result it has stored.
5. A node from a newer version of a package than the account has says to update
   that package, and draws once it is updated, on the page as it is.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_saved_package_nodes_e2e.py -v
"""

from __future__ import annotations

import json
import re
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

import pytest
from playwright.sync_api import expect

from .test_agent_view_pictures_e2e import look, send, the_picture_sent
from .test_agent_view_select_e2e import (
    CHART_SPEC,
    HEIGHTS,
    TALLEST,
    Dataflow,
    _producer_code,
    open_chat,
    select_tail,
    wait_for_lit,
)
from .test_package_roundtrip_e2e import (
    _expand_package,
    _package_anchor,
    _save_into_package,
    _template_row,
    uninstall_packages,  # noqa: F401 - a fixture of these tests
)
from .test_widget_tags_e2e import _open_tab
from .utils import (
    REPO_ROOT,
    api_json,
    assert_vega_canvas_rendered,
    canvas_node_type,
    close_tools_palette,
    connect_nodes,
    dismiss_toasts,
    drag_to_canvas,
    node_locator,
    open_tools_palette,
    play_node_and_wait_for_its_run,
    read_node_output_text,
    require_owner_view,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
    script_agent_replies,
    set_canvas_zoom,
    stub_db_login,
    stub_login_and_enter_workflow,
    wait_for_changes_kept,
    wait_for_dataflow_open,
    wait_for_drawer_closed,
    zoom_in_on,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

FRAMES = "saved-package-nodes"
PLAY = "svg.fa-circle-play"

TREES_CODE = 'import pandas as pd\n\nreturn pd.DataFrame({"species": ["oak", "elm"], "height": [12, 9]})\n'
BUILDINGS_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import Point\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    '    {"building_id": [1, 2, 3]},\n'
    "    geometry=[Point(0.4, 0.4), Point(0.6, 0.6), Point(5.5, 5.5)],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)
BLOCKS_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    '    {"block": ["west", "east"]}, geometry=[box(0, 0, 1, 1), box(5, 5, 6, 6)], crs="EPSG:4326",\n'
    ")\n"
)


def _node(node_id: str, node_type: str, title: str, at: tuple[int, int], content: str = "") -> dict:
    return {
        "id": node_id, "type": node_type, "title": title, "x": at[0], "y": at[1], "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _edge(source: str, target: str, handle: str = "in") -> dict:
    return {
        "id": f"reactflow__edge-{source}out-{target}{handle}",
        "source": source, "sourceHandle": "out", "target": target, "targetHandle": handle,
    }


def _spec(name: str, nodes: list[dict], edges: list[dict], **more) -> dict:
    return {"dataflow": {
        "name": name, "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": nodes, "edges": edges, **more,
    }}


def _package_id(dir_name: str) -> str:
    return dir_name.rsplit("@", 1)[0]


def _is_of_the_package(page, node_id: str, dir_name: str, *, timeout_s: float = 10) -> None:
    """The canvas's own node is the copy once it is saved."""
    deadline = time.monotonic() + timeout_s
    prefix = f"{_package_id(dir_name)}/"
    while not str(canvas_node_type(page, node_id)).startswith(prefix) and time.monotonic() < deadline:
        page.wait_for_timeout(200)
    now = canvas_node_type(page, node_id)
    assert str(now).startswith(prefix), f"{node_id} was saved into {dir_name} and is still a {now}"


def _print_problems(page, node_id: str, needles, *, timeout_s: float = 15) -> list[str]:
    """What *node_id* should have printed in its last run, and did not."""
    deadline = time.monotonic() + timeout_s
    said = read_node_output_text(page, node_id)
    while not all(needle in said for needle in needles) and time.monotonic() < deadline:
        page.wait_for_timeout(250)
        said = read_node_output_text(page, node_id)
    return [f"{node_id} never printed {needle!r}: it says {said[:300]!r}" for needle in needles if needle not in said]


# ---------------------------------------------------------------------------
# 1. Each kind of node with something of its own to draw or to hand on
# ---------------------------------------------------------------------------

TREES, BUILDINGS, READER = "saved-trees", "saved-buildings", "saved-reader"
VIEW, POOL, SUMMARY, EDITS, NOTE, JS = (
    "saved-view", "saved-pool", "saved-summary", "saved-edits", "saved-note", "saved-js",
)
COPIES = "E2E Copies"
#: No title is part of another: a tile of the palette is found by it.
POOL_TITLE, NOTE_TITLE = "Tree pool", "Field note"
NOTE_TEXT = "Checked on site in May"

SUMMARY_CODE = Path(REPO_ROOT, "packages", "curio.builtin@1", "sources", "data-summary.py").read_text(encoding="utf-8")
EDITS_CODE = (
    'return curio_edit_features(input_0, [\n'
    '    {"op": "remove", "ids": [2]},\n'
    '], key="building_id", layer="input_0")\n'
)
JS_CODE = "return input_0.features.map((feature) => feature.properties.building_id * 10);\n"
READER_CODE = (
    "print(f\"<<pool {input_0['species'].tolist()}>>\")\n"
    "print(f\"<<edits {input_1['building_id'].tolist()}>>\")\n"
    'print(f"<<js {list(input_2)}>>")\n'
    "return input_0\n"
)
#: What the copies hand on, as the reader prints it.
HANDED_ON = ("<<pool ['oak', 'elm']>>", "<<edits [1, 3]>>", "<<js [10, 20, 30]>>")
#: What each copy draws: an element of the node, and its words.
DRAWS = {
    VIEW: ("tbody tr", "oak"),
    POOL: ("tbody tr", "oak"),
    SUMMARY: ('[data-curio-summary-scroll="describe"]', "species"),
    EDITS: ('li[data-edit-op="remove"]', "Remove building_id 2"),
    NOTE: ('[role="note"]', NOTE_TEXT),
}
#: The icon each built-in node's manifest entry names, by its template.
ICONS = {
    template["id"]: template["iconRef"].split(":")[1]
    for template in json.loads(
        Path(REPO_ROOT, "packages", "curio.builtin@1", "manifest.json").read_text(encoding="utf-8")
    )["templates"]
}
#: Where the grid's columns and rows start. At ZOOM all of it shows, the two
#: nodes dropped into its last column among it.
COLUMNS, ROWS, ZOOM = (400, 1050, 1700, 2350), (200, 650, 1100, 1550), 0.35


def _every_kind() -> dict:
    left, middle, right, last = COLUMNS
    first, second, third, fourth = ROWS
    return _spec("A copy of each kind of node", [
        _node(TREES, "curio.builtin/data-loading", "Trees", (left, first), TREES_CODE),
        _node(BUILDINGS, "curio.builtin/data-loading", "Buildings", (left, second), BUILDINGS_CODE),
        _node(NOTE, "curio.builtin/note", NOTE_TITLE, (left, third), NOTE_TEXT),
        _node(VIEW, "curio.builtin/vis-simple", "Tree rows", (middle, first)),
        _node(POOL, "curio.builtin/data-pool", POOL_TITLE, (middle, second)),
        _node(SUMMARY, "curio.builtin/data-summary", "Tree summary", (middle, third), SUMMARY_CODE),
        _node(JS, "curio.builtin/js-computation", "Building ids", (right, second), JS_CODE),
        _node(EDITS, "curio.builtin/edit-features", "Removed building", (right, third), EDITS_CODE),
        _node(READER, "curio.builtin/python-computation", "What they hand on", (last, first), READER_CODE),
    ], [
        _edge(TREES, VIEW), _edge(TREES, POOL), _edge(TREES, SUMMARY),
        _edge(BUILDINGS, JS), _edge(BUILDINGS, EDITS),
        _edge(POOL, READER), _edge(EDITS, READER, "in_1"), _edge(JS, READER, "in_2"),
    ])


def _draw_problems(page, draws: dict[str, tuple[str, str]], when: str) -> list[str]:
    """What each node of *draws* should show, and does not."""
    problems = []
    for node_id, (selector, words) in draws.items():
        node = node_locator(page, node_id)
        zoom_in_on(page, node_id)
        try:
            expect(node.locator(selector).filter(has_text=words).first).to_be_visible(timeout=15000)
        except AssertionError:
            seen = " ".join(node.inner_text().split())[:200]
            problems.append(f"{when}, {node_id} does not show {words!r}: it reads {seen!r}")
    return problems


def test_a_saved_copy_of_each_kind_of_node_works_as_the_node_does(
    app_frontend: "FrontendPage", current_server: str, page, uninstall_packages,  # noqa: F811
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Copy Author",
        username=f"saved_copies_{uuid.uuid4().hex[:8]}",
        project_name="A copy of each kind of node",
        project_spec=_every_kind(),
    )
    require_owner_view(page)
    node_locator(page, READER).wait_for(state="visible", timeout=45000)
    dismiss_toasts(page)

    copies = (*DRAWS, JS)
    package = _save_into_package(page, copies[0], new_package=COPIES)
    uninstall_packages(session["token"], package)
    for node_id in copies[1:]:
        assert _save_into_package(page, node_id, existing=COPIES) == package
    for node_id in copies:
        _is_of_the_package(page, node_id, package)

    # Every kind is looked at before the test fails, so its message names each
    # one that does not work.
    problems = []
    try:
        run_all_and_wait(page, timeout_ms=120000)
    except AssertionError as exc:
        problems.append(f"Run All did not go through: {exc}")
    problems += _draw_problems(page, DRAWS, "after Run All")
    problems += _print_problems(page, READER, HANDED_ON)
    if node_locator(page, NOTE).locator(PLAY).count():
        problems.append("the copy of the Note, which has nothing to run, has Play")
    assert not problems, "\n".join(problems)
    save_workflow_test_screenshot(page, FRAMES, test_name="copies", sweep_toasts=True)

    # A new one of each, from the palette: the Note opens with the words it was
    # saved with, the pool with nothing until it is connected.
    open_tools_palette(page, "packages")
    tiles = _package_anchor(page, package)
    _expand_package(tiles)
    for title, template in ((POOL_TITLE, "data-pool"), (NOTE_TITLE, "note")):
        expect(_template_row(tiles, title).locator("svg").first).to_have_attribute("data-icon", ICONS[template])
    set_canvas_zoom(page, ZOOM)
    spots = [(round(COLUMNS[-1] * ZOOM), round(row * ZOOM)) for row in ROWS[1:3]]
    new_pool = drag_to_canvas(page, _template_row(tiles, POOL_TITLE), at=spots[0])
    new_note = drag_to_canvas(page, _template_row(tiles, NOTE_TITLE), at=spots[1])
    close_tools_palette(page, "packages")
    set_canvas_zoom(page, ZOOM)
    connect_nodes(page, TREES, new_pool)
    dropped = {new_pool: DRAWS[POOL], new_note: DRAWS[NOTE]}
    problems = _draw_problems(page, dropped, "dragged from the palette")
    assert not problems, "\n".join(problems)

    # The dataflow as the server keeps it.
    save_dataflow(page)
    page.reload()
    require_owner_view(page)
    wait_for_dataflow_open(page)
    node_locator(page, new_note).wait_for(state="visible", timeout=45000)
    # A Map Editor opens on its code; its edits are its Output tab's.
    _open_tab(page, EDITS, "output")
    problems = _draw_problems(page, {**DRAWS, **dropped}, "opened again")
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------------------
# 2. A node whose code calls its package's functions
# ---------------------------------------------------------------------------

POINTS, BLOCKS, JOIN, COUNTS = "saved-points", "saved-blocks", "saved-join", "saved-counts"
JOIN_CODE = (
    "from spatial_join import spatial_join\n"
    "\n"
    'return spatial_join(input_0, input_1, operation="within", output="counts")\n'
)
COUNTS_CODE = (
    "counts = dict(zip(input_0['block'].tolist(), input_0['point_count'].tolist()))\n"
    'print(f"<<counts {counts}>>")\n'
    "return input_0\n"
)


def test_a_saved_spatial_join_still_calls_the_functions_of_the_package_it_came_from(
    app_frontend: "FrontendPage", current_server: str, page, uninstall_packages,  # noqa: F811
):
    page.emulate_media(reduced_motion="reduce")
    name = "A copy of a Spatial Join"
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Join Author",
        username=f"saved_join_{uuid.uuid4().hex[:8]}",
        project_name=name,
        project_spec=_spec(name, [
            _node(POINTS, "curio.builtin/data-loading", "Buildings", (0, 0), BUILDINGS_CODE),
            _node(BLOCKS, "curio.builtin/data-loading", "Blocks", (0, 450), BLOCKS_CODE),
            _node(JOIN, "curio.builtin/spatial-join", "Buildings in each block", (650, 200), JOIN_CODE),
            _node(COUNTS, "curio.builtin/python-computation", "Counts", (1300, 200), COUNTS_CODE),
        ], [_edge(POINTS, JOIN), _edge(BLOCKS, JOIN, "in_1"), _edge(JOIN, COUNTS)]),
    )
    require_owner_view(page)
    node_locator(page, COUNTS).wait_for(state="visible", timeout=45000)
    dismiss_toasts(page)

    package = _save_into_package(page, JOIN, new_package="E2E Joins")
    uninstall_packages(session["token"], package)
    _is_of_the_package(page, JOIN, package)

    run_all_and_wait(page, timeout_ms=120000)
    problems = _print_problems(page, COUNTS, ["<<counts {'west': 2, 'east': 1}>>"])
    assert not problems, f"{problems}; the join's copy says {read_node_output_text(page, JOIN)!r}"


# ---------------------------------------------------------------------------
# 3 and 4. A saved chart: for an agent, and for whoever it is shared with
# ---------------------------------------------------------------------------

HEIGHTS_OF, CHART, TALL = "saved-heights", "saved-chart", "saved-tall"
TALL_CODE = "print(f\"<<tall {int((input_0['height_m'] > 300).sum())}>>\")\nreturn input_0\n"


def _heights(name: str, *, shared: bool = False) -> dict:
    """Thirty buildings and the chart of their heights. *shared*, the dataflow
    is saved with the buildings, which it opens with for everyone, and has a
    Python node of them."""
    buildings = _node(HEIGHTS_OF, "curio.builtin/data-loading", "Buildings", (0, 0), _producer_code(0))
    nodes = [buildings, _node(CHART, "curio.builtin/vis-vega", "Building heights", (650, 0), CHART_SPEC)]
    edges = [_edge(HEIGHTS_OF, CHART)]
    if shared:
        buildings["saveOutputDataset"] = True
        nodes.append(_node(TALL, "curio.builtin/python-computation", "Tall buildings", (650, 450), TALL_CODE))
        edges.append(_edge(HEIGHTS_OF, TALL))
    return _spec(name, nodes, edges)


@pytest.fixture()
def dataflow(app_frontend: "FrontendPage", current_server: str, browser):
    opened = Dataflow(app_frontend.base_url, current_server, browser, "saved_nodes")
    try:
        yield opened
    finally:
        opened.close()


def test_an_agent_sees_a_saved_chart_and_selects_in_it(dataflow, uninstall_packages):  # noqa: F811
    ana = dataflow.person(dataflow.owner, "Ana", spec=_heights("An agent and a saved chart"))
    dataflow.attach_agent()
    dataflow.open(ana, "owner", (HEIGHTS_OF, CHART))
    package = _save_into_package(ana, CHART, new_package="E2E Charts")
    uninstall_packages(dataflow.tokens[dataflow.owner], package)
    _is_of_the_package(ana, CHART, package)
    run_all_and_wait(ana, timeout_ms=120000)
    wait_for_lit(ana, CHART, list(HEIGHTS), [], "the saved chart, before anything was selected")
    wait_for_changes_kept(ana)

    # The View Analyst asks for the chart's picture, and its model is shown it.
    seen = "The tallest building has 390 m."
    script_agent_replies(dataflow.backend, look(CHART), seen, dataflow=dataflow.project_id,
                         native_tools=True, pictures=True)
    panel = open_chat(ana)
    send(panel, "How tall is the tallest building?")
    expect(panel.get_by_text(seen, exact=True).first).to_be_visible(timeout=60000)
    the_picture_sent(dataflow)

    # It selects the 20 tallest, and the chart lights them.
    top = {"nodeId": CHART, "top": {"column": "height_m", "n": 20, "order": "largest"}}
    panel = dataflow.ask(ana, "Select the 20 tallest buildings in the chart.", select_tail(top),
                         "I selected the 20 tallest buildings for everyone in this dataflow.")
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    expect(card).to_be_visible(timeout=60000)
    expect(card.get_by_text(re.compile(r"^Selected 20 buildings in "))).to_be_visible(timeout=10000)
    wait_for_lit(ana, CHART, list(HEIGHTS), TALLEST, "the saved chart, after the agent's selection")


def test_a_shared_dataflows_saved_chart_draws_for_someone_without_its_package(
    dataflow, uninstall_packages,  # noqa: F811
):
    nodes = (HEIGHTS_OF, CHART, TALL)
    ana = dataflow.person(dataflow.owner, "Ana", spec=_heights("A shared saved chart", shared=True))
    dataflow.open(ana, "owner", nodes)
    package = _save_into_package(ana, CHART, new_package="E2E Shared")
    uninstall_packages(dataflow.tokens[dataflow.owner], package)
    assert _save_into_package(ana, TALL, existing="E2E Shared") == package
    for node_id in (CHART, TALL):
        _is_of_the_package(ana, node_id, package)
    run_all_and_wait(ana, timeout_ms=120000)
    wait_for_lit(ana, CHART, list(HEIGHTS), [], "the owner's chart")
    kept = [output.get("node_id") for output in save_dataflow(ana).get("outputs") or []]
    assert HEIGHTS_OF in kept, f"the dataflow was saved with the outputs of {kept}, not the buildings"
    # Everyone on a canvas sees the others' pointers: hers is no part of the
    # picture below.
    ana.close()

    # Bob is no editor of it: he has its link alone, and none of her packages.
    bob = dataflow.person(dataflow.editor, "Bob")
    held = api_json(f"{dataflow.backend}/api/packages", dataflow.tokens[dataflow.editor])["packages"]
    assert package not in {row["dirName"] for row in held}, "Bob's account has the owner's package"
    dataflow.open(bob, "watcher", nodes)

    wait_for_lit(bob, CHART, list(HEIGHTS), [], "the chart as it opens for Bob")
    for node_id in (CHART, TALL):
        expect(node_locator(bob, node_id).locator(PLAY)).to_have_count(1)
    save_node_closeup(bob, FRAMES, CHART, test_name="shared-chart", still=True, sweep_toasts=True)

    ended = play_node_and_wait_for_its_run(bob, CHART, node_type="vis-vega", timeout_ms=60000)
    assert ended == "done", f"Bob's Play of the chart ended in {ended}"
    wait_for_lit(bob, CHART, list(HEIGHTS), [], "the chart Bob played")

    # Her code runs for her alone: his Play shows what it made for her, and
    # prints nothing.
    ended = play_node_and_wait_for_its_run(bob, TALL, node_type="python-computation", timeout_ms=60000)
    said = read_node_output_text(bob, TALL)
    assert ended == "done", f"Bob's Play of the Python copy ended in {ended}: it says {said!r}"
    assert "Reused the result of" in said and "<<tall" not in said, said


# ---------------------------------------------------------------------------
# 5. A node its package is too old for
# ---------------------------------------------------------------------------

TREE_CHARTS = "test.tree-charts@1"
TREE_CHARTS_NAME = "Tree Charts"
TREE_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": "bar",
    "encoding": {
        "x": {"field": "species", "type": "nominal"},
        "y": {"field": "height", "type": "quantitative"},
    },
}, indent=2)
CARD = '[data-testid="unresolved-node"]'
NODE_DRAWER = '[data-curio-node-catalog-drawer="true"]'


def _tree_charts(version: str) -> dict[str, str]:
    """The files of the package at *version*: 1.1.0 is the first with its chart."""
    ports = [{"cardinality": "1", "types": ["DATAFRAME"]}]
    count = {
        "id": "count-trees", "label": "Count trees", "description": "The number of rows of a table of trees.",
        "category": "computation", "engine": "python", "editor": "code", "behavior": "code",
        "hasCode": True, "hasWidgets": False, "hasGrammar": False, "icon": None,
        "inputPorts": ports, "outputPorts": [{"cardinality": "1", "types": ["LIST"]}],
        "source": "sources/count-trees.py",
    }
    heights = {
        "id": "tree-heights", "label": "Tree heights", "description": "A bar for the height of each tree.",
        "category": "vis_grammar", "engine": "python", "editor": "grammar", "behavior": "vega",
        "grammarId": "vega-lite", "starterIsContent": True, "view": {"keyFields": ["/params/*/select/fields"]},
        "hasCode": False, "hasWidgets": False, "hasGrammar": True, "icon": None,
        "inputPorts": ports, "outputPorts": ports, "source": "sources/tree-heights.vl.json",
    }
    newer = version != "1.0.0"
    manifest = {
        "$schema": "https://raw.githubusercontent.com/urban-toolkit/curio/main/docs/schemas/node-package.v4.json",
        "id": _package_id(TREE_CHARTS), "name": TREE_CHARTS_NAME, "version": version,
        "description": "Test package: its chart came with version 1.1.0.",
        "publisher": "Curio tests", "license": "MIT", "permissions": [], "createdAt": "2026-12-01T12:00:00Z",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
        "dependencies": {"js": {}, "packages": {}, "python": {}},
        "templates": [count, heights] if newer else [count],
    }
    return {
        "manifest.json": json.dumps(manifest, indent=2),
        "sources/count-trees.py": "return [len(input_0)]\n",
        **({"sources/tree-heights.vl.json": TREE_SPEC} if newer else {}),
    }


@contextmanager
def _tree_charts_in_the_catalog(backend: str) -> Iterator:
    """A call that puts the package in the shared catalog at a version, and the
    package taken out at the end: one left there moves the Node Catalog's frames
    of the tests that follow on this backend."""
    def post(action: str, **more) -> None:
        api_json(f"{backend}/api/testing/catalog-package", "unused", method="POST", timeout=60.0,
                 payload={"action": action, "dirName": TREE_CHARTS, **more})

    try:
        yield lambda version: post("plant", files=_tree_charts(version))
    finally:
        post("remove")


def test_a_node_its_package_is_too_old_for_says_to_update_it_and_draws_once_it_is(
    app_frontend: "FrontendPage", current_server: str, page, uninstall_packages,  # noqa: F811
):
    page.emulate_media(reduced_motion="reduce")
    name = "A chart of a newer version"
    login = stub_db_login(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        username=f"outdated_{uuid.uuid4().hex[:8]}", name="Outdated Reader", project_name=name,
        project_spec=_spec(name, [
            _node(TREES, "curio.builtin/data-loading", "Trees", (0, 0), TREES_CODE),
            _node(CHART, f"{_package_id(TREE_CHARTS)}/tree-heights", "Tree heights", (650, 0), TREE_SPEC),
        ], [_edge(TREES, CHART)], packages=[TREE_CHARTS]),
    )
    token, project = login["token"], login["project"]["id"]
    with _tree_charts_in_the_catalog(current_server) as plant:
        plant("1.0.0")
        uninstall_packages(token, TREE_CHARTS)
        api_json(f"{current_server}/api/packages/projects/{project}/install", token, method="POST",
                 payload={"dirName": TREE_CHARTS}, timeout=60.0)
        # A copy its account changed is that account's own: a newer version in
        # the catalog replaces it on Update alone.
        api_json(f"{current_server}/api/packages/{TREE_CHARTS}", token, method="PATCH",
                 payload={"description": "Our street trees."})
        plant("1.1.0")

        page.goto(f"{app_frontend.base_url}/dataflow/{project}")
        require_owner_view(page)
        card = node_locator(page, CHART).locator(CARD)
        expect(card).to_contain_text("Outdated node package", timeout=45000)
        expect(card).to_contain_text(
            f"This node needs a newer version of {TREE_CHARTS_NAME} than the one in your account.")
        save_node_closeup(page, FRAMES, CHART, test_name="outdated", sweep_toasts=True)

        # Its button opens the Node Catalog on that package, which offers the
        # update.
        card.get_by_role("button", name=re.compile(rf"^Update {TREE_CHARTS_NAME}")).click()
        drawer = page.locator(NODE_DRAWER)
        row = drawer.locator(f'article[data-pkg-dir="{TREE_CHARTS}"]')
        expect(row).to_contain_text("Update to 1.1.0", timeout=20000)
        row.get_by_role("button", name="Update", exact=True).click()
        review = page.locator('[data-curio-add-review="true"]')
        review.get_by_role("button", name="Update", exact=True).click(timeout=20000)

        # The node is the chart, on the page as it is.
        expect(node_locator(page, CHART).locator(PLAY)).to_have_count(1, timeout=60000)
        expect(card).to_have_count(0)
        drawer.locator("header").get_by_role("button", name="Close Node Catalog drawer").click()
        wait_for_drawer_closed(page, NODE_DRAWER)
        dismiss_toasts(page)
        run_all_and_wait(page, timeout_ms=120000)
        assert_vega_canvas_rendered(page, CHART)

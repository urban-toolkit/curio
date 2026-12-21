"""Playwright E2E: dragging a scenario into another project (#662).

A source project holds a loader feeding a Python node that scales a column,
and an Autark map of the result. The Python node is the scenario "Twice as
tall": the loader is its shared context, and the map its shared outcome. Then,
in a second project:

1. Drag the scenario from the Scenario Catalog drawer onto the canvas. It
   arrives in the copy of its set, collapsed, where it was dropped; its
   context arrives as a Data Loading node reading a copy of the loader's
   saved output, in the set's shared context, collapsed too; the map, every
   input of which came, lands in the set's shared outcomes; the scaled node,
   which stands for the map, and that loader show the source's results, with
   nothing run.
2. Run scenario runs its own node and reuses the copied context. Expanded, the
   map is drawn.
3. The source runs again with other data: its own saved output changes, the
   copy in the second project does not.
4. The copied loader is replaced by a node of the second project, wired to the
   scenario's node. Run scenario runs that node, and the scenario reads its
   output. The page draws no animation frame until the loader is framed, so
   the canvas's own fit of the dataflow it opens lands after the framing, as
   it can on a loaded runner, and zooms out.

A second test drops a scenario whose lever needs ``curio.weather`` into a
project without it: the package is added. One whose package is in no catalog
is refused, naming it, and adds nothing.

A third drops a scenario into an empty dataflow near the canvas's right edge,
where its box hangs past the edge: once the view stops moving, the box is in
sight (#769).

A fourth drops a scenario from a project saved but never run, so its context
has no saved output: the drop runs that context on the server, in its own
project, and then brings it, with nothing run by the page. Run scenario then
runs the lever on the context it brought.

The first runs an Autark node, which needs WebGPU: without an adapter it
fails.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_scenario_drop_e2e.py -v
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect

from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

import pytest

from .utils import (
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    dismiss_toasts,
    close_scenario_drawer,
    frame_nodes,
    node_locator,
    open_in_project_tab,
    play_node,
    read_node_error_text,
    require_owner_view,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_dataflow_and_settle_header,
    save_workflow_test_screenshot,
    scenario_card_button,
    set_node_code,
    settled_viewport,
    stub_login_and_enter_workflow,
    wait_for_drawer_closed,
    wait_for_node_run_to_end,
    wait_for_node_settled,
    wait_for_run_guard_released,
    watch_node_run,
)
from .utils.canvas_authoring import CANVAS_DROP_TARGET, _DRAG_TO_CANVAS_JS, connect_nodes

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

LOADER = "src-load"
SCALE = "src-scale"
MAP = "src-map"
OWN = "own-grid"
SCENARIO = "tall"


def _grid_code(scale: int) -> str:
    """A 10 x 10 grid of cells over Chicago, each with its own value, so the
    map draws many colours (``assert_autark_map_drawn`` wants more than 8)."""
    return (
        "import geopandas as gpd\n"
        "from shapely.geometry import box\n"
        "\n"
        "cells, pop = [], []\n"
        "for i in range(10):\n"
        "    for j in range(10):\n"
        "        x, y = -87.70 + 0.006 * i, 41.86 + 0.006 * j\n"
        "        cells.append(box(x, y, x + 0.005, y + 0.005))\n"
        f"        pop.append((i * 10 + j) * {scale})\n"
        'return gpd.GeoDataFrame({"pop": pop}, geometry=cells, crs="EPSG:4326")\n'
    )


SCALE_CODE = 'gdf = input_0.copy()\ngdf["pop"] = gdf["pop"] * 2\nreturn gdf\n'
MAP_CONTENT = json.dumps({"map": {"layerRefs": [{
    "dataRef": "input_0",
    "getFnv": "pop",
    "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateViridis",
}]}}, indent=2)


def _node(node_id, node_type, x, content, y=0):
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _dataflow(name, nodes, edges=(), scenarios=(), packages=None) -> dict:
    dataflow = {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": list(nodes), "edges": list(edges),
    }
    if scenarios:
        dataflow["scenarios"] = list(scenarios)
    if packages is not None:
        dataflow["packages"] = packages
    return {"dataflow": dataflow}


def _source_spec() -> dict:
    return _dataflow(
        "Shadows",
        [
            _node(LOADER, "curio.builtin/data-loading", 0, _grid_code(1)),
            _node(SCALE, "curio.builtin/python-computation", 645, SCALE_CODE),
            _node(MAP, "curio.builtin/autk-grammar", 1290, MAP_CONTENT),
        ],
        [
            {"id": "e-load-scale", "source": LOADER, "target": SCALE, "sourceHandle": "out", "targetHandle": "in"},
            {"id": "e-scale-map", "source": SCALE, "target": MAP, "sourceHandle": "out", "targetHandle": "in"},
        ],
        [{"id": SCENARIO, "name": "Twice as tall", "color": "#e86a3c", "nodes": [SCALE]}],
    )


def _create_project(server: str, token: str, name: str, spec: dict) -> str:
    created = api_json(f"{server}/api/projects", token, method="POST",
                       payload={"name": name, "spec": spec, "outputs": []})
    return created["id"]


_STORE_NODES_JS = """() => window.__curio_reactFlow.getNodes().map((n) => ({
    id: n.id,
    copiedFrom: (n.data && n.data.copiedFrom) || [],
}))"""


def _copies(page) -> dict[str, str]:
    """``{original id: its copy's id}`` on this canvas."""
    return {n["copiedFrom"][-1]: n["id"] for n in page.evaluate(_STORE_NODES_JS) if n["copiedFrom"]}


def _status(page, node_id: str) -> str | None:
    return node_locator(page, node_id).locator("[data-curio-node-status]").first.get_attribute(
        "data-curio-node-status", timeout=30000,
    )


def _record_python_runs(page):
    """The Python runs that leave the page from now on, as ``(nodeId, input
    path)``, and each run's output path by node. Returns both and a stop."""
    sent: list[tuple[str, str | None]] = []
    outputs: dict[str, str] = {}

    def _request(request) -> None:
        if request.method != "POST" or not request.url.endswith("/processPythonCode"):
            return
        try:
            body = json.loads(request.post_data or "{}")
        except ValueError:
            body = {}
        given = body.get("input") if isinstance(body.get("input"), dict) else {}
        sent.append((str(body.get("nodeId")), given.get("path")))

    def _response(response) -> None:
        if response.request.method != "POST" or not response.url.endswith("/processPythonCode"):
            return
        try:
            body = json.loads(response.request.post_data or "{}")
            output = (response.json() or {}).get("output") or {}
        except Exception:  # noqa: BLE001 - a failed run is reported by its node
            return
        if isinstance(output, dict) and output.get("path"):
            outputs[str(body.get("nodeId"))] = output["path"]

    page.on("request", _request)
    page.on("response", _response)

    def stop() -> None:
        page.remove_listener("request", _request)
        page.remove_listener("response", _response)

    return sent, outputs, stop


def _open_scenario_catalog(page):
    page.get_by_role("button", name="Scenario Catalog").click()
    drawer = page.locator('[data-curio-scenario-catalog-drawer="true"]')
    drawer.wait_for(state="visible", timeout=15000)
    return drawer


def _card(page, project_id: str, scenario_id: str):
    """The scenario's card in the open drawer's Browse all."""
    return page.locator(f'[data-curio-scenario-catalog-drawer="true"] [data-scenario-key="{project_id}/{scenario_id}"]')


def _drag_scenario_onto_canvas(page, project_id: str, scenario_id: str, at=(700.0, 120.0)) -> None:
    """Drag the scenario's card from the open drawer onto the canvas, as
    ``drag_to_canvas`` drags a dataset: dragstart on the card, then dragover
    and drop on the canvas, then dragend. A card drags its scenario alone."""
    _drag_onto_canvas(page, _card(page, project_id, scenario_id), at)


def _drag_onto_canvas(page, source, at=(700.0, 120.0)) -> None:
    """Drag *source*, a scenario's card, onto the canvas."""
    card = source
    card.wait_for(state="visible", timeout=20000)
    pane = page.locator(CANVAS_DROP_TARGET)
    box = pane.bounding_box()
    assert box, f"{CANVAS_DROP_TARGET} has no layout box"
    result = page.evaluate(_DRAG_TO_CANVAS_JS, {
        "source": card.element_handle(),
        "targetSelector": CANVAS_DROP_TARGET,
        "clientX": box["x"] + at[0],
        "clientY": box["y"] + at[1],
    })
    assert result == "ok", f"drag to canvas failed: {result}"


_UNDER_THE_DRAWER_JS = """([x, y]) => {
    const hit = document.elementFromPoint(x, y);
    return !!hit && !!hit.closest('[data-curio-scenario-catalog-drawer="true"]');
}"""

_ON_THE_CARD_JS = """({point: [x, y], key}) => {
    const hit = document.elementFromPoint(x, y);
    const card = hit && hit.closest('[data-scenario-key]');
    return !!card && card.getAttribute('data-scenario-key') === key;
}"""


def _drag_card_with_the_mouse(page, project_id: str, scenario_id: str, at=(300.0, 200.0)) -> None:
    """Drag the scenario's card with the mouse, as a person does. The open
    drawer's scrim lies over the canvas, so the drop lands on the canvas only
    if the drawer lets the drag through while it lasts."""
    card = _card(page, project_id, scenario_id)
    card.wait_for(state="visible", timeout=20000)
    # A toast of an earlier drop can lie over the drawer's cards.
    dismiss_toasts(page)
    # The drawer lists every scenario in the account, the seeded test and
    # shipped dataflows' too, so the card can sit below the window: scroll the
    # drawer to it, as a person does, and press only where the card itself is hit.
    card.scroll_into_view_if_needed()
    card_box = card.bounding_box()
    pane_box = page.locator(CANVAS_DROP_TARGET).bounding_box()
    assert card_box and pane_box, "the card or the canvas has no layout box"
    target = (pane_box["x"] + at[0], pane_box["y"] + at[1])
    assert page.evaluate(_UNDER_THE_DRAWER_JS, list(target)), f"{target} is not under the drawer's scrim"

    # Pressed on its title, the card's own body: its thumbnail opens its details.
    title = card.locator("h3").bounding_box()
    assert title, f"the {scenario_id} card's title has no layout box"
    start = assert_in_view(page, title["x"] + min(40, title["width"] / 2), title["y"] + title["height"] / 2,
                           f"the {scenario_id} card's press point")
    assert page.evaluate(_ON_THE_CARD_JS, {"point": list(start), "key": f"{project_id}/{scenario_id}"}), (
        f"{start} does not hit the {scenario_id} card"
    )
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] - 40, start[1] + 10, steps=6)
    page.locator('[data-curio-scenario-catalog-drawer="true"][data-dragging="true"]').wait_for(
        state="attached", timeout=5000,
    )
    page.mouse.move(*target, steps=12)
    page.mouse.up()


def _toast(page, text: str, timeout: float = 30000):
    toast = page.locator('[aria-label="Notifications"]').get_by_text(text, exact=False)
    toast.first.wait_for(state="visible", timeout=timeout)
    return toast.first.inner_text()


def _run_scenario(page, scenario_id: str) -> None:
    """Run scenario, from the scenario's card in the In project tab. The drawer
    is closed again, so the run's nodes are in sight."""
    open_in_project_tab(page)
    scenario_card_button(page, scenario_id, "Run scenario").click()
    close_scenario_drawer(page)


def _box(page, scenario_id: str):
    return page.get_by_test_id(f"scenario-box-{scenario_id}")


def _saved_spec(server: str, token: str, project_id: str) -> dict:
    return api_json(f"{server}/api/projects/{project_id}", token)["spec"]


def _preview(server: str, token: str, dataset_id: str) -> dict:
    return api_json(f"{server}/api/datasets/{dataset_id}/preview?rowLimit=100", token)


def _rows(preview: dict):
    """What a preview says the dataset holds, without when it was made."""
    return {key: value for key, value in preview.items() if key not in ("updatedAt", "createdAt")}


def _expand(page, scenario_id: str, members: list[str]) -> None:
    frame_nodes(page, members)
    box = _box(page, scenario_id)
    box.wait_for(state="visible", timeout=10000)
    box.dblclick()
    node_locator(page, members[-1]).wait_for(state="visible", timeout=10000)


# Before the app's own scripts, on the page whose path ends with *path* alone:
# keeps every animation frame callback from the page's first script until the
# test lets frames come. The canvas's own fit of the dataflow it opens
# (``useWorkflowOperations``) waits for a frame before its first try, and d3's
# timers, which move React Flow's view, wait for frames too; a browser on a
# loaded GPU runner can go seconds without one. ResizeObserver is left alone, so
# React Flow still measures and shows the nodes, and ``frame_nodes`` needs no
# frame. A callback cancelled once frames come is cancelled where it was sent.
_HOLD_FRAMES_ON_JS = """(path) => {
    if (!window.location.pathname.endsWith(path)) return;
    const request = window.requestAnimationFrame.bind(window);
    const cancel = window.cancelAnimationFrame.bind(window);
    const sent = new Map();
    let held = new Map();
    let nextId = -1;
    window.requestAnimationFrame = (callback) => {
        if (!held) return request(callback);
        const id = nextId--;
        held.set(id, callback);
        return id;
    };
    window.cancelAnimationFrame = (id) => {
        if (held && held.delete(id)) return;
        if (sent.has(id)) {
            cancel(sent.get(id));
            sent.delete(id);
            return;
        }
        cancel(id);
    };
    window.__curioTestLetFramesCome = () => {
        if (!held) return;
        const deferred = [...held];
        held = null;
        deferred.forEach(([id, callback]) => sent.set(id, request(callback)));
    };
}"""

# A frame asked for now: whether it ran tells whether frames are held.
_ASK_FOR_A_FRAME_JS = """() => {
    window.__curioTestFrameRan = false;
    window.requestAnimationFrame(() => { window.__curioTestFrameRan = true; });
}"""

#: Whether React Flow's view is no longer *at*.
_VIEW_MOVED_JS = """(at) => {
    const now = window.__curio_reactFlow.getViewport();
    return now.x !== at.x || now.y !== at.y || now.zoom !== at.zoom;
}"""


def test_a_scenario_dragged_into_another_project_brings_its_results_and_its_own_context(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Scenario Drop",
        username="scenario_drop_e2e",
        project_name="Shadows",
        project_spec=_source_spec(),
    )
    require_owner_view(page)
    token = session["token"]
    source = session["project"]["id"]
    for node_id in (LOADER, SCALE, MAP):
        node_locator(page, node_id).wait_for(state="visible", timeout=45000)
    require_webgpu(page)

    # The source runs and saves: its context and what its shared outcome shows are saved.
    run_all_and_wait(page, timeout_ms=240000)
    status = wait_for_node_settled(page, MAP, node_type="autk-grammar", timeout_ms=120000)
    assert status == "done", read_node_error_text(node_locator(page, MAP))
    save_dataflow(page)
    details = api_json(f"{current_server}/api/scenarios/{source}/{SCENARIO}", token)
    assert [r["nodeId"] for r in details["context"][0]["results"]] == [LOADER], details["context"]
    assert [r["nodeId"] for r in details["outcomes"][0]["results"]] == [SCALE], details["outcomes"]

    # Another project, with a grid of its own.
    target = _create_project(current_server, token, "Elsewhere", _dataflow(
        "Elsewhere", [_node(OWN, "curio.builtin/data-loading", 0, _grid_code(7), y=600)],
    ))
    page.goto(f"{app_frontend.base_url}/dataflow/{target}")
    node_locator(page, OWN).wait_for(state="visible", timeout=45000)

    # 1. Drag the scenario in: nothing runs, and its results are there.
    sent, _outputs, stop = _record_python_runs(page)
    _open_scenario_catalog(page)
    _drag_scenario_onto_canvas(page, source, SCENARIO)
    _toast(page, 'Added "Twice as tall" from Shadows as the scenario set')
    page.keyboard.press("Escape")
    copies = _copies(page)
    assert sorted(copies) == sorted([LOADER, SCALE, MAP]), copies
    loader, scale, map_copy = copies[LOADER], copies[SCALE], copies[MAP]
    assert len({loader, scale, map_copy, LOADER, SCALE, MAP}) == 6, "a copy kept its original's id"
    for node_id in (loader, scale):
        assert _status(page, node_id) == "done", f"{node_id} does not show the result its source saved"
    stop()
    assert sent == [], f"the drop ran {sent}: a dropped scenario shows its saved results without a run"

    save_dataflow(page)
    saved = _saved_spec(current_server, token, target)["dataflow"]
    [dropped] = saved["scenarios"]
    assert dropped["source"] == {"project": source, "scenario": SCENARIO}, dropped
    assert dropped["collapsed"] is True and dropped.get("box"), dropped
    assert dropped["nodes"] == [scale], dropped
    assert dropped["outcomes"] == [map_copy], dropped
    by_id = {n["id"]: n for n in saved["nodes"]}
    assert by_id[loader]["type"].startswith("curio.builtin/data-loading"), by_id[loader]
    copy_id = computed_dataset_id(loader, target)
    assert copy_id in by_id[loader]["content"], by_id[loader]["content"]
    assert by_id[scale]["metadata"]["copiedFrom"] == [SCALE]
    assert {(e["source"], e["target"]) for e in saved["edges"]} == {(loader, scale), (scale, map_copy)}
    for node_id in (scale, map_copy, loader):
        member = node_locator(page, node_id)
        member.wait_for(state="attached", timeout=10000)
        assert not member.is_visible(), f"{node_id} shows, though the scenario and its set arrived collapsed"
    [new_set] = saved["scenarioSets"]
    # The copy of its set, named as the set (the source's one set, named after
    # its dataflow), knows where it came from.
    assert dropped["set"] == new_set["id"] and new_set["name"] == "Shadows", new_set
    assert new_set["source"]["project"] == source, new_set

    # 2. Run scenario: its own node runs, the copied context is reused.
    sent, _outputs, stop = _record_python_runs(page)
    # The map drew from the scaled node's result when the scenario arrived, so
    # wait for its own run, which starts when that node's new output reaches it (#892).
    watch_node_run(page, map_copy)
    _run_scenario(page, dropped["id"])
    status = wait_for_node_run_to_end(page, map_copy, node_type="autk-grammar", timeout_ms=180000)
    wait_for_run_guard_released(page, timeout_ms=60000)
    stop()
    assert status == "done", read_node_error_text(node_locator(page, map_copy))
    assert [node for node, _ in sent] == [scale], f"Run scenario sent {sent}: only its own node should run"
    _expand(page, dropped["id"], [scale])
    # The map is the set's shared outcome, collapsed with it: expand that too.
    page.get_by_test_id(f"shared-box-{new_set['id']}-outcomes").dispatch_event("dblclick")
    node_locator(page, map_copy).wait_for(state="visible", timeout=10000)
    frame_nodes(page, [map_copy])
    assert_autark_map_drawn(page, map_copy, timeout=60000, attach_as="dropped, run and expanded")
    save_dataflow(page)

    # 3. The source runs again with other data; the copy stays as it was.
    copy_before = _rows(_preview(current_server, token, copy_id))
    source_before = _rows(_preview(current_server, token, computed_dataset_id(LOADER, source)))
    page.goto(f"{app_frontend.base_url}/dataflow/{source}")
    node_locator(page, LOADER).wait_for(state="visible", timeout=45000)
    set_node_code(page, LOADER, _grid_code(100))
    # The loader still shows the result the source saved, which also passes
    # play_node's check that the run started: wait for the run itself (#892).
    watch_node_run(page, LOADER)
    play_node(page, LOADER)
    assert wait_for_node_run_to_end(page, LOADER, timeout_ms=120000) == "done"
    save_dataflow(page)
    assert _rows(_preview(current_server, token, computed_dataset_id(LOADER, source))) != source_before, (
        "the source's saved output did not change, so this proves nothing"
    )
    assert _rows(_preview(current_server, token, copy_id)) == copy_before, (
        "a run of the source changed the copy the other project reads"
    )

    # 4. The other project's own grid replaces the copied context. The
    #    scenario was saved expanded, so its lever is there to wire. The page
    #    draws no animation frame until the loader is framed, so the canvas's
    #    own fit of the dataflow it opens lands after the framing, as it did on
    #    a loaded CI runner (run 50692426653), and frames the whole dataflow.
    path = f"/dataflow/{target}"
    page.add_init_script(f"({_HOLD_FRAMES_ON_JS})({json.dumps(path)});")
    try:
        page.goto(f"{app_frontend.base_url}{path}")
        assert page.evaluate("() => typeof window.__curioTestLetFramesCome === 'function'"), (
            "the init script that holds animation frames back is not in the page"
        )
        node_locator(page, OWN).wait_for(state="visible", timeout=45000)
        node_locator(page, scale).wait_for(state="visible", timeout=30000)
        # The context arrived in the set's collapsed shared context: expand it.
        page.get_by_test_id(f"shared-box-{new_set['id']}-context").dispatch_event("dblclick")
        node_locator(page, loader).wait_for(state="visible", timeout=10000)
        frame_nodes(page, [loader])
        page.evaluate(_ASK_FOR_A_FRAME_JS)
        page.wait_for_timeout(500)
        assert not page.evaluate("() => window.__curioTestFrameRan"), (
            "an animation frame ran while frames were held back, so this step proves nothing"
        )
        framed = page.evaluate("() => window.__curio_reactFlow.getViewport()")
        framed_box = node_locator(page, loader).bounding_box()
    finally:
        # Whatever happened: a failed test's diagnostics wait for frames.
        page.evaluate("() => window.__curioTestLetFramesCome && window.__curioTestLetFramesCome()")
    try:
        page.wait_for_function(_VIEW_MOVED_JS, arg=framed, polling=100, timeout=30000)
    except PlaywrightTimeoutError:
        raise AssertionError(
            "the canvas's own fit of the dataflow it opened did not land once frames came, "
            "so this step proves nothing"
        ) from None
    settled_viewport(page)
    box = node_locator(page, loader).bounding_box()
    assert box and framed_box and box["width"] < framed_box["width"], (
        f"the fit that landed after the framing drew the loader at {box}, against {framed_box} "
        "when framed: it did not zoom the canvas out, so this step proves nothing"
    )
    hit = page.evaluate(
        "([x, y]) => { const el = document.elementFromPoint(x, y);"
        " return el ? [el.tagName.toLowerCase(), ...el.classList].join('.') : null; }",
        [box["x"] + 300, box["y"] + 8],
    )
    print(
        f"after the late fit the loader is drawn {box['width']:.0f} px wide "
        f"({framed_box['width']:.0f} px when framed); at (300, 8) in it the page shows {hit}"
    )
    node_locator(page, loader).click(position={"x": 300, "y": 8})
    page.keyboard.press("Delete")
    node_locator(page, loader).wait_for(state="detached", timeout=10000)
    frame_nodes(page, [OWN, scale])
    connect_nodes(page, OWN, scale)
    sent, outputs, stop = _record_python_runs(page)
    # The map still shows the result it drew when the page opened, so wait for
    # its own run, which starts when the lever's new output reaches it (#892).
    watch_node_run(page, map_copy)
    _run_scenario(page, dropped["id"])
    status = wait_for_node_run_to_end(page, map_copy, node_type="autk-grammar", timeout_ms=180000)
    wait_for_run_guard_released(page, timeout_ms=60000)
    stop()
    assert status == "done", read_node_error_text(node_locator(page, map_copy))
    assert [node for node, _ in sent] == [OWN, scale], f"Run scenario sent {sent}"
    assert OWN in outputs, f"no output recorded for {OWN}: {outputs}"
    assert dict(sent)[scale] == outputs[OWN], (
        f"the lever read {dict(sent)[scale]!r}, not the re-wired node's output {outputs[OWN]!r}"
    )


def test_a_dropped_scenario_brings_the_packages_its_levers_need(
    app_frontend: "FrontendPage", current_server: str, page,
):
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Scenario Packages",
        username="scenario_packages_e2e",
        project_name="Plain",
        project_spec=_dataflow(
            "Plain", [_node("plain", "curio.builtin/python-computation", 0, "return 1")],
            packages=["curio.builtin@1"],
        ),
    )
    require_owner_view(page)
    token = session["token"]
    target = session["project"]["id"]
    node_locator(page, "plain").wait_for(state="visible", timeout=45000)
    # Adding a package the account does not hold would run pip for minutes;
    # the stack is started --with-examples, which seeds curio.weather (example 09).
    store = [p.get("dirName") for p in api_json(f"{current_server}/api/packages", token)["packages"]]
    assert "curio.weather@1" in store, f"curio.weather@1 is not in the account's store {store}: start the stack --with-examples"
    # The source projects are never opened here, so nothing installs for them.
    source = _create_project(current_server, token, "Weather study", _dataflow(
        "Weather study",
        [_node("weather", "curio.weather/weather-load@1", 0, "return 1")],
        scenarios=[{"id": "era5", "name": "ERA5", "color": "#2f8f4a", "nodes": ["weather"]}],
    ))
    ghost = _create_project(current_server, token, "Ghosts", _dataflow(
        "Ghosts",
        [_node("ghost", "acme.missing/thing@1", 0, "return 1")],
        scenarios=[{"id": "boo", "name": "Haunted", "color": "#7a4bd1", "nodes": ["ghost"]}],
    ))
    lockfile = lambda: api_json(f"{current_server}/api/packages/projects/{target}", token)["packages"]  # noqa: E731
    assert "curio.weather@1" not in lockfile()
    before = {n["id"] for n in page.evaluate(_STORE_NODES_JS)}

    # A package in no catalog: refused, naming it, and nothing is added.
    _open_scenario_catalog(page)
    _drag_scenario_onto_canvas(page, ghost, "boo")
    assert "acme.missing@1" in _toast(page, "acme.missing@1")
    assert {n["id"] for n in page.evaluate(_STORE_NODES_JS)} == before

    # A package the account holds: added to the project, and its node is
    # known. Dragged with the mouse, across the drawer's scrim.
    _drag_card_with_the_mouse(page, source, "era5")
    _toast(page, "Added curio.weather@1 to this project.")
    copy = _copies(page)["weather"]
    node_locator(page, copy).wait_for(state="attached", timeout=15000)
    unknown = '[data-testid="unresolved-node"], [data-testid="removed-node-type"]'
    assert node_locator(page, copy).locator(unknown).count() == 0, (
        "the dropped weather node came up as an unknown kind: its package did not arrive first"
    )
    assert "curio.weather@1" in lockfile()

    # The dataflow saves on top of the package the drop added. The drawer
    # closes first: its scrim lies over the File menu.
    page.keyboard.press("Escape")
    wait_for_drawer_closed(page, '[data-curio-scenario-catalog-drawer="true"]')
    save_dataflow(page)
    saved = _saved_spec(current_server, token, target)["dataflow"]
    [dropped] = saved["scenarios"]
    assert dropped["source"] == {"project": source, "scenario": "era5"}, dropped
    assert dropped["nodes"] == [copy], dropped
    assert "curio.weather@1" in lockfile()


#: A collapsed scenario's box is this wide, in canvas units (``BOX_WIDTH`` in
#: ``ScenarioLayers.tsx``).
BOX_WIDTH = 260

#: How often the wait for a dropped box reads the view back, in ms: on a timer,
#: never per animation frame.
_SIGHT_READ_MS = 100

# What the canvas shows: React Flow's viewport, the transform the canvas draws,
# each scenario box's rectangle on the page, and the part of the canvas the top
# bar and the palette rail leave in sight.
_SIGHT_STATE_JS = """() => {
    const flow = window.__curio_reactFlow;
    const pane = document.querySelector(".curio-canvas-drop-target");
    const viewport = pane && pane.querySelector(".react-flow__viewport");
    const rect = (el) => {
        const r = el.getBoundingClientRect();
        return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
    };
    let sight = null;
    if (pane) {
        sight = rect(pane);
        for (const bar of document.querySelectorAll("[data-curio-menu-bar]")) {
            sight.top = Math.max(sight.top, bar.getBoundingClientRect().bottom);
        }
        const rail = document.getElementById("tools-palette-dock");
        if (rail) sight.left = Math.max(sight.left, rail.getBoundingClientRect().right);
    }
    return {
        viewport: flow ? flow.getViewport() : null,
        drawn: viewport ? getComputedStyle(viewport).transform : null,
        boxes: [...document.querySelectorAll('[data-testid^="scenario-box-"]')].map(rect),
        sight,
    };
}"""

# One read of the wait: true once the one scenario box lies wholly in sight and
# the view, as React Flow holds it and as the canvas draws it, has stayed put
# for *reads* reads in a row. A view still moving, or a box out of sight, starts
# the count again, so a fit that lands late cannot slip past it.
_BOX_HELD_IN_SIGHT_JS = """({ reads }) => {
    const { viewport, drawn, boxes, sight } = (""" + _SIGHT_STATE_JS + """)();
    const wait = window.__curio_boxSight = window.__curio_boxSight || { key: null, held: 0 };
    let settled = false;
    if (viewport && drawn) {
        const m = drawn === "none" ? new DOMMatrixReadOnly() : new DOMMatrixReadOnly(drawn);
        const near = (a, b) => Math.abs(a - b) < 1e-3;
        settled = near(m.a, viewport.zoom) && near(m.e, viewport.x) && near(m.f, viewport.y);
    }
    const box = boxes.length === 1 ? boxes[0] : null;
    const inSight = !!box && !!sight && box.left >= sight.left && box.right <= sight.right
        && box.top >= sight.top && box.bottom <= sight.bottom;
    const key = JSON.stringify([viewport, drawn, box]);
    if (!settled || !inSight || key !== wait.key) {
        wait.key = settled && inSight ? key : null;
        wait.held = settled && inSight ? 1 : 0;
        return false;
    }
    wait.held += 1;
    return wait.held >= reads;
}"""


def test_a_scenario_dropped_into_an_empty_dataflow_keeps_its_box_in_sight(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """#769. The scenario arrives collapsed, its context as a Data Loading node
    one column to the left of its box. The canvas then fitted the nodes it
    measures, which were that node alone (the box is drawn beside React Flow,
    the members are hidden), and left the box past the right edge. The box is
    dropped where it hangs past the edge, so a view that never moves fails too.
    The source has no map, so it runs without WebGPU."""
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Scenario Drop View",
        username="scenario_drop_view_e2e",
        project_name="Heights",
        project_spec=_dataflow(
            "Heights",
            [
                _node(LOADER, "curio.builtin/data-loading", 0, _grid_code(1)),
                _node(SCALE, "curio.builtin/python-computation", 645, SCALE_CODE),
            ],
            [{"id": "e-load-scale", "source": LOADER, "target": SCALE, "sourceHandle": "out", "targetHandle": "in"}],
            [{"id": SCENARIO, "name": "Twice as tall", "color": "#e86a3c", "nodes": [SCALE]}],
        ),
    )
    require_owner_view(page)
    token = session["token"]
    source = session["project"]["id"]

    # The context's output is saved, so the scenario can arrive elsewhere.
    node_locator(page, LOADER).wait_for(state="visible", timeout=45000)
    play_node(page, LOADER)
    status = wait_for_node_settled(page, LOADER, timeout_ms=120000)
    assert status == "done", read_node_error_text(node_locator(page, LOADER))
    save_dataflow(page)
    details = api_json(f"{current_server}/api/scenarios/{source}/{SCENARIO}", token)
    assert [r["nodeId"] for r in details["context"][0]["results"]] == [LOADER], details["context"]

    # An empty dataflow, open: before it is, a drop saves a new one instead.
    target = _create_project(current_server, token, "Empty", _dataflow("Empty", []))
    page.goto(f"{app_frontend.base_url}/dataflow/{target}")
    expect(page.locator("[data-curio-canvas-title] h1")).to_have_text("Empty", timeout=45000)
    page.wait_for_function("() => !!window.__curio_reactFlow", timeout=45000)

    # Dropped near the right edge, where the box hangs past it.
    pane = page.locator(CANVAS_DROP_TARGET).bounding_box()
    assert pane, f"{CANVAS_DROP_TARGET} has no layout box"
    zoom = page.evaluate("() => window.__curio_reactFlow.getViewport().zoom")
    at = (pane["width"] - 60.0, 120.0)
    assert at[0] + BOX_WIDTH * zoom > pane["width"], (
        f"a box dropped at x={at[0]:.0f} fits the {pane['width']:.0f} px canvas at zoom {zoom}: this proves nothing"
    )
    _open_scenario_catalog(page)
    _drag_scenario_onto_canvas(page, source, SCENARIO, at=at)
    _toast(page, 'Added "Twice as tall" from Heights as the scenario set')
    page.keyboard.press("Escape")
    wait_for_drawer_closed(page, '[data-curio-scenario-catalog-drawer="true"]')

    # Once the view stops moving, the box is in sight.
    page.evaluate("() => { delete window.__curio_boxSight; }")
    try:
        page.wait_for_function(
            _BOX_HELD_IN_SIGHT_JS, arg={"reads": 6}, polling=_SIGHT_READ_MS, timeout=20000,
        )
    except PlaywrightTimeoutError:
        state = page.evaluate(_SIGHT_STATE_JS)
        raise AssertionError(
            "the dropped scenario's box is not in sight once the view settles: "
            f"box {state['boxes']}, in sight {state['sight']}, "
            f"viewport {state['viewport']}, drawn {state['drawn']}"
        ) from None


def _record_run_starts(page, project_id: str) -> list:
    """The bodies of the run requests the page sends for *project_id* from now on."""
    bodies: list = []

    def _request(request) -> None:
        if request.method == "POST" and request.url.endswith(f"/api/projects/{project_id}/runs"):
            try:
                bodies.append(json.loads(request.post_data or "{}"))
            except ValueError:
                bodies.append(request.post_data)

    page.on("request", _request)
    return bodies


def test_a_scenario_from_a_project_never_run_runs_its_context_there_and_drops(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The source is saved and never run, so the scenario's context has no
    saved output. The drop runs it on the server, in the source project, then
    brings it with its output; the page runs nothing for the drop. Run
    scenario then runs the lever on that output. The source has no map, so it
    runs without WebGPU."""
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Scenario Drop Run",
        username="scenario_drop_run_e2e",
        project_name="Elsewhere",
        project_spec=_dataflow("Elsewhere", [_node(OWN, "curio.builtin/data-loading", 0, _grid_code(7))]),
    )
    require_owner_view(page)
    token = session["token"]
    target = session["project"]["id"]
    node_locator(page, OWN).wait_for(state="visible", timeout=45000)

    # A project saved and never run: its context has nothing saved yet.
    loader = {**_node(LOADER, "curio.builtin/data-loading", 0, _grid_code(1)), "title": "Grid"}
    source = _create_project(current_server, token, "Heights", _dataflow(
        "Heights",
        [loader, _node(SCALE, "curio.builtin/python-computation", 645, SCALE_CODE)],
        [{"id": "e-load-scale", "source": LOADER, "target": SCALE, "sourceHandle": "out", "targetHandle": "in"}],
        [{"id": SCENARIO, "name": "Twice as tall", "color": "#e86a3c", "nodes": [SCALE]}],
    ))
    details = api_json(f"{current_server}/api/scenarios/{source}/{SCENARIO}", token)
    assert details["context"][0]["results"] == [], details["context"]
    plan = api_json(f"{current_server}/api/scenarios/{source}/{SCENARIO}/copy?target={target}", token)
    assert plan["problems"] == [] and [n["nodeId"] for n in plan.get("toRun", [])] == [LOADER], (
        f"the drop would not run the context first: {plan['problems']}, to run {plan.get('toRun')}"
    )
    # Saved before each frame, so the header shows the save whatever the
    # autosave reached (#584).
    save_dataflow_and_settle_header(page)
    save_workflow_test_screenshot(
        page, "scenario-drop-never-run-before",
        test_name="test_a_scenario_from_a_project_never_run_runs_its_context_there_and_drops",
    )

    # The drop runs the context in Heights, then brings it.
    started = _record_run_starts(page, source)
    sent, _outputs, stop = _record_python_runs(page)
    _open_scenario_catalog(page)
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/copy") and f"/{source}/" in r.url,
        timeout=240000,
    ) as copied:
        _drag_scenario_onto_canvas(page, source, SCENARIO)
        _toast(page, 'Running Grid in Heights for "Twice as tall"')
    assert copied.value.ok, copied.value.text()
    _toast(page, 'Added "Twice as tall" from Heights as the scenario set')
    page.keyboard.press("Escape")
    wait_for_drawer_closed(page, '[data-curio-scenario-catalog-drawer="true"]')
    stop()
    assert started == [{"targets": [LOADER]}], f"the drop sent {started} to run the source's context"
    assert sent == [], f"the page ran {sent}: the context runs on the server, in its own project"
    details = api_json(f"{current_server}/api/scenarios/{source}/{SCENARIO}", token)
    assert [r["nodeId"] for r in details["context"][0]["results"]] == [LOADER], details["context"]

    copies = _copies(page)
    assert sorted(copies) == sorted([LOADER, SCALE]), copies
    loader_copy, scale = copies[LOADER], copies[SCALE]
    restored = {o["node_id"]: o["filename"] for o in copied.value.json()["outputs"]}
    assert loader_copy in restored, f"the drop restored {restored}, not the context's output"
    assert _status(page, loader_copy) == "done", "the context arrived without the output its run saved"
    save_dataflow_and_settle_header(page)
    save_workflow_test_screenshot(
        page, "scenario-drop-never-run-after",
        test_name="test_a_scenario_from_a_project_never_run_runs_its_context_there_and_drops",
        sweep_toasts=True,
    )

    # The box's outcome reads that output: Run scenario runs the lever on it.
    [dropped] = _saved_spec(current_server, token, target)["dataflow"]["scenarios"]
    sent, _outputs, stop = _record_python_runs(page)
    watch_node_run(page, scale)
    _run_scenario(page, dropped["id"])
    status = wait_for_node_run_to_end(page, scale, timeout_ms=180000)
    wait_for_run_guard_released(page, timeout_ms=60000)
    stop()
    assert status == "done", read_node_error_text(node_locator(page, scale))
    assert [node for node, _ in sent] == [scale], f"Run scenario sent {sent}: only its lever should run"
    assert dict(sent)[scale] == restored[loader_copy], (
        f"the lever read {dict(sent)[scale]!r}, not the context's output {restored[loader_copy]!r}"
    )


def _drop_and_wait(page, source: str, scenario_id: str, at=(700.0, 120.0)) -> None:
    """Drag one scenario's card onto the canvas at *at* and wait for its copy."""
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith(f"/api/scenarios/{source}/{scenario_id}/copy"),
        timeout=240000,
    ) as copied:
        _drag_scenario_onto_canvas(page, source, scenario_id, at)
    assert copied.value.ok, copied.value.text()


def _by_origin(saved: dict) -> dict[str, list[dict]]:
    """The copied nodes of a saved dataflow, by the node of the source each copies."""
    by_origin: dict[str, list[dict]] = {}
    for node in saved["nodes"]:
        lineage = (node.get("metadata") or {}).get("copiedFrom") or []
        if lineage:
            by_origin.setdefault(lineage[-1], []).append(node)
    return by_origin


def test_two_scenarios_of_a_set_dragged_one_after_the_other_form_one_set(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """A set of three scenarios reads one loader. ``compare`` reads two of
    them, ``all`` reads all three. A card drags one scenario: the first drop
    makes the set's copy, "Heights", with the loader once, as data; the second
    joins that copy, reads the same loader, and brings ``compare``, every input
    of which is now in; not ``all``, which would miss the third. A scenario the
    copy holds is refused, saying so. Everything arrives collapsed. Python
    nodes only, so it runs without WebGPU."""
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Scenario Set Drop",
        username="scenario_set_drop_e2e",
        project_name="Elsewhere",
        project_spec=_dataflow("Elsewhere", [_node(OWN, "curio.builtin/data-loading", 0, _grid_code(7))]),
    )
    require_owner_view(page)
    token = session["token"]
    target = session["project"]["id"]
    node_locator(page, OWN).wait_for(state="visible", timeout=45000)

    py = "curio.builtin/python-computation"
    edge = lambda s, t, h="in": {"id": f"e-{s}-{t}", "source": s, "target": t, "sourceHandle": "out", "targetHandle": h}  # noqa: E731
    spec = _dataflow(
        "Heights",
        [
            {**_node(LOADER, "curio.builtin/data-loading", 0, _grid_code(1)), "title": "Grid"},
            _node("double", py, 645, SCALE_CODE, y=0),
            _node("triple", py, 645, SCALE_CODE.replace("* 2", "* 3"), y=420),
            _node("half", py, 645, SCALE_CODE.replace("* 2", "/ 2"), y=840),
            _node("compare", py, 1290, "return len(input_0) + len(input_1)", y=200),
            _node("all", py, 1290, "return len(input_0) + len(input_1) + len(input_2)", y=700),
        ],
        [
            edge(LOADER, "double"), edge(LOADER, "triple"), edge(LOADER, "half"),
            edge("double", "compare", "in_0"), edge("triple", "compare", "in_1"),
            edge("double", "all", "in_0"), edge("triple", "all", "in_1"), edge("half", "all", "in_2"),
        ],
        [
            {"id": "s-double", "name": "Doubled", "color": "#e86a3c", "nodes": ["double"], "set": "hs",
             "context": [LOADER], "outcomes": ["compare", "all"]},
            {"id": "s-triple", "name": "Tripled", "color": "#2f8f4a", "nodes": ["triple"], "set": "hs",
             "context": [LOADER], "outcomes": ["compare", "all"]},
            {"id": "s-half", "name": "Halved", "color": "#7a4bd1", "nodes": ["half"], "set": "hs",
             "context": [LOADER], "outcomes": ["all"]},
        ],
    )
    spec["dataflow"]["scenarioSets"] = [{"id": "hs", "name": "Heights"}]
    source = _create_project(current_server, token, "Heights", spec)

    # 1. The first: the set's copy, its context, and no shared outcome yet.
    # The drawer's scrim lies over the top bar, so it is closed before each
    # save and opened again for the next drag.
    _open_scenario_catalog(page)
    _drop_and_wait(page, source, "s-double")
    _toast(page, 'Added "Doubled" from Heights as the scenario set "Heights"')
    close_scenario_drawer(page)
    save_dataflow_and_settle_header(page)
    saved = _saved_spec(current_server, token, target)["dataflow"]
    [new_set] = saved["scenarioSets"]
    assert new_set["name"] == "Heights", new_set
    assert new_set.get("source") == {"project": source, "set": "hs"}, new_set
    assert new_set.get("shared") == {"context": {"collapsed": True}, "outcomes": {"collapsed": True}}, new_set
    first = _by_origin(saved)
    assert len(first.get(LOADER, [])) == 1 and "compare" not in first, sorted(first)

    # 2. The second joins the copy: the same loader, and compare lands.
    dismiss_toasts(page)
    _open_scenario_catalog(page)
    _drop_and_wait(page, source, "s-triple")
    _toast(page, 'Added "Tripled" from Heights to the scenario set "Heights"')
    close_scenario_drawer(page)
    save_dataflow_and_settle_header(page)
    saved = _saved_spec(current_server, token, target)["dataflow"]
    assert [s["id"] for s in saved["scenarioSets"]] == [new_set["id"]], saved["scenarioSets"]
    dropped = {s["name"]: s for s in saved["scenarios"]}
    assert sorted(dropped) == ["Doubled", "Tripled"], dropped
    assert all(s["set"] == new_set["id"] and s["collapsed"] is True for s in dropped.values()), dropped
    by_origin = _by_origin(saved)
    assert len(by_origin.get(LOADER, [])) == 1, f"the loader came {len(by_origin.get(LOADER, []))} times"
    loader = by_origin[LOADER][0]
    assert loader["type"].startswith("curio.builtin/data-loading") and loader["id"] == first[LOADER][0]["id"]
    assert "compare" in by_origin, "compare, every input of which is in after the second drop, did not land"
    assert len(by_origin["compare"]) == 1
    assert "all" not in by_origin and "half" not in by_origin, sorted(by_origin)
    compare = by_origin["compare"][0]["id"]
    double, triple = by_origin["double"][0]["id"], by_origin["triple"][0]["id"]
    assert {(e["source"], e["target"]) for e in saved["edges"] if e["target"] == compare} == {
        (double, compare), (triple, compare),
    }
    assert {(e["source"], e["target"]) for e in saved["edges"] if e["source"] == loader["id"]} == {
        (loader["id"], double), (loader["id"], triple),
    }
    for name in ("Doubled", "Tripled"):
        assert dropped[name]["outcomes"] == [compare], dropped[name]
        assert dropped[name]["context"] == [loader["id"]], dropped[name]

    # 3. One the copy holds is refused, and nothing is asked of the server.
    dismiss_toasts(page)
    _open_scenario_catalog(page)
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/api/scenarios/" in r.url and "/copy" in r.url else None)
    _drag_scenario_onto_canvas(page, source, "s-double")
    _toast(page, '"Doubled" is already in the scenario set "Heights" here. A scenario comes in once.')
    assert asked == [], asked

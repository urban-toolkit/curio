"""Playwright E2E: what the guides say can be dragged onto the canvas gets
there when it is dragged with the mouse.

The guides promise these drags: a dataset from the Data Catalog palette or from
a card in the Data Catalog drawer (DATA-CATALOG.md), a model from the Model
Catalog dropdown or the canvas drawer (MODEL-CATALOG.md), and a saved output
from the **Saved outputs** group of the Tools panel's **Data Catalog** dropdown.
``drag_to_canvas`` fires its drop on the canvas itself, so it never meets what
lies over the canvas, and an open catalog drawer's scrim covers the whole
window. These tests press, move and release the mouse, as a person does, and
check that each drop makes the node the guides describe:

* a dataset card from the Data Catalog drawer: a Data Loading node that reads
  the dataset;
* a layer group card from that drawer: a Data Loading node that reads each of
  the group's layers, and runs;
* a model card from the Model Catalog drawer: an Image Segmentation node whose
  code names the model;
* a saved output from the Saved outputs group: a Data Loading node that reads
  it.

A row of the Tools panel's lists is taken by its name, not by its icon: the
saved output's, and one of each of the other three lists, of nodes, models and
agents. The name took no drag once, and a press on it that moved did nothing.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_drawer_mouse_drags_e2e.py -v
"""
from __future__ import annotations

import json
import re
import uuid
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from playwright.sync_api import expect

from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

import pytest

from .test_package_roundtrip_e2e import _expand_package
from .utils import (
    CANVAS_DROP_TARGET,
    api_json,
    canvas_node_type,
    dataset_widget_state,
    drag_to_canvas_with_the_mouse,
    drag_with_the_mouse_onto_canvas,
    enable_save_output,
    node_locator,
    open_tools_palette,
    read_node_code,
    require_owner_view,
    run_node_and_wait,
    set_canvas_zoom,
    stub_login_and_enter_workflow,
    wait_for_drawer_closed,
    wait_for_node_code,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

BAR = "header[data-curio-menu-bar]"
DATA_DRAWER = '[data-curio-dataset-catalog-drawer="true"]'
MODEL_DRAWER = '[data-curio-model-catalog-drawer="true"]'
# The "Adding..." placeholder is an <article role="status"> with the same id.
CARD = 'article:not([role="status"])'

LOADER_TYPE = "curio.builtin/data-loading"
#: Data Loading's starter, which loads what its Data widget holds.
STARTER = "data = curio_load_data([!! data !!])\nreturn data\n"
#: What a drop writes in its place for NetCDF variables, which cannot leave the node.
NETCDF_LOADER = (
    "ds = curio_load_data([!! data !!])\n"
    "# ds cannot leave this node: return a table, a raster or a value made from it.\n"
)
ANALYSIS_TYPE = "curio.builtin/python-computation"
SEGMENTATION = "model.curio.ddrnet23-slim/image-segmentation"

BOUNDARY = "data.utk.chicago-boundary"
BOUNDARY_TITLE = "Chicago Boundary"
# The one layer group that ships in the catalog: SCOUT's WRF variables.
WRF_GROUP = "netcdf.scout-wrf"
WRF_LAYERS = (
    "data.scout.wrf-rain",
    "data.scout.wrf-rh2",
    "data.scout.wrf-t2",
    "data.scout.wrf-wdir10",
    "data.scout.wrf-wspd10",
)
DDRNET = "model.curio.ddrnet23-slim"
DDRNET_NAME = "DDRNet23-Slim (street scenes)"
MEDIA = "curio.media@1"
SPLIT_VIDEO = "curio.media/split-video"
#: Every new dataflow lists it among its agents.
RESEARCHER = "agent.curio.researcher@1"

#: Where a card from a drawer is dropped, as an offset from the canvas's
#: top-left corner: left of the 520 px drawer, so under its scrim.
UNDER_THE_SCRIM = (320.0, 220.0)
#: Where a saved output is dropped: right of the open palette, which floats
#: over the left of the canvas, left of the toasts in the bottom right corner
#: (up to 360 px wide, 20 px from the edge), and clear of the producer framed
#: at the top left.
RIGHT_OF_THE_PALETTE = (760.0, 300.0)

PRODUCER = "producer"
PRODUCER_CODE = (
    "import pandas as pd\n"
    'return pd.DataFrame({"tree": ["oak", "elm", "ash"], "height": [12, 9, 15]})\n'
)


def _sent_outputs(post_data) -> list:
    """The output refs a record of outputs sent: its body's ``outputs``, each a dict."""
    try:
        body = json.loads(post_data or "{}")
    except ValueError:
        return []
    outputs = body.get("outputs") if isinstance(body, dict) else None
    return [ref for ref in outputs or [] if isinstance(ref, dict)]

_WHAT_IS_AT_JS = """([[x, y], drawer]) => {
    const hit = document.elementFromPoint(x, y);
    const label = hit && hit.getAttribute("aria-label");
    const cls = hit && typeof hit.className === "string" ? hit.className.split(" ")[0] : "";
    return {
        underDrawer: !!hit && !!drawer && !!hit.closest(drawer),
        onCanvas: !!hit && !!hit.closest(".curio-canvas-drop-target") && !hit.closest(".react-flow__node"),
        hit: hit ? hit.tagName.toLowerCase() + (label ? `[aria-label="${label}"]` : cls ? `.${cls}` : "") : "nothing",
    };
}"""


def _enter(page, app_frontend, current_server, *, project_spec: dict | None = None) -> dict:
    # Before navigating: the drawers slide in through useSlideDrawerPresentation,
    # which reads prefers-reduced-motion.
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Drag User",
        username=f"drags_{uuid.uuid4().hex[:10]}",
        project_name="Mouse drags",
        project_spec=project_spec,
    )
    require_owner_view(page)
    page.locator(CANVAS_DROP_TARGET).wait_for(state="visible", timeout=45000)
    page.wait_for_function("() => !!window.__curio_reactFlow", timeout=30000)
    return session


def _client_point(page, at: tuple[float, float]) -> list[float]:
    box = page.locator(CANVAS_DROP_TARGET).bounding_box()
    assert box, f"{CANVAS_DROP_TARGET} has no layout box"
    return [box["x"] + at[0], box["y"] + at[1]]


def _open_drawer(page, name: str, root: str):
    page.locator(BAR).get_by_role("button", name=name, exact=True).click()
    drawer = page.locator(root)
    expect(drawer).to_have_attribute("aria-hidden", "false", timeout=15000)
    # The drop point lies under the scrim, so the drag has to cross it.
    point = _client_point(page, UNDER_THE_SCRIM)
    at = page.evaluate(_WHAT_IS_AT_JS, [point, root])
    assert at["underDrawer"], f"{point} is not under the {name} drawer's scrim but on {at['hit']}"
    return drawer


def _toast(page, text: str):
    # Not exact: a dataset's toast also holds its "View details" button.
    return page.locator('[aria-label="Notifications"]').get_by_text(text).first


def _holds(page, node: str, dataset_id: str, refs: list[str], code: str) -> None:
    """The Data Loading node *node* holds *dataset_id* in its Data widget, is
    bound to exactly *refs* and none other, and its code is *code*, which
    reads the widget."""
    wait_for_node_code(page, node, code)
    state = dataset_widget_state(page, node)
    assert (state["value"], sorted(state["datasetRefs"])) == (dataset_id, sorted(refs)), state


def test_a_dataset_card_dragged_from_the_data_catalog_drawer_becomes_a_data_loading_node(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server)
    drawer = _open_drawer(page, "Data Catalog", DATA_DRAWER)
    card = drawer.locator(f'{CARD}[data-dataset-id="{BOUNDARY}"]')
    expect(card).to_have_count(1, timeout=30000)

    node = drag_to_canvas_with_the_mouse(page, card.locator("h3"), at=UNDER_THE_SCRIM)

    assert (canvas_node_type(page, node) or "").split("@")[0] == LOADER_TYPE
    _holds(page, node, BOUNDARY, [BOUNDARY], STARTER)
    expect(_toast(page, f"Created a Data Loading node for {BOUNDARY_TITLE}.")).to_be_visible(
        timeout=10000
    )


def test_a_layer_group_card_dragged_from_the_data_catalog_drawer_becomes_a_loader_that_runs(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server)
    drawer = _open_drawer(page, "Data Catalog", DATA_DRAWER)
    card = drawer.locator(f'{CARD}[data-dataset-id="{WRF_GROUP}"]')
    expect(card).to_have_count(1, timeout=30000)

    node = drag_to_canvas_with_the_mouse(page, card.locator("h3"), at=UNDER_THE_SCRIM)

    assert (canvas_node_type(page, node) or "").split("@")[0] == LOADER_TYPE
    # The widget holds the group, which loads every layer of it, and what
    # NetCDF variables load stays in the code. The node is bound to each layer
    # by the layer's own id: no dataset has the group's id.
    _holds(page, node, WRF_GROUP, list(WRF_LAYERS), NETCDF_LOADER)

    # The drawer's scrim lies over the canvas: close the drawer, then run it.
    page.keyboard.press("Escape")
    wait_for_drawer_closed(page, DATA_DRAWER)
    run_node_and_wait(page, node, node_type=LOADER_TYPE)


def test_a_model_card_dragged_from_the_model_catalog_drawer_becomes_a_node_that_runs_it(
    app_frontend: "FrontendPage", current_server: str, page,
):
    # DDRNet23-Slim's model package carries the Image Segmentation node that
    # runs it. The stack is started --with-examples, which seeds the package
    # (example 10), so its model runs from the account's store.
    session = _enter(page, app_frontend, current_server, project_spec={"dataflow": {
        "name": "Mouse drags", "task": "", "nodes": [], "edges": [],
        "packages": ["curio.builtin@1", "model.curio.ddrnet23-slim@1"],
    }})
    store = [p.get("dirName") for p in api_json(f"{current_server}/api/packages", session["token"])["packages"]]
    assert "model.curio.ddrnet23-slim@1" in store, (
        f"model.curio.ddrnet23-slim@1 is not in the account's store {store}: start the stack --with-examples"
    )

    drawer = _open_drawer(page, "Model Catalog", MODEL_DRAWER)
    card = drawer.locator(f'[data-model-id="{DDRNET}"]')
    expect(card).to_have_count(1, timeout=30000)

    # The card makes its package's node: the dataflow has the package, so no
    # Add review comes first.
    node = drag_to_canvas_with_the_mouse(page, card.locator("h3"), at=UNDER_THE_SCRIM)

    assert (canvas_node_type(page, node) or "").startswith(SEGMENTATION), canvas_node_type(page, node)
    # The node's code is its template's, which arrives with the package's starters.
    page.wait_for_function(
        """([id, needle]) => {
            const node = window.__curio_reactFlow.getNodes().find((n) => n.id === id);
            return !!node && typeof node.data.code === "string" && node.data.code.includes(needle);
        }""",
        arg=[node, f'curio_load_model("{DDRNET}")'],
        timeout=60000,
    )
    code = read_node_code(page, node)
    assert f'curio_load_model("{DDRNET}")' in code, code
    expect(_toast(page, f"Created an Image Segmentation node for {DDRNET_NAME}.")).to_be_visible(
        timeout=10000
    )


def test_a_saved_output_dragged_from_the_data_palette_becomes_a_data_loading_node(
    app_frontend: "FrontendPage", current_server: str, page,
):
    session = _enter(page, app_frontend, current_server, project_spec={"dataflow": {
        "name": "Mouse drags", "task": "", "edges": [], "nodes": [{
            "id": PRODUCER, "type": ANALYSIS_TYPE, "x": 0, "y": 0, "content": PRODUCER_CODE,
            "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
        }],
    }})
    project_id = session["project"]["id"]
    node_locator(page, PRODUCER).wait_for(state="visible", timeout=45000)

    # Run the producer with its save-output toggle on, so its output is saved
    # to the Data Catalog as this dataflow's.
    enable_save_output(page, PRODUCER)
    # The record of the outputs whose refs hold the producer's, not a request
    # to another of the dataflow's routes that names the producer otherwise (a
    # server run of it, a run in its history).
    with page.expect_response(
        lambda r: r.request.method == "POST"
        and urlparse(r.url).path.rstrip("/") == f"/api/projects/{project_id}/outputs"
        and any(ref.get("node_id") == PRODUCER for ref in _sent_outputs(r.request.post_data)),
        timeout=180000,
    ) as saved:
        run_node_and_wait(page, PRODUCER, node_type=ANALYSIS_TYPE)
    assert saved.value.ok, f"the record of the output failed: {saved.value.status}"

    # Frame the producer small at the top left, under the palette, so the drop
    # point to the right of the palette is empty canvas.
    set_canvas_zoom(page, 0.5)
    palette = open_tools_palette(page, "datasets")
    saved_outputs = palette.locator("details").filter(
        has=page.locator("summary", has_text="Saved outputs")
    )
    row = saved_outputs.locator(f'[data-dataset-id="{computed_dataset_id(PRODUCER, project_id)}"]')
    expect(row).to_have_count(1, timeout=30000)
    point = _client_point(page, RIGHT_OF_THE_PALETTE)
    at = page.evaluate(_WHAT_IS_AT_JS, [point, None])
    assert at["onCanvas"], f"{point} is not on empty canvas but on {at['hit']}"

    # By what the row says, beside its icon.
    node = drag_to_canvas_with_the_mouse(
        page, row.locator('[role="button"]'), at=RIGHT_OF_THE_PALETTE
    )

    assert (canvas_node_type(page, node) or "").split("@")[0] == LOADER_TYPE
    saved = computed_dataset_id(PRODUCER, project_id)
    _holds(page, node, saved, [saved], STARTER)


def _wait_for_selection(page, ids: list[str]) -> None:
    """Wait until the canvas's selected nodes are exactly *ids*."""
    page.wait_for_function(
        """(ids) => JSON.stringify(
            window.__curio_reactFlow.getNodes().filter((n) => n.selected).map((n) => n.id)
        ) === JSON.stringify(ids)""",
        arg=ids,
        timeout=15000,
    )


def test_a_node_a_model_and_an_agent_are_dragged_from_their_lists_by_their_names(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The three other lists of the Tools panel are built from the datasets'
    row. A node's and a model's row become their node where they are dropped, an
    agent's attaches the agent to the canvas, and a click on a name still
    selects the nodes the row stands for."""
    _enter(page, app_frontend, current_server, project_spec={"dataflow": {
        "name": "Mouse drags", "task": "", "nodes": [], "edges": [],
        "packages": ["curio.builtin@1", MEDIA, f"{DDRNET}@1"],
    }})
    # At half size the two nodes fit side by side, right of the open list.
    set_canvas_zoom(page, 0.5)

    def its_name(kind: str, row: str, name: str):
        """The name in *row* of the open list *kind*, which closes the others."""
        listed = open_tools_palette(page, kind)
        if kind == "packages":
            package = listed.locator(f'[data-pkg-palette-coords~="{MEDIA}"]')
            # An account without the packages a dataflow lists gets them as it opens it.
            package.wait_for(state="visible", timeout=120000)
            _expand_package(package)
        said = listed.locator(row).get_by_text(name, exact=True)
        expect(said).to_be_visible(timeout=30000)
        return said

    def the_nodes():
        return its_name("packages", f'[data-pkg-template-id^="{SPLIT_VIDEO}"]', "Split Video")

    def the_models():
        return its_name("models", f'[data-model-id="{DDRNET}"]', DDRNET_NAME)

    split = drag_to_canvas_with_the_mouse(page, the_nodes(), at=(600.0, 160.0))
    assert (canvas_node_type(page, split) or "").split("@")[0] == SPLIT_VIDEO
    segment = drag_to_canvas_with_the_mouse(page, the_models(), at=(920.0, 160.0))
    assert (canvas_node_type(page, segment) or "").startswith(SEGMENTATION), canvas_node_type(page, segment)

    chat = page.get_by_role("button", name=re.compile(r"^Open chat with Researcher"))
    expect(chat).to_have_count(0)
    researcher = its_name("agents", f'[data-agent-coord="{RESEARCHER}"]', "Researcher")
    drop = drag_with_the_mouse_onto_canvas(page, researcher, at=(600.0, 480.0))
    assert drop["onCanvas"], f"the agent's drop landed on {drop['droppedOn']}, not on the canvas"
    expect(chat.first).to_be_visible(timeout=30000)

    the_models().click()
    _wait_for_selection(page, [segment])
    the_nodes().click()
    _wait_for_selection(page, [split])

"""Playwright E2E: a dataflow with nodes whose types no installed package
provides, as one written by hand with a type misspelled.

* It opens with a card in place of each such node, and every other node as it
  was saved. A type its installed package does not have, with or without
  ``@1``, gets the "Unrecognized node type" card, which names the type and has
  no button, tab or editor (#1048). A type of a package that is not installed
  gets the "Missing node package" card (#233): the catalog has no such package
  either, which the card says, with no button. Their connections are drawn,
  since a card has a handle for each port its edges name.
* A node whose code names ``[!! @season !!]`` draws that reference as a
  problem: ``@season`` names no widget, though another node has one named
  ``season``.
* Run All on it ends, as on any dataflow, rather than waiting on a node nothing
  can run: the nodes no card feeds end done, the chart a card feeds ends in an
  error, as a node whose input never came, the node that names ``@season`` ends
  in an error that says it names no widget, and the cards stay.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_unknown_node_type_e2e.py -v
"""
from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING

from playwright.sync_api import expect

import pytest

from .utils import (
    dismiss_toasts,
    frame_node,
    node_locator,
    read_node_error_text,
    require_owner_view,
    run_all_and_wait,
    save_node_closeup,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

PROJECT = "Unknown node types e2e"
#: The stem of its frame's name.
FRAMES = "unknown-node-types"

LOADING_TYPE = "curio.builtin/data-loading"
PYTHON_TYPE = "curio.builtin/python-computation"
VEGA_TYPE = "curio.builtin/vis-vega"
#: A type Builtin, which is installed, does not have.
UNKNOWN_TYPE = "curio.builtin/no-such-node"
#: A type of a package nothing provides.
NOWHERE_TYPE = "curio.nowhere/missing-node"

LOADER = "unk-loader"
UNKNOWN = "unk-unversioned"
CHART = "unk-chart"
UNKNOWN_V1 = "unk-versioned"
NOWHERE = "unk-nowhere"
READER = "unk-reader"
#: A loader and a Python node after it, which no card holds up.
PAIR_LOADER = "unk-pair-loader"
PAIR_PYTHON = "unk-pair-python"

#: What each node opens as.
OPENS_AS = {
    LOADER: "its own body",
    UNKNOWN: "unrecognized type",
    CHART: "its own body",
    UNKNOWN_V1: "unrecognized type",
    NOWHERE: "missing package",
    READER: "its own body",
    PAIR_LOADER: "its own body",
    PAIR_PYTHON: "its own body",
}
#: How long Run All may take on this small dataflow: well under the ten
#: minutes a level waits for a node that never reports before it moves on.
RUN_ALL_MS = 180000

LOADER_CODE = (
    "import pandas as pd\n"
    "\n"
    "return pd.DataFrame({'category': ['a', 'b', 'c'], 'count': [3, 7, 5]})\n"
)
PYTHON_CODE = "return input_0.assign(total=int(input_0['count'].sum()))\n"
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": "bar",
    "encoding": {
        "x": {"field": "category", "type": "nominal"},
        "y": {"field": "count", "type": "quantitative"},
    },
}, indent=2)
#: The widget the node of an unknown type holds, beside its code.
SEASON = {
    "name": "season", "type": "choice", "label": "Season", "default": "summer",
    "options": {"choices": ["summer", "winter"]}, "value": "winter",
}
READER_CODE = "season = [!! @season !!]\nreturn season\n"
#: What a run says of the reader's reference.
REFUSAL = "[!! @season !!] does not name a widget. Widget names are letters, digits and underscores."

#: The connections into a card and out of it, by id.
CARD_EDGES = {
    f"reactflow__edge-{LOADER}out-{UNKNOWN}in": (LOADER, UNKNOWN),
    f"reactflow__edge-{UNKNOWN}out-{CHART}in": (UNKNOWN, CHART),
}
EDGES = {
    **CARD_EDGES,
    f"reactflow__edge-{PAIR_LOADER}out-{PAIR_PYTHON}in": (PAIR_LOADER, PAIR_PYTHON),
}

#: What a node opened as: its package's body, one of the two cards a node
#: whose type nothing provides gets, or null while it is still loading.
_OPENED_AS_JS = """(id) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    if (!node) return null;
    if (node.querySelector('[data-testid="unresolved-node"]')) return 'missing package';
    if (node.querySelector('[data-testid="unrecognized-node"]')) return 'unrecognized type';
    if (node.querySelector('[data-curio-node-status]')) return 'its own body';
    return null;
}"""


def _node(node_id: str, node_type: str, content: str, x: int, y: int = 0, metadata: dict | None = None) -> dict:
    return {
        "id": node_id,
        "type": node_type,
        "x": x,
        "y": y,
        "in": "DEFAULT",
        "out": "DEFAULT",
        "goal": "",
        "metadata": {"keywords": [], **(metadata or {})},
        "content": content,
    }


def _spec() -> dict:
    return {
        "dataflow": {
            "name": PROJECT,
            "task": "",
            "description": "",
            "packages": [],
            "datasets": [],
            "nodes": [
                _node(LOADER, LOADING_TYPE, LOADER_CODE, 0),
                _node(UNKNOWN, UNKNOWN_TYPE, PYTHON_CODE, 700, metadata={"widgets": [SEASON]}),
                _node(CHART, VEGA_TYPE, CHART_SPEC, 1400),
                _node(UNKNOWN_V1, f"{UNKNOWN_TYPE}@1", LOADER_CODE, 0, 600),
                _node(NOWHERE, NOWHERE_TYPE, "", 700, 600),
                _node(READER, PYTHON_TYPE, READER_CODE, 1400, 600),
                _node(PAIR_LOADER, LOADING_TYPE, LOADER_CODE, 0, 1200),
                _node(PAIR_PYTHON, PYTHON_TYPE, PYTHON_CODE, 700, 1200),
            ],
            "edges": [
                {"id": edge_id, "source": source, "target": target}
                for edge_id, (source, target) in EDGES.items()
            ],
        },
    }


def _opened_as(page, node_id: str, *, timeout_ms: int = 45000) -> str:
    """What *node_id* opened as, once it is no longer loading."""
    return page.wait_for_function(_OPENED_AS_JS, arg=node_id, timeout=timeout_ms).json_value()


def _open(page, app_frontend, current_server, *, prefix: str) -> dict:
    """Sign in as a fresh owner, on the canvas of the dataflow, and read what
    each of its nodes opened as."""
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Unknown Types",
        username=f"{prefix}_{uuid.uuid4().hex[:8]}",
        project_name=PROJECT,
        project_spec=_spec(),
    )
    require_owner_view(page)
    dismiss_toasts(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    return {node_id: _opened_as(page, node_id) for node_id in OPENS_AS}


def test_a_node_whose_type_nothing_provides_opens_as_a_card_and_the_others_as_they_were_saved(
    app_frontend: "FrontendPage", current_server: str, page,
):
    opened = _open(page, app_frontend, current_server, prefix="unk_opens")
    assert opened == OPENS_AS

    for node_id, node_type in ((UNKNOWN, UNKNOWN_TYPE), (UNKNOWN_V1, f"{UNKNOWN_TYPE}@1")):
        node = node_locator(page, node_id)
        card = node.get_by_test_id("unrecognized-node")
        expect(card).to_have_attribute("data-tooltip", f"No installed package provides {node_type}")
        expect(card).to_contain_text("Unrecognized node type")
        expect(card).to_contain_text(f"This dataflow asks for {node_type}, which is not a node type Curio knows.")
        expect(card.get_by_role("button")).to_have_count(0)
        # Neither its code nor its widget is drawn.
        expect(node.locator(".nav-link, .monaco-editor")).to_have_count(0)

    # A type of a package nothing provides gets the card of a missing package,
    # which has nothing to install once it has read the catalog.
    missing = node_locator(page, NOWHERE).get_by_test_id("unresolved-node")
    expect(missing).to_have_attribute("data-tooltip", f"No installed package provides {NOWHERE_TYPE}")
    expect(missing).to_have_text(
        "Missing node package"
        "This node needs a version of Nowhere that neither your account nor the catalog has. "
        "If you have its package file, import it in the Node Catalog.",
        timeout=15000,
    )
    expect(missing.get_by_role("button")).to_have_count(0)
    save_node_closeup(page, FRAMES, NOWHERE, test_name="missing-package", sweep_toasts=True)

    # The card's connections are drawn, from the loader and to the chart.
    for edge_id in CARD_EDGES:
        path = page.locator(f'.react-flow__edge[data-testid="rf__edge-{edge_id}"] path.react-flow__edge-path')
        expect(path).to_have_count(1, timeout=15000)
        assert (path.get_attribute("d") or "").strip(), f"the connection {edge_id} has no path"

    # The reader has its tabs and its editor, which draws its reference as a
    # problem, since it names no widget.
    frame_node(page, READER)
    reader = node_locator(page, READER)
    expect(reader.locator(".nav-link").first).to_be_attached()
    editor = reader.locator(".monaco-editor")
    editor.locator(".curio-widget-ref-problem").first.wait_for(state="attached", timeout=15000)
    assert editor.locator(".curio-widget-ref").count() == 0, (
        "the reader's [!! @season !!] is drawn as a chip that resolves"
    )


def test_run_all_on_a_dataflow_with_nodes_nothing_can_run_ends_and_runs_the_rest(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _open(page, app_frontend, current_server, prefix="unk_run")

    run_all_and_wait(page, timeout_ms=RUN_ALL_MS)
    for node_id, node_type in ((LOADER, LOADING_TYPE), (PAIR_LOADER, LOADING_TYPE), (PAIR_PYTHON, PYTHON_TYPE)):
        status = wait_for_node_settled(page, node_id, node_type=node_type, timeout_ms=60000)
        assert status == "done", f"{node_id} ended {status!r}: {read_node_error_text(node_locator(page, node_id))}"
    status = wait_for_node_settled(page, CHART, node_type=VEGA_TYPE, timeout_ms=60000)
    assert status == "error", f"the chart a card feeds ended {status!r}, not as a node with no input"
    status = wait_for_node_settled(page, READER, node_type=PYTHON_TYPE, timeout_ms=60000)
    said = read_node_error_text(node_locator(page, READER)) or ""
    assert status == "error" and REFUSAL in said, (
        f"the node reading [!! @season !!] ended {status!r}, saying {said!r}, not {REFUSAL!r}"
    )
    cards = {node_id: _opened_as(page, node_id) for node_id in (UNKNOWN, UNKNOWN_V1, NOWHERE)}
    assert cards == {node_id: OPENS_AS[node_id] for node_id in cards}

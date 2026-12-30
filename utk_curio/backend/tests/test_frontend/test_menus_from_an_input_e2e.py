"""Playwright E2E: two menus whose choices the nodes above them hand on (``options.choicesFrom``).

Boroughs hands on two names. Blocks has a menu of them and hands on the blocks of
the borough picked. Block has a menu of those, and a table shows the block picked.

- On a canvas, a person adds Block's menu in the form, from the list Blocks hands
  on, and picks a block. With another borough that pick is in no list: Block
  stops and says so, and its menu keeps the pick, marked, until the person picks
  another. The pick is there again after a reopen.
- On a dashboard, a visitor with no account picks another borough, and Block's menu
  asks for another block until they pick one. The page came with both lists, and each
  pick makes one run.

The pictures are tests of their own. What a run makes of each list is
``test_runs/test_menus_follow_their_list.py``'s.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_menus_from_an_input_e2e.py -v
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_dashboard_page_e2e import _enter, _files_read, _runs_started, _save, _serve_hosted, _Visitor
from .test_widget_tags_e2e import _add_widget, _open_tab, _panel
from .utils import (
    api_json,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    park_pointer,
    play_node_and_wait_for_its_run,
    read_node_error_text,
    run_all_and_wait,
    run_node_and_wait,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

PYTHON = "curio.builtin/python-computation"
BOROUGHS, BLOCKS, BLOCK, TABLE = "boroughs", "blocks", "block", "table"
BLOCK_CODE = "import pandas as pd\n\nreturn pd.DataFrame({'block': ['Block ' + [!! block !!]]})\n"
GONE = 'Block: "174" is not in the list of Blocks now. Pick another.'
#: The pictures' baselines are ``screenshot_menus_<name>.png``.
STEM = "menus"
SHOWN_MS = 90000


def _menu(name: str, value: str) -> dict:
    return {"name": name, "type": "choice", "label": name.title(), "default": "", "value": value,
            "options": {"choicesFrom": "input_0"}}


def _spec(name: str, *, borough: str = "Bronx", block: str | None = "174", pinned: bool = False) -> dict:
    """The dataflow, the borough and the block picked in it, or with no menu on
    Block yet when *block* is None. *pinned* puts both menus and the table on
    its dashboard."""
    blocks = "return {'Bronx': ['12', '174'], 'Queens': ['7']}[[!! borough !!]]"
    code = {BOROUGHS: "return ['Bronx', 'Queens']", BLOCKS: blocks, BLOCK: BLOCK_CODE, TABLE: ""}
    menus = {BLOCKS: [_menu("borough", borough)], BLOCK: [] if block is None else [_menu("block", block)]}
    nodes = [{
        "id": node_id, "type": "curio.builtin/data-pool" if node_id == TABLE else PYTHON, "title": node_id.title(),
        "x": 700 * at, "y": 0, "in": "DEFAULT", "out": "DEFAULT", "goal": "", "content": code[node_id],
        "metadata": {"keywords": [], **({"widgets": menus[node_id]} if menus.get(node_id) else {})},
        **({"dashboardPinned": True} if pinned and node_id != BOROUGHS else {}),
    } for at, node_id in enumerate(code)]
    edges = [{"id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target,
              "sourceHandle": "out", "targetHandle": "in"} for source, target in zip(code, list(code)[1:])]
    return {"dataflow": {"name": name, "task": "", "description": "", "packages": [], "datasets": [],
                         "nodes": nodes, "edges": edges}}


def _menu_of(page, node_id: str):
    """The node's one menu, on its Widgets tab or its dashboard tile, as a person finds it."""
    return node_locator(page, node_id).get_by_role("combobox", name={BLOCKS: "Borough", BLOCK: "Block"}[node_id], exact=True)


def _lists(menu, rows: list[str], picked: str) -> None:
    """The menu lists *rows*, in that order, *picked* among them."""
    expect(menu.locator("option")).to_have_text(rows, timeout=SHOWN_MS)
    expect(menu).to_have_value(picked)


def _shows(page, block: str) -> None:
    """The table shows *block* alone."""
    cells = node_locator(page, TABLE).locator("table").first.locator("tbody td")
    expect(cells.filter(has_text=re.compile(r"^\s*Block \d+\s*$"))).to_have_text([block], timeout=SHOWN_MS)


def test_a_menu_made_in_the_form_follows_the_list_above_it(app_frontend: "FrontendPage", current_server: str, page):
    page.emulate_media(reduced_motion="reduce")
    session = _enter(page, app_frontend, current_server, prefix="menus", spec=_spec("Menus on a canvas", block=None))
    project_id = session["project"]["id"]

    # Before Boroughs ran, its menu shows the borough picked and says what to run.
    frame_nodes(page, [BLOCKS, BLOCK])
    _open_tab(page, BLOCKS, "widgets")
    borough = _menu_of(page, BLOCKS)
    _lists(borough, ["Bronx"], "Bronx")
    expect(borough).to_be_disabled()
    expect(_panel(page, BLOCKS).get_by_text("Run Boroughs to see the choices.")).to_be_visible()
    run_node_and_wait(page, BLOCKS, node_type=PYTHON)
    _lists(borough, ["Bronx", "Queens"], "Bronx")

    # The form offers what Blocks handed on, and the first block is the default.
    def from_blocks(form) -> None:
        source = form.get_by_label("Choices come from")
        expect(source.locator("option")).to_have_text(["Typed here", "From input_0: 2 texts of Blocks"], timeout=SHOWN_MS)
        source.select_option("input_0")

    _add_widget(page, BLOCK, name="block", kind="choice", label="Block", fill=from_blocks)
    block = _menu_of(page, BLOCK)
    _lists(block, ["12", "174"], "12")
    block.select_option("174")
    assert play_node_and_wait_for_its_run(page, BLOCK, node_type=PYTHON) == "done"
    _shows(page, "Block 174")

    # In Queens there is no block 174: Block stops, and its menu keeps the pick, marked.
    borough.select_option("Queens")
    expect(_panel(page, BLOCK).get_by_text("From the last run of Blocks, which has changed since")).to_be_visible()
    assert play_node_and_wait_for_its_run(page, BLOCK, node_type=PYTHON) == "error"
    assert GONE in (read_node_error_text(node_locator(page, BLOCK)) or "")
    _lists(block, ["7", "174 (not in the list now)"], "174")

    block.select_option("7")
    assert play_node_and_wait_for_its_run(page, BLOCK, node_type=PYTHON) == "done"
    _shows(page, "Block 7")

    # The dataflow holds the pick and where the list comes from, and not the list.
    save_dataflow(page)
    saved = api_json(f"{current_server}/api/projects/{project_id}", session["token"])["spec"]["dataflow"]["nodes"]
    assert next(node for node in saved if node["id"] == BLOCK)["metadata"]["widgets"] == [
        {**_menu("block", "7"), "default": "12"}
    ]
    page.goto(f"{app_frontend.base_url}/projects")
    page.wait_for_load_state("domcontentloaded")
    page.goto(f"{app_frontend.base_url}/dataflow/{project_id}")
    node_locator(page, BLOCK).wait_for(state="visible", timeout=45000)
    _open_tab(page, BLOCK, "widgets")
    _lists(_menu_of(page, BLOCK), ["7"], "7")


def test_the_pictures_of_a_menu_on_a_canvas(app_frontend: "FrontendPage", current_server: str, page):
    """The Widgets tab with a pick its list lacks, and the form that says where the choices come from."""
    page.emulate_media(reduced_motion="reduce")
    _enter(page, app_frontend, current_server, prefix="menu_frames", spec=_spec("Menus in pictures", borough="Queens"))
    frame_nodes(page, [BLOCK])
    assert play_node_and_wait_for_its_run(page, BLOCK, node_type=PYTHON) == "error"
    _open_tab(page, BLOCK, "widgets")
    _lists(_menu_of(page, BLOCK), ["7", "174 (not in the list now)"], "174")
    save_node_closeup(page, STEM, BLOCK, test_name="gone_on_a_canvas", sweep_toasts=True)

    panel = _panel(page, BLOCK)
    panel.get_by_role("button", name="Edit widget block").click()
    expect(panel.get_by_label("Choices come from").locator("option:checked")).to_have_text("From input_0: 1 text of Blocks")
    panel.evaluate("el => { document.activeElement && document.activeElement.blur(); el.scrollTop = 0; }")
    save_node_closeup(page, STEM, BLOCK, test_name="form", sweep_toasts=True)


@pytest.fixture(scope="class")
def dashboard(workflow_page, workflow_frontend, current_server) -> str:
    """The id of a dataflow its owner ran and saved, with both menus and the table on its dashboard."""
    page = workflow_page
    page.emulate_media(reduced_motion="reduce")
    session = _enter(page, workflow_frontend, current_server, prefix="menu_dash", spec=_spec("Menus on a dashboard", pinned=True))
    run_all_and_wait(page, timeout_ms=180000)
    _shows(page, "Block 174")
    dismiss_toasts(page)
    _save(page)
    # Off the canvas: it can still save on its way out.
    page.goto("about:blank")
    return session["project"]["id"]


class TestOnADashboard:
    @pytest.fixture()
    def visitor(self, dashboard, workflow_frontend, current_server, browser, monkeypatch):
        """A visitor with no account, on the dashboard as the owner left it, who picked another borough."""
        visitor = _Visitor(browser, current_server)
        try:
            visitor.opens(_serve_hosted(workflow_frontend, current_server, monkeypatch), dashboard)
            page = visitor.page
            visitor.waits_for("the saved table", lambda: _shows(page, "Block 174"))
            visitor.waits_for("the boroughs", lambda: _lists(_menu_of(page, BLOCKS), ["Bronx", "Queens"], "Bronx"))
            visitor.waits_for("the blocks", lambda: _lists(_menu_of(page, BLOCK), ["12", "174"], "174"))
            assert _runs_started(visitor.asked) == [] and _files_read(visitor.asked) == set(), (
                "the page asked the server for what it came with" + visitor.story()
            )
            _menu_of(page, BLOCKS).select_option("Queens")
            visitor.waits_for_runs(1)
            visitor.waits_for("the pick that is gone", lambda: _lists(
                _menu_of(page, BLOCK), ["7", "174 (not in the list now)"], "174"))
            yield visitor
        finally:
            visitor.close()

    def test_a_visitor_picks_another_borough_and_then_one_of_its_blocks(self, visitor):
        page = visitor.page
        assert GONE in (read_node_error_text(node_locator(page, BLOCK)) or ""), visitor.story()
        asks = node_locator(page, BLOCK).locator("[data-widget-controls]").get_by_text(GONE)
        expect(asks).to_be_visible()
        # The table keeps the block it had.
        _shows(page, "Block 174")

        _menu_of(page, BLOCK).select_option("7")
        expect(asks).to_have_count(0)
        visitor.waits_for_runs(2)
        visitor.waits_for("block 7's row", lambda: _shows(page, "Block 7"))
        visitor.waits_for("a list with the pick", lambda: _lists(_menu_of(page, BLOCK), ["7"], "7"))
        assert len(_runs_started(visitor.asked)) == 2, "two picks, two runs" + visitor.story()

    def test_the_picture_of_a_pick_that_is_gone(self, visitor):
        visitor.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        park_pointer(visitor.page)
        save_workflow_test_screenshot(visitor.page, STEM, test_name="gone_on_a_dashboard", sweep_toasts=True)

"""Playwright E2E: a narrow node's header shows its name, and says what it is.

A node resizes down to 200 px. Its header holds Play, its icon, its name over
its type, its pills, its run status and its tools (the editor's tabs, Minimize,
its menu and Delete node), which show only while the pointer is over the node or
the node is selected. A name once gave its room to all of them: a Vega-Lite node
300 px wide showed its name as one stroke of its "V", and a narrow node of the
Chicago Loop example no name at all (the frame audit of #1252).

The header makes room for its name a step at a time
(``components/nodes/useHeaderFit.ts``): its pills go compact, its tabs are icons,
its tabs and Minimize are in the node's menu alone, and last so are Rename and
Delete node, and its status goes.

Three Python nodes, run, in the default box (525 px), 300 px wide and 200 px
wide, the least a node takes, and two charts of a package and two loaders with a
DATASET pill, 340 px and 525 px wide, with one long name:

* with the pointer away and with it over the node, each name shows at least its
  floor, 64 px, or whole when shorter, over the type, which names the package;
* the name and Play each take a click with the pointer away: the hidden tools
  cover neither;
* the pill is its icon alone on the narrow loader and whole on the wide one, and
  takes a click in one place whether the pointer is over the node or not;
* a node with room has its tabs in words; the 300 px one has neither tabs nor
  Minimize, and the 200 px one its menu alone;
* what a header has no room for is in the node's menu, and works from there;
* close-ups of the 200 px node with the pointer away and over it, and of the
  300 px node with the pointer over it.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_narrow_node_header_e2e.py -v
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect

import pytest

from .utils import (
    CLOSEUP_MAX_DIFF_RATIO,
    CLOSEUP_PIXEL_THRESHOLD,
    choose_in_node_menu,
    close_node_menu,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    node_selector,
    open_node_menu,
    require_owner_view,
    run_node_and_wait,
    save_workflow_test_screenshot,
    stub_login_and_enter_workflow,
    wait_for_node_still,
    zoom_in_on,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

#: The least a title shows in its header (``TITLE_FLOOR_PX`` in useHeaderFit.ts).
TITLE_FLOOR_PX = 64

DEFAULT, W300, W200 = "header-default", "header-300", "header-200"
CHART_340, CHART_525 = "narrow-chart", "wide-chart"
PILL_340, PILL_525 = "narrow-loader", "wide-loader"
LONG_NAME = "Mean accumulated shadow by scenario"
CHART_TYPE = "Bars · Vega-Lite"
#: Each node: the width of its box, and the buttons its header has under the
#: pointer, tabs first. None for the default box.
NODES = {
    DEFAULT: (None, ["Code", "Widgets", "Minimize", "Node menu", "Delete node"]),
    W300: (300, ["Node menu", "Delete node"]),
    W200: (200, ["Node menu"]),
    CHART_340: (340, ["Node menu", "Delete node"]),
    CHART_525: (525, ["Widgets", "Grammar", "Output", "Minimize", "Node menu", "Delete node"]),
    PILL_340: (340, ["Node menu", "Delete node"]),
    PILL_525: (525, ["Code", "Widgets", "Minimize", "Node menu", "Delete node"]),
}
CHARTS = (CHART_340, CHART_525)
#: What each loader's pill says: nothing beside its icon where the name needs the room.
PILLS = {PILL_340: "", PILL_525: "DATASET"}
SAYS = {**{chart: CHART_TYPE for chart in CHARTS}, **{loader: "Data Loading" for loader in PILLS}}
DATASET = {"datasetId": "data.utk.chicago-boundary", "title": "Chicago boundary", "format": "geojson", "origin": "published"}

NAME = "A narrow node's header"


def _spec() -> dict:
    nodes = []
    x = 0
    for node_id, (width, _buttons) in NODES.items():
        box = {} if width is None else {"width": width, "height": 350}
        what = {"type": "curio.builtin/python-computation", "content": "return [1]"}
        if node_id in CHARTS:
            what = {"type": "curio.vega-lite/bars", "title": LONG_NAME}
        elif node_id in PILLS:
            what = {"type": "curio.builtin/data-loading", "title": LONG_NAME, "content": "return [1]"}
        nodes.append({
            "id": node_id, "x": x, "y": 0, "in": "DEFAULT", "out": "DEFAULT", "goal": "",
            "metadata": {"keywords": [], **({"datasetSource": DATASET} if node_id in PILLS else {})}, **what, **box,
        })
        x += (width or 525) + 100
    return {"dataflow": {
        "name": NAME,
        "task": "",
        "timestamp": 1789193389280,
        "provenance_id": NAME,
        "packages": ["curio.vega-lite@1"],
        "nodes": nodes,
        "edges": [],
    }}


#: A node's header as the page draws it: its name's width shown and whole (CSS
#: pixels) and its type, where its tools are and how they show, the buttons in
#: them, and whether the name, Play and each button take a click at their
#: middle. Boxes are screen pixels.
_HEADER_JS = """(id) => {
    const box = document.getElementById(`${id}resizable`);
    const header = box && box.querySelector(':scope > .curio-node-header');
    const title = header && header.querySelector('[data-curio-node-title]');
    const type = header && header.querySelector('[data-curio-node-type]');
    const tools = header && header.querySelector('.curio-node-tools');
    if (!header || !title || !type || !tools) return null;
    const rect = (el) => {
        const b = el.getBoundingClientRect();
        return [b.left, b.top, b.right, b.bottom].map((v) => Math.round(v * 10) / 10);
    };
    const takesTheClick = (el) => {
        if (!el) return null;
        const b = el.getBoundingClientRect();
        const hit = document.elementFromPoint((b.left + b.right) / 2, (b.top + b.bottom) / 2);
        return !!hit && el.contains(hit);
    };
    const play = header.querySelector('svg.fa-circle-play');
    const pill = header.querySelector('button[aria-label^="Reveal dataset "]');
    const name = (el) => el.textContent.trim() || el.getAttribute('aria-label');
    const buttons = [...tools.querySelectorAll('.nav-link, button')].filter((el) => el.getClientRects().length > 0);
    return {
        box: box.offsetWidth,
        title: (title.textContent || '').trim(),
        type: (type.textContent || '').trim(),
        shown: title.clientWidth,
        whole: title.scrollWidth,
        opacity: Number(getComputedStyle(tools).opacity),
        header: rect(header),
        tools: rect(tools),
        name: rect(title),
        status: header.querySelectorAll('[data-curio-node-status-word]').length,
        titleTakesTheClick: takesTheClick(title),
        playTakesTheClick: takesTheClick(play),
        pill: pill && {says: (pill.textContent || '').trim(), at: rect(pill), takesTheClick: takesTheClick(pill)},
        buttons: buttons.map(name),
        missed: buttons.filter((el) => !takesTheClick(el)).map(name),
    };
}"""


def _header(page, node_id: str) -> dict:
    found = page.evaluate(_HEADER_JS, node_id)
    assert found, f"{node_id} has no header with a title and tools"
    return found


def _below_its_floor(header: dict) -> bool:
    return header["shown"] < min(TITLE_FLOOR_PX, header["whole"]) - 1


def _point_at(page, node_id: str) -> None:
    """The pointer on the node's own bottom edge, its card's padding: over the
    node, on none of its controls."""
    zoom_in_on(page, node_id)
    card = page.locator(f'[id="{node_id}resizable"]').bounding_box()
    assert card, f"{node_id}'s card is not on screen"
    page.mouse.move(card["x"] + card["width"] / 2, card["y"] + card["height"] - 2)


def _wait_tools_shown(page, node_id: str) -> None:
    try:
        page.wait_for_function(
            f"(id) => (({_HEADER_JS})(id) || {{}}).opacity === 1", arg=node_id, timeout=5000,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"{node_id}'s tools did not show with the pointer over it: {page.evaluate(_HEADER_JS, node_id)}"
        ) from None


def _menu_rows(page, node_id: str) -> set[str]:
    """What the rows of *node_id*'s menu say."""
    rows = set(open_node_menu(page, node_id).get_by_role("menuitem").all_inner_texts())
    close_node_menu(page)
    return rows


def _closeup(page, node_id: str, test_name: str, *, pointed: bool) -> None:
    """A close-up of the node alone in view, with the pointer away from it or
    over it."""
    frame_nodes(page, [node_id])
    if pointed:
        _point_at(page, node_id)
        _wait_tools_shown(page, node_id)
    wait_for_node_still(page, node_id)
    save_workflow_test_screenshot(
        page,
        "narrow-node-header",
        test_name=test_name,
        pixel_threshold=CLOSEUP_PIXEL_THRESHOLD,
        max_diff_ratio=CLOSEUP_MAX_DIFF_RATIO,
        clip_selector=node_selector(node_id),
        fit_reactflow=False,
        closeup=True,
    )


def test_a_narrow_node_shows_its_name_and_type_and_its_menu_has_what_its_header_has_not(
    app_frontend: "FrontendPage", current_server: str, page, capsys,
):
    page.emulate_media(reduced_motion="reduce")
    spec = _spec()
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Narrow Header",
        username="narrow_node_header",
        project_name=NAME,
        project_spec=spec,
    )
    require_owner_view(page)
    for node_id in NODES:
        node_locator(page, node_id).wait_for(state="visible", timeout=45000)
    # The package's template has loaded once the header names it.
    for node_id in CHARTS:
        expect(node_locator(page, node_id).locator("[data-curio-node-type]")).to_have_text(CHART_TYPE, timeout=45000)

    for node_id in (DEFAULT, W300, W200):
        run_node_and_wait(page, node_id, node_type="python-computation", timeout_ms=120000)
    dismiss_toasts(page)
    # Each node in view, whole, in one framing: first the pointer on the bare
    # pane, so nothing points at a node and none is selected, and every node's
    # tools are hidden; then the pointer over it.
    at_rest, pointed = {}, {}
    for node_id in NODES:
        frame_nodes(page, [node_id])
        at_rest[node_id] = _header(page, node_id)
        _point_at(page, node_id)
        _wait_tools_shown(page, node_id)
        pointed[node_id] = _header(page, node_id)

    # Past pytest's capture, so a passing run's log holds the sizes too.
    with capsys.disabled():
        print(f"\n[narrow-node-header] at rest: {json.dumps(at_rest)}; pointed at: {json.dumps(pointed)}", flush=True)

    for when, headers in (("with nothing pointing at it", at_rest), ("with the pointer over it", pointed)):
        short = {node_id: h for node_id, h in headers.items() if _below_its_floor(h)}
        assert not short, (
            f"{when}, a node's name shows less than its floor ({TITLE_FLOOR_PX} px, or whole when shorter): "
            + "; ".join(
                f"{node_id} ({h['box']} px wide) shows {h['shown']} of its {h['whole']} px \"{h['title']}\""
                for node_id, h in short.items()
            )
        )
    for node_id, h in at_rest.items():
        assert h["opacity"] == 0, f"{node_id}'s tools show with nothing pointing at it: {h}"
        assert h["titleTakesTheClick"] and h["playTakesTheClick"], (
            f"with nothing pointing at {node_id}, something covers its name or Play: {h}"
        )
        assert h["type"] == SAYS.get(node_id, "Compute"), f"{node_id} does not say what it is: {h}"

    for node_id, h in pointed.items():
        (left, top, right, bottom), (t_left, t_top, t_right, t_bottom) = h["header"], h["tools"]
        assert left - 1 <= t_left and t_right <= right + 1 and top - 1 <= t_top and t_bottom <= bottom + 1, (
            f"with the pointer over {node_id}, its tools run past its header: {h}"
        )
        assert h["name"][2] <= t_left + 1, f"with the pointer over {node_id}, its tools reach its name: {h}"
        assert h["buttons"] == NODES[node_id][1], f"with the pointer over {node_id}, its header has {h['buttons']}"
        assert not h["missed"], f"with the pointer over {node_id}, {h['missed']} take no click where they are drawn: {h}"
    # A pill keeps its place and takes a click there, with the pointer away and over its node.
    for node_id, says in PILLS.items():
        rest, over = at_rest[node_id]["pill"], pointed[node_id]["pill"]
        assert rest and over and rest["says"] == over["says"] == says, f"{node_id}'s pill: {rest}, then {over}"
        assert rest["takesTheClick"] and over["takesTheClick"], f"{node_id}'s pill takes no click: {rest}, then {over}"
        assert all(abs(a - b) <= 1 for a, b in zip(rest["at"], over["at"])), f"{node_id}'s pill moved from {rest['at']} to {over['at']}"
    # The least node says its status with its icon's check alone.
    assert {node_id: h["status"] for node_id, h in at_rest.items()} == {node_id: int(node_id != W200) for node_id in NODES}

    # The close-ups: the 200 px node, the least a node takes, with the pointer
    # away and over it, and the 300 px node with the pointer over it.
    _closeup(page, W200, "at-rest-200-px", pointed=False)
    _closeup(page, W200, "pointer-over-200-px", pointed=True)
    _closeup(page, W300, "pointer-over-300-px", pointed=True)

    # What a header has no room for is in its node's menu, and works from there.
    rows = {node_id: _menu_rows(page, node_id) for node_id in (DEFAULT, W300)}
    assert not {"Show code", "Show widgets"} & rows[DEFAULT], rows
    assert {"Show code", "Show widgets", "Minimize"} <= rows[W300], rows
    choose_in_node_menu(page, W300, "Show widgets")
    expect(node_locator(page, W300).locator('.nav-link[data-rr-ui-event-key="widgets"]')).to_have_class(re.compile(r"\bactive\b"))
    choose_in_node_menu(page, W200, "Delete node")
    expect(node_locator(page, W200)).to_have_count(0, timeout=10000)

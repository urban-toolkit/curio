"""Playwright E2E: a narrow node's header shows its name.

A node's header holds Play, its title, its pills, its run status and its tools
(the editor's tabs, Save output, the gear, the icons, Minimize and Delete
node). The tools show only while the pointer is over the node or the node is
selected, and they kept their room in the row while hidden: in a narrow node
the title was left almost nothing. A Vega-Lite node 300 px wide showed its name
as one stroke of its "V". A node resizes down to 200 px, where the tools also
ran past the node's edge, which cut off Delete node.

Now the header makes room for its title a step at a time
(``components/nodes/useHeaderFit.ts``): first its pills go compact, as before,
then its tools step aside, out of the row while hidden. Shown, they are back in
the row, where the executed mark and the run status give way to them, the
title gives way next, and only then are the tools cut, from their start, so
Minimize and Delete node stay in the node. A node with room keeps its tools in
the row.

Three Python nodes, run, in the default box (525 px), 300 px wide and 200 px
wide, the least a node takes:

* with the pointer away, each one's title shows at least its floor, 64 px, or
  whole when shorter, and the title and Play each take a click: the hidden
  tools cover neither;
* the default node keeps its tools in the row;
* with the pointer over each narrow node, its tools show in the row, inside the
  header and after Play, and Play, the gear, Minimize and Delete node each take
  a click where they are drawn;
* in the 300 px node every tool shows whole, the editor's first tab taking a
  click, as in the row before;
* close-ups of the 200 px node with the pointer away and over it, and of the
  300 px node with the pointer over it.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_narrow_node_header_e2e.py -v
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .utils import (
    CLOSEUP_MAX_DIFF_RATIO,
    CLOSEUP_PIXEL_THRESHOLD,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    node_selector,
    read_node_error_text,
    require_owner_view,
    require_project_page,
    require_user_auth,
    run_all_and_wait,
    save_workflow_test_screenshot,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
    wait_for_node_still,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

#: The least a title shows in its header (``TITLE_FLOOR_PX`` in useHeaderFit.ts).
TITLE_FLOOR_PX = 64

#: Each node's id and the width of its box; None for the default box.
NODES = {
    "header-default": None,
    "header-300": 300,
    "header-200": 200,
}
NARROW = [node_id for node_id, width in NODES.items() if width is not None]
#: The narrow node with room for every tool once its title, its executed mark
#: and its run status give way.
ROOM_FOR_TOOLS = "header-300"

#: The controls that must take a click where they are drawn while the tools
#: show, by the name the checks give them.
POINTED_CONTROLS = {
    "playTakesTheClick": "Play",
    "gearTakesTheClick": "the gear",
    "minimizeTakesTheClick": "Minimize",
    "deleteTakesTheClick": "Delete node",
}

NAME = "A narrow node's header"


def _spec() -> dict:
    nodes = []
    x = 0
    for node_id, width in NODES.items():
        box = {} if width is None else {"width": width, "height": 350}
        nodes.append({
            "id": node_id, "type": "curio.builtin/python-computation", "x": x, "y": 0,
            "content": "return [1]", "in": "DEFAULT", "out": "DEFAULT", "goal": "",
            "metadata": {"keywords": []}, **box,
        })
        x += (width or 525) + 100
    return {"dataflow": {
        "name": NAME,
        "task": "",
        "timestamp": 1789193389280,
        "provenance_id": NAME,
        "nodes": nodes,
        "edges": [],
    }}


#: A node's header as the page draws it: its title's width shown and whole (CSS
#: pixels), where its tools are and how they show, how much of them is cut
#: (what they hold, from the first one's left to the last one's right, past
#: their own box), and whether the title and each control take a click at their
#: middle. Boxes and the cut are screen pixels.
_HEADER_JS = """(id) => {
    const box = document.getElementById(`${id}resizable`);
    const header = box && box.querySelector(':scope > .curio-node-header');
    const title = header && header.querySelector('[data-curio-node-title]');
    const tools = header && header.querySelector(':scope > .curio-node-tools');
    if (!header || !title || !tools) return null;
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
    const gear = header.querySelector('[data-tooltip="Node settings"]');
    const firstTab = tools.querySelector('.curio-node-tabs .nav-link');
    const minimize = tools.querySelector('[data-tooltip="Minimize"]');
    const del = tools.querySelector('[data-tooltip="Delete node"]');
    const held = [...tools.children].map((el) => el.getBoundingClientRect()).filter((b) => b.width > 0);
    const toolsBox = tools.getBoundingClientRect();
    const toolsCut = held.length
        ? Math.max(...held.map((b) => b.right)) - Math.min(...held.map((b) => b.left)) - toolsBox.width
        : 0;
    return {
        box: box.offsetWidth,
        title: (title.textContent || '').trim(),
        shown: title.clientWidth,
        whole: title.scrollWidth,
        aside: tools.classList.contains('curio-node-tools-aside'),
        position: getComputedStyle(tools).position,
        opacity: Number(getComputedStyle(tools).opacity),
        header: rect(header),
        tools: rect(tools),
        toolsCut: Math.round(toolsCut * 10) / 10,
        play: play ? rect(play) : null,
        titleTakesTheClick: takesTheClick(title),
        playTakesTheClick: takesTheClick(play),
        gearTakesTheClick: takesTheClick(gear),
        firstTabTakesTheClick: takesTheClick(firstTab),
        minimizeTakesTheClick: takesTheClick(minimize),
        deleteTakesTheClick: takesTheClick(del),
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


def test_a_narrow_node_shows_its_name_and_its_tools_when_pointed_at(
    app_frontend: "FrontendPage", current_server: str, page, capsys,
):
    require_project_page()
    require_user_auth()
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

    run_all_and_wait(page, timeout_ms=180000)
    for node_id in NODES:
        status = wait_for_node_settled(page, node_id, node_type="python-computation", timeout_ms=120000)
        detail = read_node_error_text(node_locator(page, node_id)) if status == "error" else ""
        assert status == "done", f"{node_id} did not run: {detail}"
    dismiss_toasts(page)
    # Every node in view, the pointer on the bare pane: nothing points at a
    # node and none is selected, so every node's tools are hidden.
    frame_nodes(page, list(NODES))
    at_rest = {node_id: _header(page, node_id) for node_id in NODES}

    pointed = {}
    for node_id in NARROW:
        _point_at(page, node_id)
        _wait_tools_shown(page, node_id)
        pointed[node_id] = _header(page, node_id)

    # Past pytest's capture, so a passing run's log holds the sizes too.
    with capsys.disabled():
        print(f"\n[narrow-node-header] at rest: {json.dumps(at_rest)}; pointed at: {json.dumps(pointed)}", flush=True)

    short = {node_id: h for node_id, h in at_rest.items() if _below_its_floor(h)}
    assert not short, (
        "with nothing pointing at it, a node's title shows less than its floor "
        f"({TITLE_FLOOR_PX} px, or whole when shorter): "
        + "; ".join(
            f"{node_id} ({h['box']} px wide) shows {h['shown']} of its {h['whole']} px \"{h['title']}\""
            for node_id, h in short.items()
        )
    )
    default = at_rest["header-default"]
    assert not default["aside"] and default["position"] == "static", (
        f"the node in the default box, which has room for its title, took its tools out of the row: {default}"
    )
    for node_id, h in at_rest.items():
        assert h["opacity"] == 0, f"{node_id}'s tools show with nothing pointing at it: {h}"
        assert h["titleTakesTheClick"] and h["playTakesTheClick"], (
            f"with nothing pointing at {node_id}, something covers its title or Play: {h}"
        )

    for node_id, h in pointed.items():
        assert h["position"] == "static", f"with the pointer over {node_id}, its tools are not in the row: {h}"
        (left, top, right, bottom), (t_left, t_top, t_right, t_bottom) = h["header"], h["tools"]
        assert left - 1 <= t_left and t_right <= right + 1 and top - 1 <= t_top and t_bottom <= bottom + 1, (
            f"with the pointer over {node_id}, its tools run past its header: {h}"
        )
        assert h["play"] and h["play"][2] <= t_left, f"with the pointer over {node_id}, its tools reach Play: {h}"
        missed = [name for key, name in POINTED_CONTROLS.items() if not h[key]]
        assert not missed, (
            f"with the pointer over {node_id}, {', '.join(missed)} take no click where they are drawn: {h}"
        )
    h = pointed[ROOM_FOR_TOOLS]
    assert h["toolsCut"] <= 1 and h["firstTabTakesTheClick"], (
        f"with the pointer over {ROOM_FOR_TOOLS}, which has room for every tool once its title, its executed "
        f"mark and its run status give way, its tools are cut by {h['toolsCut']} px: {h}"
    )

    # The close-ups: the 200 px node, the least a node takes, with the pointer
    # away (its name) and over it (its tools, Minimize and Delete node last),
    # and the 300 px node with the pointer over it (every tool whole).
    _closeup(page, "header-200", "at-rest-200-px", pointed=False)
    _closeup(page, "header-200", "pointer-over-200-px", pointed=True)
    _closeup(page, ROOM_FOR_TOOLS, "pointer-over-300-px", pointed=True)

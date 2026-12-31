"""Playwright E2E: a node's header is safe to click, and its menu has the rest.

People were afraid of clicking the wrong thing on a node. A click on its name
renamed it, ten small icons came up under the pointer and pushed the name
aside, and Delete was 4 px from Minimize. What jsdom has no layout to say is
checked here, in the browser:

1. As the pointer arrives, nothing that shows at rest moves: Play, the icon, the
   name, its type and the pin keep their places, at 525, 300 and 200 px. Only
   the run's word gives its place to the tools, and only the name's end is cut.
   At rest a name shows whole where the row has room for it, and what is hidden
   takes no press.
2. A mouse's click on the name, the icon or the empty header selects the node
   and does nothing else.
3. The menu, by "..." and by a right-click, has one size at 20%, 50% and 200%
   zoom, stays in the window and never lies over its node.
4. By keyboard, its arrows move through it and not the node, Escape gives the
   focus back to its button, Rename opens the name's field, and Delete after it
   still deletes the node.
5. A node that runs says so with a spinner around Play, also while its buttons
   have the place of the word that says it.
6. A folded node keeps its icon and what it is, and opens from its menu.
7. A node's icon is what its package's manifest names: with another name there,
   the palette, the canvas and the folded node show that icon.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_node_header_e2e.py -v
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect

from .test_saved_package_nodes_e2e import _node, _spec
from .utils import (
    choose_in_node_menu,
    close_node_menu,
    dismiss_toasts,
    end_routes,
    frame_node,
    hold_node_execution,
    node_locator,
    node_menu,
    open_tools_palette,
    park_pointer,
    point_at_node,
    press_header_button,
    release_node_execution,
    require_owner_view,
    run_node_and_wait,
    save_workflow_test_screenshot,
    select_node,
    settled_viewport,
    stub_login_and_enter_workflow,
    wait_for_held_node_execution,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

SCREENSHOT_STEM = "node-header"
#: The least a title shows in its header (``TITLE_FLOOR_PX`` in useHeaderFit.ts).
TITLE_FLOOR_PX = 64
NAME = "Minutes of shadow per park"
CHART_TYPE = "curio.vega-lite/dots-with-a-range"
PYTHON, CHART, PINNED = "header-python", "header-chart", "header-pinned"
NARROW_CHART, NARROW_PINNED, LEAST_CHART = "header-chart-300", "header-pinned-300", "header-chart-200"

#: Each node: its type, the width of its box, whether it is on the dashboard,
#: and the buttons its header shows under the pointer, tabs first.
EVERY_TAB = ["Widgets", "Grammar", "Output"]
NODES = {
    PYTHON: ("curio.builtin/python-computation", 525, False, ["Code", "Widgets", "Minimize", "Node menu", "Delete node"]),
    CHART: (CHART_TYPE, 525, False, [*EVERY_TAB, "Minimize", "Node menu", "Delete node"]),
    PINNED: (CHART_TYPE, 525, True, [*EVERY_TAB, "Minimize", "Node menu", "Delete node"]),
    NARROW_CHART: (CHART_TYPE, 300, False, ["Node menu", "Delete node"]),
    NARROW_PINNED: (CHART_TYPE, 300, True, ["Node menu", "Delete node"]),
    LEAST_CHART: (CHART_TYPE, 200, False, ["Node menu"]),
}


def _dataflow() -> dict:
    nodes, x = [], 0
    for node_id, (node_type, width, pinned, _buttons) in NODES.items():
        content = "return [1]" if node_id == PYTHON else ""
        nodes.append({
            **_node(node_id, node_type, NAME, (x, 0), content), "width": width, "height": 350,
            **({"dashboardPinned": True} if pinned else {}),
        })
        x += width + 100
    return _spec("A node's header", nodes, [], packages=["curio.vega-lite@1"])


def _enter(page, app_frontend, current_server, username: str) -> dict:
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Header User",
        username=username,
        project_name="A node's header",
        project_spec=_dataflow(),
    )
    require_owner_view(page)
    for node_id in NODES:
        # Its package's template is here once the header names the package.
        type_line = "Python Computation" if node_id == PYTHON else "Dots with a range · Vega-Lite"
        expect(node_locator(page, node_id).locator("[data-curio-node-type]")).to_have_text(type_line, timeout=60000)
        expect(node_locator(page, node_id).locator(".curio-node-header .curio-node-play")).to_have_count(1, timeout=30000)
    dismiss_toasts(page)
    return session


# A node's header as the page draws it. Each part's box from its card's corner,
# in the node's own px, whatever the zoom: null for one not drawn. `takes` says
# whether a press at the middle of a button reaches it.
_HEADER_JS = """(id) => {
    const card = document.getElementById(`${id}resizable`);
    const header = card && card.querySelector(':scope > .curio-node-header');
    if (!header) return null;
    const from = card.getBoundingClientRect();
    const zoom = from.width / card.offsetWidth;
    const box = (el) => {
        const b = el && el.getBoundingClientRect();
        if (!b || !b.width) return null;
        return [b.left - from.left, b.top - from.top, b.right - from.left, b.bottom - from.top]
            .map((v) => Math.round((v / zoom) * 10) / 10);
    };
    const part = (selector) => header.querySelector(selector);
    const title = part('[data-curio-node-title]');
    const tools = part('.curio-node-tools');
    const status = part('[data-curio-node-status-word]');
    const name = (el) => el.textContent.trim() || el.getAttribute('aria-label');
    const buttons = [...tools.querySelectorAll('.nav-link, button')].filter((el) => el.getClientRects().length > 0);
    const takes = {};
    for (const el of [...buttons, part('.curio-node-pencil')].filter(Boolean)) {
        const b = el.getBoundingClientRect();
        const hit = document.elementFromPoint((b.left + b.right) / 2, (b.top + b.bottom) / 2);
        takes[name(el)] = !!hit && el.contains(hit);
    }
    return {
        width: card.offsetWidth,
        shown: Number(getComputedStyle(tools).opacity) === 1,
        still: {play: box(part('.curio-node-play')), icon: box(part('[data-curio-node-icon]')), pin: box(part('.curio-node-pin'))},
        title: box(title), type: box(part('[data-curio-node-type]')),
        titleShown: title.clientWidth, titleWhole: title.scrollWidth,
        status: status && status.getClientRects().length > 0 && getComputedStyle(status).visibility === 'visible'
            ? status.textContent.trim() : null,
        header: box(header), tools: box(tools), pencil: box(part('.curio-node-pencil')),
        buttons: buttons.map(name), takes,
    };
}"""


def _header(page, node_id: str) -> dict:
    found = page.evaluate(_HEADER_JS, node_id)
    assert found, f"{node_id} has no header"
    return found


def _point_at(page, node_id: str) -> dict:
    """The header with the pointer resting on the node's name, its tools shown."""
    point_at_node(page, node_id)
    try:
        page.wait_for_function(f"(id) => (({_HEADER_JS})(id) || {{}}).shown", arg=node_id, timeout=5000)
    except PlaywrightTimeoutError:
        raise AssertionError(f"{node_id}'s tools do not show under the pointer: {_header(page, node_id)}") from None
    return _header(page, node_id)


def _same(one, other, px: float = 0.6) -> bool:
    if one is None or other is None:
        return one is other
    return all(abs(a - b) <= px for a, b in zip(one, other))


# Gives the page the styles a touch screen has, where nothing hovers: the rules
# for a pointer that does no longer hold. Returns how many there were.
_NOTHING_HOVERS_JS = """() => {
    const rules = [...document.styleSheets].flatMap((sheet) => [...sheet.cssRules])
        .filter((rule) => rule instanceof CSSMediaRule && /\\(hover:\\s*hover\\)/.test(rule.conditionText));
    for (const rule of rules) rule.media.mediaText = 'not all';
    return rules.length;
}"""


def test_nothing_moves_as_the_pointer_arrives_but_the_status_which_gives_way(
    app_frontend: "FrontendPage", current_server: str, page, capsys,
):
    _enter(page, app_frontend, current_server, "node_header_still")
    run_node_and_wait(page, PYTHON, node_type="python-computation", timeout_ms=120000)
    dismiss_toasts(page)

    wrong: list[str] = []
    seen = {}
    for node_id, (_type, width, pinned, buttons) in NODES.items():
        frame_node(page, node_id, zoom=1.0)
        park_pointer(page, bare=True)
        settled_viewport(page)
        rest = _header(page, node_id)
        pointed = _point_at(page, node_id)
        seen[node_id] = {"rest": rest, "pointed": pointed}

        def check(right: bool, what: str) -> None:
            if not right:
                wrong.append(f"{node_id} ({width} px): {what}")

        check(rest["width"] == width, f"its box is {rest['width']} px wide")
        check(not rest["shown"], "its tools show with nothing pointing at it")
        # What shows at rest keeps its place, and the name and its type are cut only at their end.
        for part, box in rest["still"].items():
            check(_same(box, pointed["still"][part]), f"{part} moved from {box} to {pointed['still'][part]}")
        pin = rest["still"]["pin"]
        check((pin is not None) == pinned, f"its pin is {pin}")
        check(not pin or 0 <= pin[0] - rest["title"][2] <= 8, f"its pin, {pin}, stands apart from its name, {rest['title']}")
        for part in ("title", "type"):
            start = [rest[part][k] for k in (0, 1, 3)], [pointed[part][k] for k in (0, 1, 3)]
            check(_same(*start), f"the {part} moved from {rest[part]} to {pointed[part]}")
        # The run's word is there at rest, and its place is the tools' under the pointer.
        check(pointed["status"] is None, f"it still says {pointed['status']!r} beside its tools")
        if node_id == PYTHON:
            check(rest["status"] == "Done", f"at rest it says {rest['status']!r}")
        # At rest a name shows whole where the row has room; beside the tools it keeps its floor.
        if width == 525 and not pinned:
            check(rest["titleShown"] >= rest["titleWhole"], f"at rest its name shows {rest['titleShown']} of {rest['titleWhole']} px")
        check(rest["titleShown"] >= pointed["titleShown"], "its name shows more under the pointer than at rest")
        floor = min(TITLE_FLOOR_PX, pointed["titleWhole"]) - 1
        check(pointed["titleShown"] >= floor, f"beside its tools its name shows {pointed['titleShown']} px")
        # Its tools, each where a press reaches it, in the header and past the name.
        check(pointed["buttons"] == buttons, f"its tools are {pointed['buttons']}")
        check((pointed["pencil"] is not None) == (node_id != LEAST_CHART), f"its pencil is {pointed['pencil']}")
        missed = [name for name, reached in pointed["takes"].items() if not reached]
        check(not missed, f"a press on {missed} lands elsewhere")
        (left, top, right, bottom), tools = pointed["header"], pointed["tools"]
        check(left <= tools[0] and tools[2] <= right and top <= tools[1] and tools[3] <= bottom, f"its tools run out of the header: {tools}")
        ends = [box[2] for box in (pointed["title"], pointed["pencil"], pointed["still"]["pin"]) if box]
        check(max(ends) <= tools[0], f"its tools start at {tools[0]}, over what ends at {max(ends)}")
        # Hidden, nothing but a tab takes a press, Delete node least of all.
        pressed = [name for name, reached in rest["takes"].items() if reached and name not in ("Code", *EVERY_TAB)]
        check(not pressed, f"hidden, {pressed} take a press")

    # A finger shows nothing before it lands: on a touch screen a hidden tab takes none either.
    assert page.evaluate(_NOTHING_HOVERS_JS), "the page has no rule for a pointer that hovers, and Node.css has one"
    for node_id in (PYTHON, CHART, PINNED):
        frame_node(page, node_id, zoom=1.0)
        park_pointer(page, bare=True)
        settled_viewport(page)
        pressed = [name for name, reached in _header(page, node_id)["takes"].items() if reached]
        assert not pressed, f"on a touch screen, {node_id}'s hidden {pressed} take a press"

    # Past pytest's capture, so a passing run's log holds the sizes too.
    with capsys.disabled():
        print(f"\n[node-header] {json.dumps(seen)}", flush=True)
    assert not wrong, "\n".join(wrong)


# Points of a header: the name's start, the icon's middle, and the middle of
# the longest stretch that holds nothing, all on the page.
_SPOTS_JS = """(id) => {
    const header = document.querySelector(`[id="${id}resizable"] > .curio-node-header`);
    const middle = (el) => { const b = el.getBoundingClientRect(); return [(b.left + b.right) / 2, (b.top + b.bottom) / 2]; };
    const title = header.querySelector('[data-curio-node-title]').getBoundingClientRect();
    const y = (header.getBoundingClientRect().top + header.getBoundingClientRect().bottom) / 2;
    let best = null, start = null;
    for (let x = Math.ceil(title.right); x <= header.getBoundingClientRect().right; x += 1) {
        const bare = document.elementFromPoint(x, y) === header;
        if (bare && start === null) start = x;
        if (!bare && start !== null) { if (!best || x - start > best[1] - best[0]) best = [start, x]; start = null; }
    }
    return {
        name: [title.left + 4, (title.top + title.bottom) / 2],
        icon: middle(header.querySelector('[data-curio-node-icon]')),
        'empty header': best && [(best[0] + best[1]) / 2, y],
    };
}"""

_STATE_JS = """() => window.__curio_reactFlow.getNodes().map((n) => [n.id, n.data.title || '', !!n.data.minimized])"""


@pytest.mark.parametrize("spot", ["name", "icon", "empty header"])
def test_a_click_on_the_header_outside_its_buttons_selects_the_node_and_does_nothing_else(
    app_frontend: "FrontendPage", current_server: str, page, spot: str,
):
    _enter(page, app_frontend, current_server, f"node_header_click_{spot.split()[0]}")
    frame_node(page, CHART, zoom=1.0)
    park_pointer(page, bare=True)
    settled_viewport(page)
    before = page.evaluate(_STATE_JS)
    node = node_locator(page, CHART)
    expect(node).not_to_have_class(re.compile(r"\bselected\b"))

    # The pointer rests there first, as a person's does: its tools show.
    point_at_node(page, CHART)
    at = page.evaluate(_SPOTS_JS, CHART)[spot]
    assert at, f"{CHART}'s header has no {spot} to press"
    page.mouse.move(*at)
    page.mouse.click(*at)
    expect(node).to_have_class(re.compile(r"\bselected\b"), timeout=5000)
    page.wait_for_timeout(500)

    assert page.evaluate(_STATE_JS) == before, f"a click on the {spot} changed a node"
    expect(node.get_by_role("textbox", name="Node title")).to_have_count(0)
    expect(node_menu(page)).to_have_count(0)
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator('[data-curio-tools-palette-panel="true"]')).to_have_count(0)


# Puts node *id*'s corner at (left, top) of the window, at *zoom*.
_PUT_JS = """([id, left, top, zoom]) => {
    const flow = window.__curio_reactFlow;
    const pane = document.querySelector('.react-flow').getBoundingClientRect();
    const at = flow.getNodes().find((n) => n.id === id).position;
    flow.setViewport({x: left - pane.left - at.x * zoom, y: top - pane.top - at.y * zoom, zoom});
}"""

_BOXES_JS = """(id) => {
    const box = (el) => { const b = el.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom].map(Math.round); };
    const menu = document.querySelector('[role="menu"][aria-label="Node menu"]');
    return {menu: box(menu), size: [menu.offsetWidth, menu.offsetHeight],
            node: box(document.getElementById(`${id}resizable`))};
}"""


def test_the_menu_has_one_size_at_any_zoom_and_never_lies_over_its_node(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "node_header_menu")
    window = page.viewport_size
    # Where the node's corner is, and at what zoom: low in the window, where
    # the menu fits above it, and under the top bar, where it goes beside it.
    # Its whole header is in the window, or a click on "..." would scroll there.
    places = [((420, 430), 0.2), ((420, 430), 0.5), ((180, 430), 2.0), ((420, 100), 0.5), ((820, 100), 0.5)]
    sizes = {}
    for (left, top), zoom in places:
        page.evaluate(_PUT_JS, [CHART, left, top, zoom])
        settled_viewport(page)
        for way in ("the button", "a right-click"):
            what = f"by {way}, the node at ({left}, {top}) and {zoom:.0%}"
            if way == "the button":
                press_header_button(page, CHART, "Node menu")
            else:
                point_at_node(page, CHART)
                page.mouse.down(button="right")
                page.mouse.up(button="right")
            expect(node_menu(page)).to_be_visible(timeout=5000)
            boxes = page.evaluate(_BOXES_JS, CHART)
            (l, t, r, b), (nl, nt, nr, nb) = boxes["menu"], boxes["node"]
            sizes[what] = tuple(boxes["size"])
            assert l >= 0 and t >= 0 and r <= window["width"] and b <= window["height"], f"{what}: the menu leaves the window: {boxes}"
            assert r <= nl or l >= nr or b <= nt or t >= nb, f"{what}: the menu lies over its node: {boxes}"
            close_node_menu(page)
    assert len(set(sizes.values())) == 1, f"the menu's size changes: {sizes}"

    # The wheel, which moves the node away from under it, closes it.
    press_header_button(page, CHART, "Node menu")
    expect(node_menu(page)).to_be_visible(timeout=5000)
    park_pointer(page, bare=True)
    page.mouse.wheel(0, 40)
    expect(node_menu(page)).to_have_count(0, timeout=5000)

    frame_node(page, CHART, zoom=0.75)
    press_header_button(page, CHART, "Node menu")
    expect(node_menu(page)).to_be_visible(timeout=5000)
    save_workflow_test_screenshot(page, SCREENSHOT_STEM, test_name="menu", fit_reactflow=False)


def test_a_node_that_runs_shows_it_around_play_with_the_pointer_still_there(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "node_header_runs")
    frame_node(page, PYTHON, zoom=1.0)
    settled_viewport(page)
    node = node_locator(page, PYTHON)
    play, spinner = node.locator("svg.fa-circle-play"), node.get_by_role("img", name="Running", exact=True)
    point_at_node(page, PYTHON)
    before = _header(page, PYTHON)["still"]["play"]
    hold_node_execution(page)
    try:
        # A mouse's press of Play: the pointer stays there, so the buttons have the word's place.
        play.click()
        wait_for_held_node_execution(page)
        expect(spinner).to_be_visible(timeout=10000)
        running = _header(page, PYTHON)
        assert running["shown"] and running["status"] is None and _same(running["still"]["play"], before), running
        # Around Play, which stays where a press reaches it. It turns, so its box grows and shrinks around one middle.
        around, inside = ([box["x"] + box["width"] / 2, box["y"] + box["height"] / 2]
                          for box in (spinner.bounding_box(), play.bounding_box()))
        assert _same(around, inside, px=1), (around, inside)
        assert page.evaluate("([x, y]) => !!document.elementFromPoint(x, y)?.closest('svg.fa-circle-play')", inside)
    finally:
        release_node_execution(page)
    wait_for_node_done(page, PYTHON, node_type="python-computation", timeout_ms=120000)
    expect(play).to_be_visible()
    expect(spinner).to_have_count(0)


def test_the_menu_by_keyboard_moves_no_node_and_renames_one(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "node_header_keys")
    frame_node(page, CHART, zoom=0.8)
    settled_viewport(page)
    node = node_locator(page, CHART)
    where = "(id) => window.__curio_reactFlow.getNodes().find((n) => n.id === id).position"
    # Selected, the arrows would move it.
    page.mouse.click(*page.evaluate(_SPOTS_JS, CHART)["name"])
    expect(node).to_have_class(re.compile(r"\bselected\b"), timeout=5000)
    before = page.evaluate(where, CHART)

    opener = node.get_by_role("button", name="Node menu", exact=True)
    opener.focus()
    page.keyboard.press("Enter")
    rows = node_menu(page).locator("button")
    expect(rows.first).to_be_focused(timeout=5000)
    for _ in range(3):
        page.keyboard.press("ArrowDown")
    expect(rows.nth(3)).to_be_focused()
    page.keyboard.press("End")
    expect(node_menu(page).get_by_role("menuitem", name="Delete node", exact=True)).to_be_focused()
    page.keyboard.press("Escape")
    expect(node_menu(page)).to_have_count(0)
    expect(opener).to_be_focused()
    assert page.evaluate(where, CHART) == before, "an arrow in the menu moved the node"

    # Rename, chosen with the keys, opens the name's field, which takes the typing.
    page.keyboard.press("Enter")
    expect(rows.first).to_be_focused(timeout=5000)
    while page.evaluate("() => document.activeElement.textContent") != "Rename":
        page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(node.get_by_role("textbox", name="Node title")).to_be_focused(timeout=5000)
    page.keyboard.type("Shade by park")
    page.keyboard.press("Enter")
    expect(node.locator("[data-curio-node-title]")).to_have_text("Shade by park")
    expect(node.locator("[data-curio-node-type]")).to_have_text("Dots with a range · Vega-Lite")
    assert page.evaluate(where, CHART) == before

    # The canvas saw Enter go down on "..." and come up in the menu, so its own keys work at once.
    opener.focus()
    page.keyboard.press("Enter")
    expect(rows.first).to_be_focused(timeout=5000)
    page.keyboard.press("Escape")
    expect(node_menu(page)).to_have_count(0)
    expect(node).to_have_class(re.compile(r"\bselected\b"))
    page.keyboard.press("Delete")
    expect(node).to_have_count(0, timeout=5000)


#: A folded node's chip beside the card it folds: their stripes, shadows and
#: rings, which are the same, and the chip's size, as laid out.
_CHIP_JS = """(id) => {
    const look = (el) => {
        const s = getComputedStyle(el);
        return [s.borderLeftWidth, s.borderLeftColor, s.borderTopColor, s.borderRadius, s.boxShadow];
    };
    const chip = document.querySelector(`.react-flow__node[data-id="${id}"] .curio-node-chip`);
    return {chip: look(chip), card: look(document.getElementById(`${id}resizable`)), size: [chip.offsetWidth, chip.offsetHeight]};
}"""


def test_a_folded_node_still_says_what_it_is_and_opens_from_its_menu(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "node_header_folded")
    frame_node(page, CHART, zoom=1.0)
    select_node(page, CHART)
    press_header_button(page, CHART, "Minimize")
    node = node_locator(page, CHART)
    chip = node.locator(".curio-node-chip")
    expect(chip.locator("[data-curio-node-title]")).to_have_text(NAME, timeout=5000)
    expect(chip.locator("[data-curio-node-type]")).to_have_text("Dots with a range · Vega-Lite")
    expect(chip.locator('[data-curio-node-icon] svg[data-icon="arrows-left-right-to-line"]')).to_have_count(1)
    # The card's own stripe and shadow, with the ring of the node still selected.
    look = page.evaluate(_CHIP_JS, CHART)
    assert look["chip"] == look["card"] and look["chip"][0] == "4px" and "2px" in look["chip"][-1], look
    assert look["size"] == [250, 40], look

    choose_in_node_menu(page, CHART, "Open")
    expect(page.locator(f'[id="{CHART}resizable"]')).to_be_visible(timeout=5000)
    expect(chip).to_have_count(0)


def test_a_nodes_icon_is_the_one_its_packages_manifest_names(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The page reads a node's icon from the listing of the installed packages,
    which is their manifests. Here the listing names another for one chart, as
    an edit of that line in the installed package's manifest does."""
    def another_icon(route) -> None:
        answer = route.fetch()
        listing = answer.json()
        for package in listing.get("packages", []):
            for template in package.get("templates", []):
                if template["id"] == f"{CHART_TYPE}@1":
                    template["iconRef"] = "fa-solid:tree"
        route.fulfill(response=answer, json=listing)

    page.route(re.compile(r"/api/packages(\?.*)?$"), another_icon)
    try:
        _enter(page, app_frontend, current_server, "node_header_icon")
        tree = 'svg[data-icon="tree"]'
        node = node_locator(page, CHART)
        expect(node.locator(f".curio-node-header [data-curio-node-icon] {tree}")).to_have_count(1)
        choose_in_node_menu(page, CHART, "Minimize")
        expect(node.locator(f".curio-node-chip [data-curio-node-icon] {tree}")).to_have_count(1)
        palette = open_tools_palette(page, "packages")
        expect(palette.locator(f'[data-palette-item="{CHART_TYPE}@1"] {tree}')).to_have_count(1)
        # The others keep the one their own line names.
        expect(palette.locator('[data-palette-item="curio.vega-lite/donuts@1"] svg[data-icon="circle-notch"]')).to_have_count(1)
    finally:
        end_routes(page)

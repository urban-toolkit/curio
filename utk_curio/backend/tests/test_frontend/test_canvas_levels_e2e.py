"""Playwright E2E: zoomed out, a node shows a summary that can be read and used.

Far out, a node's code was too small to read and its buttons too small to press.
What needs a browser's layout, its container queries and React Flow's own
gestures is checked here:

1. At 35% and at 16% each kind of node shows what its card has room for, its
   text at one size on screen; at 75% it is whole. A chart keeps its output, with
   its name over its card and nothing over the chart. One that stands close under
   another has its name on a line between the two, which reaches neither chart. A
   name is whole where the canvas beside its card is free, and lies over no node.
   A note shows whole lines alone, and one too small for its text its heading,
   which goes on over the free canvas as a chart's name does. A folded node keeps
   its icon, as large.
2. The name over a chart is the node's: a click selects it, a drag moves it, a
   right-click opens its menu and a double-click zooms onto it.
3. A wheel past 50% while somebody types keeps their editor, what they typed and
   its undo, and no key of theirs deletes the node.
4. A summary's one button runs its node, and a change of level draws nothing
   again: the editor and the chart are the same elements, at the same size.
5. What a node does, by its manifest, shows as many whole lines as fit.
6. The tests' own ``play_node`` takes a chart that ran before its page showed
   anything of it as played, and looks for no second Play on it.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_canvas_levels_e2e.py -v
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect

from .test_saved_package_nodes_e2e import _edge, _node, _spec
from .utils import (
    assert_vega_canvas_rendered,
    dismiss_toasts,
    frame_node,
    node_locator,
    node_menu,
    park_pointer,
    play_node,
    read_node_code,
    require_owner_view,
    run_all_and_wait,
    save_workflow_test_screenshot,
    select_node,
    settled_viewport,
    stub_login_and_enter_workflow,
    wait_for_node_done,
)
from .utils.canvas_authoring import _PLAY_ACKNOWLEDGED_JS

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

SCREENSHOT_STEM = "canvas-levels"
LOADER, CODE, CHART, NOTE, FOLDED = "levels-loader", "levels-code", "levels-chart", "levels-note", "levels-folded"
#: A chart 80 px of the canvas under the other, as the examples stack theirs.
BELOW = "levels-chart-below"
#: A chart 1000 px wide, whose name is longer than a name goes past a card, and what it is besides.
WIDE, WIDE_NAME = "levels-chart-wide", "How much shade each hour of the day has"
#: A note too small for its text far out, with nothing to its right.
SMALL, SMALL_NAME = "levels-note-small", "1. A park at lunchtime"
#: Where a card's own strip ends, over its chart: its padding, its header and the gap under it.
STRIP = 42
#: A card's box in the canvas's own px, and the gap between two.
WIDTH, HEIGHT, STEP = 525, 350, 625
#: The one size of a summary's text on screen, in px.
TEXT_PX = 11

ROWS = 'import pandas as pd\n\nreturn pd.DataFrame({"hour": [6, 9, 12, 15], "shade": [92, 61, 30, 45]})\n'
BARS = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "width": "container", "height": "container", "mark": "bar",
    "encoding": {
        "x": {"field": "hour", "type": "ordinal"},
        "y": {"field": "shade", "type": "quantitative"},
    },
})


def _dataflow() -> dict:
    nodes = [
        _node(LOADER, "curio.builtin/data-loading", "Shade readings", (0, 0), ROWS),
        _node(CODE, "curio.builtin/python-computation", "Only the mornings", (STEP, 0), "return input_0[input_0.hour < 12]\n"),
        _node(CHART, "curio.builtin/vis-vega", "Shade by hour", (2 * STEP, 0), BARS),
        _node(BELOW, "curio.builtin/vis-vega", "The same hours", (2 * STEP, HEIGHT + 80), BARS),
        _node(NOTE, "curio.builtin/note", "Why mornings", (0, 450),
              "- The park closes at noon.\n- Its east side lies in the shade of the towers until ten.\n"
              "- The benches stand along its north path.\n- The lunch stands open at eleven."),
        _node(SMALL, "curio.builtin/note", SMALL_NAME, (3 * STEP + 300, 450), "How much sun its benches get at noon."),
        {**_node(FOLDED, "curio.builtin/python-computation", "Folded away", (STEP, 450), "return [1]\n"), "minimized": True},
        _node(WIDE, "curio.builtin/vis-vega", WIDE_NAME, (STEP, 900), BARS),
    ]
    for node in nodes:
        node.update(width=1000 if node["id"] == WIDE else WIDTH, height=HEIGHT)
    next(node for node in nodes if node["id"] == SMALL).update(width=420, height=180)
    return _spec("Levels of detail", nodes, [_edge(LOADER, CODE), *(_edge(CODE, chart) for chart in (CHART, BELOW, WIDE))])


def _enter(page, app_frontend, current_server, username: str, spec: dict | None = None, node_id: str = CHART) -> None:
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Levels User",
        username=username,
        project_name="Levels of detail",
        project_spec=spec or _dataflow(),
    )
    require_owner_view(page)
    expect(node_locator(page, node_id)).to_have_count(1, timeout=45000)
    dismiss_toasts(page)


# Puts the middle of the dataflow's upper row, or of node *id*, in the middle of the pane.
_AT_ZOOM_JS = """([id, zoom]) => {
    const flow = window.__curio_reactFlow;
    const node = id && flow.getNodes().find((n) => n.id === id);
    const [x, y] = node ? [node.position.x + 262, node.position.y + 175] : [%d, 400];
    flow.setCenter(x, y, {zoom, duration: 0});
}""" % (STEP + WIDTH // 2)


def _at(page, zoom: float, node_id: str | None = None) -> None:
    page.evaluate(_AT_ZOOM_JS, [node_id, zoom])
    assert abs(settled_viewport(page)["zoom"] - zoom) < 0.001
    # What keeps one size on screen takes it once the view rests (SIZE_SETTLE_MS).
    page.wait_for_timeout(200)


# What node *id* shows, as the page draws it: the words that can be seen in what
# stands for it, the size of their text and of Play on screen, and its card.
_SHOWN_JS = """(id) => {
    const seen = (el) => {
        const b = el && el.getBoundingClientRect();
        return !!b && b.width > 1 && b.height > 1 && getComputedStyle(el).visibility === 'visible' && el.getClientRects().length > 0;
    };
    const box = (el) => { const b = el.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const caption = document.querySelector(`[data-curio-caption-of="${id}"]`);
    const stand = caption || node.querySelector('[data-curio-node-summary]');
    const zoom = window.__curio_reactFlow.getViewport().zoom;
    // What has no room beside a name wraps out of the sight of the box they share.
    const words = (kind) => {
        const el = stand && stand.querySelector(`[data-curio-summary-${kind}]`);
        if (!seen(el)) return null;
        const [, top, , bottom] = box(el), [, from, , to] = box(el.parentElement);
        return top < to - 2 && bottom > from + 2 ? el.textContent.trim() : null;
    };
    const name = stand && stand.querySelector('[data-curio-summary-name]');
    const card = node.querySelector('.curio-node-card');
    const others = [...document.querySelectorAll('.react-flow__node')].filter((el) => el !== node);
    const lies = (el, over) => {
        const [l, t, r, b] = box(el), [l2, t2, r2, b2] = box(over);
        return l < r2 - 1 && r > l2 + 1 && t < b2 - 1 && b > t2 + 1;
    };
    const play = [...node.querySelectorAll('.curio-node-play svg.fa-circle-play')].filter(seen);
    return {
        name: words('name'), type: words('type'), dataType: words('data-type'), status: words('status'),
        facts: stand ? [...stand.querySelectorAll('[data-curio-summary-fact]')].filter(seen).map((el) => el.textContent) : [],
        icon: seen(stand && stand.querySelector('[data-curio-summary-icon]')),
        text: name ? parseFloat(getComputedStyle(name).fontSize) * zoom : null,
        // Nothing of the name is cut, and what stands for the node lies over these others. The font's own
        // box is a little taller than two lines set close, by less than a pixel of the screen.
        whole: !!name && name.scrollWidth <= name.clientWidth + 1 && (name.scrollHeight - name.clientHeight) * zoom <= 1,
        over: stand ? others.filter((el) => lies(stand, el)).map((el) => el.dataset.id) : [],
        plays: play.map((el) => el.getBoundingClientRect().height),
        header: seen(node.querySelector('.curio-node-header')),
        corner: seen(node.querySelector('.resizer')),
        card: card && seen(card) ? box(card) : null,
        stand: stand ? box(stand) : null,
    };
}"""


def _shown(page, node_id: str) -> dict:
    return page.evaluate(_SHOWN_JS, node_id)


def _name_between_two_charts(page, zoom: float) -> None:
    """The lower chart's name can be read, on a line between the upper chart's
    card and the lower one's own chart, whole and over no other node."""
    upper, lower = _shown(page, CHART), _shown(page, BELOW)
    assert lower["name"] == "The same hours" and 9 <= lower["text"] <= TEXT_PX + 0.6, lower
    assert not lower["icon"] and lower["type"] is None, lower
    (_l, top, _r, bottom), card = lower["stand"], lower["card"]
    assert top >= upper["card"][3] - 1, f"at {zoom:.0%} the lower chart's name reaches the upper one: {upper} {lower}"
    assert bottom <= card[1] + (STRIP + 1) * zoom + 1, f"at {zoom:.0%} its name reaches its own chart: {lower}"
    assert lower["whole"] and lower["over"] == [], f"at {zoom:.0%} {lower}"


# The lines of node *id*'s summary of which a part shows and a part is cut away: each line's text runs, and how much of them shows.
_CUT_LINES_JS = """(id) => {
    const root = document.querySelector(`.react-flow__node[data-id="${id}"] [data-curio-node-summary]`);
    const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), cut = [];
    while (texts.nextNode()) {
        const text = texts.currentNode, range = document.createRange();
        range.selectNodeContents(text);
        for (const line of range.getClientRects()) {
            let [top, bottom] = [line.top, line.bottom];
            for (let el = text.parentElement; el; el = el === root ? null : el.parentElement) {
                if (getComputedStyle(el).overflowY === 'visible') continue;
                const box = el.getBoundingClientRect();
                [top, bottom] = [Math.max(top, box.top), Math.min(bottom, box.bottom)];
            }
            const shows = bottom - top;
            if (shows > 1.5 && shows < line.height - 1.5) cut.push([text.textContent.trim(), shows, line.height]);
        }
    }
    return cut;
}"""

# How wide a folded node's icon is on screen.
_CHIP_ICON_JS = """(id) =>
    document.querySelector(`.react-flow__node[data-id="${id}"] .curio-node-chip [data-curio-node-icon]`).getBoundingClientRect().width"""

# Whether the dot on the top edge of node *id*'s card lies under its name.
_TOP_DOT_UNDER_JS = """(id) => {
    const b = document.querySelector(`.react-flow__node[data-id="${id}"] .react-flow__handle-top`).getBoundingClientRect();
    return !!document.elementFromPoint((b.left + b.right) / 2, (b.top + b.bottom) / 2)?.closest(`[data-curio-caption-of="${id}"]`);
}"""


def test_each_node_shows_what_its_card_has_room_for_at_one_size_on_screen(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "levels_shown")
    # Never run, a node has nothing to be out of date, though the canvas has yet to run it.
    _at(page, 0.35)
    assert _shown(page, CODE)["status"] == "Not run yet", _shown(page, CODE)
    expect(page.locator("[data-curio-node-summary] [data-curio-node-mark]")).to_have_count(0)

    run_all_and_wait(page)
    for node_id in (CHART, BELOW, WIDE):
        wait_for_node_done(page, node_id, node_type="vis-vega")
    park_pointer(page)

    _at(page, 0.35)
    loader, code, chart, note = (_shown(page, node_id) for node_id in (LOADER, CODE, CHART, NOTE))
    assert (loader["name"], loader["dataType"]) == ("Shade readings", "Table"), loader
    assert (code["name"], code["type"]) == ("Only the mornings", "Python Computation"), code
    assert (chart["name"], note["name"]) == ("Shade by hour", "Why mornings"), (chart, note)
    # A card of 184 by 122 px has room for how the last run went and what there is to say besides.
    assert (loader["facts"], loader["status"]) == (["Defined in code"], "Done"), loader
    assert (code["facts"], code["status"]) == (["Gives a table"], "Done"), code
    for shown in (loader, code, chart, note):
        assert not shown["header"] and not shown["corner"], shown
        assert abs(shown["text"] - TEXT_PX) < 0.6, shown
    # One large button on a summary, none on a picture or a note.
    for shown in (loader, code):
        assert len(shown["plays"]) == 1 and 23 <= shown["plays"][0] <= 27, shown
    assert chart["plays"] == note["plays"] == [], (chart, note)
    # The chart's name stands over its card, no wider than it.
    (left, top, right, _bottom), (l, _t, r, b) = chart["card"], chart["stand"]
    assert b <= top + 1 and l >= left - 1 and r <= right + 1, chart
    _name_between_two_charts(page, 0.35)
    assert 20 <= page.evaluate(_CHIP_ICON_JS, FOLDED) <= 24
    save_workflow_test_screenshot(page, SCREENSHOT_STEM, test_name="summaries", fit_reactflow=False)

    # No line of a note is cut through, whatever its card has room for.
    cut = {}
    for zoom in (0.1, 0.13, 0.16, 0.2, 0.25, 0.3, 0.35, 0.42):
        _at(page, zoom)
        cut.update({(zoom, node_id): lines for node_id in (NOTE, SMALL) if (lines := page.evaluate(_CUT_LINES_JS, node_id))})
    assert not cut, cut

    # A card of 84 by 56 px: the icon and the name, still as large.
    _at(page, 0.16)
    for node_id, name in ((LOADER, "Shade readings"), (CODE, "Only the mornings"), (CHART, "Shade by hour")):
        shown = _shown(page, node_id)
        assert shown["icon"] and shown["name"] == name and abs(shown["text"] - TEXT_PX) < 0.6, shown
        assert shown["plays"] == [] and shown["status"] is None and shown["facts"] == [], shown
        assert shown["whole"] and shown["over"] == [], shown
    # A card of 67 by 29 px: a note's heading alone, on a line that goes on past it.
    small = _shown(page, SMALL)
    (left, top, right, bottom), stand = small["card"], small["stand"]
    assert small["name"] == SMALL_NAME and small["whole"] and small["over"] == [], small
    assert abs(small["text"] - TEXT_PX) < 0.6 and stand[2] > right + 20, small
    assert stand[0] >= left - 1 and stand[1] >= top - 1 and stand[3] <= bottom + 1, small
    _name_between_two_charts(page, 0.16)
    assert page.evaluate(_TOP_DOT_UNDER_JS, BELOW), "the dot on the lower chart's top edge is drawn over its name"
    assert 20 <= page.evaluate(_CHIP_ICON_JS, FOLDED) <= 24
    save_workflow_test_screenshot(page, SCREENSHOT_STEM, test_name="far-out", fit_reactflow=False)

    # A name has its card's whole width, and says what the node is where that fits.
    _at(page, 0.35, WIDE)
    wide = _shown(page, WIDE)
    assert (wide["name"], wide["type"], wide["whole"]) == (WIDE_NAME, "Vega-Lite", True), wide

    # A card of 71 by 47 px still has room for a name of two lines.
    _at(page, 0.135)
    code = _shown(page, CODE)
    assert code["icon"] and code["whole"] and code["name"] == "Only the mornings", code
    assert abs(code["text"] - TEXT_PX) < 0.6, code

    # Nearer, everything has room: what the node gives, and how its run went.
    _at(page, 0.48)
    code = _shown(page, CODE)
    assert code["facts"] == ["Gives a table"] and code["status"] == "Done", code
    assert _shown(page, LOADER)["facts"] == ["Defined in code"], _shown(page, LOADER)

    _at(page, 0.75, CODE)
    whole = _shown(page, CODE)
    assert whole["header"] and whole["stand"] is None, whole
    expect(page.locator("[data-curio-node-summary]")).to_have_count(0)


def test_the_name_over_a_chart_is_the_nodes_to_click_drag_and_open(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "levels_caption")
    run_all_and_wait(page)
    wait_for_node_done(page, CHART, node_type="vis-vega")
    _at(page, 0.35)
    node = node_locator(page, CHART)
    name = page.locator(f'[data-curio-caption-of="{CHART}"] [data-curio-summary-name]')
    expect(name).to_have_text("Shade by hour")
    where = "(id) => window.__curio_reactFlow.getNodes().find((n) => n.id === id).position"
    before = page.evaluate(where, CHART)

    name.click()
    expect(node).to_have_class(re.compile(r"\bselected\b"), timeout=5000)
    assert page.evaluate(where, CHART) == before
    # The canvas beside the name is the canvas's.
    stand = _shown(page, CHART)["stand"]
    page.mouse.click(stand[2] + 12, (stand[1] + stand[3]) / 2)
    expect(node).not_to_have_class(re.compile(r"\bselected\b"), timeout=5000)

    # The chart itself is the chart's: a press in its middle meets no name or summary.
    left, top, right, bottom = _shown(page, CHART)["card"]
    middle = [(left + right) / 2, (top + bottom) / 2]
    assert page.evaluate(
        "([x, y, id]) => !!document.elementFromPoint(x, y)?.closest('#vega' + CSS.escape(id))", [*middle, CHART]
    ), "something lies over the chart"

    box = name.bounding_box()
    at = (box["x"] + 10, box["y"] + box["height"] / 2)
    page.mouse.move(*at)
    page.mouse.down()
    page.mouse.move(at[0] + 35, at[1] + 70, steps=8)
    page.mouse.up()
    after = page.evaluate(where, CHART)
    assert abs(after["x"] - before["x"] - 100) < 12 and abs(after["y"] - before["y"] - 200) < 12, (before, after)
    # Its name goes with it.
    (left, top, _r, _b), (l, _t, _r2, b) = (_shown(page, CHART)[part] for part in ("card", "stand"))
    # From the card's edge on, past its stripe.
    assert abs(l - left) < 2.5 and 0 <= top - b + 1 < 15, _shown(page, CHART)

    name.click(button="right")
    expect(node_menu(page)).to_be_visible(timeout=5000)
    assert node_menu(page).locator("button").first.text_content().startswith("Run this node")
    page.keyboard.press("Escape")
    expect(node_menu(page)).to_have_count(0)

    name.dblclick()
    page.wait_for_function("() => window.__curio_reactFlow.getViewport().zoom >= 0.5", timeout=10000)
    settled_viewport(page)
    expect(name).to_have_count(0)
    expect(node.locator("[data-curio-node-title]")).to_be_visible()


def test_a_wheel_past_the_line_keeps_an_editor_somebody_types_in(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "levels_typing")
    frame_node(page, CODE, zoom=0.7)
    settled_viewport(page)
    node = node_locator(page, CODE)
    # Selected, so that a Backspace the editor does not take would delete it.
    select_node(page, CODE)
    node.locator(".monaco-editor .view-lines").first.click()
    expect(node).to_have_class(re.compile(r"\bselected\b"), timeout=5000)
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type("# typed")
    assert read_node_code(page, CODE).rstrip().endswith("# typed")

    # The wheel, over the bare pane, takes the canvas past the line.
    park_pointer(page, bare=True)
    for _ in range(12):
        page.mouse.wheel(0, 200)
        page.wait_for_timeout(50)
        if page.evaluate("() => window.__curio_reactFlow.getViewport().zoom") < 0.4:
            break
    settled_viewport(page)
    expect(page.locator("[data-curio-far]")).to_have_count(1)
    assert _shown(page, CODE)["header"] and _shown(page, CODE)["stand"] is None, "the node somebody types in became a summary"
    assert _shown(page, LOADER)["stand"], "the nodes around it did not"

    # A press on Play there runs it, and leaves it whole.
    node.locator(".curio-node-header svg.fa-circle-play").click()
    wait_for_node_done(page, CODE, node_type="python-computation")
    assert _shown(page, CODE)["header"], "a press on its Play took the node away"
    node.locator(".monaco-editor .view-lines").first.click()
    page.keyboard.press("ControlOrMeta+End")

    page.keyboard.press("Backspace")
    expect(node).to_have_count(1)
    assert read_node_code(page, CODE).rstrip().endswith("# type")
    page.keyboard.press("ControlOrMeta+z")
    page.keyboard.press("ControlOrMeta+z")
    assert "# type" not in read_node_code(page, CODE), "its undo is gone"

    # Left, it is a summary like the rest.
    x, y = park_pointer(page, bare=True)
    page.mouse.click(x, y)
    page.wait_for_function(f"() => !!(({_SHOWN_JS})('{CODE}')).stand", timeout=5000)


def test_far_out_a_name_can_be_typed_and_no_corner_resizes_a_chart(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "levels_far_rename")
    run_all_and_wait(page)
    wait_for_node_done(page, CHART, node_type="vis-vega")
    # A card of 42 by 28 px: its icon alone, or its name over it; and a note of 34 by 14 px.
    for node_id, name in ((CODE, "Mornings"), (CHART, "Shade"), (SMALL, "1. Noon")):
        _at(page, 0.08, node_id)
        left, top, right, _bottom = _shown(page, node_id)["card"]
        # Its card's top edge, or the name over it.
        at = ((left + right) / 2, _shown(page, node_id)["stand"][3] - 6) if node_id == CHART else ((left + right) / 2, top + 3)
        page.mouse.click(*at, button="right")
        node_menu(page).get_by_role("menuitem", name="Rename", exact=True).click()
        field = page.get_by_role("textbox", name="Node title")
        expect(field).to_be_focused(timeout=5000)
        assert field.bounding_box()["width"] > 100, field.bounding_box()
        page.keyboard.type(name)
        page.keyboard.press("Enter")
        expect(field).to_have_count(0)
        _at(page, 0.75, node_id)
        expect(node_locator(page, node_id).locator("[data-curio-node-title]")).to_have_text(name)
        expect(node_locator(page, node_id).locator("[data-curio-node-title]")).to_be_visible()

    _at(page, 0.35, CHART)
    size = "(id) => { const el = document.getElementById(`${id}resizable`); return [el.offsetWidth, el.offsetHeight]; }"
    before = page.evaluate(size, CHART)
    _left, _top, right, bottom = _shown(page, CHART)["card"]
    page.mouse.move(right - 2, bottom - 2)
    page.mouse.down()
    page.mouse.move(right + 60, bottom + 40, steps=6)
    page.mouse.up()
    assert page.evaluate(size, CHART) == before, "a drag of its corner resized the chart"


def test_a_summary_runs_its_node_and_a_change_of_level_draws_nothing_again(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, "levels_runs")
    _at(page, 0.35)
    # Marks the editor, whose size and element a change of level keeps.
    mark = """(id) => {
        const el = document.querySelector(`.react-flow__node[data-id="${id}"] .monaco-editor`);
        const was = el.__levelsTest; el.__levelsTest = true;
        return [!!was, el.offsetWidth, el.offsetHeight];
    }"""
    expect(node_locator(page, LOADER).locator(".monaco-editor").first).to_be_attached(timeout=30000)
    _marked, width, height = page.evaluate(mark, LOADER)
    assert width > 100 and height > 50, (width, height)

    node_locator(page, LOADER).locator("[data-curio-node-summary] svg.fa-circle-play").click()
    wait_for_node_done(page, LOADER, node_type="data-loading")
    icon_mark = node_locator(page, LOADER).locator("[data-curio-summary-icon] [data-curio-node-mark]")
    expect(icon_mark).to_have_attribute("data-curio-node-mark", "done")
    assert page.evaluate(mark, LOADER) == [True, width, height]

    run_all_and_wait(page)
    wait_for_node_done(page, CHART, node_type="vis-vega")
    assert_vega_canvas_rendered(page, CHART)
    chart = "(id) => { const el = document.querySelector(`#vega${CSS.escape(id)} canvas`);" \
            " const was = el.__levelsTest; el.__levelsTest = true; return [!!was, el.width, el.height]; }"
    _marked, width, height = page.evaluate(chart, CHART)
    for zoom in (0.75, 0.3, 0.75, 0.2):
        _at(page, zoom, CHART)
    page.wait_for_timeout(500)
    assert page.evaluate(chart, CHART) == [True, width, height], "the chart was drawn again"
    _at(page, 0.75, LOADER)
    assert page.evaluate(mark, LOADER)[0], "the editor was made again"


def test_a_chart_that_ran_before_its_page_showed_it_is_not_played_again(
    app_frontend: "FrontendPage", current_server: str, page, monkeypatch,
):
    """On a loaded runner a page can show nothing for tens of seconds while its scripts go on. Here the look that
    follows the click ends as it does there, in a timeout, with the chart drawn meanwhile."""
    _enter(page, app_frontend, current_server, "levels_late_play")
    _at(page, 0.35)
    look, timed_out = page.wait_for_function, []

    def shows_nothing(expression, **kwargs):
        if expression != _PLAY_ACKNOWLEDGED_JS:
            return look(expression, **kwargs)
        timed_out.append(expression)
        wait_for_node_done(page, CHART, node_type="vis-vega")
        raise PlaywrightTimeoutError("the page showed nothing in time")

    monkeypatch.setattr(page, "wait_for_function", shows_nothing)
    play_node(page, CHART)
    assert len(timed_out) == 1, "the chart was played again"
    assert _shown(page, CHART)["plays"] == [], "zoomed out, a chart that has drawn has a Play"
    assert_vega_canvas_rendered(page, CHART)


# What node *id* says it does: on how many lines, whether that is all of it, and, in lines, how far the word of its last run
# stands under the text, or under the name where no line of it shows, and how much of the card is free under that word.
_DOES_JS = """(id) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const [does, status, name] = ['does', 'status', 'name'].map((part) => node.querySelector(`[data-curio-summary-${part}]`));
    if (!status.getClientRects().length) return null;
    const size = parseFloat(getComputedStyle(does).fontSize) * window.__curio_reactFlow.getViewport().zoom;
    const shows = does.getClientRects().length > 0;
    const [text, word, head] = [does, status, name.parentElement.parentElement].map((el) => el.getBoundingClientRect());
    const line = size * 1.3;
    return {
        says: does.textContent, size, lines: shows ? text.height / line : 0, all: shows && does.scrollHeight <= does.clientHeight + 1,
        under: (word.top - (shows ? text : head).bottom) / line, left: (node.getBoundingClientRect().bottom - word.bottom) / line,
    };
}"""


def test_what_a_node_does_shows_as_many_whole_lines_as_fit(app_frontend: "FrontendPage", current_server: str, page):
    """Its manifest says it in one text. Under a long name there is room for less of it, and the node's state follows right after."""
    stats, long = "levels-stats", "levels-stats-long"
    names = {stats: "Park statistics", long: "Statistics of the parks in each borough, by the hour"}
    spec = _spec("What a node does", [
        {**_node(node_id, "curio.builtin/data-summary", name, (0, at * 500)), "width": WIDTH, "height": HEIGHT}
        for at, (node_id, name) in enumerate(names.items())
    ], [])
    _enter(page, app_frontend, current_server, "levels_does", spec, stats)
    _at(page, 0.35, stats)
    told = page.evaluate(_DOES_JS, stats)
    assert told["says"] == "Types, gaps and statistics of each column" and abs(told["size"] - TEXT_PX) < 0.6, told
    assert told["all"] and round(told["lines"]) == 2, told
    expect(node_locator(page, stats).locator("[data-curio-summary-fact]")).to_have_count(0)

    seen = {}
    for node_id in names:
        for zoom in (0.2, 0.24, 0.26, 0.28, 0.3, 0.32, 0.33, 0.34, 0.35, 0.42, 0.48):
            _at(page, zoom, node_id)
            seen[node_id, zoom] = page.evaluate(_DOES_JS, node_id)
    shown = {at: it for at, it in seen.items() if it}
    for at, it in shown.items():
        assert abs(it["lines"] - round(it["lines"])) < 0.08, (at, "half a line", it)
        assert -0.1 < it["under"] < 0.5 and it["left"] > 0, (at, "its state is not right under it, in its card", it)
        # What is left out has no room: a line of it, its gap and the card's own edge.
        assert it["all"] or it["lines"] > 2.9 or it["left"] < 2, (at, "room for one more line", it)
    assert seen[stats, 0.2] is None and all(seen[node_id, 0.48]["all"] for node_id in names), seen
    assert [at for at, it in shown.items() if 0.9 < it["lines"] and not it["all"]], ("no text was cut", shown)

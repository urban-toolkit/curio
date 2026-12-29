"""Playwright E2E: the View Analyst selects the 20 tallest buildings in a chart, in every tab.

Ana owns a dataflow whose producer makes buildings with their heights, drawn
by a Vega-Lite chart that picks bars by ``building_id``, joined by an
interaction edge to a second chart over the same rows. A Python node reads a
selection tag on the first chart. Bob, an editor she invited, ran it when the
producer kept only buildings of 250 m and up, so his results hold 15 of the
30 buildings; Ana then set it to keep them all and ran it.

Ana asks the View Analyst; on Curio's scripted model it calls ``view.select``
with ``top`` on the chart. The selection lands at once as the agent's change,
with its card and Undo in Ana's chat:

1. Both tabs' charts light the agent's buildings, and so does the chart they
   are linked to: Ana's 20, Bob's 15 of them. Bob's badge counts his own
   ("20 buildings, 15 here").
2. The tag on the chart takes the 20 ids from Ana's tab alone: it changes
   once in each tab.
3. Bob's click replaces it in his tab alone, and the tag takes his click, as
   it takes any click. Show brings the agent's selection back in his tab and
   writes no tag.
4. Ana's chart drawn again, and her dataflow reopened, show it again and
   leave the tag as it is. The dashboard page shows none of it: its chart
   lights what the tag holds, Bob's click, as every draw of a chart puts the
   tag's selection back (#884).
5. Undo takes it off in both tabs, and each goes back to what it showed
   before: Ana's chart to nothing, Bob's to his click. Ana's tab writes the
   tag once, from what her chart shows. Selected again, Clear takes it off
   for everyone, and Ctrl+Z on the canvas leaves it cleared.

In another dataflow one chart stacks two tables, each on an input of its own.
Ana clicks a building only the second holds, then one both hold, and asks the
View Analyst each time: her message says which inputs hold what she clicked,
and the agent reads it there. Beside it a Data Pool of two tables, one with no
rows yet, is the first input of a second chart. A building her click finds in
that chart's other input is read there, the third table the chart is given. Of
one the pool holds the agent is asked for the part.

A third test, with no agent, shares another dataflow the same way: Ana
brushes a scatterplot, and a tag on it takes the ids. Bob runs the dataflow,
which draws his chart with no brush: the tag stays as Ana's brush wrote it,
while her tab is in the room. Ana runs it, and her own chart drawn again
empties it (#884).

The last test checks the watcher the first and the third read the tag's
changes with, on a stand-in for the canvas in a blank page whose clock is
paused: the record holds a change the watcher's timer has not read yet, as a
read of the tag finds it.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_keyed_selection_between_charts_e2e import _RED_BARS_JS
from .test_selection_tags_e2e import (
    COUNTER_ID as TAG_COUNTER,
    LOADER_ID as TAG_LOADER,
    SCATTER_ID,
    _TAG_IDS_JS,
    _UNSCROLL_JS,
    _brush,
    _scatter_boxes,
)
from .test_selection_tags_e2e import _spec as _selection_tags_spec
from .utils import (
    api_json,
    assert_in_view,
    assert_vega_canvas_rendered,
    at_fraction,
    captured_agent_prompts,
    drawing_selector,
    frame_node,
    mark_point,
    node_locator,
    play_node,
    run_all_and_wait,
    save_workflow_test_screenshot,
    script_agent_replies,
    set_node_code,
    stub_db_login,
    use_scripted_llm,
    wait_for_changes_kept,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER_NAME, EDITOR_NAME = "Ana", "Bob"
AGENT = "agent.curio.view-analyst@1"
AGENT_NAME = "View Analyst"
NAME = "The View Analyst selects"
FRAMES = "agent-view-select"
PRODUCER, CHART, LINKED, COUNTER = "vs-producer", "vs-chart", "vs-linked", "vs-counter"
VEGA = "curio.builtin/vis-vega"

#: Thirty buildings, each a height of its own from 100 m to 390 m.
HEIGHTS = {1001 + i: 100 + 10 * ((i * 7) % 30) for i in range(30)}
#: The 20 tallest, which the agent selects from Ana's results.
TALLEST = sorted(sorted(HEIGHTS, key=lambda b: -HEIGHTS[b])[:20])
#: What Bob's run kept: the buildings of 250 m and up.
BOBS = sorted(b for b, h in HEIGHTS.items() if h >= 250)


def _producer_code(min_height: int) -> str:
    return (
        "import pandas as pd\n\n"
        f"min_height = {min_height}\n"
        "ids = list(range(1001, 1031))\n"
        "heights = [100 + 10 * ((i * 7) % 30) for i in range(30)]\n"
        'rows = pd.DataFrame({"building_id": ids, "height_m": heights, "floors": [h // 4 for h in heights]})\n'
        'return rows[rows["height_m"] >= min_height].reset_index(drop=True)\n'
    )


#: A bar per building, picked by a point select over building_id: red picked.
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "width": 360, "height": 160,
    "params": [{"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}],
    "mark": {"type": "bar", "cursor": "pointer"},
    "encoding": {
        "x": {"field": "building_id", "type": "ordinal"},
        "y": {"field": "height_m", "type": "quantitative"},
        "color": {"condition": {"param": "pick", "value": "red", "empty": False}, "value": "blue"},
        "tooltip": [{"field": "building_id"}, {"field": "height_m"}],
    },
}, indent=2)
#: The same buildings by their floors, red where a selection along its edge marks them.
LINKED_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "width": 360, "height": 160,
    "mark": {"type": "bar"},
    "encoding": {
        "x": {"field": "building_id", "type": "ordinal"},
        "y": {"field": "floors", "type": "quantitative"},
        "color": {"condition": {"test": "datum.interacted === '1'", "value": "red"}, "value": "blue"},
    },
}, indent=2)
COUNTER_CODE = (
    "ids = [!! selection tallest !!]\n"
    'rows = input_0[input_0["building_id"].isin(ids)]\n'
    'print(f"<<N {len(rows)}>>")\n'
    "return rows\n"
)
#: The badge of the agent's selection below a node.
BADGE = "Agent's selection"


def _node(node_id: str, node_type: str, x: int, y: int, content: str) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "in": "DEFAULT", "out": "DEFAULT",
        "goal": "", "metadata": {"keywords": []}, "content": content,
    }


def _edge(source: str, target: str) -> dict:
    return {"id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target}


def _interaction(source: str, target: str) -> dict:
    return {
        "id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction",
        "source": source, "target": target, "sourceHandle": "in/out", "targetHandle": "in/out",
    }


def _spec() -> dict:
    """The producer keeping buildings of 250 m and up, the two charts, the first
    pinned to the dashboard, and the tag's reader."""
    counter = _node(COUNTER, "curio.builtin/python-computation", 700, 560, COUNTER_CODE)
    counter["metadata"]["selections"] = [{"name": "tallest", "node": CHART, "column": "building_id", "ids": []}]
    return {"dataflow": {
        "name": NAME, "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [
            _node(PRODUCER, "curio.builtin/data-loading", 0, 0, _producer_code(250)),
            {**_node(CHART, VEGA, 700, 0, CHART_SPEC), "dashboardPinned": True},
            _node(LINKED, VEGA, 1400, 0, LINKED_SPEC),
            counter,
        ],
        "edges": [
            _edge(PRODUCER, CHART), _edge(PRODUCER, LINKED), _edge(PRODUCER, COUNTER),
            _interaction(CHART, LINKED),
        ],
    }}


def select_tail(params: dict, tool: str = "view.select") -> str:
    """The model's reply that calls view.select, or *tool*, with *params*, as the fenced protocol carries it."""
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": tool, "params": params}}) + "\n```"


class Dataflow:
    """Ana's dataflow, the agent she asks on its canvas, and a browser for each
    person who opens it."""

    def __init__(self, base: str, backend: str, browser, prefix: str, agent: str = AGENT, agent_name: str = AGENT_NAME):
        self.base, self.backend, self.browser = base, backend, browser
        self.agent, self.agent_name = agent, agent_name
        self.contexts = []
        self.tokens: dict[str, str] = {}
        self.project_id = None
        suffix = uuid.uuid4().hex[:8]
        self.owner, self.editor = f"{prefix}_owner_{suffix}", f"{prefix}_editor_{suffix}"

    def person(self, username: str, name: str, *, spec: dict | None = None):
        context = self.browser.new_context(viewport={"width": 1280, "height": 768}, reduced_motion="reduce")
        self.contexts.append(context)
        page = context.new_page()
        login = stub_db_login(
            page, frontend_url=self.base, backend_url=self.backend, username=username, name=name,
            **({"project_name": spec["dataflow"]["name"], "project_spec": spec} if spec else {}),
        )
        self.tokens[username] = login["token"]
        if spec:
            self.project_id = login["project"]["id"]
        return page

    def attach_agent(self) -> None:
        """The agent on the canvas, answering on Ana's scripted model."""
        token = self.tokens[self.owner]
        use_scripted_llm(self.backend, token)
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", token, method="POST", payload={"coord": self.agent})
        api_json(f"{base}/attachments", token, method="POST",
                 payload={"coord": self.agent, "target": {"kind": "canvas"}})

    def invite(self, username: str) -> None:
        api_json(f"{self.backend}/api/projects/{self.project_id}/editors", self.tokens[self.owner],
                 method="POST", payload={"username": username})

    def open(self, page, role: str, node_ids) -> None:
        """Open the dataflow's link, and wait until its room names this tab
        *role* and the canvas is bound to the dataflow's doc."""
        page.goto(f"{self.base}/dataflow/{self.project_id}", timeout=120000)
        for node_id in node_ids:
            node_locator(page, node_id).wait_for(timeout=45000)
        try:
            page.locator(f'[data-curio-room-role="{role}"]').wait_for(state="attached", timeout=30000)
            page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
        except Exception as exc:  # noqa: BLE001 - said in the test's words
            raise AssertionError(f"the dataflow's room never named this tab its {role}, with its doc bound") from exc

    def ask(self, page, message: str, *replies: str):
        """Ask the agent *message* in *page*'s chat, its model answering *replies*; return the chat."""
        script_agent_replies(self.backend, *replies, dataflow=self.project_id)
        panel = open_chat(page, self.agent_name)
        panel.get_by_role("textbox", name=re.compile(r"^Message ")).fill(message)
        panel.get_by_role("button", name="Send", exact=True).click()
        return panel

    def close(self) -> None:
        for context in self.contexts:
            context.close()


@pytest.fixture()
def dataflow(app_frontend: "FrontendPage", current_server: str, browser):
    opened = Dataflow(app_frontend.base_url, current_server, browser, "view_select")
    try:
        yield opened
    finally:
        opened.close()


def open_chat(page, agent_name: str = AGENT_NAME):
    """The chat of the agent *agent_name*, opened from its avatar in the canvas's dock."""
    panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {agent_name}"))
    if panel.count() and panel.first.is_visible():
        return panel.first
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {agent_name}")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    expect(panel).to_be_visible(timeout=20000)
    return panel


def badge_of(page, node_id: str):
    return node_locator(page, node_id).get_by_role("group", name=BADGE)


def lit(page, node_id: str, ids: list[int]) -> list[int] | None:
    """The buildings chart *node_id* draws red, of its bars *ids* left to right."""
    red = page.evaluate(_RED_BARS_JS, [node_id, len(ids)])
    return None if red is None else [b for b, on in zip(ids, red) if on]


def wait_for_lit(page, node_id: str, ids: list[int], expected: list[int], what: str, *, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    now = lit(page, node_id, ids)
    while now != sorted(expected) and time.monotonic() < deadline:
        page.wait_for_timeout(250)
        now = lit(page, node_id, ids)
    assert now == sorted(expected), f"{what}: {node_id} lights {now!r}, not {sorted(expected)!r}"


def click_a_bar(page, node_id: str, across: float, what: str) -> None:
    """Click the bar of the chart *node_id* nearest the fraction *across* of its width."""
    page.evaluate(_UNSCROLL_JS, node_id)
    frame_node(page, node_id)
    selector = drawing_selector(page, node_id)
    assert selector, f"{what} drew nothing"
    mark = mark_point(page, selector, (across, 0.9))
    assert mark, f"{what} has no bar {across:.0%} across"
    page.mouse.click(*assert_in_view(page, mark["x"], mark["y"], f"a bar {across:.0%} across {what}"))


#: Keeps every change of the tag's ids in this tab, from now on: it reads the
#: tag now, then every 50 ms, and keeps its read on the page
#: (``__curio_tag_read``), which tag_changes calls before it takes the record.
_WATCH_TAG_JS = r"""([nodeId, name]) => {
    window.__curio_tag_changes = [];
    let last;
    const read = () => {
        const rf = window.__curio_reactFlow;
        const node = rf && rf.getNodes().find((n) => n.id === nodeId);
        const tag = ((node && node.data && node.data.selections) || []).find((t) => t.name === name);
        const ids = tag && Array.isArray(tag.ids) ? JSON.stringify(tag.ids.map(Number).sort((a, b) => a - b)) : null;
        if (ids !== last) { window.__curio_tag_changes.push(ids); last = ids; }
    };
    read();
    window.__curio_tag_read = read;
    clearInterval(window.__curio_tag_watch);
    window.__curio_tag_watch = setInterval(read, 50);
}"""


#: A point of the canvas where the bare pane shows, nothing over it.
_BARE_PANE_JS = r"""() => {
    const pane = document.querySelector(".react-flow__pane");
    if (!pane) return null;
    const box = pane.getBoundingClientRect();
    for (let fy = 0.3; fy < 0.95; fy += 0.05) {
        for (let fx = 0.3; fx < 0.95; fx += 0.05) {
            const x = box.left + fx * box.width, y = box.top + fy * box.height;
            if (document.elementFromPoint(x, y) === pane) return { x, y };
        }
    }
    return null;
}"""


def tag_ids(page) -> list[int] | None:
    ids = page.evaluate(_TAG_IDS_JS, [COUNTER, "tallest"])
    return None if ids is None else sorted(int(i) for i in ids)


def wait_for_tag(page, expected: list[int], what: str, *, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while tag_ids(page) != expected and time.monotonic() < deadline:
        page.wait_for_timeout(250)
    assert tag_ids(page) == expected, f"{what}: the tag holds {tag_ids(page)!r}, not {expected!r}"


def watch_tag(*pages) -> None:
    """Keep every change of the tag's ids in each of *pages*, from now on."""
    for page in pages:
        page.evaluate(_WATCH_TAG_JS, [COUNTER, "tallest"])


def tag_changes(page) -> list[str | None]:
    """The tag's ids in *page* since watch_tag, each change once, as ids_text writes them.

    The watcher reads the tag once more first, so the record ends with the tag
    as it is now. Its timer reads only every 50 ms, and wait_for_tag reads the
    tag directly: a change that wait has just seen could still be missing from
    the record (#1796's run 50678202052, Bob's tab after the Undo).
    """
    return page.evaluate(
        "() => { if (window.__curio_tag_read) window.__curio_tag_read(); return window.__curio_tag_changes; }"
    )


def ids_text(ids: list[int]) -> str:
    """*ids* as the tag watcher keeps them."""
    return json.dumps(sorted(ids)).replace(" ", "")


#: What keeps the badge below *nodeId* from showing whole, or null when each
#: point read on it is the badge's own: inside the canvas, nothing over it.
_BADGE_SHOWN_JS = r"""([nodeId, label]) => {
    const badge = document.querySelector(`.react-flow__node[data-id="${nodeId}"] [aria-label="${label}"]`);
    if (!badge) return "no badge";
    const b = badge.getBoundingClientRect();
    if (b.width < 20 || b.height < 10) return `a box of ${Math.round(b.width)}x${Math.round(b.height)}`;
    const midX = (b.left + b.right) / 2, midY = (b.top + b.bottom) / 2;
    const points = [[b.left + 8, midY], [midX, b.top + 3], [midX, midY], [midX, b.bottom - 3], [b.right - 8, midY]];
    for (const [x, y] of points) {
        const at = document.elementFromPoint(x, y);
        if (!at || !badge.contains(at)) {
            const kind = at && typeof at.className === "string" && at.className ? "." + at.className.split(" ")[0] : "";
            return `covered at (${Math.round(x)}, ${Math.round(y)}) by ${at ? at.tagName.toLowerCase() + kind : "nothing"}`;
        }
    }
    return null;
}"""


def frame_badge(page, node_id: str) -> None:
    """Frame *node_id* with room below it, and wait until the badge of the
    agent's selection there shows whole, nothing over it."""
    frame_node(page, node_id, zoom=0.8)
    try:
        page.wait_for_function(f"(args) => ({_BADGE_SHOWN_JS})(args) === null", arg=[node_id, BADGE], timeout=10000)
    except Exception:  # noqa: BLE001 - said in the test's words
        problem = page.evaluate(_BADGE_SHOWN_JS, [node_id, BADGE])
        raise AssertionError(f"the badge below {node_id} does not show whole: {problem}") from None


def test_the_view_analyst_selects_in_a_chart_and_every_tab_shows_it(dataflow):
    assert set(BOBS) < set(TALLEST) and len(BOBS) == 15, "the buildings no longer make Bob's 15 of the 20"
    every = list(HEIGHTS)
    ana = dataflow.person(dataflow.owner, OWNER_NAME, spec=_spec())
    dataflow.attach_agent()
    bob = dataflow.person(dataflow.editor, EDITOR_NAME)
    dataflow.invite(dataflow.editor)
    nodes = (PRODUCER, CHART, LINKED, COUNTER)
    dataflow.open(bob, "editor", nodes)

    # Bob runs it while the producer keeps buildings of 250 m and up.
    run_all_and_wait(bob, timeout_ms=180000)
    wait_for_lit(bob, CHART, BOBS, [], "Bob's chart, before anything was selected")

    # Ana keeps them all, and runs it.
    dataflow.open(ana, "owner", nodes)
    set_node_code(ana, PRODUCER, _producer_code(0))
    run_all_and_wait(ana, timeout_ms=180000)
    wait_for_lit(ana, CHART, every, [], "Ana's chart, before anything was selected")
    for page in (ana, bob):
        expect(badge_of(page, CHART)).to_have_count(0)
    watch_tag(ana, bob)

    # Ana asks; the agent selects the 20 tallest from her results.
    top = {"nodeId": CHART, "top": {"column": "height_m", "n": 20, "order": "largest"}}
    panel = dataflow.ask(ana, "Select the 20 tallest buildings in the chart.", select_tail(top),
                         "I selected the 20 tallest buildings for everyone in this dataflow.")
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    expect(card).to_be_visible(timeout=60000)
    expect(card.get_by_text(re.compile(r"^Selected 20 buildings in "))).to_be_visible(timeout=10000)
    expect(card.get_by_role("button", name="Undo")).to_be_visible(timeout=10000)

    # 1. Every tab shows it, and so does the chart it is linked to.
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, after the agent's selection")
    wait_for_lit(ana, LINKED, every, TALLEST, "the chart linked to Ana's")
    wait_for_lit(bob, CHART, BOBS, BOBS, "Bob's chart, after the agent's selection")
    wait_for_lit(bob, LINKED, BOBS, BOBS, "the chart linked to Bob's")
    expect(badge_of(ana, CHART)).to_have_text(re.compile(rf"^{AGENT_NAME}, asked by Ana: 20 buildings\s*Clear$"))
    expect(badge_of(bob, CHART)).to_have_text(
        re.compile(rf"^{AGENT_NAME}, asked by Ana: 20 buildings, 15 here\s*Clear$"), timeout=15000,
    )
    frame_badge(bob, CHART)
    save_workflow_test_screenshot(bob, FRAMES, test_name="bob-counts-his-own",
                                  clip_selector=f'.react-flow__node[data-id="{CHART}"] [aria-label="{BADGE}"]',
                                  fit_reactflow=False)

    # 2. The tag takes Ana's 20 ids, written once, which both tabs hold.
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        wait_for_tag(page, TALLEST, who)
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        assert tag_changes(page) == [ids_text([]), ids_text(TALLEST)], (
            f"{who}: the tag changed {tag_changes(page)!r}; it takes the agent's 20 ids once, from Ana's tab"
        )

    # 3. Bob's click replaces it in his tab alone, and the tag takes his click,
    # as it takes any click. Show brings the agent's back in his tab alone,
    # and writes no tag.
    click_a_bar(bob, CHART, 0.5, "Bob's chart")
    deadline = time.monotonic() + 20
    while len(lit(bob, CHART, BOBS) or []) != 1 and time.monotonic() < deadline:
        bob.wait_for_timeout(250)
    clicked = lit(bob, CHART, BOBS) or []
    assert len(clicked) == 1, f"Bob's click lit {clicked!r} in his chart, not the one bar he clicked"
    wait_for_lit(bob, LINKED, BOBS, clicked, "the chart linked to Bob's, after his click")
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, after Bob's click in his tab")
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        wait_for_tag(page, clicked, f"{who}, after Bob's click")
    expect(badge_of(bob, CHART)).to_have_text(
        re.compile(rf"^{AGENT_NAME}, asked by Ana: 20 buildings, 15 here\s*Show\s*Clear$"), timeout=10000,
    )
    expect(badge_of(ana, CHART).get_by_role("button", name="Show")).to_have_count(0)
    frame_badge(bob, CHART)
    save_workflow_test_screenshot(bob, FRAMES, test_name="bob-replaced-it",
                                  clip_selector=f'.react-flow__node[data-id="{CHART}"] [aria-label="{BADGE}"]',
                                  fit_reactflow=False)
    watch_tag(ana, bob)
    show = badge_of(bob, CHART).get_by_role("button", name="Show")
    show.click()
    wait_for_lit(bob, CHART, BOBS, BOBS, "Bob's chart, after Show")
    wait_for_lit(bob, LINKED, BOBS, BOBS, "the chart linked to Bob's, after Show")
    expect(show).to_have_count(0, timeout=10000)
    bob.wait_for_timeout(1500)
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        assert tag_changes(page) == [ids_text(clicked)], f"{who}: Show changed the tag {tag_changes(page)!r}"

    # 4. Ana's chart drawn again, and her dataflow reopened, show it again
    # and leave the tag as it is.
    watch_tag(ana, bob)
    play_node(ana, CHART)
    wait_for_node_done(ana, CHART, node_type="vis-vega", timeout_ms=180000)
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, drawn again")
    ana.wait_for_timeout(1500)
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        assert tag_changes(page) == [ids_text(clicked)], (
            f"{who}: drawing Ana's chart again changed the tag {tag_changes(page)!r}"
        )
    ana.goto(f"{dataflow.base}/projects")
    ana.wait_for_load_state("domcontentloaded")
    dataflow.open(ana, "owner", nodes)
    run_all_and_wait(ana, timeout_ms=180000)
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, in her dataflow reopened")
    expect(badge_of(ana, CHART)).to_be_visible(timeout=15000)
    ana.wait_for_timeout(1500)
    assert tag_ids(ana) == clicked, f"Ana's dataflow reopened: the tag holds {tag_ids(ana)!r}, not Bob's click"
    assert tag_changes(bob) == [ids_text(clicked)], (
        f"Bob's tab: Ana's dataflow reopened changed the tag {tag_changes(bob)!r}"
    )

    # The dashboard page shows none of it: its chart lights what the tag
    # holds, Bob's click, as every draw puts the tag's selection back (#884).
    board = ana.context.new_page()
    board.goto(f"{dataflow.base}/dashboard/{dataflow.project_id}")
    board.get_by_test_id("open-dataflow-link").wait_for(state="visible", timeout=45000)
    assert_vega_canvas_rendered(board, CHART, timeout=90000)
    drawn = next((ids for ids in (every, BOBS) if board.evaluate(_RED_BARS_JS, [CHART, len(ids)]) is not None), None)
    assert drawn is not None, "the dashboard's chart draws neither Ana's buildings nor Bob's"
    wait_for_lit(board, CHART, drawn, clicked,
                 "the dashboard's chart, which shows the tag's selection and not the agent's")
    expect(board.get_by_role("group", name=BADGE)).to_have_count(0)
    board.close()

    # 5. Undo takes it off in both tabs; each goes back to what it showed
    # before: Ana's chart to nothing, Bob's to his click. Ana's tab writes the
    # tag once, from what her chart shows.
    watch_tag(ana, bob)
    panel = open_chat(ana)
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    card.get_by_role("button", name="Undo").click()
    expect(card.get_by_text("Undone")).to_be_visible(timeout=30000)
    for page, ids, before, who in ((ana, every, [], "Ana's"), (bob, BOBS, clicked, "Bob's")):
        wait_for_lit(page, CHART, ids, before, f"{who} chart, after the Undo")
        wait_for_lit(page, LINKED, ids, before, f"the chart linked to {who}, after the Undo")
        expect(badge_of(page, CHART)).to_have_count(0, timeout=15000)
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        wait_for_tag(page, [], f"{who}, after the Undo")
        assert tag_changes(page) == [ids_text(clicked), ids_text([])], (
            f"{who}: the tag changed {tag_changes(page)!r} after the Undo; Ana's tab writes it once"
        )

    # Selected again, Clear takes it off for everyone, and Ctrl+Z leaves it cleared.
    panel = dataflow.ask(ana, "Select them again.", select_tail(top), "Selected again.")
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, selected again")
    wait_for_lit(bob, CHART, BOBS, BOBS, "Bob's chart, selected again")
    expect(badge_of(bob, CHART)).to_be_visible(timeout=30000)
    wait_for_tag(ana, TALLEST, "Ana's tab, selected again")
    # The chat closed, so nothing of it is over the badge.
    panel.get_by_role("button", name="Close chat").click()
    frame_badge(ana, CHART)
    badge_of(ana, CHART).get_by_role("button", name="Clear").click()
    for page, ids, before, who in ((ana, every, [], "Ana's"), (bob, BOBS, clicked, "Bob's")):
        wait_for_lit(page, CHART, ids, before, f"{who} chart, after Ana's Clear")
        expect(badge_of(page, CHART)).to_have_count(0, timeout=15000)
    wait_for_tag(ana, [], "Ana's tab, after her Clear")
    bare = ana.evaluate(_BARE_PANE_JS)
    assert bare, "no point of Ana's canvas shows the bare pane"
    ana.mouse.click(bare["x"], bare["y"])
    ana.keyboard.press("Control+z")
    ana.wait_for_timeout(1500)
    expect(badge_of(ana, CHART)).to_have_count(0)
    wait_for_lit(ana, CHART, every, [], "Ana's chart, after Ctrl+Z on the canvas", timeout=3)


#: Buildings 1 and 2 as they stand and 2 and 3 as planned, each table on an input of its own of one chart.
STANDING, PLANNED, STACKED = "vs-standing", "vs-planned", "vs-stacked"
#: A chart of the same, whose first input is a Data Pool of the first table and of one with no rows.
NONE_YET, POOL, POOLED = "vs-none-yet", "vs-pool", "vs-pooled"


def _stacked_spec() -> dict:
    """The tables and the two charts that stack them: a bar for building 1, 2 and 3, left to right, in each."""
    code = 'import pandas as pd\n\nreturn pd.DataFrame({"building_id": %s, "height_m": [100, 200][:%d]})\n'
    chart = json.dumps({**json.loads(CHART_SPEC), "data": {"name": "inputs"}})

    def second(source: str, target: str) -> dict:
        return {**_edge(source, target), "id": f"reactflow__edge-{source}out-{target}in_1",
                "sourceHandle": "out", "targetHandle": "in_1"}

    return {"dataflow": {
        "name": "Two tables in one chart", "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [
            _node(STANDING, "curio.builtin/data-loading", 0, 0, code % ([1, 2], 2)),
            _node(PLANNED, "curio.builtin/data-loading", 0, 560, code % ([2, 3], 2)),
            _node(NONE_YET, "curio.builtin/data-loading", 0, 1120, code % ([], 0)),
            _node(STACKED, VEGA, 700, 0, chart),
            _node(POOL, "curio.builtin/data-pool", 700, 560, ""),
            _node(POOLED, VEGA, 1400, 0, chart),
        ],
        "edges": [
            _edge(STANDING, STACKED), second(PLANNED, STACKED),
            _edge(STANDING, POOL), second(NONE_YET, POOL), _edge(POOL, POOLED), second(PLANNED, POOLED),
        ],
    }}


def said_after(dataflow, words: str) -> str:
    """What follows *words* in the last message that holds them, of all the model was sent since the last ask."""
    sent = [str(message.get("content")) for messages in
            captured_agent_prompts(dataflow.backend, dataflow=dataflow.project_id) for message in messages]
    held = [content.partition(words)[2] for content in sent if words in content]
    assert held, f"the model was never told {words!r}"
    return held[-1]


def told_after(dataflow, words: str) -> object:
    """The JSON right after *words* (:func:`said_after`)."""
    return json.JSONDecoder().raw_decode(said_after(dataflow, words))[0]


def test_a_click_in_a_chart_of_two_inputs_is_read_in_the_input_that_holds_it(dataflow):
    ana = dataflow.person(dataflow.owner, OWNER_NAME, spec=_stacked_spec())
    dataflow.attach_agent()
    dataflow.open(ana, "owner", (STANDING, PLANNED, NONE_YET, STACKED, POOL, POOLED))
    run_all_and_wait(ana, timeout_ms=180000)
    for chart in (STACKED, POOLED):
        wait_for_lit(ana, chart, [1, 2, 3], [], "the chart, before a click")
    # What her message lists: the newest click in each chart.
    selected: dict[str, dict] = {}

    def ask_about(chart: str, building: int, across: float, inputs: list[int]) -> None:
        click_a_bar(ana, chart, across, "the chart")
        wait_for_lit(ana, chart, [1, 2, 3], [building], f"{chart}, after a click on building {building}")
        read = select_tail({"nodeId": chart, "selected": True}, "node.output.read")
        done = f"I looked for building {building} in {chart}."
        panel = dataflow.ask(ana, "How tall is the one I picked?", read, done)
        expect(panel.get_by_text(done, exact=True)).to_be_visible(timeout=60000)
        selected[chart] = {"node": chart, "field": "building_id", "inputs": inputs, "rows": len(inputs),
                           "keys": [building]}
        told = told_after(dataflow, "Selections in the user's views: ")
        assert len(told) == len(selected) and {one["node"]: one for one in told} == selected, told
        panel.get_by_role("button", name="Close chat").click()

    for chart, building, across, inputs, part, says in (
        (STACKED, 3, 0.85, [1], 1, "The person you work for selected these."),
        (STACKED, 2, 0.5, [0, 1], 0, "The person you work for selected 2 rows here"),
        # After the two tables of the pool.
        (POOLED, 3, 0.85, [1], 2, "The person you work for selected these."),
    ):
        ask_about(chart, building, across, inputs)
        found = told_after(dataflow, "[tool result] node.output.read: ok\n")
        assert (found["part"], [row["cells"] for row in found["rows"]]) == (
            part, [{"building_id": building, "height_m": 200}]), found
        assert found["selection"].startswith(says), found

    ask_about(POOLED, 1, 0.25, [0])
    asked = said_after(dataflow, "[tool result] node.output.read: ")
    assert asked.startswith(f"refused\nnode {POOLED!r}'s output has 3 parts: name the one to read with part"), asked


#: What Ana's brush picks on test_selection_tags_e2e's scatterplot: Bob (10, 9)
#: and Dave (20, 7).
BRUSHED = [1002, 1004]


def _brushed_spec() -> dict:
    """test_selection_tags_e2e's dataflow, its counting node holding a tag on
    the scatterplot from the start."""
    spec = _selection_tags_spec()
    flow = spec["dataflow"]
    flow["name"] = flow["provenance_id"] = "Ana's brush"
    counter = next(node for node in flow["nodes"] if node["id"] == TAG_COUNTER)
    counter["metadata"]["selections"] = [{"name": "picked", "node": SCATTER_ID, "column": "osm_id", "ids": []}]
    return spec


#: Whether this tab's presence in the room holds a tab of *username*'s.
_SEES_JS = r"""(username) => Array.from(window.__curio_awareness.getStates().values())
    .some((state) => !!state && !!state.user && state.user.username === username)"""


def wait_to_see(page, username: str, who: str) -> None:
    try:
        page.wait_for_function(_SEES_JS, arg=username, timeout=30000)
    except Exception:  # noqa: BLE001 - said in the test's words
        raise AssertionError(f"{who} never had {username}'s tab in the dataflow's room") from None


def picked(page) -> list[int] | None:
    ids = page.evaluate(_TAG_IDS_JS, [TAG_COUNTER, "picked"])
    return None if ids is None else sorted(int(i) for i in ids)


def wait_for_picked(page, expected: list[int], what: str, *, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while picked(page) != expected and time.monotonic() < deadline:
        page.wait_for_timeout(250)
    assert picked(page) == expected, f"{what}: the tag holds {picked(page)!r}, not {expected!r}"


def served_tags(dataflow) -> list | None:
    """The tags the counting node holds, as the server serves the dataflow."""
    token = dataflow.tokens[dataflow.owner]
    spec = api_json(f"{dataflow.backend}/api/projects/{dataflow.project_id}", token)["spec"]
    counter = next(node for node in spec["dataflow"]["nodes"] if node["id"] == TAG_COUNTER)
    return counter["metadata"].get("selections")


#: What this tab's doc of the dataflow holds, by client id, read from the
#: doc's store as Yjs reads it: the clock it holds that client's changes up to
#: (its state vector), and the runs of clocks it holds deleted (its delete set).
_DOC_HOLDS_JS = r"""() => {
    const held = {};
    window.__curio_awareness.doc.store.clients.forEach((structs, client) => {
        if (structs.length === 0) return;
        const deleted = [];
        for (const struct of structs) {
            if (!struct.deleted) continue;
            const start = struct.id.clock, end = start + struct.length;
            const run = deleted[deleted.length - 1];
            if (run && run[1] === start) run[1] = end;
            else deleted.push([start, end]);
        }
        const last = structs[structs.length - 1];
        held[client] = {clock: last.id.clock + last.length, deleted};
    });
    return held;
}"""


def lacked(page, other) -> list[str]:
    """What *other*'s doc lacks of what *page*'s doc holds, *page* read first."""
    held = page.evaluate(_DOC_HOLDS_JS)
    holds = other.evaluate(_DOC_HOLDS_JS)
    lacks = []
    for client, mine in held.items():
        theirs = holds.get(client, {"clock": 0, "deleted": []})
        if theirs["clock"] < mine["clock"]:
            lacks.append(f"client {client}'s changes from clock {theirs['clock']} to {mine['clock']}")
        lacks += [
            f"client {client}'s deletion of clocks {start} to {end}"
            for start, end in mine["deleted"]
            if not any(first <= start and end <= last for first, last in theirs["deleted"])
        ]
    return lacks


def wait_for_editors_changes_kept(editor, owner, *, timeout: float = 30) -> None:
    """Wait until the server has every change the editor's tab *editor* holds.

    An editor's tab has no save status, which ``wait_for_changes_kept`` reads:
    saving is the owner's. The server relays a tab's change to the room's
    other tabs only once its log holds it, and never one it refused
    (``dataflow_docs._logged_and_relayed``), and a tab has the other tabs'
    changes from the server alone. So once the owner's doc holds every change
    and every deletion the editor's doc holds, and her own changes are kept,
    the server's doc holds them all, and a load reads that doc
    (``dataflow_docs.read``). Deletions count: a key taken out of a map, as a
    tag's can be, moves no clock.
    """
    deadline = time.monotonic() + timeout
    lacks = lacked(editor, owner)
    while lacks and time.monotonic() < deadline:
        owner.wait_for_timeout(250)
        lacks = lacked(editor, owner)
    assert not lacks, (
        f"the owner's tab did not hold every change of the editor's tab within {timeout:.0f} s, "
        f"so the server may not have them: it lacks {'; '.join(lacks)}"
    )
    wait_for_changes_kept(owner)


def test_a_chart_drawn_in_bobs_tab_leaves_the_tag_anas_brush_wrote(dataflow):
    ana = dataflow.person(dataflow.owner, OWNER_NAME, spec=_brushed_spec())
    bob = dataflow.person(dataflow.editor, EDITOR_NAME)
    dataflow.invite(dataflow.editor)
    nodes = (TAG_LOADER, SCATTER_ID, TAG_COUNTER)
    dataflow.open(ana, "owner", nodes)
    dataflow.open(bob, "editor", nodes)
    wait_to_see(ana, dataflow.editor, "Ana's tab")
    wait_to_see(bob, dataflow.owner, "Bob's tab")

    # Ana runs it and brushes two points: the tag takes their ids, in both tabs.
    run_all_and_wait(ana, timeout_ms=180000)
    area, canvas = _scatter_boxes(ana)
    _brush(ana, at_fraction(area, (0.35, 0.5)), (canvas["x"] + 3, canvas["y"] + 3), "Ana's brush")
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        wait_for_picked(page, BRUSHED, f"{who}, after Ana's brush")
    for page in (ana, bob):
        page.evaluate(_WATCH_TAG_JS, [TAG_COUNTER, "picked"])

    # 1. Bob runs it: his chart is drawn with no brush, and the tag stays as
    # Ana's brush wrote it, in both tabs and on the server.
    run_all_and_wait(bob, timeout_ms=180000)
    assert_vega_canvas_rendered(bob, SCATTER_ID, timeout=60000)
    assert picked(bob) == BRUSHED, (
        f"Bob's chart, drawn in his tab, left the tag holding {picked(bob)!r}, not Ana's {BRUSHED!r}"
    )
    wait_for_editors_changes_kept(bob, ana)
    anas_tab = ana.evaluate("() => window.__curio_awareness.clientID")
    assert served_tags(dataflow) == [
        {"name": "picked", "node": SCATTER_ID, "column": "osm_id", "ids": BRUSHED, "tab": anas_tab}
    ], "the server's tag is not the one Ana's brush wrote, naming her tab"
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        assert tag_changes(page) == [ids_text(BRUSHED)], f"{who}: Bob's run changed the tag {tag_changes(page)!r}"

    # 2. Ana runs it: her own chart drawn again shows no brush, and empties
    # her tag (#884).
    run_all_and_wait(ana, timeout_ms=180000)
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        wait_for_picked(page, [], f"{who}, after Ana's chart was drawn again")
    wait_for_changes_kept(ana)
    assert served_tags(dataflow) == [{"name": "picked", "node": SCATTER_ID, "column": "osm_id", "ids": []}]


#: A stand-in for the canvas on a blank page: React Flow's node *nodeId*, which
#: holds the selection tag *tag*.
_STAND_IN_CANVAS_JS = r"""([nodeId, tag]) => {
    window.__curio_stand_in_tag = tag;
    window.__curio_reactFlow = {
        getNodes: () => [{ id: nodeId, data: { selections: [window.__curio_stand_in_tag] } }],
    };
}"""
#: The stand-in's tag takes the ids *ids*, as a change from another tab does.
_STAND_IN_TAG_TAKES_JS = r"""(ids) => {
    window.__curio_stand_in_tag = { ...window.__curio_stand_in_tag, ids };
}"""
#: Where the blank page's clock starts; it is paused an hour later.
_HELD_CLOCK = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def test_the_tag_watchers_record_holds_a_change_its_timer_has_not_read_yet(page):
    """tag_changes holds the tag as a read of it finds it now.

    The watcher reads the tag on a 50 ms timer, and wait_for_tag reads it
    directly. In #1796's run 50678202052 (job 156379764658), the Undo's empty
    tag reached Bob's tab while wait_for_tag read it, before the timer's next
    read: the wait passed, and the record checked after it was one change
    behind, ['[1016]'] for ['[1016]', '[]']. Here the canvas is a stand-in on a
    blank page whose clock is paused, so the timer never reads the tag again:
    the tag holds Bob's click, then empties, and the record must hold both,
    each once.
    """
    clicked = [1016]
    page.set_content("<!doctype html><html><body></body></html>", wait_until="load")
    try:
        page.clock.install(time=_HELD_CLOCK)
        page.clock.pause_at(_HELD_CLOCK + timedelta(hours=1))
        tag = {"name": "tallest", "node": CHART, "column": "building_id", "ids": clicked}
        page.evaluate(_STAND_IN_CANVAS_JS, [COUNTER, tag])
        watch_tag(page)

        page.evaluate(_STAND_IN_TAG_TAKES_JS, [])
        assert tag_ids(page) == [], f"the stand-in's tag holds {tag_ids(page)!r} after it emptied"
        time.sleep(0.2)
        kept = page.evaluate("() => window.__curio_tag_changes")
        assert kept == [ids_text(clicked)], (
            f"the watcher's timer read the tag in the 200 ms after it emptied ({kept!r}), so the page's clock "
            "is not paused and this test proves nothing"
        )
        assert tag_changes(page) == [ids_text(clicked), ids_text([])], (
            f"the record of the tag's changes is {tag_changes(page)!r}, one change behind the tag a read finds"
        )

        # The timer, run on, reads the same tag ten times and keeps it once.
        page.clock.run_for(500)
        assert tag_changes(page) == [ids_text(clicked), ids_text([])], (
            f"the watcher kept a change twice once its timer ran on: {tag_changes(page)!r}"
        )
    finally:
        # The clock fakes animation frames too, and a failure's screenshot
        # waits for two of them (utils/images.py): a paused clock never gives
        # them, and the job would hang to its time limit.
        page.clock.resume()

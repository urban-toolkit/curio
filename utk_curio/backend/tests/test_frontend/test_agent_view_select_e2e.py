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
2. The tag on the chart takes the 20 ids from Ana's tab alone, written once:
   its reader goes out of date once, in both tabs.
3. Bob's click replaces it in his tab alone, and Show brings it back.
4. Ana's chart drawn again, and her dataflow reopened, show it again. The
   dashboard page shows none.
5. Undo takes it off in both tabs, and each goes back to what it showed
   before. Selected again, Clear takes it off for everyone, and Ctrl+Z on the
   canvas leaves it cleared.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_keyed_selection_between_charts_e2e import _RED_BARS_JS
from .test_selection_tags_e2e import _TAG_IDS_JS, _UNSCROLL_JS
from .utils import (
    api_json,
    assert_in_view,
    assert_vega_canvas_rendered,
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


def select_tail(params: dict) -> str:
    """The model's reply that calls view.select with *params*, as the fenced protocol carries it."""
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": "view.select", "params": params}}) + "\n```"


class Dataflow:
    """Ana's dataflow, and a browser for each person who opens it."""

    def __init__(self, base: str, backend: str, browser, prefix: str):
        self.base, self.backend, self.browser = base, backend, browser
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
        """The View Analyst on the canvas, answering on Ana's scripted model."""
        token = self.tokens[self.owner]
        use_scripted_llm(self.backend, token)
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", token, method="POST", payload={"coord": AGENT})
        api_json(f"{base}/attachments", token, method="POST", payload={"coord": AGENT, "target": {"kind": "canvas"}})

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
        """Ask the View Analyst *message* in *page*'s chat, its model answering *replies*; return the chat."""
        script_agent_replies(self.backend, *replies, dataflow=self.project_id)
        panel = open_chat(page)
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


def open_chat(page):
    """The View Analyst's chat, opened from its avatar in the canvas's dock."""
    panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {AGENT_NAME}"))
    if panel.count() and panel.first.is_visible():
        return panel.first
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {AGENT_NAME}")).first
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


#: Keeps every change of the tag's ids in this tab, from now on.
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
        page.evaluate(_WATCH_TAG_JS, [COUNTER, "tallest"])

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
    save_workflow_test_screenshot(bob, FRAMES, test_name="bob-counts-his-own",
                                  clip_selector=f'.react-flow__node[data-id="{CHART}"] [aria-label="{BADGE}"]',
                                  fit_reactflow=False)

    # 2. The tag takes Ana's 20 ids, written once, which both tabs hold.
    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab")):
        wait_for_tag(page, TALLEST, who)
    page_changes = {who: page.evaluate("() => window.__curio_tag_changes")
                    for page, who in ((ana, "Ana's tab"), (bob, "Bob's tab"))}
    for who, changes in page_changes.items():
        assert changes == ["[]", json.dumps(TALLEST).replace(" ", "")], (
            f"{who}: the tag changed {changes!r}; it takes the agent's 20 ids once, from Ana's tab"
        )

    # 3. Bob's click replaces it in his tab alone; Show brings it back.
    bob.evaluate(_UNSCROLL_JS, CHART)
    frame_node(bob, CHART)
    selector = drawing_selector(bob, CHART)
    assert selector, "Bob's chart drew nothing"
    mark = mark_point(bob, selector, (0.5, 0.9))
    assert mark, "Bob's chart has no bar halfway across"
    bob.mouse.click(*assert_in_view(bob, mark["x"], mark["y"], "a bar halfway across Bob's chart"))
    deadline = time.monotonic() + 20
    while len(lit(bob, CHART, BOBS) or []) != 1 and time.monotonic() < deadline:
        bob.wait_for_timeout(250)
    clicked = lit(bob, CHART, BOBS) or []
    assert len(clicked) == 1, f"Bob's click lit {clicked!r} in his chart, not the one bar he clicked"
    show = badge_of(bob, CHART).get_by_role("button", name="Show")
    expect(show).to_be_visible(timeout=10000)
    save_workflow_test_screenshot(bob, FRAMES, test_name="bob-replaced-it",
                                  clip_selector=f'.react-flow__node[data-id="{CHART}"] [aria-label="{BADGE}"]',
                                  fit_reactflow=False)
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, after Bob's click in his tab")
    expect(badge_of(ana, CHART).get_by_role("button", name="Show")).to_have_count(0)
    show.click()
    wait_for_lit(bob, CHART, BOBS, BOBS, "Bob's chart, after Show")
    expect(show).to_have_count(0, timeout=10000)
    assert tag_ids(ana) == TALLEST, "Bob's click wrote the tag Ana's tab holds"

    # 4. Ana's chart drawn again, and her dataflow reopened, show it again.
    play_node(ana, CHART)
    wait_for_node_done(ana, CHART, node_type="vis-vega", timeout_ms=180000)
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, drawn again")
    ana.goto(f"{dataflow.base}/projects")
    ana.wait_for_load_state("domcontentloaded")
    dataflow.open(ana, "owner", nodes)
    run_all_and_wait(ana, timeout_ms=180000)
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, in her dataflow reopened")
    expect(badge_of(ana, CHART)).to_be_visible(timeout=15000)

    # The dashboard page shows none.
    board = ana.context.new_page()
    board.goto(f"{dataflow.base}/dashboard/{dataflow.project_id}")
    board.get_by_test_id("open-dataflow-link").wait_for(state="visible", timeout=45000)
    assert_vega_canvas_rendered(board, CHART, timeout=90000)
    drawn = next((ids for ids in (every, BOBS) if board.evaluate(_RED_BARS_JS, [CHART, len(ids)]) is not None), None)
    assert drawn is not None, "the dashboard's chart draws neither Ana's buildings nor Bob's"
    assert lit(board, CHART, drawn) == [], "the dashboard page shows the agent's selection"
    expect(board.get_by_role("group", name=BADGE)).to_have_count(0)
    board.close()

    # 5. Undo takes it off in both tabs; each goes back to what it showed before.
    panel = open_chat(ana)
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    card.get_by_role("button", name="Undo").click()
    expect(card.get_by_text("Undone")).to_be_visible(timeout=30000)
    for page, ids, who in ((ana, every, "Ana's"), (bob, BOBS, "Bob's")):
        wait_for_lit(page, CHART, ids, [], f"{who} chart, after the Undo")
        wait_for_lit(page, LINKED, ids, [], f"the chart linked to {who}, after the Undo")
        expect(badge_of(page, CHART)).to_have_count(0, timeout=15000)
    wait_for_tag(ana, [], "Ana's tab, after the Undo")

    # Selected again, Clear takes it off for everyone, and Ctrl+Z leaves it cleared.
    dataflow.ask(ana, "Select them again.", select_tail(top), "Selected again.")
    wait_for_lit(ana, CHART, every, TALLEST, "Ana's chart, selected again")
    expect(badge_of(bob, CHART)).to_be_visible(timeout=30000)
    badge_of(ana, CHART).get_by_role("button", name="Clear").click()
    for page, ids, who in ((ana, every, "Ana's"), (bob, BOBS, "Bob's")):
        wait_for_lit(page, CHART, ids, [], f"{who} chart, after Ana's Clear")
        expect(badge_of(page, CHART)).to_have_count(0, timeout=15000)
    bare = ana.evaluate(_BARE_PANE_JS)
    assert bare, "no point of Ana's canvas shows the bare pane"
    ana.mouse.click(bare["x"], bare["y"])
    ana.keyboard.press("Control+z")
    ana.wait_for_timeout(1500)
    expect(badge_of(ana, CHART)).to_have_count(0)
    wait_for_lit(ana, CHART, every, [], "Ana's chart, after Ctrl+Z on the canvas", timeout=3)

"""Example 40, the Loop's tallest buildings, with the agents: the five scenes
its walkthrough's agents' part tells.

``docs/examples/40-loop-tallest-buildings-linked-views.json`` keeps SCOUT's
Chicago Loop buildings at least as tall as its Minimum height, 100 m to start
with, the tallest first, and draws them in a Vega-Lite chart and an Autark map
linked by the buildings' id. Each scene opens on the example, the first three
before its tiles are pinned (``Walkthrough.start``), and runs it before its
clip starts:

1. the View Analyst, dropped on the chart, reads the chart's data and sees the
   chart as the asker's tab draws it;
2. it selects the 20 tallest buildings in the chart, and the chart and the map
   light them together, in the asker's tab and in a second tab of hers;
3. it pins the Minimum height, the chart and the map to the dashboard, and
   tries the Minimum height at 230 m and at 0 m there, which keeps nothing;
4. with Run stale nodes automatically on, the Node Builder, dropped on the
   Python node, sets the Minimum height to 200 m, and the asker's tab runs the
   node, the chart and the map again;
5. the Evaluator, on the canvas, judges the chart and the map against the
   dataflow's goal: it reads both and sees them as the asker's tab draws them,
   checks the heights, no empty values and all above 0, and tries the Minimum
   height at its two ends, 0 m and 230 m, which keeps nothing; its report card
   shows the verdict, the checks and the values tried.

The agents' replies are scripted (``utils/scripted_llm.py``), and each scene
checks the calls its agent made and what its tools gave it. What a clip
leaves out, the waits on the turns and the runs, is marked as a cut
(``ctx.mark``) in the recording.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
import time
from types import SimpleNamespace

from playwright.sync_api import expect

from ..utils import (
    KEEP_VEGA_VIEWS_INIT,
    api_json,
    assert_autark_map_drawn,
    assert_vega_canvas_rendered,
    captured_agent_calls,
    captured_agent_prompts,
    frame_nodes,
    node_locator,
    park_pointer,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    script_agent_replies,
    use_scripted_llm,
    wait_for_changes_kept,
)
from .crown_heights import (
    _agent,
    _centre,
    _change_lands,
    _close_chat,
    _drop_agent,
    _frame_all,
    _install,
    _open_chat,
    _reload,
    _said_only_what_was_scripted,
    _saved,
    _send,
    _session,
)
from .framework import Ctx, walkthrough
from .steps import load_example_spec


EXAMPLE = "40-loop-tallest-buildings-linked-views.json"
NAME = "Linked views: the Loop's tallest buildings"
TALL_BUILDINGS, HEIGHT_CHART, BUILDING_MAP = "tall-buildings", "height-chart", "building-map"
MIN_HEIGHT, BUILDING_ID = "min_height", "building_id"
VIEW_ANALYST, NODE_BUILDER = "agent.curio.view-analyst", "agent.curio.node-builder"
EVALUATOR = "agent.curio.generated-content-evaluator"

#: How long a Run All of the example, or the run a control's change starts,
#: may take on a busy GPU runner.
RUN_MS = 240000
#: How many buildings scene 2 selects, and the two buildings that tie for
#: the last place at 140.8 m, the first of which the chart lists first and
#: the selection takes. The walkthrough's page names both.
TOP = 20
TIE = (36, 78)
#: The minimum heights scene 3 tries, and the one scene 4 sets.
TRIED = (230, 0)
SET_TO = 200
#: The group an agent's selection shows in, below its view.
BADGE = "Agent's selection"
#: A pinned node's header offers to unpin it.
PINNED = '[data-tooltip="Unpin from dashboard"]'
#: Where a tile stands on the dashboard, which a node keeps unpinned.
PLACE = ("dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight")

READS_PROMPT = "Which buildings does this chart show, and which are the tallest?"
READS_REPLY = (
    "The chart draws 37 buildings, those of 100 m or more, the tallest first. Buildings 3 and 68 "
    "are the tallest, at 234 m, then building 23, at 230 m. In the picture the bars fall from "
    "234 m at the left to about 100 m at the right, and every bar is blue: none is picked."
)
READS_TITLE = "The tallest buildings"

SELECT_PROMPT = "Select the 20 tallest buildings in the chart."
SELECT_REPLY = (
    "I selected the 20 tallest buildings in the chart, for everyone in this dataflow: from "
    "buildings 3 and 68, at 234 m, down to building 36, at 140.8 m. Building 78 is 140.8 m tall "
    "too; the chart lists 36 first, so 78 is left out."
)
SELECT_TITLE = "The 20 tallest buildings"

PIN_PROMPT = "Pin the minimum height, the chart and the map to the dashboard."
PIN_REPLY = (
    "Tall buildings, with its Minimum height, Building heights and Building map are on the "
    "dashboard, each where it stood."
)
PIN_TITLE = "Tiles on the dashboard"
TRY_PROMPT = "Try the minimum height at 230 m and at 0 m on the dashboard."
TRY_REPLY = (
    "At 230 m the chart and the map show 4 buildings, the tallest 3 and 68, at 234 m, then 23, "
    "at 230 m. At 0 m they show all 123. Neither try changed your dashboard: it opens at 100 m, "
    "as before."
)

SET_PROMPT = "Set the minimum height to 200 m."
SET_REPLY = (
    "Tall buildings keeps the buildings of 200 m or more now. With auto-run on, your tab runs it, "
    "the chart and the map again."
)
SET_TITLE = "A higher minimum height"

#: The ends of the Minimum height's slider, which scene 5 tries.
ENDS = (0, 230)
#: The checks scene 5 runs on the heights the chart draws, and the words its
#: report card says them in.
HEIGHT_CHECKS = [{"check": "notEmpty", "column": "height"}, {"check": "range", "column": "height", "above": 0}]
CHECKED = ("height has no empty values", "height above 0")
JUDGE_PROMPT = "Do the chart and the map show where the Loop's tallest buildings stand?"
JUDGE_WORDS = (
    "Yes. The chart and the map draw the 37 buildings of 100 m or more, and the chart puts the "
    "tallest first: buildings 3 and 68, at 234 m, then 23, at 230 m. Every height is there and "
    "above 0, and both ends of the Minimum height leave buildings to draw: all 123 at 0 m, the 4 "
    "tallest at 230 m. This is advice: I changed nothing and kept nothing."
)
VERDICT = "Right"
#: The Evaluator's note on each try, by its number, judged from the rows the
#: try gave, as the evaluation skill asks, and the title of their column.
NOTES = {"1": "123 rows, so both draw all 123 buildings", "2": "4 rows, so both draw the 4 tallest"}
NOTES_TITLE = "Chart and map"
JUDGE_REPLY = JUDGE_WORDS + "\n\n```curio.v1\n" + json.dumps({"report": {
    "verdict": VERDICT,
    "findings": [],
    "tried": {"title": NOTES_TITLE, "notes": NOTES},
}}) + "\n```"
JUDGE_TITLE = "The chart and the map, judged"


# ---------------------------------------------------------------------------
# The example and its data
# ---------------------------------------------------------------------------

def _example() -> dict:
    return load_example_spec(EXAMPLE)


def _nodes(spec: dict) -> dict[str, dict]:
    return {node["id"]: node for node in spec["dataflow"]["nodes"]}


def _node_of(dataflow: dict, node_id: str) -> dict:
    """The node *node_id* of a saved dataflow."""
    return next(node for node in dataflow["nodes"] if node["id"] == node_id)


def _saved_output(ctx: Ctx, token: str, project_id: str, node_id: str) -> str | None:
    """The file of the output the dataflow keeps of *node_id*, if it keeps one."""
    outputs = api_json(f"{ctx.backend}/api/projects/{project_id}", token)["outputs"]
    return next((output["filename"] for output in outputs if output["node_id"] == node_id), None)


def _unpinned(spec: dict) -> dict:
    """The example before its tiles are pinned: no node pinned, each keeping
    the place on the dashboard a pin puts it back in."""
    spec = copy.deepcopy(spec)
    for node in spec["dataflow"]["nodes"]:
        node.pop("dashboardPinned", None)
    return spec


def _starting_minimum() -> float:
    """The Minimum height the example starts at."""
    from ..test_loop_tallest_buildings_dashboard_e2e import _slider

    return float(_slider(_example())["default"])


def _kept_at(minimum: float) -> list[tuple[int, float]]:
    """``(id, height)`` of the Data Catalog's buildings at least *minimum* m
    tall, in the step's order: the tallest first, a tie by id."""
    from ..test_loop_tallest_buildings_dashboard_e2e import BUILDINGS

    with BUILDINGS.open(encoding="utf-8") as handle:
        features = json.load(handle)["features"]
    rows = [(int(f["properties"][BUILDING_ID]), float(f["properties"]["height"])) for f in features]
    return sorted((row for row in rows if row[1] >= minimum), key=lambda row: (-row[1], row[0]))


def _lit_color() -> str:
    """The red the chart draws a picked bar in, which the map lights a
    building in too: its highlight color."""
    building_map = _nodes(_example())[BUILDING_MAP]
    return json.loads(building_map["content"])["map"]["highlightColor"].lower()


# ---------------------------------------------------------------------------
# What the agent was given
# ---------------------------------------------------------------------------

def _tool_reply(text: str, tool: str, params: dict) -> str:
    """A reply that says *text* and calls *tool* with *params*, as the fenced
    protocol carries the call."""
    request = {"toolRequest": {"tool": tool, "params": params}}
    return f"{text}\n\n```curio.v1\n{json.dumps(request)}\n```"


def _native_call(tool: str, params: dict) -> dict:
    """A reply that calls *tool* with *params* natively, and says nothing."""
    return {"text": "", "toolCalls": [{"name": tool, "arguments": params}]}


def _native_results(ctx: Ctx, project_id: str, tool: str) -> list[dict]:
    """Each result of *tool* the model was handed as a native tool message,
    parsed, once each, in the order of the calls. A native tool message names
    its tool as the call did, by its native name (``tools.wire_name``: each
    ``.`` of the id as ``__``), never by its id."""
    from utk_curio.backend.app.agents.application import tools

    native = tools.wire_name(tool)
    seen: set = set()
    results = []
    for messages in captured_agent_prompts(ctx.backend, dataflow=project_id):
        for message in messages:
            if not (isinstance(message, dict) and message.get("role") == "tool" and message.get("name") == native):
                continue
            if message.get("tool_call_id") in seen:
                continue
            seen.add(message.get("tool_call_id"))
            try:
                results.append(json.loads(message["content"]))
            except ValueError as exc:
                raise AssertionError(f"{tool} answered no JSON: {str(message['content'])[:500]}") from exc
    return results


def _fenced_results(ctx: Ctx, project_id: str, tool: str) -> list[dict]:
    """Each result of *tool* the model was handed on the fenced protocol,
    parsed, once each, in the order of the calls."""
    frame = f"[tool result] {tool}: ok\n"
    texts: list[str] = []
    for messages in captured_agent_prompts(ctx.backend, dataflow=project_id):
        for message in messages:
            content = message.get("content") if isinstance(message, dict) else None
            if (message.get("role") == "user" and isinstance(content, str)
                    and content.startswith(frame) and content not in texts):
                texts.append(content)
    return [json.loads(text[len(frame):]) for text in texts]


def _pictures_sent(ctx: Ctx, project_id: str) -> list[dict]:
    """Each picture the model was shown, once each, in the order of the
    view.picture calls that took them: on the result of its call, which the
    later requests of the turn hold again, as the scripted model's capture
    names it (``{mediaType, bytes, sha256, width, height}``)."""
    from utk_curio.backend.app.agents.application import tools

    from ..test_agent_view_pictures_e2e import MAX_BYTES, MAX_SIDE

    native = tools.wire_name("view.picture")
    seen: set = set()
    pictures = []
    for messages in captured_agent_prompts(ctx.backend, dataflow=project_id):
        for message in messages:
            if not (isinstance(message, dict) and message.get("role") == "tool" and message.get("name") == native):
                continue
            if message.get("tool_call_id") in seen:
                continue
            seen.add(message.get("tool_call_id"))
            carried = [one["picture"] for one in message.get("pictures") or ()
                       if isinstance(one, dict) and "picture" in one]
            assert len(carried) == 1, (
                f"a view.picture call's result carried {len(carried)} pictures: {str(message.get('content'))[:300]}"
            )
            pictures.append(carried[0])
    for picture in pictures:
        assert picture["mediaType"] == "image/png", picture
        assert 0 < picture["width"] <= MAX_SIDE and 0 < picture["height"] <= MAX_SIDE, picture
        assert 0 < picture["bytes"] <= MAX_BYTES, picture
    return pictures


def _calls_made(ctx: Ctx, project_id: str, count: int, what: str) -> None:
    """The scene's turns called the scripted model *count* times, the chat's
    title among them: a call it scripted no reply for would make one more."""
    deadline = time.monotonic() + 30
    calls = captured_agent_calls(ctx.backend, dataflow=project_id)
    while len(calls) < count and time.monotonic() < deadline:
        time.sleep(0.5)
        calls = captured_agent_calls(ctx.backend, dataflow=project_id)
    assert len(calls) == count, f"{what}: the agent called the model {len(calls)} times, not {count}: {calls}"


def _until(check, what: str, *, timeout_s: float = 30):
    """Poll *check* until it gives something true, or fail saying *what*."""
    deadline = time.monotonic() + timeout_s
    found = check()
    while not found and time.monotonic() < deadline:
        time.sleep(0.25)
        found = check()
    assert found, f"{what} within {timeout_s:.0f} s"
    return found


# ---------------------------------------------------------------------------
# The views
# ---------------------------------------------------------------------------

# The values of *key* of the bars a chart draws in *color*, from its view's
# scenegraph (kept by KEEP_VEGA_VIEWS_INIT); null before it draws a bar.
_CHART_BARS_IN_JS = """([id, key, color]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    const lit = [];
    let bars = 0;
    const visit = (mark) => {
        if (!mark) return;
        if (mark.marktype === "rect" && mark.role === "mark") {
            for (const item of mark.items || []) {
                if (!item.datum) continue;
                bars += 1;
                if (String(item.fill || "").toLowerCase() === color) lit.push(item.datum[key]);
            }
            return;
        }
        if (mark.marktype === "group") {
            for (const group of mark.items || []) {
                for (const child of group.items || []) visit(child);
            }
        }
    };
    visit(view.scenegraph().root);
    return bars ? lit : null;
}"""


def _lit(page) -> tuple[list[int] | None, list[int] | None]:
    """The buildings the chart draws red and those the map lights, each
    sorted; None for a view that draws none yet."""
    from ..test_workflows import _MAP_LIT_KEYS_JS

    bars = page.evaluate(_CHART_BARS_IN_JS, [HEIGHT_CHART, BUILDING_ID, _lit_color()])
    state = page.evaluate(_MAP_LIT_KEYS_JS, [BUILDING_MAP, BUILDING_ID])
    lit = state.get("lit") if isinstance(state, dict) else None
    return (None if bars is None else sorted(int(b) for b in bars),
            None if lit is None else sorted(int(b) for b in lit))


def _wait_for_lit(page, expected: list[int], what: str, *, timeout_s: float = 60) -> None:
    """Wait until the chart draws the bars of *expected* red, and the map
    lights the same buildings, and no others."""
    deadline = time.monotonic() + timeout_s
    seen = _lit(page)
    while seen != (expected, expected) and time.monotonic() < deadline:
        page.wait_for_timeout(250)
        seen = _lit(page)
    assert seen == (expected, expected), (
        f"{what}: the chart draws {seen[0]!r} red and the map lights {seen[1]!r}, not the buildings {expected!r}"
    )


def _badge(page):
    return node_locator(page, HEIGHT_CHART).get_by_role("group", name=BADGE)


def _open_second_tab(tab, frontend: str, project_id: str) -> None:
    """Open the dataflow in *tab*, another tab of the asker's, and wait until
    its room names it the owner's and the canvas is bound to the doc."""
    tab.goto(f"{frontend}/dataflow/{project_id}", timeout=120000)
    for node_id in (TALL_BUILDINGS, HEIGHT_CHART, BUILDING_MAP):
        node_locator(tab, node_id).wait_for(timeout=45000)
    try:
        tab.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)
        tab.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
    except Exception as exc:  # noqa: BLE001 - said in the scene's words
        raise AssertionError("the dataflow's room never named the second tab the owner's, with its doc bound") from exc


def _askers_pictures(panel, seen: list[tuple[str, dict]]) -> None:
    """The asker's card of each picture the model saw, *seen* as the title of
    its node and the picture: it names the node, shows the picture (the same
    bytes, decoded at its size) and says only she sees it."""
    from ..test_agent_view_pictures_e2e import IMAGE_JS, TIMES

    cards = panel.locator("[data-curio-picture]")
    expect(cards).to_have_count(len(seen), timeout=30000)
    for title, picture in seen:
        card = cards.filter(has_text=f"Looked at {title}")
        expect(card).to_have_count(1)
        image = card.locator("img")
        expect(image).to_be_visible(timeout=30000)
        width, height = picture["width"], picture["height"]
        expect(card).to_contain_text(f"As your tab showed it, {width} {TIMES} {height}. Only you see this picture.")
        drawn = image.evaluate(IMAGE_JS)
        held = hashlib.sha256(base64.b64decode(drawn["base64"])).hexdigest()
        assert (drawn["width"], drawn["height"], drawn["type"], held) == (width, height, "image/png", picture["sha256"]), (
            f"the card of {title} shows a {drawn['width']} x {drawn['height']} {drawn['type']}, not the model's "
            f"{width} x {height} picture of it"
        )


# The rows of a report card's Values tried: each try's number, and its cells
# by the headings of their columns.
_TRIES_JS = """(section) => {
    const table = section.querySelector("table");
    const head = [...table.tHead.rows[0].cells].map((th) => th.textContent);
    return [...table.tBodies[0].rows].map((tr) => ({
        try: tr.getAttribute("data-curio-try"),
        cells: Object.fromEntries([...tr.cells].map((td, i) => [head[i], td.textContent])),
    }));
}"""


# Scrolls the chat's transcript, the nearest box around the element that
# scrolls, until the element's top stands at the transcript's top.
_TO_THE_TOP_JS = """(el) => {
    let box = el.parentElement;
    while (box && !(box.scrollHeight > box.clientHeight && /(auto|scroll)/.test(getComputedStyle(box).overflowY))) {
        box = box.parentElement;
    }
    if (box) box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - 8;
}"""


def _run(page) -> None:
    """Run the example, its chart and its map drawn: the clip starts after."""
    page.wait_for_selector(".react-flow__node", timeout=45000)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    assert_vega_canvas_rendered(page, HEIGHT_CHART, timeout=60000)
    assert_autark_map_drawn(page, BUILDING_MAP, timeout=60000)


# ---------------------------------------------------------------------------
# The scenes
# ---------------------------------------------------------------------------

@walkthrough(
    slug="loop-tallest-reads-the-chart",
    title="The Loop's tallest buildings: an agent reads the chart",
    premise="The View Analyst, dropped on the chart of the Loop's tallest buildings, reads the "
            "chart's data, the 37 buildings of 100 m or more, and looks at the chart as the "
            "asker's tab draws it. Its chat shows her the picture it saw, and its answer names "
            "the tallest.",
    tests=["test_frontend/test_agent_view_pictures_e2e.py"],
    example=EXAMPLE,
    dataflow_name=NAME,
    start=_unpinned,
)
def loop_tallest_reads_the_chart(ctx: Ctx) -> None:
    from ..test_agent_view_pictures_e2e import askers_card, the_picture_sent

    page = ctx.page
    require_webgpu(page)
    token, project_id = _session(page)
    analyst = _agent(VIEW_ANALYST)
    kept = _kept_at(_starting_minimum())
    # What the reply says of the data.
    assert len(kept) == 37 and kept[:3] == [(3, 234.0), (68, 234.0), (23, 230.0)], kept[:3]
    use_scripted_llm(ctx.backend, token)
    _install(ctx, token, project_id, analyst)
    # The chart's data, then its picture, the answer, and the chat's title.
    script_agent_replies(
        ctx.backend,
        _native_call("node.output.read", {"nodeId": HEIGHT_CHART}),
        _native_call("view.picture", {"nodeId": HEIGHT_CHART}),
        READS_REPLY,
        READS_TITLE,
        dataflow=project_id, native_tools=True, pictures=True,
    )
    _reload(page)
    _run(page)
    _frame_all(ctx)

    ctx.mark("clip", "start")
    _drop_agent(ctx, analyst, _centre(page, HEIGHT_CHART))
    panel = _open_chat(ctx, analyst)
    _send(ctx, panel, READS_PROMPT)
    answer = panel.get_by_text(READS_REPLY)
    ctx.mark("cut", "start")
    expect(answer).to_be_visible(timeout=120000)
    ctx.mark("cut", "end")
    # The model was shown the chart as the asker's tab drew it, and her chat
    # shows her that picture, on its card.
    picture = the_picture_sent(SimpleNamespace(backend=ctx.backend, project_id=project_id))
    askers_card(panel, picture, _nodes(_example())[HEIGHT_CHART]["title"])
    ctx.focus(panel.locator("[data-curio-picture]"), hold=2200)
    ctx.focus(answer, hold=2200)
    ctx.capture("picture-seen", fit_reactflow=False)
    _said_only_what_was_scripted(panel)
    _close_chat(ctx, panel)
    ctx.beat(2500)
    ctx.mark("clip", "end")

    # node.output.read gave the chart's data, the step's rows: their count
    # and the first of them, the tallest.
    reads = _native_results(ctx, project_id, "node.output.read")
    assert len(reads) == 1, reads
    output = reads[0].get("output") or {}
    assert output.get("rowCount") == len(kept), f"the agent read {output.get('rowCount')} rows of the chart: {reads[0]}"
    first = [int(row[BUILDING_ID]) for row in output.get("sampleRows") or []]
    assert first and first == [building for building, _ in kept[:len(first)]], (
        f"the chart's first rows, as the agent read them, are the buildings {first}: {reads[0]}"
    )
    # The two calls, the answer and the title.
    _calls_made(ctx, project_id, 4, "Asked what the chart shows")


@walkthrough(
    slug="loop-tallest-selects-the-tallest",
    title="The Loop's tallest buildings: an agent selects the 20 tallest",
    premise="Asked for the 20 tallest buildings, the View Analyst on the chart selects them for "
            "everyone in the dataflow. Its change lands at once: the chart draws their bars red "
            "and the map lights the same buildings, in the asker's tab and in a second tab of "
            "hers. Buildings 36 and 78 are both 140.8 m tall; the chart lists 36 first, so the "
            "20 end at 36.",
    tests=["test_frontend/test_agent_view_select_e2e.py",
           "test_frontend/test_agent_view_select_map_e2e.py"],
    example=EXAMPLE,
    dataflow_name=NAME,
    start=_unpinned,
)
def loop_tallest_selects_the_tallest(ctx: Ctx) -> None:
    page = ctx.page
    require_webgpu(page)
    token, project_id = _session(page)
    analyst = _agent(VIEW_ANALYST)
    kept = _kept_at(_starting_minimum())
    # The 20th and the 21st tie. view.select's top takes the largest heights
    # and, of a tie, the row the chart's data holds first, which the step
    # sorts by id: the 20 end at 36, as the reply and the page say.
    tie = kept[TOP - 1:TOP + 1]
    assert [building for building, _ in tie] == list(TIE) and tie[0][1] == tie[1][1], kept[TOP - 2:TOP + 2]
    assert round(tie[0][1], 1) == 140.8, tie
    tallest = sorted(building for building, _ in kept[:TOP])
    use_scripted_llm(ctx.backend, token)
    _install(ctx, token, project_id, analyst, target={"kind": "node", "targetId": HEIGHT_CHART})
    # The selection, the answer once it landed, and the chat's title.
    script_agent_replies(
        ctx.backend,
        _tool_reply("I select the 20 tallest buildings in the chart.", "view.select",
                    {"nodeId": HEIGHT_CHART, "top": {"column": "height", "n": TOP, "order": "largest"}}),
        SELECT_REPLY,
        SELECT_TITLE,
        dataflow=project_id,
    )
    # Every tab of the asker's keeps its charts' views, which the checks read.
    page.context.add_init_script(KEEP_VEGA_VIEWS_INIT)
    _reload(page)
    _run(page)
    _wait_for_lit(page, [], "Before the agent selected")
    # Her second tab, which runs the dataflow too.
    other = page.context.new_page()
    try:
        _open_second_tab(other, ctx.frontend, project_id)
        require_webgpu(other)
        _run(other)
        _wait_for_lit(other, [], "The second tab, before the agent selected")
        page.bring_to_front()
        _frame_all(ctx)

        ctx.mark("clip", "start")
        panel = _open_chat(ctx, analyst)
        _send(ctx, panel, SELECT_PROMPT)
        _change_lands(ctx, panel)
        card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
        expect(card.get_by_text(re.compile(rf"^Selected {TOP} buildings in "))).to_be_visible(timeout=10000)
        expect(panel.get_by_text(SELECT_REPLY)).to_be_visible(timeout=60000)
        _said_only_what_was_scripted(panel)
        _close_chat(ctx, panel)
        frame_nodes(page, [HEIGHT_CHART, BUILDING_MAP])
        park_pointer(page)
        ctx.mark("cut", "start")
        _wait_for_lit(page, tallest, "The asker's tab, once the agent selected")
        ctx.mark("cut", "end")
        ctx.focus(_badge(page), hold=1800)
        ctx.beat(2500)
        ctx.mark("clip", "end")

        # Her second tab shows the selection too, in the chart and on the
        # map, under the same badge.
        _wait_for_lit(other, tallest, "The second tab, once the agent selected")
        said = re.compile(rf"^{re.escape(analyst.name)}, asked by .+: {TOP} buildings\s*Clear$")
        for tab in (page, other):
            expect(_badge(tab)).to_have_text(said, timeout=15000)
    finally:
        other.close()

    # The dataflow keeps it on the chart, by the chart's key field.
    entry = ((_node_of(_saved(ctx, token, project_id), HEIGHT_CHART).get("metadata") or {})
             .get("sharedSelections") or {}).get("*") or {}
    assert entry.get("field") == BUILDING_ID, entry
    assert sorted(int(value) for value in entry.get("values") or []) == tallest, entry
    # The call, the answer and the title.
    _calls_made(ctx, project_id, 3, "Asked for the 20 tallest")
    ctx.capture_node("chart-selected", HEIGHT_CHART)
    ctx.capture_node("map-selected", BUILDING_MAP)


@walkthrough(
    slug="loop-tallest-pins-and-tries",
    title="The Loop's tallest buildings: an agent pins the tiles and tries the control",
    premise="The View Analyst pins the Minimum height, the chart and the map to the dashboard, "
            "each where it stood, and tries the Minimum height at 230 m and at 0 m there, as a "
            "visitor's move of the slider runs: the chart and the map show 4 buildings, then all "
            "123. A try keeps nothing: the dashboard opens at 100 m, on its 37 buildings.",
    tests=["test_frontend/test_agent_dashboard_pin_e2e.py",
           "test_frontend/test_loop_tallest_buildings_dashboard_e2e.py"],
    example=EXAMPLE,
    dataflow_name=NAME,
    start=_unpinned,
    # The scene ends on the dashboard page, which lays its tiles out itself.
    fit_reactflow=False,
)
def loop_tallest_pins_and_tries(ctx: Ctx) -> None:
    from utk_curio.backend.app.execution.code_references import effective_value

    from ..test_dashboard_page_e2e import _catalog_ids
    from ..test_loop_tallest_buildings_dashboard_e2e import _buildings_at_least, _tiles_show

    page = ctx.page
    require_webgpu(page)
    token, project_id = _session(page)
    analyst = _agent(VIEW_ANALYST)
    minimum = _starting_minimum()
    tiles = (TALL_BUILDINGS, HEIGHT_CHART, BUILDING_MAP)
    use_scripted_llm(ctx.backend, token)
    _install(ctx, token, project_id, analyst, target={"kind": "canvas"})
    # The first ask: the pins, the answer once they landed, and the chat's
    # title. The second: a try at each height, then the answer. A try changes
    # only a control a pinned node puts on the dashboard, so the step's tile
    # is pinned with the chart and the map.
    script_agent_replies(
        ctx.backend,
        _tool_reply("I pin the three to the dashboard.", "dashboard.write", {"pin": list(tiles)}),
        PIN_REPLY,
        PIN_TITLE,
        _tool_reply(f"I try {TRIED[0]} m first.", "dashboard.try",
                    {"values": {TALL_BUILDINGS: {MIN_HEIGHT: TRIED[0]}}}),
        _tool_reply(f"Then {TRIED[1]} m.", "dashboard.try",
                    {"values": {TALL_BUILDINGS: {MIN_HEIGHT: TRIED[1]}}}),
        TRY_REPLY,
        dataflow=project_id,
    )
    page.context.add_init_script(KEEP_VEGA_VIEWS_INIT)
    _reload(page)
    _run(page)
    for node_id in tiles:
        expect(node_locator(page, node_id).locator(PINNED)).to_have_count(0)
    _frame_all(ctx)

    ctx.mark("clip", "start")
    panel = _open_chat(ctx, analyst)
    _send(ctx, panel, PIN_PROMPT)
    _change_lands(ctx, panel)
    card = panel.get_by_role("group", name="Change: Changed the dashboard").first
    expect(card.get_by_text(re.compile(r"^Pinned "))).to_be_visible(timeout=10000)
    expect(panel.get_by_text(PIN_REPLY)).to_be_visible(timeout=60000)
    for node_id in tiles:
        expect(node_locator(page, node_id).locator(PINNED)).to_have_count(1, timeout=30000)
    # The asker's tab saves the output the pinned tiles draw, which the
    # dashboard opens on.
    ctx.mark("cut", "start")
    _until(lambda: TALL_BUILDINGS in {
        output["node_id"] for output in api_json(f"{ctx.backend}/api/projects/{project_id}", token)["outputs"]
    }, "the asker's tab never saved the output the pinned tiles draw", timeout_s=60)
    catalog = _catalog_ids(ctx.backend, token, project_id)
    ctx.mark("cut", "end")
    _send(ctx, panel, TRY_PROMPT)
    answer = panel.get_by_text(TRY_REPLY)
    ctx.mark("cut", "start")
    expect(answer).to_be_visible(timeout=RUN_MS)
    ctx.mark("cut", "end")
    ctx.focus(answer, hold=2500)
    _said_only_what_was_scripted(panel)
    _close_chat(ctx, panel)
    ctx.click(page.get_by_test_id("share-menu-btn"), force=True)
    ctx.focus(page.get_by_test_id("open-dashboard-link"), hold=1200)
    # Open dashboard opens a tab of its own, and a recording holds one page,
    # so the dashboard opens in this one. The clip cuts from the menu to the
    # drawn dashboard: the owner's 37 buildings, as the tries left it.
    ctx.mark("cut", "start")
    wait_for_changes_kept(page)
    page.goto(f"{ctx.frontend}/dashboard/{project_id}")
    page.get_by_test_id("edit-layout-btn").wait_for(state="visible", timeout=45000)
    _tiles_show(page, _buildings_at_least(minimum))
    park_pointer(page)
    ctx.mark("cut", "end")
    ctx.beat(2500)
    ctx.mark("clip", "end")

    # The three are pinned, each where the example places it.
    saved = _saved(ctx, token, project_id)
    shipped = _nodes(_example())
    for node_id in tiles:
        node = _node_of(saved, node_id)
        assert node.get("dashboardPinned") is True, f"{node_id} is not pinned in the saved dataflow"
        place = {key: node.get(key) for key in PLACE}
        assert place == {key: shipped[node_id][key] for key in PLACE}, f"{node_id} stands at {place}"
    # Each try ran the step at its height: the chart and the map draw its rows.
    tried = _fenced_results(ctx, project_id, "dashboard.try")
    assert len(tried) == len(TRIED), tried
    for result, height in zip(tried, TRIED):
        rows = _kept_at(height)
        drawn = {tile["nodeId"]: [d for d in tile["drawsFrom"] if d.get("nodeId") == TALL_BUILDINGS]
                 for tile in result["tiles"]}
        for node_id in (HEIGHT_CHART, BUILDING_MAP):
            assert len(drawn.get(node_id) or []) == 1, f"at {height} m, {node_id} draws {drawn.get(node_id)}: {result}"
            output = drawn[node_id][0].get("output") or {}
            first = [int(row[BUILDING_ID]) for row in output.get("sampleRows") or []]
            assert output.get("rowCount") == len(rows) and first == [b for b, _ in rows[:len(first)]], (
                f"at {height} m, {node_id} draws {output.get('rowCount')} rows, first {first}, not the "
                f"{len(rows)} buildings that tall: {result}"
            )
    # The tries kept nothing: the Minimum height is the example's, and the
    # Data Catalog holds what it held.
    step = _node_of(saved, TALL_BUILDINGS)
    widget = next(w for w in step["metadata"]["widgets"] if w["name"] == MIN_HEIGHT)
    assert effective_value(widget) == minimum, widget
    assert _catalog_ids(ctx.backend, token, project_id) == catalog, "a try added to the Data Catalog"
    # Two turns: the pin, its answer and the title; two tries and the answer.
    _calls_made(ctx, project_id, 6, "Asked to pin the tiles and to try the control")


@walkthrough(
    slug="loop-tallest-sets-the-control",
    title="The Loop's tallest buildings: an agent sets the Minimum height",
    premise="With Run stale nodes automatically on, the Node Builder, dropped on the Python "
            "node, sets its Minimum height to 200 m. Its change lands at once, and the asker's "
            "tab runs the node, the chart and the map again: 5 buildings remain.",
    tests=["test_frontend/test_agent_widget_auto_run_e2e.py",
           "test_frontend/test_auto_run_e2e.py"],
    example=EXAMPLE,
    dataflow_name=NAME,
)
def loop_tallest_sets_the_control(ctx: Ctx) -> None:
    from utk_curio.backend.app.execution.code_references import effective_value

    from ..test_auto_run_e2e import _runs, _toggle, _view_menu
    from ..test_loop_tallest_buildings_dashboard_e2e import _buildings_at_least, _tiles_show

    page = ctx.page
    require_webgpu(page)
    token, project_id = _session(page)
    node_builder = _agent(NODE_BUILDER)
    use_scripted_llm(ctx.backend, token)
    _install(ctx, token, project_id, node_builder)
    # The setting, the answer once it landed, and the chat's title.
    script_agent_replies(
        ctx.backend,
        _tool_reply(f"I set the Minimum height to {SET_TO} m.", "node.settings.write",
                    {"nodeId": TALL_BUILDINGS, "widgets": {MIN_HEIGHT: SET_TO}}),
        SET_REPLY,
        SET_TITLE,
        dataflow=project_id,
    )
    page.context.add_init_script(KEEP_VEGA_VIEWS_INIT)
    _reload(page)
    _run(page)
    _tiles_show(page, _buildings_at_least(_starting_minimum()))
    _frame_all(ctx)
    before = len(_runs(ctx.backend, token, project_id))

    ctx.mark("clip", "start")
    # Run stale nodes automatically, in the View menu: a value set to a
    # node's widget runs the node and the nodes below it.
    ctx.click(_view_menu(page))
    toggle = _toggle(page)
    toggle.wait_for(state="visible", timeout=10000)
    if toggle.get_attribute("aria-pressed") != "true":
        ctx.click(toggle)
    if _toggle(page).count():
        expect(_toggle(page)).to_have_attribute("aria-pressed", "true", timeout=10000)
        page.keyboard.press("Escape")
    expect(_toggle(page)).to_have_count(0)
    _drop_agent(ctx, node_builder, _centre(page, TALL_BUILDINGS))
    panel = _open_chat(ctx, node_builder)
    _send(ctx, panel, SET_PROMPT)
    _change_lands(ctx, panel)
    expect(panel.get_by_text(SET_REPLY)).to_be_visible(timeout=60000)
    _said_only_what_was_scripted(panel)
    _close_chat(ctx, panel)
    _frame_all(ctx)
    ctx.mark("cut", "start")
    _tiles_show(page, _buildings_at_least(SET_TO))
    ctx.mark("cut", "end")
    ctx.beat(2500)
    ctx.mark("clip", "end")

    # One run, an automatic one, which ran the step: the asker's tab started
    # it, as a value set there starts one.
    time.sleep(3)
    runs = _runs(ctx.backend, token, project_id)
    assert len(runs) == before + 1, f"the agent's value started {len(runs) - before} runs: {runs[:3]}"
    auto = api_json(f"{ctx.backend}/api/runs/{runs[0]['id']}", token, dataflow=project_id)
    assert auto["trigger"] == "auto", auto
    assert TALL_BUILDINGS in [step["nodeId"] for step in auto["steps"]], auto["steps"]
    step = _node_of(_saved(ctx, token, project_id), TALL_BUILDINGS)
    widget = next(w for w in step["metadata"]["widgets"] if w["name"] == MIN_HEIGHT)
    assert effective_value(widget) == SET_TO, widget
    # The setting, the answer and the title.
    _calls_made(ctx, project_id, 3, "Asked to set the minimum height")


@walkthrough(
    slug="loop-tallest-judges-the-views",
    title="The Loop's tallest buildings: an agent judges the chart and the map",
    premise="The Evaluator, on the canvas, judges whether the chart and the map show where the "
            "Loop's tallest buildings stand. It reads both views' data and sees each as the "
            "asker's tab draws it, checks that every height is there and above 0, and tries the "
            "Minimum height at its two ends, 0 m and 230 m, which keeps nothing. Its report card "
            "says Right, with both checks passed and what the chart and the map get at each end: "
            "all 123 buildings, then 4.",
    tests=["test_frontend/test_agent_evaluator_report_e2e.py",
           "test_frontend/test_agent_map_picture_e2e.py",
           "test_agents/test_dataflow_try.py"],
    example=EXAMPLE,
    dataflow_name=NAME,
)
def loop_tallest_judges_the_views(ctx: Ctx) -> None:
    from utk_curio.backend.app.execution.code_references import effective_value

    from ..test_auto_run_e2e import _runs
    from ..test_dashboard_page_e2e import _catalog_ids
    from ..test_loop_tallest_buildings_dashboard_e2e import _buildings_at_least, _slider, _tiles_show

    page = ctx.page
    require_webgpu(page)
    token, project_id = _session(page)
    evaluator = _agent(EVALUATOR)
    shipped = _nodes(_example())
    titles = (shipped[HEIGHT_CHART]["title"], shipped[BUILDING_MAP]["title"])
    slider = _slider(_example())
    units = slider["options"]["units"]
    minimum = _starting_minimum()
    kept = _kept_at(minimum)
    at_ends = [_kept_at(end) for end in ENDS]
    # The slider's two ends, and what the reply and the notes say of the data.
    assert (slider["options"]["min"], slider["options"]["max"]) == ENDS, slider
    assert len(kept) == 37 and kept[:3] == [(3, 234.0), (68, 234.0), (23, 230.0)], kept[:3]
    assert [len(rows) for rows in at_ends] == [123, 4], [len(rows) for rows in at_ends]
    assert all(height > 0 for _, height in at_ends[0]), "a building of the Data Catalog is not above 0 m"
    use_scripted_llm(ctx.backend, token)
    _install(ctx, token, project_id, evaluator)
    base = f"{ctx.backend}/api/agents/projects/{project_id}"
    attachment = api_json(f"{base}/attachments", token, method="POST",
                          payload={"coord": evaluator.dir_name, "target": {"kind": "canvas"}})["attachmentId"]
    # Both views' data, a picture of each, the checks on the chart's heights,
    # a try at each end of the slider with the same checks, the answer with
    # its report, and the chat's title.
    tries = [
        _native_call("dataflow.try", {"nodeIds": [HEIGHT_CHART, BUILDING_MAP],
                                      "values": {TALL_BUILDINGS: {MIN_HEIGHT: end}},
                                      "checks": {HEIGHT_CHART: HEIGHT_CHECKS}})
        for end in ENDS
    ]
    script_agent_replies(
        ctx.backend,
        _native_call("node.output.read", {"nodeId": HEIGHT_CHART}),
        _native_call("node.output.read", {"nodeId": BUILDING_MAP}),
        _native_call("view.picture", {"nodeId": HEIGHT_CHART}),
        _native_call("view.picture", {"nodeId": BUILDING_MAP}),
        _native_call("node.check", {"nodeId": HEIGHT_CHART, "checks": HEIGHT_CHECKS}),
        *tries,
        JUDGE_REPLY,
        JUDGE_TITLE,
        dataflow=project_id, native_tools=True, pictures=True,
    )
    page.context.add_init_script(KEEP_VEGA_VIEWS_INIT)
    _reload(page)
    _run(page)
    # What the tries leave as it is: the runs on the server, the step's output
    # that File > Save records for the pinned chart and map, as the dashboard's
    # test saves it, and the Data Catalog.
    runs = len(_runs(ctx.backend, token, project_id))
    save_dataflow(page)
    output = _until(lambda: _saved_output(ctx, token, project_id, TALL_BUILDINGS),
                    "the save never recorded the output the pinned chart and map read", timeout_s=60)
    catalog = _catalog_ids(ctx.backend, token, project_id)
    _frame_all(ctx)

    ctx.mark("clip", "start")
    panel = _open_chat(ctx, evaluator)
    _send(ctx, panel, JUDGE_PROMPT)
    answer = panel.get_by_text(JUDGE_WORDS)
    ctx.mark("cut", "start")
    expect(answer).to_be_visible(timeout=RUN_MS)
    report = panel.locator("[data-curio-report]")
    expect(report).to_have_count(1, timeout=30000)
    # The model was shown the chart and the map as the asker's tab drew them,
    # and her chat shows her both pictures, each on its card.
    pictures = _pictures_sent(ctx, project_id)
    assert len(pictures) == 2, f"the model was shown {len(pictures)} pictures, not one of each view"
    _askers_pictures(panel, list(zip(titles, pictures)))
    # The card: the verdict, the two checks on the chart's heights at the
    # current Minimum height, both passed, and a row for each end tried.
    expect(report.get_by_text(VERDICT, exact=True)).to_have_count(1)
    expect(report.locator("[data-curio-finding]")).to_have_count(0)
    checks = report.locator(f'[data-curio-report-checks="{HEIGHT_CHART}"]')
    expect(checks).to_contain_text(f"Checks on {titles[0]}, at the current {minimum:g} {units}")
    passed = checks.locator('[data-curio-check="passed"]')
    expect(passed).to_have_count(len(CHECKED))
    for row, words in enumerate(CHECKED):
        expect(passed.nth(row)).to_contain_text(words)
        expect(passed.nth(row)).to_contain_text("Passed")
    expect(checks.locator('[data-curio-check="failed"]')).to_have_count(0)
    values = report.locator("[data-curio-report-tries]")
    shown = values.evaluate(_TRIES_JS)
    assert shown == [
        {"try": str(number), "cells": {
            slider["label"]: f"{end:g} {units}",
            titles[0]: f"{len(rows)} rows",
            titles[1]: f"{len(rows)} rows",
            "Checks": "All passed",
            NOTES_TITLE: NOTES[str(number)],
        }}
        for number, (end, rows) in enumerate(zip(ENDS, at_ends), start=1)
    ], f"the card's Values tried reads {shown}"
    expect(values).to_contain_text(f"Nothing was kept, and the control still reads {minimum:g} {units}.")
    # The reply's block shows nowhere, and the chip under it runs the checks again.
    expect(panel.get_by_text("curio.v1")).to_have_count(0)
    expect(panel.get_by_text('"verdict"')).to_have_count(0)
    expect(panel.get_by_role("button", name="Run the checks again", exact=True)).to_have_count(1)
    ctx.mark("cut", "end")
    for title in titles:
        card = panel.locator("[data-curio-picture]").filter(has_text=f"Looked at {title}")
        card.scroll_into_view_if_needed()
        ctx.focus(card, hold=1800)
    report.evaluate(_TO_THE_TOP_JS)
    ctx.beat(400)
    ctx.focus(report, hold=2500)
    ctx.focus(values, hold=2500)
    ctx.capture("report", fit_reactflow=False)
    _said_only_what_was_scripted(panel)
    _close_chat(ctx, panel)
    ctx.beat(2500)
    ctx.mark("clip", "end")

    # node.output.read gave each view's data, the step's rows: their count and
    # the first of them, the tallest.
    reads = _native_results(ctx, project_id, "node.output.read")
    assert [read.get("nodeId") for read in reads] == [HEIGHT_CHART, BUILDING_MAP], reads
    for read in reads:
        got = read.get("output") or {}
        first = [int(row[BUILDING_ID]) for row in got.get("sampleRows") or []]
        assert got.get("rowCount") == len(kept) and first and first == [b for b, _ in kept[:len(first)]], (
            f"the agent read {got.get('rowCount')} rows of {read.get('nodeId')}, first {first}: {read}"
        )
    # node.check ran both checks on every row of the chart's data, and both passed.
    checked = _native_results(ctx, project_id, "node.check")
    assert len(checked) == 1 and checked[0].get("nodeId") == HEIGHT_CHART, checked
    assert checked[0].get("rows") == len(kept), checked
    assert [(one.get("check"), one.get("passed"), one.get("failing")) for one in checked[0].get("checks") or []] == [
        (words, True, 0) for words in CHECKED], checked
    # Each try ran the step at its end of the slider, and the chart and the map
    # got the rows it kept, on which both checks passed.
    tried = _native_results(ctx, project_id, "dataflow.try")
    assert [one.get("try") for one in tried] == [1, 2], tried
    for one, end, rows in zip(tried, ENDS, at_ends):
        assert one.get("values") == {TALL_BUILDINGS: {MIN_HEIGHT: end}}, one
        nodes = {entry.get("nodeId"): entry for entry in one.get("nodes") or []}
        assert (nodes.get(TALL_BUILDINGS) or {}).get("status") == "ran", f"at {end} m the step did not run: {one}"
        for node_id in (HEIGHT_CHART, BUILDING_MAP):
            entry = nodes.get(node_id) or {}
            got = entry.get("output") or {}
            first = [int(row[BUILDING_ID]) for row in got.get("sampleRows") or []]
            assert (entry.get("status") == "ran" and got.get("rowCount") == len(rows)
                    and first and first == [b for b, _ in rows[:len(first)]]), (
                f"at {end} m, {node_id} got {got.get('rowCount')} rows, first {first}, not the "
                f"{len(rows)} buildings that tall: {one}"
            )
        assert [(check.get("check"), check.get("passed")) for check in nodes[HEIGHT_CHART].get("checks") or []] == [
            (words, True) for words in CHECKED], one
        assert str(one.get("kept") or "").startswith("Nothing was kept"), one
    # The chat keeps the report its card shows: no finding, the checks on the
    # chart, each try with its note, who asked, and the two pictures it saw.
    session = api_json(f"{base}/attachments/{attachment}/session", token)
    parts = [part for turn in session["turns"] for part in turn.get("content") or []]
    reports = [part for part in parts if part.get("type") == "report"]
    assert len(reports) == 1, f"the chat keeps {len(reports)} reports"
    said = reports[0]
    assert said.get("verdict") == VERDICT and said.get("findings") == [], said
    assert (said.get("askedBy") or {}).get("name"), said
    assert [node.get("nodeId") for node in said.get("checks") or []] == [HEIGHT_CHART], said
    assert [(one.get("try"), one.get("note")) for one in said.get("tries") or []] == [
        (int(number), note) for number, note in NOTES.items()], said
    assert said.get("notesTitle") == NOTES_TITLE, said
    assert [part.get("nodeId") for part in parts if part.get("type") == "picture"] == [HEIGHT_CHART, BUILDING_MAP], parts
    # The tries kept nothing: no run started, the Minimum height is the
    # example's, the step's saved output is the one the asker's run made, the
    # Data Catalog holds what it held, and her tab still draws the 37 buildings.
    now = _runs(ctx.backend, token, project_id)
    assert len(now) == runs, f"the tries started {len(now) - runs} runs: {now[:3]}"
    step = _node_of(_saved(ctx, token, project_id), TALL_BUILDINGS)
    widget = next(w for w in step["metadata"]["widgets"] if w["name"] == MIN_HEIGHT)
    assert effective_value(widget) == minimum, widget
    assert _saved_output(ctx, token, project_id, TALL_BUILDINGS) == output, "a try replaced the step's saved output"
    assert _catalog_ids(ctx.backend, token, project_id) == catalog, "a try added to the Data Catalog"
    _tiles_show(page, _buildings_at_least(minimum))
    # Seven calls, the answer and the title.
    _calls_made(ctx, project_id, 9, "Asked whether the chart and the map show where the tallest stand")

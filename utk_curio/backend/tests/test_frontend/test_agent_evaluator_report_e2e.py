"""Playwright E2E: the Evaluator runs a check that fails and reports it on a card in its chat.

Ana owns a dataflow whose loader, Rides, counts rides by hour, one hour's
count below zero, and feeds a Vega-Lite chart, "Rides by hour". She asks the
Evaluator, attached to the canvas, whether the chart is right. On Curio's
scripted model it looks at the chart, her tab drawing its picture, checks
that every row of Rides holds rides of at least 0, which fails for one row,
and ends its reply with its report.

1. Her chat shows the reply's words and, under them, the report's card: the
   verdict; the finding, with its evidence and the chart's picture beside
   it; and the checks on Rides, the failed one with the row it fails. The
   picture takes no card of its own, and the block the reply ended with
   shows nowhere.
2. The card looks as board 6 draws it (its frame).
3. Run the checks again, under the reply, sends that message in the same
   chat, and the model reads the report again: the Evaluator checks Rides
   again, its new report shows the failing row again, and the chip is now
   under the newest reply alone.

The model is Curio's scripted one, on Ana's settings, which calls tools
natively and takes pictures.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_agent_view_pictures_e2e import IMAGE_JS, PictureRequests, _node, dataflow, look
from .utils import (
    api_json,
    assert_vega_canvas_rendered,
    captured_agent_prompts,
    node_locator,
    read_node_error_text,
    run_all_and_wait,
    save_workflow_test_screenshot,
    script_agent_replies,
    stub_db_login,
    use_scripted_llm,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER_NAME = "Ana"
AGENT = "agent.curio.generated-content-evaluator@1"
AGENT_NAME = "Evaluator"
PROJECT = "The Evaluator reports"
FRAMES = "agent-evaluator-report"
LOADER, CHART = "evaluator-rides", "evaluator-chart"
LOADER_TITLE, TITLE = "Rides", "Rides by hour"
#: Rides by hour, the count at 9 below zero.
LOADER_CODE = (
    "import pandas as pd\n"
    "\n"
    'return pd.DataFrame({"hour": [6, 7, 8, 9, 10], "rides": [3, 9, 14, -2, 5]})\n'
)
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": "bar",
    "encoding": {"x": {"field": "hour", "type": "ordinal"}, "y": {"field": "rides", "type": "quantitative"}},
}, indent=2)

ASKED = "Is the chart of rides by hour right?"
#: The check the model asks of Rides, and its words on the card.
CHECK = {"check": "range", "column": "rides", "min": 0}
CHECKED = "rides at least 0"
VERDICT = "Not right: 1 problem"
FINDING = "The chart draws a count of rides below zero at 9."
EVIDENCE = "`rides` holds -2 at hour 9, and the picture shows its bar below the axis."
WORDS = "No. The count of rides at 9 is below zero. This is advice: I changed nothing and kept nothing."
REPLY = WORDS + "\n\n```curio.v1\n" + json.dumps({"report": {
    "verdict": VERDICT,
    "findings": [{"kind": "problem", "title": FINDING, "evidence": EVIDENCE, "picture": CHART}],
}}) + "\n```"
AGAIN = "Run the checks again"
AGAIN_WORDS = "Rides still holds a count below zero at 9."
#: What a later turn reads of the report (messages.md, report.said).
REPORT_READ = "This turn ended with this report"
#: The sign between a failed check's words and its rows.
DOT = "\N{MIDDLE DOT}"


def check(node_id: str) -> dict:
    """The model's native call of node.check on *node_id*, with :data:`CHECK`."""
    return {"text": "", "toolCalls": [{"name": "node.check", "arguments": {"nodeId": node_id, "checks": [CHECK]}}]}


def _spec() -> dict:
    return dataflow(PROJECT, [
        _node(LOADER, "curio.builtin/data-loading", 0, LOADER_CODE, title=LOADER_TITLE),
        _node(CHART, "curio.builtin/vis-vega", 645, CHART_SPEC, title=TITLE),
    ], LOADER, CHART)


class Evaluation:
    """Ana's dataflow, the Evaluator on its canvas, and her browser."""

    def __init__(self, base: str, backend: str, browser):
        self.base, self.backend, self.browser = base, backend, browser
        self.contexts = []
        self.username = f"evaluator_owner_{uuid.uuid4().hex[:8]}"
        self.token = None
        self.project_id = None
        self.attachment_id = None
        self.nodes = [LOADER, CHART]

    def owner(self, spec: dict | None = None):
        """Ana's browser on her dataflow, *spec* (Rides and the chart unless
        named)."""
        context = self.browser.new_context(viewport={"width": 1280, "height": 768}, reduced_motion="reduce")
        self.contexts.append(context)
        page = context.new_page()
        spec = spec or _spec()
        self.nodes = [node["id"] for node in spec["dataflow"]["nodes"]]
        login = stub_db_login(page, frontend_url=self.base, backend_url=self.backend, username=self.username,
                              name=OWNER_NAME, project_name=spec["name"], project_spec=spec)
        self.token, self.project_id = login["token"], login["project"]["id"]
        return page

    def attach(self) -> None:
        """The Evaluator on the canvas, answering on Ana's scripted model."""
        use_scripted_llm(self.backend, self.token)
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", self.token, method="POST", payload={"coord": AGENT})
        self.attachment_id = api_json(f"{base}/attachments", self.token, method="POST",
                                      payload={"coord": AGENT, "target": {"kind": "canvas"}})["attachmentId"]

    def open(self, page) -> None:
        """Open the dataflow, and wait until its room names this tab its
        owner and the canvas is bound to the dataflow's doc."""
        page.goto(f"{self.base}/dataflow/{self.project_id}", timeout=120000)
        for node_id in self.nodes:
            node_locator(page, node_id).wait_for(timeout=45000)
        try:
            page.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)
            page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
        except Exception as exc:  # noqa: BLE001 - said in the test's words
            raise AssertionError("the dataflow's room never named this tab its owner, with its doc bound") from exc

    def script(self, *replies) -> None:
        script_agent_replies(self.backend, *replies, dataflow=self.project_id, native_tools=True, pictures=True)

    def session(self) -> dict:
        """The chat as the server keeps it."""
        return api_json(f"{self.backend}/api/agents/projects/{self.project_id}"
                        f"/attachments/{self.attachment_id}/session", self.token)

    def close(self) -> None:
        for context in self.contexts:
            try:
                context.close()
            except Exception:  # noqa: BLE001 - a context the test closed already
                pass


@pytest.fixture()
def evaluation(app_frontend: "FrontendPage", current_server: str, browser):
    opened = Evaluation(app_frontend.base_url, current_server, browser)
    try:
        yield opened
    finally:
        opened.close()


def open_chat(page):
    """The Evaluator's chat, opened from its avatar in the canvas's dock."""
    panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {AGENT_NAME}"))
    if panel.count() and panel.first.is_visible():
        return panel.first
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {AGENT_NAME}")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    expect(panel).to_be_visible(timeout=20000)
    return panel


def send(panel, message: str) -> None:
    panel.get_by_role("textbox", name=re.compile(r"^Message ")).fill(message)
    panel.get_by_role("button", name="Send", exact=True).click()


# The rows a failed check's table shows, each by its column's heading. The
# table sits in a cell of the card's table of checks, whose tbody is then an
# ancestor of its own heading row too, so a selector such as "tbody tr" would
# read that row as a row of data: its own heading and bodies are read.
_FAILING_ROWS_JS = """(table) => {
    const head = table.tHead ? [...table.tHead.rows[0].cells].map((th) => th.textContent) : [];
    return {head, rows: [...table.tBodies].flatMap((body) => [...body.rows]).map((tr) =>
        Object.fromEntries([...tr.cells].map((td, i) => [head[i], td.textContent])))};
}"""


def failing_rows(checks) -> dict:
    """The table of rows under the failed check in *checks*, the card's
    checks on one node: its headings and its rows."""
    table = checks.locator("[data-curio-failing-rows]")
    expect(table).to_be_visible(timeout=10000)
    return table.evaluate(_FAILING_ROWS_JS)


def the_failed_check(report) -> dict:
    """The card's checks on Rides hold one check, failed with its row:
    rides first, then the table's other columns."""
    checks = report.locator(f'[data-curio-report-checks="{LOADER}"]')
    expect(checks).to_contain_text(f"Checks on {LOADER_TITLE}")
    failed = checks.locator('[data-curio-check="failed"]')
    expect(failed).to_have_count(1)
    expect(failed).to_contain_text(CHECKED)
    expect(failed).to_contain_text(f"Failed {DOT} 1 row")
    expect(checks.locator('[data-curio-check="passed"]')).to_have_count(0)
    shown = failing_rows(checks)
    assert shown["head"][:1] == ["rides"] and "hour" in shown["head"], (
        f"the failing row's table reads {shown['head']}, not rides first and then hour"
    )
    assert [{column: row.get(column) for column in ("rides", "hour")} for row in shown["rows"]] == [
        {"rides": "-2", "hour": "9"}], f"the failed check shows the rows {shown['rows']}"
    return shown


def test_the_evaluator_reports_a_failed_check_beside_the_charts_picture(evaluation):
    page = evaluation.owner()
    evaluation.attach()
    pictures = PictureRequests(page)

    # Ana's tab draws the chart.
    evaluation.open(page)
    run_all_and_wait(page, timeout_ms=180000)
    status = wait_for_node_settled(page, CHART, node_type="vis-vega", timeout_ms=120000)
    detail = read_node_error_text(node_locator(page, CHART)) if status == "error" else ""
    assert status == "done", f"the chart did not draw in Ana's tab: {detail}"
    assert_vega_canvas_rendered(page, CHART)

    # Ana asks; the model looks at the chart, checks Rides and reports.
    evaluation.script(look(CHART), check(LOADER), REPLY)
    panel = open_chat(page)
    send(panel, ASKED)
    expect(panel.get_by_text(WORDS)).to_be_visible(timeout=90000)
    assert len(pictures.answers()) == 1, (
        f"Ana's tab answered {len(pictures.answers())} times for the chart's picture: {pictures.seen}; "
        f"it said {pictures.said}"
    )

    # 1. The report's card under the reply: the verdict, the finding with
    # the chart's picture beside it, and the failed check with its row.
    report = panel.locator("[data-curio-report]")
    expect(report).to_have_count(1, timeout=30000)
    expect(report).to_contain_text(VERDICT)
    finding = report.locator('[data-curio-finding="problem"]')
    expect(finding).to_have_count(1)
    expect(finding).to_contain_text(FINDING)
    expect(finding.locator("code")).to_have_text("rides")
    thumb = finding.get_by_role("img", name=f"Picture of {TITLE} as your tab showed it")
    expect(thumb).to_be_visible(timeout=30000)
    drawn = thumb.evaluate(IMAGE_JS)
    assert drawn["type"] == "image/png" and drawn["width"] > 0 and drawn["height"] > 0, (
        f"the finding shows a {drawn['width']} x {drawn['height']} {drawn['type']}, not the chart's picture"
    )
    the_failed_check(report)
    # The picture takes no card of its own, and the reply's block shows nowhere.
    expect(panel.locator("[data-curio-picture]")).to_have_count(1)
    expect(panel.get_by_text(f"Looked at {TITLE}")).to_have_count(0)
    expect(panel.get_by_text("curio.v1")).to_have_count(0)
    expect(panel.get_by_text('"verdict"')).to_have_count(0)

    # 2. The card as board 6 draws it.
    save_workflow_test_screenshot(page, FRAMES, test_name="report-card", clip_selector="[data-curio-report]",
                                  fit_reactflow=False)

    # 3. Run the checks again sends that message in this chat; the model reads
    # the report again, checks Rides again, and its new report shows the row.
    again = panel.get_by_role("button", name=AGAIN, exact=True)
    expect(again).to_have_count(1)
    evaluation.script(check(LOADER), AGAIN_WORDS)
    again.click()
    expect(panel.get_by_text(AGAIN_WORDS)).to_be_visible(timeout=90000)
    expect(report).to_have_count(2, timeout=30000)
    the_failed_check(report.nth(1))
    expect(again).to_have_count(1)
    newest, chip = report.nth(1).bounding_box(), again.bounding_box()
    assert newest and chip and chip["y"] > newest["y"], (
        f"Run the checks again is at {chip}, not under the newest report at {newest}"
    )

    session = evaluation.session()
    asked = [turn.get("text") for turn in session["turns"] if turn.get("role") == "user"]
    assert asked == [ASKED, AGAIN], f"the chat holds the messages {asked}"
    reports = [part for turn in session["turns"] for part in turn.get("content") or []
               if part.get("type") == "report"]
    assert len(reports) == 2, f"the chat keeps {len(reports)} reports"
    first = reports[0]
    assert first["askedBy"]["name"] == OWNER_NAME, first
    assert [node["nodeId"] for node in first["checks"]] == [LOADER], first
    (checked,) = first["checks"][0]["checks"]
    assert checked["check"] == CHECKED and checked["failing"] == 1 and "rowsLeftOut" not in checked, checked
    assert first["findings"][0]["picture"]["nodeId"] == CHART, first["findings"]
    read = [str(message.get("content")) for messages in captured_agent_prompts(
        evaluation.backend, dataflow=evaluation.project_id) for message in messages
        if isinstance(message, dict) and message.get("role") == "assistant"]
    assert any(REPORT_READ in text for text in read), "the turn that ran the checks again never read the report"


# The values tried: Rides, by its own slider, tried at two values with the
# check of CHECK, and the model's notes on both tries in a column of their own.
TRIED, TRIED_TITLE = "evaluator-tried-rides", "Rides by hour"
MINIMUM = {"name": "minimum_rides", "type": "slider", "label": "Minimum rides per hour", "default": 0,
           "options": {"min": 0, "max": 20, "step": 1}}
TRIED_CODE = (
    "import pandas as pd\n"
    "\n"
    'rides = pd.DataFrame({"hour": [6, 7, 8, 9, 10], "rides": [3, 9, 14, -2, 5]})\n'
    'return rides[rides["rides"] >= [!! minimum_rides !!]]\n'
)
ASKED_TRIES = "Does Rides keep its counts at zero or above at both ends of its slider?"
NOTES_TITLE = "Chart and map at both ends of the slider"
NOTES = {
    "1": "Every hour but nine keeps its rides, so the chart would draw four bars, all of them above the axis.",
    "2": "At twenty no hour keeps its rides, so the chart would draw no bar at all and say nothing of why.",
}
TRIED_WORDS = "Yes. At both ends the counts stay at zero or above. This is advice: I changed nothing and kept nothing."
TRIED_REPLY = TRIED_WORDS + "\n\n```curio.v1\n" + json.dumps({"report": {
    "verdict": "Right", "findings": [], "tried": {"title": NOTES_TITLE, "notes": NOTES},
}}) + "\n```"


def a_try(value: int) -> dict:
    """The model's native call of dataflow.try on Rides at *value*, with :data:`CHECK`."""
    return {"text": "", "toolCalls": [{"name": "dataflow.try", "arguments": {
        "nodeIds": [TRIED], "values": {TRIED: {MINIMUM["name"]: value}}, "checks": {TRIED: [CHECK]}}}]}


def _tried_spec() -> dict:
    node = _node(TRIED, "curio.builtin/python-computation", 0, TRIED_CODE, title=TRIED_TITLE,
                 metadata={"keywords": [], "widgets": [MINIMUM]})
    return {"name": PROJECT, "dataflow": {
        "name": PROJECT, "task": "", "timestamp": 1789193389280, "provenance_id": PROJECT,
        "nodes": [node], "edges": [],
    }}


# Each word of a table's cells that the page breaks across lines: a word
# whose letters lie on more than one line.
_BROKEN_WORDS_JS = """(table) => {
    const broken = [];
    for (const cell of table.querySelectorAll('th, td')) {
        const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
        for (let text = walker.nextNode(); text; text = walker.nextNode()) {
            for (const word of text.data.matchAll(/\\S+/g)) {
                const range = document.createRange();
                range.setStart(text, word.index);
                range.setEnd(text, word.index + word[0].length);
                const lines = new Set([...range.getClientRects()].filter((rect) => rect.width > 0)
                    .map((rect) => Math.round(rect.top)));
                if (lines.size > 1) broken.push(word[0]);
            }
        }
    }
    return broken;
}"""


def test_the_values_tried_break_their_lines_only_between_words(evaluation):
    """The Evaluator's dev check: with the tries' notes beside them, the
    Values tried table broke words in two ("Minim um height", "Che cks",
    "All pas sed"). Ana asks about Rides at both ends of its slider; the
    model tries both, with a check, and notes each try: every word of the
    table's headings and cells stays on one line."""
    page = evaluation.owner(_tried_spec())
    evaluation.attach()
    evaluation.open(page)

    evaluation.script(a_try(0), a_try(20), TRIED_REPLY)
    panel = open_chat(page)
    send(panel, ASKED_TRIES)
    expect(panel.get_by_text(TRIED_WORDS)).to_be_visible(timeout=90000)

    tries = panel.locator("[data-curio-report-tries] table")
    expect(tries).to_be_visible(timeout=30000)
    expect(tries.locator("th")).to_have_text(["Minimum rides per hour", TRIED_TITLE, "Checks", NOTES_TITLE])
    expect(tries.locator("tbody tr")).to_have_count(2)
    expect(tries).to_contain_text(NOTES["2"])
    broken = tries.evaluate(_BROKEN_WORDS_JS)
    assert broken == [], f"the Values tried table breaks these words across lines: {broken}"


# A Values tried table wider than the chat: three nodes, each tried at once,
# a date and time and a slider with no label of its own, whose name heads its
# column, and the notes on both tries.
NEIGHBORHOODS, ACCESSIBILITY, TEMPERATURES = "evaluator-neighborhoods", "evaluator-accessibility", "evaluator-temperatures"
WIDE_TITLES = {NEIGHBORHOODS: "Neighborhoods", ACCESSIBILITY: "Accessibility", TEMPERATURES: "Temperatures"}
START = {"name": "start_time", "type": "datetime", "label": "Start", "default": "2024-01-01T00:00:00"}
THRESHOLD = {"name": "minimum_rides_per_hour_threshold", "type": "slider", "default": 0,
             "options": {"min": 0, "max": 20, "step": 1}}
WIDE_CODE = {
    NEIGHBORHOODS: (
        "import pandas as pd\n"
        "\n"
        "start = [!! start_time !!]\n"
        'return pd.DataFrame({"neighborhood": ["Astoria", "Flushing"], "start": [start, start]})\n'
    ),
    ACCESSIBILITY: (
        "import pandas as pd\n"
        "\n"
        'rides = pd.DataFrame({"hour": [6, 7, 8], "rides": [3, 9, 14]})\n'
        'return rides[rides["rides"] >= [!! minimum_rides_per_hour_threshold !!]]\n'
    ),
    TEMPERATURES: (
        "import pandas as pd\n"
        "\n"
        'return pd.DataFrame({"hour": [6, 7, 8], "celsius": [18.5, 21.0, 24.5]})\n'
    ),
}
ASKED_WIDE = "Do the three nodes keep their rows from June and from December?"
WIDE_NOTES_TITLE = "What each try keeps"
WIDE_NOTES = {
    "1": "From June every neighborhood keeps its start, and the hours with at least five rides keep their rows.",
    "2": "From December the same neighborhoods start later, and only the hours with at least ten rides stay.",
}
WIDE_WORDS = "Yes. Both tries keep rows in all three nodes. This is advice: I changed nothing and kept nothing."
WIDE_REPLY = WIDE_WORDS + "\n\n```curio.v1\n" + json.dumps({"report": {
    "verdict": "Right", "findings": [], "tried": {"title": WIDE_NOTES_TITLE, "notes": WIDE_NOTES},
}}) + "\n```"


def a_wide_try(start: str, minimum: int) -> dict:
    """The model's native call of dataflow.try on the three nodes, from
    *start* and at *minimum* rides, with :data:`CHECK` on Accessibility."""
    return {"text": "", "toolCalls": [{"name": "dataflow.try", "arguments": {
        "nodeIds": list(WIDE_TITLES),
        "values": {NEIGHBORHOODS: {START["name"]: start}, ACCESSIBILITY: {THRESHOLD["name"]: minimum}},
        "checks": {ACCESSIBILITY: [CHECK]}}}]}


def _wide_spec() -> dict:
    widgets = {NEIGHBORHOODS: [START], ACCESSIBILITY: [THRESHOLD], TEMPERATURES: []}
    nodes = [
        _node(node_id, "curio.builtin/python-computation", 645 * at, WIDE_CODE[node_id], title=title,
              metadata={"keywords": [], "widgets": widgets[node_id]})
        for at, (node_id, title) in enumerate(WIDE_TITLES.items())
    ]
    return {"name": PROJECT, "dataflow": {
        "name": PROJECT, "task": "", "timestamp": 1789193389280, "provenance_id": PROJECT,
        "nodes": nodes, "edges": [],
    }}


# Where the Values tried table lies: its box (the table's parent), the
# card's sides, and the chat's scrolling conversation, the closest box above
# the card that scrolls up and down.
_WIDE_TABLE_JS = """(table) => {
    const box = table.parentElement;
    const card = table.closest('[data-curio-report]');
    let chat = card.parentElement;
    while (chat && !['auto', 'scroll'].includes(getComputedStyle(chat).overflowY)) chat = chat.parentElement;
    const sides = (element) => {
        const rect = element.getBoundingClientRect();
        return {left: rect.left, right: rect.right};
    };
    return {
        box: {...sides(box), scrollWidth: box.scrollWidth, clientWidth: box.clientWidth},
        card: sides(card),
        chat: chat ? {scrollWidth: chat.scrollWidth, clientWidth: chat.clientWidth} : null,
    };
}"""


def test_a_values_tried_table_wider_than_the_chat_scrolls_in_its_own_box(evaluation):
    """The Evaluator's dev check: a Values tried table with several controls
    and long headings ran past the card's side, and the whole chat scrolled
    sideways. Ana asks about three nodes; the model tries them twice, from
    two dates and at two minimums of rides, with a check, and notes each
    try. The table, wider than the chat, scrolls sideways in its own box,
    which stays within the card; the chat does not scroll sideways, and no
    word of the table breaks across lines."""
    page = evaluation.owner(_wide_spec())
    evaluation.attach()
    evaluation.open(page)

    evaluation.script(a_wide_try("2024-06-01T00:00:00", 5), a_wide_try("2024-12-01T00:00:00", 10), WIDE_REPLY)
    panel = open_chat(page)
    send(panel, ASKED_WIDE)
    expect(panel.get_by_text(WIDE_WORDS)).to_be_visible(timeout=180000)

    tries = panel.locator("[data-curio-report-tries] table")
    expect(tries).to_be_visible(timeout=30000)
    expect(tries.locator("tbody tr")).to_have_count(2)
    headings = sorted(tries.locator("th").all_inner_texts())
    assert headings == sorted(["Start", THRESHOLD["name"], *WIDE_TITLES.values(), "Checks", WIDE_NOTES_TITLE]), (
        f"the Values tried table is headed {headings}"
    )
    expect(tries).to_contain_text(WIDE_NOTES["2"])
    shown = tries.evaluate(_WIDE_TABLE_JS)
    box, card, chat = shown["box"], shown["card"], shown["chat"]
    assert box["scrollWidth"] > box["clientWidth"], (
        f"the table is {box['scrollWidth']} px wide in a box of {box['clientWidth']} px: it fits, so this test "
        "would mean nothing"
    )
    assert card["left"] - 0.5 <= box["left"] and box["right"] <= card["right"] + 0.5, (
        f"the table's box runs from {box['left']} to {box['right']}, past the card's sides at "
        f"{card['left']} and {card['right']}"
    )
    assert chat is not None and chat["scrollWidth"] <= chat["clientWidth"], (
        f"the chat scrolls sideways: {chat}"
    )
    broken = tries.evaluate(_BROKEN_WORDS_JS)
    assert broken == [], f"the Values tried table breaks these words across lines: {broken}"

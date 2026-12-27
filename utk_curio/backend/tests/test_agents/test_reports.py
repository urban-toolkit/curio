"""The report an agent that checks ends its reply with: a card in its chat
with a verdict, each finding with its evidence, the checks it ran with the
rows they fail, and the values it tried.

The model's block holds its verdict, its findings and its notes on the
tries. What ran is the runtime's to add: each node's checks, the newest
answer of each, with the rows they fail only where everyone in the
dataflow may see them, and each try. A finding that names a node shows the
newest picture the turn saw of it. A block that writes what ran, or is no
report (a part of the wrong shape), is no block; a report past its bounds
is kept, each text cut at its bound with an ellipsis and the findings and
notes past their counts left out. A block that only mentions a report
rides no budget of the report's. A run that can check or try is told the
block's form, each bound as the parser holds it, and a later turn reads the
report as one line that holds no row.

A model may go on after its report, with more words or a call, or be stopped
or cut there. The turn keeps its last report all the same, and neither its
words nor its stream show the block.

A turn that ends with its report runs on ``test_view_picture_turns.py``'s
dataflow: alice's chart, an agent that sees pictures, bob invited to edit, on
Curio's scripted model.
"""

from __future__ import annotations

import json
import re
import uuid

import pytest

from utk_curio.backend.app.agents.application import in_the_room, tools
from utk_curio.backend.app.agents.application import reports as report_turns
from utk_curio.backend.app.agents.domain import content, reports
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.tests._support.agent_routes import READER, _write_reader
from utk_curio.backend.tests.test_agents import test_output_cap as cuts
from utk_curio.backend.tests.test_agents import test_rounds_that_change_nothing as scripted
from utk_curio.backend.tests.test_agents.test_rounds_that_change_nothing import headers  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_turn_jobs import _ask, _end, _session
from utk_curio.backend.tests.test_agents.test_view_picture_turns import (  # noqa: F401 - flow and tabs are fixtures
    BOB,
    CHART,
    TITLE,
    _answer,
    _look,
    _picture_parts,
    _run_calls,
    flow,
    tabs,
)

VERDICT = "Mostly right: 2 problems, 1 gap"
FINDINGS = [
    {"kind": "problem", "title": "Three buildings have a height of 0 m.",
     "evidence": "`height_m above 0` fails for 3 of 1,284 rows: building_id 2231, 2232 and 3107."},
    {"kind": "problem", "title": "At 500 m the chart is an empty frame that says nothing.",
     "evidence": "The picture shows axes, no bars, no words.", "picture": CHART},
    {"kind": "gap", "title": "Nothing says when the heights were measured."},
]
TRIED = {"title": "Chart and map", "notes": {"1": "Draw", "2": "Empty, no words"}}
REPORT = {"verdict": VERDICT, "findings": FINDINGS, "tried": TRIED}
#: What Ana's turn kept: a node with no output, then two checks of Loop
#: buildings, the first answer of one of them replaced by a newer, and one
#: check of Parcels, whose rows not everyone may see.
CHECKED = [
    {"nodeId": "chart", "status": "no-output", "title": "Building heights"},
    {"nodeId": "loop", "source": "last", "rows": 1284, "title": "Loop buildings", "rowsShown": True,
     "checks": [{"check": "height_m above 0", "passed": False, "failing": 3,
                 "failingRows": {"columns": ["building_id"], "rows": [{"building_id": 2231}]}},
                {"check": "Rows between 1 and 5,000", "passed": True, "count": 1284}]},
    {"nodeId": "parcels", "source": "last", "rows": 9, "title": "Parcels", "rowsShown": False,
     "checks": [{"check": "parcel_id values are unique", "passed": False, "failing": 2,
                 "failingRows": {"columns": ["parcel_id"], "rows": [{"parcel_id": 41}, {"parcel_id": 41}]}}]},
    {"nodeId": "loop", "source": "last", "rows": 1284, "title": "Loop buildings", "rowsShown": True,
     "checks": [{"check": "height_m above 0", "passed": False, "failing": 2,
                 "failingRows": {"columns": ["building_id"], "rows": [{"building_id": 3107}]}}]},
]
TRIES = [
    {"try": 1, "controls": [{"nodeId": "filter", "widget": "min_height", "label": "Minimum height", "value": 0,
                             "now": 150, "units": "m"}],
     "nodes": [{"nodeId": "loop", "title": "Loop buildings", "status": "ran", "rows": 1284, "checks": 1, "failed": 1}]},
    {"try": 2, "controls": [{"nodeId": "filter", "widget": "min_height", "label": "Minimum height", "value": 500,
                             "now": 150, "units": "m"}],
     "nodes": [{"nodeId": "loop", "title": "Loop buildings", "status": "ran", "rows": 0, "checks": 1, "failed": 0}]},
]
ANA = {"account": "7", "name": "Ana"}


def _kept() -> dict:
    return {"room_asker": in_the_room.Asker(dict(ANA)), "nodeChecks": json.loads(json.dumps(CHECKED)),
            "dataflowTries": json.loads(json.dumps(TRIES))}


def _picture(picture_id: str, width: int) -> dict:
    return {"type": "picture", "pictureId": picture_id, "nodeId": CHART, "title": TITLE, "width": width,
            "height": 110, "askedBy": dict(ANA)}


# ---------------------------------------------------------------------------
# The model's block
# ---------------------------------------------------------------------------

def test_a_report_block_is_its_verdict_findings_and_notes_on_the_tries():
    prompts = {"primary": "Run the checks again", "alternatives": []}
    padded = {**REPORT, "verdict": f"  {VERDICT} ", "mood": "kept out"}

    parts = content.parse_parts(json.dumps({"report": padded, "suggestedPrompts": prompts}))

    assert parts == [{"type": "report", "verdict": VERDICT, "findings": FINDINGS, "tried": TRIED},
                     {"type": "suggestedPrompts", **prompts}]


@pytest.mark.parametrize("report", [
    {**REPORT, "checks": [{"nodeId": "loop", "checks": [{"check": "height_m above 0", "passed": True}]}]},
    {**REPORT, "tries": [{"try": 1}]},
    {**REPORT, "askedBy": dict(ANA)},
    {key: value for key, value in REPORT.items() if key != "verdict"},
    {**REPORT, "findings": [{"kind": "note", "title": "A note."}]},
    {**REPORT, "findings": [{"kind": "gap", "title": " "}]},
    {**REPORT, "findings": [{"kind": "gap", "title": "A gap.", "picture": 7}]},
    {**REPORT, "tried": {"notes": {"first": "Draw"}}},
    {**REPORT, "tried": {"notes": {"²": "Draw"}}},
    {**REPORT, "tried": {"notes": ["Draw"]}},
    {**REPORT, "tried": "Chart and map"},
], ids=["checks", "tries", "asked-by", "no-verdict", "not-a-kind", "blank-title", "picture-not-a-node",
        "note-not-a-try", "superscript-try", "notes-of-no-try", "tried-not-a-form"])
def test_a_report_that_writes_what_ran_or_is_no_report_is_no_block(report):
    # A report past its bounds is kept, cut at them:
    # test_a_report_past_its_bounds_is_kept_with_each_text_cut_at_its_bound.
    assert content.parse_parts(json.dumps({"report": report})) is None


@pytest.mark.parametrize("tried", [{"title": "Not tried", "notes": {}}, {"notes": {}}, {}],
                         ids=["a-title-alone", "no-notes", "nothing"])
def test_a_report_with_no_note_on_its_tries_is_kept_without_them(tried):
    """A model that tried nothing writes the part so, though the form says to
    leave it out: in the visual evaluation of 12-26 three reports were
    refused whole for it."""
    parts = content.parse_parts(json.dumps({"report": {**REPORT, "tried": tried}}))

    assert parts == [{"type": "report", "verdict": VERDICT, "findings": FINDINGS}]


def test_of_two_reports_of_one_reply_the_last_is_its_card():
    """A model that writes its report again replaces the first."""
    first, last = ({"report": {"verdict": verdict, "findings": []}} for verdict in ("Right", "Not right"))
    blocks = [f"```curio.v1\n{json.dumps(report)}\n```" for report in (first, last)]

    _words, parts = content.extract_content(f"It works.\n\n{blocks[0]}\n\nIt does not.\n\n{blocks[1]}")
    [report] = report_turns.completed(parts, [], {"room_asker": in_the_room.Asker(dict(ANA))})

    assert report["verdict"] == "Not right"


#: The tries' title and two notes of the Evaluator's dev check (item 3), past
#: the bounds the parser holds them to.
LONG_TRIED = {
    "title": "Minimum height at its two ends (height checks on tall-buildings)",
    "notes": {
        "1": "At 0 m all 123 buildings stay, every height present and above zero, but 91 of them are under 105 m, "
             "so that one check fails.",
        "2": "At 230 m only 4 buildings stay, from 234 m down to 230 m, and every one of the checks passes, the "
             "105 m check among them.",
    },
}
ELLIPSIS = "\N{HORIZONTAL ELLIPSIS}"


def _cut_at(kept: str, written: str, bound: int) -> bool:
    """Whether *kept* is *written* cut at *bound*: at most that long, ending
    in an ellipsis, and the start of what was written."""
    return len(kept) <= bound and kept.endswith(ELLIPSIS) and written.startswith(kept[:-1])


def test_a_report_past_its_bounds_is_kept_with_each_text_cut_at_its_bound():
    """The Evaluator's dev check (item 3): a block whose tries' title ran to
    64 characters and two of whose notes ran past 120 was refused whole, and
    its reply showed it as written. Each text past its bound is cut at it,
    ending in an ellipsis, and the report is kept: so are a verdict and an
    evidence past theirs, the first findings and notes of a block that gives
    more than a report holds, and a finding whose picture names no node, with
    no picture."""
    words = "the chart draws each building it is given "
    verdict = (words * 6).strip()
    evidence = (words * 30).strip()
    notes = {**LONG_TRIED["notes"], **{str(number): "Draw" for number in range(3, reports.MAX_NOTES + 2)}}
    findings = [{"kind": "problem", "title": "A problem.", "evidence": evidence},
                {"kind": "gap", "title": "A gap.", "picture": "n" * (reports.NODE_ID_CHARS + 1)},
                *[{"kind": "gap", "title": f"Gap {number}."} for number in range(3, reports.MAX_FINDINGS + 3)]]
    written = {"verdict": verdict, "findings": findings, "tried": {**LONG_TRIED, "notes": notes}}

    parts = content.parse_parts(json.dumps({"report": written}))

    assert parts is not None and [part["type"] for part in parts] == ["report"], parts
    [part] = parts
    assert _cut_at(part["verdict"], verdict, reports.VERDICT_CHARS), part["verdict"]
    assert len(part["findings"]) == reports.MAX_FINDINGS
    assert _cut_at(part["findings"][0]["evidence"], evidence, reports.EVIDENCE_CHARS), part["findings"][0]
    assert part["findings"][1] == {"kind": "gap", "title": "A gap."}
    assert part["findings"][2:] == findings[2:reports.MAX_FINDINGS]
    tried = part["tried"]
    assert _cut_at(tried["title"], LONG_TRIED["title"], reports.NOTES_TITLE_CHARS), tried["title"]
    assert list(tried["notes"]) == [str(number) for number in range(1, reports.MAX_NOTES + 1)]
    for number in ("1", "2"):
        assert _cut_at(tried["notes"][number], notes[number], reports.NOTE_CHARS), tried["notes"][number]
    assert tried["notes"]["3"] == "Draw"


def test_a_report_has_a_budget_of_its_own_and_lends_it_to_nothing_else():
    longest = {**REPORT, "findings": [{"kind": "problem", "title": "t" * reports.TITLE_CHARS,
                                        "evidence": "e" * reports.EVIDENCE_CHARS,
                                        "picture": "n" * reports.NODE_ID_CHARS}] * reports.MAX_FINDINGS}
    body = json.dumps({"report": longest})
    padded = json.dumps({"report": {**REPORT, "padding": "x" * reports.TAIL_MAX_BYTES}})
    # A block that names a report deeper down keeps the classic cap.
    nested = json.dumps({"suggestedPrompts": {"primary": "Check it", "alternatives": []},
                         "more": {"report": "x" * content.TAIL_MAX_BYTES}})

    assert content.TAIL_MAX_BYTES < len(body.encode("utf-8")) <= reports.TAIL_MAX_BYTES
    assert [part["type"] for part in content.parse_parts(body)] == ["report"]
    assert content.parse_parts(padded) is None
    assert content.parse_parts(nested) is None


def test_a_run_that_checks_or_tries_is_told_the_reports_form():
    section = content._protocol("report")

    for granted in (["node.read", "node.check"], ["node.read", "dataflow.try"]):
        grants = tools.grant_descriptions(granted)
        for native in (False, True):
            assert content.tail_instruction(grants, native_tools=native).endswith("\n\n" + section)
    assert section not in content.tail_instruction(tools.grant_descriptions(["node.read", "view.picture"]))
    assert "{{" not in section
    assert f"at most {reports.MAX_FINDINGS} findings" in section
    assert f"at most {reports.TITLE_CHARS} characters" in section


def test_the_form_names_each_texts_bound_as_the_parser_holds_it():
    """The form a run is told names the bound of each text its block holds,
    the one the parser holds that text to: the dev check's blocks titled
    their notes within the 200 characters the form gave "each title", past
    the 60 the parser held the notes' title to (items 3 and 4)."""
    section = content._protocol("report")
    [bounds] = [line for line in section.splitlines() if "at most" in line and "characters" in line]
    held = {
        "the verdict": reports.VERDICT_CHARS,
        "a finding's title": reports.TITLE_CHARS,
        "its evidence": reports.EVIDENCE_CHARS,
        "the notes' title": reports.NOTES_TITLE_CHARS,
        "each note": reports.NOTE_CHARS,
    }
    named = {}
    for words in held:
        found = re.search(rf"{re.escape(words)}\D*(\d+)", bounds)
        named[words] = int(found.group(1)) if found else None
    assert named == held, bounds
    assert f"at most {reports.MAX_FINDINGS} findings" in bounds


# ---------------------------------------------------------------------------
# What the turn ran
# ---------------------------------------------------------------------------

def test_the_report_holds_what_the_turn_checked_and_tried_beside_what_its_model_wrote():
    """Each node's checks once, the newest answer of each check in the order
    it first ran; the rows of Parcels, which not everyone may see, left out;
    each try with the model's note; the chart's finding with the newest
    picture the turn saw of it; and who asked."""
    written = content.parse_parts(json.dumps({"report": REPORT}))
    prompts = {"type": "suggestedPrompts", "primary": "Run the checks again", "alternatives": []}
    minted = [_picture("first", 150), {"type": "change", "changeId": "c-1"}, _picture("newest", 300)]

    parts = report_turns.completed([*written, prompts], minted, _kept())

    assert parts == [{
        "type": "report",
        "verdict": VERDICT,
        "findings": [FINDINGS[0],
                     {**FINDINGS[1], "picture": {"pictureId": "newest", "nodeId": CHART, "title": TITLE,
                                                  "width": 300, "height": 110}},
                     FINDINGS[2]],
        "checks": [
            {"nodeId": "chart", "title": "Building heights", "status": "no-output", "checks": []},
            {"nodeId": "loop", "title": "Loop buildings", "source": "last", "rows": 1284, "checks": [
                {"check": "height_m above 0", "passed": False, "failing": 2,
                 "failingRows": {"columns": ["building_id"], "rows": [{"building_id": 3107}]}},
                {"check": "Rows between 1 and 5,000", "passed": True, "count": 1284},
            ]},
            {"nodeId": "parcels", "title": "Parcels", "source": "last", "rows": 9, "checks": [
                {"check": "parcel_id values are unique", "passed": False, "failing": 2, "rowsLeftOut": True},
            ]},
        ],
        "tries": [{**TRIES[0], "note": "Draw"}, {**TRIES[1], "note": "Empty, no words"}],
        "notesTitle": "Chart and map",
        "askedBy": ANA,
    }, prompts]


def test_a_finding_whose_node_the_turn_saw_no_picture_of_shows_none():
    written = content.parse_parts(json.dumps({"report": {"verdict": VERDICT, "findings": [FINDINGS[1]]}}))

    [report] = report_turns.completed(written, [], {"room_asker": in_the_room.Asker(dict(ANA))})

    assert report["findings"] == [{key: value for key, value in FINDINGS[1].items() if key != "picture"}]
    assert (report["checks"], report["tries"]) == ([], [])


def test_a_finding_shows_an_image_the_node_made_with_the_row_and_the_time_its_card_names():
    """A picture node.output.picture drew of a frame the node's output names
    keeps the tool, the row and the time, as the picture's own card names
    them; the chart's picture stays the chart's."""
    finding = {"kind": "problem", "title": "Row 4 counts 3 cars where its frame shows 5.",
               "evidence": "Row 4 at 2.5 s: `cars` is 3.", "picture": "frames"}
    written = content.parse_parts(json.dumps({"report": {"verdict": VERDICT, "findings": [finding]}}))
    frame = {"type": "picture", "pictureId": "frame-4", "nodeId": "frames", "tool": "node.output.picture",
             "row": 4, "at": 2.5, "title": "Frames", "width": 640, "height": 360, "askedBy": dict(ANA)}

    [report] = report_turns.completed(written, [frame, _picture("chart", 300)],
                                      {"room_asker": in_the_room.Asker(dict(ANA))})

    assert report["findings"] == [{**finding, "picture": {
        "pictureId": "frame-4", "nodeId": "frames", "tool": "node.output.picture", "row": 4, "at": 2.5,
        "title": "Frames", "width": 640, "height": 360,
    }}]


def test_a_turn_that_ran_checks_or_tries_gets_its_report_with_no_block_and_one_that_did_neither_none():
    prompts = [{"type": "suggestedPrompts", "primary": "Try 0 m", "alternatives": []}]
    tried = {"room_asker": in_the_room.Asker(dict(ANA)), "dataflowTries": json.loads(json.dumps(TRIES))}

    assert report_turns.completed(prompts, [], {"room_asker": in_the_room.Asker(dict(ANA))}) == prompts
    [report, *rest] = report_turns.completed(prompts, [], tried)
    assert report == {"type": "report", "findings": [], "checks": [], "tries": TRIES, "askedBy": ANA}
    assert rest == prompts


# ---------------------------------------------------------------------------
# What a later turn reads
# ---------------------------------------------------------------------------

def test_a_later_turn_reads_the_report_in_one_line_with_no_row():
    written = content.parse_parts(json.dumps({"report": REPORT}))
    [report] = report_turns.completed(written, [_picture("newest", 300)], _kept())
    turns = [{"role": "user", "text": "Does it answer the question?"},
             {"role": "agent", "text": "Mostly.", "content": [report]}]

    [_asked, answered] = sessions.context_messages(turns)

    line = reports.said(report)
    assert answered["content"] == f"Mostly.\n\n{line}"
    said = json.loads(line[line.index("{"):line.rindex("}") + 1])
    assert said["verdict"] == VERDICT
    assert said["findings"][1] == {**{key: FINDINGS[1][key] for key in ("kind", "title", "evidence")},
                                   "picture": CHART}
    assert said["checks"][1]["checks"][0] == {"check": "height_m above 0", "passed": False, "failing": 2}
    assert [one["controls"][0]["value"] for one in said["tries"]] == [0, 500]
    # The finding's evidence is the model's own words; the rows the checks
    # found are not in the line.
    for row in ('"building_id": 3107', '"parcel_id": 41', "failingRows", "rowsLeftOut"):
        assert row not in line, row


# ---------------------------------------------------------------------------
# A turn
# ---------------------------------------------------------------------------

def test_a_turn_ends_with_its_report_card_and_a_later_turn_reads_it(flow, tabs):
    """bob asks whether the chart answers its question. The turn looks at
    the chart, his tab answering, and the model ends its reply with its
    report, a finding naming the chart: the chat keeps the report, the
    finding showing the turn's picture of the chart, as asked by bob, and
    the reply's words without the block. bob's next turn's request holds
    the report's line."""
    bobs = tabs(BOB)
    reply = (f"Mostly. This is advice: I changed nothing and kept nothing.\n\n```curio.v1\n"
             f"{json.dumps({'report': {'verdict': VERDICT, 'findings': FINDINGS}})}\n```")
    testing_provider.push_replies(_look(), reply)
    ask_id = uuid.uuid4().hex
    assert _ask(flow, BOB, "Does the chart answer its question?", ask_id=ask_id).status_code == 202
    (asked,) = bobs.asked()
    assert _answer(flow, BOB, ask_id, asked["data"]["requestId"]).status_code == 200
    done = _end(flow, BOB, ask_id)
    assert done["event"] == "done", done

    turn = _session(flow, BOB)["turns"][-1]
    (picture,) = _picture_parts(turn)
    (report,) = [part for part in turn["content"] if part["type"] == reports.TYPE]
    assert turn["text"] == "Mostly. This is advice: I changed nothing and kept nothing."
    assert report == {
        "type": "report", "verdict": VERDICT,
        "findings": [FINDINGS[0], {**FINDINGS[1], "picture": {"pictureId": picture["pictureId"], "nodeId": CHART,
                                                              "title": TITLE, "width": 150, "height": 110}},
                     FINDINGS[2]],
        "checks": [], "tries": [], "askedBy": {"account": str(flow.bob.id), "name": "Bob"},
    }
    assert [part for part in done["data"]["content"] if part["type"] == reports.TYPE] == [report]

    testing_provider.push_replies("Run them again and it stays mostly right.")
    again = uuid.uuid4().hex
    assert _ask(flow, BOB, "Run the checks again", ask_id=again).status_code == 202
    assert _end(flow, BOB, again)["event"] == "done"
    replies = [message["content"] for message in _run_calls()[-1] if message.get("role") == "assistant"]
    assert any(one.endswith(reports.said(report)) for one in replies), replies


# ---------------------------------------------------------------------------
# A model that goes on after its report
# ---------------------------------------------------------------------------

PROMPTS = {"primary": "Run the checks again", "alternatives": []}


def _block(verdict: str) -> str:
    """A report of *verdict* as its model writes it, with a follow-up prompt."""
    return f"```curio.v1\n{json.dumps({'report': {'verdict': verdict, 'findings': []}, 'suggestedPrompts': PROMPTS})}\n```"


def _calls(text: str, tool: str = "dataflow.read") -> dict:
    """A reply that says *text* and calls *tool*."""
    return {"text": text, "toolCalls": [{"name": tool, "arguments": {}}]}


def _card(content_parts: list) -> tuple:
    """The verdict of each report among a turn's parts, and how many follow-up
    prompts are among them."""
    return ([part.get("verdict") for part in content_parts if part["type"] == "report"],
            sum(part["type"] == "suggestedPrompts" for part in content_parts))


@pytest.mark.parametrize("path", ["run", "run/stream"])
@pytest.mark.parametrize("replies, words, card", [
    pytest.param([f"It does not.\n\n{_block('Not right')}"], "It does not.", (["Not right"], 1), id="nothing"),
    pytest.param([f"It does not.\n\n{_block('Not right')}\n\nTo fix it, ask the Node Builder."],
                 "It does not.\n\n\n\nTo fix it, ask the Node Builder.", (["Not right"], 1), id="words"),
    pytest.param([_calls(f"It does not.\n\n{_block('Not right')}\n\nI look once more."), "It is as I said."],
                 "It does not.\n\n\n\nI look once more.\n\nIt is as I said.", (["Not right"], 0), id="words-and-a-call"),
    pytest.param([_calls(f"It does not.\n\n{_block('Not right')}"), "It is as I said."],
                 "It does not.\n\nIt is as I said.", (["Not right"], 0), id="a-call"),
    pytest.param([_calls(f"It does.\n\n{_block('Right')}\n\nI look once more."),
                  f"It does not: this replaces it.\n\n{_block('Not right')}\n\nAsk the Node Builder."],
                 "It does.\n\n\n\nI look once more.\n\nIt does not: this replaces it.\n\n\n\nAsk the Node Builder.",
                 (["Not right"], 1), id="another-report"),
    pytest.param([f"It does.\n\n{_block('Right')}\n\nNo:\n\n{_block('Not right')}\n\nAsk the Node Builder."],
                 "It does.\n\n\n\nNo:\n\n\n\nAsk the Node Builder.", (["Not right"], 1), id="another-report-in-the-same-reply"),
])
def test_a_report_is_its_turns_card_whatever_its_model_goes_on_with(
        client, headers, user_and_token, alice_project, path, replies, words, card):  # noqa: F811
    """In the visual evaluation of 12-26 and the run after it, 10 of the
    Evaluator's 104 turns went on after their report: the chat showed the
    block as code, and the card lacked the verdict and the findings."""
    _write_reader(user_and_token[0])
    att = scripted._attach(client, headers, alice_project, READER)
    testing_provider.push_replies(*replies, attachment=att)

    kind, ended, streamed = scripted._ask(client, headers, alice_project, att, path)

    assert kind == "done", ended
    assert "curio.v1" not in (streamed or "")
    turn = scripted._last_turn(client, headers, alice_project, att)
    assert (ended["reply"], _card(ended["content"])) == (words, card)
    assert (turn["text"], _card(turn["content"])) == (words, card)


@pytest.mark.parametrize("path", ["run", "run/stream"])
@pytest.mark.parametrize("tool, answer", [
    pytest.param("node.check", "It does not: 12 buildings have no height.", id="a-check"),
    pytest.param("dataflow.try", "It does not: at 500 m none is left.", id="a-try"),
    pytest.param("dashboard.try", "It does not: at 500 m the chart is empty.", id="a-dashboards-try"),
    pytest.param("dataflow.read", f"It does not.\n\n{_block('Not right')[:-4]}}}\n```", id="a-report-that-does-not-read"),
])
def test_an_older_verdict_never_stands_over_what_came_after_it(
        client, headers, user_and_token, alice_project, monkeypatch, path, tool, answer):  # noqa: F811
    """The model writes that it is right as it goes on to check, and then
    says that it is not, with no report, or with one of one bracket too many:
    the first verdict would stand above the check that fails it."""
    from utk_curio.backend.app.agents.application import tool_rounds

    def ran(user_key, project_id, loop_ctx, req, tool_calls, minted, **_how):
        tool_calls.append({"tool": req["tool"], "status": "ok", "durationMs": 0})
        return "ok", "12 rows fail"

    monkeypatch.setattr(tool_rounds, "_execute_tool_request", ran)
    _write_reader(user_and_token[0])
    att = scripted._attach(client, headers, alice_project, READER)
    testing_provider.push_replies(_calls(f"It does so far.\n\n{_block('Right')}", tool), answer, attachment=att)

    kind, ended, _streamed = scripted._ask(client, headers, alice_project, att, path)

    assert kind == "done", ended
    assert ended["reply"] == f"It does so far.\n\n{answer}"
    assert _card(ended["content"]) == ([], 0)


@pytest.mark.parametrize("path", cuts.PATHS)
def test_a_turn_cut_after_its_report_keeps_it(client, user_and_token, tmp_curio, alice_project, monkeypatch, path):
    cuts._CutAtItsLimit(monkeypatch, ["It does not.\n\n", _block("Not right"), "\n\nTo fix it, ask the No"], thinking=False)
    _, token = user_and_token
    att = cuts._attach(client, token, alice_project)

    ended = cuts._ended(client, token, alice_project, att, path)

    assert ended["reply"].startswith("It does not.\n\n\n\nTo fix it, ask the No\n\n") and "curio.v1" not in ended["reply"]
    assert ended["cutAtOutputLimit"] is True and _card(ended["content"]) == (["Not right"], 1)


def test_a_turn_ended_after_its_report_keeps_it(client, user_and_token, tmp_curio, alice_project, monkeypatch):
    """By its clock, as by Stop, while its model writes on."""
    from utk_curio.backend.app.agents.application.turns import policy
    from utk_curio.backend.app.agents.infrastructure import providers

    clock = {"now": 0.0}

    def writes_on(config, messages, **kwargs):
        yield from ("It does not.\n\n", _block("Not right"), "\n\nTo fix it, ")
        clock["now"] = float(policy.TURN_DEADLINE_S)
        yield "ask the Node Builder."

    monkeypatch.setattr(policy, "_turn_clock", lambda: clock["now"])
    monkeypatch.setattr(providers, "stream_chat_turn", writes_on)
    monkeypatch.setattr(providers, "run_chat_turn", lambda config, messages, **kwargs: "Title")
    _, token = user_and_token
    att = cuts._attach(client, token, alice_project)

    ended = cuts._ended(client, token, alice_project, att, "run/stream")

    assert ended["reply"].startswith("It does not.\n\n\n\nTo fix it, \n\n") and "Node Builder" not in ended["reply"]
    assert "curio.v1" not in ended["reply"] and _card(ended["content"]) == (["Not right"], 1)

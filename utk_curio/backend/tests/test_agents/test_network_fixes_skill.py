"""The skill on networks of lines, ``skills/network-fixes/SKILL.md``, gives each
kind of problem the fix of ``network.fix`` that mends it, the one call that
mends every place of some kinds, and how far it, a join and an agent's removals
go.

Each is held here to the fixes the sandbox's own read makes
(``_map_networks.answered``), which the tool writes, on the walks of the
skill's evaluations and by the ids a check of them answers. So is the golden
answer of the evaluation that fixes them. What a fix changes in any network is
``sandbox/tests/test_networks.py``'s.
"""
from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_agents import _map_networks

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL = "network-fixes"
FIXER = "Network Fixer"
#: The words of the tool's cards and labels, which the page's tests read too.
CASES_FILE = (REPO_ROOT / "utk_curio/frontend/urban-workflows/src/components/agents/content"
              / "networkChanges.cases.json")
#: The layer the evaluations' map draws, its table a chip of what reaches it.
LAYER = {"table": "[!! input_0:input_0 !!]", "oneTable": "input_0", "selects": "walk_id", "title": "Walks"}


def _section(heading: str) -> str:
    """What the skill says under *heading*, as agents read it."""
    from utk_curio.backend.app.agents.domain import agent_text

    [part] = [part for part in agent_text.skill_text(SKILL).split("\n### ") if part.startswith(f"{heading}\n")]
    return part


def _case(case_id: int):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    [evals] = [found for found in skill_evals.shipped_evals() if found.name == SKILL]
    [case] = [case for case in evals.cases if case.id == case_id]
    return evals, case


def _content(case, node_id: str) -> str:
    nodes = json.loads(case.context.dataflow.read_text(encoding="utf-8"))["dataflow"]["nodes"]
    [content] = [node["content"] for node in nodes if node["id"] == node_id]
    return content


def _walks(case):
    """The table the node Walks of *case*'s dataflow makes."""
    space: dict = {}
    exec("def made():\n" + textwrap.indent(_content(case, "walks"), "    "), space)
    return space["made"]()


def _answered(folder, walks, settings=None, **asked) -> tuple[int, dict]:
    """What the sandbox answers a check or a fix of *walks*, as a map draws
    them through a Map Editor whose code holds *settings*."""
    editor = {"settings": settings or {"key": "walk_id", "edits": []}, "circles": 1}
    return _map_networks.answered({"walks": walks}, {
        "file_path": "walks", "saved_paths": ["walks"], "input_slots": [0], "dataType": "geodataframe",
        "network": {"oneTable": [True], "editor": editor, "layers": [LAYER], **asked}}, str(folder))


def _checked(folder, walks, settings=None) -> dict:
    status, answer = _answered(folder, walks, settings, check={})
    assert status == 200, answer
    return answer


def _fixed(folder, walks, *fixes, **how) -> tuple[int, dict]:
    return _answered(folder, walks, fix={"by": FIXER, "fixes": list(fixes), **how})


def _lines(problems) -> list[str]:
    """The lines of *problems*, but for the one a part is nearest to."""
    lines: set = set()
    for problem in problems:
        lines |= {problem["line"], *problem.get("lines", [])}
        if problem["kind"] in ("end", "crossing", "duplicate"):
            lines.add(problem["to"])
    return sorted(lines)


def _ways(problem) -> list[dict]:
    """The fixes the skill gives *problem*, one of a check's as the agent reads
    it, by its own ids."""
    line, to = problem.get("line"), problem.get("to")
    return {
        "end": lambda: [{"fix": "snap", "line": line, "to": to}],
        "crossing": lambda: [{"fix": "split", "line": line, "to": to}],
        "touch": lambda: [{"fix": "snap", "to": to}],
        "duplicate": lambda: [{"fix": "remove", "line": line, "to": to}],
        "part": lambda: [{"fix": "join", "line": line, "to": to},
                         {"fix": "remove", "line": line, "shorterThan": problem["length"] + 1}],
    }[problem["kind"]]()


# ── what the skill says of the fixes ─────────────────────────────────────────

def test_the_fix_the_skill_gives_each_kind_takes_its_problem_away(tmp_path):
    """And no other problem comes of it. The kinds have one set of names, in
    one order, in the section that tells them and in the one that mends them."""
    from utk_curio.backend.app.agents.domain import networks

    kinds = re.findall(r"^\d\. ([^(:]+) \(`(\w+)`\): ", _section("The five kinds of problem"), re.M)
    mends = re.findall(r"^\d\. ([^:]+): (.+)$", _section("Mending with network.fix"), re.M)
    assert [name for name, _said in mends] == [name for name, _kind in kinds]
    said = {kind: words for (_name, kind), (_same, words) in zip(kinds, mends)}
    assert "`snap` with to alone, set to the check's to, the line the others end on" in said["touch"]
    assert "`remove` with line and shorterThan" in said["part"]

    walks = _walks(_case(4)[1])
    problems = [networks.listed(problem) for problem in _checked(tmp_path, walks)["problems"]]
    assert {problem["kind"] for problem in problems} == set(said)
    for problem in problems:
        kind, ways = problem["kind"], _ways(problem)
        assert re.findall(r"`(\w+)`", said[kind]) == [way["fix"] for way in ways], kind
        for way in ways:
            # The part is 20 metres from the rest, so its join takes the larger tolerance.
            how = {"tolerance": 5} if way["fix"] == "join" else {}
            status, answer = _fixed(tmp_path, walks, way, **how)
            assert status == 200, (way, answer)
            before, after = answer["before"]["counts"], answer["after"]["counts"]
            assert after == {**before, kind: before[kind] - 1}, way


def test_the_one_call_the_skill_asks_for_leaves_no_stub_and_no_fix_of_a_line_that_is_gone(tmp_path):
    """Here w05 goes a metre past w01 at a slant, which a check names twice, as
    an end near w01 and as a crossing with it. The snap mends both, and a split
    asked for first cuts off the piece past w01. A call by the two kinds, the
    other places of them left, snaps it."""
    from shapely.geometry import LineString

    said = _section("Mending with network.fix")
    assert ("Make one call with kinds, the keys of the kinds asked for: Curio mends every place of them itself, on the lines as "
            "each fix leaves them, and you write no ids.") in said

    walks = _walks(_case(4)[1])
    metres = walks.to_crs("EPSG:26916")
    slant = LineString([(447900, 4636600), (447920, 4636698), (447940, 4636701)])
    shapes = [slant if walk == "w05" else shape for walk, shape in zip(metres["walk_id"], metres.geometry)]
    past = metres.set_geometry(shapes, crs=metres.crs).to_crs(4326)
    both = [problem["kind"] for problem in _checked(tmp_path, past)["problems"]
            if {problem["line"], problem.get("to")} == {"w05", "w01"}]
    assert both == ["end", "crossing"]
    snap, split = ({"fix": fix, "line": "w05", "to": "w01"} for fix in ("snap", "split"))
    left = []
    for order in ((snap, split), (split, snap)):
        status, answer = _fixed(tmp_path, past, *order)
        assert status == 200, answer
        left.append((answer["after"]["lines"], answer["after"]["counts"]["duplicate"]))
    assert left == [(len(past), 1), (len(past) + 2, 2)]
    status, answer = _answered(tmp_path, past, fix={
        "by": FIXER, "kinds": ["end", "crossing"], "left": [["w11"], ["w10"], ["w05", "w06"]]})
    assert status == 200, answer
    assert (answer["after"]["lines"], answer["after"]["counts"]["duplicate"]) == left[0]
    assert (len(answer["fixes"]), answer["byKinds"]["mended"], answer["byKinds"]["left"]) == (1, 2, 3)

    gone = [{"fix": "remove", "line": "w07", "to": "w02"}, {"fix": "snap", "line": "w05", "to": "w07"}]
    status, answer = _fixed(tmp_path, walks, *gone)
    assert (status, [(one["n"], one["why"]) for one in answer["meta"]["fixes"]]) == (422, [(2, "gone")])


def test_the_skill_names_how_far_a_join_goes_and_the_most_a_call_fixes_and_an_agent_removes():
    """The most fixes a call names by ids is the tool's own to say. A user says
    to go on in a later message, which holds the places the change left and no
    answer of the call."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.sandbox.reads import networks
    from utk_curio.sandbox.util import network_fix

    said = _section("Mending with network.fix")
    assert "5 metres gives it 25, the longest there is." in said
    assert (5 * network_fix.JOIN_TIMES, network_fix.JOIN_MOST) == (25, 25)
    assert ("may take 3 lines, or more while they stay within a tenth of its length: say how the user removes the others by "
            "hand.") in said
    assert (networks.MOST_LINES_REMOVED, networks.MOST_REMOVED) == (3, 0.1)
    assert (f"A call stops at {networks.MOST_BY_KINDS} fixes: when next says to, ask the user whether to go on. Once they say so, "
            "make the same call again, its left the places your last change there says are left as they are.") in said
    for text in (tools.REGISTRY["network.fix"].description, json.dumps(tools.native_tools(["network.fix"], []))):
        assert f"at most {networks.MOST_BY_KINDS} fixes" in text
        assert re.search(rf"\b1 to {networks.MOST_FIXES}\b", text)


def test_a_place_a_call_leaves_is_named_by_a_line_or_two_and_a_whole_kind_in_the_answer_alone(tmp_path):
    """A cut-off part may hold hundreds of lines. A model's server says nothing
    while the model writes a call, and a minute of silence ends the chat, so no
    text asks for the ids of them all. The summary of the tool's answer has how
    many places a kind left out of kinds has, and the skill has the agent tell
    all of it, and nothing of the rest."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.domain import network_fixes
    from utk_curio.backend.app.agents.evaluation import grader_truth

    briefly = "one or two ids, however many lines a cut-off part has"
    said = _section("Mending with network.fix")
    assert f"In left, name each single place you leave and why, by {briefly}." in said
    assert "A whole kind that the user asks you to leave stays out of kinds." in said
    for text in (tools.REGISTRY["network.fix"].description, json.dumps(tools.native_tools(["network.fix"], []))):
        assert briefly in text

    evals, case = _case(4)
    [left] = [call["arguments"]["left"] for call in grader_truth.read(evals).golden(case.id).calls
              if call["tool"] == "network.fix"]
    assert left and all(len(place["lines"]) <= 2 for place in left)

    status, answer = _answered(tmp_path, _walks(case), fix={"by": FIXER, "kinds": ["end", "touch"]})
    assert status == 200, answer
    told = network_fixes.by_kinds(answer, ["end", "touch"], 5, "Walks, mended", [], [], [])
    assert ("Problems of other sorts that the check finds now: crossings with no shared corner: 2, lines drawn twice: 1. Cut off "
            "from the rest, as before: 1 part.") in told["summary"]
    assert ("In the answer to kinds, summary is written for the user: tell them all of it, its numbers as they stand. next, what "
            "you do now, and left, the places you left, by the ids their lines have now, are for you alone.") in said


def _texts() -> dict[str, str]:
    """What the Network Fixer reads of its work, by what it reads it in."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.domain import agent_text

    instruction = REPO_ROOT / "agents/agent.curio.network-fixer@1/prompts/network_fixer_instruction.md"
    texts = {"the skill": agent_text.skill_text(SKILL), "the instruction": instruction.read_text(encoding="utf-8")}
    for tool in ("network.check", "network.fix"):
        texts |= {tool: tools.REGISTRY[tool].description, f"{tool}, native": json.dumps(tools.native_tools([tool], []))}
    return texts


def test_no_text_names_a_number_of_the_checks_answer_by_a_key():
    """An agent repeats to its user the keys that its texts name. The words of
    the check's summary say each of these."""
    keys = ("linesInProblems", "openEnds", "endsOnLines", "editsUnmatched", "sharedIds", "atEdge")
    assert [(where, key) for where, text in _texts().items() for key in keys if key in text] == []


def test_no_text_speaks_of_a_gap_or_a_touch_and_the_prompts_it_suggests_keep_the_kinds_names():
    """An agent told its user of "the check's gap", how far a part lies from
    the rest, and offered to mend the network's "touches"."""
    texts = _texts()
    assert [where for where, text in texts.items() if re.search(r"\bgaps?\b|\ba touch\b|\btouches\b", text)] == []
    for tool in ("network.check", "network.check, native"):
        assert "touch, lines end on to; " in texts[tool]
        assert "part, lines cut off, metres from to" in texts[tool]
    for tool in ("network.fix", "network.fix, native"):
        assert "to, the line that others end on, gets a corner at each end that lies on it" in texts[tool]
    [answering] = [part for part in texts["the instruction"].split("\n## ") if part.startswith("Answering\n")]
    assert "the kinds of problem by the names the skill gives them" in answering
    assert "nodeId or touch. Word the prompts you suggest the same way." in answering


# ── its evaluations ──────────────────────────────────────────────────────────

#: What agents told users in the words of a tool's call and answer.
TOOLS_WORDS = (
    "The whole network has these problems at 3 m: An end that stops short (`end`): 4.",
    "Two places each have two ends on one line (n 26, n 31).",
    "156 parts are cut off, most of them at the edge of the data (`atEdge: true`).",
    "877 more ends lie near no line (`openEnds`).",
    "I read the dataflow's last results (`source: \"last\"`), and no edit was skipped (`editsUnmatched: 0`).",
    "The list continues with `from: 73`.",
    "I can mend the real ones with `network.fix`.",
    "Only the selection changed, and the user can undo it from the chat.",
    "The check read the results of the asker's last run.",
    "I looked at the last run with node.runtime.read.",
    "network__check found 214 problems.",
    "One place (n: 26) has two ends.",
    "31 places are of the kind \"touch\".",
    "One call gave 31 such corners, and a later one gave the last.",
    "A ninth was already cut by an earlier fix in the same call.",
    "The biggest part is 787 lines, at about gap 3.3 m from the rest.",
)
#: The same told in the words of the screen, and words that only look alike.
SCREENS_WORDS = (
    "At a tolerance of 3 m, the check found 214 problems in 1,896 of the 4,522 lines (ends that stop short: 4, "
    "parts cut off from the rest: 156). Parts cut off from the rest that reach the edge of the data, where the network "
    "may go on outside it: 24 of 156. Checked on the dataflow's last results.",
    "The crossing of w01 and w10 needed no fix of its own, since another one mended it too.",
    "Lines they added to the network, each a part of a line they cut: 16; lines they removed from it: 29.",
    "Pick `Split` in the Map Editor, or click Run this node on `Walks, mended`.",
    "I made 70 fixes in Walks, mended, 14 of them lines removed that were drawn twice, at a tolerance of 3 metres.",
    "A part 20 metres from the rest stays: tell me from which end to join it, and you can undo each fix.",
    "The walks come from another source. Saved outputs were read, their gaps from: 0.5 to 3 metres.",
    "Nothing else in the user interface changed.",
    "A gap of 3.3 m lies between them: that is what the check calls a part cut off from the rest.",
)


@pytest.mark.parametrize("case_id", [1, 4, 6])
def test_the_checks_of_an_answers_words_fail_a_tools_and_pass_the_screens(case_id):
    from utk_curio.backend.app.agents.evaluation import checks

    _evals, case = _case(case_id)
    words = [check for check in case.checks if check.kind == "reply"]
    passed = [said for said in (*TOOLS_WORDS, *SCREENS_WORDS)
              if all(checks.passes(check, checks.RunRecord(reply=said)) for check in words)]
    assert passed == list(SCREENS_WORDS)


#: The words of a call by kinds, which its summary, told to the user as it
#: stands, holds none of.
CALLS_WORDS = re.compile(r"\b(calls?|left|kinds?|entr(y|ies)|the user)\b", re.I)


def test_an_agent_can_tell_its_user_the_answer_of_a_call_by_kinds_as_it_stands():
    """Every sentence its summary can hold, each reason why a place is not
    mended among them, is in the words of the screen, as the evaluation that
    mends holds an answer, and in none of the call's. What the agent does then
    is in the call's words, and so apart from it."""
    from utk_curio.backend.app.agents.domain import network_fixes
    from utk_curio.backend.app.agents.evaluation import checks
    from utk_curio.backend.tests.test_agents.test_network_fix import ANSWERS, LANDED, MORE_SEEN

    words = [check for check in _case(4)[1].checks if check.kind == "reply"]
    so_far = network_fixes.so_far([(kind, 2, 1, 1) for kind in network_fixes.KINDS], "Walks")
    sentences = [LANDED, *MORE_SEEN, so_far, *(sentence for case in ANSWERS for sentence in case.values[-1])]
    assert words and [sentence for sentence in sentences if CALLS_WORDS.search(sentence) or not all(
        checks.passes(check, checks.RunRecord(reply=sentence)) for check in words)] == []
    now = [case.values[-2] for case in ANSWERS if case.values[-2]]
    assert now and all(map(CALLS_WORDS.search, now))


def test_the_golden_answer_of_the_fix_holds_the_code_its_call_writes_and_selects_what_is_left(tmp_path):
    """The fixes of the call's kinds, made on the walks and written into the Map
    Editor's code under the tool's labels, are the code the answer's change
    holds, to the centimetre: a coordinate's last digits are those of the
    machine that moves the walks to longitude and latitude. A check of it finds
    the places the call leaves, and with no check of its own the answer selects
    their walks, by the problems, which the sandbox finds again in that code.
    Its card's lines are the tool's, and it opens with the summary of the
    call's answer, whole and as it stands."""
    from utk_curio.backend.app.agents.domain import network_fixes
    from utk_curio.backend.app.agents.evaluation import grader_truth
    from utk_curio.sandbox.util.feature_edits_code import (
        edit_features_code,
        normalize_edit_features,
        read_edit_features_code,
        settings_with,
    )

    evals, case = _case(4)
    golden = grader_truth.read(evals).golden(case.id)
    [call] = [call["arguments"] for call in golden.calls if call["tool"] == "network.fix"]
    [change] = [node["changes"]["content"] for node in golden.changes["changed"]["nodes"]["changed"]
                if node["id"] == "walks-mended"]
    assert change["before"] == _content(case, "walks-mended")
    walks, held = _walks(case), read_edit_features_code(change["before"])
    status, answer = _answered(tmp_path, walks, held["settings"], fix={
        "by": FIXER, "kinds": call["kinds"], "left": [place["lines"] for place in call["left"]], "tolerance": call["tolerance"]})
    assert status == 200, answer
    assert (set(call["kinds"]), answer["byKinds"]["unfit"]) == (set(network_fixes.MENDED), [])
    assert [one["tool"] for one in golden.calls] == ["network.check", "node.output.read", "network.fix", "view.select"]

    [card] = [card for card in golden.changes["cards"] if card["tool"] == "network.fix"]
    assert card["summary"] == network_fixes.summary(len(answer["fixes"]), "Walks, mended")
    assert card["lines"] == network_fixes.lines({
        "did": network_fixes.did(fix["kind"] for fix in answer["fixes"]),
        "fixes": [{"title": network_fixes.title(fix), "status": "applied"} for fix in answer["fixes"]],
        "left": call["left"]})

    labels = {row["fix"]["kind"]: row["label"] for row in json.loads(CASES_FILE.read_text(encoding="utf-8"))["titles"]}
    edits = [{**edit, "label": labels[fix["kind"]]} for fix, its in zip(answer["fixes"], answer["edits"]) for edit in its]
    made = normalize_edit_features(settings_with(held["settings"], edits, **answer["editor"]))
    written = read_edit_features_code(change["after"])
    assert edit_features_code(written["settings"], written["circles"], written["comments"]) == change["after"]

    def to_the_centimetre(settings) -> dict:
        return json.loads(json.dumps(settings), parse_float=lambda digits: round(float(digits), 7))

    assert to_the_centimetre(written["settings"]) == to_the_centimetre(made)

    # Walks map is the one node below Walks, mended there.
    seen = network_fixes.seen_in("Walks, mended", ["Walks map"], [])
    told = network_fixes.by_kinds(answer, call["kinds"], len(edits), "Walks, mended", [], call["left"], seen)
    assert (golden.reply.partition("\n\n")[0], list(told)) == (told["summary"], ["summary", "left"])
    after = _checked(tmp_path, walks, written["settings"])
    assert len(call["left"]) == len(after["problems"])
    [selected] = [call["arguments"] for call in golden.calls if call["tool"] == "view.select"]
    assert selected == {"nodeId": "walks-map", "layer": after["layer"], "problems": {"tolerance": after["tolerance"]}}
    [entry] = [node["changes"]["metadata.sharedSelections"]["after"]["*"]
               for node in golden.changes["changed"]["nodes"]["changed"] if node["id"] == "walks-map"]
    status, found = _answered(tmp_path, walks, written["settings"], problems=selected["problems"])
    assert (status, found["values"]) == (200, entry["values"])
    assert sorted(entry["values"]) == _lines(after["problems"])

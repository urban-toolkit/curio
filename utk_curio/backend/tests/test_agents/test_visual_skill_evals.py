"""The visual set of the skill evaluations, and what the evaluations count of a skill a view tool hands a chat.

A skill's ``evals/visual.json`` holds test cases whose dataflow has run and is
open in a browser tab when their question is asked (``agents/evaluation/
skill_evals.py``). These tests read such files, made here, version them, decide
their checks on run folders made here, and run the worker's own runs
(``skill_eval_worker.VisualWorker``) with a stand-in for its tab and for the
dataflow's run, so no browser and no sandbox starts: what each fault of the
test makes of a run, and what a run keeps. ``test_frontend/
test_visual_skill_evals_e2e.py`` runs the whole of it in Chrome.

``agent_eval.py skills`` counts, for each run with its skill, whether the
skill reached a model (``used``, the benchmark's ``reach``). A chat on the
canvas is handed a node's skills with a view tool's first result on that node
(``skill_runs.handed_on_touch``), with no call of ``skill.read``.

Each run is the worker's own (``Worker.run``, its seams installed as a
worker's are), on the scripted provider (``testing_provider``), which grades
too. New names are read inside each test, so this module imports on a
checkout without them and each test fails on its own.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import io
import json
import os
import sys
import threading
import types
import urllib.request
from pathlib import Path
from unittest import mock

import pytest

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import scripted  # noqa: F401 - the workers' fixture
from utk_curio.backend.tests.test_agents.test_skill_picks import picking  # noqa: F401 - a fixture

REPO_ROOT = Path(__file__).resolve().parents[4]
VIEW_ANALYST = "agent.curio.view-analyst@1"
#: A skill the View Analyst's chat lists, and is handed with its first picture of a chart.
SKILL = "vega-lite-views"
CHART = "sides-chart"
SPEC = {"mark": "bar", "encoding": {"x": {"field": "side", "type": "nominal"},
                                    "y": {"field": "score", "type": "quantitative"}}}
FLOW = {"dataflow": {
    "nodes": [
        {"id": "sides", "type": "curio.builtin/data-loading", "title": "Sides", "in": "DEFAULT", "out": "DEFAULT",
         "goal": "", "content": "import pandas as pd\n\nreturn pd.DataFrame({'side': ['North'], 'score': [0.5]})"},
        {"id": CHART, "type": "curio.builtin/vis-vega", "title": "Sides chart", "in": "DEFAULT", "out": "DEFAULT",
         "goal": "", "content": json.dumps(SPEC)},
    ],
    "edges": [{"id": "e1", "source": "sides", "target": CHART, "sourceHandle": "out", "targetHandle": "in"}],
    "name": "Sides", "task": "",
}}
#: A call of a view tool on the chart, whose result hands the chat the chart's skills.
LOOK = calls._call("view.picture", {"nodeId": CHART})


@pytest.fixture()
def worker(client, user_and_token, scripted, tmp_path, monkeypatch):  # noqa: F811 - the fixture above
    """A worker of ``agent_eval.py skills`` on this test's app, its seams
    installed, with the packages Curio ships in the catalog."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.tools import skill_eval_worker

    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(REPO_ROOT / "packages"))
    calls._taken_off_after(monkeypatch)
    user, token = user_and_token
    made = skill_eval_worker.Worker.__new__(skill_eval_worker.Worker)
    made.client, made.headers, made.secrets = client, _auth(token), {}
    made.results, made.folders, made.stop_early = tmp_path / "results", {}, True
    made.user_key, made.endpoint = _user_dir_key(user), types.SimpleNamespace(model="scripted")
    made.seams = skill_eval_worker._Seams()
    made.seams.install()
    return made


def _task(tmp_path, **more):
    """A run of the View Analyst's chat on the canvas of :data:`FLOW`, with the skill."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    flow = tmp_path / "flow.json"
    flow.write_text(json.dumps(FLOW), encoding="utf-8")
    return skill_evals.Task(**{
        "kind": skill_evals.TASK, "skill": SKILL, "key": "eval-1/with_skill/run-1",
        "condition": skill_evals.WITH_SKILL, "run": 1, "message": "What does the chart show?",
        "context": skill_evals.Context(agent=VIEW_ANALYST, dataflow=flow), "case": 1,
        "expected_output": "What the chart shows.", "assertions": ("The answer names a side.",), **more,
    })


# --- The count of a skill a view hands a chat -----------------------------------------


def test_a_skill_a_view_hands_the_chat_counts_as_used_and_not_as_loaded(worker, tmp_path):
    """The chat looks at the chart, and its picture's result hands it the
    chart's skills. The skill reached the model, so the run used it, and the
    benchmark's reach counts the run; the chat never loaded it, so it is
    among no loaded skill."""
    from utk_curio.backend.app.agents.evaluation import benchmark

    task = _task(tmp_path)
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(LOOK, "The north side.", calls._grade(task))
    record = worker.run(task)

    assert "error" not in record, record
    sent = [str(message.get("content")) for messages in testing_provider.captured() for message in messages]
    assert any(f'<skill_content name="{SKILL}">' in text for text in sent), "the look handed the chat no skill"
    assert (record["held"], record["loaded"], record["loadedSkills"]) == ("listed", False, []), record
    assert record["used"] is True, f"the record says {SKILL} reached no model, though a view handed it to the chat"
    assert SKILL in record["handedWithAView"], record
    reach = benchmark.score(worker.results, {})["overall"]["reach"]
    assert (reach["count"], reach["of"]) == (1, 1), reach


def test_a_skill_a_view_hands_a_trigger_runs_chat_did_not_trigger(worker, tmp_path):
    """A trigger rate counts the chats that loaded the skill by themselves."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(LOOK, "The north side.")
    record = worker.run(_task(tmp_path, kind=skill_evals.TRIGGER, key="triggers/q01/run-1", case=None, query=1,
                              should_trigger=True, assertions=()))
    assert "error" not in record and SKILL in record["handedWithAView"], record
    assert (record["triggered"], record["stoppedEarly"]) == (False, False), record


def test_a_view_hands_a_run_without_the_skill_the_others_alone(worker, tmp_path):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    task = _task(tmp_path, condition=skill_evals.WITHOUT_SKILL, key="eval-1/without_skill/run-1")
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(LOOK, "The north side.", calls._grade(task))
    record = worker.run(task)
    assert "error" not in record, record
    assert record["handedWithAView"] and SKILL not in record["handedWithAView"], record
    assert record["used"] is False, record


# --- The file -------------------------------------------------------------------------


def _visual(**case) -> dict:
    """A skill's ``evals/visual.json``: one test case of the View Analyst, *case* over its fields."""
    return {"skill_name": "street-trees", "agent": VIEW_ANALYST, "dataflow": "evals/flow.json", "evals": [
        {"id": 1, "prompt": "What does the chart show?", "expected_output": "What it shows.",
         "assertions": ["The answer names a side."], **case}]}


def _skill(tmp_path, visual: dict, flow: dict = FLOW) -> Path:
    """A skill's folder that holds *visual* and the dataflow it names, *flow*."""
    folder = tmp_path / "street-trees"
    (folder / "evals").mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\nname: street-trees\ndescription: Use this skill when counting street trees.\n---\n## Trees\n",
        encoding="utf-8")
    (folder / "evals" / "flow.json").write_text(json.dumps(flow), encoding="utf-8")
    (folder / "evals" / "visual.json").write_text(json.dumps(visual), encoding="utf-8")
    return folder


def test_a_visual_file_holds_what_was_selected_the_network_to_check_again_and_its_checks(tmp_path):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    selected = [{"node": CHART, "field": "side", "inputs": [1], "rows": 1, "keys": ["North"]},
                {"node": CHART, "view": "map", "field": "tile_id", "tiles": 2, "keys": []}]
    network = {"node": "sides", "layer": "Sidewalks", "tolerance": 3}
    found = skill_evals.read(_skill(tmp_path, _visual(selected=selected, network=network, checks=[
        {"assertion": 1, "kind": "picture", "node": CHART}])), skill_evals.VISUAL)
    assert (found.which, found.file.name, found.queries) == ("visual", "visual.json", ())
    (case,) = found.cases
    assert (list(case.selected), case.network, case.looks) == (selected, network, True)
    # A run's task carries both to its worker, and a text run's holds neither.
    (task,) = skill_evals.plan([found], runs=1, conditions=(skill_evals.WITH_SKILL,))
    assert skill_evals.Task.from_dict(json.loads(json.dumps(task.as_dict()))) == task
    assert not {"selected", "network"} & set(_task(tmp_path).as_dict())


#: What a visual file may not hold: how it is written, and what the refusal names.
REFUSED = {
    "trigger queries": (lambda file: file.update(trigger_queries=[]), "trigger_queries"),
    "a field at its top that it does not know": (lambda file: file.update(notes="x"), "holds no notes"),
    "a field of a case that it does not know": (lambda file: file["evals"][0].update(note="x"), "holds no note"),
    "no dataflow": (lambda file: file.pop("dataflow"), "needs a dataflow"),
    "an agent that writes": (lambda file: file.update(agent="agent.curio.node-builder@1"),
                             "agent.curio.node-builder@1 holds "),
    "a case's agent that writes": (lambda file: file["evals"][0].update(agent="agent.curio.node-builder@1"),
                                   "agent.curio.node-builder@1 holds "),
    "an agent Curio does not ship": (lambda file: file.update(agent="agent.you.looker@1"),
                                     "agent.you.looker@1 is no agent Curio ships"),
    "a selection in a node that is not there": (
        lambda file: file["evals"][0].update(selected=[{"node": "gone", "field": "side", "rows": 1, "keys": []}]),
        "the dataflow holds no node 'gone'"),
    "a selection whose node is no id": (
        lambda file: file["evals"][0].update(selected=[{"node": ["sides"], "field": "side", "rows": 1, "keys": []}]),
        "the dataflow holds no node ['sides']"),
    "a selection of rows and of tiles": (
        lambda file: file["evals"][0].update(selected=[{"node": CHART, "rows": 1, "tiles": 1, "keys": []}]),
        "how many rows, or how many tiles"),
    "a selection with no keys": (lambda file: file["evals"][0].update(selected=[{"node": CHART, "rows": 1}]),
                                 "keys must be a list"),
    "a selection in an input that is no place": (
        lambda file: file["evals"][0].update(selected=[{"node": CHART, "inputs": ["input_1"], "rows": 1, "keys": []}]),
        "inputs must list the node's inputs"),
    "a network with no tolerance": (lambda file: file["evals"][0].update(network={"node": CHART}), "a tolerance"),
    "a network at a tolerance network.check refuses": (
        lambda file: file["evals"][0].update(network={"node": CHART, "tolerance": 12}), "from 0.5 to 10"),
    "a network on a node that is not there": (
        lambda file: file["evals"][0].update(network={"node": "gone", "tolerance": 3}), "no node 'gone'"),
    "a network check with no network": (
        lambda file: file["evals"][0].update(checks=[{"assertion": 1, "kind": "network", "left": []}]),
        "needs the test case's network"),
    "a network check of both": (
        lambda file: file["evals"][0].update(network={"node": CHART, "tolerance": 3}, checks=[
            {"assertion": 1, "kind": "network", "left": [], "lines": []}]), "left or lines"),
    "a problem of no kind": (
        lambda file: file["evals"][0].update(network={"node": CHART, "tolerance": 3}, checks=[
            {"assertion": 1, "kind": "network", "left": [{"kind": "hole", "line": 1}]}]), "end, crossing, touch"),
    "a selection check with no list": (
        lambda file: file["evals"][0].update(checks=[
            {"assertion": 1, "kind": "selection", "node": CHART, "values": 3}]), "values must be a list"),
    "a check of a node that is not there": (
        lambda file: file["evals"][0].update(checks=[
            {"assertion": 1, "kind": "tool", "tool": "node.output.read", "node": "gone"}]),
        "the tool check of assertion 1: the dataflow holds no node 'gone'"),
    "a call of any of no tools": (
        lambda file: file["evals"][0].update(checks=[{"assertion": 1, "kind": "tool", "tool": []}]),
        "checks[1]: tool must name a tool, or list several, not []"),
    "a call of any of several tools, one of them no text": (
        lambda file: file["evals"][0].update(checks=[
            {"assertion": 1, "kind": "tool", "tool": ["dataflow.try", 3]}]),
        "checks[1]: tool must name a tool, or list several, not ['dataflow.try', 3]"),
    "a picture of any of several nodes, one of them not there": (
        lambda file: file["evals"][0].update(checks=[{"assertion": 1, "kind": "picture", "node": [CHART, "gone"]}]),
        "the picture check of assertion 1: the dataflow holds no node 'gone'"),
    "a picture of a view of any of several nodes": (
        lambda file: file["evals"][0].update(checks=[
            {"assertion": 1, "kind": "picture", "node": [CHART, "sides"], "view": "bars"}]),
        f"the picture check of assertion 1: the dataflow holds no node ['{CHART}', 'sides']"),
    "a selection in any of several nodes": (
        lambda file: file["evals"][0].update(checks=[
            {"assertion": 1, "kind": "selection", "node": [CHART, "sides"], "values": []}]),
        f"the selection check of assertion 1: the dataflow holds no node ['{CHART}', 'sides']"),
}


@pytest.mark.parametrize("what", REFUSED)
def test_a_visual_file_is_refused_by_name(tmp_path, what):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    change, words = REFUSED[what]
    file = _visual()
    change(file)
    with pytest.raises(skill_evals.EvalsError) as refused:
        skill_evals.read(_skill(tmp_path, file), skill_evals.VISUAL)
    assert words in str(refused.value), refused.value


@pytest.mark.parametrize("check", [{"kind": "selection", "values": [1]}, {"kind": "picture"}],
                         ids=lambda check: check["kind"])
@pytest.mark.parametrize("node, view, words", [
    ("one", "walks", "'one' has one view at most: leave view out"),
    (CHART, "bars", f"{CHART!r} has one view at most: leave view out"),
    ("two", "parks", "'two' has no view 'parks': its views' ids are walks, roads"),
    ("two", "roads", None),
])
def test_a_check_names_a_view_of_a_node_of_several_alone(tmp_path, check, node, view, words):
    """A selection in a node's only view is kept under no id of the view's
    (``shared_selections.NODE_VIEW``), so a check that named that id would
    fail the right answer: the reader refuses it."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    def maps(node_id: str, *views: str) -> dict:
        return {"id": node_id, "type": "curio.builtin/autk-grammar", "in": "DEFAULT", "out": "DEFAULT", "goal": "",
                "content": json.dumps({"map": [{"id": one, "layerRefs": [{"dataRef": "input_0"}]} for one in views]})}

    flow = {"dataflow": {**FLOW["dataflow"], "nodes": [
        *FLOW["dataflow"]["nodes"], maps("one", "walks"), maps("two", "walks", "roads")]}}
    folder = _skill(tmp_path, _visual(checks=[{"assertion": 1, "node": node, "view": view, **check}]), flow)
    if words is None:
        assert skill_evals.read(folder, skill_evals.VISUAL).cases[0].checks[0].holds["view"] == view
        return
    with pytest.raises(skill_evals.EvalsError) as refused:
        skill_evals.read(folder, skill_evals.VISUAL)
    assert words in str(refused.value), refused.value


def test_an_agent_that_delegates_answers_no_visual_question(tmp_path, monkeypatch):
    from utk_curio.backend.app.agents.domain import builtin
    from utk_curio.backend.app.agents.evaluation import skill_evals

    looks = builtin.get_builtin_manifest(VIEW_ANALYST)
    monkeypatch.setattr(builtin, "get_builtin_manifest",
                        lambda coord: dataclasses.replace(looks, delegates_to=["agent.curio.node-builder"]))
    with pytest.raises(skill_evals.EvalsError, match=f"{VIEW_ANALYST} delegates to agent.curio.node-builder"):
        skill_evals.read(_skill(tmp_path, _visual()), skill_evals.VISUAL)


def test_the_agents_that_look_may_answer_a_visual_question_and_the_node_builder_may_not():
    from utk_curio.backend.app.agents.evaluation import skill_evals

    looks = (VIEW_ANALYST, "agent.curio.generated-content-evaluator@1", "agent.curio.network-fixer@1")
    assert [skill_evals._writes(coord) for coord in looks] == [None] * 3
    assert "node.content.write" in skill_evals._writes("agent.curio.node-builder@1")


def test_the_tools_of_the_shipped_packages_are_among_those_an_agent_that_looks_may_hold(tmp_path, monkeypatch):
    """Those that read, and those that change what a map draws, a setting or
    a selection."""
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.backend.tests._support import tools_test_package as line_tools

    line_tools.copied(line_tools.shipped_with(tmp_path / "shipped", monkeypatch))

    assert all(map(skill_evals._looks, (*line_tools.READS, *line_tools.CHANGES)))
    assert not any(map(skill_evals._looks, (f"{line_tools.LINE_TOOLS_ID}/none", "test.other/count", "package.install")))


def test_a_check_of_a_visual_run_is_none_of_the_text_sets(tmp_path):
    """``evals/evals.json`` is read as it was: a check of what a tab showed,
    which no text run has, is refused there."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    folder = _skill(tmp_path, _visual())
    (folder / "evals" / "evals.json").write_text(json.dumps(
        _visual(checks=[{"assertion": 1, "kind": "picture", "node": CHART}])), encoding="utf-8")
    with pytest.raises(skill_evals.EvalsError, match="kind must be one of code, delegate, edge-added, node-added, "
                                                     "reply, spec, tile, tool, unchanged, not 'picture'"):
        skill_evals.read(folder)


# --- The versions ---------------------------------------------------------------------


def test_the_text_sets_version_is_its_files_and_the_visual_one_takes_its_dataflows_and_its_page(tmp_path, monkeypatch):
    from utk_curio.backend.app.agents.domain import agent_text
    from utk_curio.backend.app.agents.evaluation import benchmark, skill_evals

    folder = _skill(tmp_path, _visual())
    text = json.dumps(_visual())
    (folder / "evals" / "evals.json").write_text(text, encoding="utf-8")
    page = agent_text.page_file("skill-evals.md").read_bytes()
    as_before = hashlib.sha256(page + b"\0street-trees\0" + text.encode()).hexdigest()[:12]

    def versions() -> tuple:
        return tuple(benchmark.version([skill_evals.read(folder, which)]) for which in ("text", "visual"))

    first = versions()
    assert first[0] == as_before != first[1]
    flow = folder / "evals" / "flow.json"
    flow.write_text(flow.read_text(encoding="utf-8").replace("0.5", "0.7"), encoding="utf-8")
    second = versions()
    assert second[0] == first[0], "the text set's version hangs on a dataflow"
    assert second[1] != first[1], "the visual set's version does not hang on its dataflow's data"

    page_file, edited = agent_text.page_file, tmp_path / "visual-evals.md"
    edited.write_text(page_file("visual-evals.md").read_text(encoding="utf-8") + "One more line.\n", encoding="utf-8")
    monkeypatch.setattr(agent_text, "page_file", lambda page: edited if page == edited.name else page_file(page))
    third = versions()
    assert third[0] == second[0], "the text set's version hangs on how the visual set is judged"
    assert third[1] != second[1], "the visual set's version does not hang on how it is judged"


# --- The checks -----------------------------------------------------------------------


def _check(kind: str, **holds):
    from utk_curio.backend.app.agents.evaluation import checks

    return checks.Check(assertion=1, kind=kind, holds=holds)


def _judged(run, wanted: dict) -> dict:
    from utk_curio.backend.app.agents.evaluation import checks

    return {what: checks.passes(check, run) for what, (check, _) in wanted.items()}


def _expected(wanted: dict) -> dict:
    return {what: holds for what, (_, holds) in wanted.items()}


def test_a_selection_check_asks_for_exactly_the_values_a_view_holds():
    from utk_curio.backend.app.agents.evaluation import checks

    run = checks.RunRecord(state={"selections": {
        "map": {"*": {"field": "id", "layer": "input_0", "values": [3, 1, "2"]}},
        "two": {"left": {"field": "id", "values": [1]}, "right": {"field": "name", "values": ["a"]}},
        "emptied": {"*": {"field": "id", "values": []}}}})
    wanted = {
        "the values, in any order, a number and its text alike": (_check("selection", node="map", values=[1, 2, "3"]),
                                                                  True),
        "and their field": (_check("selection", node="map", values=[1, 2, 3], field="id"), True),
        "another field": (_check("selection", node="map", values=[1, 2, 3], field="name"), False),
        "one too many": (_check("selection", node="map", values=[1, 2]), False),
        "one missing": (_check("selection", node="map", values=[1, 2, 3, 4]), False),
        "no selection, where one is": (_check("selection", node="map", values=[]), False),
        "no selection, where none is": (_check("selection", node="chart", values=[]), True),
        "no selection, where one was cleared": (_check("selection", node="emptied", values=[]), True),
        "a view of several": (_check("selection", node="two", view="left", values=[1]), True),
        "the other view": (_check("selection", node="two", view="right", values=[1]), False),
        "no view named, of a node with two selections": (_check("selection", node="two", values=[1]), False),
    }
    assert _judged(run, wanted) == _expected(wanted)


def test_a_picture_check_asks_that_a_model_call_carried_it():
    from utk_curio.backend.app.agents.evaluation import checks

    run = checks.RunRecord(state={"pictures": [
        {"node": "map", "view": "streets", "row": None, "file": "pictures/01.png"},
        {"node": "photos", "view": None, "row": 4, "file": "pictures/02.jpg"},
        {"node": "chart", "view": None, "row": None, "file": None}]})
    wanted = {
        "a picture of a node": (_check("picture", node="map"), True),
        "of its view": (_check("picture", node="map", view="streets"), True),
        "of another view": (_check("picture", node="map", view="sky"), False),
        "of a row": (_check("picture", node="photos", row=4), True),
        "of another row": (_check("picture", node="photos", row=0), False),
        "of a row of any of several nodes": (_check("picture", node=["cards", "photos"], row=4), True),
        "of a row of none of several": (_check("picture", node=["cards", "map"], row=4), False),
        "one the chat holds and no call carried": (_check("picture", node="chart"), False),
        "none of a node, as asked": (_check("picture", node="photos", absent=True), False),
    }
    assert _judged(run, wanted) == _expected(wanted)


def test_a_network_check_asks_for_the_problems_left_or_the_lines_drawn():
    from utk_curio.backend.app.agents.evaluation import checks

    # As a check lists them: a part's ``to`` is the line it lies nearest to, which is not in it.
    problems = [{"kind": "end", "line": 7, "to": 8}, {"kind": "touch", "lines": [3, 9], "to": 4},
                {"kind": "part", "line": 5, "lines": [5, 10], "to": 6}]
    left = [{"kind": "touch", "line": "4"}, {"kind": "end", "line": 8}, {"kind": "part", "line": 10}]
    run = checks.RunRecord(state={"network": {"problems": problems, "lines": [1, 2, 3]}})
    wanted = {
        "each problem left, by a line it names": (_check("network", left=left), True),
        "one problem fewer": (_check("network", left=left[:2]), False),
        "one problem more": (_check("network", left=[*left, {"kind": "end", "line": 7}]), False),
        "one problem named twice": (_check("network", left=[left[1], left[1], left[2]]), False),
        "a line a part only lies near": (_check("network", left=[*left[:2], {"kind": "part", "line": 6}]), False),
        "the lines drawn": (_check("network", lines=["3", 2, 1]), True),
        "a line fewer": (_check("network", lines=[1, 2]), False),
    }
    assert _judged(run, wanted) == _expected(wanted)
    # A run that kept no new check of its network holds nothing, not even the absence of a problem.
    unread = {"none left": (_check("network", left=[]), False),
              "not these lines": (_check("network", lines=[1], absent=True), False)}
    assert _judged(checks.RunRecord(state={"pictures": []}), unread) == _expected(unread)


def test_a_tool_check_of_a_visual_run_reads_what_a_read_was_asked_for(tmp_path):
    from utk_curio.backend.app.agents.evaluation import checks

    outputs = tmp_path / "outputs"
    outputs.mkdir()
    (outputs / "calls.json").write_text(json.dumps([{"tool": "node.output.read", "status": "ok"}]), encoding="utf-8")
    asked = _check("tool", tool="node.output.read", node="rows", args={"where.column": "height_m"})
    assert not checks.passes(asked, checks.RunRecord.of(tmp_path)), "a text run's calls hold no read's arguments"
    (outputs / "all-calls.json").write_text(json.dumps([
        {"tool": "node.output.read", "status": "ok",
         "arguments": {"nodeId": "rows", "where": {"column": "height_m", "op": ">=", "value": 80}}}]), encoding="utf-8")
    assert checks.passes(asked, checks.RunRecord.of(tmp_path))


def test_a_tool_check_that_lists_tools_takes_a_call_of_any_of_them():
    """``dataflow.try`` and ``dashboard.try`` both try a widget, and an agent
    is told to test a dashboard's controls with the second."""
    from utk_curio.backend.app.agents.evaluation import checks

    either, others = ["dataflow.try", "dashboard.try"], ["node.read", "dataflow.read"]
    asked = {"values": {"rows": {"top_n": 5}}}
    run = checks.RunRecord(calls=[{"tool": "dataflow.try", "status": "refused", "arguments": asked},
                                  {"tool": "dashboard.try", "status": "ok", "arguments": asked}])
    wanted = {
        "a call of one it lists": (_check("tool", tool=either, args={"values.rows.top_n": 5}), True),
        "a call of one, with other values": (_check("tool", tool=either, args={"values.rows.top_n": 25}), False),
        "a call of none it lists": (_check("tool", tool=others), False),
        "a call of one, which did not land": (_check("tool", tool=["dataflow.try"]), False),
        "no call of any, where one was made": (_check("tool", tool=either, absent=True), False),
        "no call of any, where none was": (_check("tool", tool=others, absent=True), True),
    }
    assert _judged(run, wanted) == _expected(wanted)


def test_a_call_with_no_arguments_is_on_the_agents_own_node_whether_it_gave_none_or_null(tmp_path):
    """A text run's calls hold the arguments of no read, so there null says
    nothing of the node a call was on."""
    from utk_curio.backend.app.agents.evaluation import checks

    outputs = tmp_path / "outputs"
    outputs.mkdir()
    on = {node: _check("tool", tool="node.output.read", node=node) for node in ("rows", "chart")}
    judged = {}
    for file in ("calls.json", "all-calls.json"):
        for gave in ({}, None):
            (outputs / file).write_text(json.dumps([{"tool": "node.output.read", "status": "ok", "arguments": gave}]),
                                        encoding="utf-8")
            run = checks.RunRecord.of(tmp_path, attached="rows")
            judged[file, gave is None] = [checks.passes(on[node], run) for node in ("rows", "chart")]
    assert judged == {("calls.json", False): [True, False], ("calls.json", True): [False, False],
                      ("all-calls.json", False): [True, False], ("all-calls.json", True): [True, False]}


# --- What starts, and with what environment -------------------------------------------


def test_a_visual_runs_sandbox_holds_no_endpoint_and_shares_its_workers_state(monkeypatch):
    from utk_curio.common import llm_endpoint
    from utk_curio.tools import skill_eval_tab

    beside = skill_eval_tab.beside_a_sandbox()
    worker = {
        "CURIO_EVAL_BASE_URL": "https://llm.example.org/v1", "CURIO_EVAL_API_KEY": "k", "CURIO_EVAL_MODEL": "m",
        **dict.fromkeys(llm_endpoint.BACKEND_ONLY_VARIABLES, "secret"), "CURIO_STATE_DIR": "/state/.curio",
        "CURIO_SHARED_DATA": "/state/data", "CURIO_LAUNCH_CWD": "/curio", "CURIO_PACKAGES_ROOT": "/state/packages",
        **beside, "CURIO_ISOLATION": "fork", "FLASK_USE_RELOADER": "1",
    }
    held = skill_eval_tab.sandbox_environment(worker)
    assert not {"CURIO_EVAL_BASE_URL", "CURIO_EVAL_API_KEY", *llm_endpoint.BACKEND_ONLY_VARIABLES} & set(held)
    assert (held["CURIO_ISOLATION"], held["FLASK_USE_RELOADER"], held["CURIO_SKIP_DEP_INSTALL"]) == ("off", "0", "1")
    shared = ("CURIO_STATE_DIR", "CURIO_SHARED_DATA", "CURIO_LAUNCH_CWD", "CURIO_PACKAGES_ROOT",
              "FLASK_SANDBOX_HOST", "FLASK_SANDBOX_PORT", "FLASK_BACKEND_HOST", "FLASK_BACKEND_PORT",
              "CURIO_SANDBOX_TOKEN")
    assert {name: held[name] for name in shared} == {name: worker[name] for name in shared}
    again = skill_eval_tab.beside_a_sandbox()
    assert again["CURIO_SANDBOX_TOKEN"] != beside["CURIO_SANDBOX_TOKEN"], "every start has the same token"


def test_a_visual_runs_sandbox_asks_the_backend_its_worker_serves(monkeypatch):
    """The Node of a JavaScript node, or of an Autark node that loads data,
    asks the backend at ``backend_base_url()``: in the sandbox's environment,
    where the worker's own is served."""
    from flask import Flask
    from werkzeug.serving import make_server

    from utk_curio.common.backend_address import backend_base_url
    from utk_curio.tools import skill_eval_tab

    served, app = [], Flask(__name__)
    app.add_url_rule("/live", view_func=lambda: "the worker's own")

    def run(app, *, host, port, request_handler, **_more):
        served.append(make_server(host, port, app, threaded=True, request_handler=request_handler))
        served[0].serve_forever()

    app.extensions["socketio"] = types.SimpleNamespace(run=run)
    for name in ("FLASK_BACKEND_HOST", "FLASK_BACKEND_PORT"):
        monkeypatch.delenv(name, raising=False)
    worker = {**os.environ, **skill_eval_tab.beside_a_sandbox()}
    with mock.patch.dict(os.environ, worker):
        skill_eval_tab.serve(app)
    try:
        with mock.patch.dict(os.environ, skill_eval_tab.sandbox_environment(worker)):
            with urllib.request.urlopen(f"{backend_base_url()}/live", timeout=10) as answer:
                assert answer.read() == b"the worker's own"
    finally:
        served[0].shutdown()


def test_a_text_run_is_as_it_was(worker, tmp_path, monkeypatch):
    """A run of the text set has its database in memory, keeps the three
    files it kept, records nothing of a tab, sends the context of a
    dataflow none of whose nodes ran and is graded by the words it was;
    nothing of the visual set is imported until a visual run asks for it."""
    from utk_curio.backend.app.agents.domain import agent_text
    from utk_curio.tools import skill_eval_runner, skill_eval_worker

    task = _task(tmp_path)
    task = dataclasses.replace(task, context=dataclasses.replace(task.context, target="node", node=CHART))
    testing_provider.push_replies("The north side.", calls._grade(task))
    record = worker.run(task)
    assert "error" not in record, record
    outputs = worker.results / task.path / "outputs"
    assert sorted(path.name for path in outputs.iterdir()) == ["calls.json", "changes.json", "reply.md"]
    assert not {"takesPictures", "blind", "fault", "looks", "tabSaid"} & set(record), record
    sent = "\n".join(str(message.get("content")) for message in testing_provider.captured()[0])
    assert "waiting for input (declared: DEFAULT): wired from node sides" in sent
    assert "never-executed (declared: DEFAULT)" in sent and "Selections in" not in sent
    assert testing_provider.captured()[-1][0]["content"] == agent_text.section("skill-evals.md", "grader")

    settings = worker._settings()
    assert settings.SQLALCHEMY_DATABASE_URI == "sqlite://" and not hasattr(settings, "SQLALCHEMY_ENGINE_OPTIONS")
    for module in (skill_eval_runner, skill_eval_worker):
        body = ast.parse(Path(module.__file__).read_text(encoding="utf-8")).body
        imported = [ast.unparse(line) for line in body if isinstance(line, (ast.Import, ast.ImportFrom))]
        assert not [line for line in imported if "skill_eval_tab" in line or "playwright" in line], module.__name__
    monkeypatch.setattr(skill_eval_runner.shutil, "copytree", lambda *_args, **_more: None)
    for name in ("FLASK_SANDBOX_PORT", "CURIO_SANDBOX_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    workers = skill_eval_runner._Workers(1, tmp_path, types.SimpleNamespace(secrets=dict),
                                         types.SimpleNamespace(full_trigger_runs=False, hand=False))
    env = workers._env(tmp_path)
    workers.close()
    assert not {"CURIO_EVAL_SET", "CURIO_EVAL_PAGE", "FLASK_SANDBOX_PORT", "CURIO_SANDBOX_TOKEN"} & set(env)
    assert env["CURIO_LAUNCH_CWD"] == str(tmp_path)


# --- A visual run ---------------------------------------------------------------------


class Opened:
    """The tab of a visual worker, with no browser: its dataflow opens with
    every view drawn, unless the next of *faults* says why it does not, and
    its first *stuck* closes do not end."""

    def __init__(self, *faults, stuck: int = 0):
        self.faults, self.opened, self.closed, self.stuck = list(faults), [], [], stuck

    def open(self, project_id, token, nodes, views) -> dict:
        from utk_curio.tools.skill_eval_tab import Fault

        self.opened.append((project_id, token, dict(nodes), list(views)))
        fault = self.faults.pop(0) if self.faults else None
        if fault:
            raise Fault(fault)
        table = {"dataType": "dataframe", "path": "rows-1"}
        return {node: {"shown": True, "input": table if node == CHART else None, "output": {"code": "success"}}
                for node in nodes}

    def close(self, *, browser: bool = False) -> None:
        from utk_curio.tools.skill_eval_tab import Fault

        self.closed.append(browser)
        if len(self.closed) <= self.stuck:
            raise Fault("the tab did not answer in 20 s")

    def picture(self, path) -> list:
        return ["WebGPU: the device was lost"]


@pytest.fixture()
def visual(worker, monkeypatch):
    """The worker above as one of the visual set, its dataflow's run and its
    tab each a stand-in, on a scripted model that takes pictures."""
    from utk_curio.tools import skill_eval_worker

    made = skill_eval_worker.VisualWorker.__new__(skill_eval_worker.VisualWorker)
    made.__dict__.update(worker.__dict__)
    made.app, made.blind, made.tab = worker.client.application, False, Opened()
    monkeypatch.setattr(made, "_run_dataflow", lambda project_id: {"sides": "Sides", CHART: "Sides chart"})
    monkeypatch.setattr(skill_eval_worker, "SETTLE_S", 0)
    monkeypatch.setattr(skill_eval_worker, "POLL_S", 0)
    testing_provider.script_chat_capabilities(tools=True, pictures=True)
    return made


@pytest.fixture()
def drawn(monkeypatch):
    """A tab of the run's account is in its dataflow's room, and draws each picture asked of it at once."""
    from utk_curio.backend.app.agents.application import view_pictures
    from utk_curio.backend.tests.test_agents import test_view_picture_turns as turns

    monkeypatch.setattr(view_pictures.agents_room, "a_tab_of_the_asker", lambda project_id, loop_ctx: True)
    turns._drawn_at_once(monkeypatch)
    return turns.PNG


def test_a_visual_run_keeps_what_its_model_saw_and_what_its_dataflow_holds(visual, drawn, tmp_path):
    from utk_curio.backend.app.agents.domain import pictures

    selected = ({"node": CHART, "field": "side", "rows": 1, "keys": ["North"]},)
    task = _task(tmp_path, selected=selected)
    task = dataclasses.replace(task, context=dataclasses.replace(task.context, target="node", node=CHART))
    testing_provider.push_replies(LOOK, LOOK, "The north side.", calls._grade(task))
    record = visual.run(task)
    assert "error" not in record and (record["attempts"], record["takesPictures"]) == (1, True), record

    outputs = visual.results / task.path / "outputs"
    state = json.loads((outputs / "state.json").read_text(encoding="utf-8"))
    # The two looks gave one picture, which is kept once.
    assert [path.read_bytes() for path in (outputs / "pictures").iterdir()] == [drawn]
    assert pictures.png_size(drawn) is not None
    seen = {"node": CHART, "view": None, "row": None, "column": None, "at": None, "title": "Sides chart",
            "width": 150, "height": 110, "file": "pictures/01.png", "credit": None}
    assert state == {"selections": {}, "pictures": [seen, seen]}
    made = {"tool": "view.picture", "status": "ok"}
    assert json.loads((outputs / "calls.json").read_text(encoding="utf-8")) == [made, made]
    assert json.loads((outputs / "all-calls.json").read_text(encoding="utf-8")) == [
        {**made, "arguments": {"nodeId": CHART}}] * 2

    ((_project, token, nodes, views),) = visual.tab.opened
    assert visual.headers == {"Authorization": f"Bearer {token}"}
    assert (nodes, views) == ({"sides": "Sides", CHART: "Sides chart"}, [CHART])
    assert visual.tab.closed == [False], "the tab stayed open, or took its browser with it"
    # What the question came with: the chart as the tab holds it, and the person's selection there.
    sent = "\n".join(str(message.get("content")) for message in testing_provider.captured()[0])
    assert '"current_input":"dataframe from artifact rows-1 (declared: DEFAULT)"' in sent
    assert '"current_output":"success: unknown type (declared: DEFAULT)"' in sent
    assert "Selections in the user's views: " + json.dumps(selected, separators=(",", ":")) in sent


def _ends(worker, monkeypatch, run: dict) -> None:
    """The dataflow's run on the server ends as *run*."""
    from utk_curio.tools import skill_eval_worker

    asked = worker._json
    answers = {("POST", "runs"): (202, {"id": "run-1", "status": "queued"}), ("GET", "run-1"): (200, run)}
    monkeypatch.setattr(worker, "_json", lambda method, path, payload=None: answers.get(
        (method, path.rsplit("/", 1)[-1])) or asked(method, path, payload))
    monkeypatch.setattr(worker, "_run_dataflow",
                        types.MethodType(skill_eval_worker.VisualWorker._run_dataflow, worker))


def _step(node: str, status: str, said: str = "") -> dict:
    return {"nodeId": node, "label": node.title(), "status": status, "stderrTail": said}


def _look_at_the_photo(**asked) -> dict:
    """A call that looks at the photo the loader's one row names (:func:`_a_photo_in_its_row`)."""
    return calls._call("node.output.picture", {"nodeId": "sides", "row": 0, **asked})


def _a_photo_in_its_row(monkeypatch) -> None:
    """The loader's output holds one row, which names a photo and its street:
    what the sandbox and the photo's collection answer the tool that sees it,
    which does the rest itself."""
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.projects import output_reads

    def rows(read, match, max_bytes, *, account):
        if match["at"]:
            raise output_reads.MatchRefused(400, "no-row", "", {"count": 1})
        return {"count": 1, "row": 0, "cells": {
            "photo": "/api/datasets/data.you.photos/media/a100000000000000", "street": "Clark St"}}

    monkeypatch.setattr(output_reads, "node_output", lambda user, user_key, project_id, spec, node_id: (
        output_reads.NodeOutput(node_id, {"path": "photos", "dataType": "dataframe"}, "run", project_id)))
    monkeypatch.setattr(output_reads, "output_read", lambda user, project_id, file_name, *, sign_in: (
        output_reads.OutputRead(file_name, "a-session", None, last=True)))
    monkeypatch.setattr(output_reads, "output_rows", rows)
    photo = types.SimpleNamespace(row=types.SimpleNamespace(kind="image", relpath="a.jpg"), held="a.jpg", local=None)
    monkeypatch.setattr(media, "locate", lambda service, dataset_id, file_id, *, kept, to_draw: photo)


def _raises(failure: Exception):
    def fail(*_given, **_asked):
        raise failure

    return fail


def _the_server_draws_no_photo(monkeypatch) -> dict:
    """The server finds the photo and does not draw it; the look at it."""
    from utk_curio.backend.app.discovery.application import media

    _a_photo_in_its_row(monkeypatch)
    monkeypatch.setattr(media, "picture", _raises(
        media.DrawingUnavailable("a.jpg cannot be drawn now: the sandbox did not answer")))
    return _look_at_the_photo()


def _the_server_finds_no_photo(monkeypatch) -> dict:
    """The file the row names is not there; the look at it."""
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound

    _a_photo_in_its_row(monkeypatch)
    monkeypatch.setattr(media, "locate", _raises(ResourceNotFound("a.jpg is not there now")))
    return _look_at_the_photo()


def _no_sandbox_reads_the_row(monkeypatch) -> dict:
    """The sandbox does not answer the read of the row, which comes before the draw; the look at its photo."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.backend.app.projects import output_reads

    _a_photo_in_its_row(monkeypatch)
    monkeypatch.setattr(output_reads, "output_rows", _raises(
        SandboxTransportError({"message": "Could not reach the sandbox on /output-match."}, 502)))
    return _look_at_the_photo()


def _a_look_raises(monkeypatch) -> dict:
    """``view.picture`` raises before it asks a tab; the look at the chart."""
    from utk_curio.backend.app.agents.application import view_pictures

    monkeypatch.setattr(view_pictures, "_plan", _raises(RuntimeError("the room cannot be read")))
    return LOOK


def _a_read_raises(monkeypatch) -> dict:
    """``node.output.read`` raises; the call of it."""
    from utk_curio.backend.app.agents.application import tools

    monkeypatch.setattr(tools, "_execute_node_output_read", _raises(RuntimeError("the output cannot be read")))
    return calls._call("node.output.read", {"nodeId": "sides"})


#: What the test itself can fail at: how, and what the run's record says of it.
FAULTS = {
    "a node that failed": ({"status": "failed", "error": None, "steps": [
        _step("sides", "error", "KeyError: 'score'"), _step("chart", "skipped")]}, "Sides: KeyError: 'score'"),
    "a node only a browser runs": ({"status": "needs_canvas", "error": None, "steps": [
        _step("sides", "ok"), _step("shadows", "browser")]}, "Shadows: only a browser runs it"),
    "a run that was stopped": ({"status": "cancelled", "error": "", "steps": []}, "The run was cancelled."),
    "a view that did not draw": ("Sides chart did not draw in the tab: no rows", "no rows"),
    "a look no tab answered": (None, "the tab sent no picture: the person who asked has no tab open on this dataflow"),
    "a photo the server did not draw": (
        _the_server_draws_no_photo,
        "the server sent no picture: a.jpg cannot be drawn now: the sandbox did not answer"),
    "a photo the server did not find": (
        _the_server_finds_no_photo, "the server sent no file: a.jpg is not there now"),
    "a photo whose row no sandbox read": (
        _no_sandbox_reads_the_row, "the agent called node.output.picture, and the server answered tool failed: Could "
                                   "not reach the sandbox on /output-match."),
    "a look that raised": (
        _a_look_raises, "the agent called view.picture, and the server answered tool failed: the room cannot be read"),
    "a read that raised": (
        _a_read_raises,
        "the agent called node.output.read, and the server answered tool failed: the output cannot be read"),
}


@pytest.mark.parametrize("what", FAULTS)
def test_a_fault_of_the_test_is_tried_once_more_in_a_new_browser_and_is_never_graded(
        visual, tmp_path, monkeypatch, what):
    how, words = FAULTS[what]
    look = how(monkeypatch) if callable(how) else LOOK
    if isinstance(how, dict):
        _ends(visual, monkeypatch, how)
    elif isinstance(how, str):
        visual.tab = Opened(how, how)
    testing_provider.push_replies(look, "I could not see it.", look, "I could not see it.", "never asked")
    record = visual.run(_task(tmp_path))
    assert words in record["fault"], record
    assert record["error"] == f"a fault of the test, not of the model: {record['fault']}"
    assert (record["attempts"], len(record["failedAttempts"])) == (2, 1), record
    assert "grading" not in record and record["tabSaid"] == ["WebGPU: the device was lost"], record
    assert visual.tab.closed == [True, True], "a tab after a fault opened in the browser it failed in"


#: Looks at the same photo that their agent asks for wrong: how, and what the tool answers.
MISTAKEN = {
    "a row that is not there": ({"row": 3}, "no picture: the output has 1 rows, counted from 0, so it has no row 3"),
    "a time, which only a video has": ({"at": 2}, "no picture: a.jpg has no frame at 2: "),
    "a cell that names no file": ({"column": "street"}, "no file: the cell's text names no file"),
}


@pytest.mark.parametrize("what", MISTAKEN)
def test_a_photo_its_agent_asked_for_wrong_is_no_fault_though_its_answer_starts_the_same(
        visual, tmp_path, monkeypatch, what):
    """What the server failed to find or draw starts with "no file: " or "no
    picture: " too, so the words cannot tell the test's fault from the agent's
    miss."""
    asked, words = MISTAKEN[what]
    _a_photo_in_its_row(monkeypatch)
    task = _task(tmp_path)
    testing_provider.push_replies(_look_at_the_photo(**asked), "I could not see it.", calls._grade(task))
    record = visual.run(task)
    said = [str(message.get("content")) for messages in testing_provider.captured() for message in messages]
    assert any(words in text for text in said), said
    assert not {"error", "fault"} & set(record) and record["attempts"] == 1, record
    assert record["grading"]["summary"]["pass_rate"] == 1.0, record


def test_a_text_run_whose_tool_raised_is_graded_as_it_was(worker, tmp_path, monkeypatch):
    """No tab and no sandbox answers a text run, so a tool that raised there is
    what its agent worked with, as before."""
    read, task = _a_read_raises(monkeypatch), _task(tmp_path)
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(read, "I could not read it.", calls._grade(task))
    record = worker.run(task)
    said = [str(message.get("content")) for messages in testing_provider.captured() for message in messages]
    assert any("tool failed: the output cannot be read" in text for text in said), said
    assert not {"error", "fault"} & set(record) and record["attempts"] == 1, record
    assert record["grading"]["summary"]["pass_rate"] == 1.0, record


def test_a_run_whose_second_try_has_no_fault_is_graded(visual, drawn, tmp_path):
    visual.tab = Opened("the tab did not open")
    task = _task(tmp_path)
    testing_provider.push_replies(LOOK, "The north side.", calls._grade(task))
    record = visual.run(task)
    assert not {"error", "fault", "tabSaid"} & set(record), record
    assert record["attempts"] == 2 and record["grading"]["summary"]["pass_rate"] == 1.0, record
    assert visual.tab.closed == [True, False]


@pytest.mark.parametrize("times", [1, 2])
def test_what_a_run_left_that_cannot_be_read_is_a_fault_and_is_tried_once_more(
        visual, drawn, tmp_path, monkeypatch, times):
    state, broken = visual._state, []

    def _state(*given):
        if len(broken) < times:
            broken.append(given)
            raise OSError("the sandbox answered nothing")
        return state(*given)

    monkeypatch.setattr(visual, "_state", _state)
    task = _task(tmp_path)
    testing_provider.push_replies(*[LOOK, "The north side."] * 2, calls._grade(task))
    record = visual.run(task)
    said = "what the run left could not be read: OSError: the sandbox answered nothing"
    assert record["failedAttempts"] == [f"a fault of the test, not of the model: {said}"], record
    folder = visual.results / record["skill"] / record["key"]
    assert (folder / "run.json").is_file() and visual.tab.closed == [True, times == 2]
    if times == 2:
        assert record["fault"] == said and "grading" not in record and not (folder / "outputs/state.json").exists()
    else:
        assert not {"error", "fault"} & set(record) and record["grading"]["summary"]["pass_rate"] == 1.0, record
        assert len(json.loads((folder / "outputs/state.json").read_text(encoding="utf-8"))["pictures"]) == 1


def test_a_network_that_cannot_be_checked_again_is_a_fault_and_no_wrong_answer(visual, tmp_path):
    testing_provider.push_replies("Two walks do not join.", "Two walks do not join.", "never asked")
    record = visual.run(_task(tmp_path, network={"node": CHART, "tolerance": 3}))
    assert record.get("fault", "").startswith("the network could not be checked again: "), record
    assert record["attempts"] == 2 and "grading" not in record, record


def test_a_tab_that_does_not_close_is_a_fault_unless_its_run_was_an_error_already(visual, tmp_path, monkeypatch):
    visual.tab, task = Opened(stuck=1), _task(tmp_path)
    testing_provider.push_replies("The north side.", "The north side.", calls._grade(task))
    record = visual.run(task)
    assert record["failedAttempts"] == ["a fault of the test, not of the model: the tab did not answer in 20 s"], record
    assert not {"error", "fault"} & set(record) and record["grading"]["summary"]["pass_rate"] == 1.0, record

    def _broken(project_id):
        raise RuntimeError("no such dataflow")

    visual.tab = Opened(stuck=1)
    monkeypatch.setattr(visual, "_run_dataflow", _broken)
    record = visual.run(task)
    assert (record["error"], record["attempts"]) == ("RuntimeError: no such dataflow", 1), record
    assert "fault" not in record


def test_a_visual_runs_grader_is_not_told_that_nothing_ran(visual, tmp_path):
    """Its page says how to judge an answer about results the grader is not
    shown; its message is the text set's."""
    from utk_curio.backend.app.agents.domain import agent_text

    task = _task(tmp_path)
    testing_provider.push_replies("The north side.", calls._grade(task))
    assert "error" not in visual.run(task)
    system, message = testing_provider.captured()[-1]
    assert "Nothing ran" not in system["content"] and "had run and was open" in system["content"]
    assert system["content"] == agent_text.section("visual-evals.md", "grader")
    asked = agent_text.section("skill-evals.md", "grader-task").partition("{prompt}")[0]
    assert message["content"].startswith(f"{asked}{task.message}")


def test_a_visual_runs_grader_writes_its_evidence_before_its_verdict():
    """A model writes its reply in order: one that gave its verdict first went
    on to argue the other way under it, and the verdict stood."""
    from utk_curio.backend.app.agents.domain import agent_text

    page = agent_text.section("visual-evals.md", "grader")
    [entry] = agent_text.json_block(page, "visual-evals.md")["assertion_results"]
    assert list(entry) == ["text", "evidence", "passed"]
    assert "`passed` follows from the evidence you just wrote" in page


def test_a_blind_run_is_sent_no_picture_and_counts(visual, drawn, tmp_path):
    visual.blind = True
    testing_provider.script_chat_capabilities(tools=True)
    task = _task(tmp_path)
    testing_provider.push_replies(LOOK, "The chart holds a bar.", calls._grade(task))
    record = visual.run(task)
    assert "error" not in record and record["blind"] is True and "takesPictures" not in record, record
    outputs = visual.results / task.path / "outputs"
    assert not (outputs / "pictures").exists()
    assert json.loads((outputs / "state.json").read_text(encoding="utf-8"))["pictures"] == []


def test_a_visual_runs_chat_picks_the_skills_its_question_needs(visual, picking, tmp_path):  # noqa: F811 - a fixture
    """As the chat of a person who asks the same agent does. The skill it
    picks is its own choice, though a view would have handed it the same one."""
    task = _task(tmp_path)
    testing_provider.push_picks(SKILL)
    testing_provider.push_replies("The north side.", calls._grade(task))
    record = visual.run(task)
    assert "error" not in record and len(testing_provider.picks()) == 1, record
    assert (record["pickedSkills"], record["loadedSkills"], record["handedWithAView"]) == ([SKILL], [SKILL], []), record
    assert (record["held"], record["used"]) == ("listed", True) and record["pickSeconds"] >= 0, record
    assert f'<skill_content name="{SKILL}">' in testing_provider.captured()[0][0]["content"]


def test_a_capture_looks_at_every_view_and_asks_no_model(visual, drawn, tmp_path):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    found = skill_evals.read(_skill(tmp_path, _visual()), skill_evals.VISUAL)
    second = dataclasses.replace(found, cases=(*found.cases, dataclasses.replace(found.cases[0], id=2)))
    (task,) = skill_evals.captures([second])
    assert (task.key, task.assertions) == ("capture/flow-1/run-1", ())
    # The scripted provider has no reply to give: a request of it would be an error.
    record = visual.run(task)
    assert "error" not in record, record
    assert record["looks"] == [{"node": CHART, "name": "Sides chart", "view": None}]
    outputs = visual.results / task.path / "outputs"
    assert [path.name for path in (outputs / "pictures").iterdir()] == ["01.png"]
    assert testing_provider.captured() == []


def test_a_capture_asks_for_no_pick(visual, drawn, picking, tmp_path):  # noqa: F811 - a fixture
    """No model is asked anything, and each of its looks is a scripted turn,
    the first of which a pick would take."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    (task,) = skill_evals.captures([skill_evals.read(_skill(tmp_path, _visual()), skill_evals.VISUAL)])
    record = visual.run(task)
    assert "error" not in record and testing_provider.picks() == [], record
    assert (record["pickedSkills"], record["pickSeconds"]) == (None, None), record
    assert [path.name for path in (visual.results / task.path / "outputs" / "pictures").iterdir()] == ["01.png"]


def test_a_capture_looks_at_each_photo_a_check_asks_for_too(visual, drawn, tmp_path, monkeypatch):
    """A question about a photo is seen in the row that names it, which no view draws."""
    from PIL import Image

    from utk_curio.backend.app.agents.application import output_pictures
    from utk_curio.backend.app.agents.evaluation import skill_evals

    def _look(user_key, project_id, loop_ctx, plan, minted):
        photo, row = io.BytesIO(), plan.asked.row
        Image.new("RGB", (40, 30), (60 * row, 0, 0)).save(photo, "JPEG")
        return output_pictures._keep(user_key, project_id, loop_ctx, plan, photo.getvalue(), f"row {row}",
                                     ("the photo", "now"), minted, row=row)

    monkeypatch.setattr(output_pictures, "_look", _look)
    monkeypatch.setattr(visual, "_credit", lambda *_given: "Ana")
    file, asked = _visual(), ((["sides", CHART], 2), ("sides", 0), ("sides", 2))
    file["evals"] = [{**file["evals"][0], "id": number, "checks": [
        {"assertion": 1, "kind": "picture", "node": node, "row": row}]} for number, (node, row) in enumerate(asked, 1)]
    (task,) = skill_evals.captures([skill_evals.read(_skill(tmp_path, file), skill_evals.VISUAL)])
    assert task.photos == (("sides", 2), ("sides", 0))
    assert skill_evals.Task.from_dict(json.loads(json.dumps(task.as_dict()))) == task
    record = visual.run(task)
    assert "error" not in record, record
    assert record["looks"][1:] == [{"node": "sides", "name": "Sides", "row": row} for row in (2, 0)]
    state = json.loads((visual.results / task.path / "outputs" / "state.json").read_text(encoding="utf-8"))
    assert [(shown["node"], shown["row"], shown["file"]) for shown in state["pictures"]] == [
        (CHART, None, "pictures/01.png"), ("sides", 2, "pictures/02.jpg"), ("sides", 0, "pictures/03.jpg")]
    assert testing_provider.captured() == []


def test_a_capture_of_a_dataflow_that_draws_no_view_is_no_fault(visual, tmp_path):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    table = {"dataflow": {**FLOW["dataflow"], "nodes": FLOW["dataflow"]["nodes"][:1], "edges": []}}
    (task,) = skill_evals.captures([skill_evals.read(_skill(tmp_path, _visual(), table), skill_evals.VISUAL)])
    record = visual.run(task)
    assert not {"error", "fault"} & set(record) and (record["looks"], record["attempts"]) == ([], 1), record
    assert testing_provider.captured() == []


def test_each_worker_asks_a_model_once_whether_it_takes_pictures(app, monkeypatch):
    """A visual run's account is told what the account before it found; the
    text set asks as it did."""
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities, provider_config, providers
    from utk_curio.tools import skill_eval_worker

    asked = []
    monkeypatch.setattr(providers, "probe_pictures",
                        lambda config, usage_out=None: asked.append(config.model) or (True, "it read it", "read"))
    counts = {}
    for made in (skill_eval_worker.VisualWorker, skill_eval_worker.Worker):
        worker = made.__new__(made)
        # Each names its accounts after how many it made, and the two share this test's database.
        worker.app, worker.accounts = app, 10 * len(counts)
        asked.clear()
        for _ in range(3):
            worker._sign_in()
            config = provider_config.deployment_config(worker.user_key)
            assert chat_capabilities.picture_capability(config, worker.user_key).pictures is True
        counts[made.__name__] = len(asked)
    assert counts == {"VisualWorker": 1, "Worker": 3}


@pytest.fixture()
def started(app, tmp_path, monkeypatch):
    """A visual worker made as its process makes one, but for its app, which
    is this test's, its server and its tab."""
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.tools import skill_eval_tab, skill_eval_worker

    calls._taken_off_after(monkeypatch)
    monkeypatch.setattr(skill_eval_worker, "create_app", lambda settings: app)
    monkeypatch.setattr(skill_eval_tab, "serve", lambda app: "http://localhost:1")
    monkeypatch.setattr(skill_eval_tab, "Tab", lambda page, backend: Opened())
    made = []

    def _start():
        endpoint = skill_evals.Endpoint(base_url="http://llm.example.org/v1", api_key="k", model="looker")
        made.append(skill_eval_worker.VisualWorker(endpoint, tmp_path / "results", page="http://localhost:2"))
        return made[0]

    yield _start
    for worker in made:
        worker.context.pop()


#: What a model answers each time it is shown the picture trial's number, what
#: its runs then go by, and how many times it is asked.
SIGHT = {
    "it reads it": (["read"], True, 1),
    "it misreads it once": (["misread", "read"], True, 2),
    "it misreads it twice": (["misread", "misread", "read"], True, 3),
    "it misreads it each time": (["misread"] * 4, False, 3),
    "the endpoint refuses it": (["refused", "read"], False, 1),
}


@pytest.mark.parametrize("what", SIGHT)
def test_a_misread_picture_is_shown_again_before_a_worker_goes_by_it(started, monkeypatch, what):
    """Each later account is told what the first found, so one unlucky
    reading would leave a model out of every picture case of the worker."""
    from utk_curio.backend.app.agents.infrastructure import providers

    answers, takes, asked = SIGHT[what]
    trials = iter(answers)

    def probe(config, usage_out=None):
        cause = next(trials)
        return cause == "read", f"the picture was {cause}", cause

    monkeypatch.setattr(providers, "probe_pictures", probe)
    worker, believed = started(), []
    for _ in range(2):
        record: dict = {}
        with worker.app.app_context():
            worker._ready_pictures(types.SimpleNamespace(kind="task"), record)
        believed.append(record["takesPictures"])
        worker._sign_in()
    assert believed == [takes, takes]
    assert len(answers) - len(list(trials)) == asked


def test_a_model_that_cannot_say_whether_it_takes_pictures_is_an_error_and_no_fault(visual, tmp_path, monkeypatch):
    from utk_curio.backend.app.agents.infrastructure import chat_capabilities
    from utk_curio.tools import skill_eval_worker

    unknown = chat_capabilities.PictureCapability(False, chat_capabilities.SOURCE_UNKNOWN, "it did not answer")
    monkeypatch.setattr(chat_capabilities, "picture_capability", lambda config, user_key: unknown)
    monkeypatch.setattr(skill_eval_worker, "RETRY_WAITS_S", (0, 0))
    record = visual.run(_task(tmp_path))
    assert record["error"].endswith("the model did not say whether it takes pictures: it did not answer"), record
    assert not {"fault", "takesPictures"} & set(record) and record["attempts"] == 1, record


# --- What counts ----------------------------------------------------------------------


def test_a_model_that_takes_no_pictures_is_not_scored_on_the_cases_that_ask_for_one(tmp_path):
    """A blind run is: its model was treated as one that takes none."""
    from utk_curio.backend.app.agents.evaluation import benchmark, skill_evals

    file = _visual(checks=[{"assertion": 1, "kind": "picture", "node": CHART}])
    file["evals"].append({**_visual()["evals"][0], "id": 2})
    found = skill_evals.read(_skill(tmp_path, file), skill_evals.VISUAL)
    assert [case.id for skill in skill_evals.looking([found]) for case in skill.cases] == [1]

    def scored(**said) -> dict:
        folder = tmp_path / f"runs-{len(said)}-{said.get('takesPictures')}"
        for case in (1, 2):
            run = folder / "street-trees" / f"eval-{case}" / "with_skill" / "run-1"
            run.mkdir(parents=True)
            (run / "run.json").write_text(json.dumps({
                "kind": "task", "skill": "street-trees", "case": case, "condition": "with_skill", "run": 1,
                "grading": {"assertion_results": [{"passed": True}], "summary": {"pass_rate": 1.0}}, **said,
            }), encoding="utf-8")
        return benchmark.score(folder, {"street-trees": found})

    # Case 1's check finds no picture sent, whatever the grader said.
    assert scored(takesPictures=True)["cases"].keys() == {"street-trees/1", "street-trees/2"}
    unseen = scored(takesPictures=False)
    assert (list(unseen["cases"]), unseen["unseen"]) == (["street-trees/2"], ["street-trees/1"])
    blind = scored(blind=True)
    assert blind["cases"]["street-trees/1"]["with_skill"] == [0.0] and "unseen" not in blind


# --- The tab --------------------------------------------------------------------------


def test_a_tab_is_open_once_its_room_its_nodes_and_its_views_are_there():
    from utk_curio.tools import skill_eval_tab

    def canvas(role="owner", bound=True, chart="success", **more) -> dict:
        return {"role": role, "bound": bound, "nodes": {
            "sides": {"shown": True, "output": {}}, CHART: {"shown": True, "output": {"code": chart}}, **more}}

    names = {"sides": "Sides", CHART: "Sides chart"}
    waits = {what: skill_eval_tab._waits_for(shown, names, [CHART]) for what, shown in {
        "no page yet": None, "no nodes yet": {"role": None, "bound": False, "nodes": {}},
        "no room yet": canvas(role=None), "no doc yet": canvas(bound=False), "a view drawing": canvas(chart="exec"),
        "open": canvas()}.items()}
    assert waits == {
        "no page yet": "its page to load", "no nodes yet": "Sides, Sides chart on its canvas",
        "no room yet": "the dataflow's room to name it the owner's",
        "no doc yet": "the dataflow's room to name it the owner's", "a view drawing": "Sides chart to draw",
        "open": None}
    failed = canvas(**{CHART: {"shown": True, "output": {"code": "error", "content": "no rows"}}})
    with pytest.raises(skill_eval_tab.Fault, match="Sides chart did not draw in the tab: no rows"):
        skill_eval_tab._waits_for(failed, names, [CHART])


@pytest.fixture()
def chrome(monkeypatch):
    """Playwright with no browser behind it: a page holds the one node *n*,
    drawn, at once. ``stuck`` names the call of the first browser that does
    not come back, and ``started`` holds the environment each driver started
    with."""
    canvas = {"role": "owner", "bound": True, "nodes": {"n": {"shown": True, "output": {"code": "success"}}}}
    state = types.SimpleNamespace(stuck=None, started=[], over=threading.Event())

    def start():
        state.started.append(dict(os.environ))
        stuck = state.stuck if len(state.started) == 1 else None
        playwright = mock.MagicMock()
        context = playwright.chromium.launch.return_value.new_context.return_value
        page = context.new_page.return_value
        page.evaluate.side_effect = lambda *_: canvas if stuck != "evaluate" else state.over.wait(20)
        context.close.side_effect = lambda: None if stuck != "close" else state.over.wait(20)
        return playwright

    api = types.ModuleType("playwright.sync_api")
    api.Error, api.sync_playwright = type("Error", (Exception,), {}), lambda: types.SimpleNamespace(start=start)
    monkeypatch.setitem(sys.modules, api.__name__, api)
    yield state
    state.over.set()


@pytest.mark.parametrize("stuck", ["evaluate", "close"])
def test_a_browser_that_does_not_answer_ends_as_a_fault_and_the_next_tab_opens_in_another(chrome, monkeypatch, stuck):
    from utk_curio.tools import skill_eval_tab

    for limit in ("LAUNCHES_S", "OPENS_S", "ENDS_S"):
        monkeypatch.setattr(skill_eval_tab, limit, 1, raising=False)
    chrome.stuck, tab = stuck, skill_eval_tab.Tab("http://localhost:1", "http://localhost:2")

    def opened() -> dict:
        return tab.open("flow", "token", {"n": "Node"}, ["n"])

    with pytest.raises(skill_eval_tab.Fault, match="the tab did not answer in "):
        opened()
        tab.close()
    assert opened()["n"]["output"] == {"code": "success"} and len(chrome.started) == 2
    tab.close(browser=True)


def test_a_browser_starts_without_the_endpoint_and_its_key(chrome, monkeypatch):
    from utk_curio.tools import skill_eval_tab

    monkeypatch.setenv("CURIO_EVAL_BASE_URL", "https://llm.example.org/v1")
    monkeypatch.setenv("CURIO_EVAL_API_KEY", "k")
    tab = skill_eval_tab.Tab("http://localhost:1", "http://localhost:2")
    tab.open("flow", "token", {"n": "Node"}, ["n"])
    tab.close(browser=True)
    (held,) = chrome.started
    assert "PATH" in held and not {"CURIO_EVAL_BASE_URL", "CURIO_EVAL_API_KEY"} & set(held)


def test_only_an_adapter_that_draws_on_a_gpu_is_a_real_one():
    from utk_curio.tools import skill_eval_tab

    gpu = {"info": "nvidia ada-lovelace", "fallback": False, "gives": True}
    assert skill_eval_tab.no_real_gpu(gpu) is None
    others = (None, {**gpu, "fallback": True}, {**gpu, "info": "google SwiftShader"}, {**gpu, "gives": False})
    assert all(skill_eval_tab.no_real_gpu(adapter) for adapter in others)

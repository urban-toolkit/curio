"""The skill evaluations measure the pick of a message's skills, as the chat's own choice.

A person's message has the chat's model pick the skills it needs before the
turn's first round (``application/skill_picks.py``), and so has each run of
``agent_eval.py skills`` (``skill_eval_worker``). A skill a run's chat picked
counts as one it loaded with skill.read: a trigger run triggered, and stops
there; a run with the skill used it. The half without the skill is offered a
list that lacks it. A pick that gave no answer, or that a request too long
for its model left out before any round read it, counts as none. The visual
set's chats are asked for no pick.

Each run is the worker's own (``Worker.run``, its seams installed as a
worker's are), on the scripted provider, whose picks a test scripts
(``testing_provider.push_picks``), or on a stand-in for an OpenAI-compatible
endpoint's model, for what a pick's call adds to a run's record.
"""

from __future__ import annotations

import dataclasses
import json

import pytest

from utk_curio.backend.app.agents.application import skill_picks
from utk_curio.backend.app.agents.domain import agent_text, skills
from utk_curio.backend.app.agents.evaluation import benchmark, skill_evals
from utk_curio.backend.app.agents.infrastructure import providers, testing_provider
from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import scripted  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_skill_picks import _asked_of, picking  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_turn_until_answer import TOO_LONG

#: The skill the runs measure, which the Dataflow Builder's chat lists.
SKILL = "scenarios"


@pytest.fixture()
def worker(client, user_and_token, tmp_path, monkeypatch, picking):  # noqa: F811 - the fixture above
    """A worker on this test's app whose chats ask for picks, and which knows
    the measured skill's folder, so it looks for its text in what it sent."""
    made = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    made.folders = {SKILL: skills.skills_dir() / SKILL}
    return made


def _query(**more) -> skill_evals.Task:
    """A run of a query that should trigger the skill."""
    return dataclasses.replace(
        calls._task(), **{"kind": skill_evals.TRIGGER, "key": "triggers/q01/run-1", "case": None, "query": 1,
                          "should_trigger": True, "expected_output": None, "assertions": (), **more})


def _counted(record: dict) -> tuple:
    """What a run's record says of the skill: what was picked, what was
    loaded, and whether it loaded, held and used it."""
    assert "error" not in record, record
    return record["pickedSkills"], record["loadedSkills"], record["loaded"], record["held"], record["used"]


def test_a_trigger_run_whose_chat_picks_the_skill_triggers_and_stops_there(worker, scripted):  # noqa: F811
    testing_provider.push_picks(f"widgets\n{SKILL}")
    testing_provider.push_reply("Not asked for.")
    record = worker.run(_query())
    assert _counted(record) == (["widgets", SKILL], ["widgets", SKILL], True, "listed", True)
    assert (record["triggered"], record["stoppedEarly"]) == (True, True)
    assert testing_provider.captured() == [], "the run went on past its pick"
    row = skill_evals.trigger_results(
        skill_evals.SkillEvals(name=SKILL, folder=worker.folders[SKILL], cases=(), context=_query().context,
                               queries=(skill_evals.Query(index=1, query=_query().message, should_trigger=True),)),
        [record])[0]
    assert (row["triggers"], row["runs"], row["passed"]) == (1, 1, True), row


def test_a_trigger_run_that_may_finish_goes_on_with_the_skill_it_picked(worker, scripted):  # noqa: F811
    """``--full-trigger-runs``: the system turn then holds the skill's text by
    the pick, which hands the chat nothing it did not choose."""
    worker.stop_early = False
    testing_provider.push_picks(SKILL)
    testing_provider.push_reply("Done.")
    record = worker.run(_query())
    assert _counted(record) == ([SKILL], [SKILL], True, "listed", True)
    assert (record["triggered"], record["stoppedEarly"]) == (True, False)
    ((system, *_),) = testing_provider.captured()
    assert f'<skill_content name="{SKILL}">' in system["content"]


@pytest.mark.parametrize("answer, picked", [
    pytest.param("widgets", ["widgets"], id="another skill"),
    pytest.param("none", [], id="none"),
    pytest.param("The message needs scenarios.", None, id="no answer"),
])
def test_a_trigger_run_whose_pick_leaves_the_skill_out_goes_on_and_may_still_load_it(
        worker, scripted, answer, picked):  # noqa: F811
    testing_provider.push_picks(answer)
    testing_provider.push_reply("Done.")
    record = worker.run(_query())
    assert _counted(record) == (picked, picked or [], False, "listed", False)
    assert (record["triggered"], record["stoppedEarly"]) == (False, False)

    testing_provider.reset()
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_picks(answer)
    testing_provider.push_reply(calls._call("skill.read", {"name": SKILL}))
    record = worker.run(_query(key="triggers/q01/run-2", run=2))
    assert _counted(record) == (picked, [*(picked or []), SKILL], True, "listed", True)
    assert (record["triggered"], record["stoppedEarly"]) == (True, True)


def test_a_test_cases_run_whose_chat_picks_the_skill_used_it(worker, scripted):  # noqa: F811
    task = calls._task()
    testing_provider.push_picks(SKILL)
    testing_provider.push_replies("Done.", calls._grade(task))
    assert _counted(worker.run(task)) == ([SKILL], [SKILL], True, "listed", True)
    reach = benchmark.score(worker.results, {})["overall"]["reach"]
    assert (reach["count"], reach["of"]) == (1, 1), reach


def test_the_half_without_the_skill_is_offered_a_list_that_lacks_it(worker, scripted):  # noqa: F811
    """Its pick names the skill all the same, which picks nothing."""
    task = dataclasses.replace(calls._task(), condition=skill_evals.WITHOUT_SKILL, key="eval-2/without_skill/run-1")
    testing_provider.push_picks(SKILL)
    testing_provider.push_replies("Done.", calls._grade(task))
    record = worker.run(task)
    ((offered, message),) = [_asked_of(request) for request in testing_provider.picks()]
    assert message == task.message and offered and SKILL not in offered
    assert _counted(record) == (None, [], False, None, False)


@pytest.mark.parametrize("read", [False, True], ids=["before any round", "after a round"])
def test_a_picked_skill_left_out_of_a_request_too_long_counts_only_once_a_round_read_it(
        worker, scripted, read):  # noqa: F811
    """The model's server refuses the turn's request as too long, and the
    turn goes on without the skills it picked (``turn_loop``)."""
    task = calls._task()
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_picks(SKILL)
    first = [calls._call("dataflow.read", {})] if read else []
    testing_provider.push_replies(*first, TOO_LONG, "Done.", calls._grade(task))
    record = worker.run(task)
    assert _counted(record) == ([SKILL], [SKILL] if read else [], read, "listed", read)
    assert testing_provider.pending() == 0


def test_the_visual_sets_chats_are_asked_for_no_pick(worker, scripted):  # noqa: F811
    from utk_curio.tools import skill_eval_worker

    assert skill_eval_worker.Worker.picks and not skill_eval_worker.VisualWorker.picks
    worker.picks = skill_eval_worker.VisualWorker.picks
    task = calls._task()
    testing_provider.push_replies("Done.", calls._grade(task))
    assert _counted(worker.run(task)) == (None, [], False, "listed", False)
    assert testing_provider.picks() == []


def test_a_picks_call_and_its_tokens_are_the_runs(client, user_and_token, tmp_path, monkeypatch, picking):  # noqa: F811
    """On an OpenAI-compatible endpoint: the pick is the first of the run's
    model calls, with its output limit, and its tokens are among the run's."""
    task = calls._task()
    grader = agent_text.section("skill-evals.md", "grader")

    def answer(config, messages, max_output_tokens=None, usage_out=None, *, tools=None, tool_choice="auto",
               reply_schema=None, thinking_tokens=None):
        if max_output_tokens == skill_picks.PICK_MAX_OUTPUT_TOKENS:
            usage_out.update(inputTokens=900, outputTokens=5)
            return providers.ChatTurn(SKILL, output_limit=max_output_tokens + thinking_tokens, thinking=True)
        if messages[0]["content"] == grader:
            return providers.ChatTurn(calls._grade(task))
        usage_out.update(inputTokens=100, outputTokens=20)
        return providers.ChatTurn("Done.")

    monkeypatch.setattr(providers, "run_chat_turn", answer)
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    record = worker.run(task)
    assert _counted(record) == ([SKILL], [SKILL], True, "listed", True)
    assert record["calls"] == 2
    assert record["modelCalls"] == [
        {"outputTokens": 5, "outputLimit": skill_picks.PICK_MAX_OUTPUT_TOKENS + skill_picks.PICK_THINKING_TOKENS,
         "thinking": True}, {"outputTokens": 20}]
    assert (record["timing"]["input_tokens"], record["timing"]["output_tokens"]) == (1000, 25)
    kept = json.loads((worker.results / task.path / "run.json").read_text(encoding="utf-8"))
    assert kept["pickedSkills"] == [SKILL]

"""Rows a person describes, and names no source of, are made in a node's code; facts of the real world never are.

Four whole builds of 01-01 stopped at their loading node. Asked to "make me
three city-block-sized squares ... each carrying a numeric value", the
Dataflow Builder planned a data-loading node whose goal said nothing of rows
to make, so its Dataset Finder searched for them, found nothing, and the build
stopped there. Eight others, whose goal said "synthetic", worked.

- The Dataflow Builder is told to write that word in the node's intent, as is
  the text of each tool that takes a node's goal, and a plan's result says
  where the rows of each data-loading node it added come from, as a Solve will
  find it: a plan that left the word out is put right by the next one.
- A goal that asks for made-up rows asks for its own node alone. Beside it,
  "Chicago's population by ward", which no search finds, stops and asks. On
  main it got three rounds, and passed with invented rows.
- The words that ask for made-up rows are as they were: no verb was added.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.app.agents.application import source_grounding as sg
from utk_curio.backend.app.agents.application.turns import grounding
from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests._support.plan_answers import PLAN_RESULT, after_the_plan
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import CA, DL, _a_dataset, _Harness, _reads
from utk_curio.backend.tests.test_agents.test_finder_found_nothing import EMPTY, FOUND_NOTHING, INVENTED

#: What the builds asked for: rows described, and no source named.
DESCRIBED = (
    "Make me three city-block-sized squares laid out around the Chicago Loop as polygons in a loading step, "
    "each carrying a numeric value, and render them on an Autark map coloured by that value.",
    "Generate a small geographic frame in which every row carries a picture as well as a location and a score.",
    "Load two small nine-row tables of the same letters with different numbers, feed both into one step.",
)
#: Facts of the real world, however few their rows.
FACTS = "Chicago's population by ward"

#: Two loaders: rows the person described, whose intent says so, and facts
#: that no search finds.
SQUARES_AND_WARDS = {
    "goal": "set three squares beside the wards",
    "nodes": [
        {"ref": "squares", "nodeType": DL, "title": "Three squares",
         "intent": "Synthetic: three squares of a city block each, with a value"},
        {"ref": "wards", "nodeType": DL, "title": "Ward population", "intent": FACTS},
        {"ref": "both", "nodeType": CA, "title": "Both", "intent": "set the squares beside the wards"},
    ],
    "edges": [{"from": "squares", "to": "both"}, {"from": "wards", "to": "both"}],
}


def _one_loader(title: str, intent: str) -> dict:
    """A plan of one loader, and a step that reads it."""
    return {
        "goal": "look at a few rows",
        "nodes": [{"ref": "load", "nodeType": DL, "title": title, "intent": intent},
                  {"ref": "stats", "nodeType": CA, "title": "Stats", "intent": "count the rows"}],
        "edges": [{"from": "load", "to": "stats"}],
    }


def _plan_result(h) -> str:
    """The result of the last plan that landed, as the model was handed it."""
    return [str(call) for call in h.model_calls if str(call).startswith(PLAN_RESULT)][-1]


def _sentence(text: str, words: str) -> str:
    """The sentence of *text* that holds *words*, or ""."""
    return next((s for s in re.split(r"(?<=[.!?])\s+", text) if words in s), "")


class TestTheDataflowBuilderIsToldWhatToWrite:
    def test_each_intent_it_is_shown_is_read_as_an_ask_for_made_up_rows(self):
        """The examples of its instruction are intents a Solve takes as an ask
        for made-up rows, so a plan that copies one builds its loader."""
        instruction = builtin.read_prompt_text("agent.curio.dataflow-builder@1", "instruction")
        shown = re.findall(r'"(Synthetic: [^"]+)"', instruction)
        assert len(shown) >= 2, "the Builder is shown no intent of a node whose rows its code makes"
        for intent in shown:
            node = {"id": "n1", "goal": f"A few rows: {intent}"}
            assert grounding._node_grounded_literal(node, sg.GroundingContext()), intent
        # The word goes in the node's intent alone: the plan's goal becomes the
        # dataflow's, which speaks for each of its loaders.
        assert "never in the plan's goal" in _sentence(instruction, "in the node's intent alone")

    def test_facts_of_the_real_world_are_never_called_synthetic(self):
        instruction = builtin.read_prompt_text("agent.curio.dataflow-builder@1", "instruction")
        told = _sentence(instruction, FACTS)
        assert "never synthetic" in told and "however few their rows" in told, told
        assert not sg.synthetic_requested([FACTS])

    @pytest.mark.parametrize("told", ["never synthetic", "real data, not synthetic", "no synthetic rows"])
    def test_a_goal_that_repeats_it_of_its_facts_asks_for_none(self, told):
        """A guard: a planner may write of real rows what it is told of them."""
        assert not sg.synthetic_requested([f"{FACTS}: {told}"])

    def test_the_tools_that_take_a_nodes_goal_say_so_too(self):
        from utk_curio.backend.app.agents.application import tools

        for tool_id, parameter in (("dataflow.plan.write", "nodes.intent"), ("node.create", "goal")):
            told = tools.tool_text(tool_id).parameters[parameter]
            assert "it says synthetic where its code makes the rows up" in told, (tool_id, told)


@pytest.mark.parametrize("asked", DESCRIBED)
def test_no_verb_alone_asks_for_made_up_rows(asked):
    """A guard, which passes on main: a request that only says make, generate
    or load is no ask for made-up rows by its words, since one for real data
    says the same. The Builder, which reads the whole request, says it in the
    node's intent."""
    assert not sg.synthetic_requested([asked])


class TestAPlansResultSaysWhereItsRowsComeFrom:
    def test_it_names_each_loaders_source_or_says_that_it_will_be_searched_for(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, plan=SQUARES_AND_WARDS)
        result = _plan_result(h)
        squares, wards = h.loaders
        assert "'Three squares': synthetic data (the goal asks for it)" in result, result
        assert "'Ward population': nothing says yet, so its Dataset Finder searches for real data" in result, result
        # The node searched for is the one it says to look at again, by the id
        # a plan removes it by, with both ways on.
        told = _sentence(result, "the word synthetic in its intent")
        assert wards in told and squares not in told, result
        assert "leave the node as it is" in _sentence(result, "facts of the real world"), result

    def test_a_loader_whose_source_is_known_is_not_looked_at_again(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        _a_dataset(user, "Gauge readings")
        h = _Harness(client, user, token, monkeypatch, plan=_one_loader("Gauges", "Load the Gauge readings"))
        result = _plan_result(h)
        assert "'Gauges': the Data Catalog's 'Gauge readings'" in result, result
        assert "the word synthetic in its intent" not in result, result

    def test_the_next_plan_puts_right_the_loader_that_was_to_be_searched_for(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """As the builds' planner could not: its plan left the word out, the
        result says so by the node's id, and the next plan removes that node
        and adds it again. Its Solve makes the rows, and asks no Finder."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=INVENTED,
                     plan=_one_loader("Three squares", "three squares of a city block each, with a value"))
        assert h.load in _sentence(_plan_result(h), "the word synthetic in its intent"), _plan_result(h)
        again = {
            "goal": "make the squares",
            "removeNodes": [h.load],
            "nodes": [{"ref": "squares", "nodeType": DL, "title": "Three squares",
                       "intent": "Synthetic: three squares of a city block each, with a value"}],
            "edges": [{"from": "squares", "to": h.stats}],
        }
        answer = providers.run_chat_turn

        def _plans_again(config, messages, **kwargs):
            frame = messages[-1].get("content") or ""
            others = after_the_plan(messages) or "[delegated task" in frame or (
                messages[0].get("content") == titles.title_prompt())
            if others:
                return answer(config, messages, **kwargs)
            return "Again.\n```curio.v1\n" + json.dumps({"dataflowPlan": again}) + "\n```"

        monkeypatch.setattr(providers, "run_chat_turn", _plans_again)
        r = client.post(f"/api/agents/projects/{h.pid}/attachments/{h.att}/run", json={"message": "put it right"},
                        headers=_auth(token))
        assert routes_proposals._landed_plan(r.get_json())["kind"] == "plan"
        squares = h.ref_ids()["squares"]
        h.loaders = [squares]
        assert "'Three squares': synthetic data (the goal asks for it)" in _plan_result(h), _plan_result(h)
        assert "the word synthetic in its intent" not in _plan_result(h), _plan_result(h)
        body = h.solve()
        assert body["results"][squares]["status"] == "solved", body["results"]
        assert h.discover_calls == [] and h.node_content(squares) == INVENTED[0]

    def test_a_plan_lands_when_its_sources_cannot_be_read(self, client, user_and_token, tmp_curio, monkeypatch):
        """A guard: the plan is on the canvas by then, so its result never
        fails for it."""
        def _unreadable(*args, **kwargs):
            raise RuntimeError("the store is closed")

        monkeypatch.setattr(grounding, "planned_sources", _unreadable, raising=False)
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, plan=SQUARES_AND_WARDS)
        assert "the plan added 3 nodes and 2 connections" in _plan_result(h), _plan_result(h)
        assert "Topology: acyclic." in _plan_result(h), _plan_result(h)


class TestAGoalAsksForItsOwnNodeAlone:
    @pytest.mark.parametrize("path", ["solve", "build"])
    def test_facts_no_search_finds_stop_and_ask_beside_rows_that_are_made(
        self, client, user_and_token, tmp_curio, monkeypatch, path,
    ):
        """The squares are made, and the wards, whose Finder finds nothing,
        run no round and wait for the person, on a Solve of the plan, where
        main made their rows up too, and on Build & validate, a guard."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, plan=SQUARES_AND_WARDS, discover_replies=[EMPTY],
                     dl_replies=INVENTED)
        squares, wards = h.loaders
        if path == "solve":
            results = h.solve()["results"]
            assert results[squares]["status"] == "solved", results
            assert (results[wards].get("status"), results[wards].get("reason")) == (
                "pending", f"awaiting a source: {FOUND_NOTHING}"), results
        else:
            done = h.simulate("auto")[-1][1]
            reason = done.get("reason") or {}
            assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
            assert reason.get("message") == f"Ward population needs a source: {FOUND_NOTHING}", reason
        assert h.node_content(squares) in INVENTED
        assert h.node_content(wards) == ""
        assert (len(h.discover_calls), len(h.dl_calls)) == (1, 1), (len(h.discover_calls), len(h.dl_calls))

    @pytest.mark.parametrize("handed", ["extra_texts", "request_texts"])
    def test_a_solves_one_base_answers_for_each_loader_by_its_own_goal(self, app, tmp_curio, handed):
        """A Solve makes one base for all its nodes. Each round, and the check
        of content written without running it, names its own node's goal."""
        nodes = {n["ref"]: {"id": n["ref"], "type": n["nodeType"], "goal": f"{n['title']}: {n['intent']}"}
                 for n in SQUARES_AND_WARDS["nodes"]}
        spec = {"dataflow": {"nodes": list(nodes.values()), "edges": [], "name": "p",
                             "task": SQUARES_AND_WARDS["goal"]}}
        with app.test_request_context():
            base = grounding._solve_grounding_base("4242", "p-described", spec, nodes, list(nodes))
            asked = {
                ref: grounding._grounding_context(
                    "4242", "p-described", {}, node_type=DL, base=base, is_data_loading=True,
                    **{handed: (nodes[ref]["goal"],)},
                ).synthetic_requested
                for ref in ("squares", "wards")
            }
        assert asked == {"squares": True, "wards": False}

    def test_the_dataflows_own_goal_still_asks_for_each_of_its_loaders(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A guard: a person whose dataflow is about made-up data says it
        once, in its goal."""
        user, token = user_and_token
        plan = {**_one_loader("Squares", "three squares"), "goal": "try the map with synthetic data"}
        h = _Harness(client, user, token, monkeypatch, plan=plan, discover_replies=[EMPTY], dl_replies=INVENTED)
        assert h.solve()["results"][h.load]["status"] == "solved"
        assert h.discover_calls == []


def test_a_loader_reads_the_dataset_its_goal_names_beside_rows_that_are_made(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """A guard: made-up rows on one node leave the other's dataset its source."""
    user, token = user_and_token
    dataset_id = _a_dataset(user, "Gauge readings")
    plan = json.loads(json.dumps(SQUARES_AND_WARDS))
    plan["nodes"][1].update(title="Gauges", intent="Load the Gauge readings")
    h = _Harness(client, user, token, monkeypatch, plan=plan, dl_replies=[_reads(dataset_id)])
    results = h.solve()["results"]
    gauges = h.loaders[1]
    assert results[gauges]["status"] == "solved", results
    assert h.node_content(gauges) == _reads(dataset_id) and h.discover_calls == []

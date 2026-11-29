"""Step 5.12 of the agent chat plan: a plan whose nodes share a title is refused, naming it.

The dev check of 0.17.448 (ci-reports/merges-dev-1129, side finding 2): the
Dataflow Builder's plan named both a count and the chart of it "Stables per
operator", and it landed. Its card's rows, and the row of the connection
between them ("Stables per operator after Stables per operator"), could not
be told apart, nor could the two nodes on the canvas.

The plan's check now refuses such a plan with a message to the agent that
names the shared title, as a correction round, so it renames them. The
copies a scenario's duplicate adds share their originals' titles, and the
plan's card names each with its scenario: they are no shared title.

Each refusal below fails at its own assertion on 242487a5c4, where the plan
parses and lands; the guards pass there.

The review of #1666 (round 2):
- Two nodes of one title in different scenarios are told apart, by the
  scenario the card names each with: the plan's check takes them, as it takes
  a duplicate's copies. Within one scenario, or outside any, they are refused.
  Every shipped SCOUT example has such twins, and its Builder is taught them.
- A new node titled as a node the dataflow keeps, in the same scenario or in
  none, is refused too, unless the plan removes that node, as a plan that
  replaces a node does.
- No shipped example titles two nodes alike outside their scenarios: park
  shade's two pairs of change maps are named for their scenario now.

Each of round 2's new checks fails at its own assertion on 370eefe303, the
PR's first head; its guards pass there.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.projects.services import _user_dir_key
# A Test class imported by name would be collected, and run, here again.
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals

CA = "curio.builtin/python-computation"
#: The dev check's plan: a loader, a count of the stables per operator, and
#: a chart of the count, named like the count.
DEV_TITLES = ("Chicago unicorn stables", "Stables per operator", "Stables per operator")


def _plan(*titles: str, **extra) -> dict:
    """A chain of one node per title, each feeding the next."""
    refs = [f"n{index}" for index in range(len(titles))]
    plan = {
        "goal": "count Chicago's unicorn stables per operator and chart the count",
        "nodes": [
            {"ref": ref, "nodeType": CA, "title": title, "intent": f"step {index + 1}"}
            for index, (ref, title) in enumerate(zip(refs, titles))
        ],
        "edges": [{"from": a, "to": b} for a, b in zip(refs, refs[1:])],
    }
    plan.update(extra)
    return plan


def _parse(plan: dict):
    return content.parse_dataflow_plan_verbose(copy.deepcopy(plan))


def _tail(plan: dict) -> str:
    return "Here is the plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"


class TestTheCheckNamesTheSharedTitle:
    def test_a_plan_whose_nodes_share_a_title_is_refused_naming_it(self):
        plan, errors = _parse(_plan(*DEV_TITLES))
        assert plan is None, plan
        (error,) = errors
        # It names the title and both nodes that hold it, so the agent knows
        # which to rename.
        assert "'Stables per operator'" in error and "nodes[2]" in error and "nodes[1]" in error, error

    def test_titles_that_differ_only_in_case_and_spaces_read_alike(self):
        plan, errors = _parse(_plan("Load stables", "Stables per operator", "stables  per Operator"))
        assert plan is None, plan
        (error,) = errors
        assert "'stables  per Operator'" in error and "nodes[1]" in error, error

    def test_a_plan_whose_titles_differ_parses(self):
        plan, errors = _parse(_plan("Chicago unicorn stables", "Stables per operator", "Stables per operator chart"))
        assert errors == [] and plan is not None

    def test_the_copies_a_duplicate_adds_keep_their_originals_titles(self):
        """A scenario's duplicate copies nodes under their own titles: the
        copies are named on the card with their scenario, so they share no
        title the check refuses."""
        plan, errors = _parse(_plan("Buildings", "Shadows", scenarios=[
            {"name": "Real heights", "nodes": ["n1"]},
            {"name": "Twice as tall", "duplicateOf": "Real heights", "copies": {"n1": "n1_tall"}},
        ]))
        assert errors == [], errors
        assert [n["title"] for n in plan["nodes"]] == ["Buildings", "Shadows", "Shadows"]

    def test_twins_in_different_scenarios_parse(self):
        """The shape every shipped SCOUT example holds, and a duplicate
        cannot write when one scenario has a node the other lacks: each
        scenario a selection of its own nodes, titled alike. The card names
        each with its scenario. Review of #1666, finding 1."""
        plan, errors = _parse(_plan(
            "Buildings", "Shadow over the ground", "Shadow map",
            "Towers removed", "Shadow over the ground", "Shadow map",
            scenarios=[
                {"name": "Existing", "nodes": ["n1", "n2"]},
                {"name": "Towers removed", "nodes": ["n3", "n4", "n5"]},
            ],
        ))
        assert errors == [], errors
        assert plan is not None

    def test_a_node_in_a_scenario_and_one_in_none_are_told_apart(self):
        plan, errors = _parse(_plan("Buildings", "Shadow map", "Shadow map", scenarios=[
            {"name": "Existing", "nodes": ["n1"]},
        ]))
        assert errors == [], errors
        assert plan is not None

    def test_twins_within_one_scenario_are_refused(self):
        plan, errors = _parse(_plan("Buildings", "Shadow map", "Shadow map", scenarios=[
            {"name": "Existing", "nodes": ["n1", "n2"]},
        ]))
        assert plan is None, plan
        assert len(errors) == 1 and "'Shadow map'" in errors[0] and "nodes[1]" in errors[0], errors


def _existing_titles(user, project_id: str, titles: dict) -> None:
    """Give the dataflow's nodes, by id, the *titles*, through its one writer."""
    key = _user_dir_key(user)
    with projects_storage.spec_write_lock(key, project_id):
        live = dataflow_docs.live(key, project_id)
        for node in live["dataflow"]["nodes"]:
            if node["id"] in titles:
                node["title"] = titles[node["id"]]
        dataflow_docs.write(key, project_id, live, dataflow_docs.person(key, "edit"))


class TestTheDataflowsOwnNodes:
    """A new node titled as a node the dataflow keeps, in the same scenario
    or in none, reads alike on the card ("X after X") and on the canvas.
    Review of #1666, finding 5: main checked no title at all."""

    def _land(self, client, user, token, project_id, monkeypatch, *plans):
        helper = routes_proposals.TestDataflowPlanMint()
        att_id, calls = helper._setup(client, user, token, project_id, monkeypatch,
                                      replies=[_tail(plan) for plan in plans])
        # The dataflow's node n1 (the helper's), titled as the dev check's count.
        _existing_titles(user, project_id, {"n1": "Stables per operator"})
        body = helper._run(client, token, project_id, att_id).get_json()
        return routes_proposals._landed_plan(body), calls

    def test_a_new_node_titled_as_one_the_dataflow_keeps_is_refused_and_renamed(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        user, token = user_and_token
        alike = _plan("Stables per operator", edges=[{"from": "n1", "to": "n0"}])
        renamed = _plan("Stables per operator chart", edges=[{"from": "n1", "to": "n0"}])
        card, calls = self._land(client, user, token, alice_project, monkeypatch, alike, renamed)
        assert [n["title"] for n in card["plan"]["nodes"]] == ["Stables per operator chart"], card["plan"]["nodes"]
        assert len(calls) == 2, len(calls)
        feedback = calls[1][-1]["content"]
        assert "'Stables per operator'" in feedback and "'n1'" in feedback, feedback

    def test_a_node_that_replaces_one_the_plan_removes_keeps_its_title(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        user, token = user_and_token
        card, calls = self._land(client, user, token, alice_project, monkeypatch,
                                 _plan("Stables per operator", removeNodes=["n1"]))
        assert [n["title"] for n in card["plan"]["nodes"]] == ["Stables per operator"]
        assert len(calls) == 1, len(calls)

    def test_a_new_node_in_a_scenario_of_its_own_keeps_its_title(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        user, token = user_and_token
        card, calls = self._land(client, user, token, alice_project, monkeypatch, _plan(
            "Stables per operator", scenarios=[{"name": "Doubled", "nodes": ["n0"]}],
        ))
        assert [n["title"] for n in card["plan"]["nodes"]] == ["Stables per operator"]
        assert len(calls) == 1, len(calls)


#: The shipped examples' dataflows: what runs are shown as worked examples.
EXAMPLES = Path(__file__).resolve().parents[4] / "docs" / "examples" / "dataflows"


class TestTheShippedExamples:
    def test_no_shipped_example_titles_two_nodes_alike_outside_their_scenarios(self):
        """The worked examples a run is shown follow the rule its plans are
        held to: two nodes titled alike sit in different scenarios. Lower
        Manhattan's park shade held two pairs of change maps outside any."""
        alike = []
        examples = sorted(EXAMPLES.glob("*.json"))
        assert examples, EXAMPLES
        for path in examples:
            flow = json.loads(path.read_text(encoding="utf-8")).get("dataflow") or {}
            scenario_of = {
                member: scenario.get("name")
                for scenario in flow.get("scenarios") or [] if isinstance(scenario, dict)
                for member in scenario.get("nodes") or []
            }
            seen: dict = {}
            for node in flow.get("nodes") or []:
                title = node.get("title") if isinstance(node, dict) else None
                if not isinstance(title, str) or not title.strip():
                    continue
                key = (" ".join(title.split()).casefold(), scenario_of.get(node.get("id")))
                if key in seen:
                    alike.append(f"{path.name}: {title!r} on {seen[key]} and {node.get('id')}")
                else:
                    seen[key] = node.get("id")
        assert alike == [], "\n".join(alike)


class TestTheBuilderRenamesThem:
    def test_the_builder_is_told_the_shared_title_and_its_renamed_plan_lands(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The Dataflow Builder's first plan names two nodes alike, as on
        dev: it does not land. The Builder's next call is told the shared
        title, and the plan it answers, whose titles differ, lands. On main
        the first plan landed as it was."""
        user, token = user_and_token
        renamed = ("Chicago unicorn stables", "Stables per operator", "Stables per operator chart")
        helper = routes_proposals.TestDataflowPlanMint()
        att_id, calls = helper._setup(
            client, user, token, alice_project, monkeypatch,
            replies=[_tail(_plan(*DEV_TITLES)), _tail(_plan(*renamed))],
        )
        card = routes_proposals._landed_plan(helper._run(client, token, alice_project, att_id).get_json())
        assert [n["title"] for n in card["plan"]["nodes"]] == list(renamed), card["plan"]["nodes"]
        assert len(calls) == 2, len(calls)
        feedback = calls[1][-1]["content"]
        assert "'Stables per operator'" in feedback, feedback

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

Round 3 (its checks fail at their own assertions on 55864bbef2): a node of
the dataflow is read as the card names it, by its own scenario, not one the
plan gives it, and by its template's label when it has no title; scenario
names are read as titles are; the correction lists each clash on a line of
its own under one header, and says to rename the new node, never to remove
the other one.

Round 4 (its checks fail at their own assertions on cb4a754496): a node of
the dataflow is read in the scenario the plan moves it into too, and every
check of a plan's scenarios reads their names as the title check does, so
"Existing" and "existing" are one scenario to all of them.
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

    def test_scenarios_whose_names_read_alike_are_one_scenario(self):
        """Scenario names are read as titles are, case and spaces aside: the
        card's "Shadow map (Existing)" and "Shadow map (existing)" read
        alike. Review of #1666, round 3 (N3)."""
        plan, errors = _parse(_plan("Buildings", "Shadow map", "Shadow map", scenarios=[
            {"name": "Existing", "nodes": ["n1"]},
            {"name": "existing ", "nodes": ["n2"]},
        ]))
        assert plan is None, plan
        assert any("'Shadow map'" in error and "nodes[1]" in error for error in errors), errors

    def test_the_title_checks_words_hold_for_scenarios_whose_names_read_alike(self):
        """The title check says two nodes in different scenarios may share a
        title, and reads "Existing" and "existing" as one scenario. So does
        the scenarios' own check: once the agent retitles the node, the plan
        is refused for naming one scenario twice, never parsed with two
        scenarios a reader cannot tell apart. Review of #1666, round 3 (R2)."""
        scenarios = [{"name": "Existing", "nodes": ["n1"]}, {"name": "existing", "nodes": ["n2"]}]
        plan, errors = _parse(_plan("Buildings", "Shadow map", "Shadow map", scenarios=scenarios))
        assert plan is None and len(errors) == 1, errors
        assert "'Shadow map'" in errors[0] and "two nodes in different scenarios may share one" in errors[0], errors
        plan, errors = _parse(_plan("Buildings", "Shadow map", "Shadow map, again", scenarios=scenarios))
        assert plan is None, plan
        assert errors == ["scenarios[1].name 'existing' names an earlier scenario: each scenario needs its own name"], errors


def _on_existing_nodes(user, project_id: str, fields: dict) -> None:
    """Set *fields* (by node id, each a mapping of fields) on the dataflow's
    nodes, a node not there yet added, through its one writer."""
    key = _user_dir_key(user)
    with projects_storage.spec_write_lock(key, project_id):
        live = dataflow_docs.live(key, project_id)
        nodes = live["dataflow"]["nodes"]
        for node_id, values in fields.items():
            node = next((n for n in nodes if n["id"] == node_id), None)
            if node is None:
                node = {"id": node_id, "content": "print(2)", "x": 600, "y": 20}
                nodes.append(node)
            node.update(values)
        dataflow_docs.write(key, project_id, live, dataflow_docs.person(key, "edit"))


def _existing_titles(user, project_id: str, titles: dict) -> None:
    """Give the dataflow's nodes, by id, the *titles*, through its one writer."""
    _on_existing_nodes(user, project_id, {node_id: {"title": title} for node_id, title in titles.items()})


class TestTheDataflowsOwnNodes:
    """A new node titled as a node the dataflow keeps, in the same scenario
    or in none, reads alike on the card ("X after X") and on the canvas.
    Review of #1666, finding 5: main checked no title at all."""

    def _land(self, client, user, token, project_id, monkeypatch, *plans, existing=None):
        helper = routes_proposals.TestDataflowPlanMint()
        att_id, calls = helper._setup(client, user, token, project_id, monkeypatch,
                                      replies=[_tail(plan) for plan in plans])
        # The dataflow's node n1 (the helper's), titled as the dev check's count,
        # unless the test gives the dataflow's nodes their own fields.
        _on_existing_nodes(user, project_id, existing or {"n1": {"title": "Stables per operator"}})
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
        # It says to rename the new node, never to remove the other one
        # (review of #1666, round 3, N5): removeNodes only for a node the plan
        # replaces.
        assert "rename this new node" in feedback and "only when this plan replaces it" in feedback, feedback

    def test_a_node_of_the_dataflow_is_read_in_its_own_scenario_not_one_the_plan_gives_it(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The plan selects the dataflow's n1 into a new scenario, beside a new
        node of n1's title outside any. The card names n1 by the dataflow's
        scenarios as they are, none, so the two read alike ("X after X").
        Review of #1666, round 3 (N1)."""
        user, token = user_and_token
        moved = [{"name": "Existing", "nodes": ["n1"]}]
        alike = _plan("Stables per operator", edges=[{"from": "n1", "to": "n0"}], scenarios=moved)
        renamed = _plan("Stables per operator chart", edges=[{"from": "n1", "to": "n0"}], scenarios=moved)
        card, calls = self._land(client, user, token, alice_project, monkeypatch, alike, renamed)
        assert [n["title"] for n in card["plan"]["nodes"]] == ["Stables per operator chart"], card["plan"]["nodes"]
        assert len(calls) == 2, len(calls)
        assert "'Stables per operator'" in calls[1][-1]["content"], calls[1][-1]["content"]

    def test_a_node_of_the_dataflow_is_read_in_the_scenario_the_plan_moves_it_into_too(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The mirror of the case above: the plan selects the dataflow's n1
        into a new scenario, and a new node of n1's title into it too. Once
        the plan lands, the scenario's box holds two nodes of one title.
        Review of #1666, round 3 (R1)."""
        user, token = user_and_token
        moved = [{"name": "Existing", "nodes": ["n1", "n0"]}]
        alike = _plan("Stables per operator", edges=[{"from": "n1", "to": "n0"}], scenarios=moved)
        renamed = _plan("Stables per operator chart", edges=[{"from": "n1", "to": "n0"}], scenarios=moved)
        card, calls = self._land(client, user, token, alice_project, monkeypatch, alike, renamed)
        assert [n["title"] for n in card["plan"]["nodes"]] == ["Stables per operator chart"], card["plan"]["nodes"]
        assert len(calls) == 2, len(calls)
        feedback = calls[1][-1]["content"]
        assert "'Stables per operator'" in feedback and "'n1'" in feedback, feedback

    def test_a_node_of_the_dataflow_with_no_title_is_read_by_its_templates_label(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """The card names an untitled node by its template's label: a new node
        titled "Python Computation" beside an untitled Python Computation node
        reads alike. Review of #1666, round 3 (N6)."""
        user, token = user_and_token
        untitled = {"n1": {"type": "curio.builtin/python-computation"}}
        alike = _plan("Python Computation", edges=[{"from": "n1", "to": "n0"}])
        renamed = _plan("Stables per operator", edges=[{"from": "n1", "to": "n0"}])
        card, calls = self._land(client, user, token, alice_project, monkeypatch, alike, renamed, existing=untitled)
        assert [n["title"] for n in card["plan"]["nodes"]] == ["Stables per operator"], card["plan"]["nodes"]
        assert len(calls) == 2, len(calls)
        assert "'Python Computation'" in calls[1][-1]["content"], calls[1][-1]["content"]

    def test_each_clash_is_a_line_of_its_own_under_one_header(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch,
    ):
        """Two new nodes read as two of the dataflow's: the correction says so
        under one header, a line for each, as every other correction lists
        its errors. Review of #1666, round 3 (N4)."""
        user, token = user_and_token
        both = {"goal": "chart the stables", "nodes": [
            {"ref": "a", "nodeType": CA, "title": "Stables per operator", "intent": "count them"},
            {"ref": "b", "nodeType": CA, "title": "Stables chart", "intent": "chart them"},
        ], "edges": [{"from": "a", "to": "b"}]}
        renamed = {**both, "nodes": [
            {**both["nodes"][0], "title": "Stables per operator, again"},
            {**both["nodes"][1], "title": "Stables chart, again"},
        ]}
        existing = {"n1": {"title": "Stables per operator"},
                    "n2": {"type": "curio.builtin/python-computation", "title": "Stables chart"}}
        card, calls = self._land(client, user, token, alice_project, monkeypatch, both, renamed, existing=existing)
        assert [n["title"] for n in card["plan"]["nodes"]] == ["Stables per operator, again", "Stables chart, again"]
        feedback = calls[1][-1]["content"]
        assert (
            "the plan's new nodes read as nodes of the dataflow:\n- nodes[0].title 'Stables per operator'" in feedback
            and "\n- nodes[1].title 'Stables chart'" in feedback
        ), feedback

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

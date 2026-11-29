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
"""

from __future__ import annotations

import copy
import json

from utk_curio.backend.app.agents.domain import content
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

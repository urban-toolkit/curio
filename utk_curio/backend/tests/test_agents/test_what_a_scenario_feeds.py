"""A plan's result, and scenario.duplicate's, say what each scenario feeds.

The dev check of 12-11 on Crown Heights: asked for a third scenario, a shorter
proposal whose height a widget sets, Qwen copied "With the proposed building"
with scenario.duplicate and planned a height step in the copy's box, but drew
no connection out of the box. Its reply told the user that both Block 1259
plots "now take it as a third input": neither did, and the copy's outcomes
stayed empty. Neither result had said what the copy feeds.

Now each says it, for the model alone, as a plan's result names its new
nodes' widgets: a plan's result names what each scenario it saved, put nodes
in, or changed the feeds of feeds, the nodes downstream of its box and outside
every box, by name, and that it feeds no others; or that it feeds none, so it
has no shared outcomes. scenario.duplicate's result says the same of the
copy, which feeds none. A scenario the plan left as it was goes unnamed.

On main no result says what a scenario feeds, so each test fails there on its
own assertion.
"""
from __future__ import annotations

from utk_curio.backend.tests._support.plan_answers import PLAN_RESULT
from utk_curio.backend.tests.test_agents.test_agent_changes import _ask, _plan_tail, _saved, _tail
from utk_curio.backend.tests.test_agents.test_plan_scenario_gaps import (
    FIRST,
    _qwens_plan as _qwens_first_plan,
    _said,
    _took_the_height_node,
)
from utk_curio.backend.tests.test_agents.test_routes_proposals import _landed_plan
from utk_curio.backend.tests.test_agents.test_scenario_duplicate import (
    CROWN_HEIGHTS,
    DAYS_PLOT,
    PER_STEP,
    STEPS_PLOT,
    WITH,
    _answered,
    _example,
)
from utk_curio.backend.tests.test_agents.test_solve_declares_widgets import _after_qwens_turn
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _tool_results

#: The copy scenario.duplicate makes of "With the proposed building" when the
#: call names none, named as the canvas names a copy.
COPY = "Scenario 1"
#: The two plots, as their headers name them.
STEPS_PLOT_NAME = "Plot: shadow on Block 1259 through the day"
DAYS_PLOT_NAME = "Plot: shadow on Block 1259 each day of 2027"
#: The set's 7 shared outcomes, as their headers name them, in the dataflow's order.
OUTCOME_NAMES = ["Shade the tower adds", "Keep added shade for the map", "Map: shade the tower adds",
                 STEPS_PLOT_NAME, DAYS_PLOT_NAME, "Compare the scenarios by month",
                 "Table: shade added on Block 1259 by month"]
#: The scenarios Crown Heights ships.
SHIPPED = ("With the proposed building", "Without the proposed building")


def _feeds(name: str, *nodes: str) -> str:
    """What a result says the scenario *name* feeds: *nodes*, by name, and no
    others, or, with none, that it feeds none."""
    if not nodes:
        return f"{name!r} feeds no node outside every box, so it has no shared outcomes."
    return f"{name!r} feeds these nodes outside every box, and no others: {', '.join(map(repr, nodes))}."


def _plan_result(calls) -> str:
    """The result of the turn's one plan that landed."""
    results = [r for r in _tool_results(calls[-1], "dataflow.plan.write") if r.startswith(PLAN_RESULT)]
    assert len(results) == 1, _tool_results(calls[-1], "dataflow.plan.write")
    return results[0]


def _said_before_the_verdict(said: str, result: str) -> None:
    """*said* is in *result*, before the Topology verdict that ends it."""
    assert said in result, result
    assert result.index(said) < result.index("Topology:"), result


class TestAPlansResultSaysWhatEachScenarioFeeds:
    def test_the_12_11_plan_that_draws_no_connection_out_of_the_copy_is_told_the_copy_feeds_none(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Qwen's plan of the 12-11 check: the height step in the copy's box,
        and no connection from the box to either plot. The result says the
        copy feeds no node outside every box, so its answer cannot claim the
        plots read it."""
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch, plots=False)
        flow = _saved(client, token, ctx["project"])
        [copy_after] = [s for s in flow["scenarios"] if ctx["tower"] in s["nodes"]]
        # As in the check: the step in the copy's box, no line on either
        # plot, and the copy's outcomes empty.
        assert (copy_after["name"], copy_after["outcomes"]) == (COPY, [])
        assert not [e for e in flow["edges"]
                    if e["source"] in copy_after["nodes"] and e["target"] in (STEPS_PLOT, DAYS_PLOT)]
        _said_before_the_verdict(_feeds(COPY), ctx["result"])

    def test_the_12_10_plan_that_draws_the_copys_lines_on_both_plots_is_told_it_feeds_them_and_no_others(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Qwen's plan of the 12-10 check, the copy's lines on both plots: the
        result names both, in the dataflow's order, and no other node. The
        shipped scenarios, whose feeds the plan left as they were, go
        unnamed."""
        user, token = user_and_token
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        result = ctx["result"]
        _said_before_the_verdict(_feeds(COPY, STEPS_PLOT_NAME, DAYS_PLOT_NAME), result)
        for shipped in SHIPPED:
            assert f"{shipped!r} feeds" not in result, result

    def test_a_plan_that_draws_the_copys_line_on_one_plot_with_no_entry_is_told_it_feeds_that_plot_alone(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan that puts no node in the copy's box and draws its shadow
        per step on the plot through the day, and nothing on the plot of
        each day: it changed what the copy feeds, so the result names the one
        plot and says the copy feeds no other."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        read: dict = {}

        def the_plan(calls) -> str:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade through the day of a copy of the proposed tower",
                "edges": [{"from": read["nodes"][PER_STEP], "to": STEPS_PLOT}],
            })

        _body, calls = _ask(client, token, project, att, monkeypatch,
                            [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                            message="copy With the proposed building and plot its shadow through the day")
        assert "nodes" in read, _tool_results(calls[-1], "scenario.duplicate")
        result = _plan_result(calls)
        _said_before_the_verdict(_feeds(COPY, STEPS_PLOT_NAME), result)
        for shipped in SHIPPED:
            assert f"{shipped!r} feeds" not in result, result

    def test_a_plan_that_saves_a_scenario_is_told_what_it_feeds_and_its_card_says_nothing_of_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Qwen's plan of the 12-10 check for the owner's first message: 10
        new nodes wired into the set's outcomes, saved as "With another set
        of buildings". The result names the 7 shared outcomes it feeds, in
        the dataflow's order, after the set it joined. The card, which people
        read, says nothing of it."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        body, calls = _ask(client, token, project, att, monkeypatch, [_said(_qwens_first_plan(1))], message=FIRST)
        card = _landed_plan(body)
        result = _plan_result(calls)
        said = _feeds("With another set of buildings", *OUTCOME_NAMES)
        _said_before_the_verdict(said, result)
        assert result.index("joined the set") < result.index(said), result
        assert not [line for line in card["lines"] if " feeds " in line], card["lines"]

    def test_a_plan_that_only_takes_a_node_on_the_canvas_into_the_copys_box_is_told_the_copy_feeds_none(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """DeepSeek's plan of the 12-10 check: "Proposal height (ft)", made
        with node.create, taken into the copy's box and connected to the
        copy's step that prepares the buildings. The plan puts none of its
        own nodes in the copy, and the copy still feeds no node outside every
        box: the result says so."""
        user, token = user_and_token
        _project, _att, read, _body, calls = _took_the_height_node(client, user, token, monkeypatch)
        assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
        _said_before_the_verdict(_feeds(COPY), _plan_result(calls))


class TestScenarioDuplicatesResultSaysTheCopyFeedsNone:
    def test_the_copy_of_with_the_proposed_building_is_said_to_feed_no_node(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The copy has every connection into its nodes, and none out of
        them: its result says it feeds no node outside every box, before it
        asks for the plan that changes the copy, and still answers the ids
        that plan names."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        _body, calls = _ask(client, token, project, att, monkeypatch,
                            [_tail("scenario.duplicate", scenario=WITH), "Copied it."],
                            message="copy the scenario With the proposed building")
        results = _tool_results(calls[-1], "scenario.duplicate")
        assert len(results) == 1, results
        [result] = results
        said = _feeds(COPY)
        assert said in result, result
        assert result.index(said) < result.index("Plan the changes in the copy with these ids"), result
        answer = _answered(result)
        assert len(answer["nodes"]) == 10 and len(answer["edges"]) == 20, answer

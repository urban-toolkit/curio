"""A plan's result, and scenario.duplicate's, say what each scenario feeds.

The dev check of 12-11 on Crown Heights: asked for a third scenario, a shorter
proposal whose height a widget sets, Qwen copied "With the proposed building"
with scenario.duplicate and planned a height step in the copy's box, but drew
no connection out of the box. Its reply told the user that both Block 1259
plots "now take it as a third input": neither did, and the copy's outcomes
stayed empty. Neither result had said what the copy feeds.

Now each says it, for the model alone, as a plan's result names its new
nodes' widgets. What a scenario feeds is the nodes downstream of its box and
outside every box, counting none it reaches only through another scenario's
box, named in the dataflow's order, and that it feeds no others; or that it
feeds none, so it has no shared outcomes. A plan's result says it of each
scenario the plan saved or put nodes in, and of each other one that feeds
other nodes than before the plan, whoever changed them: one that feeds the
same nodes goes unnamed, and so does one someone made while the plan landed
that feeds none. It reads the dataflow as it is once the plan landed, so a
node someone removed while the plan landed is never named among what a
scenario feeds. scenario.duplicate's result says it of the copy, which feeds
none.

The rest of a plan's result and its card read that dataflow too: the result
says a scenario the plan saved joined a set whose outcomes it feeds only
while it still feeds them, and the Topology verdict and the card's checks
report no cycle through a node someone removed while the plan landed. A plan
stopped that way says so in a sentence of its own.

On main no result says what a scenario feeds, and a plan's result and card
read the spec of its last step, so each test fails there on its own
assertion.
"""
from __future__ import annotations

from utk_curio.backend.tests._support.plan_answers import PLAN_RESULT
from utk_curio.backend.tests.test_agents.test_agent_changes import (
    CA,
    DFB,
    _ask,
    _by_id,
    _edges,
    _nodes,
    _note,
    _person_writes,
    _plan_tail,
    _saved,
    _setup,
    _tail,
    _the_card,
)
from utk_curio.backend.tests.test_agents.test_agent_queue import _without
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
    others, or, with none, that it feeds none, each counting no node it
    reaches only through another scenario's box."""
    if not nodes:
        return (f"{name!r} feeds no node outside every box, counting none it reaches only through another "
                "scenario's box, so it has no shared outcomes.")
    return (f"{name!r} feeds these nodes outside every box, and no others, counting none it reaches only through "
            f"another scenario's box: {', '.join(map(repr, nodes))}.")


def _sentence_of(name: str, result: str) -> str:
    """The one sentence of *result* that says what the scenario *name*
    feeds: from its name to the first ". " after it, its full stop kept. No
    node name here holds ". "."""
    start = result.index(f"{name!r} feeds")
    return result[start:result.index(". ", start) + 1]


def _plan_result(calls) -> str:
    """The result of the turn's one plan that landed."""
    results = [r for r in _tool_results(calls[-1], "dataflow.plan.write") if r.startswith(PLAN_RESULT)]
    assert len(results) == 1, _tool_results(calls[-1], "dataflow.plan.write")
    return results[0]


def _said_before_the_verdict(said: str, result: str) -> None:
    """*said* is in *result*, before the Topology verdict that ends it."""
    assert said in result, result
    assert result.index(said) < result.index("Topology:"), result


def _person_writes_before_the_plans_last_write(monkeypatch, user, change) -> list:
    """The person's *change* (``_person_writes``), made once, just before the
    plan's last write: its connections write, the one write that passes both
    a point and a hook for dropped connections (scenario.duplicate's passes
    the hook alone). The person's own write comes through here too, after
    the first. Answers the projects it was made on, as it is made."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    real_write = dataflow_docs.write
    made: list = []

    def write(user_key, project_id, spec, actor, **kwargs):
        if not made and "on_dropped" in kwargs and "point" in kwargs:
            made.append(project_id)
            _person_writes(user, project_id, change)
        return real_write(user_key, project_id, spec, actor, **kwargs)

    monkeypatch.setattr(dataflow_docs, "write", write)
    return made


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


class TestWhichScenariosAndNodesAPlansResultNames:
    def test_a_scenario_someone_made_while_the_plan_landed_that_feeds_none_goes_unnamed(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The plan replaces the loader and saves "Fetched" on the node it
        adds. Right after its first write, the person saves "Cool roofs" on
        the note, which has no connection. Cool roofs feeds no node, as it
        fed none before the plan, when it was not there: the result names
        what Fetched feeds, and not Cool roofs."""
        from utk_curio.backend.app.agents.application import in_the_room
        from utk_curio.backend.app.collaboration import history
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()])
        act = in_the_room.act
        between: list = []

        def acting(peer, action, **kwargs):
            acted = act(peer, action, **kwargs)
            if acted.landed and not between:
                between.append(action.what)
                _person_writes(user, project, lambda flow: flow.update(
                    scenarios=[{"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["note"]}]))
            return acted

        monkeypatch.setattr(in_the_room, "act", acting)
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
            "scenarios": [{"name": "Fetched", "nodes": ["a"]}],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan), "Done."])
        card = _the_card(body)
        # The person's write came between the plan's first two writes.
        key = _user_dir_key(user)
        points = [p for p in history.points(key, project) if p.get("change") == card["changeId"]]
        assert len(points) == 3 and not history.follows(key, project, points[0], points[1]), (between, points)
        result = _plan_result(calls)
        assert "'Fetched' feeds" in result, result
        assert "'Cool roofs' feeds" not in result, result
        _said_before_the_verdict(_feeds("Fetched", "Sum"), result)

    def test_a_plan_stopped_by_a_node_removed_while_it_landed_never_names_it_among_what_a_scenario_feeds(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Qwen's 12-10 plan, the copy's lines on both plots, while the person
        removes the plot of each day just before the plan's last write: that
        write drops the copy's line to it, and the plan stops there. The
        result names the removed plot as what stopped it, and never among
        what a scenario feeds: the copy feeds the plot through the day alone,
        and each shipped scenario, whose feeds the removal changed, the 6
        shared outcomes left."""
        user, token = user_and_token
        removed = _person_writes_before_the_plans_last_write(monkeypatch, user, _without(DAYS_PLOT))
        ctx = _after_qwens_turn(client, user, token, monkeypatch)
        result = ctx["result"]
        flow = _saved(client, token, ctx["project"])
        assert removed == [ctx["project"]], removed
        assert DAYS_PLOT not in _by_id(flow), "the plot of each day is still there"
        assert (f"someone removed {DAYS_PLOT_NAME!r} while the plan landed, so the plan stopped there: "
                "1 connection did not land") in result, result
        assert f"{COPY!r} feeds" in result, result
        said = _sentence_of(COPY, result)
        assert repr(DAYS_PLOT_NAME) not in said, result
        assert said == _feeds(COPY, STEPS_PLOT_NAME), result
        left = [name for name in OUTCOME_NAMES if name != DAYS_PLOT_NAME]
        for shipped in SHIPPED:
            assert f"{shipped!r} feeds" in result, result
            said = _sentence_of(shipped, result)
            assert said == _feeds(shipped, *left), result

    def test_a_scenario_the_plan_did_not_touch_is_named_when_its_removals_leave_it_feeding_none(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Cool roofs, the person's scenario on the loader, feeds Sum through
        the loader's one connection. A plan that takes that connection out
        and feeds Sum from a node it adds saves no scenario and puts no node
        in one, yet Cool roofs now feeds no node: the result says so."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()])
        _person_writes(user, project, lambda flow: flow.update(
            scenarios=[{"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["load"]}]))
        found = _saved(client, token, project)
        assert [s.get("outcomes") for s in found.get("scenarios") or []] == [["sum"]], found.get("scenarios")
        plan = {
            "goal": "fetch the parks instead",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeEdges": ["e1"],
        }
        _body, calls = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan), "Done."])
        result = _plan_result(calls)
        assert "'Cool roofs' feeds" in result, result
        _said_before_the_verdict(_feeds("Cool roofs"), result)

    def test_a_node_a_picked_outcomes_list_left_out_cuts_its_scenarios_walk_once_a_plan_boxes_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A chain: the loader, Clip, Sum. Cool roofs, the person's scenario
        on the loader, feeds Clip and Sum, and its outcomes list, as the
        person picked it, holds Sum alone. A plan saves "Mid" on Clip, which
        no list holds, so its check lets Clip into a box. Cool roofs' walk
        now stops at that box: the result says Cool roofs feeds none, and
        that Mid feeds Sum."""
        user, token = user_and_token
        load, total = _nodes()
        clip = {"id": "mid", "type": CA, "title": "Clip", "goal": "Clip them", "content": "return input_0",
                "x": 200, "y": 0}
        chain = [{"id": "e1", "source": "load", "target": "mid", "sourceHandle": "out", "targetHandle": "in"},
                 {"id": "e2", "source": "mid", "target": "sum", "sourceHandle": "out", "targetHandle": "in"}]
        project, att = _setup(client, user, token, coord=DFB, nodes=[load, clip, total], edges=chain)
        _person_writes(user, project, lambda flow: flow.update(scenarios=[
            {"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["load"], "outcomes": ["sum"]}]))
        found = _saved(client, token, project)
        assert [s.get("outcomes") for s in found.get("scenarios") or []] == [["sum"]], found.get("scenarios")
        plan = {"goal": "compare the clip", "scenarios": [{"name": "Mid", "nodes": ["mid"]}]}
        _body, calls = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan), "Done."])
        result = _plan_result(calls)
        assert "'Cool roofs' feeds" in result, result
        _said_before_the_verdict(_feeds("Cool roofs"), result)
        _said_before_the_verdict(_feeds("Mid", "Sum"), result)


class TestAPlansResultAndCardReadTheDataflowAsItLanded:
    def test_a_scenario_whose_connection_to_its_sets_outcome_was_dropped_is_told_it_feeds_none_of_them(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Cool roofs, the person's scenario on the loader, feeds Sum, the
        shared outcome of its set. A plan adds a node, saves "New" on it and
        connects it to Sum on another circle, so New joins Cool roofs' set.
        The person removes Sum just before the plan's last write: that write
        drops the connection, and the plan stops. New is in the set but feeds
        none of its outcomes: the result says so, and never that New feeds
        them. The stop's message ends its sentence, and the result's next one
        starts with a capital."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        _person_writes(user, project, lambda flow: flow.update(
            scenarios=[{"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["load"]}]))
        found = _saved(client, token, project)
        [cool] = found["scenarios"]
        assert cool["outcomes"] == ["sum"], cool
        [the_set] = [x["name"] for x in found["scenarioSets"] if x["id"] == cool["set"]]
        removed = _person_writes_before_the_plans_last_write(monkeypatch, user, _without("sum"))
        plan = {
            "goal": "compare green roofs",
            "nodes": [{"ref": "n", "nodeType": CA, "title": "Green roofs", "intent": "the parks under green roofs"}],
            "edges": [{"from": "n", "to": "sum"}],
            "scenarios": [{"name": "New", "nodes": ["n"]}],
        }
        _body, calls = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan), "Done."])
        assert removed == [project], removed
        assert "sum" not in _by_id(_saved(client, token, project)), "Sum is still there"
        result = _plan_result(calls)
        assert ("someone removed 'Sum' while the plan landed, so the plan stopped there: 1 connection did not "
                "land") in result, result
        # New joined the set on the dataflow the plan's last write read, and
        # feeds none of its outcomes on the one that write left.
        assert "whose outcomes it feeds" not in result, result
        assert f"'New' joined the set {the_set!r}, but feeds none of its outcomes now." in result, result
        assert _sentence_of("New", result) == _feeds("New"), result
        assert ("they can undo the plan from this chat, or ask you again. The plan added 1 node and 0 "
                "connections.") in result, result

    def test_a_cycle_through_a_node_removed_while_the_plan_landed_is_not_reported(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The person's cycle, Sum to the note and back, which the plan leaves
        alone: it adds a node the loader feeds. The person removes the note
        just before the plan's last write, and the cycle with it. The result's
        Topology verdict, the card's last line and the card's checks read the
        dataflow as the plan left it, which has no cycle."""
        user, token = user_and_token
        cycle = [{"id": "c1", "source": "sum", "target": "note", "sourceHandle": "out", "targetHandle": "in"},
                 {"id": "c2", "source": "note", "target": "sum", "sourceHandle": "out", "targetHandle": "in_1"}]
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()], edges=_edges() + cycle)
        assert {e["id"] for e in _saved(client, token, project)["edges"]} == {"e1", "c1", "c2"}
        removed = _person_writes_before_the_plans_last_write(monkeypatch, user, _without("note"))
        plan = {
            "goal": "count the parks",
            "nodes": [{"ref": "x", "nodeType": CA, "title": "Count", "intent": "count the parks"}],
            "edges": [{"from": "load", "to": "x"}],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan), "Done."])
        assert removed == [project], removed
        assert "note" not in _by_id(_saved(client, token, project)), "the note is still there"
        result = _plan_result(calls)
        assert result.endswith("Topology: acyclic."), result
        card = _the_card(body)
        assert card["lines"][-1] == "Topology: acyclic.", card["lines"]
        (checks,) = card["checks"]
        assert checks.startswith("Checks: no cycles."), checks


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

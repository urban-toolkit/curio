"""Three gaps the 12-10 dev check of the agents' turns found in the Dataflow Builder's plans.

1. A widget on a node whose type holds none. Qwen's plan put its slider
   "Building height (m)" on a new Map Editor, whose manifest says it holds no
   widgets: the canvas gives such a node no Widgets tab, and the Map Editor's
   code refuses every reference, so no one could set or read the slider. A
   plan and a node.create refuse such a widget, naming the node's type and the
   shape that works, the widget on a step of its own, and the plan the
   refusal asks for lands.
2. A scenario a plan builds that feeds a set's shared outcomes joins that set
   (the owner's call, 12-10). Qwen built "With another set of buildings" from
   10 new nodes wired into the set's outcomes, and it landed in a set of its
   own; it joins "1550 Bedford Avenue shade" now, its new nodes empty until
   Solve writes them, which the plan's result says. A scenario that only
   reads the set's shared context joins nothing, and one that feeds the
   outcomes of two sets is refused, naming both.
3. A plan's entry that names a scenario on the canvas takes nodes already on
   the canvas into its box, with their code and connections, below the box's
   nodes as the plan's own new nodes go. DeepSeek made "Proposal height (ft)"
   with node.create and could not put it in its copy's box, so it planned the
   node again, empty. A node of another box, or one another scenario reads or
   feeds, is refused.

The plan's Undo takes each back. On Crown Heights as it was in the dev check
(``test_scenario_duplicate.CROWN_HEIGHTS``), after what each model wrote in
it. Each test imports what main lacks inside itself, so a before-run fails
test by test.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_agents.test_agent_changes import (
    DFB,
    _ask,
    _by_id,
    _person_writes,
    _plan_tail,
    _saved,
    _setup,
    _tail,
    _undo,
)
from utk_curio.backend.tests.test_agents.test_routes_proposals import _landed_plan
from utk_curio.backend.tests.test_agents.test_scenario_duplicate import (
    CA,
    CROWN_HEIGHTS,
    DAYS_PLOT,
    PREPARE,
    SHADE_SET,
    STEPS_PLOT,
    _answered,
    _example,
    _graph,
    _live,
    _played_scenarios,
)
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _tool_results

AUTK = "curio.builtin/autk-grammar"
EDITOR_TYPE = "curio.builtin/edit-features"
VEGA = "curio.builtin/vis-vega"
BUILTIN_MANIFEST = Path(__file__).resolve().parents[4] / "packages" / "curio.builtin@1" / "manifest.json"

# Crown Heights' shared context: the loaders and steps every shadow chain reads.
BUILDINGS = "e6bf2bc2-e88b-570d-8b5c-b121a93e5f42"
BLOCK = "f621df4f-9471-5b08-b29f-cd7fd34b22fa"
STREETS = "6f07cb25-d7cc-5fe5-abf4-cfadafdffb59"
EVERY_DAY = "3c72fe30-65b0-5a65-a3a6-3ee0d55ca00b"
THE_DAY = "8f8b8c77-6778-56b8-a500-39601670fee7"
GROUND = "e891762d-1198-5a8c-b43a-b41b22582249"
EXTENT = "2be9fdd4-c902-5a3e-af89-e0ad66f45a2c"
# The set's shared outcomes a chain feeds: the cells' difference, the two
# plots and the months' average, each on its next free circle.
DIFFERENCE = "d0649118-6943-5803-86a0-e9f3e56c8fb6"
MONTHS = "6920455d-0912-512e-8c3e-97d0ed207152"
#: The shipped set and its 7 shared outcomes, in the dataflow's order.
SET_NAME = "1550 Bedford Avenue shade"
OUTCOMES = [DIFFERENCE, "93f86091-2454-52f6-920a-dd11f6e39cda", "90e511a7-098e-5cbf-b7c3-759e11ef6439",
            STEPS_PLOT, DAYS_PLOT, MONTHS, "cc1be78d-9348-5650-9a91-d98f08959fcd"]
CONTEXT = [BUILDINGS, BLOCK, STREETS, EVERY_DAY, THE_DAY, GROUND, EXTENT]

# The owner's two messages of the dev check.
FIRST = "add another scenario but selecting different buildings"
SECOND = ("add another scenario with a shorter proposal, with its height as a widget, "
          "and compare it on both plots")
#: The slider Qwen's second plan declared on its Map Editor.
SLIDER = {"name": "height", "type": "slider", "label": "Building height (m)", "default": 30,
          "options": {"min": 6, "max": 41, "step": 1, "units": "m"}}
#: The node DeepSeek made with node.create, and the code it held.
FEET = {"name": "proposal_height_ft", "type": "slider", "label": "Proposal height (ft)", "default": 120,
        "options": {"min": 60, "max": 300, "step": 5, "units": "ft"}}
HEIGHT_TITLE = "Proposal height (ft)"
HEIGHT_CODE = ("# The proposed building's height, set by its widget in feet, in meters for the heights grid.\n"
               "return [!! proposal_height_ft !!] * 0.3048")


def _said(plan: dict) -> str:
    return "Here is the plan.\n" + _plan_tail(plan)


def _told(calls) -> str:
    """Everything the model was told in the turn, refusals and results among it."""
    return "\n".join(str(m.get("content") or "") for m in calls[-1])


def _qwens_plan(turn: int, *, fixed: bool = False) -> dict:
    """The plan Qwen landed in the dev check for the owner's message *turn*
    (1 or 2): a Map Editor and the shadow chain after it, 10 new nodes wired
    into the set's four outcomes on their next free circles, saved as one new
    scenario. Its second put the height slider on the Map Editor; *fixed* is
    that plan as the refusal asks for it, the slider on a step of its own
    between the Map Editor and the step that draws the buildings."""
    first = turn == 1
    circle = "in_2" if first else "in_3"
    titles = {
        "editor": "Add other building design" if first else "Add shorter proposal (1550 Bedford Ave)",
        "prepare": "Prepare chosen buildings for the GPU" if first else "Prepare buildings for the GPU",
        "gpu": "Cast sun rays on the GPU",
        "block": "Cast sun rays on Block 1259",
        "year": "Cast sun rays on Block 1259 through the year",
        "cell": "Read shadow per cell",
        "step": "Read shadow on the block per step",
        "day": "Read shadow on the block per day",
        "keep": "Keep shaded cells for the map",
        "map": "Map: with other buildings" if first else "Map: with the shorter proposal",
    }
    types = {"editor": EDITOR_TYPE, "gpu": AUTK, "block": AUTK, "year": AUTK, "map": AUTK}
    nodes = [{"ref": ref, "nodeType": types.get(ref, CA), "title": title, "intent": f"as the scenarios beside it: {title}"}
             for ref, title in titles.items()]
    into_prepare = [{"from": "editor", "to": "prepare", "toHandle": "in"}]
    if not first and not fixed:
        nodes[0]["widgets"] = [dict(SLIDER)]
    if fixed:
        nodes.insert(1, {"ref": "height", "nodeType": CA, "title": "Set the proposal's height",
                         "intent": "the drawn building at the height its widget gives", "widgets": [dict(SLIDER)]})
        into_prepare = [{"from": "editor", "to": "height"}, {"from": "height", "to": "prepare", "toHandle": "in"}]
    edges = [
        {"from": BUILDINGS, "to": "editor"},
        *into_prepare,
        {"from": GROUND, "to": "prepare", "toHandle": "in_1"},
        {"from": GROUND, "to": "gpu", "toHandle": "in"},
        {"from": "prepare", "to": "gpu", "toHandle": "in_1"},
        {"from": THE_DAY, "to": "gpu", "toHandle": "in_2"},
        {"from": THE_DAY, "to": "block", "toHandle": "in"},
        {"from": "prepare", "to": "block", "toHandle": "in_1"},
        {"from": EVERY_DAY, "to": "year", "toHandle": "in"},
        {"from": "prepare", "to": "year", "toHandle": "in_1"},
        {"from": "gpu", "to": "cell"},
        {"from": "block", "to": "step"},
        {"from": "year", "to": "day"},
        {"from": "cell", "to": "keep"},
        {"from": EXTENT, "to": "map", "toHandle": "in"},
        {"from": "keep", "to": "map", "toHandle": "in_1"},
        {"from": "editor", "to": "map", "toHandle": "in_2"},
        {"from": BLOCK, "to": "map", "toHandle": "in_3"},
        {"from": STREETS, "to": "map", "toHandle": "in_4"},
        {"from": "cell", "to": DIFFERENCE, "toHandle": circle},
        {"from": "step", "to": STEPS_PLOT, "toHandle": circle},
        {"from": "day", "to": DAYS_PLOT, "toHandle": circle},
        {"from": "day", "to": MONTHS, "toHandle": circle},
        {"from": "editor", "to": "map", "kind": "interaction"},
    ]
    name = "With another set of buildings" if first else "With the shorter proposal"
    description = ("A different building design on the same site, drawn in the Map Editor." if first
                   else "A shorter single-part building on the same site, its height set by a widget.")
    return {
        "goal": FIRST if first else SECOND,
        "nodes": nodes,
        "edges": edges,
        "scenarios": [{"name": name, "description": description, "nodes": [n["ref"] for n in nodes]}],
    }


def _types_that_hold_no_widgets() -> list[tuple[str, str]]:
    """The built-in node types whose code could place a widget's reference
    but whose manifest says they hold no widgets, with their labels."""
    manifest = json.loads(BUILTIN_MANIFEST.read_text(encoding="utf-8"))
    return [(f"curio.builtin/{t['id']}", t["label"]) for t in manifest["templates"]
            if t.get("hasCode") and not t.get("hasWidgets")]


class TestAWidgetWhereItsNodeTypeHoldsNone:
    def test_qwens_two_messages_land_in_the_set_with_the_height_widget_on_a_step_of_its_own(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The dev check's pass rules for the owner's second message, on
        Qwen's plans: the slider on the Map Editor is refused, naming the
        node's type and the shape that works; the plan it asks for lands, the
        slider on a Python step between the Map Editor and the buildings'
        step; and both scenarios Qwen built are in "1550 Bedford Avenue
        shade", the set whose outcomes they feed, which gains no other set."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        _ask(client, token, project, att, monkeypatch, [_said(_qwens_plan(1))], message=FIRST)
        before = _live(user, project)
        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_said(_qwens_plan(2)), _said(_qwens_plan(2, fixed=True))], message=SECOND)
        told = _told(calls)
        assert "plan node 'editor' (Map Editor) holds no widgets: a Map Editor node has no Widgets tab" in told, told
        assert "Put the widget on a step of its own" in told, told
        # The plan the refusal asks for landed, with no other round.
        assert len(calls) == 2, told
        _landed_plan(body)
        flow = _saved(client, token, project)
        new = [n for n in flow["nodes"] if n["id"] not in _by_id(before)]
        [height] = [n for n in new if n.get("title") == "Set the proposal's height"]
        [editor] = [n for n in new if n["type"] == EDITOR_TYPE]
        assert (height["type"], height["metadata"]["widgets"]) == (CA, [SLIDER])
        assert not (editor.get("metadata") or {}).get("widgets")
        assert {s["name"]: s["set"] for s in flow["scenarios"]} == {
            "Without the proposed building": SHADE_SET, "With the proposed building": SHADE_SET,
            "With another set of buildings": SHADE_SET, "With the shorter proposal": SHADE_SET,
        }
        assert flow["scenarioSets"] == [{"id": SHADE_SET, "name": SET_NAME}]

    @pytest.mark.parametrize("node_type,label", _types_that_hold_no_widgets())
    def test_a_plans_widget_on_a_node_type_that_holds_none_is_refused_naming_the_type(
        self, client, user_and_token, tmp_curio, monkeypatch, node_type, label,
    ):
        """Every built-in type whose manifest says it holds no widgets, read
        from the manifest: a plan's widget on one is refused, and nothing
        lands while the model answers instead."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        before = _live(user, project)
        plan = {
            "goal": "a threshold the user sets",
            "nodes": [{"ref": "n", "nodeType": node_type, "title": "Thresholded buildings",
                       "intent": "the buildings over the threshold", "widgets": [dict(SLIDER)]}],
            "edges": [{"from": BUILDINGS, "to": "n"}],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, [_said(plan), "I could not add it."],
                           message="add a step whose threshold I can set")
        told = _told(calls)
        assert f"plan node 'n' ({label}) holds no widgets: a {label} node has no Widgets tab" in told, told
        assert not [p for p in body["content"] if p["type"] == "change"]
        assert _graph(_live(user, project)) == _graph(before)

    def test_a_node_create_of_a_map_editor_with_a_widget_is_refused_naming_its_type(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """node.create declares widgets as a plan does, and refuses one on a
        Map Editor the same way."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        before = _live(user, project)
        create = _tail("node.create", nodeType=EDITOR_TYPE, title="Add the shorter proposal",
                       content="return curio_edit_features(input_0, [])", widgets=[dict(SLIDER)])
        body, calls = _ask(client, token, project, att, monkeypatch, [create, "I could not add it."],
                           message="add a Map Editor with a height slider")
        told = _told(calls)
        assert "params.widgets: a Map Editor node holds no widgets: it has no Widgets tab" in told, told
        assert not [p for p in body["content"] if p["type"] == "change"]
        assert _graph(_live(user, project)) == _graph(before)


class TestAPlanScenarioJoinsTheSetWhoseOutcomesItFeeds:
    def test_qwens_scenario_joins_the_set_it_feeds_and_the_plans_undo_takes_it_back_out(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Qwen's plan for the owner's first message: 10 new nodes wired into
        the set's four outcomes, saved as "With another set of buildings".
        It joins "1550 Bedford Avenue shade", whose 7 outcomes it feeds, with
        the set's context; the card and the plan's result name the set, and
        the result says its nodes hold no code until Solve writes it. A tab no
        doc binds takes it in the set. The Undo takes it back out: the
        scenarios and their sets are as the plan found them."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        before = _live(user, project)
        body, calls = _ask(client, token, project, att, monkeypatch, [_said(_qwens_plan(1))], message=FIRST)
        card = _landed_plan(body)
        flow = _saved(client, token, project)
        [made] = [s for s in flow["scenarios"] if s["name"] == "With another set of buildings"]
        assert (made["set"], made["context"], made["outcomes"]) == (SHADE_SET, CONTEXT, OUTCOMES)
        assert flow["scenarioSets"] == before["scenarioSets"]
        assert [s for s in flow["scenarios"] if s["id"] != made["id"]] == before["scenarios"]
        assert card["plan"]["scenarios"][0]["set"] == SET_NAME
        told = _told(calls)
        assert "'With another set of buildings' joined the set '1550 Bedford Avenue shade'" in told, told
        assert "10 new nodes in it hold no code yet" in told, told
        assert [(s["id"], s["set"]) for s in _played_scenarios(body, card["changeId"])] == [(made["id"], SHADE_SET)]

        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_live(user, project)) == _graph(before)
        [canvas] = undone.get_json()["canvas"]
        assert canvas["removedScenarioIds"] == [made["id"]]

    def test_a_scenario_that_only_reads_the_sets_context_keeps_a_set_of_its_own(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """One plan saves two scenarios: Qwen's chain, which feeds the set's
        outcomes and joins it, and a step that reads only the set's shared
        context, a loader, and feeds a plot of its own. Context alone joins
        nothing: that one is in a new set of its own, alone."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        plan = _qwens_plan(1)
        plan["nodes"] += [
            {"ref": "lanes", "nodeType": CA, "title": "Measure the streets' shade",
             "intent": "the share of each street in shadow"},
            {"ref": "lanes_plot", "nodeType": VEGA, "title": "Plot: the streets' shade",
             "intent": "each street's share in shadow"},
        ]
        plan["edges"] += [{"from": STREETS, "to": "lanes"}, {"from": "lanes", "to": "lanes_plot"}]
        plan["scenarios"].append({"name": "Streets alone", "nodes": ["lanes"]})
        body, _calls = _ask(client, token, project, att, monkeypatch, [_said(plan)], message=FIRST)
        _landed_plan(body)
        flow = _saved(client, token, project)
        sets = {s["name"]: s["set"] for s in flow["scenarios"]}
        assert sets["With another set of buildings"] == SHADE_SET
        assert sets["Streets alone"] != SHADE_SET
        [streets] = [s for s in flow["scenarios"] if s["name"] == "Streets alone"]
        assert streets["context"] == [STREETS]
        assert [s["name"] for s in flow["scenarios"] if s["set"] == streets["set"]] == ["Streets alone"]
        assert {x["id"]: x["name"] for x in flow["scenarioSets"]} == {
            SHADE_SET: SET_NAME, streets["set"]: "Streets alone",
        }

    def test_a_scenario_that_feeds_the_outcomes_of_two_sets_is_refused_naming_both(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The dataflow Qwen's first plan left on the dev check: "With another
        set of buildings" in a set of its own, feeding the same outcomes as
        "1550 Bedford Avenue shade", as a person can group it. Qwen's second
        plan feeds both sets' outcomes: it is refused, naming both, and the
        dataflow is as it was."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        _ask(client, token, project, att, monkeypatch, [_said(_qwens_plan(1))], message=FIRST)

        def a_set_of_its_own(flow):
            flow["scenarioSets"].append({"id": "set-other", "name": "With another set of buildings"})
            for scenario in flow["scenarios"]:
                if scenario["name"] == "With another set of buildings":
                    scenario["set"] = "set-other"

        _person_writes(user, project, a_set_of_its_own)
        before = _live(user, project)
        assert {s["name"]: s["set"] for s in before["scenarios"]}["With another set of buildings"] == "set-other"
        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_said(_qwens_plan(2, fixed=True)), "Which set should it join?"], message=SECOND)
        told = _told(calls)
        assert ("scenarios[0] 'With the shorter proposal' feeds the shared outcomes of the sets "
                "'1550 Bedford Avenue shade' and 'With another set of buildings', and a scenario joins one set") in told, told
        assert not [p for p in body["content"] if p["type"] == "change"]
        assert _graph(_live(user, project)) == _graph(before)

    @pytest.mark.parametrize("to_b", [True, False])
    def test_the_mint_reads_each_sets_outcomes_as_the_plans_writes_will_keep_them(self, to_b):
        """Set One's scenario First feeds O1; set Two's scenario Second feeds A
        and B, and its outcomes list keeps A alone. The plan removes A, so its
        removals' write fills Second's list again with B, and saves a new
        scenario whose node feeds O1 and, *to_b*, B. The mint reads each list
        as the plan's writes will keep it: with B, the scenario feeds both
        sets' outcomes and the mint refuses it, naming both, where reading
        the list as it is now would tell the card it joins One while the last
        write put it in a new set. Without B, the mint and the landing both
        put it in One."""
        import copy

        from utk_curio.backend.app.agents.application.proposals import plan_scenarios
        from utk_curio.backend.app.projects import scenarios as projects_scenarios

        spec = {"dataflow": {
            "nodes": [{"id": i, "type": CA, "x": 100.0 * k, "y": 0.0, "content": "return 1"}
                      for k, i in enumerate(["L", "P1", "O1", "P2", "A", "B"])],
            "edges": [{"id": f"e{k}", "source": s, "target": t, "targetHandle": "in"}
                      for k, (s, t) in enumerate([("L", "P1"), ("P1", "O1"), ("L", "P2"), ("P2", "A"), ("P2", "B")])],
            "scenarioSets": [{"id": "set1", "name": "One"}, {"id": "set2", "name": "Two"}],
            "scenarios": [
                {"id": "s1", "name": "First", "color": "#2a9d8f", "nodes": ["P1"], "set": "set1",
                 "context": ["L"], "outcomes": ["O1"]},
                {"id": "s2", "name": "Second", "color": "#e76f51", "nodes": ["P2"], "set": "set2",
                 "context": ["L"], "outcomes": ["A"]},
            ],
        }}
        projects_scenarios.normalize_spec_scenarios(spec)
        assert [s["outcomes"] for s in spec["dataflow"]["scenarios"]] == [["O1"], ["A"]]
        plan = {"goal": "g", "nodes": [{"ref": "n", "nodeType": CA, "title": "n", "intent": "n"}],
                "edges": [{"from": "L", "to": "n"}, {"from": "n", "to": "O1", "toHandle": "in_1"},
                          *([{"from": "n", "to": "B", "toHandle": "in_1"}] if to_b else [])],
                "removeNodes": ["A"], "removeEdges": [], "scenarios": [{"name": "New", "nodes": ["n"]}]}
        joins, errors = plan_scenarios.sets_joined(plan, copy.deepcopy(spec["dataflow"]))
        if to_b:
            assert (joins, errors) == ({}, [
                "scenarios[0] 'New' feeds the shared outcomes of the sets 'One' and 'Two', and a scenario joins "
                "one set: connect its nodes to the outcomes of one of them only"])
            return
        assert ({i: x["name"] for i, x in joins.items()}, errors) == ({0: "One"}, [])
        # The landing: the removals' write, then the node, its connections and the last write.
        flow = spec["dataflow"]
        flow["nodes"] = [n for n in flow["nodes"] if n["id"] != "A"]
        flow["edges"] = [e for e in flow["edges"] if "A" not in (e["source"], e["target"])]
        projects_scenarios.normalize_spec_scenarios(spec)
        assert [s["outcomes"] for s in flow["scenarios"]] == [["O1"], ["B"]]
        flow["nodes"].append({"id": "n-id", "type": CA, "x": 0.0, "y": 0.0})
        flow["edges"] += [{"id": "p1", "source": "L", "target": "n-id", "targetHandle": "in"},
                          {"id": "p2", "source": "n-id", "target": "O1", "targetHandle": "in_1"}]
        plan_scenarios.assign_colors(plan, plan_scenarios.existing_scenarios(spec))
        [made] = plan_scenarios.apply_scenarios(spec, {"plan": plan}, {"n": "n-id"}, final=True)
        projects_scenarios.normalize_spec_scenarios(spec)
        assert {s["name"]: s["set"] for s in flow["scenarios"]} == {"First": "set1", "Second": "set2", "New": "set1"}
        assert made["set"] == "set1"


def _took_the_height_node(client, user, token, monkeypatch, *, plan=None):
    """DeepSeek's second message on Crown Heights: "With the proposed
    building" copied with scenario.duplicate, then "Proposal height (ft)" made
    with node.create, its code and its slider, then a plan that feeds the
    copy's buildings' step from it and puts it in the copy's box, an entry
    that names the copy and the node's id. *plan*, given the ids read, writes
    another plan first. The project, the attachment, what was read before the
    plan (``scenario``, ``nodes``, ``edges`` as scenario.duplicate answered,
    ``height``, the node's id, and ``flow``, the dataflow the plan found), the
    turn's body and its calls."""
    project, att = _example(client, user, token, CROWN_HEIGHTS)
    read: dict = {}

    def the_plan(calls) -> str:
        if "flow" not in read:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            read["flow"] = _live(user, project)
            [read["height"]] = [n["id"] for n in read["flow"]["nodes"] if n.get("title") == HEIGHT_TITLE]
            if plan is not None:
                return _said(plan(read))
        return _said({
            "goal": "compare the shade of the proposed building at the height its widget gives",
            "edges": [{"from": read["height"], "to": read["nodes"][PREPARE], "toHandle": "in_2"}],
            "scenarios": [{"scenario": read["scenario"], "nodes": [read["height"]]}],
        })

    create = _tail("node.create", nodeType=CA, title=HEIGHT_TITLE, content=HEIGHT_CODE, widgets=[dict(FEET)])
    body, calls = _ask(client, token, project, att, monkeypatch,
                       [_tail("scenario.duplicate", scenario="With the proposed building"), create, the_plan,
                        the_plan, "Done."],
                       message=SECOND)
    return project, att, read, body, calls


class TestAPlanTakesANodeOnTheCanvasIntoABox:
    def test_deepseeks_height_node_joins_the_copys_box_with_its_code_and_the_plans_undo_takes_it_back_out(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The node node.create made keeps its code, its widget and its id: it
        joins the copy's box and moves below the copy's nodes, from their left
        edge, as a node the plan adds there would; a tab no doc binds moves it
        too. The plan's result says so. The Undo puts the dataflow back as the
        plan found it: the node at its place, out of the box, its code as it
        was, and a tab no doc binds moves it back."""
        from utk_curio.backend.app.scenario_catalog.domain.duplicate_scenario import saved_height

        user, token = user_and_token
        project, att, read, body, calls = _took_the_height_node(client, user, token, monkeypatch)
        told = _told(calls)
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 3, told
        card = _landed_plan(body)
        flow = _saved(client, token, project)
        height = _by_id(flow)[read["height"]]
        found = _by_id(read["flow"])[read["height"]]
        assert (height["content"], height["metadata"]["widgets"], height["title"]) == (
            HEIGHT_CODE, [FEET], HEIGHT_TITLE,
        )
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        [copy_after] = [s for s in flow["scenarios"] if s["id"] == read["scenario"]]
        assert copy_after["nodes"] == [*copy_before["nodes"], read["height"]]
        assert copy_after["set"] == SHADE_SET
        assert not [s for s in flow["scenarios"] if s["id"] != read["scenario"] and read["height"] in s["nodes"]]
        copies = [_by_id(flow)[n] for n in copy_before["nodes"]]
        assert height["x"] == min(c["x"] for c in copies)
        assert height["y"] > max(c["y"] + saved_height(c) for c in copies)
        assert (found["x"], found["y"]) != (height["x"], height["y"])
        assert any((e["source"], e["target"], e.get("targetHandle")) == (read["height"], read["nodes"][PREPARE], "in_2")
                   for e in flow["edges"])
        assert "It took 'Proposal height (ft)', on the canvas already, into the box of" in told, told
        assert [row["label"] for row in card["plan"]["scenarios"][0]["nodes"]] == [HEIGHT_TITLE]
        # A tab no doc binds moves the node into the box, by its id.
        [landed] = [c for c in body["changes"] if c["changeId"] == card["changeId"]]
        moved = [m for step in landed["steps"]
                 for m in (step["canvas"] if isinstance(step["canvas"], list) else [step["canvas"]])
                 if m.get("movedNodes")]
        assert [m["movedNodes"] for m in moved] == [[{"id": read["height"], "x": height["x"], "y": height["y"]}]]

        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_live(user, project)) == _graph(read["flow"])
        [canvas] = undone.get_json()["canvas"]
        assert canvas["movedNodes"] == [{"id": read["height"], "x": found["x"], "y": found["y"]}]
        assert [(s["id"], s["nodes"]) for s in canvas["scenarios"]] == [(read["scenario"], copy_before["nodes"])]
        assert canvas["removedNodeIds"] == []

    def test_the_node_is_dragged_from_its_place_into_the_box_before_the_plan_connects_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The plan moves the node into the copy's box as a person drags a
        node: the Dataflow Builder's cursor takes the node's outline from its
        place to where its top-left lands in the box, and the node lands
        there as the drop ends, in a step of its own before the step that
        connects it. The step's drag is in the change, for a tab no doc
        binds."""
        user, token = user_and_token
        project, att, read, body, calls = _took_the_height_node(client, user, token, monkeypatch)
        card = _landed_plan(body)
        height = _by_id(_saved(client, token, project))[read["height"]]
        found = _by_id(read["flow"])[read["height"]]
        [landed] = [c for c in body["changes"] if c["changeId"] == card["changeId"]]
        steps = landed["steps"]

        def mutations(step) -> list:
            return step["canvas"] if isinstance(step["canvas"], list) else [step["canvas"]]

        moves = [i for i, step in enumerate(steps) if any(m.get("movedNodes") for m in mutations(step))]
        assert len(moves) == 1, steps
        dragged = steps[moves[0]].get("dragged")
        assert dragged, f"the node moved into the box with no drag: {steps[moves[0]]}"
        assert dragged["user"]["name"] == "Dataflow Builder", dragged
        carrying = dragged["carrying"]
        assert (carrying["kind"], carrying["onto"]) == ("move", None), carrying
        assert carrying["from"] == {"node": read["height"], "x": found["x"], "y": found["y"]}, carrying
        assert carrying["node"] == {"type": CA, "label": HEIGHT_TITLE}, carrying
        assert (dragged["pointer"]["x"], dragged["pointer"]["y"]) == (height["x"], height["y"]), dragged
        connects = [i for i, step in enumerate(steps) if any(m.get("edges") for m in mutations(step))]
        assert connects and moves[0] < min(connects), steps

    def test_the_plans_undo_after_someone_edits_the_nodes_code_is_refused_and_keeps_the_edit(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The node the plan took was on the canvas before it, so it is not the
        plan's own: a change to its code after the plan refuses the plan's
        Undo, as a change to any node outside the plan's own does, and the
        edit stays."""
        user, token = user_and_token
        project, att, read, body, calls = _took_the_height_node(client, user, token, monkeypatch)
        card = _landed_plan(body)

        def edits(flow):
            for node in flow["nodes"]:
                if node["id"] == read["height"]:
                    node["content"] = HEIGHT_CODE.replace("0.3048", "0.305")

        _person_writes(user, project, edits)
        held = _live(user, project)
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        assert _graph(_live(user, project)) == _graph(held)
        assert _by_id(held)[read["height"]]["content"].endswith("* 0.305")

    def test_an_entry_naming_a_node_another_scenario_holds_reads_or_feeds_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The entry that names the copy takes no node of another box, and no
        node another scenario reads or feeds, such as the loader of the
        buildings, which every scenario of the set reads: each is refused,
        naming the scenario that holds it or those that read it, and the
        model's next plan, with the node node.create made, lands."""
        user, token = user_and_token

        def wrong(read) -> dict:
            return {
                "goal": "compare the shade of the proposed building at the height its widget gives",
                "edges": [{"from": read["height"], "to": read["nodes"][PREPARE], "toHandle": "in_2"}],
                "scenarios": [{"scenario": read["scenario"], "nodes": [read["height"], PREPARE, BUILDINGS]}],
            }

        project, _att, read, body, calls = _took_the_height_node(client, user, token, monkeypatch, plan=wrong)
        told = _told(calls)
        [copy_name] = [s["name"] for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        assert (f"scenarios[0] {copy_name!r}: {PREPARE!r} is already in the scenario 'With the proposed building'"
                in told), told
        assert (f"scenarios[0] {copy_name!r}: {BUILDINGS!r} is in the shared context or outcomes of "
                "'Without the proposed building' and 'With the proposed building'") in told, told
        _landed_plan(body)
        [copy_after] = [s for s in _saved(client, token, project)["scenarios"] if s["id"] == read["scenario"]]
        assert read["height"] in copy_after["nodes"]
        assert BUILDINGS not in copy_after["nodes"] and PREPARE not in copy_after["nodes"]

    def test_a_new_scenario_that_boxes_a_node_other_scenarios_read_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan's new scenario takes no such node either: a selection of the
        buildings loader, which every scenario of the set reads, would cut it
        from their shared context. It is refused, naming them, and nothing
        lands."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        before = _live(user, project)
        plan = {
            "goal": "the buildings in a scenario of their own",
            "nodes": [{"ref": "x", "nodeType": CA, "title": "Count the buildings", "intent": "how many there are"}],
            "edges": [{"from": BUILDINGS, "to": "x"}],
            "scenarios": [{"name": "Loader box", "nodes": [BUILDINGS, "x"]}],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, [_said(plan), "I could not box it."],
                           message="put the buildings loader in a scenario of its own")
        told = _told(calls)
        assert (f"scenarios[0] 'Loader box': {BUILDINGS!r} is in the shared context or outcomes of "
                "'Without the proposed building' and 'With the proposed building'") in told, told
        assert not [p for p in body["content"] if p["type"] == "change"]
        assert _graph(_live(user, project)) == _graph(before)

    @pytest.mark.parametrize("removed", ["A", "P2"])
    def test_a_box_takes_no_node_the_lists_hold_once_the_plans_removals_are_written(
        self, client, user_and_token, tmp_curio, monkeypatch, removed,
    ):
        """Set Two's scenario Second, on P2, feeds A and B, and its outcomes
        list keeps A alone. A plan's new box reads the scenarios' lists as the
        plan's removals' write leaves them, as the set it joins is read. A
        plan that removes A, which fills Second's list again with B, may not
        box B: the last write would leave Second no outcomes. A plan that
        removes P2, Second's box, which empties Second's lists, may box A,
        which no list holds then."""
        user, token = user_and_token
        nodes = [{"id": node_id, "type": CA, "title": title, "goal": title, "content": "return 1", "x": 300 * k, "y": 0}
                 for k, (node_id, title) in enumerate([("L", "Load"), ("P1", "First step"), ("O1", "First outcome"),
                                                       ("P2", "Second step"), ("A", "Outcome A"), ("B", "Outcome B")])]
        edges = [{"id": f"e{k}", "source": s, "target": t, "sourceHandle": "out", "targetHandle": "in"}
                 for k, (s, t) in enumerate([("L", "P1"), ("P1", "O1"), ("L", "P2"), ("P2", "A"), ("P2", "B")])]
        project, att = _setup(client, user, token, coord=DFB, nodes=nodes, edges=edges)
        _person_writes(user, project, lambda flow: flow.update(
            scenarioSets=[{"id": "set1", "name": "One"}, {"id": "set2", "name": "Two"}],
            scenarios=[
                {"id": "s1", "name": "First", "color": "#2a9d8f", "nodes": ["P1"], "set": "set1",
                 "context": ["L"], "outcomes": ["O1"]},
                {"id": "s2", "name": "Second", "color": "#e76f51", "nodes": ["P2"], "set": "set2",
                 "context": ["L"], "outcomes": ["A"]},
            ]))
        before = _live(user, project)
        assert {s["name"]: s["outcomes"] for s in before["scenarios"]} == {"First": ["O1"], "Second": ["A"]}
        boxed = "B" if removed == "A" else "A"
        plan = {
            "goal": f"count what {boxed} gives",
            "nodes": [{"ref": "x", "nodeType": CA, "title": f"Count {boxed}", "intent": f"count what {boxed} gives"}],
            "edges": [{"from": boxed, "to": "x"}],
            "removeNodes": [removed],
            "scenarios": [{"name": "Box", "nodes": [boxed, "x"]}],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, [_said(plan), "Done."],
                           message=f"put {boxed} in a scenario of its own")
        told = _told(calls)
        if removed == "A":
            assert "scenarios[0] 'Box': 'B' is in the shared context or outcomes of 'Second'" in told, told
            assert not [p for p in body["content"] if p["type"] == "change"]
            assert _graph(_live(user, project)) == _graph(before)
            return
        assert "is in the shared context or outcomes of" not in told, told
        _landed_plan(body)
        [box] = [s for s in _saved(client, token, project)["scenarios"] if s["name"] == "Box"]
        assert "A" in box["nodes"] and len(box["nodes"]) == 2

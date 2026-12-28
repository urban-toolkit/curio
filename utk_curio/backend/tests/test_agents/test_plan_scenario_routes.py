"""A Dataflow Builder plan's widgets and scenarios (#662) through the real
mint and the plan as it lands, whole, with its scenarios checked again after
it waited for a person. The node.create lane's widgets too.

The plan grammar is in ``test_plan_scenarios.py``. The helpers are the plan
route tests' own, reached through their module so this one collects none of
their tests.
"""
from __future__ import annotations

import json

import pytest

from utk_curio import shipped
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _tool_results

CA = "curio.builtin/python-computation"
POOL = "curio.builtin/data-pool"
VIEW = "curio.builtin/vis-simple"

#: Simple View as the built-in package ships it: a template with neither code
#: nor a spec, whose one widget, Time column, its own body reads.
SIMPLE_VIEW = next(
    template
    for template in json.loads((shipped.path("packages") / "curio.builtin@1" / "manifest.json").read_text(encoding="utf-8"))["templates"]
    if template["id"] == "vis-simple"
)
TIME_COLUMN = {"name": "time_column", "type": "text", "label": "Time column", "default": "t_s"}

#: The test builtin package of the plan route tests.
TEMPLATES = [
    {"id": "python-computation", "label": "Python Computation", "category": "computation",
     "engine": "python", "editor": "code", "description": "Run python analysis code.",
     "hasWidgets": True,
     "inputPorts": [{"types": ["DATAFRAME", "JSON"], "cardinality": "[1,n]"}],
     "outputPorts": [{"types": ["DATAFRAME", "JSON"], "cardinality": "1"}]},
    {"id": "data-pool", "label": "Data Pool", "category": "data", "engine": "python", "editor": "none",
     "hasCode": False, "description": "Holds data.",
     "inputPorts": [{"types": ["DATAFRAME", "JSON"], "cardinality": "1"}],
     "outputPorts": [{"types": ["DATAFRAME", "JSON"], "cardinality": "1"}]},
]

FACTOR = {"name": "height_factor", "type": "number", "label": "Height factor", "default": 1,
          "options": {"min": 0.5, "max": 4, "step": 0.5}}


def _plan(**extra) -> dict:
    plan = {
        "goal": "compare real and doubled building heights",
        "nodes": [
            {"ref": "buildings", "nodeType": CA, "title": "Buildings", "intent": "a frame of building heights"},
            {"ref": "shadows", "nodeType": CA, "title": "Shadows", "intent": "shadow length per building",
             "widgets": [dict(FACTOR)]},
            {"ref": "compare", "nodeType": CA, "title": "Compare", "intent": "mean shadow per scenario"},
        ],
        "edges": [
            {"from": "buildings", "to": "shadows"},
            {"from": "shadows", "to": "compare"},
            {"from": "shadows_tall", "to": "compare"},
        ],
        "scenarios": [
            {"name": "Real heights", "nodes": ["shadows"], "description": "the heights as mapped"},
            {"name": "Twice as tall", "duplicateOf": "Real heights", "copies": {"shadows": "shadows_tall"},
             "values": {"shadows_tall": {"height_factor": 2}}},
        ],
    }
    plan.update(extra)
    if plan.get("scenarios") is None:
        # No duplicate, so no copy for the comparison to read.
        plan.pop("scenarios", None)
        plan["edges"] = [e for e in plan["edges"] if e["from"] != "shadows_tall"]
    return plan


def _reply(plan: dict) -> str:
    return "Here is the plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"


def _land(client, user, token, project_id, monkeypatch, plan=None, *, replies=None, before_run=None,
          templates=TEMPLATES):
    """The plan the turn landed (its change card, with ``canvas``), or None."""
    helper = routes.TestDataflowPlanMint()
    att_id, calls = helper._setup(
        client, user, token, project_id, monkeypatch,
        replies=replies or [_reply(plan or _plan())], templates=templates,
    )
    if before_run is not None:
        before_run()
    r = helper._run(client, token, project_id, att_id)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert not [p for p in body["content"] if p["type"] == "proposal"], "a plan waited for review"
    landed = any(p.get("kind") == "plan" for p in routes._changes(body))
    return att_id, (routes._landed_plan(body) if landed else None), calls


def _spec(user, project_id) -> dict:
    return routes.TestDataflowPlanApply()._spec(user, project_id)


def _write_spec(user, project_id, spec) -> None:
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    projects_storage.write_spec(_user_dir_key(user), project_id, spec)


class TestThePlanCard:
    def test_the_card_names_each_scenario_its_nodes_the_copy_and_the_lever(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token
        _, card, _ = _land(client, user, token, alice_project, monkeypatch)
        assert card["status"] == "applied"
        assert card["summary"] == "Plan · 4 nodes, 4 edges, 2 scenarios"
        plan = card["plan"]
        # The two scenarios take the canvas's first two colors, in turn.
        assert plan["scenarios"] == [
            {"name": "Real heights", "color": "#3567c7", "description": "the heights as mapped",
             "nodes": [{"ref": "shadows", "label": "Shadows"}]},
            {"name": "Twice as tall", "color": "#e86a3c", "duplicateOf": "Real heights",
             "values": {"shadows_tall": {"height_factor": 2}},
             "nodes": [{"ref": "shadows_tall", "label": "Shadows"}]},
        ]
        rows = {n["ref"]: n for n in plan["nodes"]}
        assert rows["shadows"]["scenario"] == "Real heights"
        assert rows["shadows_tall"]["scenario"] == "Twice as tall"
        assert rows["shadows_tall"]["copyOf"] == "shadows"
        assert rows["shadows_tall"]["widgets"] == [{**{k: FACTOR[k] for k in ("name", "type", "label", "default")}, "value": 2}]
        assert "scenario" not in rows["buildings"] and "widgets" not in rows["buildings"]
        # A copy's connections read apart from its original's.
        labels = {(e["fromLabel"], e["toLabel"]) for e in plan["edges"]}
        assert ("Buildings", "Shadows (Twice as tall)") in labels
        assert ("Shadows (Real heights)", "Compare") in labels
        assert "Scenario Twice as tall (a copy of Real heights): Shadows" in card["preview"]

    def test_a_node_another_scenario_holds_is_refused_and_the_model_told_why(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token

        def held():
            spec = _spec(user, alice_project)
            spec["dataflow"]["scenarios"] = [{"id": "s0", "name": "Baseline", "color": "#3567c7", "nodes": ["n1"]}]
            _write_spec(user, alice_project, spec)

        bad = _plan(scenarios=None)
        bad["scenarios"] = [{"name": "Mine", "nodes": ["n1", "shadows"]}]
        fixed = _plan(scenarios=None)
        fixed["scenarios"] = [{"name": "Mine", "nodes": ["shadows"]}]
        _, card, calls = _land(
            client, user, token, alice_project, monkeypatch,
            replies=[_reply(bad), _reply(fixed)], before_run=held,
        )
        feedback = calls[1][-1]["content"]
        assert "'n1' is already in the scenario 'Baseline': a node belongs to one scenario" in feedback
        # The corrected plan landed, and takes the color the dataflow's own scenario does not wear.
        assert card["plan"]["scenarios"][0]["color"] == "#e86a3c"

    def test_a_scenario_named_like_one_the_dataflow_has_is_refused_and_the_model_told_why(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        """Scenario chips color and order a dataflow's scenarios by name, so a
        plan saves no second scenario under a name the dataflow gives one."""
        user, token = user_and_token

        def named():
            spec = _spec(user, alice_project)
            spec["dataflow"]["scenarios"] = [{"id": "s0", "name": "Real heights", "color": "#3567c7", "nodes": ["n1"]}]
            _write_spec(user, alice_project, spec)

        renamed = _plan()
        renamed["scenarios"][0]["name"] = "Mapped heights"
        renamed["scenarios"][1]["duplicateOf"] = "Mapped heights"
        _, card, calls = _land(
            client, user, token, alice_project, monkeypatch,
            replies=[_reply(_plan()), _reply(renamed)], before_run=named,
        )
        assert len(calls) == 2, "a plan naming a scenario as the dataflow already does landed"
        assert "the dataflow already has a scenario named 'Real heights'" in calls[1][-1]["content"]
        assert [s["name"] for s in card["plan"]["scenarios"]] == ["Mapped heights", "Twice as tall"]

    def test_a_scenario_named_like_one_the_dataflow_has_in_another_case_is_refused_naming_the_dataflows(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        """The mint reads a scenario's name as the plan's grammar and its title
        check do, case and runs of spaces aside, and names the dataflow's
        scenario as it is written. Review of #1666, round 3 (R2)."""
        user, token = user_and_token

        def named():
            spec = _spec(user, alice_project)
            spec["dataflow"]["scenarios"] = [{"id": "s0", "name": "Real heights", "color": "#3567c7", "nodes": ["n1"]}]
            _write_spec(user, alice_project, spec)

        alike = _plan()
        alike["scenarios"][0]["name"] = alike["scenarios"][1]["duplicateOf"] = "real  Heights"
        renamed = _plan()
        renamed["scenarios"][0]["name"] = renamed["scenarios"][1]["duplicateOf"] = "Mapped heights"
        _, card, calls = _land(
            client, user, token, alice_project, monkeypatch,
            replies=[_reply(alike), _reply(renamed)], before_run=named,
        )
        assert len(calls) == 2, "a plan naming a scenario as the dataflow does, in another case, landed"
        feedback = calls[1][-1]["content"]
        assert "scenarios[0] 'real  Heights': the dataflow already has a scenario named 'Real heights'" in feedback, feedback
        assert [s["name"] for s in card["plan"]["scenarios"]] == ["Mapped heights", "Twice as tall"]

    def test_widgets_on_a_node_that_holds_no_code_are_refused(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token
        pooled = _plan(scenarios=None)
        pooled["nodes"].append({"ref": "pool", "nodeType": POOL, "title": "Pool", "intent": "hold it",
                                "widgets": [dict(FACTOR)]})
        _, card, calls = _land(
            client, user, token, alice_project, monkeypatch,
            replies=[_reply(pooled), _reply(_plan(scenarios=None))],
        )
        assert "plan node 'pool' (Data Pool) cannot hold widgets" in calls[1][-1]["content"]
        assert "pool" not in {n["ref"] for n in card["plan"]["nodes"]}

    def test_a_value_for_a_widget_the_node_has_not_is_refused_naming_its_widgets(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        """A duplicate's value for a widget neither the plan nor the node's
        template declares is refused to the model, naming the widgets the
        node holds, and the fixed plan lands."""
        user, token = user_and_token
        unknown = _plan()
        unknown["scenarios"][1]["values"] = {"shadows_tall": {"height": 2}}
        _, card, calls = _land(
            client, user, token, alice_project, monkeypatch, replies=[_reply(unknown), _reply(_plan())],
        )
        assert len(calls) == 2, "a plan setting a widget the node has not landed"
        assert (
            "scenarios[1].values.shadows_tall.height: the node has no widget named 'height' (it has height_factor)"
        ) in calls[1][-1]["content"]
        assert card["plan"]["scenarios"][1]["values"] == {"shadows_tall": {"height_factor": 2}}


class TestThePlanLands:
    def test_the_plan_writes_the_widgets_the_lineage_and_both_scenarios(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        from utk_curio.backend.app.projects.scenarios import scenario_problems

        user, token = user_and_token
        _att_id, card, _ = _land(client, user, token, alice_project, monkeypatch)
        canvas = card["canvas"]
        spec = _spec(user, alice_project)
        nodes = [n for n in spec["dataflow"]["nodes"] if n["id"] != "n1"]
        shadows = next(n for n in nodes if n["goal"].startswith("Shadows") and "copiedFrom" not in n.get("metadata", {}))
        copy = next(n for n in nodes if "copiedFrom" in n.get("metadata", {}))
        assert shadows["metadata"]["widgets"] == [FACTOR]
        assert copy["metadata"] == {"widgets": [{**FACTOR, "value": 2}], "copiedFrom": [shadows["id"]]}
        # A plan names its nodes, a copy as its original: the title its header shows.
        assert (shadows["title"], copy["title"]) == ("Shadows", "Shadows")
        assert copy["goal"] == shadows["goal"]
        keep = ("id", "name", "color", "description", "nodes")
        assert [{k: s[k] for k in keep if k in s} for s in spec["dataflow"]["scenarios"]] == [
            {"id": canvas["scenarios"][0]["id"], "name": "Real heights", "color": "#3567c7",
             "description": "the heights as mapped", "nodes": [shadows["id"]]},
            {"id": canvas["scenarios"][1]["id"], "name": "Twice as tall", "color": "#e86a3c",
             "nodes": [copy["id"]]},
        ]
        # Both in one set: they read the same buildings and feed one comparison.
        assert len({s["set"] for s in spec["dataflow"]["scenarios"]}) == 1
        assert canvas["scenarios"] == spec["dataflow"]["scenarios"]
        assert scenario_problems(spec) == []
        # The copy reads the same context, and the comparison reads both on circles of its own.
        buildings = next(n for n in nodes if n["goal"].startswith("Buildings"))
        compare = next(n for n in nodes if n["goal"].startswith("Compare"))
        into = {(e["source"], e["target"]): e.get("targetHandle") for e in spec["dataflow"]["edges"]}
        assert (buildings["id"], copy["id"]) in into
        assert {into[(shadows["id"], compare["id"])], into[(copy["id"], compare["id"])]} == {"in", "in_1"}
        # The bridge carries the widgets and the lineage to the live canvas.
        created = {n["id"]: n for n in canvas["nodes"]}
        assert created[copy["id"]]["metadata"]["copiedFrom"] == [shadows["id"]]
        assert (created[shadows["id"]]["title"], created[copy["id"]]["title"]) == ("Shadows", "Shadows")
        # And the agent reads the scenarios back with their parts.
        from utk_curio.backend.app.agents.application import tools
        from utk_curio.backend.app.projects.services import _user_dir_key

        _, text = tools.execute_read_tool(
            "dataflow.read", user_key=_user_dir_key(user), project_id=alice_project, target=None, params={}
        )
        read = {s["name"]: s for s in json.loads(text)["scenarios"]}
        assert read["Twice as tall"]["context"] == [buildings["id"]]
        assert read["Twice as tall"]["nodes"] == [copy["id"]]
        assert "levers" not in read["Twice as tall"]
        # What it feeds: the comparison, which reads both scenarios.
        assert read["Twice as tall"]["outcomes"] == read["Real heights"]["outcomes"] == [compare["id"]]
        assert read["Twice as tall"]["set"] == read["Real heights"]["set"]
        # The planner's ledger says which scenarios are saved, across reloads.
        cards = client.get(f"/api/agents/projects/{alice_project}/attachments", headers=_auth(token)).get_json()
        planner = next(c for c in cards["attachments"] if c["attachmentId"] == _att_id)
        assert planner["planProposal"]["scenarioStates"] == {"0": "applied", "1": "applied"}

    def _wait_for_ana_in_n2(self, user, project_id, monkeypatch, scenario):
        """The canvas gets a second node, n2, the plan removes; Ana holds it and,
        while the plan waits for her, saves *scenario*, then leaves."""
        import time as real_time
        from types import SimpleNamespace

        from utk_curio.backend.app.agents.application.proposals import changes
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.collaboration import room_state
        from utk_curio.backend.app.projects.services import _user_dir_key

        held = {"by": "Ana"}
        real_snapshot = room_state.snapshot

        def _snapshot(room):
            out = dict(real_snapshot(room) or {})
            if held["by"]:
                out["locks"] = {"n2": {"user_id": "someone-else", "name": held["by"]}}
            return out

        def _sleep(seconds):
            if held["by"]:
                spec = dataflow_docs.live(_user_dir_key(user), project_id)
                spec["dataflow"]["scenarios"] = [dict(scenario)]
                dataflow_docs.write(_user_dir_key(user), project_id, spec, dataflow_docs.person("someone-else", "edit"))
                held["by"] = None

        def second_node():
            spec = _spec(user, project_id)
            spec["dataflow"]["nodes"].append({"id": "n2", "content": "print(2)", "x": 10, "y": 400})
            _write_spec(user, project_id, spec)

        monkeypatch.setattr(room_state, "snapshot", _snapshot)
        monkeypatch.setattr(changes, "time", SimpleNamespace(monotonic=real_time.monotonic, sleep=_sleep))
        return held, second_node

    def test_a_scenario_whose_node_was_taken_while_the_plan_waited_refuses_it(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        """A scenario a person saved while the plan waited for them, holding a
        node the plan's scenario names: the plan lands nothing, never a
        scenario written over the person's."""
        user, token = user_and_token
        mine = _plan(scenarios=None, removeNodes=["n2"])
        mine["scenarios"] = [{"name": "Mine", "nodes": ["n1", "shadows"]}]
        held, second_node = self._wait_for_ana_in_n2(
            user, alice_project, monkeypatch, {"id": "s0", "name": "Theirs", "color": "#3567c7", "nodes": ["n1"]},
        )
        _, card, calls = _land(client, user, token, alice_project, monkeypatch,
                               replies=[_reply(mine), "Ana saved one."], before_run=second_node)
        assert held["by"] is None, "the plan never waited for Ana"
        assert card is None
        assert "the scenario Mine the plan saves" in calls[-1][-1]["content"]
        spec = _spec(user, alice_project)
        assert [s["name"] for s in spec["dataflow"]["scenarios"]] == ["Theirs"]
        assert {n["id"] for n in spec["dataflow"]["nodes"]} == {"n1", "n2"}

    @pytest.mark.parametrize("theirs", ["Mine", "mine"])
    def test_a_scenario_whose_name_was_taken_while_the_plan_waited_refuses_it(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch, theirs
    ):
        """The person named a scenario as the plan does while it waited for
        them, or by a name that reads as the plan's, case aside (review of
        #1666, round 3, R2): the plan's is never saved beside theirs under
        one name."""
        user, token = user_and_token
        mine = _plan(scenarios=None, removeNodes=["n2"])
        mine["scenarios"] = [{"name": "Mine", "nodes": ["shadows"]}]
        held, second_node = self._wait_for_ana_in_n2(
            user, alice_project, monkeypatch, {"id": "s0", "name": theirs, "color": "#3567c7", "nodes": ["n1"]},
        )
        _, card, calls = _land(client, user, token, alice_project, monkeypatch,
                               replies=[_reply(mine), "Ana saved one."], before_run=second_node)
        assert held["by"] is None, "the plan never waited for Ana"
        assert card is None
        assert [s["id"] for s in _spec(user, alice_project)["dataflow"]["scenarios"]] == ["s0"]

    def test_no_apply_saves_a_scenario_whose_name_reads_as_one_the_dataflow_has(self):
        """The whole-plan apply and the per-node one save a plan's scenarios
        through one function, which reads a name as the mint does, case and
        runs of spaces aside. Review of #1666, round 3 (R2)."""
        from utk_curio.backend.app.agents.application.proposals import plan_scenarios

        spec = {"dataflow": {
            "nodes": [{"id": "n1"}, {"id": "n2"}],
            "scenarios": [{"id": "s0", "name": "mine", "color": "#3567c7", "nodes": ["n1"]}],
        }}
        proposal = {"plan": {"scenarios": [{"name": "Mine", "color": "#e86a3c", "nodes": ["n2"]}]}}
        assert plan_scenarios.apply_scenarios(spec, proposal, {}, final=True) == []
        assert proposal["scenarioStates"] == {"0": "refused"}
        assert [s["name"] for s in spec["dataflow"]["scenarios"]] == ["mine"]


class TestTheSetsAPlanLeaves:
    def test_a_plan_that_removes_a_node_of_a_scenarios_context_leaves_its_sets_normalized(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        """A scenario on the canvas reads n1, its shared context: a plan that
        removes n1 lands, and the scenario's context no longer names it, the
        scenario still in the set the dataflow lists."""
        user, token = user_and_token

        def with_a_scenario():
            spec = _spec(user, alice_project)
            spec["dataflow"]["nodes"].append({"id": "n2", "type": CA, "content": "print(2)", "x": 10, "y": 400})
            spec["dataflow"]["edges"] = [
                {"id": "n1-n2", "source": "n1", "target": "n2", "sourceHandle": "out", "targetHandle": "in"},
            ]
            spec["dataflow"]["scenarios"] = [{"id": "s1", "name": "Mine", "color": "#3567c7", "nodes": ["n2"],
                                              "set": "set-s1", "context": ["n1"], "outcomes": []}]
            spec["dataflow"]["scenarioSets"] = [{"id": "set-s1", "name": "Mine alone"}]
            _write_spec(user, alice_project, spec)

        plan = {"goal": "drop the loader", "removeNodes": ["n1"]}
        _, card, _ = _land(client, user, token, alice_project, monkeypatch, plan, before_run=with_a_scenario)
        assert card is not None, "the plan never landed"
        spec = _spec(user, alice_project)
        assert [n["id"] for n in spec["dataflow"]["nodes"]] == ["n2"]
        (scenario,) = spec["dataflow"]["scenarios"]
        assert (scenario["set"], scenario["context"], scenario["outcomes"]) == ("set-s1", [], [])
        assert spec["dataflow"]["scenarioSets"] == [{"id": "set-s1", "name": "Mine alone"}]


class TestNodeCreateWidgets:
    def test_a_created_node_keeps_the_widgets_its_code_reads(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token
        helper = routes.TestNodeCreate()
        reply = helper._create_tail_json(
            content="return input_0 * [!! factor !!]", widgets=[{"name": "factor", "type": "number", "default": 2}],
        )
        att_id, _ = helper._setup(client, user=user, token=token, project_id=alice_project, monkeypatch=monkeypatch,
                                  replies=[reply, "Added it."])
        body = helper._run(client, token, alice_project, att_id).get_json()
        [card] = routes._changes(body)
        assert card["summary"].endswith("· widgets factor")
        created = helper._created(body)
        assert created["metadata"] == {"widgets": [{"name": "factor", "type": "number", "default": 2}]}
        stored = next(n for n in helper._spec_nodes(user, alice_project) if n["id"] == created["id"])
        assert stored["metadata"]["widgets"] == [{"name": "factor", "type": "number", "default": 2}]

    def test_a_wrong_widget_is_refused_to_the_model(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token
        helper = routes.TestNodeCreate()
        reply = helper._create_tail_json(content="return 1", widgets=[{"name": "f", "type": "slider"}])
        att_id, calls = helper._setup(client, user=user, token=token, project_id=alice_project,
                                      monkeypatch=monkeypatch, replies=[reply, "done"])
        r = helper._run(client, token, alice_project, att_id)
        assert all(p["type"] not in ("proposal", "change") for p in r.get_json()["content"])
        assert "params.widgets[0] ('f'): A slider needs a minimum and a maximum." in calls[1][-1]["content"]


class TestAViewsTimeColumnInAPlanOrANodeCreate:
    """Simple View has neither code nor a spec: its one widget, Time column,
    is its template's, which its own body reads. A plan and a node.create set
    it by name, as they set a chart's widgets, and refuse a widget of another
    name, which only a node's code or spec places, naming the ones it holds."""

    TEMPLATES = [*TEMPLATES, SIMPLE_VIEW]

    @staticmethod
    def _plan(widgets) -> dict:
        return {
            "goal": "play the walk beside the objects it shows",
            "nodes": [
                {"ref": "objects", "nodeType": CA, "title": "Objects", "intent": "one row per object, first seen at start_s"},
                {"ref": "walk", "nodeType": VIEW, "title": "Walk", "intent": "play the walk", "widgets": widgets},
            ],
            "edges": [{"from": "objects", "to": "walk"}],
        }

    def _create(self, client, user, token, project_id, monkeypatch, widgets):
        """A node.create of a Simple View with *widgets*: what the model was
        told of it, and the turn's body."""
        from utk_curio.backend.app.projects.services import _user_dir_key

        helper = routes.TestNodeCreate()
        reply = helper._create_tail_json(nodeType=VIEW, title="Walk", widgets=widgets)
        att_id, calls = helper._setup(client, user=user, token=token, project_id=project_id,
                                      monkeypatch=monkeypatch, replies=[reply, "Added it."])
        helper._write_builtin_package(_user_dir_key(user), templates=self.TEMPLATES)
        body = helper._run(client, token, project_id, att_id).get_json()
        return _tool_results(calls[-1], "node.create"), body

    def test_a_plan_sets_it_by_name(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        _, card, calls = _land(
            client, user, token, alice_project, monkeypatch,
            replies=[_reply(self._plan([{"name": "time_column", "type": "text", "value": "start_s"}])), "Done."],
            templates=self.TEMPLATES,
        )
        assert card is not None, calls[-1][-1]["content"]
        walk = next(n for n in _spec(user, alice_project)["dataflow"]["nodes"] if n.get("type", "").startswith(VIEW))
        assert walk["metadata"]["widgets"] == [{**TIME_COLUMN, "value": "start_s"}]

    def test_a_plan_refuses_a_widget_its_template_does_not_declare(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token
        _, card, calls = _land(
            client, user, token, alice_project, monkeypatch,
            replies=[_reply(self._plan([dict(FACTOR)])), _reply(self._plan([]))],
            templates=self.TEMPLATES,
        )
        assert (
            "plan node 'walk' (Simple View) holds only its template's widgets (time_column), which it reads "
            "itself; any other widget (height_factor) is placed in a node's code or spec"
        ) in calls[1][-1]["content"]
        assert card is not None, "the fixed plan did not land"

    def test_a_node_create_sets_it_by_name(self, client, user_and_token, tmp_curio, alice_project, monkeypatch):
        user, token = user_and_token
        said, body = self._create(client, user, token, alice_project, monkeypatch,
                                  [{"name": "time_column", "type": "text", "value": "start_s"}])
        assert said and said[0].startswith("[tool result] node.create: applied"), said
        created = routes.TestNodeCreate()._created(body)
        assert created["metadata"]["widgets"] == [{**TIME_COLUMN, "value": "start_s"}]
        stored = next(n for n in routes.TestNodeCreate()._spec_nodes(user, alice_project) if n["id"] == created["id"])
        assert stored["metadata"]["widgets"] == [{**TIME_COLUMN, "value": "start_s"}]

    def test_a_node_create_refuses_a_widget_its_template_does_not_declare(
        self, client, user_and_token, tmp_curio, alice_project, monkeypatch
    ):
        user, token = user_and_token
        said, body = self._create(client, user, token, alice_project, monkeypatch, [dict(FACTOR)])
        assert all(p["type"] not in ("proposal", "change") for p in body["content"])
        assert said and (
            "params.widgets: a Simple View node holds only its template's widgets (time_column), which it reads "
            "itself; any other widget (height_factor) is placed in a node's code or spec"
        ) in said[0], said

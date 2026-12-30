"""``scenario.duplicate``, a plan that grows the copy, and the taken circle (#662).

The Dataflow Builder copies a scenario on the canvas as the In project card's
Duplicate scenario does, and answers the copy's ids by its originals'. A plan
then changes the copy: a step it adds put in the copy's box (a scenario entry
that names the copy), the copy's connections moved onto that step with
``removeEdges``, and the copy connected to the set's shared outcomes, two
charts that stack their inputs. The copy's outcomes, empty while it feeds
nothing, are filled with what it feeds once a plan connects it, as every save
fills an empty list; a list someone picked is kept, but for a node its
scenario no longer feeds, which every save drops: a plan's connection deleted
after it drops its plot, and the plan's Undo is taken still. The chat's Undo
takes back each change, the fill among them: the Undo of a plan that only
filled that list puts back the list alone, so a rename made after the plan,
of the copy or of another scenario, stays, while a plan that puts a node in
the copy wrote the scenarios, and a change to another one after it refuses
its Undo. A plan whose own removal cuts a list, leaving "With the proposed
building" not feeding the plot of each day, hands that list alone as well,
and its Undo puts the list back with the connection, a rename of the other
scenario kept. A plan's connection to an input circle another connection holds is
refused, naming that connection and the free circles, and lands once the
plan removes that connection.

On two dataflows: Crown Heights as Curio shipped it when the models wrote the
plans these tests hold, its set "1550 Bedford Avenue shade" of two scenarios
over 7 shared nodes and 7 outcomes (``fixtures/crown-heights-before-shade.json``),
and the shipped scenarios example, whose "Twice as tall" holds a
``height_factor`` widget.

Each test imports what main lacks inside itself, so a before-run fails test by
test.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_agent_changes import (
    _ask,
    _by_id,
    _cards,
    _person_writes,
    _plan_tail,
    _saved,
    _setup,
    _tail,
    _undo,
)
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _seed_builtin
from utk_curio.backend.tests.test_agents.test_routes_proposals import _landed_plan
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _attach, _install, _tool_results

DFB = "agent.curio.dataflow-builder@1"
NB = "agent.curio.node-builder@1"
CA = "curio.builtin/python-computation"

EXAMPLES = Path(__file__).resolve().parents[4] / "docs" / "examples" / "dataflows"
#: The dataflow the models' plans name nodes of, which computed its shade with
#: code of its own. The one Curio ships now measures it with the Shade package.
CROWN_HEIGHTS = Path(__file__).with_name("fixtures") / "crown-heights-before-shade.json"
SCENARIOS = EXAMPLES / "scenarios.json"

# Crown Heights: the set, the scenario the tests copy, and the nodes they follow.
SHADE_SET = "set-without"
WITH = "with"
EDITOR = "cc3e211a-6d1f-5b77-8afa-0918a1378fc0"  # "Add proposed tower (1550 Bedford Ave)", a Map Editor
PREPARE = "72b34012-476a-50d2-abf3-f6c271a50f54"  # "Prepare buildings for the GPU"
MAP = "6cb649f2-b091-5fcc-8214-1e76ee7b94e4"  # "Map: with the proposed building"
PER_STEP = "da085a5c-60a6-5023-80b0-1f5a1dfc0e06"  # "Read shadow on the block per step"
PER_DAY = "cb9f7863-af5c-5ace-a1f3-52027f8bf6f4"  # "Read shadow on the block per day"
STEPS_PLOT = "2b37c095-3ed8-5653-847f-28f3850733ee"  # "Plot: shadow on Block 1259 through the day"
DAYS_PLOT = "756ef4b8-cbed-5c42-abc5-f3bac5ee294b"  # "Plot: shadow on Block 1259 each day of 2027"
#: What the plots read of "Without the proposed building".
WITHOUT_PER_STEP = "ca233f8e-302e-5e89-977a-c93dd5f2abba"
WITHOUT_PER_DAY = "95b43de1-57a0-507a-8770-4c476dd1f4ec"
#: The Map Editor's connections the height step takes over: their targets
#: and circles.
MOVED = ((PREPARE, "in"), (MAP, "in_2"))
#: How far down a copy of "With the proposed building" goes: from its nodes'
#: top, 1350, to the bottom of its lowest, at 2250 and 350 high (a saved node
#: with no height of its own starts at 350), and a gap of 80.
BELOW = 2250 + 350 - 1350 + 80
#: What a copy does not take of its original: it is no dashboard tile until
#: someone pins it.
DASHBOARD_TILE = ("dashboardPinned", "dashboardX", "dashboardY")
#: The widget the height step holds.
HEIGHT = {"name": "tower_height", "type": "number", "label": "Tower height", "default": 100,
          "options": {"min": 20, "max": 300, "step": 5, "units": "m"}}
#: The owner's request.
REQUEST = "Add an alternative where the proposed tower's height is a widget, and compare its shade on both plots"

# The scenarios example: "Twice as tall", whose shadows node holds height_factor at 2.
TWICE_SHADOWS = "d4a8b2c6-1e9f-4a3d-8b72-6c1e0f9a8b93"


def _example(client, user, token, path: Path) -> tuple[str, str]:
    """The dataflow at *path* as the user's own, on Curio's own
    templates, with the Dataflow Builder in its chat: ``(project, attachment)``."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    _seed_builtin(_user_dir_key(user))
    spec = json.loads(path.read_text(encoding="utf-8"))
    created = client.post("/api/projects", headers=_auth(token), json={
        "name": spec["dataflow"]["name"], "spec": spec, "outputs": [],
    })
    assert created.status_code == 201, created.get_data(as_text=True)
    project = created.get_json()["id"]
    _install(client, token, project, DFB, NB)
    return project, _attach(client, token, project, DFB)


def _live(user, project) -> dict:
    """The dataflow as its doc holds it now, which a turn's own thread reads."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    return copy.deepcopy(dataflow_docs.live(_user_dir_key(user), project)["dataflow"])


def _graph(flow: dict) -> dict:
    """What a change and its Undo touch of *flow*: its nodes and connections
    by id, its scenarios and their sets."""
    return {
        "nodes": {n["id"]: n for n in flow["nodes"]},
        "edges": {e["id"]: e for e in flow["edges"]},
        "scenarios": flow.get("scenarios"),
        "scenarioSets": flow.get("scenarioSets"),
    }


def _answered(text: str) -> dict:
    """What ``scenario.duplicate`` answered: the copy's scenario id, and each
    copy's id and each copied connection's id by its original's."""
    scenario = re.search(r"\(([0-9a-f-]{36})\), for everyone in the dataflow", text)
    nodes = re.search(r"Its nodes, each copy's id by its original's: (\{[^{}]*\})", text)
    edges = re.search(r"Its connections, each copy's id by its original's: (\{[^{}]*\})", text)
    assert scenario and nodes and edges, text
    return {"scenario": scenario.group(1), "nodes": json.loads(nodes.group(1)), "edges": json.loads(edges.group(1))}


def _edge_id(flow: dict, source: str, target: str, handle: str) -> str:
    """The id of *flow*'s connection from *source* onto *target*'s circle *handle*."""
    [found] = [e["id"] for e in flow["edges"]
               if (e["source"], e["target"], e.get("targetHandle")) == (source, target, handle)]
    return found


def _into(flow: dict) -> dict:
    """Each data connection's source, by its target and the circle it takes;
    no two connections take one circle."""
    from utk_curio.backend.app.execution.run_plan import is_interaction_edge

    into: dict = {}
    for edge in flow["edges"]:
        if is_interaction_edge(edge):
            continue
        circle = (edge["target"], edge.get("targetHandle"))
        assert circle not in into, f"two connections take the circle {circle}"
        into[circle] = edge["source"]
    return into


def _lineage(node: dict) -> list:
    """The ids *node* was copied from, oldest first."""
    return (node.get("metadata") or {}).get("copiedFrom") or []


def _but_its_own(node: dict) -> dict:
    """*node* but for what a copy has of its own: its id, its place, its
    lineage and its dashboard tile."""
    out = {key: value for key, value in node.items() if key not in ("id", "x", "y", *DASHBOARD_TILE)}
    out["metadata"] = {key: value for key, value in (node.get("metadata") or {}).items() if key != "copiedFrom"}
    return out


def _played_scenarios(body: dict, change_id: str) -> list[dict]:
    """The scenarios a tab no doc binds takes as the change *change_id* lands,
    step by step (its ``steps``, each step's canvas mutation or mutations), in
    order."""
    [landed] = [c for c in body["changes"] if c["changeId"] == change_id]
    out: list[dict] = []
    for step in landed["steps"]:
        mutations = step["canvas"] if isinstance(step["canvas"], list) else [step["canvas"]]
        out += [s for mutation in mutations for s in mutation.get("scenarios") or []]
    return out


def _played_on(held: list[dict], body: dict, change_id: str) -> list[dict]:
    """The scenarios a tab no doc binds holds once the change *change_id*
    landed, from *held*, the ones it held: each step's mutation in turn, as
    the tab takes it (``joinSaved`` in ``useAgentCanvasMutations.ts``). A
    scenario a step hands whole takes the place of the tab's of its id, or
    comes after them; one it takes away leaves; and a list it hands by
    scenario id (``scenarioOutcomes``) becomes that scenario's outcomes, the
    rest of the scenario as the tab holds it."""
    [landed] = [c for c in body["changes"] if c["changeId"] == change_id]
    scenarios = copy.deepcopy(held)
    for step in landed["steps"]:
        mutations = step["canvas"] if isinstance(step["canvas"], list) else [step["canvas"]]
        for mutation in mutations:
            for whole in mutation.get("scenarios") or []:
                at = [i for i, s in enumerate(scenarios) if s["id"] == whole["id"]]
                if at:
                    scenarios[at[0]] = copy.deepcopy(whole)
                else:
                    scenarios.append(copy.deepcopy(whole))
            gone = set(mutation.get("removedScenarioIds") or [])
            scenarios = [s for s in scenarios if s["id"] not in gone]
            lists = mutation.get("scenarioOutcomes") or {}
            scenarios = [{**s, "outcomes": list(lists[s["id"]])} if s["id"] in lists else s for s in scenarios]
    return scenarios


def _height_step(**extra) -> dict:
    """The plan's one new node: a step that sets the proposed tower's height
    from its widget."""
    return {"ref": "height", "nodeType": CA, "title": "Set the proposed tower's height",
            "intent": "the proposed tower at the height its widget gives", "widgets": [dict(HEIGHT)], **extra}


class TestScenarioDuplicate:
    def test_a_copy_of_with_the_proposed_building_joins_its_set_and_the_chats_undo_takes_it_away(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.execution.run_plan import is_interaction_edge

        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        before = _saved(client, token, project)
        originals = _by_id(before)
        [with_scenario] = [s for s in before["scenarios"] if s["id"] == WITH]
        assert (with_scenario["set"], len(with_scenario["nodes"]), len(with_scenario["context"]),
                len(with_scenario["outcomes"])) == (SHADE_SET, 10, 7, 7)

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario=WITH), "Copied it."],
                           message="copy the scenario With the proposed building")
        cards = _cards(body)
        assert len(cards) == 1, _tool_results(calls[-1], "scenario.duplicate")
        [card] = cards
        assert (card["tool"], card["kind"], card["status"]) == ("scenario.duplicate", "scenario", "applied")
        answer = _answered(_tool_results(calls[-1], "scenario.duplicate")[-1])
        flow = _saved(client, token, project)

        # Ten copies, each its original but for its id, its place straight
        # below, its lineage and its dashboard tile.
        copies = {_lineage(n)[-1]: n for n in flow["nodes"] if n["id"] not in originals}
        assert sorted(copies) == sorted(with_scenario["nodes"])
        for original_id, twin in copies.items():
            original = originals[original_id]
            assert _but_its_own(twin) == _but_its_own(original), original_id
            assert _lineage(twin) == [*_lineage(original), original_id]
            assert (twin["x"], twin["y"]) == (original["x"], original["y"] + BELOW), original_id
            assert not set(DASHBOARD_TILE) & set(twin), original_id
        ids = {original_id: twin["id"] for original_id, twin in copies.items()}
        assert answer["nodes"] == ids

        # Its connections: the ones among the ten, the Map Editor's link to its
        # map among them, and the ones into them from the shared nodes; none
        # out of them, so the copy feeds nothing yet.
        before_edges = {e["id"] for e in before["edges"]}
        made = {e["id"]: e for e in flow["edges"] if e["id"] not in before_edges}
        copied = [e for e in before["edges"]
                  if e["target"] in ids and (e["source"] in ids or not is_interaction_edge(e))]
        assert len(copied) == 20
        assert sorted(answer["edges"]) == sorted(e["id"] for e in copied)
        assert sorted(answer["edges"].values()) == sorted(made)
        for edge in copied:
            twin = made[answer["edges"][edge["id"]]]
            assert (twin["source"], twin["target"]) == (ids.get(edge["source"], edge["source"]), ids[edge["target"]])
            assert ([twin.get(k) for k in ("sourceHandle", "targetHandle", "type")]
                    == [edge.get(k) for k in ("sourceHandle", "targetHandle", "type")]), edge["id"]

        # The copy is a scenario of the same set, on the same 7 shared nodes,
        # named and colored as the canvas names and colors a copy, with the
        # outcomes the canvas's Duplicate scenario leaves it: none.
        [made_scenario] = [s for s in flow["scenarios"] if s["id"] == answer["scenario"]]
        assert made_scenario == {
            "id": answer["scenario"], "name": "Scenario 1", "color": "#3567c7",
            "nodes": [ids[n] for n in with_scenario["nodes"]],
            "set": SHADE_SET, "context": with_scenario["context"], "outcomes": [],
        }
        assert [s for s in flow["scenarios"] if s["id"] != answer["scenario"]] == before["scenarios"]
        assert flow["scenarioSets"] == before["scenarioSets"]
        assert card["lines"][:2] == ["Scenario 1 · a copy of With the proposed building", "10 nodes · 20 connections"]
        # A tab no doc binds draws the same copy.
        [landed] = [c for c in body["changes"] if c["tool"] == "scenario.duplicate"]
        assert landed["canvas"]["kind"] == "graph-created"
        assert sorted(n["id"] for n in landed["canvas"]["nodes"]) == sorted(ids.values())
        assert sorted(e["id"] for e in landed["canvas"]["edges"]) == sorted(made)
        assert landed["canvas"]["scenarios"] == [made_scenario]

        # The chat's Undo takes the copies, their connections and the scenario away.
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert undone.get_json()["status"] == "undone"
        [removal] = undone.get_json()["canvas"]
        assert removal["kind"] == "plan-removals"
        assert sorted(removal["removedNodeIds"]) == sorted(ids.values())
        assert sorted(removal["removedEdgeIds"]) == sorted(made)
        assert removal["removedScenarioIds"] == [answer["scenario"]]
        assert _graph(_saved(client, token, project)) == _graph(before)

    def test_a_copy_keeps_its_nodes_widget_and_takes_the_value_the_call_sets(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att = _example(client, user, token, SCENARIOS)
        before = _saved(client, token, project)
        [twice] = [s for s in before["scenarios"] if s["name"] == "Twice as tall"]
        held = _by_id(before)[TWICE_SHADOWS]["metadata"]["widgets"]
        assert [(w["name"], w.get("value")) for w in held] == [("height_factor", 2)]

        body, calls = _ask(client, token, project, att, monkeypatch, [
            _tail("scenario.duplicate", scenario="Twice as tall", name="Three times as tall",
                  values={TWICE_SHADOWS: {"height_factor": 3}}),
            "Copied it.",
        ], message="add a scenario where the buildings are three times as tall")
        cards = _cards(body)
        assert len(cards) == 1, _tool_results(calls[-1], "scenario.duplicate")
        [card] = cards
        flow = _saved(client, token, project)
        nodes = _by_id(flow)
        [twin] = [n for n in flow["nodes"] if _lineage(n)[-1:] == [TWICE_SHADOWS]]
        # The copy holds the widget its code reads, at the value the call set.
        assert twin["metadata"]["widgets"] == [{**held[0], "value": 3}]
        assert twin["content"] == nodes[TWICE_SHADOWS]["content"]
        assert "[!! height_factor !!]" in twin["content"]
        # The original keeps its own.
        assert nodes[TWICE_SHADOWS]["metadata"]["widgets"] == held
        [made] = [s for s in flow["scenarios"] if s["name"] == "Three times as tall"]
        assert twin["id"] in made["nodes"] and len(made["nodes"]) == len(twice["nodes"])
        assert (made["color"], made["set"], made["context"], made["outcomes"]) == (
            "#2f8f4a", twice["set"], twice["context"], [],
        )
        assert any(line.endswith("Height factor: 3") for line in card["lines"]), card["lines"]

    def test_values_given_as_an_empty_map_set_none_as_a_call_without_values(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att = _example(client, user, token, SCENARIOS)
        before = _saved(client, token, project)
        [twice] = [s for s in before["scenarios"] if s["name"] == "Twice as tall"]
        held = _by_id(before)[TWICE_SHADOWS]["metadata"]["widgets"]

        body, calls = _ask(client, token, project, att, monkeypatch, [
            _tail("scenario.duplicate", scenario="Twice as tall", values={}),
            "Copied it.",
        ], message="copy the scenario Twice as tall")
        # The call is not refused: the copy lands in its round.
        cards = _cards(body)
        assert len(cards) == 1, _tool_results(calls[-1], "scenario.duplicate")
        [card] = cards
        assert (card["tool"], card["kind"], card["status"]) == ("scenario.duplicate", "scenario", "applied")
        flow = _saved(client, token, project)
        [twin] = [n for n in flow["nodes"] if _lineage(n)[-1:] == [TWICE_SHADOWS]]
        # No value is set: the copy holds its original's widget at its
        # original's value, and the card names no value.
        assert twin["metadata"]["widgets"] == held
        [made] = [s for s in flow["scenarios"] if twin["id"] in s["nodes"]]
        assert len(made["nodes"]) == len(twice["nodes"])
        assert card["lines"][0] == f"{made['name']} · a copy of Twice as tall"
        assert len(card["lines"]) == 2, card["lines"]


class TestAPlanGrowsTheCopy:
    def test_the_plan_puts_a_height_step_in_the_copy_moves_its_connections_and_its_undo_takes_the_plan_back(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.execution.run_plan import is_interaction_edge
        from utk_curio.backend.app.scenario_catalog.domain.duplicate_scenario import saved_height

        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        start = _saved(client, token, project)
        read: dict = {}

        def the_plan(calls) -> str:
            # The plan names the copy by the ids scenario.duplicate answered.
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            read["flow"] = _live(user, project)
            node, edge = read["nodes"], read["edges"]
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade of the proposed tower at another height",
                "nodes": [_height_step()],
                "edges": [
                    {"from": node[EDITOR], "to": "height"},
                    {"from": "height", "to": node[PREPARE], "toHandle": "in"},
                    {"from": "height", "to": node[MAP], "toHandle": "in_2"},
                    {"from": node[PER_STEP], "to": STEPS_PLOT},
                    {"from": node[PER_DAY], "to": DAYS_PLOT},
                ],
                "removeEdges": [edge[_edge_id(start, EDITOR, target, circle)] for target, circle in MOVED],
                "scenarios": [{"scenario": read["scenario"], "nodes": ["height"]}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                           message=REQUEST)
        assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 2, calls[-1][-1]["content"]
        card = _landed_plan(body)
        assert [c["tool"] for c in _cards(body) if c.get("kind") == "scenario"] == ["scenario.duplicate"]
        node = read["nodes"]
        flow = _saved(client, token, project)
        [height] = [n for n in flow["nodes"] if n["id"] not in _by_id(read["flow"])]
        assert height["metadata"]["widgets"] == [HEIGHT]
        into = _into(flow)

        # The height step takes the copied Map Editor's place on both circles
        # it fed, and the copied Map Editor feeds the height step alone.
        assert into[(height["id"], "in")] == node[EDITOR]
        assert into[(node[PREPARE], "in")] == height["id"]
        assert into[(node[MAP], "in_2")] == height["id"]
        assert [e["target"] for e in flow["edges"]
                if e["source"] == node[EDITOR] and not is_interaction_edge(e)] == [height["id"]]
        assert any(is_interaction_edge(e) and {e["source"], e["target"]} == {node[EDITOR], node[MAP]}
                   for e in flow["edges"]), "the copied Map Editor lost its link to its map"
        # The two plots stack the copy's shadow beside the two scenarios', on
        # their next free circle.
        assert [into.get((STEPS_PLOT, c)) for c in ("in", "in_1", "in_2", "in_3")] == [
            WITHOUT_PER_STEP, PER_STEP, node[PER_STEP], None,
        ]
        assert [into.get((DAYS_PLOT, c)) for c in ("in", "in_1", "in_2", "in_3")] == [
            WITHOUT_PER_DAY, PER_DAY, node[PER_DAY], None,
        ]
        # The step is in the copy's box: in its scenario, below its nodes,
        # from their left edge.
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        [copy_after] = [s for s in flow["scenarios"] if s["id"] == read["scenario"]]
        assert copy_after["nodes"] == [*copy_before["nodes"], height["id"]]
        assert (copy_after["set"], copy_after["context"]) == (SHADE_SET, copy_before["context"])
        assert not [s for s in flow["scenarios"] if s["id"] != read["scenario"] and height["id"] in s["nodes"]]
        copies = [_by_id(flow)[n] for n in copy_before["nodes"]]
        assert height["x"] == min(c["x"] for c in copies)
        assert height["y"] > max(c["y"] + saved_height(c) for c in copies)
        # The copy's outcomes, empty while it fed nothing, are what it feeds
        # now outside every box, in the dataflow's order: the two plots,
        # which feed nothing further. The other scenarios keep theirs.
        assert copy_before["outcomes"] == []
        assert copy_after["outcomes"] == [STEPS_PLOT, DAYS_PLOT]
        assert [s for s in flow["scenarios"] if s["id"] != read["scenario"]] == start["scenarios"]
        # A tab no doc binds takes the copy as the plan left it, and so does
        # the change a bound one takes at once.
        assert [(s["id"], s["nodes"], s["outcomes"]) for s in _played_scenarios(body, card["changeId"])] == [
            (read["scenario"], copy_after["nodes"], [STEPS_PLOT, DAYS_PLOT]),
        ]
        assert [(s["id"], s["nodes"], s["outcomes"]) for s in card["canvas"]["scenarios"]] == [
            (read["scenario"], copy_after["nodes"], [STEPS_PLOT, DAYS_PLOT]),
        ]

        # The plan's Undo from the chat takes it all back: the dataflow is the
        # one the plan read, the copy as scenario.duplicate left it, still
        # there with no outcomes.
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_live(user, project)) == _graph(read["flow"])
        [copy_undone] = [s for s in _live(user, project)["scenarios"] if s["id"] == read["scenario"]]
        assert copy_undone == copy_before
        [canvas] = undone.get_json()["canvas"]
        assert canvas["removedNodeIds"] == [height["id"]]
        assert sorted(e["id"] for e in canvas["edges"]) == sorted(
            read["edges"][_edge_id(start, EDITOR, target, circle)] for target, circle in MOVED
        )
        assert [(s["id"], s["nodes"], s["outcomes"]) for s in canvas["scenarios"]] == [
            (read["scenario"], copy_before["nodes"], []),
        ]

    def test_a_plan_that_only_connects_the_copy_to_a_plot_fills_its_outcomes_and_its_undo_empties_them(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan with no scenario entry that connects the copy's shadow per
        step to the plot through the day: the copy's outcomes, empty while it
        fed nothing, become that plot, on every tab and on a tab no doc binds,
        and the plan's Undo empties them again, on both."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        read: dict = {}

        def the_plan(calls) -> str:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            read["flow"] = _live(user, project)
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade through the day of a copy of the proposed tower",
                "edges": [{"from": read["nodes"][PER_STEP], "to": STEPS_PLOT}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                           message="copy With the proposed building and plot its shadow through the day")
        assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 2, calls[-1][-1]["content"]
        card = _landed_plan(body)
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        assert copy_before["outcomes"] == []
        flow = _live(user, project)
        [edge] = card["canvas"]["edges"]
        assert (edge["source"], edge["target"]) == (read["nodes"][PER_STEP], STEPS_PLOT)
        # The copy feeds the plot now, and the plot alone is its outcome; the
        # rest of the copy and the other scenarios are as they were.
        [copy_after] = [s for s in flow["scenarios"] if s["id"] == read["scenario"]]
        assert copy_after == {**copy_before, "outcomes": [STEPS_PLOT]}
        assert [s for s in flow["scenarios"] if s["id"] != read["scenario"]] == [
            s for s in read["flow"]["scenarios"] if s["id"] != read["scenario"]
        ]
        assert flow["scenarioSets"] == read["flow"]["scenarioSets"]
        # A tab no doc binds takes the filled list with the connection, alone,
        # by the copy's id, and so does the change a bound one takes at once:
        # the tab then holds the scenarios as the dataflow does.
        assert _played_scenarios(body, card["changeId"]) == []
        assert _played_on(read["flow"]["scenarios"], body, card["changeId"]) == flow["scenarios"]
        assert "scenarios" not in card["canvas"]
        assert card["canvas"]["scenarioOutcomes"] == {read["scenario"]: [STEPS_PLOT]}

        # The plan's Undo takes the connection and the filled list back: the
        # dataflow is the one the plan read, the copy still there with no
        # outcomes, on a tab no doc binds too.
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_live(user, project)) == _graph(read["flow"])
        [copy_undone] = [s for s in _live(user, project)["scenarios"] if s["id"] == read["scenario"]]
        assert copy_undone == copy_before
        [canvas] = undone.get_json()["canvas"]
        assert (canvas["removedNodeIds"], canvas["removedEdgeIds"]) == ([], [edge["id"]])
        assert "removedScenarioIds" not in canvas
        # It hands the tab the copy's outcomes alone, by the copy's id, so the
        # tab keeps the rest of its scenarios as they are.
        assert "scenarios" not in canvas
        assert canvas["scenarioOutcomes"] == {read["scenario"]: []}

    def test_the_undo_of_a_plan_whose_filled_list_someone_picked_again_is_refused_and_keeps_the_pick(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The list a plan filled is the plan's, as a scenario it joined is:
        when someone picks the copy's outcomes after the plan landed, its Undo
        is refused with nothing undone, and the pick stays. The plan connects
        the copy to both plots, and the pick keeps one: a list names only what
        its scenario feeds (the owner's call, 12-09)."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        read: dict = {}

        def the_plan(calls) -> str:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade of a copy of the proposed tower on both plots",
                "edges": [{"from": read["nodes"][PER_STEP], "to": STEPS_PLOT},
                          {"from": read["nodes"][PER_DAY], "to": DAYS_PLOT}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                           message="copy With the proposed building and plot its shade on both plots")
        assert "nodes" in read, _tool_results(calls[-1], "scenario.duplicate")
        card = _landed_plan(body)
        [filled] = [s for s in _saved(client, token, project)["scenarios"] if s["id"] == read["scenario"]]
        assert filled["outcomes"] == [STEPS_PLOT, DAYS_PLOT]

        def picks(flow):
            for scenario in flow["scenarios"]:
                if scenario["id"] == read["scenario"]:
                    scenario["outcomes"] = [STEPS_PLOT]

        _person_writes(user, project, picks)
        picked = _saved(client, token, project)
        [copy_picked] = [s for s in picked["scenarios"] if s["id"] == read["scenario"]]
        assert copy_picked == {**filled, "outcomes": [STEPS_PLOT]}
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        assert _graph(_saved(client, token, project)) == _graph(picked)

    def test_a_deleted_connection_drops_its_plot_from_the_list_a_plan_filled_and_the_plans_undo_still_empties_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The owner's call (12-09): each save drops from a scenario's outcomes
        every node it no longer feeds. A plan connects the copy to both plots,
        which fills its empty outcomes with them; someone then deletes the
        copy's connection to the plot of each day, and their save leaves the
        plot through the day alone in the list. The plan's Undo is taken, as
        when the list kept both plots before the rule: the dataflow is the one
        the plan read, and the copy's outcomes are empty again, on a tab no
        doc binds too."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        read: dict = {}

        def the_plan(calls) -> str:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            read["flow"] = _live(user, project)
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade of a copy of the proposed tower on both plots",
                "edges": [{"from": read["nodes"][PER_STEP], "to": STEPS_PLOT},
                          {"from": read["nodes"][PER_DAY], "to": DAYS_PLOT}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                           message="copy With the proposed building and plot its shade on both plots")
        assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 2, calls[-1][-1]["content"]
        card = _landed_plan(body)
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        assert copy_before["outcomes"] == []
        landed = _live(user, project)
        [filled] = [s for s in landed["scenarios"] if s["id"] == read["scenario"]]
        assert filled == {**copy_before, "outcomes": [STEPS_PLOT, DAYS_PLOT]}
        found = {e["id"] for e in read["flow"]["edges"]}
        drawn = [e["id"] for e in landed["edges"] if e["id"] not in found]
        [to_days] = [e["id"] for e in landed["edges"]
                     if (e["source"], e["target"]) == (read["nodes"][PER_DAY], DAYS_PLOT)]
        assert len(drawn) == 2 and to_days in drawn, drawn

        # Someone deletes the copy's connection to the plot of each day: their
        # save drops that plot from the copy's outcomes, and keeps the other.
        _person_writes(user, project, lambda flow: flow.update(edges=[e for e in flow["edges"] if e["id"] != to_days]))
        flow = _live(user, project)
        [dropped] = [s for s in flow["scenarios"] if s["id"] == read["scenario"]]
        assert dropped == {**copy_before, "outcomes": [STEPS_PLOT]}
        assert [s for s in flow["scenarios"] if s["id"] != read["scenario"]] == [
            s for s in read["flow"]["scenarios"] if s["id"] != read["scenario"]
        ]

        # The plan's Undo takes its other connection away and empties the list.
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_live(user, project)) == _graph(read["flow"])
        [copy_undone] = [s for s in _live(user, project)["scenarios"] if s["id"] == read["scenario"]]
        assert copy_undone == copy_before
        [canvas] = undone.get_json()["canvas"]
        assert sorted(canvas["removedEdgeIds"]) == sorted(drawn)
        assert "scenarios" not in canvas and "removedScenarioIds" not in canvas
        assert canvas["scenarioOutcomes"] == {read["scenario"]: []}

    def test_a_deleted_connection_drops_its_plot_from_the_list_of_a_copy_the_plan_grew_and_the_plans_undo_still_takes_it_back(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The owner's request again: the plan puts a height step in the copy
        and connects the copy to both plots. Someone deletes the copy's
        connection to the plot of each day, and their save leaves the plot
        through the day alone in the copy's outcomes. The plan's Undo is
        taken, as when the list kept both plots before the rule: the dataflow
        is the one the plan read, the copy as scenario.duplicate left it, with
        no outcomes."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        start = _saved(client, token, project)
        read: dict = {}

        def the_plan(calls) -> str:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            read["flow"] = _live(user, project)
            node, edge = read["nodes"], read["edges"]
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade of the proposed tower at another height",
                "nodes": [_height_step()],
                "edges": [
                    {"from": node[EDITOR], "to": "height"},
                    {"from": "height", "to": node[PREPARE], "toHandle": "in"},
                    {"from": "height", "to": node[MAP], "toHandle": "in_2"},
                    {"from": node[PER_STEP], "to": STEPS_PLOT},
                    {"from": node[PER_DAY], "to": DAYS_PLOT},
                ],
                "removeEdges": [edge[_edge_id(start, EDITOR, target, circle)] for target, circle in MOVED],
                "scenarios": [{"scenario": read["scenario"], "nodes": ["height"]}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                           message=REQUEST)
        assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 2, calls[-1][-1]["content"]
        card = _landed_plan(body)
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        landed = _live(user, project)
        [grown] = [s for s in landed["scenarios"] if s["id"] == read["scenario"]]
        assert len(grown["nodes"]) == len(copy_before["nodes"]) + 1
        assert grown["outcomes"] == [STEPS_PLOT, DAYS_PLOT]
        [to_days] = [e["id"] for e in landed["edges"]
                     if (e["source"], e["target"]) == (read["nodes"][PER_DAY], DAYS_PLOT)]

        # Someone deletes the copy's connection to the plot of each day: their
        # save drops that plot from the copy's outcomes, and keeps the other.
        _person_writes(user, project, lambda flow: flow.update(edges=[e for e in flow["edges"] if e["id"] != to_days]))
        [dropped] = [s for s in _live(user, project)["scenarios"] if s["id"] == read["scenario"]]
        assert dropped == {**grown, "outcomes": [STEPS_PLOT]}

        # The plan's Undo takes it all back: the copy as scenario.duplicate left it.
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_live(user, project)) == _graph(read["flow"])
        [copy_undone] = [s for s in _live(user, project)["scenarios"] if s["id"] == read["scenario"]]
        assert copy_undone == copy_before
        [canvas] = undone.get_json()["canvas"]
        assert [(s["id"], s["nodes"], s["outcomes"]) for s in canvas["scenarios"]] == [
            (read["scenario"], copy_before["nodes"], []),
        ]

    def _a_plan_fills_the_copys_list(self, client, user, token, monkeypatch) -> tuple[str, str, dict, dict, dict]:
        """A copy of "With the proposed building", then a plan with no
        scenario entry that connects the copy's shadow per step to the plot
        through the day, which fills the copy's empty outcomes with that plot.
        The project, the attachment, what the plan read (the copy's ids by
        their originals', and the dataflow as it found it), its card and the
        turn's answer."""
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        read: dict = {}

        def the_plan(calls) -> str:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            read["flow"] = _live(user, project)
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade through the day of a copy of the proposed tower",
                "edges": [{"from": read["nodes"][PER_STEP], "to": STEPS_PLOT}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                           message="copy With the proposed building and plot its shadow through the day")
        assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 2, calls[-1][-1]["content"]
        card = _landed_plan(body)
        [filled] = [s for s in _live(user, project)["scenarios"] if s["id"] == read["scenario"]]
        assert filled["outcomes"] == [STEPS_PLOT]
        return project, att, read, card, body

    def test_a_plan_that_only_fills_the_copys_list_keeps_a_name_given_on_a_canvas_no_doc_binds(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A canvas no doc binds holds the copy under a name given there, which
        no save has written yet, when the plan that fills the copy's outcomes
        lands on it. The canvas takes the filled list alone, by the copy's id:
        the copy keeps that name while it lists the plot, and every other
        scenario stays as the canvas held it. Before the fix each step handed
        the copy whole, as the dataflow holds it, and the name was lost."""
        user, token = user_and_token
        project, att, read, card, body = self._a_plan_fills_the_copys_list(client, user, token, monkeypatch)
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        # The canvas's scenarios as the plan lands: those the plan read, the
        # copy renamed on the canvas alone.
        held = [{**s, "name": "Taller tower"} if s["id"] == read["scenario"] else s
                for s in read["flow"]["scenarios"]]
        landed = _played_on(held, body, card["changeId"])
        [copy_landed] = [s for s in landed if s["id"] == read["scenario"]]
        assert copy_landed == {**copy_before, "name": "Taller tower", "outcomes": [STEPS_PLOT]}
        assert [s for s in landed if s["id"] != read["scenario"]] == [
            s for s in held if s["id"] != read["scenario"]
        ]
        # No step hands the copy whole, and nor does the change a bound canvas
        # takes at once: each hands the filled list alone, by the copy's id.
        assert _played_scenarios(body, card["changeId"]) == []
        assert "scenarios" not in card["canvas"]
        assert card["canvas"]["scenarioOutcomes"] == {read["scenario"]: [STEPS_PLOT]}

    def test_the_undo_of_a_plan_that_only_filled_the_copys_list_keeps_a_rename_of_another_scenario(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan that only filled the copy's outcomes wrote no other
        scenario: "With the proposed building" renamed after it never refuses
        its Undo and keeps its new name, and the Undo empties the copy's
        outcomes again. A tab no doc binds gets those outcomes alone, by the
        copy's id, so it keeps the rename too. Before the fix the Undo was
        refused (409), as after a plan that saves a scenario."""
        from utk_curio.backend.tests.test_agents.test_agent_changes import _renamed

        user, token = user_and_token
        project, att, read, card, _ = self._a_plan_fills_the_copys_list(client, user, token, monkeypatch)
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        [edge] = card["canvas"]["edges"]
        renamed = _renamed(WITH, "With the 1550 Bedford tower")
        _person_writes(user, project, renamed)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        # The dataflow the plan read, with the rename kept.
        expected = copy.deepcopy(read["flow"])
        renamed(expected)
        flow = _live(user, project)
        assert [s["name"] for s in flow["scenarios"] if s["id"] == WITH] == ["With the 1550 Bedford tower"]
        assert _graph(flow) == _graph(expected)
        [copy_undone] = [s for s in flow["scenarios"] if s["id"] == read["scenario"]]
        assert copy_undone == copy_before
        [canvas] = undone.get_json()["canvas"]
        assert (canvas["removedNodeIds"], canvas["removedEdgeIds"]) == ([], [edge["id"]])
        assert "scenarios" not in canvas and "removedScenarioIds" not in canvas
        assert canvas["scenarioOutcomes"] == {read["scenario"]: []}

    def test_the_undo_of_a_plan_that_only_filled_the_copys_list_keeps_a_rename_of_the_copy(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The copy renamed after the plan that filled its outcomes: the
        Undo puts back only those outcomes, empty again, and the copy keeps
        its new name, on a tab no doc binds too. Before the fix the Undo was
        refused (409)."""
        from utk_curio.backend.tests.test_agents.test_agent_changes import _renamed

        user, token = user_and_token
        project, att, read, card, _ = self._a_plan_fills_the_copys_list(client, user, token, monkeypatch)
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        [edge] = card["canvas"]["edges"]
        renamed = _renamed(read["scenario"], "Taller tower")
        _person_writes(user, project, renamed)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _live(user, project)
        [copy_undone] = [s for s in flow["scenarios"] if s["id"] == read["scenario"]]
        assert copy_undone == {**copy_before, "name": "Taller tower"}
        # The rest is the dataflow the plan read.
        expected = copy.deepcopy(read["flow"])
        renamed(expected)
        assert _graph(flow) == _graph(expected)
        [canvas] = undone.get_json()["canvas"]
        assert (canvas["removedNodeIds"], canvas["removedEdgeIds"]) == ([], [edge["id"]])
        assert "scenarios" not in canvas and "removedScenarioIds" not in canvas
        assert canvas["scenarioOutcomes"] == {read["scenario"]: []}

    def test_the_undo_of_a_plan_that_put_a_node_in_the_copy_is_refused_after_a_rename_of_another_scenario(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan that puts a node in the copy writes the scenarios, as a
        plan that saves one does: a rename of another scenario after it
        refuses its Undo, with nothing undone, and the new name stays. The
        same before the fix and after it."""
        from utk_curio.backend.tests.test_agents.test_agent_changes import _renamed

        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        read: dict = {}

        def the_plan(calls) -> str:
            read.update(_answered(_tool_results(calls[-1], "scenario.duplicate")[-1]))
            read["flow"] = _live(user, project)
            return "Here is the plan.\n" + _plan_tail({
                "goal": "set the copied tower's height from a widget",
                "nodes": [_height_step()],
                "edges": [{"from": read["nodes"][EDITOR], "to": "height"}],
                "scenarios": [{"scenario": read["scenario"], "nodes": ["height"]}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_tail("scenario.duplicate", scenario="With the proposed building"), the_plan, "Done."],
                           message=REQUEST)
        assert "flow" in read, _tool_results(calls[-1], "scenario.duplicate")
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 2, calls[-1][-1]["content"]
        card = _landed_plan(body)
        # The plan's step joined the copy.
        [copy_before] = [s for s in read["flow"]["scenarios"] if s["id"] == read["scenario"]]
        [joined] = [s for s in _saved(client, token, project)["scenarios"] if s["id"] == read["scenario"]]
        assert joined["nodes"][:-1] == copy_before["nodes"] and len(joined["nodes"]) == len(copy_before["nodes"]) + 1
        _person_writes(user, project, _renamed(WITH, "With the 1550 Bedford tower"))
        renamed = _saved(client, token, project)
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        assert _graph(_saved(client, token, project)) == _graph(renamed)

    def test_a_plan_that_connects_a_scenario_to_another_chart_keeps_the_outcomes_someone_picked(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """"With the proposed building" lists the 7 outcomes its set shares. A
        plan that adds a table its shadow per day feeds leaves that list as
        picked, and so does the plan's Undo."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        start = _saved(client, token, project)
        [with_scenario] = [s for s in start["scenarios"] if s["id"] == WITH]
        assert PER_DAY in with_scenario["nodes"] and len(with_scenario["outcomes"]) == 7
        plan = {
            "goal": "read the shade each day with the proposed tower as a table",
            "nodes": [{"ref": "table", "nodeType": CA, "title": "Shade each day with the tower",
                       "intent": "the shade on the block each day with the proposed tower, as a table"}],
            "edges": [{"from": PER_DAY, "to": "table"}],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, ["Here is the plan.\n" + _plan_tail(plan), "Done."],
                           message="add a table of the shade each day with the proposed tower")
        assert len(calls) == 1, calls[-1][-1]["content"]
        card = _landed_plan(body)
        flow = _saved(client, token, project)
        [table] = [n for n in flow["nodes"] if n["id"] not in _by_id(start)]
        assert _into(flow)[(table["id"], "in")] == PER_DAY
        # The scenario feeds the table now, and keeps the list as picked.
        assert flow["scenarios"] == start["scenarios"]
        assert flow["scenarioSets"] == start["scenarioSets"]
        assert _played_scenarios(body, card["changeId"]) == []
        assert "scenarios" not in card["canvas"] and "scenarioOutcomes" not in card["canvas"]
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_saved(client, token, project)) == _graph(start)
        [canvas] = undone.get_json()["canvas"]
        assert "scenarios" not in canvas

    def _a_plan_cuts_withs_list(self, client, user, token, monkeypatch) -> tuple[str, str, dict, dict, dict]:
        """A plan that only removes the connection from the shadow per day of
        "With the proposed building" to the plot of each day: the scenario
        no longer feeds that plot, so the plan's write drops it from the
        scenario's outcomes, which keep the other six. The project, the
        attachment, the dataflow as the plan found it, its card and the
        turn's answer."""
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        start = _live(user, project)
        plan = {"goal": "take the plot of each day off the shade with the proposed tower",
                "removeEdges": [_edge_id(start, PER_DAY, DAYS_PLOT, "in_1")]}
        body, calls = _ask(client, token, project, att, monkeypatch, ["Here is the plan.\n" + _plan_tail(plan), "Done."],
                           message="take the plot of each day off the shade with the proposed tower")
        # The plan landed as written, with no round to correct it.
        assert len(calls) == 1, calls[-1][-1]["content"]
        card = _landed_plan(body)
        [with_start] = [s for s in start["scenarios"] if s["id"] == WITH]
        assert len(with_start["outcomes"]) == 7 and DAYS_PLOT in with_start["outcomes"]
        [with_cut] = [s for s in _live(user, project)["scenarios"] if s["id"] == WITH]
        assert with_cut == {**with_start, "outcomes": [n for n in with_start["outcomes"] if n != DAYS_PLOT]}
        return project, att, start, card, body

    def test_a_plan_whose_removal_cuts_a_scenarios_list_hands_that_list_alone_on_every_tab(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan whose own removal leaves "With the proposed building" not
        feeding the plot of each day: its write drops that plot from the
        scenario's outcomes and changes nothing else of the scenarios. A tab
        no doc binds takes the cut list alone, by the scenario's id, with the
        removal, and so does the change a bound tab takes at once: the tab
        then holds the scenarios as the dataflow does. Before the fix no step
        handed the list, and such a tab kept the plot."""
        user, token = user_and_token
        project, _att, start, card, body = self._a_plan_cuts_withs_list(client, user, token, monkeypatch)
        flow = _live(user, project)
        [with_cut] = [s for s in flow["scenarios"] if s["id"] == WITH]
        # The other scenarios and the sets are as the plan found them.
        assert [s for s in flow["scenarios"] if s["id"] != WITH] == [s for s in start["scenarios"] if s["id"] != WITH]
        assert flow["scenarioSets"] == start["scenarioSets"]
        assert card["canvas"]["removedEdgeIds"] == [_edge_id(start, PER_DAY, DAYS_PLOT, "in_1")]
        assert _played_scenarios(body, card["changeId"]) == []
        assert _played_on(start["scenarios"], body, card["changeId"]) == flow["scenarios"]
        assert "scenarios" not in card["canvas"]
        assert card["canvas"]["scenarioOutcomes"] == {WITH: with_cut["outcomes"]}

    def test_the_undo_of_a_plan_whose_removal_cut_a_list_keeps_a_rename_of_another_scenario_and_puts_the_list_back(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan whose writes changed nothing of the scenarios but the list
        its removal cut wrote that list alone, as a plan that only fills one
        does: the other scenario of the set, renamed after it, never refuses
        its Undo and keeps its new name, and the Undo puts back the connection
        with the plot in the list. A tab no doc binds gets the connection and
        the list alone, by the scenario's id, so it keeps the rename too.
        Before the fix the Undo was refused (409), as after a plan that saves
        a scenario."""
        from utk_curio.backend.tests.test_agents.test_agent_changes import _renamed

        user, token = user_and_token
        project, att, start, card, _ = self._a_plan_cuts_withs_list(client, user, token, monkeypatch)
        [other] = [s["id"] for s in start["scenarios"] if s["id"] != WITH]
        renamed = _renamed(other, "Without the 1550 Bedford tower")
        _person_writes(user, project, renamed)
        held = _live(user, project)["scenarios"]
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        # The dataflow the plan found, with the rename kept.
        expected = copy.deepcopy(start)
        renamed(expected)
        flow = _live(user, project)
        assert [s["name"] for s in flow["scenarios"] if s["id"] == other] == ["Without the 1550 Bedford tower"]
        assert _graph(flow) == _graph(expected)
        [canvas] = undone.get_json()["canvas"]
        assert [e["id"] for e in canvas["edges"]] == [_edge_id(start, PER_DAY, DAYS_PLOT, "in_1")]
        assert (canvas["removedNodeIds"], canvas["removedEdgeIds"]) == ([], [])
        assert "scenarios" not in canvas and "removedScenarioIds" not in canvas
        [with_start] = [s for s in start["scenarios"] if s["id"] == WITH]
        assert canvas["scenarioOutcomes"] == {WITH: with_start["outcomes"]}
        # A tab no doc binds that held the scenarios as the dataflow did holds them as it does now.
        lists = canvas["scenarioOutcomes"]
        assert [{**s, "outcomes": list(lists[s["id"]])} if s["id"] in lists else s for s in held] == flow["scenarios"]


class TestATakenCircle:
    @staticmethod
    def _refusal(calls) -> str:
        """The refusal of the first plan, which the model's second request
        ended with as it was asked. The turn goes on once the fixed plan
        lands: that request's own list of messages then takes the fixed plan
        and its result after the refusal (``plan_answers``). The refusal is
        the request's one, nothing landed before it, and after it comes at
        most the fixed plan and its result."""
        from utk_curio.backend.tests._support.plan_answers import PLAN_RESULT

        said = [(m.get("role"), str(m.get("content") or "")) for m in calls[1]]
        refused = [i for i, (role, text) in enumerate(said) if role == "user" and text.startswith("[plan validation]")]
        assert len(refused) == 1, said
        before, after = said[:refused[0]], said[refused[0] + 1:]
        assert not [text for _, text in before if text.startswith(PLAN_RESULT)], "a plan landed before its refusal"
        assert [role for role, _ in after] in ([], ["assistant", "user"]), after
        assert not after or after[1][1].startswith(PLAN_RESULT), after
        return said[refused[0]][1]

    def test_a_plan_naming_a_circle_a_connection_holds_is_refused_and_lands_once_it_removes_that_connection(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Main moved the plan's connection to the map's next free circle
        without a word, where the map's document reads nothing: it reads each
        input by its circle."""
        user, token = user_and_token
        project, att = _example(client, user, token, CROWN_HEIGHTS)
        start = _saved(client, token, project)
        holder = _edge_id(start, EDITOR, MAP, "in_2")

        def plan(**extra) -> str:
            return "Here is the plan.\n" + _plan_tail({
                "goal": "compare the shade of the proposed tower at another height",
                "nodes": [_height_step()],
                "edges": [{"from": EDITOR, "to": "height"}, {"from": "height", "to": MAP, "toHandle": "in_2"}],
                **extra,
            })

        body, calls = _ask(client, token, project, att, monkeypatch, [plan(), plan(removeEdges=[holder])],
                           message="set the proposed tower's height with a widget")
        assert len(calls) == 2, "a plan naming a circle another connection holds landed"
        feedback = self._refusal(calls)
        # The refusal names the connection on that circle and the free ones.
        named = f"edges[1].toHandle 'in_2': the connection {holder!r} from 'Add proposed tower (1550 Bedford Ave)"
        assert named in feedback, feedback
        assert "holds that circle of 'Map: with the proposed building" in feedback, feedback
        assert ("a circle takes one connection: remove that connection in removeEdges, "
                'or name a free circle: "in_5", "in_6", ...') in feedback, feedback
        _landed_plan(body)
        flow = _saved(client, token, project)
        [height] = [n for n in flow["nodes"] if n["id"] not in _by_id(start)]
        into, before = _into(flow), _into(start)
        # The height step holds the circle the Map Editor's connection held,
        # and the map's other circles hold what they held.
        assert {c: into.get((MAP, c)) for c in ("in", "in_1", "in_2", "in_3", "in_4", "in_5")} == {
            **{c: before[(MAP, c)] for c in ("in", "in_1", "in_3", "in_4")}, "in_2": height["id"], "in_5": None,
        }
        assert holder not in {e["id"] for e in flow["edges"]}

    def test_two_connections_a_plan_names_on_one_circle_of_its_new_node_are_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)

        def plan(second: str) -> str:
            return "Here is the plan.\n" + _plan_tail({
                "goal": "join two readings",
                "nodes": [{"ref": ref, "nodeType": CA, "title": title, "intent": intent} for ref, title, intent in (
                    ("left", "Left reading", "the first reading"), ("right", "Right reading", "the second reading"),
                    ("both", "Both readings", "the two readings side by side"),
                )],
                "edges": [{"from": "left", "to": "both", "toHandle": "in"},
                          {"from": "right", "to": "both", "toHandle": second}],
            })

        body, calls = _ask(client, token, project, att, monkeypatch, [plan("in"), plan("in_1")], message="join them")
        assert len(calls) == 2, "two connections named on one circle landed"
        feedback = self._refusal(calls)
        assert ("edges[1].toHandle 'in': edges[0] names that circle of 'Both readings' too, and a circle takes one "
                'connection: name a free circle for one of them: "in_1", "in_2", ...') in feedback, feedback
        card = _landed_plan(body)
        flow = _saved(client, token, project)
        titled = {n.get("title"): n["id"] for n in flow["nodes"]}
        into = _into(flow)
        assert (into[(titled["Both readings"], "in")], into[(titled["Both readings"], "in_1")]) == (
            titled["Left reading"], titled["Right reading"],
        )
        assert card["status"] == "applied"

    def test_a_chart_that_stacks_its_inputs_is_not_refused_a_named_circle(self):
        """A chart that stacks its inputs takes a plan's connection on its
        next free circle, as before, though the plan names a circle another
        connection holds; on the map, which reads each input by its circle,
        that connection is refused."""
        from utk_curio.backend.app.agents.application.proposals import plans

        flow = json.loads(CROWN_HEIGHTS.read_text(encoding="utf-8"))["dataflow"]
        nodes = {n["id"]: n for n in flow["nodes"]}
        one_port = {"inputs": [{"types": ["DATAFRAME"], "min": 1, "max": None}], "maxIncomingEdges": None}
        available = {t: one_port for t in (CA, "curio.builtin/vis-vega", "curio.builtin/autk-grammar")}
        plan = {
            "nodes": [{"ref": "step", "nodeType": CA, "title": "Step", "intent": "a step"}],
            "edges": [{"from": "step", "to": STEPS_PLOT, "toHandle": "in_1"},
                      {"from": "step", "to": MAP, "toHandle": "in_2"}],
        }
        conflicts = plans._circle_conflicts(plan, available, nodes, flow["edges"], set(), set())
        assert [(c["index"], c["target"], c["handle"]) for c in conflicts] == [(1, MAP, "in_2")]

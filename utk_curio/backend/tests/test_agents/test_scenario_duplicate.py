"""``scenario.duplicate``, a plan that grows the copy, and the taken circle (#662).

The Dataflow Builder copies a scenario on the canvas as the In project card's
Duplicate scenario does, and answers the copy's ids by its originals'. A plan
then changes the copy: a step it adds put in the copy's box (a scenario entry
that names the copy), the copy's connections moved onto that step with
``removeEdges``, and the copy connected to the set's shared outcomes, two
charts that stack their inputs. The chat's Undo takes back each change. A
plan's connection to an input circle another connection holds is refused,
naming that connection and the free circles, and lands once the plan removes
that connection.

On the shipped examples: Crown Heights' set "1550 Bedford Avenue shade", two
scenarios over 7 shared nodes and 7 outcomes, and the scenarios example, whose
"Twice as tall" holds a ``height_factor`` widget.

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
CROWN_HEIGHTS = EXAMPLES / "crown-heights-1550-bedford-shadow.json"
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
    """The shipped example at *path* as the user's dataflow, on Curio's own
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

        # The plan's Undo from the chat takes it all back: the dataflow is the
        # one the plan read, the copy as scenario.duplicate left it.
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert _graph(_live(user, project)) == _graph(read["flow"])
        [canvas] = undone.get_json()["canvas"]
        assert canvas["removedNodeIds"] == [height["id"]]
        assert sorted(e["id"] for e in canvas["edges"]) == sorted(
            read["edges"][_edge_id(start, EDITOR, target, circle)] for target, circle in MOVED
        )
        assert [(s["id"], s["nodes"]) for s in canvas["scenarios"]] == [(read["scenario"], copy_before["nodes"])]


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

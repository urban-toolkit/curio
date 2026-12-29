"""Map Editor grounds the agents.

A Map Editor node (its type id is still ``curio.builtin/edit-features``) keeps
its edits in its code: one ``curio_edit_features(...)`` call, which the node
writes and reads back. Code the node cannot read, or whose run would fail, is
refused wherever an agent writes a node's code: at the mint of ``node.create``
and of ``node.content.write``, and in Solve, verified or not, before the sandbox
runs it. A run's report of ids no feature has is a made-up id, read from the
run's whole output, past the tail a record keeps too. And Solve's context
gives a node the Map Editor calls of its neighbours.

Every test imports what it tests inside itself, so a checkout without it
fails test by test rather than at collection.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import textwrap

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import (
    _attach,
    _changes,
    _create_tail,
    _install,
    _proposals,
    _run,
    _script,
    _tool_results,
)


def _landed_graph(body) -> dict:
    """The nodes and connections the plan that landed with the turn put on
    the canvas."""
    from utk_curio.backend.tests.test_agents.test_routes_proposals import _landed_plan

    return _landed_plan(body)["canvas"]

NB = "agent.curio.node-builder@1"
DFB = "agent.curio.dataflow-builder@1"
DL = "curio.builtin/data-loading"
CA = "curio.builtin/python-computation"
EDIT = "curio.builtin/edit-features"

NOTE = (
    "# Map Editor writes this code from its edit list: each edit, in the\n"
    "# order it was made, on the features whose key is one of its ids. It is\n"
    "# written again when the list changes.\n"
)
NO_EDITS = NOTE + "return curio_edit_features(input_0, [])\n"
#: An edit the node does not make, and the node's own words for it.
UNREADABLE = 'return curio_edit_features(input_0, [{"op": "delete", "ids": [2]}], key="building_id")\n'
PROBLEM = (
    'Edit 1 has the op "delete", which is none of remove, set, restore, scale, '
    "offset, expr, add, geometry, add_column."
)
#: Building 2 removed, as the node writes it, and as an agent's code for it
#: lands in the node: without the blank lines around it.
REMOVE_TWO = NOTE + 'return curio_edit_features(input_0, [\n    {"op": "remove", "ids": [2]},\n], key="building_id")\n'
REMOVE_TWO_LANDED = REMOVE_TWO.strip()
#: The same call with no key column, which every run raises on.
KEYLESS = REMOVE_TWO.replace(', key="building_id"', "")
LOADER = "return 1\n"


def _seed_builtin(user_key: str) -> None:
    """The shipped built-in package in *user_key*'s store, so the project's
    templates are Curio's own, Map Editor among them."""
    from utk_curio import shipped
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    target = user_packages_dir(user_key) / "curio.builtin@1"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(shipped.path("packages") / "curio.builtin@1" / "manifest.json", target / "manifest.json")


def _project(client, user, token, nodes, edges=(), packages=()) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    _seed_builtin(_user_dir_key(user))
    body = {
        "name": "p",
        "spec": {"dataflow": {"nodes": nodes, "edges": list(edges), "packages": list(packages)}},
        "outputs": [],
    }
    response = client.post("/api/projects", json=body, headers=_auth(token))
    assert response.status_code == 201, response.get_data(as_text=True)
    return response.get_json()["id"]


def _write_tail(node_id: str, content: str) -> str:
    request = {"toolRequest": {"tool": "node.content.write", "params": {"nodeId": node_id, "content": content}}}
    return "```curio.v1\n" + json.dumps(request) + "\n```"


def _refusals(calls, tool: str) -> list[str]:
    """The refusals of *tool* the model was handed."""
    return [text for text in _tool_results(calls[-1], tool) if "refused" in text.split("\n", 1)[0]]


class TestTheMintsHoldAnAgentsCodeToTheNodesReader:
    """Code the node cannot read never lands: the model is told why, in the
    node's own words, and corrects it."""

    def test_node_create_refuses_map_edits_code_the_node_cannot_read(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project = _project(client, user, token, [{"id": "n1", "type": DL, "content": LOADER, "x": 0, "y": 0}])
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB)
        calls = _script(monkeypatch, [_create_tail(UNREADABLE, node_type=EDIT), "I could not write it."])
        body = _run(client, token, project, att, "add a Map Editor node that removes building 2")
        assert not _proposals(body) and not _changes(body), "code the Map Editor node cannot read landed"
        [refusal] = _refusals(calls, "node.create")
        assert "Map Editor" in refusal and PROBLEM in refusal, refusal

    def test_node_content_write_refuses_map_edits_code_the_node_cannot_read(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project = _project(client, user, token, [
            {"id": "load", "type": DL, "content": LOADER, "x": 0, "y": 0},
            {"id": "edit", "type": EDIT, "content": NO_EDITS, "goal": "Remove building 2", "x": 700, "y": 0},
        ], [{"id": "e", "source": "load", "target": "edit", "sourceHandle": "out", "targetHandle": "in"}])
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB, target={"kind": "node", "targetId": "edit"})
        calls = _script(monkeypatch, [_write_tail("edit", UNREADABLE), "I could not write it."])
        body = _run(client, token, project, att, "remove building 2")
        assert not _proposals(body) and not _changes(body), "code the Map Editor node cannot read landed"
        [refusal] = _refusals(calls, "node.content.write")
        assert "Map Editor" in refusal and PROBLEM in refusal, refusal

    def _edit_project(self, client, user, token, content):
        return _project(client, user, token, [
            {"id": "load", "type": DL, "content": LOADER, "x": 0, "y": 0},
            {"id": "edit", "type": EDIT, "content": content, "goal": "Remove building 2", "x": 700, "y": 0},
        ], [{"id": "e", "source": "load", "target": "edit", "sourceHandle": "out", "targetHandle": "in"}])

    def test_code_the_node_reads_lands_and_names_the_agent(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The node's own reader takes the code, so it lands; what a canvas no
        doc binds takes names the agent that wrote it, which the node's entry
        for the change is named after."""
        user, token = user_and_token
        project = self._edit_project(client, user, token, NO_EDITS)
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB, target={"kind": "node", "targetId": "edit"})
        _script(monkeypatch, [_write_tail("edit", REMOVE_TWO), "Written."])
        body = _run(client, token, project, att, "remove building 2")
        assert not _proposals(body)
        [landed] = body["changes"]
        assert landed["canvas"] == {
            "kind": "node-content-applied", "nodeId": "edit", "content": REMOVE_TWO_LANDED, "agent": "Node Builder",
        }

    def test_the_code_the_node_holds_is_the_users_own_and_is_never_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Code the node cannot read, which the user wrote into it, still runs;
        writing it again is not the agent's to refuse."""
        user, token = user_and_token
        project = self._edit_project(client, user, token, UNREADABLE)
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB, target={"kind": "node", "targetId": "edit"})
        calls = _script(monkeypatch, [_write_tail("edit", UNREADABLE), "Written."])
        assert _changes(_run(client, token, project, att, "keep it")), _tool_results(calls[-1], "node.content.write")


#: An edit of a whole layer: the property it adds tells which layer it went to.
MARK = {"op": "add_column", "column": "marked", "value": True}


def _over_two(*edits, named: str = "") -> str:
    """The code of a Map Editor node that two inputs feed: a call with *edits*
    and the keywords *named*."""
    listed = "".join(f"    {edit!r},\n" for edit in edits)
    return f"return curio_edit_features([input_0, input_1], [\n{listed}], {named}by_input=True)\n"


def _layer(name: str, place: int) -> dict:
    """A layer of one point, *name*, as an Autark node hands it on."""
    feature = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [place, place]},
               "properties": {"osm_id": place, "building_id": place}}
    return {"dataType": "geodataframe", "layerName": name, "layerType": "points",
            "data": {"type": "FeatureCollection", "features": [feature]}}


def _marked(code: str) -> list[str]:
    """The layers a run of *code* marks (:data:`MARK`), its first input
    bringing two layers and its second one. The sandbox's step runs it, and
    what the step raises is raised."""
    from utk_curio.sandbox.util.feature_edits import edit_features

    space = {"curio_edit_features": edit_features}
    exec("def node(input_0, input_1):\n" + textwrap.indent(code, "    "), space)
    two = {"dataType": "outputs", "data": [_layer("table_osm_roads", 1), _layer("table_osm_buildings", 2)]}
    with contextlib.redirect_stdout(io.StringIO()):
        made = space["node"](two, _layer("table_osm_parks", 3))
    return [layer["layerName"] for layer in made["data"]
            if any("marked" in feature["properties"] for feature in layer["data"]["features"])]


class TestACallNoRunTakesNeverLands:
    """A run of a call over several inputs, which bring several layers, cannot
    tell which one an edit that names none is for, nor, for any call, the
    features of a layer whose key column nothing names. The step raises, so
    such a call is refused as it is written, naming its edits and names that
    work."""

    def test_a_write_whose_edit_names_no_layer_lands_nothing_and_says_which_edit(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project = _project(client, user, token, [
            {"id": "city", "type": DL, "content": LOADER, "x": 0, "y": 0},
            {"id": "parks", "type": DL, "content": LOADER, "x": 0, "y": 400},
            {"id": "edit", "type": EDIT, "content": NEW_NODE_OF_TWO, "goal": "Mark the buildings", "x": 700, "y": 0},
        ], [
            {"id": "e0", "source": "city", "target": "edit", "sourceHandle": "out", "targetHandle": "in"},
            {"id": "e1", "source": "parks", "target": "edit", "sourceHandle": "out", "targetHandle": "in_1"},
        ])
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB, target={"kind": "node", "targetId": "edit"})
        code = _over_two({**MARK, "enabled": False}, MARK, {**MARK, "layer": "table_osm_parks"}, named='key="osm_id", ')
        calls = _script(monkeypatch, [_write_tail("edit", code), "I could not write it."])
        body = _run(client, token, project, att, "mark the buildings")
        assert not _proposals(body) and not _changes(body), "a call whose run cannot tell the layer of an edit landed"
        [refusal] = _refusals(calls, "node.content.write")
        assert "nothing changed" in refusal and re.findall(r"edit (\d+)", refusal) == ["2"], refusal

    def test_a_call_is_refused_when_its_run_raises_and_only_then(self, tmp_curio):
        from utk_curio.backend.app.agents.domain import map_edits

        on_buildings, off = {**MARK, "layer": "table_osm_buildings"}, {**MARK, "enabled": False}
        drawn = {"op": "add", "layer": "sketch", "id": "a", "geometry": {"type": "Point", "coordinates": [4, 4]}}
        wrong = []
        for edits, named in (
            ((MARK,), 'key="osm_id", '),
            ((on_buildings, MARK), 'key="osm_id", '),
            ((MARK,), 'key="osm_id", layer="input_1", '),
            ((on_buildings,), 'key="osm_id", '),
            ((off, on_buildings), 'key="osm_id", '),
            ((off,), 'key="osm_id", '),
            ((off,), ""),
            ((on_buildings,), ""),
            ((on_buildings,), 'keys={"table_osm_roads": "osm_id"}, '),
            ((on_buildings,), 'keys={"table_osm_buildings": "osm_id"}, '),
            ((drawn,), 'new_layers=[{"name": "sketch", "geometry": "Point"}], '),
            ((), ""),
        ):
            code, raised = _over_two(*edits, named=named), None
            try:
                _marked(code)
            except ValueError as error:
                raised = str(error)
            refusal = map_edits.refusal(None, None, EDIT, code)
            if (refusal is None) != (raised is None):
                wrong.append({"code": code, "the run raised": raised, "refused for": refusal})
        assert not wrong, wrong

    def test_the_names_a_refusal_gives_are_names_a_run_takes(self, tmp_curio):
        """A call with neither a layer nor a key is told of both at once, its
        three edits by their numbers, in what a Solve keeps of a failure.
        ``input_1`` is the one layer that input brings, whatever its own name,
        and a layer of an input that brings several goes by its own. The page
        the agents read names the same two."""
        from utk_curio.backend.app.agents.application.solve import budgets
        from utk_curio.backend.app.agents.domain import kept_text, map_edits
        from utk_curio.backend.tests.test_agents.test_map_edits_page import _page

        refusal = map_edits.refusal(None, None, EDIT, _over_two(MARK, MARK, MARK))
        assert refusal, "a call no run takes is not refused"
        assert refusal.count("edit 1, 2, 3") == 2, refusal
        assert kept_text.kept(refusal, None, budgets.ATTEMPT_DETAIL_CHARS) == refusal, len(refusal)
        names, [key] = re.findall(r'layer="(\w+)"', refusal), re.findall(r'key="(\w+)"', refusal)
        marked = {name: _marked(_over_two({**MARK, "layer": name}, named=f'key="{key}", ')) for name in names}
        assert marked == {"input_1": ["table_osm_parks"], "table_osm_buildings": ["table_osm_buildings"]}, refusal
        assert [name for name in names if f'"{name}"' not in _page()] == []


def _over_one(edit: dict) -> str:
    """A call with *edit* that reads the first of its node's inputs alone."""
    return f'return curio_edit_features(input_0, [{edit!r}], key="osm_id")\n'


class TestACallIsHeldToEveryInputOfItsNode:
    """A node writes its call again over every input that feeds it
    (``editFeaturesBehavior.tsx``). So a call an agent wrote over fewer is
    refused when the node's own would fail, wherever the agent wrote it, and
    a node made with no content starts with the call the node writes itself."""

    TWO = [{"id": "city", "type": DL, "content": LOADER, "x": 0, "y": 0},
           {"id": "parks", "type": DL, "content": LOADER, "x": 0, "y": 400}]

    def _create(self, client, user, token, monkeypatch, **params) -> tuple[list, str]:
        """What a ``node.create`` of a Map Editor landed, and what it was told."""
        project = _project(client, user, token, self.TWO)
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB)
        request = {"toolRequest": {"tool": "node.create", "params": {"nodeType": EDIT, **params}}}
        calls = _script(monkeypatch, ["```curio.v1\n" + json.dumps(request) + "\n```", "Done."])
        body = _run(client, token, project, att, "put a Map Editor after the city and the parks")
        [said] = _tool_results(calls[-1], "node.create")
        return [landed["canvas"] for landed in body.get("changes") or []], said

    @pytest.mark.parametrize("inputs, code", [
        (None, NO_EDITS), (["city"], NO_EDITS),
        (["city", "parks"], NO_EDITS.replace("input_0, []", "[input_0, input_1], [], by_input=True")),
    ], ids=["no-input", "one-input", "two-inputs"])
    def test_a_node_made_with_no_content_starts_with_the_call_the_node_writes_itself(
        self, client, user_and_token, tmp_curio, monkeypatch, inputs, code,
    ):
        user, token = user_and_token
        [made], said = self._create(client, user, token, monkeypatch, **({"inputs": inputs} if inputs else {}))
        assert made["node"]["content"] == code
        circles = [(edge["source"], edge["targetHandle"]) for edge in made.get("edges") or []]
        assert circles == list(zip(inputs or [], ("in", "in_1")))
        assert "It starts from the code its template comes with" in said and code in said, said
        assert ("Nothing feeds its input_0 yet" in said) is (inputs is None), said

    @pytest.mark.parametrize("code, lands", [
        (_over_two(MARK, named='key="osm_id", '), False), (_over_one(MARK), False),
        (_over_two({**MARK, "layer": "input_1"}, named='key="osm_id", '), True),
        (_over_one({**MARK, "layer": "input_1"}), True),
    ], ids=["over-both-no-layer", "over-one-no-layer", "over-both", "over-one"])
    def test_a_call_lands_in_a_node_of_two_inputs_when_the_nodes_own_would_run(
        self, client, user_and_token, tmp_curio, monkeypatch, code, lands,
    ):
        from utk_curio.backend.app.agents.domain import map_edits
        from utk_curio.sandbox.util.feature_edits_code import edit_features_code

        again = edit_features_code(map_edits.read(code)["settings"], 2)
        if lands:
            assert _marked(again) == ["table_osm_parks"]
        else:
            with pytest.raises(ValueError, match="Pick the one to edit"):
                _marked(again)
        user, token = user_and_token
        made, said = self._create(client, user, token, monkeypatch, content=code, inputs=["city", "parks"])
        if lands:
            assert [node["node"]["content"] for node in made] == [code.strip()] and len(made[0]["edges"]) == 2, said
        else:
            assert made == [] and "No layer for edit 1" in said, said

    def test_code_written_into_a_node_two_inputs_feed_is_held_to_both(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        edit = {"id": "edit", "type": EDIT, "content": NEW_NODE_OF_TWO, "goal": "Mark the buildings", "x": 700, "y": 0}
        project = _project(client, user, token, [*self.TWO, edit], [
            {"id": source, "source": source, "target": "edit", "sourceHandle": "out", "targetHandle": circle}
            for source, circle in (("city", "in"), ("parks", "in_1"))
        ])
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB, target={"kind": "node", "targetId": "edit"})
        calls = _script(monkeypatch, [_write_tail("edit", _over_one(MARK)), "I could not write it."])
        body = _run(client, token, project, att, "mark the buildings")
        assert not _changes(body), "a call that fails once the node writes it over both its inputs landed"
        [refusal] = _refusals(calls, "node.content.write")
        assert "No layer for edit 1" in refusal, refusal

    def test_a_solve_holds_its_builder_to_both(self, app, tmp_curio):
        """The call over one input runs in the sandbox, and would fail once
        the node writes it over both."""
        spec = _solve_spec("Mark the parks")
        spec["dataflow"]["nodes"].append({"id": "parks", "type": DL, "goal": "Parks", "content": LOADER})
        spec["dataflow"]["edges"].append({"id": "p", "source": "parks", "target": "edit", "targetHandle": "in_1"})
        right = _over_two({**MARK, "layer": "input_1"}, named='key="osm_id", ')
        _events, outcome, inputs = _solve_rounds(app, [_over_one(MARK), right], _Sandbox({}), spec)
        assert [attempt["kind"] for attempt in outcome["attempts"]] == ["map-edits", "executed"], outcome["attempts"]
        assert "No layer for edit 1" in inputs[1]["validationError"], inputs[1]
        assert outcome["candidate"] == right.strip()

    def test_so_does_one_that_runs_nothing(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att, ids, _calls = _applied_what_if(
            client, user, token, monkeypatch, loaders=2,
            edit_intent="Remove building 2 by its building_id", edit_code=REMOVE_TWO,
        )
        body = client.post(
            f"/api/agents/projects/{project}/attachments/{att}/solve", json={"verify": False}, headers=_auth(token),
        ).get_json()
        result = body["results"][ids["edit"]]
        assert result["status"] == "failed" and "No layer for edit 1" in result["error"], result


#: The two buildings a Map Editor node edits in the Solve tests.
BUILDINGS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]}, "properties": {"building_id": 1}},
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [1, 1]}, "properties": {"building_id": 2}},
]}


def _sandbox_says(edits) -> list[str]:
    """The lines the sandbox's step prints for *edits* on the two buildings, as
    the sandbox hands a run's output back: one per line, none empty."""
    from utk_curio.sandbox.util.feature_edits import edit_features

    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        edit_features({"dataType": "geodataframe", "data": json.loads(json.dumps(BUILDINGS))}, edits, key="building_id")
    return [line for line in printed.getvalue().split("\n") if line]


def _code(edits) -> str:
    return NOTE + "return curio_edit_features(input_0, [\n" + "".join(
        f"    {json.dumps(edit)},\n" for edit in edits
    ) + '], key="building_id")\n'


#: What tells the codes of these tests apart in the code a run sends.
MADE_UP_MARK = '"ids": [999]'
REMOVE_TWO_MARK = '{"op": "remove", "ids": [2]}'


class _Sandbox:
    """A fake sandbox: the loader passes, and a Map Editor node's run prints
    what the step prints for the edits its code holds (*printed*, by a mark
    of the code)."""

    def __init__(self, printed: dict[str, list[str]]):
        self.printed = printed
        self.calls: list[dict] = []

    def __call__(self, endpoint, payload):
        self.calls.append(payload)
        if str(payload.get("nodeType") or "").startswith(EDIT):
            said = next((lines for mark, lines in self.printed.items() if mark in payload["code"]), [])
            return {"stdout": list(said), "stderr": "", "output": {"path": "art-edit", "dataType": "dict"}}
        return {"stdout": [], "stderr": "", "output": {"path": "art-load", "dataType": "geodataframe"}}


def _solve_spec(goal="Remove building 2 by its building_id"):
    return {"dataflow": {
        "name": "wf", "task": "a what-if without building 2",
        "nodes": [
            {"id": "load", "type": DL, "goal": "Buildings", "content": LOADER},
            {"id": "edit", "type": EDIT, "goal": goal, "content": ""},
        ],
        "edges": [{"id": "e", "source": "load", "target": "edit", "targetHandle": "in"}],
    }}


def _solve_rounds(app, replies, sandbox, spec=None):
    from utk_curio.backend.tests.test_agents.test_verified_rounds import KEY, _rounds

    _seed_builtin(KEY)
    spec = spec or _solve_spec()
    return _rounds(app, spec["dataflow"]["nodes"][1], replies=replies, exec_fn=sandbox, spec=spec)


class TestSolveHoldsAnAgentsCodeToTheNodesReader:
    def test_code_the_node_cannot_read_is_refused_before_the_sandbox_and_corrected(self, app, tmp_curio):
        sandbox = _Sandbox({REMOVE_TWO_MARK: _sandbox_says([{"op": "remove", "ids": [2]}])})
        _events, outcome, inputs = _solve_rounds(app, [UNREADABLE, REMOVE_TWO], sandbox)
        assert [attempt["kind"] for attempt in outcome["attempts"]] == ["map-edits", "executed"], outcome["attempts"]
        assert outcome["verdict"] == "pass" and outcome["candidate"] == REMOVE_TWO_LANDED
        # The code the node cannot read never ran.
        assert not any('"delete"' in call["code"] for call in sandbox.calls), sandbox.calls
        # The correction was told why, in the node's own words.
        assert "Map Editor" in inputs[1]["validationError"] and PROBLEM in inputs[1]["validationError"]

    @pytest.mark.parametrize("refused", [UNREADABLE, KEYLESS], ids=["not-read", "no-run-takes-it"])
    def test_a_builder_that_sends_a_refused_call_again_is_told_so_and_stopped(
        self, app, tmp_curio, monkeypatch, refused,
    ):
        """As one that sends code again whose run failed is: told that it
        repeats itself, and stopped after as many repeats, the call never run."""
        from utk_curio.backend.app.agents.application.solve import budgets
        from utk_curio.backend.app.agents.domain import agent_text

        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "20")
        sandbox = _Sandbox({})
        _events, outcome, inputs = _solve_rounds(app, [refused] * 20, sandbox)
        kinds = [attempt["kind"] for attempt in outcome["attempts"]]
        repeats = budgets.MAX_REPEATED_ATTEMPTS_HARD
        assert kinds == ["map-edits"] + ["repeated-attempt"] * repeats, (len(kinds), kinds[:3])
        assert outcome["stoppedBy"] == "repeat", outcome["stoppedBy"]
        assert not [call for call in sandbox.calls if str(call.get("nodeType")).startswith(EDIT)], sandbox.calls
        first, again = inputs[1]["validationError"], inputs[2]["validationError"]
        assert again == agent_text.message("solve.repeated-attempt", previous_error=first), again

    def test_an_unverified_solve_never_writes_code_the_node_cannot_read(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """``verify: false`` writes content without running it, and holds a
        Map Editor node's code to the node's reader as a verified Solve does."""
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project = _project(client, user, token, [])
        plan = {
            "goal": "a what-if without building 2",
            "nodes": [
                {"ref": "load", "nodeType": DL, "title": "Buildings", "intent": "synthetic sample buildings, by building_id"},
                {"ref": "edit", "nodeType": EDIT, "title": "Building 2 removed", "intent": "Remove building 2 by its building_id"},
            ],
            "edges": [{"from": "load", "to": "edit"}],
        }
        plan_tail = "Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"

        def _reply(calls):
            frame = calls[-1][-1]["content"]
            if "[delegated task" not in frame:
                return plan_tail
            if f'"nodeType": "{EDIT}"' in frame:
                return UNREADABLE
            return 'import pandas as pd\nreturn pd.DataFrame({"building_id": [1, 2]})'

        _install(client, token, project, DFB, NB)
        att = _attach(client, token, project, DFB)
        _script(monkeypatch, [_reply])
        graph = _landed_graph(_run(client, token, project, att, "plan a what-if without building 2"))
        edit = next(n["id"] for n in graph["nodes"] if str(n.get("type", "")).startswith(EDIT))
        body = client.post(
            f"/api/agents/projects/{project}/attachments/{att}/solve",
            json={"verify": False}, headers=_auth(token),
        ).get_json()
        result = body["results"][edit]
        assert result["status"] == "failed", result
        assert "Map Editor" in result["error"], result
        spec = projects_storage.read_spec(_user_dir_key(user), project)
        assert next(n for n in spec["dataflow"]["nodes"] if n["id"] == edit)["content"] == ""


class TestSolveReadsMadeUpIdsFromTheWholeRun:
    """The sandbox's step reports an id no feature has, and the run goes on: a
    Map Editor node an agent filled with made-up ids passes the sandbox. Solve
    reads the report and the round fails, with the step's own line."""

    def test_an_id_no_feature_has_fails_the_round_with_the_steps_own_line(self, app, tmp_curio):
        made_up = [{"op": "remove", "ids": [999]}]
        said = _sandbox_says(made_up)
        [line] = [text for text in said if "has no feature with building_id 999" in text]
        sandbox = _Sandbox({
            MADE_UP_MARK: said,
            REMOVE_TWO_MARK: _sandbox_says([{"op": "remove", "ids": [2]}]),
        })
        _events, outcome, inputs = _solve_rounds(app, [_code(made_up), REMOVE_TWO], sandbox)
        assert [attempt["kind"] for attempt in outcome["attempts"]] == ["map-edits", "executed"], outcome["attempts"]
        assert line in outcome["attempts"][0]["detail"]
        assert line in inputs[1]["validationError"]
        assert outcome["candidate"] == REMOVE_TWO_LANDED

    def test_a_report_line_past_the_tail_a_record_keeps_is_read_too(self, app, tmp_curio):
        """The report comes first, and 40 adds of features the layer already
        has follow it, each a line: over 2,000 characters, more than the tail
        of a run's output that a record keeps."""
        made_up = [{"op": "remove", "ids": [999]}] + [
            {"op": "add", "id": 1, "geometry": {"type": "Point", "coordinates": [0, k]}} for k in range(40)
        ]
        said = _sandbox_says(made_up)
        [line] = [text for text in said if "has no feature with building_id 999" in text]
        after = "\n".join(said[said.index(line) + 1:])
        assert len(after) > 2000, len(after)
        sandbox = _Sandbox({
            MADE_UP_MARK: said,
            REMOVE_TWO_MARK: _sandbox_says([{"op": "remove", "ids": [2]}]),
        })
        _events, outcome, inputs = _solve_rounds(app, [_code(made_up), REMOVE_TWO], sandbox)
        assert [attempt["kind"] for attempt in outcome["attempts"]] == ["map-edits", "executed"], outcome["attempts"]
        assert line in inputs[1]["validationError"]


#: A bow tie, an outline that crosses itself, by the two buildings, and what
#: tells the code that adds it apart in the code a run sends.
BOW_TIE = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
CROSSING_MARK = '"op": "add", "id": 3'


class TestSolveReadsSkippedAreasFromTheRun:
    """The sandbox's step skips an edit whose area the map cannot draw, says
    so, and the run goes on: a Map Editor node an agent filled with such an
    area passes the sandbox. Solve reads the step's line, and the round fails
    with it (#1121)."""

    def test_an_area_that_crosses_itself_fails_the_round_with_the_steps_own_line(self, app, tmp_curio):
        crossing = [{"op": "add", "id": 3, "geometry": BOW_TIE}]
        said = _sandbox_says(crossing)
        [line] = [text for text in said if "cross itself" in text]
        sandbox = _Sandbox({
            CROSSING_MARK: said,
            REMOVE_TWO_MARK: _sandbox_says([{"op": "remove", "ids": [2]}]),
        })
        _events, outcome, inputs = _solve_rounds(app, [_code(crossing), REMOVE_TWO], sandbox)
        assert [attempt["kind"] for attempt in outcome["attempts"]] == ["map-edits", "executed"], outcome["attempts"]
        assert line in outcome["attempts"][0]["detail"]
        assert line in inputs[1]["validationError"]
        assert outcome["candidate"] == REMOVE_TWO_LANDED


class TestSolveContextGivesTheNeighboursCalls:
    """A node's context names its Map Editor neighbours' calls, so what an
    agent writes below a what-if knows what it changed."""

    def _spec(self, edit_code):
        return {"dataflow": {
            "name": "wf", "task": "shade without the towers",
            "nodes": [
                {"id": "load", "type": DL, "goal": "Buildings", "content": LOADER},
                {"id": "edit", "type": EDIT, "goal": "Remove the towers", "content": edit_code},
                {"id": "shade", "type": CA, "goal": "Shade per park", "content": ""},
            ],
            "edges": [
                {"id": "e1", "source": "load", "target": "edit"},
                {"id": "e2", "source": "edit", "target": "shade"},
            ],
        }}

    def test_an_upstream_map_edits_node_gives_its_call(self, tmp_curio):
        from utk_curio.backend.app.agents.domain import node_context

        context = node_context.compose_node_context("4242", "p-context", self._spec(REMOVE_TWO), "shade")
        [row] = [row for row in context["upstream"] if row["id"] == "edit"]
        assert row.get("mapEditsCall") == REMOVE_TWO, row
        # The loader is no Map Editor node: its row is as before.
        [loader] = [row for row in context["upstream"] if row["id"] == "load"]
        assert "mapEditsCall" not in loader

    def test_a_long_call_is_cut_and_says_so(self, tmp_curio):
        from utk_curio.backend.app.agents.domain import node_context

        many = _code([{"op": "remove", "ids": list(range(k * 100, k * 100 + 100))} for k in range(10)])
        context = node_context.compose_node_context("4242", "p-context", self._spec(many), "shade")
        [row] = [row for row in context["upstream"] if row["id"] == "edit"]
        call = row.get("mapEditsCall") or ""
        assert call.startswith(many[:500]) and len(call) < len(many), len(call)
        assert "truncated" in call


class TestTheUsersOwnCodeIsNeverRefused:
    def test_the_code_on_the_node_runs_with_its_reported_ids_and_passes(self, app, tmp_curio):
        """Round 0 of a node with code runs that code, the user's own: ids the
        run reports no feature has are the user's to keep."""
        from utk_curio.backend.tests.test_agents.test_verified_rounds import KEY, _rounds

        _seed_builtin(KEY)
        made_up = [{"op": "remove", "ids": [999]}]
        spec = _solve_spec()
        node = {**spec["dataflow"]["nodes"][1], "content": _code(made_up)}
        spec["dataflow"]["nodes"][1] = node
        sandbox = _Sandbox({MADE_UP_MARK: _sandbox_says(made_up)})
        _events, outcome, inputs = _rounds(app, node, replies=[], exec_fn=sandbox, spec=spec, start_from_current=True)
        assert [attempt["kind"] for attempt in outcome["attempts"]] == ["executed"], outcome["attempts"]
        assert inputs == [] and outcome["candidate"] == node["content"]


def _applied_what_if(client, user, token, monkeypatch, *, edit_intent, edit_code, loaders=1):
    """A Dataflow Builder plan of *loaders* loaders, each on a circle of a Map
    Editor node, landed; the Node Builder writes each node's code when asked,
    *edit_code* for the Map Editor node. Returns the project, the builder's
    attachment, the node ids by plan ref and the calls the model got."""
    project = _project(client, user, token, [])
    loads = [f"load{k}" if k else "load" for k in range(loaders)]
    plan = {
        "goal": "a what-if without building 2",
        "nodes": [
            *({"ref": ref, "nodeType": DL, "title": f"Buildings {ref}",
               "intent": "synthetic sample buildings, by building_id"} for ref in loads),
            {"ref": "edit", "nodeType": EDIT, "title": "Map Editor", "intent": edit_intent},
        ],
        "edges": [
            {"from": ref, "to": "edit", **({"toHandle": f"in_{k}"} if k else {})} for k, ref in enumerate(loads)
        ],
    }
    plan_tail = "Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"

    def _reply(calls):
        frame = calls[-1][-1]["content"]
        if "[delegated task" not in frame:
            return plan_tail
        if f'"nodeType": "{EDIT}"' in frame:
            return edit_code
        return 'import pandas as pd\nreturn pd.DataFrame({"building_id": [1, 2]})'

    _install(client, token, project, DFB, NB)
    att = _attach(client, token, project, DFB)
    calls = _script(monkeypatch, [_reply])
    graph = _landed_graph(_run(client, token, project, att, "plan a what-if without building 2"))
    ids = {
        "edit" if str(node.get("type", "")).startswith(EDIT) else "load": node["id"]
        for node in graph["nodes"]
    }
    return project, att, ids, calls


#: The code a Map Editor node fed by two circles writes for itself when it is
#: dropped (``editFeaturesCode(undefined, 2)``).
NEW_NODE_OF_TWO = (
    "# Map Editor writes this code from its edit list: each edit, in the\n"
    "# order it was made, on the features whose key is one of its ids. It is\n"
    "# written again when the list changes.\n"
    "return curio_edit_features([input_0, input_1], [], by_input=True)\n"
)


def _edit_requests(calls) -> list:
    """The requests an agent got for the Map Editor node's code."""
    return [
        call[-1]["content"] for call in calls
        if "[delegated task" in call[-1]["content"] and f'"nodeType": "{EDIT}"' in call[-1]["content"]
    ]


class TestAnEmptyMapEditsNodeIsFilledOnlyWhenItsGoalNamesEdits:
    def test_a_goal_that_names_no_edits_gives_the_node_its_call_with_none(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Solve asks no agent for the edits of a node whose goal names none:
        the node is resolved with no edits, holding the code the node writes
        for itself when it is dropped, over the circles that feed it, and the
        user makes the edits on the map."""
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key
        from utk_curio.sandbox.util.feature_edits_code import new_node_code

        user, token = user_and_token
        project, att, ids, calls = _applied_what_if(
            client, user, token, monkeypatch, loaders=2,
            edit_intent="Read the map's layers, and edit them on the map", edit_code=REMOVE_TWO,
        )
        body = client.post(
            f"/api/agents/projects/{project}/attachments/{att}/solve",
            json={"verify": False}, headers=_auth(token),
        ).get_json()
        result = body["results"][ids["edit"]]
        assert result["status"] == "solved", result
        assert result["verification"] == {
            "status": "no-content",
            "reason": "Map Editor: its goal names no edits, so its call holds none; make them on its map",
        }
        assert not _edit_requests(calls), "an agent was asked for the edits of a node whose goal names none"
        spec = projects_storage.read_spec(_user_dir_key(user), project)
        held = next(n for n in spec["dataflow"]["nodes"] if n["id"] == ids["edit"])["content"]
        assert held == NEW_NODE_OF_TWO == new_node_code(2)

    def test_a_call_with_no_edits_the_node_holds_stays_as_it_is(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A node whose goal names no edits keeps the call it holds, with no
        edits but its key: the user's own, never written over."""
        from utk_curio.backend.app.projects import storage as projects_storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project, att, ids, calls = _applied_what_if(
            client, user, token, monkeypatch,
            edit_intent="Read the map's layers, and edit them on the map", edit_code=REMOVE_TWO,
        )
        keyed = 'return curio_edit_features(input_0, [], key="building_id")\n'
        spec = projects_storage.read_spec(_user_dir_key(user), project)
        next(n for n in spec["dataflow"]["nodes"] if n["id"] == ids["edit"])["content"] = keyed
        projects_storage.write_spec(_user_dir_key(user), project, spec)
        body = client.post(
            f"/api/agents/projects/{project}/attachments/{att}/solve",
            json={"verify": False}, headers=_auth(token),
        ).get_json()
        assert body["results"][ids["edit"]]["verification"]["status"] == "no-content", body["results"]
        assert not _edit_requests(calls)
        spec = projects_storage.read_spec(_user_dir_key(user), project)
        assert next(n for n in spec["dataflow"]["nodes"] if n["id"] == ids["edit"])["content"] == keyed

    def test_a_goal_that_names_edits_is_filled_and_the_result_names_the_agent(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A node whose goal names its edits is filled, and each solved node's
        result names the agent that wrote it, which the canvas names the
        node's change after."""
        from utk_curio.backend.tests.test_agents.test_routes_solve import TestStreamedSolve

        user, token = user_and_token
        project, att, ids, _calls = _applied_what_if(
            client, user, token, monkeypatch,
            edit_intent="Remove building 2 by its building_id", edit_code=REMOVE_TWO,
        )
        response = client.post(
            f"/api/agents/projects/{project}/attachments/{att}/solve/stream",
            json={"verify": False}, headers=_auth(token),
        )
        results = {
            payload["nodeId"]: payload for name, payload in TestStreamedSolve()._sse_events(response)
            if name == "node_result"
        }
        edit = results[ids["edit"]]
        assert edit["status"] == "solved" and edit["content"] == REMOVE_TWO_LANDED, edit
        assert edit.get("agent") == "Node Builder", edit

    def test_the_shipped_examples_goals_name_edits_where_their_code_holds_some(self):
        """The rule, on every Map Editor node the shipped dataflows hold: a
        goal names edits where its code holds some, and names none where the
        node's edits are left to the map."""
        import glob

        from utk_curio import shipped
        from utk_curio.backend.app.agents.domain import map_edits

        seen = []
        for path in sorted(glob.glob(str(shipped.path("docs") / "examples" / "**" / "*.json"), recursive=True)):
            try:
                with open(path, encoding="utf-8") as handle:
                    flow = json.load(handle).get("dataflow")
            except (ValueError, AttributeError, UnicodeDecodeError):
                continue
            for node in (flow or {}).get("nodes") or []:
                if isinstance(node, dict) and map_edits.is_map_edits(None, None, node.get("type")):
                    seen.append((node["id"], map_edits.goal_names_edits(node.get("goal")),
                                 not map_edits.holds_no_edits(node.get("content"))))
        assert len(seen) >= 5, seen
        assert all(names == holds for _id, names, holds in seen), seen
        assert {holds for _id, _names, holds in seen} == {True, False}, seen

    def test_the_words_a_goal_names_edits_by(self):
        """The words the rule reads, which the map-edits skill names for
        agents: what each of the node's edits does, as its list says it,
        and the plain words for the same."""
        from utk_curio.backend.app.agents.domain import map_edits

        assert map_edits.EDIT_WORDS == (
            "remove", "delete", "drop", "restore", "put back", "set", "change", "scale", "multiply",
            "raise", "lower", "increase", "decrease", "cut", "cap", "compute", "redraw", "reshape",
            "move", "add", "draw",
        )


#: A package the user made, whose template names the Map Editor behavior.
USER_PACKAGE = "user.whatif@1"
USER_EDITS = "user.whatif/edits"


def _write_user_package(user_key: str) -> None:
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    folder = user_packages_dir(user_key) / USER_PACKAGE
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps({
        "id": "user.whatif", "version": "1.0.0", "name": "What-if edits", "publisher": "t",
        "description": "Edits for a what-if", "compatibility": {"major": 1}, "permissions": [],
        "templates": [{
            "id": "edits", "label": "What-if Edits", "category": "data", "engine": "python",
            "editor": "code", "hasCode": True, "behavior": "edit-features",
            "description": "Edits a map's layers for a what-if.",
            "inputPorts": [{"types": ["GEODATAFRAME", "DATAFRAME", "LIST", "JSON"], "cardinality": "[1,n]"}],
            "outputPorts": [{"types": ["GEODATAFRAME", "DATAFRAME", "JSON"], "cardinality": "1"}],
        }],
    }), encoding="utf-8")


class TestTheBehaviorIsReadAsARunFindsTheNodesPackage:
    def test_the_accounts_copy_names_it_and_the_catalogs_does_where_the_account_has_none(self, tmp_curio):
        from utk_curio.backend.app.packages import service as packages_services

        _write_user_package("4242")
        assert packages_services.template_behavior("4242", None, USER_EDITS) == "edit-features"
        assert packages_services.template_behavior("4242", None, USER_EDITS + "@1") == "edit-features"
        # The account holds no copy of the built-in package here: the catalog's names it.
        assert packages_services.template_behavior("4242", None, EDIT) == "edit-features"
        assert packages_services.template_behavior("4242", None, DL) == "code"
        assert packages_services.template_behavior("4242", None, "user.ghost/none") is None

    def test_a_users_template_that_names_the_behavior_is_held_to_the_nodes_reader(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project = _project(
            client, user, token, [{"id": "n1", "type": DL, "content": LOADER, "x": 0, "y": 0}],
            packages=[USER_PACKAGE],
        )
        _write_user_package(_user_dir_key(user))
        _install(client, token, project, NB)
        att = _attach(client, token, project, NB)
        calls = _script(monkeypatch, [_create_tail(UNREADABLE, node_type=USER_EDITS), "I could not write it."])
        body = _run(client, token, project, att, "add a what-if node that removes building 2")
        assert not _proposals(body) and not _changes(body), "code the user's Map Editor template cannot read landed"
        [refusal] = _refusals(calls, "node.create")
        assert "Map Editor" in refusal and PROBLEM in refusal, refusal


class TestWhatARoundSaysOfSkippedEditsHoldsNoKey:
    def test_what_a_round_says_of_an_id_no_feature_has_holds_no_key_its_run_was_handed(self, app, tmp_curio):
        from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT
        from utk_curio.backend.tests.test_agents.test_verified_rounds import KEY, _rounds
        from utk_curio.common import redaction

        made_up = [{"op": "remove", "ids": [PLAIN_SHORT]}]
        said = _sandbox_says(made_up)
        assert any(PLAIN_SHORT in line for line in said), said
        sandbox = _Sandbox({
            json.dumps(made_up[0]): said,
            REMOVE_TWO_MARK: _sandbox_says([{"op": "remove", "ids": [2]}]),
        })
        _seed_builtin(KEY)
        spec = _solve_spec()
        _events, outcome, inputs = _rounds(
            app, spec["dataflow"]["nodes"][1], replies=[_code(made_up), REMOVE_TWO], exec_fn=sandbox, spec=spec,
            secrets_fn=lambda codes, **_quiet: {"pin": PLAIN_SHORT},
        )
        assert [attempt["kind"] for attempt in outcome["attempts"]] == ["map-edits", "executed"], outcome["attempts"]
        for name, text in (
            ("the refused round's attempt", outcome["attempts"][0]["detail"]),
            *(("a line of the trail", line) for line in outcome["roundsTrace"]),
            ("the error the correction is told", inputs[1]["validationError"]),
        ):
            assert text and not redaction.holds(text, [PLAIN_SHORT]), f"{name}: {text!r}"


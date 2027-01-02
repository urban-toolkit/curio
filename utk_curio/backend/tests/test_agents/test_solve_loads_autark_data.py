"""An Autark node whose document loads data is solved once that data loaded; one only a browser runs says so.

Three whole builds of 01-01 were "solved" and drew nothing: a map of an
extract that holds no area called "Lower Manhattan", two cities whose files
are not where the document says, and a map of three tables its input gives it
in another workspace. Each document was valid, which is all Solve checked. A
fourth stopped below an OpenStreetMap load nobody had made: its first Python
step was run ten times with nothing on its input.

- A valid document that loads data is loaded on the server, as its page has it
  loaded, once a try. A load that fails is a failed try, whose reason the
  builder gets. A document that only loads ran, then, and the nodes below it
  run on what it loaded.
- One that also draws or computes stays one only a browser runs, whose data is
  known to load, and the sentence that counts it as solved says so.
- A map or a plot that draws none of the tables that are there is refused
  before any load, with the workspace they are in.

The sandbox is a stand-in here: the JavaScript it is handed is the page's own
compiler's. ``test_execution/test_runner.py`` holds the runner to what a run on
the server sends. Names main lacks are read inside each test, so the module
imports on main and each test fails at its own check.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.application import spec_reads
from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.domain import contracts, document_validation
from utk_curio.backend.app.execution import autk_spec_kind, workflow_spec
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests._support.plan_answers import PLAN_LANDED, after_the_plan
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _sse_events
from utk_curio.backend.tests.test_agents.test_verified_rounds import _rounds
from utk_curio.backend.tests.test_agents.test_written_documents_regression import AUTK, DFB, NB, TEMPLATES, VALID_AUTK

REPO = Path(__file__).resolve().parents[4]
CA = "curio.builtin/python-computation"

#: The extract each document loads, which the goal of its node names.
EXTRACT = "docs/examples/data/lower_mnt.osm.pbf"
OSM = {
    "type": "osm", "outputTableName": "table_osm", "pbfFileUrl": EXTRACT,
    "queryArea": {"bbox": [-74.0125, 40.7032, -74.005, 40.7085]},
    "autoLoadLayers": {"layers": ["roads", "buildings"]},
}
#: The area the extract holds nothing of, by the name a build gave it.
NOWHERE = {"geocodeArea": "Lower Manhattan, New York", "areas": ["Lower Manhattan"]}
#: What the load of it says, as the sandbox's Node prints it.
NO_AREA = (
    "Error: autk data load produced 2 fewer table(s) than the spec asked for - missing: table_osm_roads, "
    'table_osm_buildings (osm: No area boundary found in PBF for: "Lower Manhattan". Verify names and include the '
    "requested boundaries in the extract.)\n    at [stdin]:254:15"
)
#: What the load of a file that is not there says.
NOT_THERE = "Error: osm: Failed to fetch PBF file: 404 NOT FOUND\n    at [stdin]:254:15"
ROADS = {"map": {"layerRefs": [{"dataRef": "table_osm_roads"}]}}


def _doc(*parts: dict, area: dict | None = None) -> str:
    """One document of *parts*, its OpenStreetMap load cut to *area*."""
    held = {key: value for part in parts for key, value in part.items()}
    if area is not None:
        held["data"] = [{**source, "queryArea": area} for source in held["data"]]
    return json.dumps(held)


LOADS = {"data": [OSM]}
#: The three kinds of document that load data: one that only loads it, one
#: that draws it and one that computes over it.
KINDS = {
    "loads": (LOADS,),
    "draws": (LOADS, ROADS),
    "computes": (LOADS, {"compute": [{
        "dataRef": "table_osm_roads", "attributes": {"lanes": "lanes"}, "outputColumnName": "twice",
        "wgslFunction": "return lanes * 2.0;"}]}),
}


class _Sandbox:
    """A stand-in for the sandbox: a load of :data:`NOWHERE` fails with what a
    real one *says*, and anything else gives what its kind of run gives."""

    def __init__(self, *, down: bool = False, says: str = NO_AREA):
        self.calls: list[tuple[str, dict]] = []
        self.down, self.says = down, says

    def __call__(self, endpoint, payload):
        self.calls.append((endpoint, payload))
        if self.down:
            raise ConnectionError("the sandbox is down")
        if "Lower Manhattan" in payload["code"]:
            return {"stdout": [], "stderr": self.says, "output": {"path": "", "dataType": "str"}}
        kind = "list" if endpoint == "/execJs" else "dataframe"
        return {"stdout": [], "stderr": "", "output": {"path": f"art-{len(self.calls)}", "dataType": kind}}

    def loads(self) -> list[dict]:
        return [payload for endpoint, payload in self.calls if endpoint == "/execJs"]


def _node(content: str = "", goal: str = f"City: load the streets of {EXTRACT}") -> dict:
    return {"id": "n1", "type": AUTK, "goal": goal, "content": content}


class TestALoadIsPartOfTheTry:
    @pytest.mark.parametrize("kind", list(KINDS))
    def test_a_load_that_fails_is_a_failed_try_whose_reason_the_builder_gets(self, app, tmp_curio, kind):
        """On main the first document was called valid, and the loop ended."""
        wrong, right = _doc(*KINDS[kind], area=NOWHERE), _doc(*KINDS[kind])
        sandbox = _Sandbox()
        _events, outcome, asked = _rounds(app, _node(), replies=[wrong, right], exec_fn=sandbox)
        first = outcome["attempts"][0]
        assert (first["verdict"], first["kind"]) == ("fail", "execution-error"), outcome["attempts"]
        assert 'No area boundary found in PBF for: "Lower Manhattan"' in first["stderrTail"], first
        assert 'No area boundary found in PBF for: "Lower Manhattan"' in asked[1]["validationError"], asked[1]
        assert asked[1]["previousAttempt"] == wrong
        # The second try's load worked, and it was the second load: one a try.
        assert outcome["candidate"] == right and outcome["rounds"] == 2, outcome["attempts"]
        assert len(sandbox.loads()) == len(sandbox.calls) == 2, [endpoint for endpoint, _ in sandbox.calls]

    def test_a_document_that_only_loads_data_ran_once_its_data_loaded(self, app, tmp_curio):
        """What it loaded is its node's output, for the nodes below it."""
        _events, outcome, _asked = _rounds(app, _node(), replies=[_doc(LOADS)], exec_fn=_Sandbox())
        evidence = outcome["evidence"]
        assert outcome["verdict"] == "pass", outcome
        assert evidence["output"] == {"path": "art-1", "dataType": "list"}, evidence
        assert [(a["verdict"], a["outputDataType"]) for a in outcome["attempts"]] == [("pass", "list")]

    @pytest.mark.parametrize("kind", ["draws", "computes"])
    def test_one_that_also_draws_or_computes_stays_one_only_a_browser_runs(self, app, tmp_curio, kind):
        """Its data is known to load, and nothing says it ran, nor hands what
        it loaded on as what its node puts out."""
        sandbox = _Sandbox()
        _events, outcome, _asked = _rounds(app, _node(), replies=[_doc(*KINDS[kind])], exec_fn=sandbox)
        evidence = outcome["evidence"]
        assert (outcome["verdict"], evidence["documentValidated"]) == ("not-executable", "autk-grammar"), outcome
        assert evidence["dataLoaded"] is True and "output" not in evidence, evidence
        assert len(sandbox.loads()) == 1

    def test_a_document_with_no_data_of_its_own_asks_the_sandbox_nothing(self, app, tmp_curio):
        """A guard: a map of its node's input is the browser's alone."""
        sandbox = _Sandbox()
        _events, outcome, _asked = _rounds(app, _node(), replies=[VALID_AUTK], exec_fn=sandbox)
        assert outcome["verdict"] == "not-executable" and "dataLoaded" not in outcome["evidence"], outcome
        assert sandbox.calls == []

    def test_a_file_that_is_not_there_is_asked_for_once_a_try(self, app, tmp_curio):
        """In a Solve, whose other nodes' outputs are at hand: "not found" is
        the load's own word here, not that of an output that is gone, after
        which the nodes above would be run again."""
        sandbox = _Sandbox(says=NOT_THERE)
        made = {"other": {"path": "art-other", "dataType": "dataframe"}}
        _events, outcome, asked = _rounds(
            app, _node(), replies=[_doc(LOADS, area=NOWHERE), _doc(LOADS)], exec_fn=sandbox,
            prior_outputs_fn=lambda: made)
        assert "404 NOT FOUND" in asked[1]["validationError"], asked[1]
        assert (outcome["verdict"], outcome["rounds"], len(sandbox.loads())) == ("pass", 2, 2), outcome["attempts"]

    def test_a_sandbox_that_is_down_leaves_the_node_as_it_was(self, app, tmp_curio):
        """As it leaves a node that holds code: nobody checked the document."""
        _events, outcome, _asked = _rounds(app, _node(), replies=[_doc(LOADS)], exec_fn=_Sandbox(down=True))
        assert outcome["verdict"] == "infrastructure", outcome
        assert outcome["rounds"] == 1

    def test_a_server_that_cannot_compile_a_load_checks_the_document_alone(self, app, tmp_curio, monkeypatch):
        """With no built frontend, or no Node, no page's load runs there
        either: the document is checked against its grammar, as before."""
        from utk_curio.common import autk_data_compiler

        monkeypatch.setattr(autk_data_compiler, "is_here", lambda: False, raising=False)
        sandbox = _Sandbox()
        _events, outcome, _asked = _rounds(app, _node(), replies=[_doc(LOADS)], exec_fn=sandbox)
        assert (outcome["verdict"], sandbox.calls) == ("not-executable", [])
        assert outcome["evidence"]["documentValidated"] == "autk-grammar"


def _below(content: str, **above: str) -> dict:
    """A dataflow of the nodes *above*, each feeding the next, and below them
    the map ``n1`` with *content*."""
    nodes = [{"id": name, "type": CA if name == "code" else AUTK, "goal": name, "content": held}
             for name, held in above.items()] + [_node(content, goal="Sky: map the streets")]
    ids = [node["id"] for node in nodes]
    return {"dataflow": {"nodes": nodes, "name": "wf", "task": "the sky", "edges": [
        {"id": f"e{n}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in"}
        for n, (source, target) in enumerate(zip(ids, ids[1:]))]}}


#: A load into a workspace of its own, and a GPU pass over it that names none,
#: which its page places where its tables are: the build's two nodes.
IN_WALL_STREET = _doc({
    "workspaces": [{"name": "wall-street", "coordinateFormat": "EPSG:32618", "precisionGrid": 0.01}],
    "data": [{**OSM, "workspace": "wall-street"}],
})
SKY = json.dumps({"compute": [{
    "type": "render", "outputTableName": "table_road_sky", "tileSize": 64,
    "layers": [{"id": "buildings", "dataRef": "table_osm_buildings", "type": "buildings"}],
    "viewpoints": {"dataRef": "table_osm_roads", "sampling": {"directions": 4, "pitchDeg": 45}},
    "aggregation": {"type": "classes"},
}]})


class TestAMapDrawsTablesThatAreThere:
    @pytest.mark.parametrize("drawn", [["table_osm_roads", "table_osm_buildings"],
                                       ["table_osm_buildings", "table_road_sky"]], ids=["loaded", "computed"])
    def test_a_map_of_tables_in_another_workspace_is_told_which(self, app, tmp_curio, drawn):
        """On main the map was valid and drew nothing: "every layer this
        document asks for names data the dataflow does not produce"."""
        layers = [{"dataRef": table} for table in drawn]
        nowhere, there = (json.dumps({"map": {"layerRefs": layers, **named}})
                          for named in ({}, {"workspace": "wall-street"}))
        sandbox = _Sandbox()
        spec = _below("", city=IN_WALL_STREET, sky=SKY)
        _events, outcome, asked = _rounds(
            app, spec["dataflow"]["nodes"][-1], replies=[nowhere, there], exec_fn=sandbox, spec=spec)
        first = outcome["attempts"][0]
        assert (first["verdict"], first["kind"]) == ("fail", "document-invalid"), outcome["attempts"]
        told = asked[1]["validationError"]
        assert "in the workspace 'wall-street': table_osm_buildings, table_osm_roads, table_road_sky" in told, told
        assert f"It draws in the default workspace: {', '.join(drawn)}" in told, told
        assert (outcome["verdict"], outcome["candidate"]) == ("not-executable", there), outcome["attempts"]
        assert sandbox.calls == []

    @pytest.mark.parametrize("above, content", [
        # One of its layers is there: the page draws it.
        ({"city": IN_WALL_STREET},
         {"workspace": "wall-street", "layerRefs": [{"dataRef": "table_osm_roads"}, {"dataRef": "table_osm_parks"}]}),
        # An input by its number, which one layer alone answers to.
        ({"city": IN_WALL_STREET}, {"layerRefs": [{"dataRef": "input_0"}]}),
        # Code names its own tables, and it has not run.
        ({"city": IN_WALL_STREET, "code": "return input_0"}, {"layerRefs": [{"dataRef": "streets"}]}),
        # Nothing feeds it yet.
        ({}, {"layerRefs": [{"dataRef": "streets"}]}),
    ], ids=["some", "by-number", "below-code", "no-input"])
    def test_a_map_the_page_may_draw_is_never_refused(self, app, tmp_curio, above, content):
        """A guard: only where every name is known, and none of the map's is
        among them."""
        spec, document = _below("", **above), json.dumps({"map": content})
        _events, outcome, _asked = _rounds(
            app, spec["dataflow"]["nodes"][-1], replies=[document], exec_fn=_Sandbox(), spec=spec)
        assert (outcome["verdict"], outcome["candidate"]) == ("not-executable", document), outcome["attempts"]

    def test_the_way_out_is_told_whole_of_two_cities_in_workspaces_of_their_own(self):
        """A refusal is kept to a length: each workspace is named before its
        tables, and what to do before what the document drew."""
        tables = {(city, f"table_osm_{layer}_of_the_extract") for city in ("back-bay", "chicago-loop")
                  for layer in ("surface", "parks", "water", "roads", "buildings", "coastline", "rail")}
        arriving = autk_spec_kind.Arriving(autk_spec_kind.in_order(tables), tables)
        said = document_validation.validate(AUTK, json.dumps({"map": {"layerRefs": [{"dataRef": "roads"}]}}),
                                            arriving=arriving)["detail"]
        for words in ("in the workspace 'back-bay': ", "in the workspace 'chicago-loop': ",
                      'give each map or plot the "workspace" its tables are in'):
            assert words in said, said

    def test_no_map_curio_ships_is_refused(self):
        """Over every dataflow Curio ships, each Autark document is checked as
        Solve checks one, with the tables the documents above it give."""
        checked = known = 0
        for path in sorted((REPO / "docs" / "examples").rglob("*.json")):
            spec = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(spec, dict) or not isinstance(spec.get("dataflow"), dict):
                continue
            graph = workflow_spec.parse_workflow_dict(spec)
            for node in graph.nodes:
                if not document_validation.holds_autark(node.raw_type) or autk_spec_kind.is_unwritten(node.content):
                    continue
                arriving = autk_spec_kind.tables_arriving(
                    graph, node.id, lambda each: document_validation.holds_autark(each.raw_type))
                said = document_validation.validate(
                    node.raw_type, graph.node_code(node, "json"), arriving=arriving)
                assert said["status"] == document_validation.STATUS_VALID, (path.name, node.title, said)
                checked += 1
                known += bool(arriving and arriving.tables)
        assert checked > 100 and known > 10, (checked, known)


def test_the_builder_of_a_step_below_a_load_is_told_what_it_loads(app, tmp_curio):
    """It was told of no input at all, and wrote code that reads none."""
    spec = _below("", city=_doc(LOADS))
    step = spec["dataflow"]["nodes"][-1]
    step["type"] = CA
    _events, _outcome, asked = _rounds(app, step, replies=["return input_0"], exec_fn=_Sandbox(), spec=spec)
    contract = asked[0]["inputContract"]
    assert (contract["kind"], contract["upstreamNodeId"], contract["chip"]) == ("single", "city", "[!! input_0 !!]")
    assert contract["layers"] == ["table_osm_buildings", "table_osm_roads"]


class TestALoadThatReadsItsInput:
    """A heatmap bins a table of its node's input, so its load runs the nodes
    above it, as a run on the server does."""

    def _binned(self, app, table: str, **above: str):
        document = json.dumps({"data": [{
            "type": "heatmap", "outputTableName": "bins", "joinDataRef": table, "near": {"distance": 100},
            "grid": {"rows": 4, "columns": 4}}]})
        sandbox, spec = _Sandbox(), _below("", **above)
        _events, outcome, _asked = _rounds(
            app, spec["dataflow"]["nodes"][-1], replies=[document], exec_fn=sandbox, spec=spec)
        assert outcome["candidate"] == document, outcome["attempts"]
        return outcome, sandbox

    def test_it_is_handed_what_the_load_above_it_gave(self, app, tmp_curio):
        outcome, sandbox = self._binned(app, "table_osm_roads", city=_doc(LOADS))
        assert outcome["verdict"] == "pass", outcome
        assert [load["file_path"] for load in sandbox.loads()] == ["", "art-1"]

    def test_one_that_reads_what_a_gpu_pass_wrote_is_not_made(self, app, tmp_curio):
        """Only a browser writes that table. Loaded here, on the pass's input
        in its place, the right document failed in every try: "a table ... the
        node's input does not carry"."""
        outcome, sandbox = self._binned(app, "table_road_sky", city=_doc(LOADS), sky=SKY)
        assert (outcome["verdict"], sandbox.calls) == ("not-executable", []), outcome
        assert outcome["evidence"]["documentValidated"] and "dataLoaded" not in outcome["evidence"]


#: A step of what a GPU pass writes, one that reads it wrong, what a run of
#: that one says, and why neither runs here.
OF_THE_PASS = 'return curio_layer(input_0, "table_road_sky")'
NO_KEY = 'return input_0["table_road_sky"]'
LIST_INDEX = "Traceback (most recent call last):\nTypeError: list indices must be integers or slices, not str"
NOT_RUN = "only a browser makes what it reads, so its code was not run; Run the dataflow to see it"


class TestCodeBelowAGpuPass:
    """It was run on what the pass reads, in the place of what it writes."""

    def _step(self, content: str = "") -> tuple[dict, dict]:
        spec = _below(content, city=_doc(LOADS), sky=SKY)
        step = spec["dataflow"]["nodes"][-1]
        step.update(type=CA, goal="Shares: mean the sky")
        return spec, step

    def test_it_runs_nowhere_and_has_no_verdict(self, app, tmp_curio):
        (spec, step), sandbox = self._step(), _Sandbox()
        _events, outcome, asked = _rounds(app, step, replies=[OF_THE_PASS], exec_fn=sandbox, spec=spec)
        assert (outcome["verdict"], outcome["rounds"], outcome["candidate"]) == ("not-executable", 1, OF_THE_PASS), outcome
        assert outcome["evidence"]["detail"] == NOT_RUN and sandbox.calls == [], outcome["evidence"]
        # Its builder is told whose work it reads.
        assert asked[0]["inputContract"]["upstreamNodeId"] == "sky"

    def test_its_own_code_that_a_run_failed_on_is_corrected_by_that_failure(self, app, tmp_curio):
        spec, step = self._step(NO_KEY)
        _events, outcome, asked = _rounds(
            app, step, replies=[OF_THE_PASS], exec_fn=_Sandbox(), spec=spec, start_from_current=True,
            recorded_failure={"stderr": LIST_INDEX, "origin": "play"})
        assert [(a["verdict"], a["kind"]) for a in outcome["attempts"]] == [
            ("fail", "execution-error"), ("not-executable", "not-executable")], outcome["attempts"]
        assert LIST_INDEX in asked[0]["validationError"] and asked[0]["previousAttempt"] == NO_KEY, asked[0]
        assert outcome["candidate"] == OF_THE_PASS
        # Its card of attempts never says the sandbox cannot run Python.
        assert contracts.STOPPED_BY_PHRASES[outcome["stoppedBy"]] == "only a browser makes what it reads"

    def test_its_own_code_that_nothing_failed_on_stays(self, app, tmp_curio):
        (spec, step), sandbox = self._step(OF_THE_PASS), _Sandbox()
        _events, outcome, asked = _rounds(
            app, step, replies=[], exec_fn=sandbox, spec=spec, start_from_current=True)
        assert (outcome["verdict"], asked, sandbox.calls) == ("not-executable", [], []), outcome


class _Flow:
    """A plan of a load, a step that counts what it loaded and a map that
    draws its own, as a person's three ways to fill it reach it."""

    PLAN = {"goal": "count the streets", "nodes": [
        {"ref": "city", "nodeType": AUTK, "title": "City", "intent": f"load the streets of {EXTRACT}"},
        {"ref": "count", "nodeType": CA, "title": "Count", "intent": "count the streets"},
        {"ref": "map", "nodeType": AUTK, "title": "Map", "intent": f"draw the streets of {EXTRACT}"},
    ], "edges": [{"from": "city", "to": "count"}]}

    def __init__(self, client, user, token, monkeypatch, *, documents: dict, plan: dict | None = None, sandbox=None,
                 templates: list | None = None):
        """*documents*: what the builder writes for a node, by its title, a
        list for its tries in turn, the last of which it writes again. *plan*,
        *sandbox* and *templates* stand in for this module's own."""
        self.client, self.token, self.key = client, token, _user_dir_key(user)
        routes_proposals.TestNodeCreate()._write_builtin_package(self.key, templates=templates or TEMPLATES)
        body = {"name": "p", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
        self.pid = client.post("/api/projects", json=body, headers=_auth(token)).get_json()["id"]
        for coord in (DFB, NB):
            client.post(f"/api/agents/projects/{self.pid}/install", json={"coord": coord}, headers=_auth(token))
        self.att = client.post(
            f"/api/agents/projects/{self.pid}/attachments",
            json={"coord": DFB, "target": {"kind": "canvas"}}, headers=_auth(token),
        ).get_json()["attachmentId"]
        plan = "Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan or self.PLAN}) + "\n```"
        tries = {title: [text] if isinstance(text, str) else list(text) for title, text in documents.items()}
        #: What the builder was asked for each document, in turn.
        self.asked: list[str] = []

        def _fake_run(config, messages, **kwargs):
            if messages and messages[0].get("content") == titles.title_prompt():
                return "Title"
            if after_the_plan(messages):
                return PLAN_LANDED
            frame = messages[-1].get("content") or ""
            if "[delegated task" not in frame:
                return plan
            self.asked.append(frame)
            left = next((left for title, left in tries.items() if f'"intent": "{title}: ' in frame), ["return input_0"])
            return left.pop(0) if len(left) > 1 else left[0]

        monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
        self.sandbox = sandbox or _Sandbox()
        monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", self.sandbox)
        r = client.post(f"/api/agents/projects/{self.pid}/attachments/{self.att}/run",
                        json={"message": "plan it"}, headers=_auth(token))
        graph = routes_proposals._landed_plan(r.get_json())["canvas"]
        self.ids = {node["title"]: node["id"] for node in graph["nodes"]}

    def _post(self, attachment: str, path: str, body: dict):
        r = self.client.post(f"/api/agents/projects/{self.pid}/attachments/{attachment}/{path}", json=body,
                             headers=_auth(self.token))
        assert r.status_code == 200, r.get_data(as_text=True)
        return r

    def spec(self) -> dict:
        return projects_storage.read_spec(self.key, self.pid)

    def held(self, title: str) -> str:
        return next(n.get("content") or "" for n in self.spec()["dataflow"]["nodes"] if n["id"] == self.ids[title])

    def fill(self, path: str, title: str = "City") -> dict:
        """The node *title*, the load, filled by *path*: its verdict, and what
        was said of it."""
        node_id = self.ids[title]
        if path == "solve":
            return self._post(self.att, "solve", {"nodeIds": [node_id]}).get_json()["results"][node_id]
        if path == "build":
            return _sse_events(self._post(self.att, "validate-node", {"ref": title.lower()}))[-1][1]
        builder = spec_reads._node_attachment_declaring(self.spec(), "node.content.generate", node_id)
        return _sse_events(self._post(builder["attachmentId"], "solve-node", {"nodeId": node_id}))[-1][1]

    def said(self, words: str, attachment: str | None = None) -> list[str]:
        """The turns of the plan's chat, or of *attachment*'s, that hold *words*."""
        r = self.client.get(f"/api/agents/projects/{self.pid}/attachments/{attachment or self.att}/session",
                            headers=_auth(self.token))
        return [turn["text"] for turn in r.get_json()["turns"] if words in (turn.get("text") or "")]


@pytest.mark.parametrize("path", ["solve", "build", "node"])
class TestEveryWayToFillANodeLoadsItsData:
    def test_a_load_that_never_works_writes_nothing(self, client, user_and_token, tmp_curio, monkeypatch, path):
        """A Solve, a row's Solve, which Build & validate runs for each row,
        and Solve this node. On main each called the node solved."""
        user, token = user_and_token
        flow = _Flow(client, user, token, monkeypatch, documents={"City": _doc(LOADS, area=NOWHERE)})
        filled = flow.fill(path)
        assert filled["verdict"] == "fail", filled
        assert any("No area boundary found" in (a.get("stderrTail") or "") for a in filled["attempts"]), filled
        assert flow.held("City") == ""

    def test_a_load_that_works_ran_and_is_written(self, client, user_and_token, tmp_curio, monkeypatch, path):
        user, token = user_and_token
        flow = _Flow(client, user, token, monkeypatch, documents={"City": _doc(LOADS)})
        filled = flow.fill(path)
        assert (filled["verdict"], filled["rounds"]) == ("pass", 1), filled
        assert json.loads(flow.held("City")) == LOADS
        assert len(flow.sandbox.loads()) == 1


def test_a_solve_runs_the_nodes_below_a_load_on_what_it_loaded_and_says_what_only_a_browser_runs(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """The step that counts is run on the tables the load gave, made once. On
    main its input never arrived. The map counts as solved, and the sentence
    that counts it says that only a browser runs it."""
    user, token = user_and_token
    flow = _Flow(client, user, token, monkeypatch,
                 documents={"City": _doc(LOADS), "Map": _doc(LOADS, ROADS)})
    results = flow._post(flow.att, "solve", {}).get_json()["results"]
    assert {title: results[node_id]["status"] for title, node_id in flow.ids.items()} == {
        "City": "solved", "Count": "solved", "Map": "solved"}, results
    (count,) = [payload for endpoint, payload in flow.sandbox.calls if endpoint == "/exec"]
    made = {payload["file_path"] or "nothing" for payload in flow.sandbox.loads()}
    assert made == {"nothing"} and count["dataType"] == "list" and count["file_path"].startswith("art-"), count
    assert len(flow.sandbox.loads()) == 2, "the load was made again for the node below it"
    drawn = results[flow.ids["Map"]]["verification"]
    assert drawn["status"] == "document-valid", drawn
    assert drawn["reason"] == "autk-grammar document validated, its data loaded, not executed: only a browser runs it"
    assert flow.said("Solved 3 of 3") == [
        "Solved 3 of 3 plan nodes. 1 of them holds a document only a browser runs: run the dataflow to see it."]


def _sky_flow(client, user_and_token, monkeypatch, path: str, *shares: str) -> _Flow:
    """A plan of a load, a GPU pass over it and a step of what the pass
    writes, for which the builder writes *shares* in turn, the first two
    filled by *path*."""
    user, token = user_and_token
    flow = _Flow(client, user, token, monkeypatch, documents={"City": _doc(LOADS), "Sky": SKY, "Shares": list(shares)},
                 plan={"goal": "the sky over the streets", "nodes": [
                     {"ref": "city", "nodeType": AUTK, "title": "City", "intent": f"load the streets of {EXTRACT}"},
                     {"ref": "sky", "nodeType": AUTK, "title": "Sky", "intent": "count the sky over each street"},
                     {"ref": "shares", "nodeType": CA, "title": "Shares", "intent": "mean the sky"},
                 ], "edges": [{"from": "city", "to": "sky"}, {"from": "sky", "to": "shares"}]})
    assert [flow.fill(path, title)["verdict"] for title in ("City", "Sky")] == ["pass", "not-executable"]
    return flow


def _said_in_its_own_chat(flow: _Flow) -> list[str]:
    builder = spec_reads._node_attachment_declaring(flow.spec(), "node.content.generate", flow.ids["Shares"])
    return flow.said("only a browser makes", builder["attachmentId"])


@pytest.mark.parametrize("path", ["solve", "build", "node"])
def test_a_step_below_a_gpu_pass_is_written_and_said_to_be_unrun(client, user_and_token, tmp_curio, monkeypatch, path):
    """In each way to fill it, with no check on its row, which says *Not
    checked*. A Solve counts it in the sentence that ends it."""
    flow = _sky_flow(client, user_and_token, monkeypatch, path, OF_THE_PASS)

    filled = flow.fill(path, "Shares")

    assert filled["verdict"] == "not-executable", filled
    assert flow.held("Shares") == OF_THE_PASS
    assert [endpoint for endpoint, _payload in flow.sandbox.calls if endpoint == "/exec"] == []
    plan = spec_reads._record_or_404(flow.spec(), flow.att)["builderSession"]
    assert "shares" not in (plan.get("nodeChecks") or {}) and "city" in plan["nodeChecks"], plan
    if path == "solve":
        assert filled["verification"] == {"status": "not-run", "reason": NOT_RUN}
        assert flow.said("Solved 1 of 1")[-1] == (
            "Solved 1 of 1 plan nodes. 1 of them reads what only a browser makes, so its code was not run: "
            "run the dataflow to see it.")
    else:
        [said] = _said_in_its_own_chat(flow)
        assert said.startswith("Wrote '") and said.endswith(f": {NOT_RUN}."), said

    # Its row's Run says the same, and no failure.
    assert _sse_events(flow._post(flow.att, "run-node", {"ref": "shares"}))[-1][1]["error"] == NOT_RUN
    [said] = flow.said("Did not run ")
    assert said.endswith(f": {NOT_RUN}.") and flow.said("FAILED") == [], said


def test_solve_this_node_corrects_it_by_the_run_that_failed_on_it(client, user_and_token, tmp_curio, monkeypatch):
    """A person's run of the dataflow is where its code runs: what it said is
    the next try's correction. With nothing failed, the code stays."""
    from utk_curio.backend.app.execution import runtime_journal

    flow = _sky_flow(client, user_and_token, monkeypatch, "node", NO_KEY, OF_THE_PASS)
    flow.fill("node", "Shares")
    assert flow.held("Shares") == NO_KEY
    runtime_journal.record_execution(
        flow.key, flow.pid, flow.ids["Shares"], code=NO_KEY, stdout="", stderr=LIST_INDEX, output={"path": ""},
        started_at="2027-01-02T04:00:00Z", duration_ms=12, ran_by=flow.key)

    filled = flow.fill("node", "Shares")

    assert [(a["verdict"], a["kind"]) for a in filled["attempts"]] == [
        ("fail", "execution-error"), ("not-executable", "not-executable")], filled
    assert "TypeError: list indices must be integers" in flow.asked[-1]
    assert flow.held("Shares") == OF_THE_PASS
    runtime_journal.record_execution(
        flow.key, flow.pid, flow.ids["Shares"], code=OF_THE_PASS, stdout="", stderr="",
        output={"path": "art-1", "dataType": "dataframe"}, started_at="2027-01-02T04:01:00Z", duration_ms=12,
        ran_by=flow.key)
    asked = len(flow.asked)
    assert flow.fill("node", "Shares")["verdict"] == "not-executable" and len(flow.asked) == asked
    assert _said_in_its_own_chat(flow)[-1] == f"Changed nothing in 'Shares': {NOT_RUN}."

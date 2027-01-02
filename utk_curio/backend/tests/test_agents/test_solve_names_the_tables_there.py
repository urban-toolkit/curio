"""An Autark map below a step that runs code draws a table that step returned.

A whole build was "solved" and drew nothing: its Python step returned a dict of
nine frames, ``polygons_4326`` among them, and the map below it asked for
``poly_4326``. The document was valid, and no document says what a step's code
returns. Its stored output does, and the page's own code, run in Node, says what
a map can call each table: by its own name, by a number, in its workspace.

- ``tablesFed.cases.json`` holds what each output gives a map. Jest holds the
  page to it (``tests/utils/tablesFed.test.ts``), and this file the server, both
  in Node and for a map of a dataflow.
- A map or a plot that draws none of those tables is a failed try, and its
  builder is told the names there are, in a Solve, Build & validate and Solve
  this node.
- What is not known refuses nothing: a step that has not run, or that something
  changed since, an output that is gone, a page built before this, no Node.

The sandbox is a stand-in, which answers the outputs of the cases.
``test_frontend/test_solve_loads_autark_e2e.py`` has a real one run a step, and
``test_frontend/test_workflows.py`` asks for each map Curio ships. Names main
lacks are imported inside each test.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio import shipped
from utk_curio.backend.app.agents.domain import document_validation
from utk_curio.backend.app.execution import autk_spec_kind, runner
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests.test_agents import test_node_output_read as node_output_read
from utk_curio.backend.tests.test_agents.test_agent_changes import _person_writes
from utk_curio.backend.tests.test_agents.test_node_output_read import people, sandbox  # noqa: F401 - fixtures
from utk_curio.backend.tests.test_agents.test_solve_loads_autark_data import _Flow, _Sandbox
from utk_curio.backend.tests.test_agents.test_verified_rounds import KEY, PID, _Resolution, _rounds
from utk_curio.backend.tests.test_agents.test_written_documents_regression import AUTK, DFB, POOL, TABLE, TEMPLATES
from utk_curio.common import autk_data_compiler

REPO = Path(__file__).resolve().parents[4]
CA = "curio.builtin/python-computation"
SHARED = json.loads((REPO / "utk_curio" / "frontend" / "urban-workflows" / "src" / "utils" / "tablesFed.cases.json")
                    .read_text(encoding="utf-8"))
CASES = pytest.mark.parametrize("case", SHARED["cases"], ids=[case["name"] for case in SHARED["cases"]])

#: The step of that build, the nine frames it returned, and what its map asked for.
ZIPS = "docs/examples/data/nyc_zip.geojson"
STEP = f"""import geopandas as gpd

areas = gpd.read_file("{ZIPS}")
made = {{}}
for system in (4326, 3857, 2272):
    drawn = areas.to_crs(system)
    made[f"polygons_{{system}}"] = drawn
    made[f"centroids_{{system}}"] = drawn.set_geometry(drawn.centroid)
    made[f"boundaries_{{system}}"] = drawn.set_geometry(drawn.boundary)
return made
"""
THERE = [f"{part}_{system}" for system in (4326, 3857, 2272) for part in ("polygons", "centroids", "boundaries")]
ASKED = [f"{part}_{system}" for system in (4326, 3857, 2272) for part in ("poly", "centroid", "boundary")]
FRAME = SHARED["outputs"]["zips"]


def _map(*tables: str, **named) -> str:
    return json.dumps({"map": {"layerRefs": [{"dataRef": table} for table in tables], **named}})


def _dict_of(names) -> dict:
    """What the sandbox answers for a dict of a frame by each of *names*."""
    return {"dataType": "dict", "data": {name: FRAME for name in names}}


def _flow_of(feeds: list, document: str = "") -> tuple[dict, dict]:
    """A dataflow whose node ``map`` holds *document* below *feeds* (``Feed`` in
    ``utils/tablesFed.ts``), a node for each, and the stored output of each step
    that runs code, by its node's id."""
    nodes, edges, made = [], [], {}

    def node(kind: str, content: str = "", node_id: str | None = None) -> str:
        nodes.append({"id": node_id or f"n{len(nodes)}", "type": kind, "goal": "", "content": content})
        return nodes[-1]["id"]

    def wired(each: list, target: str) -> None:
        for circle, feed in enumerate(each):
            source = of(feed)
            edges.append({"id": f"{source}-{target}", "source": source, "target": target, "sourceHandle": "out",
                          "targetHandle": f"in_{circle}" if circle else "in"})

    def of(feed: dict) -> str:
        if "path" in feed:
            step = node(CA, f"return {feed['path']!r}")
            made[step] = {"path": feed["path"], "dataType": feed["dataType"]}
            return step
        if "tables" in feed:
            return node(AUTK, json.dumps({"data": [
                {"type": "geojson", "outputTableName": table["name"], "geojsonFileUrl": ZIPS,
                 **({"workspace": table["workspace"]} if table.get("workspace") else {})} for table in feed["tables"]]}))
        above = node(POOL if "pool" in feed else TABLE)
        wired(feed["pool"] if "pool" in feed else feed["view"], above)
        return above

    wired(feeds, node(AUTK, document, "map"))
    return {"dataflow": {"nodes": nodes, "edges": edges, "name": "wf", "task": "draw the areas"}}, made


def _rounds_of(spec: dict, *, user_key: str = KEY, project_id: str = PID, made: dict | None = None, **extra):
    """The rounds a Solve makes on the map of *spec*, before any, with the
    outputs *made* of the steps it ran."""
    from utk_curio.backend.app.agents.application.solve.verified_loop import VerifiedRounds

    return VerifiedRounds(
        user_key, project_id, spec=spec, node=next(n for n in spec["dataflow"]["nodes"] if n["id"] == "map"),
        resolution=_Resolution(), config=None, parent_execution_id="exec-1", parent_coord=DFB, attachment_id="att-1",
        exec_fn=_Sandbox(), grounding_loop_ctx={"granted": [], "manifest": None},
        prior_outputs_fn=lambda: made, **extra)


def _arriving(app, spec: dict, **how):
    """What Solve finds arrives at the map of *spec*."""
    from utk_curio.backend.app.agents.application.solve import fed_tables

    with app.test_request_context():
        return fed_tables.arriving(_rounds_of(spec, **how))


@pytest.fixture()
def stored(monkeypatch) -> list:
    """The sandbox answers the outputs of the cases, and notes how many rows of
    each table each read asks for."""
    asked = []

    def first_rows(artifact, *, max_rows, **_how):
        asked.append(max_rows)
        return SHARED["outputs"].get(artifact)

    monkeypatch.setattr(runner, "load_artifact_preview", first_rows)
    return asked


def _table(key: str) -> tuple:
    """A case's ``east/roads`` as the server holds a table."""
    workspace, _slash, name = key.rpartition("/")
    return workspace or None, name


class TestTheNamesThePageFinds:
    @CASES
    def test_the_server_is_answered_them(self, case):
        found = autk_data_compiler.tables_fed(case["feeds"], SHARED["outputs"])

        assert [[(table["workspace"], name) for name in table["names"]] for table in found["tables"]] == [
            [_table(key) for key in names] for names in case["tables"]]
        assert found["kinds"] == case["kinds"]

    @CASES
    def test_solve_finds_them_for_a_map_below_those_steps(self, app, tmp_curio, stored, case):
        spec, made = _flow_of(case["feeds"])

        arriving = _arriving(app, spec, made=made)

        assert arriving.names == {_table(key) for names in case["tables"] for key in names}
        assert arriving.tables == [_table(names[0]) for names in case["tables"]]
        assert arriving.kinds == tuple(case["kinds"])
        # An Autark load known by its document may have left a table out.
        assert arriving.numbered is ('"tables"' not in json.dumps(case["feeds"]))
        # A Data Pool gives a table with no rows no tab: one row of each.
        assert set(stored) == {1}


PLAN = {"goal": "compare three coordinate systems", "nodes": [
    {"ref": "areas", "nodeType": CA, "title": "Areas",
     "intent": f"read the ZIP areas of {ZIPS} and return them in three coordinate systems"},
    {"ref": "map", "nodeType": AUTK, "title": "Map", "intent": "draw the areas in each coordinate system"},
], "edges": [{"from": "areas", "to": "map"}]}


def _with_the_shipped_inputs() -> list[dict]:
    """The templates of these tests, where a map and a step take what those
    Curio ships do, a dict among it."""
    manifest = json.loads((shipped.path("packages") / "curio.builtin@1" / "manifest.json").read_text(encoding="utf-8"))
    takes = {template["id"]: template["inputPorts"] for template in manifest["templates"]
             if template["id"] in ("autk-grammar", "python-computation")}
    return [{**template, "inputPorts": takes.get(template["id"], template["inputPorts"])} for template in TEMPLATES]


def _build(client, user_and_token, monkeypatch, *documents: str, plan: dict = PLAN) -> _Flow:
    """The plan of that build, whose builder writes its step, then *documents*
    for its map, a try each. The step returns its nine frames."""
    user, token = user_and_token
    ran, returned = _Sandbox(), _dict_of(THERE)

    def run(endpoint, payload):
        answer = ran(endpoint, payload)
        return {**answer, "output": {**answer["output"], "dataType": returned["dataType"]}}

    monkeypatch.setattr(runner, "load_artifact_preview", lambda _artifact, **_how: returned)
    return _Flow(client, user, token, monkeypatch, plan=plan, sandbox=run, templates=_with_the_shipped_inputs(),
                 documents={"Areas": STEP, "Map": list(documents)})


WAYS = pytest.mark.parametrize("way", ["solve", "build", "node"])


def _map_filled(flow: _Flow, way: str) -> dict:
    """The map filled by *way*, a Solve, Build & validate's check of a row or
    Solve this node, once the step above it was."""
    if way == "solve":
        return flow._post(flow.att, "solve", {}).get_json()["results"][flow.ids["Map"]]
    step = flow.fill(way, "Areas")
    assert step["verdict"] == "pass", step
    return flow.fill(way, "Map")


class TestAMapBelowAStep:
    @WAYS
    def test_its_builder_is_told_their_names_before_its_first_try(
        self, client, user_and_token, tmp_curio, monkeypatch, way,
    ):
        """That build's guessed ``poly_4326``: nothing it was handed named one."""
        flow = _build(client, user_and_token, monkeypatch, _map(*THERE))

        _map_filled(flow, way)

        [asked] = [frame for frame in flow.asked if '"intent": "Map: ' in frame]
        assert f'"tables": "in the default workspace: {", ".join(THERE)}"' in asked, asked

    @WAYS
    def test_one_that_draws_none_of_its_tables_is_told_their_names(
        self, client, user_and_token, tmp_curio, monkeypatch, way,
    ):
        wrong, right = _map(*ASKED), _map(*THERE)
        flow = _build(client, user_and_token, monkeypatch, wrong, right)

        filled = _map_filled(flow, way)

        first, second = filled["attempts"]
        assert (first["verdict"], first["kind"], second["verdict"]) == ("fail", "document-invalid", "not-executable"), filled
        _asked_first, asked_again = [frame for frame in flow.asked if '"intent": "Map: ' in frame]
        for words in (f"that are there (in the default workspace: {', '.join(THERE)})",
                      f"It draws in the default workspace: {', '.join(ASKED)}"):
            assert words in asked_again, asked_again
        assert json.loads(flow.held("Map")) == json.loads(right)

    @WAYS
    def test_one_that_draws_them_is_taken_at_its_first_try(self, client, user_and_token, tmp_curio, monkeypatch, way):
        flow = _build(client, user_and_token, monkeypatch, _map(*THERE))

        filled = _map_filled(flow, way)

        assert [attempt["verdict"] for attempt in filled["attempts"]] == ["not-executable"], filled
        assert json.loads(flow.held("Map")) == json.loads(_map(*THERE))
        if way != "solve":
            assert filled["evidence"]["tablesKnown"] is True, filled["evidence"]


def test_a_step_below_it_is_told_each_table_by_its_key(client, user_and_token, tmp_curio, monkeypatch):
    """Its code reads ``input_0["polygons_4326"]``, which the builder guessed."""
    count = {"ref": "count", "nodeType": CA, "title": "Count", "intent": "count the areas"}
    flow = _build(client, user_and_token, monkeypatch,
                  plan={**PLAN, "nodes": [PLAN["nodes"][0], count], "edges": [{"from": "areas", "to": "count"}]})

    flow._post(flow.att, "solve", {})

    [asked] = [frame for frame in flow.asked if '"intent": "Count: ' in frame]
    told = [name for name in THERE if f'"key": "{name}"' in asked]
    assert told == THERE[:-1] and '"partsElided": 1' in asked, asked
    assert '"name": "60601"' in asked, "no first row of them is told"
    assert '"tables": ' not in asked, "code reads them by their keys"


def _checked(app, feeds: list, document: str, *, made: dict | None = None, above: str | None = None) -> dict:
    """What Solve's rounds on a map below *feeds* come to, when its builder
    writes *document* each time. *made*, when given, is what there is of the
    steps' outputs in place of all, and *above* the document of an Autark node
    between the first of them and the map."""
    spec, outputs = _flow_of(feeds)
    flow = spec["dataflow"]
    if above is not None:
        first = next(edge for edge in flow["edges"] if edge["target"] == "map")
        flow["nodes"].append({"id": "above", "type": AUTK, "goal": "", "content": above})
        flow["edges"].append({**first, "id": "above-map", "source": "above"})
        first.update(target="above", targetHandle="in")
    node = next(n for n in flow["nodes"] if n["id"] == "map")
    _events, outcome, _asked = _rounds(
        app, node, replies=[document] * 3, exec_fn=_Sandbox(), spec=spec,
        prior_outputs_fn=lambda: outputs if made is None else made)
    return outcome


def _refused(outcome: dict) -> bool:
    """Whether the first try was refused for drawing none of the tables there
    are. A document let through was taken at its first try."""
    first = outcome["attempts"][0]
    if first["verdict"] == "not-executable":
        assert (outcome["verdict"], outcome["rounds"]) == ("not-executable", 1), outcome["attempts"]
        return False
    assert first["kind"] == "document-invalid" and "draw none of the tables that are there" in json.dumps(first), first
    return True


NINE = [{"path": "systems", "dataType": "dict"}]
ONE = [{"path": "zips", "dataType": "geodataframe"}]
EASTERN = [{"path": "eastern", "dataType": "dict"}]
BESIDE_A_LOAD = [{"tables": [{"name": "table_osm_roads"}]}, {"path": "buildings", "dataType": "dict"}]


class TestWhatAMapMayCallThem:
    @pytest.mark.parametrize("feeds, document", [
        # One of its layers is there: the page draws it.
        (NINE, _map("poly_4326", "centroids_4326")),
        # The page gives the first table of a dict a number too.
        (NINE, _map("input_0")),
        (NINE, _map("[!! input_0:polygons_4326 !!]")),
        # An input of one table is read by its number, whatever its chip names.
        (ONE, _map("[!! input_0:zips !!]")),
        (EASTERN, _map("roads", workspace="east")),
        # A plot is held to them as a map is.
        (ONE, json.dumps({"plot": {"mark": "table", "dataRef": "input_0", "axis": ["zip"]}})),
        # Map tiles draw the input they name.
        (ONE, _map("poly_4326", basemap={"source": {"urlTemplate": "input_0", "attribution": "Cook County"}})),
        # Beside a load its document alone says, a number may be another's.
        (BESIDE_A_LOAD, _map("input_2")),
    ], ids=["some", "a-number", "a-layer-chip", "a-chip-of-one-table", "a-workspace", "a-plot", "map-tiles", "beside-a-load"])
    def test_a_map_the_page_draws_is_taken(self, app, tmp_curio, stored, feeds, document):
        outcome = _checked(app, feeds, document)

        assert not _refused(outcome)
        assert outcome["evidence"]["tablesKnown"] is True, outcome["evidence"]

    @pytest.mark.parametrize("feeds, document", [
        (NINE, _map("poly_4326")),
        (NINE, _map("input_3")),
        (NINE, _map("[!! input_0:poly_4326 !!]")),
        (ONE, _map("input_1")),
        (EASTERN, _map("roads")),
        (ONE, json.dumps({"plot": {"mark": "table", "dataRef": "zips", "axis": ["zip"]}})),
        (BESIDE_A_LOAD, _map("table_osm_parks")),
    ], ids=["a-name", "a-number", "a-layer-chip", "a-number-past-the-last", "another-workspace", "a-plot", "beside-a-load"])
    def test_a_map_the_page_finds_no_table_of_is_not(self, app, tmp_curio, stored, feeds, document):
        assert _refused(_checked(app, feeds, document))

    def test_the_pages_code_is_asked_once_for_every_try(self, app, tmp_curio, stored, monkeypatch):
        asked, tables_fed = [], autk_data_compiler.tables_fed
        monkeypatch.setattr(autk_data_compiler, "tables_fed", lambda *fed: asked.append(fed) or tables_fed(*fed))

        outcome = _checked(app, NINE, _map("[!! input_0:poly_4326 !!]"))

        assert _refused(outcome) and outcome["rounds"] > 1, outcome["attempts"]
        assert len(asked) == 1

    def test_a_step_of_many_tables_is_told_by_the_first_and_how_many_more(self, app, tmp_curio, monkeypatch):
        """The refusal is kept to a length, and says what to do whole."""
        names = [f"blocks_of_ward_{ward}" for ward in range(1, 51)]
        monkeypatch.setattr(runner, "load_artifact_preview", lambda _artifact, **_how: _dict_of(names))
        spec, made = _flow_of(NINE)
        said = document_validation.validate(
            AUTK, _map(*(f"ward_{ward}" for ward in range(1, 51))), arriving=_arriving(app, spec, made=made))["detail"]

        assert "in the default workspace: blocks_of_ward_1, blocks_of_ward_2," in said, said
        told, asked = said.count("blocks_of_ward_"), said.count(" ward_")
        assert f"and {50 - told} more)" in said and said.endswith(f"and {50 - asked} more"), said
        assert 'give each map or plot the "workspace" its tables are in' in said, said


def _compute(table: str) -> str:
    return json.dumps({"compute": [{
        "dataRef": table, "attributes": {"trees": "trees"}, "outputColumnName": "twice",
        "wgslFunction": "return trees * 2.0;"}]})


def _a_page_that(says: str):
    """A bundle that runs *says*, in the place of the page's code."""
    def put(monkeypatch, folder: Path) -> None:
        bundle = folder / "autk-data-compile.cjs"
        bundle.write_text(says, encoding="utf-8")
        monkeypatch.setattr(autk_data_compiler, "compiler_path", lambda root=None: bundle)

    return put


#: What keeps the page's names from the server, by what it is.
OUT_OF_REACH = {
    "an output that is gone": lambda monkeypatch, _folder: monkeypatch.setattr(
        runner, "load_artifact_preview", lambda _artifact, **_how: None),
    "no Node": lambda monkeypatch, _folder: monkeypatch.setattr(
        autk_data_compiler, "shutil", SimpleNamespace(which=lambda _name: None)),
    "no built page": lambda monkeypatch, folder: monkeypatch.setattr(
        autk_data_compiler, "compiler_path", lambda root=None: folder / "none.cjs"),
    "a page built before this": _a_page_that("process.stdout.write('const db = new AutkDb();')"),
    "an output its code cannot read": _a_page_that("throw new TypeError('data is undefined')"),
}


class TestWhatIsNotKnownRefusesNothing:
    """Each map asks for a table nobody has, and would be refused if it were known."""

    @pytest.mark.parametrize("gone", list(OUT_OF_REACH))
    def test_what_the_server_cannot_reach(self, app, tmp_curio, stored, monkeypatch, tmp_path, gone):
        assert _refused(_checked(app, NINE, _map("poly_4326")))
        OUT_OF_REACH[gone](monkeypatch, tmp_path)

        outcome = _checked(app, NINE, _map("poly_4326"))

        assert not _refused(outcome) and "tablesKnown" not in outcome["evidence"], outcome["evidence"]

    @pytest.mark.parametrize("feeds, made", [
        (NINE, {}),
        ([*NINE, *ONE], {"n1": {"path": "systems", "dataType": "dict"}}),
        ([{"pool": [*NINE, *ONE]}], {"n2": {"path": "systems", "dataType": "dict"}}),
    ], ids=["the-step", "one-of-two", "one-below-a-data-pool"])
    def test_a_step_that_has_not_run(self, app, tmp_curio, stored, feeds, made):
        spec, outputs = _flow_of(feeds)
        assert set(made) < set(outputs), "the case names a step the dataflow has not"

        outcome = _checked(app, feeds, _map("poly_4326"), made=made)

        assert not _refused(outcome) and "tablesKnown" not in outcome["evidence"], outcome["evidence"]

    def test_a_map_editor_whose_edits_have_not_run(self, app, tmp_curio, stored):
        """What a person draws in it is a table too, which no document says."""
        spec, _made = _flow_of([{"tables": [{"name": "table_osm_roads"}]}], _map("area"))
        [load, *_rest] = [node for node in spec["dataflow"]["nodes"] if node["id"] != "map"]
        spec["dataflow"]["nodes"].append({"id": "editor", "type": "curio.builtin/edit-features", "goal": "", "content": ""})
        spec["dataflow"]["edges"] = [
            {"id": f"{source}-{target}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in"}
            for source, target in ((load["id"], "editor"), ("editor", "map"))]

        assert _arriving(app, spec, made={}) is None

    def test_an_autark_step_that_computes_on_what_the_step_made(self, app, tmp_curio, stored):
        """Only a browser writes its tables."""
        outcome = _checked(app, NINE, _map("poly_4326"), above=_compute("polygons_4326"))

        assert not _refused(outcome) and "tablesKnown" not in outcome["evidence"], outcome["evidence"]

    def test_a_map_between_them_hands_the_tables_on(self, app, tmp_curio, stored):
        """A guard: what a map that computes nothing is fed, the next map is."""
        assert _refused(_checked(app, NINE, _map("poly_4326"), above=_map("polygons_4326")))
        assert not _refused(_checked(app, NINE, _map("centroids_4326"), above=_map("polygons_4326")))

    def test_a_step_changed_since_it_ran(self, client, user_and_token, tmp_curio, monkeypatch):
        """Its output is of the code it no longer holds."""
        user, _token = user_and_token
        flow = _build(client, user_and_token, monkeypatch, _map(*ASKED))
        step = flow.fill("node", "Areas")
        assert step["verdict"] == "pass", step

        def another_column(dataflow):
            step = next(node for node in dataflow["nodes"] if node["id"] == flow.ids["Areas"])
            step["content"] = step["content"].replace("return made", "made['names'] = areas\nreturn made")

        _person_writes(user, flow.pid, another_column)
        filled = flow.fill("node", "Map")

        assert [attempt["verdict"] for attempt in filled["attempts"]] == ["not-executable"], filled
        assert "tablesKnown" not in filled["evidence"], filled["evidence"]


def _with_a_map(client, people) -> str:  # noqa: F811
    """alice's dataflow of a step ``a`` and a map of it, with bob invited."""
    from utk_curio.backend.app.projects import access

    project_id = node_output_read._dataflow(
        client, people.tokens["alice"], "Street trees",
        [{"id": "a", "type": CA, "content": node_output_read._content("a")}, {"id": "map", "type": AUTK, "content": ""}],
        [{"id": "a-map", "source": "a", "target": "map", "targetHandle": "in"}])
    access.add_editor(people.alice, project_id, "bob")
    return project_id


class TestAStepAPersonPlayed:
    """A play keeps its output under a session of its own, in the folder of the
    account that played: only the canvas's read of it finds it."""

    @pytest.fixture(autouse=True)
    def _no_read_past_it(self, monkeypatch):
        """Nothing is found by its name alone."""
        monkeypatch.setattr(runner, "load_artifact_preview", lambda _artifact, **_how: None)

    def _found(self, app, people, project_id, who: str | None):  # noqa: F811
        from utk_curio.backend.app.collaboration import dataflow_docs

        key = str(people.alice.id)
        return _arriving(app, dataflow_docs.read(key, project_id), user_key=key, project_id=project_id,
                         acting_user=getattr(people, who) if who else None)

    def test_its_result_says_its_tables_to_whoever_may_read_it(self, app, client, people, sandbox):  # noqa: F811
        from utk_curio.common.kept_sessions import is_kept_session

        project_id = _with_a_map(client, people)
        assert self._found(app, people, project_id, "alice") is None
        played = node_output_read._play(client, people.tokens["alice"], project_id, "a")

        for who in ("alice", "bob"):
            arriving = self._found(app, people, project_id, who)
            assert (arriving.names, arriving.numbered, arriving.kinds) == ({(None, "input_0")}, True, ("dataframe",)), who
        for read in sandbox["reads"]:
            assert (read["fileName"], read["maxRows"], read["account"]) == (played, 1, str(people.alice.id)), read
            assert is_kept_session(read["sessionId"]), read
        assert self._found(app, people, project_id, None) is None, "a Solve nobody asked for read it"

    def test_one_that_holds_more_than_is_read_says_nothing(self, app, client, people, sandbox):  # noqa: F811
        from utk_curio.backend.app.agents.application.solve import fed_tables

        project_id = _with_a_map(client, people)
        played = node_output_read._play(client, people.tokens["alice"], project_id, "a")
        sandbox["cells"][played] = "x" * fed_tables.MAX_BYTES

        assert self._found(app, people, project_id, "alice") is None

    def test_one_changed_since_says_nothing(self, app, client, people, sandbox):  # noqa: F811
        project_id = _with_a_map(client, people)
        node_output_read._play(client, people.tokens["alice"], project_id, "a")
        assert self._found(app, people, project_id, "alice") is not None

        def doubled(dataflow):
            next(node for node in dataflow["nodes"] if node["id"] == "a")["content"] = "return input_0 * 2"

        _person_writes(people.alice, project_id, doubled)

        assert self._found(app, people, project_id, "alice") is None


def _answered(monkeypatch, envelope: dict) -> list:
    """The sandbox's ``/get`` answers *envelope*, whole, and notes each ask."""
    import requests

    body, asked = json.dumps(envelope).encode("utf-8"), []

    class _Answer:
        ok = True

        def iter_content(self, chunk_size=1):
            yield from (body[at:at + chunk_size] for at in range(0, len(body), chunk_size))

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(requests, "get", lambda _url, params=None, **_how: asked.append(params) or _Answer())
    return asked


def _shape_of(size: int) -> dict:
    """A frame of one area whose shape takes about *size* bytes."""
    corner = [-87.6278945, 41.8818212]
    ring = [corner] * (size // len(json.dumps(corner)))
    return {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": {"zip": "60601"}}]}}


def test_frames_of_large_shapes_are_named_too(app, tmp_curio, monkeypatch):
    """The first rows of that build's nine frames hold more than a summary of an
    input reads, which was None of them."""
    from utk_curio.backend.app.agents.application.solve import fed_tables

    large = {"dataType": "dict", "data": {name: _shape_of(100_000) for name in THERE}}
    assert runner.ARTIFACT_PREVIEW_MAX_BYTES < len(json.dumps(large)) < fed_tables.MAX_BYTES
    asked = _answered(monkeypatch, large)
    spec, made = _flow_of(NINE)

    assert runner.load_artifact_preview("systems") is None
    assert _arriving(app, spec, made=made).tables == [(None, name) for name in THERE]
    assert asked[-1] == {"fileName": "systems", "maxRows": 1}

    _answered(monkeypatch, {"dataType": "dict", "data": {"areas": _shape_of(fed_tables.MAX_BYTES)}})
    assert _arriving(app, spec, made=made) is None


def test_a_name_that_holds_a_saved_key_is_told_without_it(app, user_and_token, tmp_curio, monkeypatch):
    """A refusal tells the names of the tables, and a step can make one of a
    key it was handed. The name still answers to a map that writes it."""
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    user, _token = user_and_token
    value = "not-a-real-key-areas-0042"
    default_store().put(storage_key_for(user), "areas-key", "areas.example", value, "query:key")
    monkeypatch.setattr(runner, "load_artifact_preview", lambda _artifact, **_how: _dict_of([f"areas_{value}"]))
    spec, made = _flow_of(NINE)

    arriving = _arriving(app, spec, user_key=_user_dir_key(user), made=made, acting_user=user)

    assert (None, f"areas_{value}") in arriving.names
    [(_workspace, told)] = arriving.tables
    assert told and value not in told, told
    said = document_validation.validate(AUTK, _map("areas"), arriving=arriving)
    assert said["status"] == document_validation.STATUS_INVALID and value not in said["detail"], said


def test_a_map_with_nothing_on_a_circle_that_may_stay_empty_hands_its_tables_on(app, tmp_curio, stored):
    """The layers it asks of that circle, a port of ``"[0,1]"``, are no mistake
    in its document, which says what the next map is fed."""
    from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals

    ports = [{"types": ["GEODATAFRAME"], "cardinality": taken} for taken in ("1", "[0,1]")]
    routes_proposals.TestNodeCreate()._write_builtin_package(KEY, templates=[
        {**template, "behavior": "autk-grammar", "inputPorts": ports} if template["id"] == "autk-grammar" else template
        for template in TEMPLATES])
    spec, made = _flow_of([{"tables": [{"name": "pieces"}]}])
    flow = spec["dataflow"]
    [load] = [node["id"] for node in flow["nodes"] if node["id"] != "map"]
    flow["nodes"].append({"id": "marks", "type": AUTK, "goal": "", "content": _map("pieces", "[!! input_1:*roads !!]")})
    flow["edges"] = [
        {"id": f"{source}-{target}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in"}
        for source, target in ((load, "marks"), ("marks", "map"))]

    arriving = _arriving(app, spec, made=made)

    assert arriving is not None and arriving.tables == [(None, "pieces")]


def test_tables_known_by_the_documents_are_not_asked_of_node(app, tmp_curio, stored, monkeypatch):
    """A guard: below loads alone, their documents say every table."""
    monkeypatch.setattr(autk_data_compiler, "tables_fed", lambda *_fed: pytest.fail("Node was asked"))
    spec, made = _flow_of([{"tables": [{"name": "table_osm_roads", "workspace": "east"}, {"name": "parks"}]}])

    arriving = _arriving(app, spec, made=made)

    assert arriving == autk_spec_kind.Arriving(
        [(None, "parks"), ("east", "table_osm_roads")], {(None, "parks"), ("east", "table_osm_roads")})
    assert stored == []

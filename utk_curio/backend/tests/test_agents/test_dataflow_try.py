"""``dataflow.try`` ("Try other values"): the Evaluator runs the nodes it names
on the server with widget values it picks laid over the dataflow's own, as the
person who asked, in a run of its own that keeps nothing.

alice owns the dataflow and bob is an editor she invited; bob asks. Load feeds
Grid, whose code reads its own Period widget as ``[!! period !!]``, and Grid
feeds After. bob's try of other values runs the nodes it names and those above
them that the values reach, as bob: his account, his saved keys and the
datasets his runs may read. A node the values do not reach hands on what
alice's canvas shows him. The answer gives how each step ended and the output
of each named node as an input is described, with up to 20 of its rows; then
the try's session and the folders its steps derived in are forgotten, and
nothing else is left: no run, no runtime record, no kept output, no Data
Catalog entry, the dataflow and its saved outputs as they were. A try runs at
most the validation's node limit, each node within its time limit, in a place
among bob's background Solves, and a step only a browser runs is named, not
run.

The sandbox is a fake behind ``sandbox_request``: it runs a node as an
artifact named after it, reads an output's first rows as a table, and records
the sessions it is asked to forget.
"""
from __future__ import annotations

import copy
import io
import json
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.own_autark_package import OWN_AUTARK, hold_own_package
from utk_curio.backend.tests.test_agents.test_node_output_read import _record_as_saved
from utk_curio.backend.tests.test_execution.test_run_tiles import (  # noqa: F401 - fixtures
    calls,
    service,
    source,
    sources,
)

CODE = "curio.builtin/python-computation"
#: An Autark node that computes over its input: a step only a browser runs.
AUTARK = "curio.builtin/autk-grammar"
COMPUTE = json.dumps({"compute": [{
    "dataRef": "input_0", "attributes": {"v": "properties.count"},
    "outputColumnName": "doubled", "wgslFunction": ["return v * 2.0;"],
}]})
#: An Autark document that loads the one layer of Back Bay its Layer widget names.
LOADS_A_LAYER = json.dumps({"data": [{
    "type": "osm", "pbfFileUrl": "docs/examples/data/back_bay.osm.pbf", "outputTableName": "table_osm",
    "autoLoadLayers": {"layers": ["[!! layer !!]"]},
}]})
#: A Vega-Lite chart: a step the server hands on, its output what it is given.
CHART = "curio.builtin/vis-vega"
BOB_TOKEN = "bob-token-for-tries"
#: Stand-ins for saved keys' values; none is a real key.
ALICES_KEY = "not-a-real-weather-key-of-alices"
BOBS_KEY = "not-a-real-weather-key-of-bobs"
TREES = b"tree,species\n1,elm\n2,oak\n"
SALARIES = b"name,salary\nalice,100\n"
_SECRET_NAME = re.compile(r"curio_secret\(\"([a-z0-9_-]+)\"\)")


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _period():
    return {
        "name": "period", "type": "choice", "label": "Period", "default": "Date",
        "options": {"choices": ["Date", "Month", "Year"], "display": "radio"},
    }


def _node(node_id, body="return input_0", **fields):
    # The marker names the node in the sandbox request, which carries no id.
    return {"id": node_id, "type": CODE, "content": f"# node {node_id}\n{body}", **fields}


def _edge(source, target):
    return {"id": f"{source}-{target}", "source": source, "target": target}


def _street_trees():
    """Load, then Grid, which reads its own Period, then After."""
    nodes = [
        _node("load", "return 'rows'"),
        _node("grid", "return input_0 + [!! period !!]", metadata={"widgets": [_period()]}),
        _node("after"),
    ]
    return nodes, [_edge("load", "grid"), _edge("grid", "after")]


class Reply:
    """A sandbox answer: its JSON, read whole or in parts as a stream."""

    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.ok = status_code < 400
        self.text = json.dumps(body)
        self.headers = {}

    def json(self):
        return self._body

    def iter_content(self, chunk_size=1):
        data = self.text.encode("utf-8")
        for start in range(0, len(data), chunk_size):
            yield data[start:start + chunk_size]

    def close(self):
        pass


class FakeSandbox:
    """Runs a node as an artifact named after it, or after its type when its
    code names none, as an Autark document's does not, in the session the backend
    names, and writes a frame where the run derives; a node in *slow* does
    not answer within its time limit, and a node whose code reads a key gets
    it as the sandbox does, from the keys the backend handed it. A read of an
    output's first rows gets a table, which holds the key the run that made
    it was handed, or a key its input held: a node hands on its input's rows
    (:attr:`handed` names the keys each output holds, a test's own outputs
    among them). Checks of an output are answered by the sandbox's own
    read (``sandbox/reads/checks.py``) on that table. Each run's body and
    time limit are in :attr:`runs`, each read in :attr:`reads`, each check's
    in :attr:`checked`, each session forgotten in :attr:`forgotten`.
    *during* is called as each node runs. A node in *fails* fails, printing
    the key it was handed. Anything else goes to the sandbox client as it
    is."""

    def __init__(self, real, folder):
        self.real = real
        self.folder = str(folder)
        self.lock = threading.Lock()
        self.runs = []
        self.reads = []
        self.checked = []
        self.forgotten = []
        self.folders = []
        self.handed = {}
        self.slow = set()
        self.fails = set()
        self.during = None
        #: The type of what each node makes, as the sandbox names it.
        self.kind = "dataframe"

    def body(self, node_id):
        return [body for node, body, _timeout in self.runs if node == node_id][-1]

    def ran(self):
        return [node for node, _body, _timeout in self.runs]

    def __call__(self, method, path, **kwargs):
        if path in ("/exec", "/execJs"):
            return self._run(json.loads(kwargs["data"]), kwargs["timeout"])
        if path == "/get":
            return self._read(kwargs)
        if path == "/output-match":
            return self._check(kwargs)
        if path == "/artifact-sessions/forget":
            ids = json.loads(kwargs["data"])["sessionIds"]
            with self.lock:
                self.forgotten.extend(ids)
            return Reply({"forgotten": len(ids)})
        return self.real(method, path, **kwargs)

    def _run(self, body, timeout):
        from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
        from utk_curio.sandbox.util.secrets import make_curio_secret

        _, named, rest = body["code"].partition("# node ")
        node_id = rest.split("\n", 1)[0] if named else body["nodeType"]
        with self.lock:
            self.runs.append((node_id, body, timeout))
            made = f"art-{node_id}-{len(self.runs)}"
        if self.during is not None:
            self.during(node_id)
        if body.get("media_dir"):
            folder = Path(body["media_dir"])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "frame.png").write_bytes(b"frame")
            with self.lock:
                self.folders.append(folder)
        if node_id in self.slow:
            raise SandboxTransportError({
                "error": "sandbox_timeout", "message": f"The sandbox did not respond within {timeout}s on /exec.",
            }, 504)
        handed = []
        for name in _SECRET_NAME.findall(body["code"]):
            try:
                handed.append(make_curio_secret(body.get("secrets"))(name))
            except RuntimeError as missing:
                return Reply({"stdout": [], "stderr": f"RuntimeError: {missing}",
                              "output": {"path": "", "dataType": "str"}})
        if node_id in self.fails:
            return Reply({"stdout": [], "stderr": f"ValueError: the service refused the key {' '.join(handed)}",
                          "output": {"path": "", "dataType": "str"}})
        with self.lock:
            # What the node made holds its input's rows, and any key in them.
            self.handed[made] = handed + self.handed.get(body.get("file_path") or "", [])
        return Reply({"stdout": [f"ran {node_id}"], "stderr": "", "output": {"path": made, "dataType": self.kind}})

    def _table(self, name):
        """The table the output *name* holds: two trees, and the key its
        run was handed in each row, when it was handed one."""
        with self.lock:
            handed = self.handed.get(name, [])
        data = {"tree": [1, 2], "species": ["elm", "oak"]}
        if handed:
            data["token"] = [handed[0], handed[0]]
        return data

    def _read(self, kwargs):
        """As many first rows as are asked for, and how many there are, of
        each table of a tuple."""
        params = dict(kwargs["params"])
        with self.lock:
            self.reads.append((params, kwargs.get("account")))
        made, most = self._table(params["fileName"]), params["maxRows"]
        if isinstance(made, tuple):
            return Reply({"dataType": "outputs", "data": [self._first_rows(table, most) for table in made]})
        return Reply(self._first_rows(made, most))

    @staticmethod
    def _first_rows(table, most):
        """The first *most* rows of *table*. One given as features is a geo table."""
        if "features" in table:
            rows = table["features"]
            return {"dataType": "geodataframe", "data": {**table, "features": rows[:most]}, "totalRows": len(rows)}
        return {"dataType": "dataframe", "data": {name: values[:most] for name, values in table.items()},
                "totalRows": max(map(len, table.values()))}

    def _check(self, kwargs):
        import pandas as pd

        from utk_curio.sandbox.reads import ReadRefused, checks

        params = dict(kwargs["params"])
        with self.lock:
            self.checked.append((params, kwargs["json"], kwargs.get("account")))
        table = self._table(params["fileName"])
        if "features" in table:
            table = [{**row["properties"], "geometry": row["geometry"]["type"]} for row in table["features"]]
        try:
            return Reply(checks.checked(pd.DataFrame(table), dict(kwargs["json"]), self.folder))
        except ReadRefused as refused:
            return Reply({"error": refused.code, "message": str(refused), "meta": refused.meta}, refused.status)


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """The app on a SQLite file: a try's steps run on threads of their own,
    which use the database beside the test's requests."""
    from utk_curio.backend.app import create_app
    from utk_curio.backend.extensions import db as _db
    from utk_curio.backend.tests._unit_fixtures import TestConfig

    class FileConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'tries.db'}"

    application = create_app(FileConfig)
    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()
        _db.engine.dispose()


@pytest.fixture()
def people(db, user_and_token):
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.users.models import User, UserSession

    alice, alice_token = user_and_token
    bob = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(bob)
    db.session.flush()
    db.session.add(UserSession(user_id=bob.id, token=BOB_TOKEN))
    db.session.commit()
    return SimpleNamespace(
        alice=alice, bob=bob, tokens={"alice": alice_token, "bob": BOB_TOKEN},
        alice_key=_user_dir_key(alice), bob_key=_user_dir_key(bob),
    )


@pytest.fixture()
def sandbox(monkeypatch, tmp_path):
    from utk_curio.backend.app.execution import sandbox_client

    folder = tmp_path / "check-reads"
    folder.mkdir()
    fake = FakeSandbox(sandbox_client.sandbox_request, folder)
    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", fake)
    monkeypatch.setattr("utk_curio.backend.app.execution.sandbox_client.sandbox_request", fake)
    monkeypatch.setattr("utk_curio.backend.app.runs.kept.sandbox_request", fake)
    monkeypatch.setattr("utk_curio.backend.app.projects.output_reads.sandbox_request", fake)
    return fake


class _Saved(dict):
    """The outputs a dataflow saved, by node, each labelled *kind*."""

    kind = "dataframe"


@pytest.fixture()
def shown(monkeypatch):
    """The outputs alice's dataflow saved, by node: what a canvas shows of a
    node no run kept a result for. None, unless a test names one."""
    from utk_curio.backend.app.projects import services, storage
    from utk_curio.backend.app.projects.schemas import OutputRef

    saved = _Saved()
    monkeypatch.setattr(services, "_saved_outputs", lambda ukey, project_id: (
        storage.read_spec(ukey, project_id),
        [OutputRef(node_id=node_id, filename=name, data_type=saved.kind) for node_id, name in saved.items()],
        [],
    ))
    return saved


def _dataflow(client, people, nodes, edges=()):
    """alice's dataflow of *nodes*, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    resp = client.post("/api/projects", data=json.dumps({
        "name": "Street trees",
        "spec": {"dataflow": {"name": "Street trees", "nodes": list(nodes), "edges": list(edges)}},
        "outputs": [],
    }), headers=_auth(people.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    project_id = resp.get_json()["id"]
    access.add_editor(people.alice, project_id, "bob")
    return project_id


def _try(people, project_id, params, *, asker=None, target=None, stopping=None):
    """The try *params* ask for on alice's dataflow, for *asker* (bob unless
    named), as the Evaluator's turn calls it."""
    from utk_curio.backend.app.agents.application import dataflow_tries

    loop_ctx = {"asker": asker or people.bob, "target": target, "attachment_id": "evaluator-1"}
    if stopping is not None:
        loop_ctx["stopping"] = stopping
    return dataflow_tries.run(people.alice_key, project_id, loop_ctx, params)


def _answer(result):
    status, text = result
    assert status == "ok", text
    return json.loads(text)


def _by_node(answer):
    return {entry["nodeId"]: entry for entry in answer["nodes"]}


def _message(message_id, /, **fields):
    """A message as ``agent_text.message`` renders it; its id is positional
    only, as there, so a message may fill a place called ``name``."""
    from utk_curio.backend.app.agents.domain import agent_text

    return agent_text.message(message_id, **fields)


def _import(client, token, name, body):
    resp = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(body), name)}, content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _list(client, people, project_id, dataset_id):
    """Put alice's dataset on her dataflow's list, which bob's runs read by."""
    listed = client.post(f"/api/dataflows/{project_id}/datasets/install", data=json.dumps({"datasetId": dataset_id}),
                         headers=_auth(people.tokens["alice"]))
    assert listed.status_code == 200, listed.get_data(as_text=True)


def _catalog(client, token, project_id):
    listed = client.get(f"/api/datasets/catalog?includeHub=false&dataflowId={project_id}", headers=_auth(token))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return sorted(item["id"] for item in listed.get_json()["items"])


# ---------------------------------------------------------------------------
# What a try runs
# ---------------------------------------------------------------------------

def test_a_try_runs_the_named_nodes_with_its_values_laid_over_the_dataflows(client, people, sandbox, shown):
    """bob's try of Month for Grid's Period runs Grid with Month written in
    its code and After on what Grid made, as bob. Load, which Month does not
    reach, hands on the output alice's canvas shows him and runs nothing. The
    answer gives each step's end in the order they ran, and After's output
    as an input is described: its columns, its row count and its first rows,
    read under the try's session."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    answer = _answer(_try(people, pid, {"nodeIds": ["after"], "values": {"grid": {"period": "Month"}}}))

    assert sandbox.ran() == ["grid", "after"]
    grid = sandbox.body("grid")["code"]
    assert '"Month"' in grid and '"Date"' not in grid, grid
    assert sandbox.body("grid")["file_path"] == "saved-load"
    assert sandbox.body("after")["file_path"] == "art-grid-1"
    assert {body["user_key"] for _node, body, _timeout in sandbox.runs} == {people.bob_key}
    assert answer["values"] == {"grid": {"period": "Month"}}
    assert [(entry["nodeId"], entry["status"]) for entry in answer["nodes"]] == [("grid", "ran"), ("after", "ran")]
    assert "output" not in answer["nodes"][0], "Grid was not named, so its output is not read"
    output = answer["nodes"][1]["output"]
    assert output["kind"] == "table" and output["rowCount"] == 2, output
    assert [column["name"] for column in output["columns"]] == ["tree", "species"]
    assert output["sampleRows"][0] == {"tree": 1, "species": "elm"}
    assert [(params["fileName"], params["sessionId"]) for params, _account in sandbox.reads] == [
        ("art-after-2", sandbox.body("after")["session_id"]),
    ]
    assert answer["kept"] == _message("dataflow-try.kept-nothing")


def test_each_step_of_a_try_is_started_by_the_person_who_asked_the_agent(client, people, sandbox, shown, monkeypatch):
    """bob's try of alice's dataflow: what its steps ask of a service every
    account shares counts as bob's, never as the owner's."""
    from utk_curio.backend.app.common.asker import Asker
    from utk_curio.backend.app.execution import node_exec

    made = []
    execute = node_exec._execute

    def noted(user, session_token, run, *, language):
        made.append(run.started_by)
        return execute(user, session_token, run, language=language)

    monkeypatch.setattr(node_exec, "_execute", noted)
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    _answer(_try(people, pid, {"nodeIds": ["after"], "values": {"grid": {"period": "Month"}}}))

    assert made == [Asker(f"account:{people.bob_key}", False)] * 2


def test_a_try_runs_the_nodes_it_names_whether_or_not_its_values_reach_them(client, people, sandbox, shown):
    """alice's canvas shows bob an output of each node. bob's try of Grid
    with no values runs Grid, on what the canvas shows of Load, and its
    answer reads what the try's run of Grid made, not what the canvas shows.
    His try of Chart, a view the server hands on, with no values runs nothing
    in the sandbox: Chart hands on what the canvas shows of Grid, and the
    answer reads that, as node.output.read reads Chart, and runs the try's
    checks on it, as node.check does. A try that names Load and After with
    Month for Grid, which does not reach Load, runs Load too, and Grid then
    runs on what it made."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes + [{"id": "chart", "type": CHART, "content": "{}"}],
                    edges + [_edge("grid", "chart")])
    shown.update({"load": "saved-load", "grid": "saved-grid", "after": "saved-after"})

    alone = _answer(_try(people, pid, {"nodeIds": ["grid"]}))

    assert sandbox.ran() == ["grid"]
    assert sandbox.body("grid")["file_path"] == "saved-load"
    assert [(entry["nodeId"], entry["status"]) for entry in alone["nodes"]] == [("grid", "ran")]
    assert alone["nodes"][0]["output"]["rowCount"] == 2, alone
    assert [(params["fileName"], params["sessionId"]) for params, _account in sandbox.reads] == [
        ("art-grid-1", sandbox.body("grid")["session_id"]),
    ]

    _record_as_saved(people.alice_key, pid, {"grid": "saved-grid"})
    viewed = _answer(_try(people, pid, {"nodeIds": ["chart"], "checks": {"chart": [{"check": "rows", "min": 1}]}}))

    assert sandbox.ran() == ["grid"], "Chart is handed on, and nothing it is handed runs"
    [chart] = viewed["nodes"]
    assert (chart["nodeId"], chart["status"]) == ("chart", "ran"), chart
    assert (chart.get("output") or {}).get("rowCount") == 2, chart
    assert [check.get("passed") for check in chart.get("checks") or []] == [True], chart
    # Both reads are made for alice's account, whose dataflow saved it.
    assert [(params["fileName"], account) for params, account in sandbox.reads[1:]] == [
        ("saved-grid", people.alice_key)]
    assert [(params["fileName"], account) for params, _body, account in sandbox.checked] == [
        ("saved-grid", people.alice_key)]

    beside = _answer(_try(people, pid, {"nodeIds": ["load", "after"], "values": {"grid": {"period": "Month"}}}))

    assert sandbox.ran()[1:] == ["load", "grid", "after"]
    assert sandbox.body("grid")["file_path"] == "art-load-2"
    entries = _by_node(beside)
    assert {node_id: entries[node_id]["status"] for node_id in ("load", "grid", "after")} == {
        "load": "ran", "grid": "ran", "after": "ran"}
    session = sandbox.body("load")["session_id"]
    assert [(params["fileName"], params["sessionId"]) for params, _account in sandbox.reads[2:]] == [
        ("art-load-2", session), ("art-after-4", session),
    ]


@pytest.mark.parametrize("node_type", [AUTARK, OWN_AUTARK], ids=["curios-own", "own-package"])
def test_a_trys_value_for_an_autark_loaders_widget_loads_again_with_it(client, people, sandbox, shown, node_type):
    """alice's loader, Curio's own node or one she saved into a package,
    loads the layer its Layer widget names and feeds After, and her canvas
    shows bob what it loaded with Roads. His try of Water loads again, and
    After runs on that, never on what the canvas shows."""
    hold_own_package(people.alice)
    layer = {"name": "layer", "type": "choice", "label": "Layer", "default": "roads",
             "options": {"choices": ["roads", "water"], "display": "radio"}}
    pid = _dataflow(client, people, [
        {"id": "own", "type": node_type, "content": LOADS_A_LAYER, "metadata": {"widgets": [layer]}},
        _node("after"),
    ], [_edge("own", "after")])
    shown["own"] = "saved-own"

    answer = _answer(_try(people, pid, {"nodeIds": ["after"], "values": {"own": {"layer": "water"}}}))

    assert sandbox.ran() == [node_type, "after"]
    assert 'const __expectedTables = ["table_osm_water"];' in sandbox.body(node_type)["code"]
    assert sandbox.body("after")["file_path"] == f"art-{node_type}-1"
    assert [(entry["nodeId"], entry["status"]) for entry in answer["nodes"]] == [("own", "ran"), ("after", "ran")]


def test_a_try_lays_its_values_over_the_dataflow_as_it_is_now(client, people, sandbox, monkeypatch):
    """The values a try starts from are the dataflow's as it is now, its open
    doc's over the file, as a run on the server reads them: Grid's Period,
    set to Year on the canvas and not yet in the file, runs as Year."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    now = storage.read_spec(people.alice_key, pid)
    grid = next(node for node in now["dataflow"]["nodes"] if node["id"] == "grid")
    grid["metadata"]["widgets"][0]["value"] = "Year"
    monkeypatch.setattr(dataflow_docs, "read", lambda user_key, project_id: copy.deepcopy(now))

    _answer(_try(people, pid, {"nodeIds": ["grid"]}))

    code = sandbox.body("grid")["code"]
    assert '"Year"' in code and '"Date"' not in code, code


def test_after_bobs_try_nothing_of_it_is_left(client, db, people, sandbox, monkeypatch):
    """With outputs saved by default, bob's try saves none: no run on the
    server is recorded, the runtime journal is as it was (``node.runtime.read``
    reads the same), no output is kept, alice's dataflow, its manifest and
    saved outputs are as they were, and neither Data Catalog gains an entry.
    The try's session is forgotten, and so is the folder each step derived
    in."""
    from utk_curio.backend import config
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.runs.models import DataflowRun, KeptStepOutput

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", True)
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    installs, journal = [], []
    monkeypatch.setattr(
        "utk_curio.backend.app.datasets.application.auto_install.auto_install_node_output",
        lambda **kw: installs.append(kw) or {"status": "skipped"},
    )
    monkeypatch.setattr(
        "utk_curio.backend.app.execution.runtime_journal.record_execution",
        lambda *a, **kw: journal.append(a),
    )

    def state():
        # The reads first, so the files are read after anything a read does.
        read = {
            "runtime": [tools.execute_read_tool(
                "node.runtime.read", user_key=people.alice_key, project_id=pid,
                target={"kind": "node", "targetId": node_id}, params={}, reader=people.bob,
            ) for node_id in ("load", "grid", "after")],
            "catalogs": {who: _catalog(client, people.tokens[who], pid) for who in ("alice", "bob")},
        }
        return {
            **read,
            "spec": json.dumps(storage.read_spec(people.alice_key, pid), sort_keys=True),
            "manifest": json.dumps(storage.read_manifest(people.alice_key, pid), sort_keys=True),
            "revision": storage.spec_revision(people.alice_key, pid),
        }

    before = state()
    _answer(_try(people, pid, {"nodeIds": ["after"], "values": {"grid": {"period": "Year"}}}))
    db.session.rollback()

    assert sandbox.ran() == ["load", "grid", "after"]
    assert state() == before
    assert all(body["save_dataset"] is False for _node, body, _timeout in sandbox.runs)
    assert installs == [] and journal == []
    assert db.session.query(DataflowRun).count() == 0
    assert db.session.query(KeptStepOutput).count() == 0
    sessions = {body["session_id"] for _node, body, _timeout in sandbox.runs}
    assert len(sessions) == 1 and sessions <= set(sandbox.forgotten), (sessions, sandbox.forgotten)
    assert sandbox.folders and not [folder for folder in sandbox.folders if folder.exists()], (
        "a folder a step of the try derived in outlived the try"
    )


def test_a_tries_checks_run_on_all_of_what_a_named_node_made(client, people, sandbox):
    """bob's try of Month for Grid, whose code reads a key bob saved, checks
    what Grid made in the try: each check is answered as node.check answers
    it, on all of Grid's output, read under the try's session for bob's
    account, its failing rows holding none of the key. The try is kept on
    the turn for its report: its number, the value tried with its widget's
    label and the value it holds now, the checks it ran as the call gave
    them, and Grid's rows and failed checks."""
    from utk_curio.backend.app.agents.application import dataflow_tries
    from utk_curio.backend.app.discovery.application.exec_collections import read_account_for
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    default_store().put(storage_key_for(people.bob), "weather", "weather.bob.example", BOBS_KEY, "query:key")
    pid = _dataflow(client, people, [
        _node("grid", 'key = curio_secret("weather")\nreturn [!! period !!]', metadata={"widgets": [_period()]}),
    ])
    checks = [{"check": "unique", "column": "token"}, {"check": "among", "column": "species", "values": ["elm"]},
              {"check": "rows", "min": 1}]
    loop_ctx = {"asker": people.bob, "target": None, "attachment_id": "evaluator-1"}

    answer = _answer(dataflow_tries.run(people.alice_key, pid, loop_ctx, {
        "nodeIds": ["grid"], "values": {"grid": {"period": "Month"}}, "checks": {"grid": checks}}))

    [grid] = answer["nodes"]
    assert answer["try"] == 1 and grid["status"] == "ran", answer
    unique, among, rows = grid["checks"]
    assert (unique["check"], unique["passed"], unique["failing"]) == (
        _message("node-check.said-unique", column="token"), False, 2)
    assert [row["token"] for row in unique["failingRows"]["rows"]] == ["«redacted:weather»"] * 2
    assert (among["passed"], among["failing"], among["failingRows"]["rows"][0]["species"]) == (False, 1, "oak")
    assert rows == {"check": _message("node-check.said-rows-at-least", min="1"), "passed": True, "count": 2}
    assert BOBS_KEY not in json.dumps(answer) and BOBS_KEY not in json.dumps(loop_ctx[dataflow_tries.KEPT])
    [(params, body, account)] = sandbox.checked
    assert (params["fileName"], params["sessionId"]) == ("art-grid-1", sandbox.body("grid")["session_id"])
    assert body == {"checks": checks} and account == read_account_for(people.bob)
    assert loop_ctx[dataflow_tries.KEPT] == [{
        "try": 1,
        "controls": [{"nodeId": "grid", "widget": "period", "label": "Period", "value": "Month", "now": "Date"}],
        "nodes": [{"nodeId": "grid", "title": grid["title"], "status": "ran", "rows": 2, "checks": 3, "failed": 2}],
        "checks": {"grid": checks},
    }]


def test_a_later_turn_reads_each_trys_checks_as_the_call_gave_them(client, people, sandbox):
    """The Evaluator's dev check (item 4): Run the checks again ran a try's
    values again with other checks, as the line a later turn reads of the
    report held only how many checks each try ran. The line holds each
    try's checks as its call gave them, so the same call, written from the
    line alone, runs the same checks on the same nodes."""
    from utk_curio.backend.app.agents.application import dataflow_tries, in_the_room
    from utk_curio.backend.app.agents.application import reports as report_turns
    from utk_curio.backend.app.agents.domain import reports

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    checks = {"after": [{"check": "notEmpty", "column": "tree"}, {"check": "range", "column": "tree", "min": 1},
                        {"check": "rows", "min": 1}]}
    loop_ctx = {"asker": people.bob, "target": None, "attachment_id": "evaluator-1",
                "room_asker": in_the_room.Asker({"account": str(people.bob.id), "name": "Bob"})}
    _answer(dataflow_tries.run(people.alice_key, pid, loop_ctx, {
        "nodeIds": ["after"], "values": {"grid": {"period": "Month"}}, "checks": checks}))

    [report] = report_turns.completed([], [], loop_ctx)
    line = reports.said(report)
    [tried] = json.loads(line[line.index("{"):line.rindex("}") + 1])["tries"]

    assert tried.get("checks") == checks, tried
    again = {
        "nodeIds": [node["nodeId"] for node in tried["nodes"]],
        "values": {control["nodeId"]: {control["widget"]: control["value"]} for control in tried["controls"]},
        "checks": tried["checks"],
    }
    _answer(dataflow_tries.run(people.alice_key, pid, {**loop_ctx, dataflow_tries.KEPT: []}, again))
    assert [body for _params, body, _account in sandbox.checked] == [{"checks": checks["after"]}] * 2


def test_a_trys_row_count_written_as_text_is_the_number_it_spells(client, people, sandbox):
    """The call the skill evaluation of 12-26 made four times in a row: the
    schema asks for a check's bounds as JSON text, and the model wrote
    ``"min": "1"``."""
    from utk_curio.backend.app.agents.application import dataflow_tries

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    loop_ctx = {"asker": people.bob, "target": None, "attachment_id": "evaluator-1"}

    status, text = dataflow_tries.run(people.alice_key, pid, loop_ctx, {
        "nodeIds": ["after"], "checks": {"after": [{"check": "rows", "max": "10", "min": "1"}]}})

    assert status == "ok", text
    after = _by_node(json.loads(text))["after"]
    assert [found["check"] for found in after["checks"]] == [_message("node-check.said-rows-between", min="1", max="10")]
    rows = [{"check": "rows", "max": 10, "min": 1}]
    assert [body for _params, body, _account in sandbox.checked] == [{"checks": rows}]
    assert loop_ctx[dataflow_tries.KEPT][0]["checks"] == {"after": rows}


def test_checks_a_try_cannot_run_are_refused_and_nothing_runs(client, people, sandbox):
    """Checks of a node the try does not name, a check off node.check's
    list, and checks given as no map of nodes are refused, saying what to
    change, and nothing runs."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    rows = [{"check": "rows", "min": 1}]

    not_named = _try(people, pid, {"nodeIds": ["after"], "checks": {"grid": rows}})
    off_the_list = _try(people, pid, {"nodeIds": ["after"], "checks": {"after": [{"check": "median"}]}})
    no_map = _try(people, pid, {"nodeIds": ["after"], "checks": rows})

    assert not_named == ("refused", _message("dataflow-try.checks-not-named", nodes="grid"))
    assert off_the_list == ("refused", _message("dataflow-try.checks-refused", node_id="after", problems=_message(
        "node-check.not-a-check", index=0, names="column, type, notEmpty, unique, range, among, rows")))
    assert no_map == ("refused", _message("dataflow-try.checks-not-map"))
    assert sandbox.runs == [] and sandbox.checked == []


# ---------------------------------------------------------------------------
# How many rows of an output a try shows
# ---------------------------------------------------------------------------

def _zips(count):
    """A ranked list of *count* zip codes: the most tall buildings first."""
    return {"zip": [60601 + n for n in range(count)], "buildings": [count - n for n in range(count)]}


def _areas(count):
    """The same list as a geo table, each zip code with its area."""
    zips, area = _zips(count), {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {name: values[n] for name, values in zips.items()}, "geometry": area}
        for n in range(count)]}


def _sampled(entry):
    return [row["zip"] for row in entry["output"]["sampleRows"]]


@pytest.mark.parametrize("made, kind", [(_zips, "table"), (_areas, "geotable")], ids=["a-table", "a-geo-table"])
@pytest.mark.parametrize("count, shows", [(5, 5), (21, 20)], ids=["5-rows", "21-rows"])
def test_a_try_shows_the_first_20_rows_of_an_output_and_a_builders_check_the_first_3(
        client, people, sandbox, shown, monkeypatch, made, kind, count, shows):
    """The visual evaluation of 12-26 asked for five zip codes, and a try
    showed three. The run a builders' check is handed of the same node
    describes its output as any input is."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    monkeypatch.setattr(sandbox, "_table", lambda name: made(count))

    [grid] = _answer(_try(people, pid, {"nodeIds": ["grid"]}))["nodes"]
    [handed] = _check(people, pid, "grid")["run"]["nodes"]

    zips = _zips(count)["zip"]
    assert _sampled(grid) == zips[:shows]
    assert [(entry["output"]["kind"], entry["output"]["rowCount"]) for entry in (grid, handed)] == [(kind, count)] * 2
    assert _sampled(handed) == zips[:3]


def test_a_try_shows_as_many_rows_of_what_a_chart_hands_on_as_the_canvas_shows_it(
        client, people, sandbox, shown, monkeypatch):
    """Nothing of the try reaches Chart: it reads what alice saved of Grid."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes + [{"id": "chart", "type": CHART, "content": "{}"}],
                    edges + [_edge("grid", "chart")])
    shown.update({"load": "saved-load", "grid": "saved-grid"})
    _record_as_saved(people.alice_key, pid, {"grid": "saved-grid"})
    monkeypatch.setattr(sandbox, "_table", lambda name: _zips(21))

    [chart] = _answer(_try(people, pid, {"nodeIds": ["chart"]}))["nodes"]

    assert sandbox.ran() == []
    assert _sampled(chart) == _zips(20)["zip"]


def test_a_trys_rows_stop_at_4000_characters_and_never_before_the_third(client, people, sandbox, monkeypatch):
    """Five rows of Grid's eight long columns fit, and Load's three rows of
    forty show though they do not."""
    def table(name):
        return {f"column-{n}": ["x" * 75] * 21 for n in range(8 if "grid" in name else 40)}

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    monkeypatch.setattr(sandbox, "_table", table)

    entries = _by_node(_answer(_try(people, pid, {"nodeIds": ["load", "grid"]})))

    rows = {node_id: entry["output"]["sampleRows"] for node_id, entry in entries.items()}
    assert {node_id: len(sampled) for node_id, sampled in rows.items()} == {"load": 3, "grid": 5}
    assert len(json.dumps(rows["grid"])) <= 4_000 < len(json.dumps(rows["load"]))


def test_a_try_shows_three_rows_of_an_output_whose_first_20_are_too_large_to_read(client, people, sandbox, monkeypatch):
    """As those of a few large areas may be: a read takes 512,000 bytes at
    most, and twenty of these rows are past it."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    monkeypatch.setattr(sandbox, "_table", lambda name: {**_zips(21), "area": ["x" * 30_000] * 21})

    [load] = _answer(_try(people, pid, {"nodeIds": ["load"]}))["nodes"]

    assert [params["maxRows"] for params, _account in sandbox.reads] == [20, 3]
    assert (_sampled(load), load["output"]["rowCount"]) == (_zips(3)["zip"], 21)


def test_a_try_shows_three_rows_of_each_table_of_a_tuple_whose_first_20_are_too_large_to_read(
        client, people, sandbox, monkeypatch):
    """A tuple's tables are read by their first rows, so fewer of them can
    fit, and each says how many rows it has."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    sandbox.kind = "outputs"
    monkeypatch.setattr(sandbox, "_table", lambda name: ({**_zips(21), "area": ["x" * 30_000] * 21}, _areas(40)))

    [load] = _answer(_try(people, pid, {"nodeIds": ["load"]}))["nodes"]

    assert [params["maxRows"] for params, _account in sandbox.reads] == [20, 3]
    assert [(part["kind"], part["rowCount"], len(part["sampleRows"])) for part in load["output"]["parts"]] == [
        ("table", 21, 3), ("geotable", 40, 3),
    ]


def test_a_try_shows_three_rows_of_a_large_table_saved_of_what_javascript_returned(
        client, people, sandbox, shown, monkeypatch):
    """The saved file is a table, and its label names what the node returned."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes + [{"id": "chart", "type": CHART, "content": "{}"}],
                    edges + [_edge("grid", "chart")])
    shown.update({"load": "saved-load", "grid": "saved-grid"})
    shown.kind = "list"
    _record_as_saved(people.alice_key, pid, {"grid": "saved-grid"})
    monkeypatch.setattr(sandbox, "_table", lambda name: {**_zips(21), "area": ["x" * 30_000] * 21})

    [chart] = _answer(_try(people, pid, {"nodeIds": ["chart"]}))["nodes"]

    assert (_sampled(chart), chart["output"]["rowCount"]) == (_zips(3)["zip"], 21)


def test_a_try_reads_a_list_too_large_to_read_once(client, people, sandbox, monkeypatch):
    """However many rows a read asks for, it takes a list of plain JSON whole,
    so asking for fewer would take as long again for the same answer."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    sandbox.kind = "list"
    monkeypatch.setattr(sandbox, "_table", lambda name: {"area": ["x" * 30_000] * 21})

    [load] = _answer(_try(people, pid, {"nodeIds": ["load"]}))["nodes"]

    assert [params["maxRows"] for params, _account in sandbox.reads] == [20]
    assert (load["status"], list(load["output"])) == ("ran", ["unread"])


def test_a_try_too_long_for_one_answer_shows_three_rows_of_each_output_and_every_node(
        client, people, sandbox, monkeypatch):
    """Rather than the first nodes' twenty rows and nothing of the last."""
    from utk_curio.backend.app.agents.application import tools

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    monkeypatch.setattr(sandbox, "_table", lambda name: _zips(21))
    every = {"nodeIds": ["load", "grid", "after"]}

    whole = _answer(_try(people, pid, every))
    assert [len(_sampled(entry)) for entry in whole["nodes"]] == [20] * 3

    monkeypatch.setattr(tools, "TOOL_RESULT_MAX_CHARS", len(json.dumps(whole, ensure_ascii=False)) - 1)
    shorter = _answer(_try(people, pid, every))
    assert [len(_sampled(entry)) for entry in shorter["nodes"]] == [3] * 3


# ---------------------------------------------------------------------------
# Whose keys and datasets a try reads
# ---------------------------------------------------------------------------

def test_a_key_only_alice_saved_is_missing_in_bobs_try(client, people, sandbox):
    """Grid reads a key alice saved and bob did not. bob's try is handed none
    of alice's keys: the sandbox says the key is missing, and the answer says
    Grid failed so. alice's own try is handed her key, and its answer holds
    none of it, though the rows it read do."""
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    default_store().put(storage_key_for(people.alice), "weather", "weather.alice.example", ALICES_KEY, "query:key")
    pid = _dataflow(client, people, [
        _node("grid", 'key = curio_secret("weather")\nreturn [!! period !!]', metadata={"widgets": [_period()]}),
    ])

    bobs = _answer(_try(people, pid, {"nodeIds": ["grid"]}))

    assert "weather" not in (sandbox.body("grid").get("secrets") or {})
    assert ALICES_KEY not in json.dumps([body for _node, body, _timeout in sandbox.runs])
    assert [(entry["nodeId"], entry["status"]) for entry in bobs["nodes"]] == [("grid", "failed")]
    assert "No connection key named 'weather'" in bobs["nodes"][0]["error"], bobs

    alices = _answer(_try(people, pid, {"nodeIds": ["grid"]}, asker=people.alice))

    assert sandbox.body("grid")["secrets"] == {"weather": ALICES_KEY}
    assert alices["nodes"][0]["status"] == "ran", alices
    assert [column["name"] for column in alices["nodes"][0]["output"]["columns"]] == ["tree", "species", "token"]
    assert ALICES_KEY not in json.dumps(alices), "the try's answer holds the key its step was handed"


def test_a_key_in_an_output_the_try_hands_on_comes_back_taken_out(client, people, sandbox, shown):
    """The output bob's canvas shows him of Load holds a key bob saved in its
    rows. His try of Month for Grid runs Grid and After on it, neither of
    them handed a key, and After's rows hold the key Load's held. After's
    first rows and the rows its check fails come back with every key bob
    saved taken out, as node.check's do."""
    from utk_curio.backend.app.agents.application import dataflow_tries
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    default_store().put(storage_key_for(people.bob), "weather", "weather.bob.example", BOBS_KEY, "query:key")
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    sandbox.handed["saved-load"] = [BOBS_KEY]
    loop_ctx = {"asker": people.bob, "target": None, "attachment_id": "evaluator-1"}

    answer = _answer(dataflow_tries.run(people.alice_key, pid, loop_ctx, {
        "nodeIds": ["after"], "values": {"grid": {"period": "Month"}},
        "checks": {"after": [{"check": "unique", "column": "token"}]}}))

    assert sandbox.ran() == ["grid", "after"]
    assert sandbox.body("grid")["file_path"] == "saved-load"
    assert not [node for node, body, _timeout in sandbox.runs if body.get("secrets")], "a step was handed a key"
    after = answer["nodes"][1]
    assert (after["nodeId"], after["status"]) == ("after", "ran"), answer
    assert [column["name"] for column in after["output"]["columns"]] == ["tree", "species", "token"]
    assert [row["token"] for row in after["output"]["sampleRows"]] == ["«redacted:weather»"] * 2
    (unique,) = after["checks"]
    assert [row["token"] for row in unique["failingRows"]["rows"]] == ["«redacted:weather»"] * 2
    assert BOBS_KEY not in json.dumps(answer) and BOBS_KEY not in json.dumps(loop_ctx[dataflow_tries.KEPT])


def test_a_dataset_of_alices_the_dataflow_does_not_list_is_not_read_in_bobs_try(client, people, sandbox):
    """Load reads alice's street trees, which her dataflow lists, and her
    salaries, which it does not. In bob's try only the street trees resolve,
    to her file; in alice's own try both do."""
    alice = people.tokens["alice"]
    trees = _import(client, alice, "trees.csv", TREES)
    salaries = _import(client, alice, "salaries.csv", SALARIES)
    pid = _dataflow(client, people, [
        _node("load", f'd0 = curio_load_data("{trees}")\nd1 = curio_load_data("{salaries}")\nreturn d0'),
    ])
    _list(client, people, pid, trees)

    _answer(_try(people, pid, {"nodeIds": ["load"]}))

    paths = sandbox.body("load")["dataset_paths"]
    assert set(paths) == {trees}, f"bob's try resolved {paths}"
    assert Path(paths[trees]).read_bytes() == TREES

    _answer(_try(people, pid, {"nodeIds": ["load"]}, asker=people.alice))

    assert set(sandbox.body("load")["dataset_paths"]) == {trees, salaries}


@pytest.mark.parametrize("asker", ["alice", "bob"])
def test_a_trys_map_tiles_count_as_its_askers_and_are_added_to_no_account(
        client, people, sandbox, source, calls, asker):
    """Load reads map tiles of alice's photo, which her dataflow lists. A try
    asks for them for whoever asked the agent, alice or bob, and adds nothing
    to her account, nor to his: the server has them, once."""
    from utk_curio.backend.app.common.asker import Asker

    photo, tiles = tile_runs.add_photo(people.alice, source)["id"], tile_runs.tiles_of(source)
    code, digest = tile_runs.code_of(photo, tiles), tile_runs.digest_of(source)
    pid = _dataflow(client, people, [_node("load", code)])
    _list(client, people, pid, photo)
    before = [tile_runs.held_by(member) for member in (people.alice, people.bob)]

    _answer(_try(people, pid, {"nodeIds": ["load"]}, asker=getattr(people, asker)))

    sent = tile_runs.asked_for(code, photo, digest, tiles)
    assert [body["tiles"] for _node_id, body, _timeout in sandbox.runs] == [sent]
    assert calls.askers == [Asker(f"account:{getattr(people, f'{asker}_key')}", False)]
    assert tile_runs.stored(digest) == tile_runs.names_of(tiles)
    assert [tile_runs.held_by(member) for member in (people.alice, people.bob)] == before


# ---------------------------------------------------------------------------
# A try's limits
# ---------------------------------------------------------------------------

def test_a_try_past_the_node_limit_is_refused_and_runs_nothing(client, people, sandbox, shown, monkeypatch):
    """With a node limit of 2, a try of Month for After would run Load, Grid
    and After: refused, naming the count and the limit, with nothing run.
    Once alice's canvas shows Load's output, Load runs nothing, and the try
    runs."""
    monkeypatch.setenv("CURIO_VALIDATION_NODE_LIMIT", "2")
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    params = {"nodeIds": ["after"], "values": {"grid": {"period": "Month"}}}

    status, text = _try(people, pid, params)

    assert (status, str(text)) == ("refused", _message("dataflow-try.too-many-nodes", count=3, limit=2))
    assert sandbox.runs == []

    shown["load"] = "saved-load"
    _answer(_try(people, pid, params))

    assert sandbox.ran() == ["grid", "after"]


def test_each_node_of_a_try_runs_within_the_validation_time_limit(client, people, sandbox, monkeypatch):
    """Each step is given ``--validation-exec-timeout``. Grid does not answer
    within it: Grid failed, saying so, and After, which it feeds, is
    skipped."""
    monkeypatch.setenv("CURIO_VALIDATION_EXEC_TIMEOUT", "7")
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    sandbox.slow = {"grid"}

    answer = _answer(_try(people, pid, {"nodeIds": ["after"]}))

    assert [(node, timeout) for node, _body, timeout in sandbox.runs] == [("load", 7), ("grid", 7)]
    entries = _by_node(answer)
    assert entries["load"]["status"] == "ran"
    assert entries["grid"]["status"] == "failed" and "within 7s" in entries["grid"]["error"], entries["grid"]
    assert entries["after"]["status"] == "skipped" and entries["after"]["why"], entries["after"]
    assert "output" not in entries["after"]


def test_a_try_takes_a_place_among_its_askers_background_solves(client, people, sandbox):
    """A try counts for the person who asked, as an agent's jobs count: while
    the Solves of bob's own dataflow fill his places, his try on alice's
    dataflow is refused, saying so, and runs nothing. With a place free it
    runs, holding that place as it runs, and gives it back as it ends. The
    Solves of alice's dataflow, which fill her places, take none of bob's,
    and his try takes none of hers."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    pid = _dataflow(client, people, [_node("grid", "return [!! period !!]", metadata={"widgets": [_period()]})])
    held = [
        agent_jobs.register_job(user_key=people.bob_key, project_id="bobs-own-dataflow",
                                attachment_id=f"solving-{n}", kind="solve-batch", job_id=f"bobs-solve-{n}")
        for n in range(agent_jobs.MAX_ACTIVE_JOBS_PER_USER)
    ]

    status, text = _try(people, pid, {"nodeIds": ["grid"]})

    assert (status, str(text)) == ("error", _message("dataflow-try.busy", count=agent_jobs.MAX_ACTIVE_JOBS_PER_USER))
    assert sandbox.runs == []

    agent_jobs.release_job(held[0])
    for n in range(agent_jobs.MAX_ACTIVE_JOBS_PER_USER):
        agent_jobs.register_job(user_key=people.alice_key, project_id=pid, attachment_id=f"hers-{n}",
                                kind="solve-batch", job_id=f"alices-solve-{n}")
    while_it_ran = []

    def _kinds(key):
        return sorted(job.kind for job in agent_jobs.live_jobs() if job.user_key == key)

    sandbox.during = lambda _node: while_it_ran.append((_kinds(people.bob_key), _kinds(people.alice_key)))

    _answer(_try(people, pid, {"nodeIds": ["grid"]}))

    hers = ["solve-batch"] * agent_jobs.MAX_ACTIVE_JOBS_PER_USER
    assert while_it_ran == [(sorted(["solve-batch", agent_jobs.TRY]), hers)]
    assert (_kinds(people.bob_key), _kinds(people.alice_key)) == (["solve-batch"], hers)


def test_a_step_only_a_browser_runs_is_named_not_run(client, people, sandbox):
    """Between Grid and After sits an Autark node that computes on the GPU:
    only a browser runs it. The try runs Grid, names the Autark node as not
    run, saying why, and After, which waits for it, is skipped."""
    pid = _dataflow(client, people, [
        _node("grid", "return [!! period !!]", metadata={"widgets": [_period()]}),
        {"id": "gpu", "type": AUTARK, "content": COMPUTE},
        _node("after"),
    ], [_edge("grid", "gpu"), _edge("gpu", "after")])

    answer = _answer(_try(people, pid, {"nodeIds": ["after"], "values": {"grid": {"period": "Month"}}}))

    assert sandbox.ran() == ["grid"]
    entries = _by_node(answer)
    assert entries["grid"]["status"] == "ran"
    assert (entries["gpu"]["status"], entries["gpu"]["why"]) == ("not run", _message("dataflow-try.in-the-browser"))
    assert entries["after"]["status"] == "skipped" and "output" not in entries["after"], entries["after"]


def test_a_stopped_turn_runs_none_of_its_trys_steps(client, people, sandbox):
    """A Stop of the turn before the try's first step runs none of them, and
    the answer says each was stopped."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)

    answer = _answer(_try(people, pid, {"nodeIds": ["after"]}, stopping=lambda: True))

    assert sandbox.runs == []
    assert [(entry["nodeId"], entry["status"], entry["why"]) for entry in answer["nodes"]] == [
        (node_id, "stopped", _message("dataflow-try.stopped")) for node_id in ("load", "grid", "after")
    ]


def test_values_a_try_cannot_lay_over_are_refused_and_nothing_runs(client, people, sandbox):
    """A choice its widget does not offer, a widget its node does not have,
    and values that reach none of the nodes named are refused, saying what
    to change; a try that names no person who asked for it is not run.
    None of them runs a node."""
    from flask import g

    from utk_curio.backend.app.agents.application import dataflow_tries

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)

    offered = _try(people, pid, {"nodeIds": ["after"], "values": {"grid": {"period": "Week"}}})
    missing = _try(people, pid, {"nodeIds": ["after"], "values": {"grid": {"season": "Spring"}}})
    above = _try(people, pid, {"nodeIds": ["load"], "values": {"grid": {"period": "Month"}}})
    # No asker in the turn, and no account of a request to fall back on.
    g.pop("user", None)
    unasked = dataflow_tries.run(people.alice_key, pid, {"target": None}, {"nodeIds": ["after"]})

    assert offered == ("refused", _message(
        "dataflow-try.values-refused", problems="Period on grid: Pick one of the choices.",
    ))
    assert missing == ("refused", _message("dataflow-try.values-refused", problems=_message(
        "dataflow-try.no-widget", node_id="grid", name="season", widgets="period",
    )))
    assert above == ("refused", _message("dataflow-try.values-reach-none", nodes="grid"))
    assert unasked == ("error", _message("dataflow-try.no-asker"))
    assert sandbox.runs == []


def test_the_evaluators_call_runs_through_its_tool_round_on_the_node_it_is_attached_to(client, people, sandbox):
    """The Evaluator's call of ``dataflow.try`` with values alone runs the
    node it is attached to, After, and what feeds it; an agent not granted
    the tool is refused and runs nothing."""
    from utk_curio.backend.app.agents.application import tool_rounds

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    loop_ctx = {"granted": {"dataflow.try"}, "asker": people.bob, "attachment_id": "evaluator-1",
                "target": {"kind": "node", "targetId": "after"}}
    request = {"tool": "dataflow.try", "params": {"values": {"grid": {"period": "Year"}}}}
    calls, minted = [], []

    status, text = tool_rounds._execute_tool_request(people.alice_key, pid, loop_ctx, request, calls, minted)

    assert status == "ok", text
    assert [entry["nodeId"] for entry in json.loads(text)["nodes"]] == ["load", "grid", "after"]
    assert '"Year"' in sandbox.body("grid")["code"]
    assert [(call["tool"], call["status"]) for call in calls] == [("dataflow.try", "ok")]
    assert minted == []

    ran = len(sandbox.runs)
    refused, _text = tool_rounds._execute_tool_request(
        people.alice_key, pid, {**loop_ctx, "granted": set()}, request, [], [],
    )

    assert refused == "refused"
    assert len(sandbox.runs) == ran


def _turn(client, people, project_id, coord, node_id, message, replies, monkeypatch):
    """A turn of *coord*, attached to *node_id* of alice's dataflow, that she
    asks with *message*, on a provider stood in for, whose model answers
    *replies*: the messages of each of its requests but the title's, and the
    turn's answer."""
    from utk_curio.backend.app.agents.application.turns import titles

    token = people.tokens["alice"]
    base = f"/api/agents/projects/{project_id}"
    client.post(f"{base}/install", json={"coord": coord}, headers=_auth(token))
    attached = client.post(f"{base}/attachments", json={
        "coord": coord, "target": {"kind": "node", "targetId": node_id}}, headers=_auth(token))
    assert attached.status_code in (200, 201), attached.get_data(as_text=True)
    calls = []

    def _model(config, messages, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        calls.append(messages)
        return replies[min(len(calls), len(replies)) - 1]

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _model)
    ran = client.post(f"{base}/attachments/{attached.get_json()['attachmentId']}/run",
                      json={"message": message}, headers=_auth(token))
    assert ran.status_code == 200, ran.get_data(as_text=True)
    return calls, ran.get_json()


def test_a_trial_whose_model_writes_marks_around_the_nodes_ids_runs(client, people, sandbox, shown, monkeypatch):
    """As a model wrote them in the visual evaluation of 12-26, where each
    such trial was refused. The report keeps the trial by the plain ids, so
    Run the checks again makes the same call (``test_marked_node_ids.py`` has
    the rule)."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    rows = [{"check": "rows", "min": 1}]
    trial = "```curio.v1\n" + json.dumps({"toolRequest": {"tool": "dataflow.try", "params": {
        "nodeIds": ["`after`"], "values": {"「grid」": {"period": "Month"}}, "checks": {"«after»": rows}}}}) + "\n```"

    calls, body = _turn(client, people, pid, "agent.curio.generated-content-evaluator@1", "after",
                        "Does After hold at Month?", [trial, "Yes: it keeps both trees."], monkeypatch)

    assert sandbox.ran() == ["grid", "after"], calls[-1][-1]["content"]
    assert '"Month"' in sandbox.body("grid")["code"]
    [report] = [part for part in body["content"] if part["type"] == "report"]
    [tried] = report["tries"]
    assert [(control["nodeId"], control["value"]) for control in tried["controls"]] == [("grid", "Month")]
    assert [(node["nodeId"], node["checks"], node["failed"]) for node in tried["nodes"]] == [("after", 1, 0)]
    assert tried["checks"] == {"after": rows}


# ---------------------------------------------------------------------------
# The builders' check
# ---------------------------------------------------------------------------

NODE_BUILDER = "agent.curio.node-builder@1"
#: Grid's goal, which its code is checked against.
GRID_GOAL = "Count the street trees in each period the Period widget names"
#: What a builder's model hands the builders' check of Grid's code.
CHECK_ASKED = {"intent": "Check that Grid's code keeps every tree, by its period"}


def _builders_check(client, people, project_id, node_id, monkeypatch):
    """alice's Node Builder, attached to *node_id*, hands the code it wrote
    to the builders' check (``content.quality.evaluate``), as a builder's
    model does (:func:`_turn`): the builder's request, the check's, then the
    builder's last. The task the check was handed, as its request holds it,
    and the turn's answer."""
    calls, body = _turn(client, people, project_id, NODE_BUILDER, node_id, "Check the code you wrote for Grid", [
        "```curio.v1\n" + json.dumps({"delegateRequest": {
            "capability": "content.quality.evaluate", "inputs": CHECK_ASKED}}) + "\n```",
        "[note] The code keeps every tree. Evidence: `return input_0`.\nVerdict: fits",
        "The check found nothing that contradicts the goal.",
    ], monkeypatch)
    assert len(calls) == 3, [message.get("content", "")[:80] for messages in calls for message in messages]
    task = calls[1][-1]["content"]
    return json.loads(task[task.index("\n{") + 1:]), body


def test_a_builders_check_runs_the_node_once_as_a_try_that_keeps_nothing(client, db, people, sandbox, shown,
                                                                         monkeypatch):
    """The Evaluator's dev check (item 5): the builders' check was told to
    read the node with tools a hand-off cannot call, and was handed none of
    its code. alice's Node Builder hands the code it wrote for Grid to the
    check. First, Curio runs Grid once as it is, as a try of no values that
    keeps nothing, as alice, on what her canvas shows of Load, then forgets
    it: no run on the server, no runtime record, no kept output, and her
    dataflow and its widgets as they were. The check is handed Grid's code
    and goal, and how the run went: Grid ran and made two rows, and each of
    its columns holds one empty value, counted on all of what it made as
    node.check counts them. The check's card in the builder's chat keeps its
    shape, and the turn makes no report."""
    from utk_curio.backend import config
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.runs.models import DataflowRun, KeptStepOutput

    def code_and_widgets():
        nodes = dataflow_docs.read(people.alice_key, pid)["dataflow"]["nodes"]
        return {node["id"]: (node.get("content"), (node.get("metadata") or {}).get("widgets")) for node in nodes}

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", True)
    journal = []
    monkeypatch.setattr("utk_curio.backend.app.execution.runtime_journal.record_execution",
                        lambda *a, **kw: journal.append(a))
    monkeypatch.setattr(sandbox, "_table", lambda name: {"tree": [1, None], "species": ["elm", " "]})
    nodes, edges = _street_trees()
    nodes[1]["goal"] = GRID_GOAL
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    before = code_and_widgets()

    task, body = _builders_check(client, people, pid, "grid", monkeypatch)
    db.session.rollback()

    # One run of Grid, as alice, saving nothing, and then forgotten.
    assert sandbox.ran() == ["grid"]
    grid_run = sandbox.body("grid")
    assert (grid_run["user_key"], grid_run["file_path"], grid_run["save_dataset"]) == (
        people.alice_key, "saved-load", False)
    assert grid_run["session_id"] in sandbox.forgotten
    assert journal == []
    assert db.session.query(DataflowRun).count() == 0
    assert db.session.query(KeptStepOutput).count() == 0
    assert code_and_widgets() == before
    # The check is handed the code, the goal and how the run went.
    assert task["intent"] == CHECK_ASKED["intent"]
    context = task.get("nodeContext") or {}
    assert (context.get("currentContent"), context.get("intent")) == (nodes[1]["content"], GRID_GOAL), context
    ran = (task.get("run") or {}).get("nodes")
    assert [(entry["nodeId"], entry["status"]) for entry in ran or []] == [("grid", "ran")], task.get("run")
    output = ran[0]["output"]
    assert output["rowCount"] == 2, output
    assert [(column["name"], column.get("empty")) for column in output["columns"]] == [("tree", 1), ("species", 1)]
    [(params, checked, _account)] = sandbox.checked
    assert (params["fileName"], params["sessionId"]) == ("art-grid-1", grid_run["session_id"])
    assert checked == {"checks": [{"check": "notEmpty", "column": "tree"}, {"check": "notEmpty", "column": "species"}]}
    # The check's card keeps its shape, and the turn makes no report.
    [part] = [one for one in body["content"] if one["type"] == "delegation"]
    assert (part["capability"], part["status"]) == ("content.quality.evaluate", "ok")
    assert not [one for one in body["content"] if one["type"] == "report"]


def test_a_builders_check_of_a_node_that_cannot_run_is_told_why(client, people, sandbox, shown, monkeypatch):
    """While Solves of another dataflow of alice's take all her places, Curio
    cannot run Grid before her builder's check: nothing runs, and the check
    is handed Grid's code and goal, and why the node did not run, to judge
    the code alone."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    nodes, edges = _street_trees()
    nodes[1]["goal"] = GRID_GOAL
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    for n in range(agent_jobs.MAX_ACTIVE_JOBS_PER_USER):
        agent_jobs.register_job(user_key=people.alice_key, project_id="alices-other-dataflow",
                                attachment_id=f"solving-{n}", kind="solve-batch", job_id=f"alices-solve-{n}")

    task, _body = _builders_check(client, people, pid, "grid", monkeypatch)

    assert sandbox.runs == []
    context = task.get("nodeContext") or {}
    assert (context.get("currentContent"), context.get("intent")) == (nodes[1]["content"], GRID_GOAL), context
    assert task.get("run") == {"notRun": _message("builders-check.busy")}


# ---------------------------------------------------------------------------
# The builders' check's rule: whose hand-off is handed a run, of which code
# ---------------------------------------------------------------------------

DATAFLOW_BUILDER = "agent.curio.dataflow-builder@1"
#: A builder's hand-off that carries no code of its own.
ASKED = {"intent": "Check the node's code against its goal"}


def _check(people, project_id, node_id, given=None, *, asker=None, parent=NODE_BUILDER):
    """What the check of *node_id*, a node of alice's dataflow, is handed
    (``builders_check.inputs``) for the hand-off *given* (:data:`ASKED`
    unless named) of a run of *parent* (Node Builder unless named; None for
    a run with no manifest), asked by *asker* (alice unless named)."""
    from utk_curio.backend.app.agents.application import builders_check
    from utk_curio.backend.app.agents.domain import builtin

    loop_ctx = {"manifest": builtin.get_builtin_manifest(parent) if parent else None,
                "asker": asker or people.alice, "attachment_id": "builder-1"}
    return builders_check.inputs(people.alice_key, project_id, loop_ctx, dict(given or ASKED), node_id)


@pytest.mark.parametrize("parent", [NODE_BUILDER, DATAFLOW_BUILDER])
def test_a_builders_hand_off_is_handed_a_run_of_its_node(client, people, sandbox, shown, parent):
    """Clause 1: a builder's hand-off, one whose agent's delegatesTo names
    the check's agent, read from its manifest, is handed the node's context
    and a run of the node."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    task = _check(people, pid, "grid", parent=parent)

    assert task["nodeContext"]["currentContent"] == nodes[1]["content"]
    assert sandbox.ran() == ["grid"]
    assert [(entry["nodeId"], entry["status"]) for entry in task["run"]["nodes"]] == [("grid", "ran")]


@pytest.mark.parametrize("parent", ["agent.curio.researcher@1", "agent.curio.dataset-finder@1", None])
def test_another_agents_hand_off_is_handed_the_nodes_context_alone(client, people, sandbox, shown, parent):
    """Clause 1: a Researcher's or a Dataset Finder's hand-off, which reaches
    the check through the agents it may hand any work to, and a run with no
    manifest, are handed the node's context alone: nothing runs."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    task = _check(people, pid, "grid", parent=parent)

    assert task["nodeContext"]["currentContent"] == nodes[1]["content"]
    assert "run" not in task
    assert sandbox.runs == []


def test_a_hand_off_that_names_a_node_is_handed_a_run_of_that_node(client, people, sandbox, shown):
    """Clause 2: Node Builder attached to Grid hands the check After by its
    nodeId: the context and the run are After's."""
    from utk_curio.backend.app.agents.application.turns import delegates

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["grid"] = "saved-grid"
    given = {**ASKED, "nodeId": "after"}
    node_id = delegates._delegate_target_node_id({"target": {"kind": "node", "targetId": "grid"}}, given)

    task = _check(people, pid, node_id, given)

    assert node_id == "after"
    assert task["nodeContext"]["currentContent"] == nodes[2]["content"]
    assert sandbox.ran() == ["after"]
    assert [entry["nodeId"] for entry in task["run"]["nodes"]] == ["after"]


@pytest.mark.parametrize("handed", [
    {"code": "# node grid\nreturn input_0[:1]"},
    {"content": "# node grid\nreturn input_0[:1]"},
    {"spec": {"mark": "bar"}},
    {"nodeType": CODE, "content": "# node new\nreturn input_0[:1]"},
], ids=["code", "content", "spec", "a-new-nodes-content"])
def test_code_handed_with_no_node_named_is_handed_on_as_it_is(client, people, sandbox, shown, handed):
    """Clause 2: a hand-off that carries code, content or a spec and names no
    node, such as a new node's content before its node.create, is about no
    node on the canvas, the one its agent is attached to neither: it is
    handed on as it is, with no node's context and no run."""
    from utk_curio.backend.app.agents.application.turns import delegates

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    given = {**ASKED, **handed}
    node_id = delegates._delegate_target_node_id({"target": {"kind": "node", "targetId": "grid"}}, given)

    assert _check(people, pid, node_id, given) == given
    assert sandbox.runs == []


def test_code_handed_that_is_not_the_nodes_code_on_the_canvas_is_not_run(client, people, sandbox, shown):
    """Clause 3: a builder whose write was refused hands the check Grid with
    the code it wrote, which is not Grid's code on the canvas: no run of Grid
    tells what that code makes, so nothing runs, and the check is told why.
    The node's own code, handed with spaces around it, runs."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    refused = _check(people, pid, "grid", {**ASKED, "nodeId": "grid", "code": "# node grid\nreturn 'refused'"})

    assert refused["nodeContext"]["currentContent"] == nodes[1]["content"]
    assert refused["run"] == {"notRun": _message("builders-check.not-the-nodes-code")}
    assert sandbox.runs == []

    landed = _check(people, pid, "grid", {**ASKED, "nodeId": "grid", "code": f"\n{nodes[1]['content']}\n"})

    assert sandbox.ran() == ["grid"]
    assert [entry["status"] for entry in landed["run"]["nodes"]] == ["ran"]


def test_a_nodes_own_code_longer_than_its_context_holds_is_run(client, people, sandbox, shown):
    """Clause 3: Grid's code is longer than the node's context holds of it,
    and the builder hands it whole: it is the node's code on the canvas, so
    Grid runs, though the context holds only its start."""
    body = "# " + "one row per street tree, " * 300 + "\nreturn input_0"
    pid = _dataflow(client, people, [_node("load", "return 'rows'"), _node("grid", body)], [_edge("load", "grid")])
    shown["load"] = "saved-load"
    code = f"# node grid\n{body}"

    task = _check(people, pid, "grid", {**ASKED, "nodeId": "grid", "code": code})

    assert not code.startswith(task["nodeContext"]["currentContent"]), "the context holds Grid's code whole"
    assert sandbox.ran() == ["grid"]
    assert [entry["status"] for entry in task["run"]["nodes"]] == ["ran"]


@pytest.mark.parametrize("node_type, content", [
    (CHART, json.dumps({"mark": "bar", "encoding": {"x": {"field": "species", "type": "nominal"}}})),
    (AUTARK, json.dumps({"map": {"layerRefs": [{"dataRef": "input_0"}]}})),
    (AUTARK, COMPUTE),
], ids=["vega-lite-chart", "autark-map-of-its-input", "autark-node-only-a-browser-runs"])
def test_a_charts_or_a_maps_spec_is_not_run_and_the_check_is_told_what_its_input_hands_it(
        client, people, sandbox, shown, node_type, content):
    """Clause 4: a Vega-Lite chart, an Autark map that draws its input, and an
    Autark node only a browser runs are not run, nor is any node above them:
    the check is told so, and what each input hands the node as the canvas
    shows it, its columns, their types and its row count, without its rows.
    Solve says of such a node "validated, not executed"."""
    pid = _dataflow(client, people, [
        _node("load", "return 'rows'", title="Load trees"),
        {"id": "view", "type": node_type, "content": content},
    ], [_edge("load", "view")])
    shown["load"] = "saved-load"

    task = _check(people, pid, "view")

    assert sandbox.runs == []
    assert task["nodeContext"]["currentContent"] == content
    assert task["run"]["notRun"] == _message("builders-check.spec-not-run")
    [handed] = task["run"]["inputs"]
    assert (handed["nodeId"], handed["title"]) == ("load", "Load trees")
    output = handed["output"]
    assert output["kind"] == "table" and output["rowCount"] == 2, output
    assert [column["name"] for column in output["columns"]] == ["tree", "species"]
    assert "sampleRows" not in output


def test_the_check_runs_the_nodes_own_step_alone_on_what_its_inputs_show(client, people, sandbox, shown):
    """Clause 5: alice's canvas shows an output of Grid and none of Load. The
    check of After runs After alone, on what her canvas shows of Grid: Load,
    above an input that shows an output, does not run."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["grid"] = "saved-grid"

    task = _check(people, pid, "after")

    assert sandbox.ran() == ["after"]
    assert sandbox.body("after")["file_path"] == "saved-grid"
    assert [(entry["nodeId"], entry["status"]) for entry in task["run"]["nodes"]] == [("after", "ran")]


def test_a_node_an_input_of_which_shows_no_output_is_not_run_and_the_check_is_told_which(
        client, people, sandbox, shown):
    """Clause 5: alice's canvas shows no output of Load, which feeds Grid. The
    check of Grid runs nothing, no node above Grid among them, and is told
    that Load shows no output yet."""
    pid = _dataflow(client, people, [
        _node("load", "return 'rows'", title="Load trees"), _node("grid", "return input_0", title="Grid"),
    ], [_edge("load", "grid")])

    task = _check(people, pid, "grid")

    assert sandbox.runs == []
    assert task["run"] == {"notRun": _message("builders-check.input-not-shown", inputs='"Load trees"')}


def test_the_checks_context_and_its_run_are_of_one_read_of_the_dataflow(client, people, sandbox, shown, monkeypatch):
    """Clause 6: the check's context and its run read the dataflow once, so
    an edit that lands between two reads cannot split them: the run is of
    the code the context holds."""
    from utk_curio.backend.app.agents.application import builders_check, dataflow_tries
    from utk_curio.backend.app.collaboration import dataflow_docs

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    reads = []

    def read(*args, **kwargs):
        reads.append(args)
        return dataflow_docs.read(*args, **kwargs)

    for module in (builders_check, dataflow_tries):
        monkeypatch.setattr(module, "dataflow_docs", SimpleNamespace(read=read))

    task = _check(people, pid, "grid")

    assert reads == [(people.alice_key, pid)]
    assert task["nodeContext"]["currentContent"] == nodes[1]["content"]
    assert sandbox.ran() == ["grid"] and "# node grid\n" in sandbox.body("grid")["code"]


def test_the_run_the_check_is_handed_is_cut_as_a_chats_try_is_cut(client, people, sandbox, shown, monkeypatch):
    """Clause 7: a run past what a chat's try answers comes to the check cut
    by the same rule (``tools._truncate``), and says it was cut."""
    from utk_curio.backend.app.agents.application import tools

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    monkeypatch.setattr(tools, "TOOL_RESULT_MAX_CHARS", 160)
    said_cut = "\n" + _message("tools.result-truncated")

    run = _check(people, pid, "grid")["run"]

    assert sandbox.ran() == ["grid"]
    assert isinstance(run, str) and run.startswith('{"nodes": [{"nodeId": "grid"'), run
    assert run.endswith(said_cut) and len(run) <= 160 + len(said_cut), run


def test_a_node_whose_askers_saved_keys_cannot_be_read_is_not_run(client, people, sandbox, shown, monkeypatch):
    """Clause 8: when alice's saved keys cannot be read, which a run's answer
    is kept without, the node is not run, and the check is told so."""
    from utk_curio.backend.app.agents.application import askers, dataflow_tries

    def unreadable(_person):
        raise OSError("the store cannot be listed")

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    monkeypatch.setattr(dataflow_tries, "agents_askers", SimpleNamespace(
        person=askers.person, keys_account=askers.keys_account, saved_key_values=unreadable))

    task = _check(people, pid, "grid")

    assert sandbox.runs == []
    assert task["run"] == {"notRun": _message("builders-check.keys-unread")}


def test_an_error_on_the_server_before_the_node_ran_is_told_as_one(client, people, sandbox, shown, monkeypatch):
    """Clause 8: an error on the server keeps the node from running, and the
    check is told so, in its own words, not as a busy place."""
    from utk_curio.backend.app.agents.application import dataflow_tries

    def broken(_trial):
        raise RuntimeError("the engine broke")

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    monkeypatch.setattr(dataflow_tries, "_driven", broken)

    task = _check(people, pid, "grid")

    assert sandbox.runs == []
    assert task["nodeContext"]["currentContent"] == nodes[1]["content"]
    assert task["run"] == {"notRun": _message("builders-check.server-error")}


def test_a_run_that_ended_is_kept_when_its_try_cannot_be_forgotten(client, people, sandbox, shown, monkeypatch):
    """Clause 8 (B3): Grid ran, and forgetting its try then failed: the check
    is handed the run Grid made, not told it did not run."""
    from utk_curio.backend.app.agents.application import dataflow_tries

    def unforgotten(_trial, _user_key):
        raise OSError("the media folder cannot be removed")

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    monkeypatch.setattr(dataflow_tries._Trial, "forget", unforgotten)

    task = _check(people, pid, "grid")

    assert sandbox.ran() == ["grid"]
    assert [(entry["nodeId"], entry["status"]) for entry in task["run"]["nodes"]] == [("grid", "ran")]
    assert task["run"]["nodes"][0]["output"]["rowCount"] == 2


def test_each_reason_the_check_is_told_names_no_step_for_it_to_take():
    """Clause 8: the check calls no tool and takes no step, so no reason it
    is told of a node that did not run asks it to try again, to name fewer
    nodes or to read what a node is given, as a chat's try's reasons do."""
    reasons = [_message(f"builders-check.{reason}")
               for reason in ("busy", "keys-unread", "server-error", "not-the-nodes-code", "spec-not-run")]
    reasons.append(_message("builders-check.input-not-shown", inputs='"Load trees"'))
    for reason in reasons:
        for step in ("try again", "name fewer", "change values", "read what"):
            assert step not in reason.lower(), (step, reason)


def test_handed_code_is_the_nodes_code_when_its_text_or_its_json_is_the_same():
    """Clause 3: code handed to the check is the node's code on the canvas
    when its text is the same but for the spaces around it, or when it is
    the same JSON, a spec handed as text or as an object; any other code is
    not, so no run of the node stands for it."""
    from utk_curio.backend.app.agents.application import builders_check

    assert builders_check._same_code("  return input_0\n", "return input_0")
    assert builders_check._same_code({"mark": "bar"}, '{"mark": "bar"}')
    assert builders_check._same_code('{"mark":"bar"}', '{ "mark": "bar" }')
    assert not builders_check._same_code({"mark": "line"}, '{"mark": "bar"}')
    assert not builders_check._same_code("return input_1", "return input_0")
    assert not builders_check._same_code({"mark": "bar"}, "")


def test_the_checks_run_holds_first_rows_only_when_everyone_in_the_dataflow_may_see_them(
        client, people, sandbox, shown):
    """Clause 9 (B9): the check's reply is read by everyone in the dataflow.
    alice owns it: her check's run holds Grid's first rows. bob, an editor
    she invited, asks, and his check runs Grid as him: its run holds Grid's
    columns, their types, its row count and each column's empty values, and
    none of its rows."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    alices = _check(people, pid, "grid")["run"]["nodes"][0]["output"]
    bobs = _check(people, pid, "grid", asker=people.bob)["run"]["nodes"][0]["output"]

    assert [body["user_key"] for _node, body, _timeout in sandbox.runs] == [people.alice_key, people.bob_key]
    assert alices["sampleRows"][0] == {"tree": 1, "species": "elm"}
    assert "sampleRows" not in bobs
    assert bobs == {key: value for key, value in alices.items() if key != "sampleRows"}
    assert [column.get("empty") for column in bobs["columns"]] == [0, 0]


def test_a_failed_steps_tail_comes_to_the_check_with_the_askers_saved_keys_taken_out(client, people, sandbox, shown):
    """Grid reads a key alice saved and fails, printing it: the end of what
    it printed comes to the check with the key taken out."""
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    default_store().put(storage_key_for(people.alice), "weather", "weather.alice.example", ALICES_KEY, "query:key")
    pid = _dataflow(client, people, [
        _node("load", "return 'rows'"), _node("grid", 'key = curio_secret("weather")\nreturn input_0'),
    ], [_edge("load", "grid")])
    shown["load"] = "saved-load"
    sandbox.fails.add("grid")

    run = _check(people, pid, "grid")["run"]

    [grid] = run["nodes"]
    assert grid["status"] == "failed", run
    assert "«redacted:weather»" in grid["error"], grid
    assert ALICES_KEY not in json.dumps(run, ensure_ascii=False)

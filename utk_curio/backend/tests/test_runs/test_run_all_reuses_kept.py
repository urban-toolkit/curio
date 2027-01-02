"""A run reuses what its steps kept, as a dashboard visitor's step does
(dataflow audit step 6, step 9).

A dashboard viewer's step builds its key (``kept.step_call``,
``kept.call_key``), looks for an output kept under it (``kept.kept_output``)
and, when one is there, answers with it and runs nothing. The reused output
keeps its names, so the steps below it key the same and are reused too. The
owner's and an invited editor's runs on the server ask the same, of what any
of their runs kept of the same node, the node a Play is of and those of an
automatic run among them, unless the run is told to compute them again
(``fresh``: Shift+click on Run this node). A request of a run in the browser
asks it too, saying ``reuseKept``, that of someone who only has the
dataflow's link among them.

- two Run Alls with nothing changed: the second sends the sandbox no node run,
  keeps no new output, replaces none, writes no folder, and each of its steps
  hands on the first run's output, saying when that was made;
- a Run All after one node's code changed runs that node and the nodes below
  it, and reuses the ones above;
- 60 days on, a Run All of the owner's or an editor's reuses each node's last
  result, and runs only a node that changed since;
- a Play of a node nothing changed computes nothing, nor does an automatic run
  of named nodes, whose widget value set back shows that value's result; told
  to compute them again, each computes those nodes and reuses the ones above,
  and a Run All told so computes every node;
- a Run All of the owner's or of any editor's reuses what any of them ran, an
  editor's first one all of it, whoever has the dataset a node reads, one
  that comes with Curio among them, and the
  dataflow keeps one last result of each node; a result an editor made with a
  package of his own, which the owner lacks, is not what hers makes;
- a page left open keeps the result it shows when someone else runs its node
  again; once one is gone, a Play below it reads the node's last result, and
  one only the page's tab has is reused as it is;
- a Play told to compute again, on a copy, its owner's Duplicate or another
  account's Save a copy, runs its node alone, on the outputs the copy brought
  (``test_copies_bring_results.py`` has every other run of a copy);
- a reused output is saved as a run's is: a Save turned on since the first
  run, or a node played with other code in between and set back, whose
  reused output the dataflow saves again over the newer one, through the
  real record on outputs the store holds;
- an editor's key holds the owner's packages: once she installs one, his
  next Run All runs every node, while his reopen still shows his results;
- a reused step counts no node run and adds no runtime journal entry;
- a run that computes a node looks each output it reads up once, and one that
  reuses it, never;
- the key a step looks up is the key its run kept, for a node that reads a
  dataset, a layer group or a collection, a JavaScript node and an Autark
  node that only loads data; a collection's loader runs again once files of it
  are downloaded;
- ``/processPythonCode`` with ``reuseKept`` runs a node once and answers the
  second request, the owner's or an editor's, from what it kept; without it,
  it runs twice; with it, a
  replaced output is not reused, nor one past its 7 days that is not its
  node's last, and a JavaScript node that saves reuses no output its run did
  not save;
- the same request of someone who only has the link is answered from what the
  owner's or an editor's runs kept for whoever opens the dataflow, never from
  what a saved key or a dashboard visitor's run made, nor with a result whose
  rows name files their runs may not open, and changes nothing of
  which result the dataflow opens with; one that computes reads the shared
  catalog as any run of theirs does; and an Autark loader's is told by its
  document, since the page compiles that with a bundle of its own;
- an input that holds its value itself, as a Data Pool of several sources
  hands its layers on, keys none of it: a request with ``reuseKept`` runs
  its node again when the value changes, and a run on the server answers no
  such step from what was kept;
- a node's circles are keyed each by the output it reads, in its place: a
  request with ``reuseKept`` whose circles read x, y and y runs its node
  again after one whose circles read x, y and x; a circle that a Data Pool of
  x and y feeds is keyed by the list of the two;
- ``reset-db`` empties the kept outputs.

The sandbox is a fake behind ``node_exec.sandbox_request``: each run of a node
answers an artifact named after its node and its turn, as the store names
every run's output anew, and a node whose code says ``# derive`` first writes
a file in its run's folder, as a node that derives a frame does. The database
is a file (``test_runs/conftest.py``). Names main lacks are read inside the
tests, so the module imports there and each test fails on its own.
"""
from __future__ import annotations

import io
import json
import os
import re
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support.own_autark_package import OWN_AUTARK, hold_own_package
from utk_curio.backend.tests._support.result_copies import copied_by_name
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

CODE = "curio.builtin/python-computation"
JS = "curio.builtin/js-computation"
AUTARK = "curio.builtin/autk-grammar"
REPO = Path(__file__).resolve().parents[4]
#: The committed street survey: a collection every account's Data Catalog holds.
SURVEY = "data.curio.storage-survey"
TOKENS = {name: f"{name}-token-for-run-all-reuse" for name in ("bob", "dave")}
TREES = b"tree,species\n1,elm\n2,oak\n"
#: An Autark document that only loads data: Back Bay's roads.
ROADS = {"data": [{"type": "osm", "pbfFileUrl": "docs/examples/data/back_bay.osm.pbf",
                   "outputTableName": "table_osm", "autoLoadLayers": {"layers": ["surface", "roads"]}}]}
#: What names a node in the code the sandbox is sent, which carries no id.
NODE_MARK = re.compile(r"(?:#|//) node (\S+)")
CHAIN = ("load", "draw", "read")


class _Reply:
    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        yield json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass


class Sandbox:
    """Answers each ``/exec`` and ``/execJs`` with a new artifact named after
    the node and its turn, the store's name of that run's output, which is all
    its session made, and a copy of a result holds the same, unless that
    session was forgotten. An Autark node's load answers a layer list. A node
    whose code says ``# derive`` first writes a file in the run's folder
    (``media_dir``). Every node run is kept, in order (:meth:`sent`)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.runs: list[tuple[str, str]] = []
        self.bodies: dict = {}
        self.made: dict = {}
        self.forgotten: list = []
        self.other: list = []
        #: Whether a run writes its output to the store, as a real run does
        #: (the ``stored`` fixture), rather than only naming one.
        self.real = False

    def sent(self) -> list[str]:
        """The nodes sent to the sandbox to run, in order."""
        with self.lock:
            return [node for _path, node in self.runs]

    def __call__(self, method, path, **kwargs):
        if path not in ("/exec", "/execJs"):
            with self.lock:
                self.other.append(path)
            return _Reply({})
        body = json.loads(kwargs["data"])
        found = NODE_MARK.search(body["code"])
        node = found.group(1) if found else str(body.get("nodeType") or "").rsplit("/", 1)[-1]
        if "# derive" in body["code"] and body.get("media_dir"):
            folder = Path(body["media_dir"])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{node}.png").write_bytes(b"\x89PNG derived")
        with self.lock:
            self.runs.append((path, node))
            if self.real:
                import pandas as pd

                from utk_curio.backend.tests.test_datasets.computed_test_helpers import store_sandbox_artifact

                # Named by the clock, as every run's output is (``{ms}_{random}``).
                made = store_sandbox_artifact(pd.DataFrame({"node": [node], "turn": [len(self.runs)]}), node_id=node)
            else:
                made = f"art-{node}-{len(self.runs)}"
            self.made[body["session_id"]] = made
            self.bodies[node] = body
        data_type = "list" if path == "/execJs" and not found else "dataframe"
        return _Reply({"stdout": [f"ran {node}"], "stderr": "", "output": {"path": made, "dataType": data_type}})

    def sessions(self, method, path, **kwargs):
        if path.endswith("/copy"):
            with self.lock:
                return _Reply(copied_by_name(kwargs["data"], gone=self.forgotten))
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            with self.lock:
                return _Reply({"sessions": {s: {"bytes": 10, "ids": [self.made.get(s, "")]} for s in named}})
        with self.lock:
            self.forgotten.extend(named)
        return _Reply({"forgotten": len(named)})


@pytest.fixture()
def sandbox(monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import jobs, kept

    # Nothing is installed unless a test says so: the fake artifacts are not files.
    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    fake = Sandbox()
    monkeypatch.setattr(node_exec, "sandbox_request", fake)
    monkeypatch.setattr(kept, "sandbox_request", fake.sessions)
    yield fake
    jobs.REGISTRY.reset()


@pytest.fixture()
def stored(sandbox, tmp_curio, monkeypatch):
    """The fake sandbox with its runs' outputs written to the store, so a run
    installs and records them as a real run does. Asked for before the app."""
    from utk_curio.sandbox.util.db import release_connection

    release_connection()
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_curio / ".curio" / "data"))
    sandbox.real = True
    yield sandbox
    release_connection()


@pytest.fixture()
def saved(monkeypatch):
    """What a run installs in the Data Catalog (``auto_install_node_output``)
    and records in the dataflow (``record_node_outputs``): ``(node, artifact)``
    each, in order."""
    from utk_curio.backend.app.datasets.application import auto_install
    from utk_curio.backend.app.projects import services as project_services

    state = SimpleNamespace(installed=[], recorded=[])

    def install(**kwargs):
        state.installed.append((kwargs["node_id"], (kwargs.get("sandbox_output") or {}).get("path")))
        return {"status": "skipped", "nodeId": kwargs.get("node_id"), "reason": "the test's fake artifacts are not files"}

    def record(user, project_id, outputs, warnings=None, **_kwargs):
        state.recorded.extend((ref.node_id, ref.filename) for ref in outputs)
        return []

    monkeypatch.setattr(auto_install, "auto_install_node_output", install)
    monkeypatch.setattr(project_services, "record_node_outputs", record)
    return state


@pytest.fixture()
def counted(monkeypatch):
    """The measures the monitor's Usage tab counts from now on, by name."""
    from utk_curio.backend.app.monitor import usage

    keys: list[str] = []
    lock = threading.Lock()

    def record(key, *, ms, failed=False):
        with lock:
            keys.append(key)

    monkeypatch.setattr(usage, "record", record)
    return keys


def _account(db, username: str):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKENS[username]))
    db.session.commit()
    return user


@pytest.fixture()
def people(db, user_and_token):
    alice, alice_token = user_and_token
    return SimpleNamespace(
        alice=alice, bob=_account(db, "bob"), dave=_account(db, "dave"), tokens={"alice": alice_token, **TOKENS},
    )


def _node(node_id, body="return input_0", **fields):
    return {"id": node_id, "type": CODE, "content": f"# node {node_id}\n{body}", **fields}


def _edge(source, target, handle="in"):
    """An edge into *target*'s circle *handle* (``in``, ``in_1``, ...)."""
    edge_id = f"{source}-{target}" if handle == "in" else f"{source}-{target}-{handle}"
    return {"id": edge_id, "source": source, "target": target, "targetHandle": handle}


def _chain(draw="return input_0", **draw_fields):
    """load, then draw, which derives a file from what load gave it, then
    read, which reads draw's rows."""
    nodes = [_node("load", "return 1"), _node("draw", f"# derive\n{draw}", **draw_fields), _node("read")]
    return nodes, [_edge("load", "draw"), _edge("draw", "read")]


def _spec(nodes, edges, name):
    return {"dataflow": {"name": name, "nodes": list(nodes), "edges": list(edges)}}


def _create(client, token, nodes, edges=(), name="Reuse"):
    resp = client.post("/api/projects", data=json.dumps({
        "name": name, "spec": _spec(nodes, edges, name), "outputs": [],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _resave(client, token, project_id, nodes, edges=(), name="Reuse"):
    resp = client.put(f"/api/projects/{project_id}", data=json.dumps({
        "name": name, "spec": _spec(nodes, edges, name),
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def _alices(client, people, nodes, edges=()):
    """alice's dataflow of *nodes*, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    project_id = _create(client, people.tokens["alice"], nodes, edges)
    access.add_editor(people.alice, project_id, "bob")
    return project_id


def _run(client, token, project_id, **body) -> dict:
    """A run on the server of *project_id*, the whole dataflow unless *body*
    names a ``target`` or ``targets``, to its end: its record, with its steps."""
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

    resp = client.post(f"/api/projects/{project_id}/runs", data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code == 202, resp.get_data(as_text=True)
    run_id = resp.get_json()["id"]
    job = jobs.REGISTRY.get_job(run_id)
    assert job is not None, "no job holds the run"
    job.thread.join(timeout=60)
    assert not job.thread.is_alive(), "the run did not end"
    # End this thread's read, so it sees what the run's threads committed.
    db.session.rollback()
    record = client.get(f"/api/runs/{run_id}", headers=auth_headers(token))
    assert record.status_code == 200, record.get_data(as_text=True)
    return record.get_json()


def _steps(run) -> dict:
    return {step["nodeId"]: step for step in run["steps"]}


def _outputs(run) -> dict:
    return {node: step["outputPath"] for node, step in _steps(run).items()}


def _reused(run) -> dict:
    """``{node: when the output it reused was made}``, None for a step that ran."""
    return {node: step.get("reusedMadeAt") for node, step in _steps(run).items()}


def _kept(project_id) -> list:
    from utk_curio.backend.app.runs.models import KeptStepOutput

    return KeptStepOutput.query.filter_by(project_id=project_id).all()


def _made_at(entries) -> dict:
    """``{node: when its newest kept output was made}``, as a step's record says it."""
    from utk_curio.backend.app.runs.service import _iso

    newest: dict = {}
    for entry in sorted(entries, key=lambda e: e.created_at):
        newest[entry.node_id] = _iso(entry.created_at)
    return newest


def _folders() -> set:
    """Every run's folder there is, as the sweep lists them: its account and
    where it is in that account's media folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return set(media_dirs.run_folders())


def _open(client, token, project_id, *, shared=False) -> dict:
    """``{node: output}`` the canvas of *token* opens *project_id* with
    (``?results=last``): the owner's, or with *shared* an invited editor's,
    which opens the owner's dataflow through its shared route."""
    path = f"/api/projects/{project_id}/shared" if shared else f"/api/projects/{project_id}"
    resp = client.get(path, query_string={"results": "last"}, headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    outputs = resp.get_json()["outputs"]
    assert not [output["node_id"] for output in outputs if output.get("stale")], "a node opens out of date"
    return {output["node_id"]: output["filename"] for output in outputs}


# ---------------------------------------------------------------------------
# A run reuses; the nodes it is told to compute again run
# ---------------------------------------------------------------------------

def test_a_second_run_all_with_nothing_changed_runs_nothing_and_keeps_nothing_new(client, user_and_token, sandbox):
    _user, token = user_and_token
    project_id = _create(client, token, *_chain())
    first = _run(client, token, project_id)
    assert sandbox.sent() == list(CHAIN)
    assert first["status"] == "succeeded", first
    kept_first = {(entry.id, entry.node_id, entry.output_path) for entry in _kept(project_id)}
    folders = _folders()
    assert len(folders) == 1, f"draw's run derived into a folder of its own: {folders}"

    second = _run(client, token, project_id)

    assert sandbox.sent() == list(CHAIN), "the second Run All sent the sandbox a node run"
    assert second["status"] == "succeeded", second
    assert {node: step["status"] for node, step in _steps(second).items()} == {node: "ok" for node in CHAIN}
    assert _outputs(second) == _outputs(first), "the second Run All handed on other outputs than the first's"
    entries = _kept(project_id)
    assert {(entry.id, entry.node_id, entry.output_path) for entry in entries} == kept_first, (
        "the second Run All kept outputs of its own"
    )
    assert [entry.node_id for entry in entries if entry.replaced_at is not None] == []
    assert _folders() == folders, "the second Run All wrote a folder"
    assert _reused(second) == _made_at(entries), "a reused step does not say when the output it reused was made"
    assert all(not step.get("stdoutTail") for step in second["steps"]), "a reused step printed logs"


def test_a_run_all_after_one_nodes_code_changed_runs_it_and_the_nodes_below_and_reuses_those_above(
    client, user_and_token, sandbox,
):
    _user, token = user_and_token
    project_id = _create(client, token, *_chain())
    first = _run(client, token, project_id)
    _resave(client, token, project_id, *_chain("# drawn in blue now\nreturn input_0"))

    second = _run(client, token, project_id)

    assert sandbox.sent() == [*CHAIN, "draw", "read"], "the Run All did not run exactly the changed node and below"
    assert _outputs(second)["load"] == _outputs(first)["load"]
    assert _reused(second)["load"] is not None
    for node in ("draw", "read"):
        assert _outputs(second)[node] != _outputs(first)[node], node
        assert _reused(second)[node] is None, node


@pytest.mark.parametrize("who", ["alice", "bob"], ids=["owner", "editor"])
def test_a_run_all_reuses_each_nodes_last_result_however_old_it_is(client, people, sandbox, monkeypatch, who):
    """guard, the owner's rule: what did not change is reused, and a node's
    last result is kept while the dataflow has the node. 60 days on, a Run All
    runs nothing, and once the last node's code changed it runs that node
    alone, on the result the node above it was left with."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    token = people.tokens[who]
    nodes, edges = _chain()
    project_id = _alices(client, people, nodes, edges)
    first = _outputs(_run(client, token, project_id))
    later = naive_utc_now() + timedelta(days=60)
    monkeypatch.setattr(kept, "naive_utc_now", lambda: later)
    assert kept.prune() == 0

    assert _outputs(_run(client, token, project_id)) == first
    assert sandbox.sent() == list(CHAIN), "a Run All ran a node again for its result's age alone"

    _resave(client, people.tokens["alice"], project_id, [*nodes[:2], _node("read", "return input_0 * 2")], edges)
    changed = _outputs(_run(client, token, project_id))

    assert sandbox.sent() == [*CHAIN, "read"]
    assert sandbox.bodies["read"]["file_path"] == first["draw"]
    assert {node: changed[node] for node in ("load", "draw")} == {node: first[node] for node in ("load", "draw")}
    assert changed["read"] != first["read"]


@pytest.mark.parametrize("who", ["alice", "bob"], ids=["owner", "editor"])
@pytest.mark.parametrize("asked", [{"target": "read"}, {"targets": ["read"]}], ids=["play", "automatic-run"])
def test_a_play_of_a_node_nothing_changed_uses_its_result(client, people, sandbox, asked, who):
    """The owner's rule of 2026-12-24: every run uses the stored results, the
    node it is asked for among them."""
    project_id = _alices(client, people, *_chain())
    first = _run(client, people.tokens["alice"], project_id)

    asked_run = _run(client, people.tokens[who], project_id, **asked)

    assert sandbox.sent() == list(CHAIN), "the run computed a node nothing changed"
    assert asked_run["status"] == "succeeded", asked_run
    assert _outputs(asked_run) == _outputs(first) and all(_reused(asked_run).values()), asked_run


def _with_a_widget(value):
    """load returns the value of its widget n, and read reads it."""
    widget = {"name": "n", "type": "number", "default": 1, "value": value}
    return [_node("load", "return [!! n !!]", metadata={"widgets": [widget]}), _node("read")], [_edge("load", "read")]


def test_an_automatic_run_on_a_value_used_before_shows_that_values_results(client, user_and_token, sandbox):
    """A slider moved and moved back: the nodes its change made stale are
    asked for each time, and the second time nothing is computed."""
    _user, token = user_and_token
    project_id = _create(client, token, *_with_a_widget(1))
    first = _outputs(_run(client, token, project_id))
    _resave(client, token, project_id, *_with_a_widget(2))
    moved = _outputs(_run(client, token, project_id, targets=["load", "read"]))
    assert sandbox.sent() == ["load", "read"] * 2 and not set(moved.values()) & set(first.values()), moved
    _resave(client, token, project_id, *_with_a_widget(1))

    back = _run(client, token, project_id, targets=["load", "read"])

    assert sandbox.sent() == ["load", "read"] * 2, "the run computed again what the value had made"
    assert _outputs(back) == first and all(_reused(back).values()), back


@pytest.mark.parametrize("asked", [{"target": "read"}, {"targets": ["read"]}], ids=["play", "automatic-run"])
def test_the_node_a_run_is_told_to_compute_again_runs_and_the_nodes_above_it_reuse(client, user_and_token, sandbox, asked):
    """Told so (``fresh``: Shift+click on Run this node), a run computes the
    node it is asked for though its key holds an output: that is how a node
    that reads what its key cannot see gets a fresh result. The nodes above
    it, which the run needs and the canvas sent no output of, reuse what was
    kept."""
    _user, token = user_and_token
    project_id = _create(client, token, *_chain())
    first = _run(client, token, project_id)

    asked_run = _run(client, token, project_id, **asked, fresh=True)

    assert sandbox.sent() == [*CHAIN, "read"], "the run did not run exactly the node it was asked for"
    assert _outputs(asked_run)["read"] != _outputs(first)["read"]
    assert _reused(asked_run)["read"] is None
    assert {node: _outputs(asked_run)[node] for node in ("load", "draw")} == {
        node: _outputs(first)[node] for node in ("load", "draw")
    }
    assert all(_reused(asked_run)[node] for node in ("load", "draw"))


def test_a_run_all_told_to_compute_again_runs_every_node(client, user_and_token, sandbox):
    """``curio dataflow run <folder> --fresh``: with no node named, all of them."""
    _user, token = user_and_token
    project_id = _create(client, token, *_chain())
    first = _outputs(_run(client, token, project_id))

    again = _run(client, token, project_id, fresh=True)

    assert sandbox.sent() == [*CHAIN, *CHAIN]
    assert not set(_outputs(again).values()) & set(first.values()) and not any(_reused(again).values()), again


def test_a_rerun_by_someone_else_leaves_the_result_a_page_is_open_on(client, people, sandbox):
    """bob computes load again with nothing changed. The sweeps of the hours
    after leave the result alice's run made, which the pages opened before
    his run show. Her own rerun takes her own result's place."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    alice, bob = people.tokens["alice"], people.tokens["bob"]
    project_id = _alices(client, people, *_chain())

    def left_hours_later() -> set:
        kept.prune(naive_utc_now() + timedelta(hours=2))
        return {entry.output_path for entry in _kept(project_id) if entry.node_id == "load"}

    hers = _outputs(_run(client, alice, project_id))["load"]
    his = _outputs(_run(client, bob, project_id, target="load", fresh=True))["load"]
    assert left_hours_later() == {hers, his}, "bob's rerun took alice's result from the pages open on it"

    hers_again = _outputs(_run(client, alice, project_id, target="load", fresh=True))["load"]
    assert left_hours_later() == {his, hers_again}


@pytest.mark.parametrize("who, pooled", [
    ("alice", lambda shown: shown),
    ("bob", lambda shown: shown),
    ("alice", lambda shown: {"dataType": "outputs", "data": [
        {"dataType": "raster", "data": "/srv/curio/dem.tif", "artifact": shown["path"]},
    ]}),
    ("alice", lambda shown: {
        "dataType": "dataframe", "data": {"station": ["Howard"]},
        "noRows": [{"at": 0, "tab": {"dataType": "dataframe", "data": {"station": []}, "filename": shown["path"]}}],
    }),
], ids=["owner", "editor", "a-raster-the-pool-holds", "a-table-with-no-rows-beside-the-pools-tab"])
def test_a_play_on_a_page_whose_result_is_gone_reads_the_nodes_last_one(
    client, people, sandbox, monkeypatch, who, pooled,
):
    """The page opened on a result past its 7 days. dave ran its node again
    since, so a sweep dropped it. A play of a node below, which reads it
    through a pool, by its name, as a raster the pool holds or as a table with
    no rows it names beside its tab, runs that node alone, on the last result."""
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    opened = naive_utc_now()

    def days_on(days, hours=0):
        monkeypatch.setattr(kept, "naive_utc_now", lambda: opened + timedelta(days=days, hours=hours))

    monkeypatch.setattr(sandbox_artifacts, "readable", lambda reads, sessions=(): set())
    project_id = _alices(
        client, people,
        [_node("load", "return 1"), _node("pool", "", type="curio.builtin/data-pool"), _node("read")],
        [_edge("load", "pool"), _edge("pool", "read")],
    )
    access.add_editor(people.alice, project_id, "dave")
    shown = {"path": _outputs(_run(client, people.tokens[who], project_id))["load"], "dataType": "dataframe"}
    days_on(8)
    last = _outputs(_run(client, people.tokens["dave"], project_id, target="load", fresh=True))["load"]
    days_on(8, hours=2)
    kept.prune()
    assert shown["path"] not in {entry.output_path for entry in _kept(project_id)}
    ran = len(sandbox.sent())

    played = _run(client, people.tokens[who], project_id, target="read", reuse={"load": shown, "pool": pooled(shown)})

    assert sandbox.bodies["read"]["file_path"] == last, "the play read a result that is gone"
    assert sandbox.sent()[ran:] == ["read"], "the play ran a node whose last result the dataflow keeps"
    assert _reused(played)["load"], played


def test_a_play_reads_the_output_its_tab_alone_has_though_the_dataflow_keeps_another(
    client, user_and_token, sandbox, monkeypatch,
):
    """guard: a run on an input that holds its value itself is not kept, so
    the tab that ran it alone reads what it made. A play below reuses it."""
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts

    _user, token = user_and_token
    project_id = _create(client, token, *_chain())
    _run(client, token, project_id)
    monkeypatch.setattr(sandbox_artifacts, "readable", lambda reads, sessions=(): {
        name for name, session in reads.items() if session == token
    })

    _run(client, token, project_id, target="draw", reuse={"load": {"path": "art-of-the-tab", "dataType": "dataframe"}})

    assert sandbox.bodies["draw"]["file_path"] == "art-of-the-tab"
    assert sandbox.sent() == [*CHAIN, "draw"]


def test_a_run_all_reuses_what_any_member_of_the_dataflow_ran(client, people, sandbox, monkeypatch):
    """guard, the owner's rule: a dataflow has one set of results. An editor's
    first Run All runs nothing alice ran, what he ran serves hers and that of
    an editor invited since, and past the days one result of each node is
    left, the last, whoever ran it."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    alice, bob, dave = (people.tokens[who] for who in ("alice", "bob", "dave"))
    project_id = _alices(client, people, *_chain())
    hers = _run(client, alice, project_id)

    bobs = _run(client, bob, project_id)

    assert sandbox.sent() == list(CHAIN), "bob's first Run All ran again what alice's run kept"
    assert _outputs(bobs) == _outputs(hers) and all(_reused(bobs).values()), bobs

    _resave(client, alice, project_id, *_chain("# drawn in blue now\nreturn input_0"))
    his = _outputs(_run(client, bob, project_id))
    access.add_editor(people.alice, project_id, "dave")
    assert [_outputs(_run(client, token, project_id)) for token in (alice, dave, bob)] == [his, his, his]
    assert sandbox.sent() == [*CHAIN, "draw", "read"], "a Run All ran again what another member's run kept"
    assert his["load"] == _outputs(hers)["load"]

    later = naive_utc_now() + timedelta(days=60)
    monkeypatch.setattr(kept, "naive_utc_now", lambda: later)
    kept.prune()
    assert sorted((entry.node_id, entry.output_path) for entry in _kept(project_id)) == sorted(his.items())
    assert _outputs(_run(client, dave, project_id)) == his
    assert sandbox.sent() == [*CHAIN, "draw", "read"]


@pytest.mark.parametrize("runner, others", [("alice", ("bob", "dave")), ("bob", ("alice", "dave"))],
                         ids=["the-owners", "an-editors"])
def test_a_run_all_reuses_a_result_whoever_has_the_dataset_it_was_made_from(client, people, sandbox, runner, others):
    """guard: the dataflow does not list the dataset, so only its runner finds
    it. Everyone else's Run All still knows that nothing changed, and that
    something did once the dataset holds other rows."""
    from utk_curio.backend.app.projects import access

    def imports(rows: bytes) -> str:
        resp = client.post(
            "/api/datasets/import", headers={"Authorization": f"Bearer {people.tokens[runner]}"},
            data={"file": (io.BytesIO(rows), "trees.csv")}, content_type="multipart/form-data",
        )
        assert resp.status_code == 201, resp.get_data(as_text=True)
        return resp.get_json()["id"]

    trees = imports(TREES)
    project_id = _alices(client, people, [_node("step", f'trees = curio_load_data("{trees}")\nreturn trees')])
    access.add_editor(people.alice, project_id, "dave")
    first = _run(client, people.tokens[runner], project_id)
    assert set(sandbox.bodies["step"]["dataset_paths"]) == {trees}, "the first run did not read the dataset"

    for who in others:
        again = _run(client, people.tokens[who], project_id)
        assert _outputs(again) == _outputs(first) and _reused(again)["step"], (who, again)
    assert sandbox.sent() == ["step"], "a Run All ran a node again for a dataset only its runner has"

    Path(sandbox.bodies["step"]["dataset_paths"][trees]).write_bytes(TREES + b"3,ash\n")
    changed = _run(client, people.tokens[others[0]], project_id)
    assert sandbox.sent() == ["step", "step"], "a Run All reused a result of rows the dataset no longer holds"
    assert _reused(changed)["step"] is None


@pytest.mark.parametrize("first, second", [("alice", "bob"), ("bob", "alice")], ids=["an-editors-second", "the-owners-second"])
def test_a_run_all_reuses_a_result_made_from_a_dataset_that_comes_with_curio(client, people, sandbox, first, second):
    """guard: alice added the dataset to her dataflow, so her account holds a
    copy of it, older than the file that comes with Curio once Curio is
    updated. Her runs and bob's read the one that comes with Curio."""
    from utk_curio.backend.app.common.user_storage import users_base

    areas = "data.cityofchicago.neighborhoods"
    project_id = _alices(client, people, [_node("step", f'areas = curio_load_data("{areas}")\nreturn areas')])
    _listed(client, people.tokens["alice"], project_id, areas)
    [copy] = (users_base() / str(people.alice.id) / "datasets" / f"{areas}@1" / "data").glob("*.geojson")
    os.utime(copy, (0, 0))

    made = _run(client, people.tokens[first], project_id)
    again = _run(client, people.tokens[second], project_id)

    assert sandbox.sent() == ["step"], "a Run All ran a node again for a dataset that comes with Curio"
    assert _outputs(again) == _outputs(made) and _reused(again)["step"], again


@pytest.mark.parametrize("copied_by", ["alice", "bob"], ids=["duplicate", "another-accounts-copy"])
def test_a_play_on_a_copy_runs_its_node_alone_on_the_outputs_the_copy_brought(stored, client, people, copied_by):
    """A copy brings the outputs its dataflow saved, so the canvas that opens
    it hands a play those of the nodes above, and none of them runs again."""
    nodes, edges = _chain()
    project_id = _create(
        client, people.tokens["alice"], [{**node, "saveOutputDataset": True} for node in nodes], edges,
    )
    made = _outputs(_run(client, people.tokens["alice"], project_id))
    token = people.tokens[copied_by]
    if copied_by == "alice":
        copy = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(token))
    else:
        shown = client.get(f"/api/projects/{project_id}/shared", headers=auth_headers(token)).get_json()
        copy = client.post("/api/projects", data=json.dumps({
            "name": "Reuse (copy)", "spec": shown["spec"], "outputs": shown["outputs"], "copy_of": project_id,
        }), headers=auth_headers(token))
    assert copy.status_code == 201, copy.get_data(as_text=True)
    copy_id = copy.get_json()["id"]
    opened = _open(client, token, copy_id)
    assert opened == made

    played = _run(client, token, copy_id, target="read", fresh=True, reuse={
        node: {"path": opened[node], "dataType": "dataframe"} for node in ("load", "draw")
    })

    assert played["status"] == "succeeded", played
    assert stored.sent() == [*CHAIN, "read"], "the play ran a node whose output the copy brought"
    assert stored.bodies["read"]["file_path"] == made["draw"]


# ---------------------------------------------------------------------------
# A reused output is saved as a run's is
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("asked", [{}, {"target": "draw"}], ids=["run-all", "play"])
def test_a_reused_output_whose_save_was_turned_on_since_is_installed_and_recorded(
    client, user_and_token, sandbox, saved, asked,
):
    _user, token = user_and_token
    project_id = _create(client, token, *_chain())
    first = _outputs(_run(client, token, project_id))
    assert "draw" not in {node for node, _artifact in saved.recorded}
    _resave(client, token, project_id, *_chain(saveOutputDataset=True))

    _run(client, token, project_id, **asked)

    assert sandbox.sent() == list(CHAIN), "the run computed draw again for its Save"
    assert ("draw", first["draw"]) in saved.recorded, f"draw's reused output was not recorded: {saved.recorded}"
    assert ("draw", first["draw"]) in saved.installed, f"draw's reused output was not installed: {saved.installed}"


def test_a_node_played_with_other_code_then_set_back_saves_the_output_its_first_run_kept(
    client, user_and_token, sandbox, saved,
):
    _user, token = user_and_token
    project_id = _create(client, token, *_chain(saveOutputDataset=True))
    first = _outputs(_run(client, token, project_id))
    _resave(client, token, project_id, *_chain("# in blue\nreturn input_0", saveOutputDataset=True))
    _run(client, token, project_id, target="draw")
    _resave(client, token, project_id, *_chain(saveOutputDataset=True))

    back = _run(client, token, project_id)

    assert sandbox.sent() == [*CHAIN, "draw"], "the Run All after draw's code was set back ran a node"
    assert _outputs(back) == first
    drawn = [artifact for node, artifact in saved.recorded if node == "draw"]
    assert drawn[-1] == first["draw"], f"the dataflow saved {drawn[-1]!r}, not the output draw shows"


def _edit_code(user, project_id, node_id, content):
    """*node_id*'s code set to *content* as a canvas edits it, in the
    dataflow's doc, with no save: its saved output stays on record."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    ukey = _user_dir_key(user)
    spec = dataflow_docs.live(ukey, project_id)
    for node in spec["dataflow"]["nodes"]:
        if node["id"] == node_id:
            node["content"] = content
    dataflow_docs.write(ukey, project_id, spec, dataflow_docs.person(ukey, "edit"))


def _saved(client, token, project_id) -> dict:
    """``{node: output}`` the dataflow's saved outputs, as a load without its
    last results gives them."""
    resp = client.get(f"/api/projects/{project_id}", headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {output["node_id"]: output["filename"] for output in resp.get_json()["outputs"]}


def test_a_reused_output_is_the_dataflows_saved_output_again_after_a_newer_one(stored, client, user_and_token):
    """Through the real record, on outputs the store holds: a played with
    other code saves the newer output; set back, a Run All reuses the first
    run's, and the dataflow saves that one again, though its artifact is the
    older (``services._last_ran``; ``test_saved_outputs_follow_the_last_run.py``
    has a node only a browser runs)."""
    user, token = user_and_token
    project_id = _create(client, token, [_node("a", "return 1", saveOutputDataset=True)])
    first = _outputs(_run(client, token, project_id))["a"]
    assert _saved(client, token, project_id) == {"a": first}
    _edit_code(user, project_id, "a", "# node a\n# in blue\nreturn 1")
    played = _outputs(_run(client, token, project_id, target="a"))["a"]
    assert played != first and _saved(client, token, project_id) == {"a": played}
    _edit_code(user, project_id, "a", "# node a\nreturn 1")

    back = _run(client, token, project_id)

    assert _outputs(back)["a"] == first and _reused(back)["a"], back
    assert _saved(client, token, project_id) == {"a": first}, (
        "the dataflow kept the played output as saved, not the reused one its node shows"
    )


# ---------------------------------------------------------------------------
# An editor's key holds the owner's packages
# ---------------------------------------------------------------------------

def _install_a_package(user) -> None:
    """A package of *user*'s own, as an install leaves it in her store."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    folder = user_packages_dir(_user_dir_key(user)) / "test.run-all-tools@1"
    (folder / "sources").mkdir(parents=True, exist_ok=True)
    (folder / "sources" / "depth.py").write_text("return 1\n", encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({
        "id": "test.run-all-tools", "version": "1.0.0", "name": "Run All tools", "publisher": "Test",
        "license": "MIT", "compatibility": {"major": 1}, "dependencies": {"packages": {}, "python": {}, "js": {}},
        "templates": [{
            "id": "depth", "label": "Depth", "category": "computation", "engine": "python", "editor": "code",
            "behavior": "code", "hasCode": True, "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}], "source": "sources/depth.py",
        }],
    }), encoding="utf-8")


def test_an_editors_key_holds_the_owners_packages(client, people, sandbox):
    """bob's runs use alice's packages for her dataflow's nodes, so what his
    runs kept is keyed by her store too: once she installs a package, his next
    Run All runs every node. His reopen still shows his results, which a
    package no node uses changes nothing of."""
    project_id = _alices(client, people, *_chain())
    bob = people.tokens["bob"]
    _run(client, bob, project_id)
    second = _run(client, bob, project_id)
    assert sandbox.sent() == list(CHAIN), "bob's second Run All ran again what his first kept"
    assert _open(client, bob, project_id, shared=True) == _outputs(second)

    _install_a_package(people.alice)

    assert _open(client, bob, project_id, shared=True) == _outputs(second), (
        "bob's reopen hides results alice's package changed nothing of"
    )
    _run(client, bob, project_id)
    assert sandbox.sent() == [*CHAIN, *CHAIN], "bob's Run All after alice's install reused what her old packages made"


def test_what_an_editor_made_with_a_package_the_owner_lacks_is_shown_to_her_and_not_reused(client, people, sandbox):
    """guard: his run takes a package the dataflow does not use from his own
    store, so its key holds that package. alice opens with what he made, and
    her Run All, which has no such package, runs the node. Once she has the
    same one, what either of them ran serves the other."""
    alice, bob = people.tokens["alice"], people.tokens["bob"]
    project_id = _alices(client, people, [_node("step", "# calls test.run-all-tools\nreturn 1")])
    _install_a_package(people.bob)
    his = _outputs(_run(client, bob, project_id))
    assert _open(client, alice, project_id) == his

    hers = _outputs(_run(client, alice, project_id))

    assert sandbox.sent() == ["step", "step"], "alice's Run All reused what a package she lacks made"
    assert (_outputs(_run(client, bob, project_id)), _outputs(_run(client, alice, project_id))) == (his, hers)
    assert sandbox.sent() == ["step", "step"]

    _install_a_package(people.alice)
    now = _outputs(_run(client, bob, project_id))
    assert _outputs(_run(client, alice, project_id)) == now
    assert sandbox.sent() == ["step"] * 3, "with one package in both stores, each ran what the other's run kept"


# ---------------------------------------------------------------------------
# A reused step is no node run
# ---------------------------------------------------------------------------

def test_a_reused_step_counts_no_node_run_and_adds_no_journal_entry(client, user_and_token, sandbox, counted):
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    project_id = _create(client, token, *_chain())
    _run(client, token, project_id)
    assert counted.count("node.python") == 3 and counted.count("run") == 1, counted

    def seqs():
        return {node: (runtime_journal.read_record(_user_dir_key(user), project_id, node) or {}).get("executionSeq")
                for node in CHAIN}

    before = seqs()
    assert all(before.values()), before

    _run(client, token, project_id)

    assert counted.count("node.python") == 3, f"the reused steps counted as node runs: {counted}"
    assert counted.count("run") == 2, counted
    assert seqs() == before, "a reused step added a runtime journal entry"


def test_a_node_that_computes_has_each_output_it_reads_looked_up_once(client, user_and_token, sandbox, monkeypatch):
    """The one entry says where it is, whether it holds several outputs and
    what made it: a Run All of many small nodes waits on the database no more
    than that, and one that reuses them all looks none up."""
    from utk_curio.backend.app.runs import kept

    _user, token = user_and_token
    project_id = _create(client, token, *_chain())
    looked_up, entry_of = [], kept.dataflow_entry

    def dataflow_entry(project_id, name, member=None):
        looked_up.append((name, member))
        return entry_of(project_id, name, member)

    monkeypatch.setattr(kept, "dataflow_entry", dataflow_entry)
    made = _outputs(_run(client, token, project_id))
    assert looked_up == [(made["load"], kept.OWNER_ONLY), (made["draw"], kept.OWNER_ONLY)]
    looked_up.clear()

    _run(client, token, project_id)

    assert sandbox.sent() == list(CHAIN) and looked_up == []


# ---------------------------------------------------------------------------
# The key a step looks up is the key its run kept
# ---------------------------------------------------------------------------

def _listed(client, token, project_id, dataset_id):
    resp = client.post(f"/api/dataflows/{project_id}/datasets/install",
                       data=json.dumps({"datasetId": dataset_id}), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def _a_dataset(client, token, tmp_path, monkeypatch):
    imported = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(TREES), "trees.csv")}, content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)
    trees = imported.get_json()["id"]
    return _node("step", f'trees = curio_load_data("{trees}")\nreturn trees'), trees


def _a_layer_group(client, token, tmp_path, monkeypatch):
    from utk_curio.backend.tests.test_datasets.test_layer_group_execution import _imported_group

    group_id, _layers = _imported_group(client, token, tmp_path, monkeypatch)
    return _node("step", f'layers = curio_load_data("{group_id}")\nreturn layers'), None


def _a_collection(client, token, tmp_path, monkeypatch):
    from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage

    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(REPO / "discovery"))
    return _node("step", f'rows = curio_load_collection("{SURVEY}")\nreturn rows'), None


def _a_javascript_node(client, token, tmp_path, monkeypatch):
    return {"id": "step", "type": JS, "content": "// node step\nreturn 1;"}, None


def _an_autark_load(client, token, tmp_path, monkeypatch):
    return {"id": "step", "type": AUTARK, "content": json.dumps(ROADS)}, None


@pytest.mark.parametrize("make", [_a_dataset, _a_layer_group, _a_collection, _a_javascript_node, _an_autark_load],
                         ids=["dataset", "layer-group", "collection", "javascript", "autark-load"])
def test_the_key_a_step_looks_up_is_the_key_its_run_kept(client, user_and_token, sandbox, tmp_path, monkeypatch, make):
    """Each kind of step whose key is built from something else than its code
    and its inputs: a key that did not match would only make it run again,
    which no other test would see."""
    _user, token = user_and_token
    node, dataset_id = make(client, token, tmp_path, monkeypatch)
    project_id = _create(client, token, [node])
    if dataset_id:
        _listed(client, token, project_id, dataset_id)
    first = _run(client, token, project_id)
    assert _steps(first)["step"]["status"] == "ok", first
    assert len(sandbox.sent()) == 1, sandbox.sent()

    second = _run(client, token, project_id)

    assert len(sandbox.sent()) == 1, "the second Run All ran the step again: the key it looked up is not the key kept"
    assert _outputs(second) == _outputs(first)
    assert _reused(second)["step"] is not None


@pytest.mark.parametrize("asked", [{}, {"target": "step"}], ids=["run-all", "run-this-node"])
def test_a_loader_computes_again_once_its_collections_files_are_downloaded(
    client, user_and_token, sandbox, tmp_path, monkeypatch, asked,
):
    """Its rows named none of them until then. A file still on its way, or a
    second run after the download, changes nothing."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    user, token = user_and_token
    node, _ = _a_collection(client, token, tmp_path, monkeypatch)
    project_id = _create(client, token, [node])
    _run(client, token, project_id)
    coming = media_dirs.media_work_root(str(user.id)) / "objects" / SURVEY / "photo.jpg.part"
    coming.parent.mkdir(parents=True, exist_ok=True)
    coming.write_bytes(b"half a photo")
    _run(client, token, project_id, **asked)
    assert sandbox.sent() == ["step"]

    coming.rename(coming.with_suffix(""))
    for _again in range(2):
        _run(client, token, project_id, **asked)
        assert sandbox.sent() == ["step", "step"], "the loader's rows do not name the files downloaded since"


# ---------------------------------------------------------------------------
# A request of a run in the browser
# ---------------------------------------------------------------------------

def _post(client, token, project_id, *, reuse, path="/processPythonCode", save=False, code=None, input_ref="",
          slots=None):
    python = path == "/processPythonCode"
    body = {
        "code": code or ("    # node a\n    return 1\n" if python else "// node a\nreturn 1;"),
        "nodeType": f"{CODE}@1" if python else f"{JS}@1", "nodeId": "a", "dataflowId": project_id,
        "input": input_ref, "saveOutputDataset": save,
    }
    if slots is not None:
        body["inputSlots"] = list(slots)
    if reuse:
        body["reuseKept"] = True
    resp = client.post(path, data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


@pytest.mark.parametrize("first_by, second_by", [("alice", "alice"), ("alice", "bob"), ("bob", "alice")],
                         ids=["her-own", "an-editors-second", "the-owners-second"])
def test_a_request_that_may_reuse_runs_its_node_once_and_answers_the_second_from_what_it_kept(
    client, people, sandbox, counted, first_by, second_by,
):
    project_id = _alices(client, people, [_node("a", "return 1")])
    first = _post(client, people.tokens[first_by], project_id, reuse=True)

    second = _post(client, people.tokens[second_by], project_id, reuse=True)

    assert sandbox.sent() == ["a"], "the request that may reuse ran its node again"
    assert second["output"]["path"] == first["output"]["path"]
    assert (second.get("reused") or {}).get("madeAt"), second
    assert second["stdout"] == [] and second["stderr"] == ""
    assert counted.count("node.python") == 1, counted


def _last_used(project_id) -> dict:
    """``{output: when it was last used}`` of what *project_id* keeps, read anew."""
    from utk_curio.backend.extensions import db

    db.session.rollback()
    return {entry.output_path: entry.used_at for entry in _kept(project_id)}


@pytest.mark.parametrize("ran_by, saves", [("alice", False), ("bob", False), ("alice", True)],
                         ids=["the-owners", "an-editors", "the-owners-of-a-node-that-saves"])
def test_someone_who_only_has_the_link_uses_the_dataflows_result(client, people, sandbox, counted, ran_by, saves):
    """What the page shows them is what their runs use. Their run leaves it as
    it was found, so it never decides what the dataflow opens with, and saves
    nothing in their Data Catalog, as before."""
    project_id = _alices(client, people, [_node("a", "return 1")])
    made = _outputs(_run(client, people.tokens[ran_by], project_id))["a"]
    before = _last_used(project_id)

    shown = _post(client, people.tokens["dave"], project_id, reuse=True, save=saves)

    assert sandbox.sent() == ["a"], "a run by its link computed a node nothing changed"
    assert shown["output"]["path"] == made and (shown.get("reused") or {}).get("madeAt"), shown
    assert shown["installedDataset"] is None, shown
    assert counted.count("node.python") == 1, counted
    assert _last_used(project_id) == before, "their run changed which result the dataflow keeps as its last"


def test_a_run_by_the_link_computes_what_changed_since_the_dataflow_last_ran(client, people, sandbox):
    """alice changed the node and has not run it: dave's run computes it, in
    his own tab alone, so hers computes it too. On the code she used before,
    his run shows that code's result."""
    alice, dave = people.tokens["alice"], people.tokens["dave"]
    project_id = _alices(client, people, [_node("a", "return 1")])
    first = _outputs(_run(client, alice, project_id))["a"]
    _resave(client, alice, project_id, [_node("a", "return 2")])

    his = _post(client, dave, project_id, reuse=True, code="    # node a\n    return 2\n")

    assert sandbox.sent() == ["a", "a"] and not his.get("reused"), his
    last = _outputs(_run(client, alice, project_id))["a"]
    assert sandbox.sent() == ["a", "a", "a"] and last != his["output"]["path"]
    before = _last_used(project_id)
    assert _post(client, dave, project_id, reuse=True)["output"]["path"] == first
    assert sandbox.sent() == ["a", "a", "a"]
    assert _last_used(project_id) == before and _open(client, alice, project_id) == {"a": last}


#: The code the page posts of an Autark loader: its own bundle compiles the
#: document, so the text is never the one the server's compiler gives.
PAGES_CODE = "const a=[];return a"


def _load(client, token, project_id, document, node_type=AUTARK, **sent):
    """A run of the Autark loader ``a`` in the page, on the canvas of someone
    who only has the dataflow's link (``runDataInBackend``). *sent* is the rest
    of the request, over what the canvas sends of one that reads no input."""
    resp = client.post("/processJavaScriptCode", data=json.dumps({
        "code": PAGES_CODE, "loads": document, "nodeType": node_type, "nodeId": "a", "dataflowId": project_id,
        "input": "", "inputTypes": [], "saveOutputDataset": False, "reuseKept": True, **sent,
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


@pytest.mark.parametrize("node_type", [AUTARK, OWN_AUTARK], ids=["curios-own", "of-the-owners-package"])
def test_a_run_by_the_link_shows_the_result_of_an_autark_loader_nothing_changed_in(client, people, sandbox, node_type):
    """The request names the document as well, which the server compiles
    itself, as it does for the dataflow's own runs."""
    hold_own_package(people.alice)
    document = json.dumps(ROADS)
    project_id = _alices(client, people, [{"id": "a", "type": node_type, "content": document}])
    made = _outputs(_run(client, people.tokens["alice"], project_id))["a"]
    assert len(sandbox.sent()) == 1, sandbox.sent()

    # The same document laid out otherwise loads the same.
    for text in (document, json.dumps(ROADS, indent=2)):
        shown = _load(client, people.tokens["dave"], project_id, text, node_type)
        assert len(sandbox.sent()) == 1, "a run by its link loaded a document nothing changed in"
        assert shown["output"]["path"] == made and (shown.get("reused") or {}).get("madeAt"), shown


def test_a_run_by_the_link_shows_the_result_of_an_autark_loader_of_two_circles(client, people, sandbox):
    """The request says how many circles the node has, which the code its
    document compiles to goes by."""
    document = json.dumps({"data": [
        {"type": "nearby", "dataRef": "input_0", "joinDataRef": "input_1", "distance": 50, "sum": ["calls"]}]})
    project_id = _alices(
        client, people, [_node("blocks", "return 1"), _node("calls", "return 2"), {"id": "a", "type": AUTARK, "content": document}],
        [_edge("blocks", "a"), _edge("calls", "a", "in_1")])
    steps = _steps(_run(client, people.tokens["alice"], project_id))
    read = {"dataType": "outputs", "data": [
        {"path": steps[node]["outputPath"], "dataType": steps[node]["outputType"]} for node in ("blocks", "calls")]}
    assert len(sandbox.sent()) == 3, sandbox.sent()

    shown = _load(client, people.tokens["dave"], project_id, document, input=read, circles=2)

    assert len(sandbox.sent()) == 3, "a run by its link loaded a document nothing changed in"
    assert shown["output"]["path"] == steps["a"]["outputPath"] and (shown.get("reused") or {}).get("madeAt"), shown


@pytest.mark.parametrize("document", [
    json.dumps({"data": [{**ROADS["data"][0], "autoLoadLayers": {"layers": ["water"]}}]}),
    json.dumps({"data": [{"type": "join", "tableRootName": "table_osm_roads", "joinDataRef": "table_osm_surface"}]}),
], ids=["changed", "does-not-compile"])
def test_a_run_by_the_link_loads_an_autark_document_no_run_of_the_dataflow_loaded(client, people, sandbox, document):
    """guard: with the code the page sent."""
    project_id = _alices(client, people, [{"id": "a", "type": AUTARK, "content": json.dumps(ROADS)}])
    made = _outputs(_run(client, people.tokens["alice"], project_id))["a"]

    his = _load(client, people.tokens["dave"], project_id, document)

    assert len(sandbox.sent()) == 2 and not his.get("reused"), his
    assert his["output"]["path"] not in ("", made), his
    assert sandbox.bodies["autk-grammar"]["code"] == PAGES_CODE


@pytest.mark.parametrize("call, dataset_id, sent_in", [
    ("curio_load_data", "data.cityofchicago.neighborhoods", "dataset_paths"),
    ("curio_load_collection", SURVEY, "collections"),
], ids=["a-dataset", "a-collection"])
def test_a_run_by_the_link_reads_what_the_shared_catalog_holds(
    client, people, sandbox, monkeypatch, call, dataset_id, sent_in,
):
    """dave's account holds no copy of it, and nobody ran the node: his run
    reads it as one on a dataflow of his own does."""
    from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage

    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(REPO / "discovery"))
    project_id = _alices(client, people, [_node("a", f'return {call}("{dataset_id}")')])

    _post(client, people.tokens["dave"], project_id, reuse=True,
          code=f'    # node a\n    return {call}("{dataset_id}")\n')

    assert set(sandbox.bodies["a"][sent_in]) == {dataset_id}


@pytest.mark.parametrize("not_theirs", [
    {"private_to": "owner"}, {"private_to": "account:1"}, {"made_by": "viewer"}, {"node_id": "b"},
], ids=["made-with-the-owners-key", "made-with-an-editors-key", "a-dashboard-visitors", "another-nodes"])
def test_a_run_by_the_link_never_gets_a_result_the_page_does_not_show_them(client, people, sandbox, not_theirs):
    """guard: only what whoever opens the dataflow reads."""
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.extensions import db

    project_id = _alices(client, people, [_node("a", "return 1")])
    _run(client, people.tokens["alice"], project_id)
    db.session.query(KeptStepOutput).filter_by(project_id=project_id).update(not_theirs)
    db.session.commit()

    shown = _post(client, people.tokens["dave"], project_id, reuse=True)

    assert sandbox.sent() == ["a", "a"] and not shown.get("reused"), shown


def _each_account_runs_as_its_own(monkeypatch) -> None:
    """From now on each account's node code runs as a system account of its
    own, as on a hosted Curio. Each is this process's here, so that it opens
    the folders the test's runs leave."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setattr(media_dirs, "account_uid_of", lambda _user_key: os.getuid())


@pytest.mark.parametrize("derives", [True, False], ids=["it-names-one", "it-names-none"])
def test_a_run_by_the_link_uses_a_result_whatever_files_its_rows_name(
    client, people, sandbox, monkeypatch, derives,
):
    """Also where each account's node code runs as a system account of its
    own, whose runs open no file that alice's derived: a node dave changed
    below it gets them in his own account
    (``test_a_run_by_the_link_opens_the_files_of_the_owners_result_in_its_own_account``)."""
    _each_account_runs_as_its_own(monkeypatch)
    body = "# derive\nreturn 1" if derives else "return 1"
    project_id = _alices(client, people, [_node("a", body)])
    made = _outputs(_run(client, people.tokens["alice"], project_id))["a"]
    posted = "".join(f"    {line}\n" for line in f"# node a\n{body}".split("\n"))

    his = _post(client, people.tokens["dave"], project_id, reuse=True, code=posted)

    assert sandbox.sent() == ["a"] and his.get("reused"), his
    assert his["output"]["path"] == made


def test_a_run_by_the_link_computes_a_node_whose_input_holds_its_value(client, people, sandbox):
    """guard: a key holds only the names an input reads."""
    from utk_curio.backend.app.runs import kept

    alice, dave = people.tokens["alice"], people.tokens["dave"]
    project_id = _alices(client, people, [_node("a")])
    code = "    # node a\n    return input_0\n"
    with pytest.MonkeyPatch.context() as before:
        before.setattr(kept, "holds_inline", lambda raw: False)
        _post(client, alice, project_id, reuse=False, code=code, input_ref=_holding(1))
    assert [entry.node_id for entry in _kept(project_id)] == ["a"]
    assert not _post(client, dave, project_id, reuse=True, code=code, input_ref=_holding(2)).get("reused")
    assert sandbox.sent() == ["a", "a"]


def test_a_request_without_the_flag_runs_its_node_every_time(client, user_and_token, sandbox):
    """guard: the request of a play told to run its node again (Shift+click)
    never says it may reuse, and always runs."""
    _user, token = user_and_token
    project_id = _create(client, token, [_node("a", "return 1")])
    _post(client, token, project_id, reuse=False)
    second = _post(client, token, project_id, reuse=False)

    assert sandbox.sent() == ["a", "a"]
    assert "reused" not in second or not second["reused"]


def test_a_replaced_output_and_one_past_its_days_that_is_not_the_last_are_not_reused(
    client, user_and_token, sandbox, monkeypatch,
):
    """guard: the outputs a reuse may pick are live and not replaced. Past
    their days, only the node's last one is live."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
    from utk_curio.backend.extensions import db

    _user, token = user_and_token
    project_id = _create(client, token, [_node("a", "return 1")])
    _post(client, token, project_id, reuse=False)
    db.session.query(KeptStepOutput).filter_by(project_id=project_id).update({"replaced_at": naive_utc_now()})
    db.session.commit()
    _post(client, token, project_id, reuse=True)
    assert sandbox.sent() == ["a", "a"], "a replaced output was reused"

    last = "    # node a\n    return 2\n"
    _post(client, token, project_id, reuse=False, code=last)
    later = naive_utc_now() + timedelta(days=kept.KEPT_DAYS + 1)
    monkeypatch.setattr(kept, "naive_utc_now", lambda: later)
    _post(client, token, project_id, reuse=True)
    assert sandbox.sent() == ["a", "a", "a", "a"], "an output past its days that is not the last was reused"
    _post(client, token, project_id, reuse=True, code=last)
    assert sandbox.sent() == ["a", "a", "a", "a"], "the node's last result was not reused"


def test_a_javascript_node_that_saves_reuses_no_output_its_run_did_not_save(client, user_and_token, sandbox):
    """guard: a JavaScript node's saved table is an artifact its run makes
    only when it saves (``output.dataset``)."""
    _user, token = user_and_token
    project_id = _create(client, token, [{"id": "a", "type": JS, "content": "// node a\nreturn 1;"}])
    _post(client, token, project_id, reuse=False, path="/processJavaScriptCode", save=False)

    _post(client, token, project_id, reuse=True, path="/processJavaScriptCode", save=True)

    assert sandbox.sent() == ["a", "a"], "a JavaScript node that saves reused an output its run did not save"


def _holding(value):
    """An ``outputs`` input that holds its value itself, as a Data Pool of
    several sources hands its layers on: its key holds none of it."""
    return {"dataType": "outputs", "data": [{"dataType": "int", "data": value}]}


def test_a_request_whose_input_holds_its_value_runs_its_node_again_when_the_value_changes(
    client, user_and_token, sandbox,
):
    _user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    code = "    # node a\n    return input_0\n"
    _post(client, token, project_id, reuse=True, code=code, input_ref=_holding(1))

    second = _post(client, token, project_id, reuse=True, code=code, input_ref=_holding(2))

    assert sandbox.sent() == ["a", "a"], "the second request was answered with what the first input made"
    assert not second.get("reused"), second


def test_a_run_answers_no_step_whose_input_holds_its_value_from_what_was_kept(client, user_and_token, sandbox):
    """The server's twin: a step whose input is the canvas's output of the
    node above it, holding its values itself, is not answered from an output
    kept under its key, which holds none of them. The first run keeps one, as
    a run did before such an input was kept no more."""
    from utk_curio.backend.app.runs import kept

    _user, token = user_and_token
    project_id = _create(client, token, [_node("a", "return 1"), _node("b"), _node("c")], [_edge("a", "b"), _edge("b", "c")])
    with pytest.MonkeyPatch.context() as before:
        before.setattr(kept, "holds_inline", lambda raw: False, raising=False)
        _run(client, token, project_id, target="c", reuse={"a": _holding(1)})
    assert "b" in {entry.node_id for entry in _kept(project_id)}, "the first run kept no output of b"

    second = _run(client, token, project_id, target="c", reuse={"a": _holding(2)})

    assert _reused(second)["b"] is None, "b was answered with what its input's other values made"
    assert sandbox.sent() == ["b", "c", "b", "c"]


def _circles(*names):
    """An ``outputs`` input whose circles each name the stored output they
    read, or, for a list, those a Data Pool gathers on them, as the page posts
    a node's several inputs."""
    return {"dataType": "outputs", "data": [
        _circles(*name) if isinstance(name, list) else {"path": name, "dataType": "dataframe"} for name in names
    ]}


def test_a_request_whose_circles_read_one_output_on_another_circle_runs_its_node_again(
    client, user_and_token, sandbox,
):
    """Circles that read x, y and x, and then x, y and y, are two inputs, so
    the second request runs its node. The same circles again reuse what the
    first request kept: the outputs they read are the dataflow's own. Each
    request names its three wired circles, as the page posts them."""
    _user, token = user_and_token
    project_id = _create(
        client, token, [_node("x", "return 1"), _node("y", "return 2"), _node("a")],
        [_edge("x", "a"), _edge("y", "a", "in_1"), _edge("x", "a", "in_2")],
    )
    made = _outputs(_run(client, token, project_id))
    x, y = made["x"], made["y"]
    ran = len(sandbox.sent())
    code = "    # node a\n    return input_2\n"
    circles = (0, 1, 2)
    _post(client, token, project_id, reuse=True, code=code, input_ref=_circles(x, y, x), slots=circles)
    again = _post(client, token, project_id, reuse=True, code=code, input_ref=_circles(x, y, x), slots=circles)
    assert (again.get("reused") or {}).get("madeAt"), again

    other = _post(client, token, project_id, reuse=True, code=code, input_ref=_circles(x, y, y), slots=circles)

    assert not other.get("reused"), other
    assert sandbox.sent()[ran:] == ["a", "a"], "the circles x, y and y were answered with what x, y and x made"


def test_a_run_of_inputs_a_pool_gathers_on_one_circle_is_kept_found_again_and_told_from_another_grouping(
    client, user_and_token, sandbox,
):
    """A Data Pool of x and y feeds the first circle of a, and z the second. A
    Run All hands a the list of the two outputs beside z's and keeps what it
    made, which a second Run All and a play in the browser of the same input
    find. The same three outputs grouped or ordered otherwise run a again."""
    _user, token = user_and_token
    project_id = _create(
        client, token,
        [_node("x", "return 1"), _node("y", "return 2"), _node("z", "return 3"),
         {"id": "pool", "type": "curio.builtin/data-pool", "content": ""}, _node("a")],
        [_edge("x", "pool"), _edge("y", "pool", "in_1"), _edge("pool", "a"), _edge("z", "a", "in_1")],
    )
    made = _outputs(_run(client, token, project_id))
    x, y, z = (made[node_id] for node_id in "xyz")
    assert sandbox.bodies["a"]["file_path"] == _circles([x, y], z)["data"]
    ran = len(sandbox.sent())

    def play(*circles):
        return _post(client, token, project_id, reuse=True, code="    # node a\n    return input_0\n",
                     input_ref=_circles(*circles), slots=(0, 1))

    assert _outputs(_run(client, token, project_id))["a"] == made["a"]
    assert play([x, y], z)["output"]["path"] == made["a"]
    assert sandbox.sent()[ran:] == [], "a ran again though nothing it reads changed"

    for circles in ((x, [y, z]), ([y, x], z)):
        assert not play(*circles).get("reused"), circles
    assert sandbox.sent()[ran:] == ["a", "a"]


# ---------------------------------------------------------------------------
# reset-db
# ---------------------------------------------------------------------------

def test_reset_db_empties_the_kept_outputs(client, user_and_token, sandbox):
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.extensions import db

    _user, token = user_and_token
    _run(client, token, _create(client, token, *_chain()))
    assert KeptStepOutput.query.count() == len(CHAIN)

    resp = client.post("/api/testing/reset-db", data="{}", content_type="application/json")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    db.session.rollback()
    assert KeptStepOutput.query.count() == 0, "reset-db left the kept outputs of the dataflows it emptied"

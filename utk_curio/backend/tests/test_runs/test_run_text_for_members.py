"""Step 5.11 of the agent chat plan, on the server: what an editor's run of
the owner's dataflow printed reaches her only when she can read every dataset
it read.

alice owns a dataflow and bob is an editor she invited. A run on the server
keeps the end of what each of its steps printed (``stdout_tail``,
``stderr_tail``), and alice lists, follows and reads every run of her
dataflow, bob's among them. On main, a run of bob's on his own bus stops
showed her their rows: its record (``GET /api/runs/<id>``) and its stream
(``/stream``) held each step's text, and the replies the stream passed on.
So did the step after it, which printed its input.

The rule is the runtime journal's (``test_agents/test_run_text_for_members.py``):
she reads a step's text only when every dataset it read, its own and those of
the steps it read from, resolves for her as her own runs resolve them. She
still reads how each step went. bob reads all of his run, and alice all of a
run of his on a dataset her dataflow lists.

A run on a result kept from an earlier run read what that run had read, which
the result says itself (``KeptStepOutput.reads``), since no journal records an
editor's run. On main it was not known, so alice read no reason when a run of
bob's on his own earlier result failed, nor bob when hers did.

The sandbox is a fake behind ``node_exec.sandbox_request``, as in
``test_editor_runs.py``. Names main lacks are imported inside the tests, so
the module imports there and each test fails on its own.
"""
from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

CODE = "curio.builtin/python-computation"
BOB_TOKEN = "bob-token-for-run-text"
TREES = b"tree,species\n1,elm\n2,oak\n"
BUS_STOPS = b"stop,routes\nClark,22\n"

#: What each node prints: the rows of the dataset it read, or of its input.
PRINTED = {
    "bus": "BUS-ROWS Clark,22",
    "bus-printed": "PRINTED-BUS Clark,22",
    "trees": "TREES-ROWS elm,oak",
    "trees-printed": "PRINTED-TREES elm,oak",
    "keyed": "KEYED-ROWS tract,people",
    "keyed-printed": "PRINTED-KEYED tract,people",
}


class FakeSandbox:
    """Answers ``/exec`` with the rows its node prints, and an artifact named
    after the node; each node's last request body is in :attr:`bodies`."""

    def __init__(self):
        self.bodies = {}

    def __call__(self, method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node_id = body["code"].split("# node ", 1)[1].split("\n", 1)[0].strip()
        self.bodies[node_id] = body

        class Reply:
            status_code = 200
            text = ""

            def json(self):
                return {"stdout": [PRINTED[node_id]], "stderr": "",
                        "output": {"path": f"art-{node_id}", "dataType": "dataframe"}}

        return Reply()


@pytest.fixture()
def sandbox(monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs

    # Nothing is installed unless a test says so: the fake artifacts are not files.
    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    fake = FakeSandbox()
    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", fake)
    return fake


@pytest.fixture()
def people(db, user_and_token):
    from utk_curio.backend.app.users.models import User, UserSession

    alice, alice_token = user_and_token
    bob = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(bob)
    db.session.flush()
    db.session.add(UserSession(user_id=bob.id, token=BOB_TOKEN))
    db.session.commit()
    return SimpleNamespace(alice=alice, bob=bob, tokens={"alice": alice_token, "bob": BOB_TOKEN})


def _import(client, token, name, body) -> str:
    resp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(body), name)},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _loads(node_id, dataset_id):
    return {"id": node_id, "type": CODE,
            "content": f'# node {node_id}\nd = curio_load_data("{dataset_id}")\nprint(d)\nreturn d'}


def _prints_its_input(node_id):
    return {"id": node_id, "type": CODE, "content": f"# node {node_id}\nprint(input_0)\nreturn input_0"}


def _alices(client, people, loader: dict, printer: dict) -> str:
    """alice's dataflow of *loader* and *printer*, which prints what *loader*
    returns, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    resp = client.post("/api/projects", data=json.dumps({
        "name": "Bus stops and trees",
        "spec": {"dataflow": {"name": "Bus stops and trees", "nodes": [loader, printer], "edges": [
            {"id": f"{loader['id']}-{printer['id']}", "source": loader["id"], "target": printer["id"]},
        ]}},
        "outputs": [],
    }), headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    project_id = resp.get_json()["id"]
    access.add_editor(people.alice, project_id, "bob")
    return project_id


def _bobs_run(client, people, project_id) -> str:
    """bob runs alice's whole dataflow on the server, and it ends."""
    return _run(client, people, "bob", project_id)


def _run(client, people, who, project_id, **body) -> str:
    """*who* runs alice's dataflow on the server, or the node *body* names as
    ``target``, and it ends."""
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

    resp = client.post(f"/api/projects/{project_id}/runs", data=json.dumps(body),
                       headers=auth_headers(people.tokens[who]))
    assert resp.status_code == 202, resp.get_data(as_text=True)
    run_id = resp.get_json()["id"]
    job = jobs.REGISTRY.get_job(run_id)
    assert job is not None
    job.thread.join(timeout=30)
    assert not job.thread.is_alive()
    # End this thread's read, so it sees what the run's threads committed.
    db.session.rollback()
    return run_id


def _get(client, token, run_id) -> dict:
    resp = client.get(f"/api/runs/{run_id}", headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _stream(client, token, run_id) -> str:
    """Everything the run's stream says to *token*'s account, as text."""
    resp = client.get(f"/api/runs/{run_id}/stream", headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_data(as_text=True)


def _events(stream: str, kind: str) -> list[dict]:
    """The payloads of the *kind* events of the run's *stream*."""
    events = []
    for block in stream.split("\n\n"):
        lines = block.strip().splitlines()
        if len(lines) >= 2 and lines[0] == f"event: {kind}" and lines[1].startswith("data: "):
            events.append(json.loads(lines[1][len("data: "):]))
    return events


def _on_his_own_bus_stops(client, people) -> str:
    """bob's run of ``bus``, on his own bus stops, and ``bus-printed`` after it."""
    bobs = _import(client, people.tokens["bob"], "bus_stops.csv", BUS_STOPS)
    project_id = _alices(client, people, _loads("bus", bobs), _prints_its_input("bus-printed"))
    run_id = _bobs_run(client, people, project_id)
    return run_id


def test_the_owner_reads_none_of_what_an_editors_run_on_his_own_dataset_printed(client, people, sandbox):
    """alice reads bob's run of her dataflow on his own bus stops: neither its
    record nor its stream holds what ``bus`` printed of them, or what
    ``bus-printed`` printed of its input."""
    run_id = _on_his_own_bus_stops(client, people)

    record = json.dumps(_get(client, people.tokens["alice"], run_id))
    stream = _stream(client, people.tokens["alice"], run_id)
    for node_id in ("bus", "bus-printed"):
        assert PRINTED[node_id] not in record, f"alice read what bob's {node_id} printed: {record}"
        assert PRINTED[node_id] not in stream, f"alice's stream of bob's run held what {node_id} printed: {stream}"


def test_the_owner_reads_none_of_it_from_a_stream_rebuilt_from_the_runs_record(client, people, sandbox):
    """Once this process no longer holds the run, after a restart or on
    another of the backend's processes, its stream is rebuilt from its
    record (``service.replay_from_steps``): alice's still holds none of what
    bob's steps printed of his bus stops, and still says how each went,
    while bob's holds all of it."""
    from utk_curio.backend.app.runs import jobs

    run_id = _on_his_own_bus_stops(client, people)
    jobs.REGISTRY.reset()

    stream = _stream(client, people.tokens["alice"], run_id)
    finished = {event["nodeId"]: event for event in _events(stream, "step_finished")}
    assert set(finished) == {"bus", "bus-printed"}, stream
    for node_id, event in finished.items():
        assert PRINTED[node_id] not in stream, (
            f"alice's stream of bob's run, rebuilt from its record, held what {node_id} printed: {stream}"
        )
        assert event["status"] == "ok", event
    stream = _stream(client, people.tokens["bob"], run_id)
    for node_id in ("bus", "bus-printed"):
        assert PRINTED[node_id] in stream, f"bob's rebuilt stream did not hold what his {node_id} printed"


def test_the_owner_reads_how_each_step_of_an_editors_run_went(client, people, sandbox):
    """She still reads, of each step of that run, how it went: its status,
    when it started and ended, and for how long."""
    run_id = _on_his_own_bus_stops(client, people)

    steps = {step["nodeId"]: step for step in _get(client, people.tokens["alice"], run_id)["steps"]}
    assert set(steps) == {"bus", "bus-printed"}, steps
    for node_id, step in steps.items():
        assert step["status"] == "ok", step
        assert step["startedAt"] and step["finishedAt"], step
        assert isinstance(step["durationMs"], int), step


def test_an_editor_reads_what_his_own_run_printed(client, people, sandbox):
    """bob reads all of his own run: its record and its stream."""
    run_id = _on_his_own_bus_stops(client, people)

    record = json.dumps(_get(client, people.tokens["bob"], run_id))
    stream = _stream(client, people.tokens["bob"], run_id)
    for node_id in ("bus", "bus-printed"):
        assert PRINTED[node_id] in record, f"bob did not read what his {node_id} printed: {record}"
        assert PRINTED[node_id] in stream, f"bob's stream did not hold what his {node_id} printed"


def test_the_owner_reads_what_an_editors_run_on_a_dataset_her_dataflow_lists_printed(client, people, sandbox):
    """bob's run on the street trees, which alice's dataflow lists, shows her
    what both steps printed, as before: the trees resolve for her, and
    ``trees-printed`` read only what ``trees`` handed it."""
    alice = people.tokens["alice"]
    project_id = _on_the_listed_trees(client, people)

    run_id = _bobs_run(client, people, project_id)

    record = json.dumps(_get(client, alice, run_id))
    stream = _stream(client, alice, run_id)
    for node_id in ("trees", "trees-printed"):
        assert PRINTED[node_id] in record, f"alice did not read what bob's {node_id} printed: {record}"
        assert PRINTED[node_id] in stream, f"alice's stream did not hold what bob's {node_id} printed"


# ---------------------------------------------------------------------------
# Runs on a result an editor's earlier run kept
# ---------------------------------------------------------------------------

def _on_the_listed_trees(client, people) -> str:
    """alice's dataflow of ``trees``, on her street trees, which it lists, and
    ``trees-printed``, which prints what ``trees`` returns."""
    alice = people.tokens["alice"]
    trees = _import(client, alice, "trees.csv", TREES)
    project_id = _alices(client, people, _loads("trees", trees), _prints_its_input("trees-printed"))
    listed = client.post(f"/api/dataflows/{project_id}/datasets/install",
                         data=json.dumps({"datasetId": trees}), headers=auth_headers(alice))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return project_id


@pytest.mark.parametrize("asked", [{}, {"target": "trees-printed"}], ids=["run-all", "play"])
def test_an_editor_reads_what_the_owners_run_on_his_earlier_result_printed(client, people, sandbox, asked):
    """bob ran ``trees``. alice's Run All reuses his result, and so does her
    run of the node below, which prints its rows: they are of the street
    trees, which bob may read, so his node reads what hers printed."""
    project_id = _on_the_listed_trees(client, people)
    _run(client, people, "bob", project_id, target="trees")
    sandbox.bodies.clear()

    _run(client, people, "alice", project_id, **asked)

    assert set(sandbox.bodies) == {"trees-printed"}, "alice's run did not reuse bob's result"
    resp = client.get(f"/nodeRuntime?dataflowId={project_id}&nodeId=trees-printed",
                      headers=auth_headers(people.tokens["bob"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    shown = resp.get_json()["run"]
    assert PRINTED["trees-printed"] in (shown.get("stdoutTail") or ""), f"bob reads no reason of alice's run: {shown}"
    assert "reads" not in shown and "ranBy" not in shown, shown


def test_the_owner_reads_what_an_editors_run_on_his_earlier_result_printed(client, people, sandbox):
    """bob ran ``trees``, then the whole dataflow, which reuses it: the record
    and the stream of that run show alice what ``trees-printed`` printed."""
    project_id = _on_the_listed_trees(client, people)
    _run(client, people, "bob", project_id, target="trees")
    sandbox.bodies.clear()

    run_id = _bobs_run(client, people, project_id)

    assert set(sandbox.bodies) == {"trees-printed"}, "bob's run did not reuse his earlier result"
    record = json.dumps(_get(client, people.tokens["alice"], run_id))
    stream = _stream(client, people.tokens["alice"], run_id)
    assert PRINTED["trees-printed"] in record, f"alice did not read what bob's run printed: {record}"
    assert PRINTED["trees-printed"] in stream, "alice's stream did not hold what bob's run printed"


def _on_a_saved_key(client, people) -> str:
    """alice's dataflow of ``keyed``, which reads census rows with the key bob
    saved, and ``keyed-printed``, which prints what ``keyed`` returns."""
    resp = client.put("/api/users/me/connection-keys/census",
                      json={"host": "api.census.gov", "value": "made-up-value-for-run-text"},
                      headers=auth_headers(people.tokens["bob"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    keyed = {"id": "keyed", "type": CODE,
             "content": '# node keyed\nrows = curio_secret("census")\nprint(rows)\nreturn rows'}
    return _alices(client, people, keyed, _prints_its_input("keyed-printed"))


def _on_his_bus_stops(client, people) -> str:
    """alice's dataflow of ``bus``, on bob's own bus stops, which she has not
    added, and ``bus-printed``, which prints what ``bus`` returns."""
    bobs = _import(client, people.tokens["bob"], "bus_stops.csv", BUS_STOPS)
    return _alices(client, people, _loads("bus", bobs), _prints_its_input("bus-printed"))


@pytest.mark.parametrize("made, node_id", [(_on_a_saved_key, "keyed"), (_on_his_bus_stops, "bus")],
                         ids=["with-his-saved-key", "on-his-own-dataset"])
def test_the_owner_reads_only_how_an_editors_run_went_on_an_earlier_result_she_may_not_read(
    client, people, sandbox, made, node_id,
):
    """guard: a result his saved key made, and one made of a dataset she
    cannot read, hold back what a later run on it prints. She reads its status
    and its times."""
    project_id = made(client, people)
    _run(client, people, "bob", project_id, target=node_id)
    sandbox.bodies.clear()

    run_id = _bobs_run(client, people, project_id)

    printer = f"{node_id}-printed"
    assert set(sandbox.bodies) == {printer}, "bob's run did not reuse his earlier result"
    shown = _get(client, people.tokens["alice"], run_id)
    assert PRINTED[printer] not in json.dumps(shown), shown
    assert PRINTED[printer] not in _stream(client, people.tokens["alice"], run_id)
    [step] = [step for step in shown["steps"] if step["nodeId"] == printer]
    assert step["status"] == "ok" and step["startedAt"] and step["finishedAt"], step
    assert PRINTED[printer] in json.dumps(_get(client, people.tokens["bob"], run_id))

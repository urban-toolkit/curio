"""Step 5.11 of the agent chat plan: what a run printed reaches another member
of its dataflow only when that member can read every dataset the run read.

alice owns a dataflow. It lists her street trees and not her salaries, Curio
ships the street lights, and bob, an editor she invited, has bus stops of his
own. Each run keeps the end of what it printed (``stdoutTail``,
``stderrTail``) in the dataflow's runtime journal, which the agents read for
whoever asks. On main, a Play or a validation of alice's on her salaries
printed their rows into the journal, and bob's agents read them:
``node.runtime.read`` handed him the record, his build's node context its
message, and his Solve's repair loop her traceback. So did a node that printed
its input, the salaries the run upstream of it loaded. The other way, a
validation of bob's on his bus stops printed them into alice's journal, where
her agent and her node read them.

The rule: a run's text reaches a member other than the one who ran it only
when every dataset the run read resolves for that member through the boundary
their own runs resolve datasets by (``DatasetCatalogService.resolve_execution_paths``):
an editor reads, of the owner's datasets, only those her dataflow lists. A
member who cannot read one still sees the run's status, when it ran and for
how long, and none of its text. The member who ran it sees all of it, and
every member sees the text of a run on a dataset the dataflow lists or one
Curio ships.

The sandbox is a fake behind ``node_exec.sandbox_request`` (Play) and the
runner's ``exec_fn`` (validation), answering each node by the line its code
starts with. Names main lacks are imported inside the tests, so the module
imports there and each test fails on its own.
"""
from __future__ import annotations

import json
import textwrap
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_editor_datasets import (
    HUB_ID,
    _hub_dataset,
    _import,
    _install,
)

CODE = "curio.builtin/python-computation"
BOB_TOKEN = "bob-token-for-run-text"
TREES = b"tree,species\n1,elm\n2,oak\n"
SALARIES = b"name,salary\nalice,100\n"
BUS_STOPS = b"stop,routes\nClark,22\n"

#: What each node prints: the rows of the dataset it read, or of its input.
PRINTED = {
    "salaries": "SALARIES-ROWS alice,100",
    "printed": "PRINTED-INPUT alice,100",
    "failed": "FAILED-ROWS alice,100",
    "trees": "TREES-ROWS elm,oak",
    "lights": "LIGHTS-ROWS 1,40",
    "bus": "BUS-ROWS Clark,22",
    "coll": "COLLECTION-ROWS rec-1.wav",
    "group": "GROUP-ROWS Clark,22",
}


def _node_of(code: str) -> str:
    """The node a run's code is of: the marker its code starts with."""
    return code.split("# node ", 1)[1].split("\n", 1)[0].strip()


def _reply(node_id: str) -> dict:
    """What the sandbox answers a run of *node_id*: its rows printed, and an
    output named after it, or, for ``failed``, a traceback that quotes them."""
    if node_id == "failed":
        return {"stdout": [], "output": {"path": "", "dataType": "str"},
                "stderr": f"Traceback (most recent call last):\nKeyError: '{PRINTED[node_id]}'"}
    return {"stdout": [PRINTED[node_id]], "stderr": "",
            "output": {"path": f"art-{node_id}", "dataType": "dataframe"}}


def _exec(_endpoint, payload):
    """The sandbox of a validation, as the runner asks it."""
    return _reply(_node_of(payload["code"]))


@pytest.fixture()
def sandbox(monkeypatch):
    """The sandbox of a Play, answering each run as :func:`_reply` says."""
    bodies: list = []

    def fake_call(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        bodies.append(body)
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = _reply(_node_of(body["code"]))
        return resp

    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", fake_call)
    return bodies


def _account(db, username: str, token: str):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=token))
    db.session.commit()
    return user


def _node(node_id: str, dataset_id: str | None) -> dict:
    """A Python node that loads *dataset_id* and prints it, or, with none,
    prints its input; ``failed`` raises with the rows it loaded."""
    if dataset_id is None:
        body = "print(input_0)\nreturn input_0"
    elif node_id == "failed":
        body = f'd = curio_load_data("{dataset_id}")\nraise KeyError(str(d))'
    else:
        body = f'd = curio_load_data("{dataset_id}")\nprint(d)\nreturn d'
    return {"id": node_id, "type": CODE, "goal": f"show {node_id}", "content": f"# node {node_id}\n{body}"}


@pytest.fixture()
def flow(client, db, user_and_token, sandbox, tmp_path, monkeypatch):
    """alice's dataflow: ``salaries`` and ``failed`` load her salaries, which
    it does not list, and ``printed`` prints what ``salaries`` returns;
    ``trees`` loads her street trees, which it lists; ``lights`` the street
    lights Curio ships; ``bus`` the bus stops of bob, whom she invited."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.services import _user_dir_key

    alice, alice_token = user_and_token
    bob = _account(db, "bob", BOB_TOKEN)
    _hub_dataset(tmp_path, monkeypatch)
    listed = _import(client, alice_token, "trees.csv", TREES)["id"]
    unlisted = _import(client, alice_token, "salaries.csv", SALARIES)["id"]
    bobs = _import(client, BOB_TOKEN, "bus_stops.csv", BUS_STOPS)["id"]
    loads = {"salaries": unlisted, "printed": None, "failed": unlisted,
             "trees": listed, "lights": HUB_ID, "bus": bobs}
    nodes = [_node(node_id, dataset_id) for node_id, dataset_id in loads.items()]
    resp = client.post("/api/projects", data=json.dumps({
        "name": "Salaries and trees",
        "spec": {"dataflow": {"name": "Salaries and trees", "nodes": nodes, "edges": [
            {"id": "salaries-printed", "source": "salaries", "target": "printed"},
        ]}},
        "outputs": [],
    }), headers=auth_headers(alice_token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    pid = resp.get_json()["id"]
    _install(client, alice_token, pid, listed)
    access.add_editor(alice, pid, "bob")
    return SimpleNamespace(
        pid=pid, key=_user_dir_key(alice), people={"alice": alice, "bob": bob},
        tokens={"alice": alice_token, "bob": BOB_TOKEN}, nodes={n["id"]: n for n in nodes},
    )


def _another_dataflow(client, flow, nodes: list) -> SimpleNamespace:
    """A second dataflow of alice's, of *nodes*, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    resp = client.post("/api/projects", data=json.dumps({
        "name": "Recordings and transit",
        "spec": {"dataflow": {"name": "Recordings and transit", "nodes": nodes, "edges": []}},
        "outputs": [],
    }), headers=auth_headers(flow.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    pid = resp.get_json()["id"]
    access.add_editor(flow.people["alice"], pid, "bob")
    return SimpleNamespace(pid=pid, key=flow.key, people=flow.people, tokens=flow.tokens,
                           nodes={n["id"]: n for n in nodes})


def _play(client, flow, who: str, node_id: str, input_ref: dict | None = None) -> dict:
    """*who* plays *node_id* on the canvas: its code as the canvas wraps it."""
    resp = client.post("/processPythonCode", data=json.dumps({
        "code": textwrap.indent(flow.nodes[node_id]["content"], "    "),
        "nodeType": "PYTHON_COMPUTATION",
        "nodeId": node_id,
        "dataflowId": flow.pid,
        "input": input_ref or {"path": "", "dataType": "str"},
        "saveOutputDataset": False,
    }), headers=auth_headers(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _validate(flow, who: str, node_id: str) -> dict:
    """A validation of *node_id* by *who*, as a Solve's round runs one: the
    datasets resolved as that account, the run journaled in the dataflow."""
    from utk_curio.backend.app.agents.domain import validation
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(flow.key, flow.pid)
    content = flow.nodes[node_id]["content"]
    user = flow.people[who]
    result = validation.validate_candidate(
        flow.key, flow.pid, spec, node_id, content,
        exec_fn=_exec, exec_user_key=flow.key, acting_user=user,
        dataset_paths=node_exec.resolve_dataset_paths(content, flow.pid, user) or None,
        collections={}, media_dir=None,
    )
    assert result["verdict"] == "pass", result
    return result


def _agent_reads(app, flow, who: str, node_id: str) -> str:
    """What ``node.runtime.read`` hands an agent *who* asks, in their request."""
    from flask import g

    from utk_curio.backend.app.agents.application import tools

    with app.test_request_context():
        g.user = flow.people[who]
        status, text = tools.execute_read_tool(
            "node.runtime.read", user_key=flow.key, project_id=flow.pid,
            target={"kind": "node", "targetId": node_id}, params={},
        )
    assert status == "ok", text
    return text


def _node_runtime(client, flow, who: str, node_id: str) -> dict:
    """What a node on *who*'s canvas reads of its last run (``GET /nodeRuntime``)."""
    resp = client.get(f"/nodeRuntime?dataflowId={flow.pid}&nodeId={node_id}",
                      headers=auth_headers(flow.tokens[who]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _batch(flow, who: str):
    """A plan's Solve of the dataflow for *who*, as its pool's threads hold
    it: with the account it took when it started and no request."""
    from utk_curio.backend.app.agents.application.solve.batch import SolveBatch
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(flow.key, flow.pid)
    nodes = {n["id"]: n for n in spec["dataflow"]["nodes"]}
    batch = SolveBatch(
        flow.key, flow.pid, "att-run-text", None, list(nodes), nodes, None,
        "agent.curio.node-builder@1", None, "exec-run-text", threading.Event(),
        spec=spec, grounding_base={}, dataset_paths={}, collections={},
        acting_user=flow.people[who],
    )
    return batch, spec, nodes


def _build_context(flow, who: str, node_id: str) -> dict:
    """The node context a plan's Solve for *who* hands the build of *node_id*."""
    batch, spec, nodes = _batch(flow, who)
    return batch._worker_inputs(node_id, nodes[node_id], spec, None)["nodeContext"]


class _Resolution:
    coord = "agent.curio.node-builder@1"
    outcome = "ok"


def _round_context(app, flow, who: str, node_id: str) -> dict:
    """The node context the first round of a build of *node_id* for *who*
    hands its builder (``VerifiedRounds``), in a request that names no one."""
    from utk_curio.backend.app.agents.application.solve import rounds
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(flow.key, flow.pid)
    node = next(n for n in spec["dataflow"]["nodes"] if n["id"] == node_id)
    asked: list = []

    def _delegate(inputs, refused=None):
        asked.append(inputs)
        return "ok", f"# node {node_id}\nreturn input_0", {"executionId": f"child-{len(asked)}"}

    with app.test_request_context():
        gen = rounds._verified_content_rounds(
            flow.key, flow.pid, spec=spec, node=node, resolution=_Resolution(), config=None,
            parent_execution_id="exec-run-text", parent_coord="agent.curio.dataflow-builder@1",
            attachment_id="att-run-text", exec_fn=_exec,
            grounding_loop_ctx={"granted": [], "manifest": None},
            delegate_runner=_delegate, acting_user=flow.people[who],
        )
        try:
            while True:
                next(gen)
        except StopIteration:
            pass
    assert asked, "the build never asked its builder"
    return asked[0]["nodeContext"]


def _salaries_and_what_printed_them(client, flow) -> None:
    """alice plays ``salaries``, then ``printed``, which reads its output."""
    played = _play(client, flow, "alice", "salaries")
    assert played["output"]["path"] == "art-salaries", played
    _play(client, flow, "alice", "printed", {"path": "art-salaries", "dataType": "dataframe"})


# ---------------------------------------------------------------------------
# What the owner printed from a dataset only she can read
# ---------------------------------------------------------------------------

def test_an_editors_agent_reads_none_of_what_the_owners_play_on_her_unlisted_dataset_printed(
    app, client, flow,
):
    """alice plays two nodes on her salaries: one prints their rows, one
    fails with a traceback that quotes them. bob's agent reads neither text,
    though alice's journal keeps both."""
    _play(client, flow, "alice", "salaries")
    _play(client, flow, "alice", "failed")

    for node_id in ("salaries", "failed"):
        read = _agent_reads(app, flow, "bob", node_id)
        assert PRINTED[node_id] not in read, (
            f"bob's agent read what alice's Play of {node_id} printed from her salaries: {read}"
        )


def test_an_editors_plan_solve_holds_none_of_it_in_the_node_context_it_hands_a_build(client, flow):
    """bob's plan Solve builds ``printed``, whose upstream alice played on her
    salaries: the node context its pool hands the build holds neither the rows
    ``salaries`` printed nor those ``printed`` printed of its input."""
    _salaries_and_what_printed_them(client, flow)

    text = json.dumps(_build_context(flow, "bob", "printed"))
    for node_id in ("salaries", "printed"):
        assert PRINTED[node_id] not in text, (
            f"the plan Solve's node context for bob holds what alice's Play of {node_id} printed: {text}"
        )


def test_an_editors_build_round_holds_none_of_it_in_its_node_context(app, client, flow):
    """The round that builds ``printed`` for bob composes the node context it
    hands his builder itself, on the thread the round runs on: it holds none
    of it either."""
    _salaries_and_what_printed_them(client, flow)

    text = json.dumps(_round_context(app, flow, "bob", "printed"))
    for node_id in ("salaries", "printed"):
        assert PRINTED[node_id] not in text, (
            f"the build round's node context for bob holds what alice's Play of {node_id} printed: {text}"
        )


def test_an_editors_solve_does_not_start_from_the_owners_traceback(client, flow):
    """alice's Play of ``failed`` raised, quoting her salaries. bob's Solve of
    that node still starts from the code on it, which failed, and is handed
    none of her traceback."""
    _play(client, flow, "alice", "failed")
    batch, _spec, nodes = _batch(flow, "bob")

    failure = batch._recorded_failure("failed", nodes["failed"])

    assert failure is not None, "bob's Solve no longer knows the node's code failed"
    assert PRINTED["failed"] not in str(failure.get("stderr") or ""), (
        f"bob's Solve was handed alice's traceback: {failure}"
    )


def test_an_editor_reads_none_of_what_the_owners_validation_on_her_unlisted_dataset_printed(
    app, client, flow,
):
    """alice's build validates ``salaries``: bob's agent and his build's node
    context hold none of what it printed."""
    _validate(flow, "alice", "salaries")

    read = _agent_reads(app, flow, "bob", "salaries")
    assert PRINTED["salaries"] not in read, f"bob's agent read alice's validation of her salaries: {read}"
    context = json.dumps(_build_context(flow, "bob", "printed"))
    assert PRINTED["salaries"] not in context, f"bob's build was handed alice's validation of her salaries: {context}"


def test_a_node_that_printed_her_unlisted_dataset_from_its_input_prints_nothing_to_an_editor(
    app, client, flow,
):
    """``printed`` names no dataset: it prints its input, which ``salaries``
    loaded from alice's salaries. What it read is what the run upstream of it
    read, so bob's agent reads none of it either."""
    _salaries_and_what_printed_them(client, flow)

    read = _agent_reads(app, flow, "bob", "printed")
    assert PRINTED["printed"] not in read, (
        f"bob's agent read what printed printed of the salaries it was handed: {read}"
    )


# ---------------------------------------------------------------------------
# What an editor printed from a dataset only he can read
# ---------------------------------------------------------------------------

def test_the_owner_reads_none_of_what_an_editors_validation_on_his_own_dataset_printed(
    app, client, flow,
):
    """bob's build validates ``bus`` on his own bus stops, and the run is
    journaled in alice's dataflow: neither her agent nor her node reads what
    it printed."""
    _validate(flow, "bob", "bus")

    read = _agent_reads(app, flow, "alice", "bus")
    assert PRINTED["bus"] not in read, f"alice's agent read what bob's validation printed: {read}"
    shown = json.dumps(_node_runtime(client, flow, "alice", "bus"))
    assert PRINTED["bus"] not in shown, f"alice's node read what bob's validation printed: {shown}"


# ---------------------------------------------------------------------------
# What stays as it is
# ---------------------------------------------------------------------------

def test_the_owners_agent_and_node_read_what_her_own_runs_printed(app, client, flow):
    """alice reads everything her own runs printed: her agent, her node, her
    build's node context and her Solve's repair loop."""
    _salaries_and_what_printed_them(client, flow)
    _play(client, flow, "alice", "failed")

    for node_id in ("salaries", "printed", "failed"):
        assert PRINTED[node_id] in _agent_reads(app, flow, "alice", node_id), node_id
    assert PRINTED["salaries"] in json.dumps(_node_runtime(client, flow, "alice", "salaries"))
    context = json.dumps(_build_context(flow, "alice", "printed"))
    assert PRINTED["salaries"] in context and PRINTED["printed"] in context, context
    batch, _spec, nodes = _batch(flow, "alice")
    assert PRINTED["failed"] in str(batch._recorded_failure("failed", nodes["failed"])["stderr"])
    context = json.dumps(_round_context(app, flow, "alice", "printed"))
    assert PRINTED["salaries"] in context and PRINTED["printed"] in context, context


def test_an_editor_reads_what_a_run_on_a_listed_or_a_shipped_dataset_printed(app, client, flow):
    """alice's runs on the street trees, which her dataflow lists, and on the
    street lights, which Curio ships, show bob what they printed, as before:
    both resolve for his own runs too."""
    _play(client, flow, "alice", "trees")
    _play(client, flow, "alice", "lights")

    for node_id in ("trees", "lights"):
        assert PRINTED[node_id] in _agent_reads(app, flow, "bob", node_id), node_id
        runtime = _build_context(flow, "bob", node_id)["runtime"]
        assert PRINTED[node_id] in str(runtime.get("message") or ""), runtime


def test_an_editor_reads_what_a_run_on_a_listed_collection_or_layer_group_printed(
    app, client, flow, tmp_path, monkeypatch,
):
    """A run on a collection alice's dataflow lists, and one on a layer group
    whose layers it lists, show bob what they printed, as before: the
    collection resolves for his runs as a dataset and is found for them as a
    collection, and the group's layers, which the run read one by one,
    resolve for his runs too."""
    from utk_curio.backend.app.datasets.service import DatasetCatalogService
    from utk_curio.backend.app.discovery.infrastructure import storage
    from utk_curio.backend.tests.test_datasets.test_editor_datasets import REPO, _a_collection

    # The committed Discovery Catalog, whose source the collection's files are of.
    monkeypatch.setenv(storage.ENV_ROOT, str(REPO / "discovery"))
    alice = flow.people["alice"]
    collection = _a_collection(alice, tmp_path)
    group = "gpkg.xtransitlayers"
    for name, body in (("stops", BUS_STOPS), ("routes", b"route,stops\n22,40\n")):
        DatasetCatalogService(alice)._mutations._install_imported_bytes(
            body, f"transit_{name}.csv", "csv", title=f"Transit ({name})", group_id=group, layer_name=name,
        )
    other = _another_dataflow(client, flow, [
        {"id": "coll", "type": CODE, "goal": "show the recordings",
         "content": f'# node coll\nc = curio_load_collection("{collection}")\nprint(c)\nreturn c'},
        {"id": "group", "type": CODE, "goal": "show the transit layers",
         "content": f'# node group\nlayers = curio_load_data("{group}")\nprint(layers)\nreturn layers'},
    ])
    _install(client, flow.tokens["alice"], other.pid, collection)
    _install(client, flow.tokens["alice"], other.pid, group)

    for node_id in ("coll", "group"):
        _play(client, other, "alice", node_id)
        read = _agent_reads(app, other, "bob", node_id)
        assert PRINTED[node_id] in read, f"bob's agent did not read what alice's {node_id} printed: {read}"


def test_an_editor_reads_the_status_and_times_of_a_run_whose_text_he_cannot_read(app, client, flow):
    """bob does not read what alice's run on her salaries printed, but he
    reads how it went: its status, where it ran, when and for how long."""
    _play(client, flow, "alice", "salaries")
    _play(client, flow, "alice", "failed")

    for node_id, status in (("salaries", "ok"), ("failed", "error")):
        record = json.loads(_agent_reads(app, flow, "bob", node_id))
        assert record["status"] == status, record
        assert record["origin"] == "sandbox", record
        assert record.get("startedAt") and isinstance(record.get("durationMs"), int), record
        runtime = _build_context(flow, "bob", node_id)["runtime"]
        assert runtime["status"] == status and runtime["origin"] == "sandbox", runtime
        assert runtime.get("ranAt") and isinstance(runtime.get("durationMs"), int), runtime


def test_an_editor_reads_what_his_own_validation_printed(app, client, flow):
    """The member who ran it reads everything: bob's validation of ``bus``,
    on his own bus stops, in alice's journal, still shows him its rows."""
    _validate(flow, "bob", "bus")

    assert PRINTED["bus"] in _agent_reads(app, flow, "bob", "bus")
    assert PRINTED["bus"] in str(_build_context(flow, "bob", "bus")["runtime"].get("message") or "")


# ---------------------------------------------------------------------------
# Every reader names who reads
# ---------------------------------------------------------------------------

#: The app's readers of a run's text, and the keyword each call names its
#: reader with. A call that names no one reads as the request's account, else
#: the dataflow's owner: on a job's thread, which holds no request, that is
#: not who asked.
READERS = {"compose_node_context": "reader", "execute_read_tool": "reader", "last_failure": "seen"}


def test_every_call_in_the_app_of_a_reader_of_a_runs_text_names_who_reads():
    """Each call of a reader of a run's text in the backend's app names the
    person it reads for, wherever it runs: a Solve's pool thread, the round of
    a build, a Finder's or a delegated run's context, a chat's tool rounds."""
    import ast
    from pathlib import Path

    app = Path(__file__).resolve().parents[2] / "app"
    unnamed = []
    for path in sorted(app.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if name in READERS and READERS[name] not in {keyword.arg for keyword in node.keywords}:
                unnamed.append(f"{path.relative_to(app)}:{node.lineno} {name}")
    assert unnamed == [], f"calls that read a run's text for no one named: {unnamed}"

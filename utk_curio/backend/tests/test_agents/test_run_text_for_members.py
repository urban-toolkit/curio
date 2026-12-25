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

A run handed a saved Node code key of its runner's read what only they may,
whatever datasets it read, and so did every run that read its output, a
validation of a plan's Solve that reuses it in place of running it again
among them. A read that names no one, on a job's thread that
holds no request, reads as no one, so it hands no run's text: whoever the job
is for is not known to have run it or to read what it read. A build is told when a
run's text was withheld from it (``textWithheld``), and a failure withheld
from a Solve does not take the place of the error its own last attempt left.

A run on a result an editor's earlier run kept read what that run had read,
which the result itself says (``KeptStepOutput.reads``): no journal records an
editor's run. On main it was not known, so when alice's run on a result of
bob's failed, bob and his agents read that it failed and not why.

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
    "keyed": "KEYED-ROWS tract,people",
    "fromkey": "FROM-KEY tract,people",
    "fromkey2": "FROM-KEY-AGAIN tract,people",
    "fromtrees": "FROM-TREES elm,oak",
    "fromtrees2": "FROM-TREES-AGAIN elm,oak",
    "failedtrees": "FAILED-ON-TREES elm,oak",
    "gpu": "GPU-ROWS elm,oak",
    "fromgpu": "FROM-GPU elm,oak",
}

#: The saved Node code key alice's ``keyed`` node reads its rows with; a
#: made-up value no service takes.
KEY_VALUE = "made-up-value-for-run-text"
KEYED = {"id": "keyed", "type": CODE, "goal": "show the census rows", "content": (
    "# node keyed\nimport requests\n"
    'rows = requests.get("https://api.census.gov/data", params={"key": curio_secret("census")}).text\n'
    "print(rows)\nreturn rows"
)}
#: ``fromkey`` prints its input, what ``keyed`` returns, and ``fromkey2``
#: prints what ``fromkey`` returns: neither names a key or a dataset.
FROM_KEY = [
    {"id": "fromkey", "type": CODE, "goal": "show what the census rows hold",
     "content": "# node fromkey\nprint(input_0)\nreturn input_0"},
    {"id": "fromkey2", "type": CODE, "goal": "show them again",
     "content": "# node fromkey2\nprint(input_0)\nreturn input_0"},
]
KEY_EDGES = [
    {"id": "keyed-fromkey", "source": "keyed", "target": "fromkey"},
    {"id": "fromkey-fromkey2", "source": "fromkey", "target": "fromkey2"},
]


def _node_of(code: str) -> str:
    """The node a run's code is of: the marker its code starts with."""
    return code.split("# node ", 1)[1].split("\n", 1)[0].strip()


def _reply(node_id: str) -> dict:
    """What the sandbox answers a run of *node_id*: its rows printed, and an
    output named after it, or, for ``failed`` and ``failedtrees``, a traceback
    that quotes them."""
    if node_id.startswith("failed"):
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
        datasets={"salaries": unlisted, "trees": listed, "bus": bobs},
    )


def _another_dataflow(client, flow, nodes: list, edges: list | None = None) -> SimpleNamespace:
    """A second dataflow of alice's, of *nodes* and *edges*, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    resp = client.post("/api/projects", data=json.dumps({
        "name": "Recordings and transit",
        "spec": {"dataflow": {"name": "Recordings and transit", "nodes": nodes, "edges": list(edges or [])}},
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


def _validate(flow, who: str, node_id: str, secrets: dict | None = None, prior_outputs: dict | None = None) -> dict:
    """A validation of *node_id* by *who*, as a Solve's round runs one: the
    datasets resolved as that account, the run journaled in the dataflow,
    handed *secrets*, the saved keys its code names, as a round hands them,
    and *prior_outputs*, the outputs of the nodes a plan's Solve passed in
    its earlier waves, which the run reuses in place of running them."""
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
        collections={}, media_dir=None, **({"secrets": secrets} if secrets else {}),
        **({"prior_outputs": prior_outputs} if prior_outputs else {}),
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


def test_an_editor_reads_none_of_what_the_owners_run_with_her_saved_key_printed(app, client, flow):
    """``keyed`` loads no dataset: it reads census rows with a Node code key
    alice saved, which only her runs are handed. What it printed of them is
    hers alone, from her Play and from a validation of her build."""
    resp = client.put("/api/users/me/connection-keys/census",
                      json={"host": "api.census.gov", "value": KEY_VALUE},
                      headers=auth_headers(flow.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    other = _another_dataflow(client, flow, [KEYED])

    _play(client, other, "alice", "keyed")
    read = _agent_reads(app, other, "bob", "keyed")
    assert PRINTED["keyed"] not in read, f"bob's agent read what alice's Play with her key printed: {read}"

    _validate(other, "alice", "keyed", secrets={"census": KEY_VALUE})
    read = _agent_reads(app, other, "bob", "keyed")
    assert PRINTED["keyed"] not in read, f"bob's agent read what alice's validation with her key printed: {read}"


def _keyed_flow(client, flow) -> SimpleNamespace:
    """A dataflow of alice's, bob invited: ``keyed`` reads census rows with a
    saved key, ``fromkey`` prints what ``keyed`` returns, and ``fromkey2``
    what ``fromkey`` returns."""
    return _another_dataflow(client, flow, [KEYED, *FROM_KEY], edges=KEY_EDGES)


def _plan_solve_with_a_key(other, who: str) -> None:
    """What a plan Solve of *who*'s validates of ``keyed`` and ``fromkey``,
    wave by wave: ``keyed``, handed *who*'s saved key, then ``fromkey``,
    which reuses the output ``keyed`` passed with (the batch's
    ``prior_outputs``) and is handed no key, since its own code names none
    (``VerifiedRounds._round_secrets``)."""
    _validate(other, who, "keyed", secrets={"census": KEY_VALUE})
    _validate(other, who, "fromkey", prior_outputs={"keyed": {"path": "art-keyed", "dataType": "dataframe"}})


def test_an_editor_reads_none_of_what_a_node_printed_of_the_owners_keyed_run_in_her_plan_solve(
    app, client, flow,
):
    """alice's plan Solve passes ``keyed`` with her key, then validates
    ``fromkey``, which prints the rows ``keyed`` read, reusing its output
    rather than running it again. What ``fromkey`` printed read what her key
    read: bob's agent and his build's node context hold none of it."""
    other = _keyed_flow(client, flow)
    _plan_solve_with_a_key(other, "alice")

    read = _agent_reads(app, other, "bob", "fromkey")
    assert PRINTED["fromkey"] not in read, (
        f"bob's agent read what fromkey printed of alice's keyed rows in her plan Solve: {read}"
    )
    context = json.dumps(_build_context(other, "bob", "fromkey"))
    for node_id in ("keyed", "fromkey"):
        assert PRINTED[node_id] not in context, (
            f"bob's build was handed what {node_id} printed of alice's keyed rows: {context}"
        )


def test_the_owner_reads_none_of_what_a_node_printed_of_an_editors_keyed_run_in_his_plan_solve(
    app, client, flow,
):
    """The other way round: bob's plan Solve passes ``keyed`` with a key of
    his, then ``fromkey`` reusing its output, both journaled in alice's
    dataflow. Neither her agent nor her node reads what ``fromkey`` printed
    of his rows."""
    other = _keyed_flow(client, flow)
    _plan_solve_with_a_key(other, "bob")

    read = _agent_reads(app, other, "alice", "fromkey")
    assert PRINTED["fromkey"] not in read, (
        f"alice's agent read what fromkey printed of bob's keyed rows in his plan Solve: {read}"
    )
    shown = json.dumps(_node_runtime(client, other, "alice", "fromkey"))
    assert PRINTED["fromkey"] not in shown, f"alice's node read what fromkey printed of bob's keyed rows: {shown}"


def test_a_play_downstream_of_a_reused_keyed_run_prints_nothing_to_an_editor(app, client, flow):
    """After alice's plan Solve, she plays ``fromkey2`` on what ``fromkey``
    returned: it read what ``fromkey``'s run read, her key's rows, which is
    not known to anyone but her, so bob's agent reads none of what it printed."""
    other = _keyed_flow(client, flow)
    _plan_solve_with_a_key(other, "alice")
    _play(client, other, "alice", "fromkey2", {"path": "art-fromkey", "dataType": "dataframe"})

    read = _agent_reads(app, other, "bob", "fromkey2")
    assert PRINTED["fromkey2"] not in read, (
        f"bob's agent read what alice's Play of fromkey2 printed of her keyed rows: {read}"
    )


def test_an_editors_build_is_told_that_a_runs_text_was_withheld_from_it(client, flow):
    """The node context bob's build is handed says when a run's text was
    withheld from him (``textWithheld``), so the build knows the run printed
    what it may not read, and does not guess at it; a run whose text he
    reads says nothing of the kind."""
    _play(client, flow, "alice", "failed")
    _play(client, flow, "alice", "trees")

    withheld = _build_context(flow, "bob", "failed")["runtime"]
    assert withheld.get("textWithheld") is True, (
        f"bob's build was not told the text of alice's failed run was withheld: {withheld}"
    )
    assert withheld["status"] == "error" and "message" not in withheld, withheld
    shown = _build_context(flow, "bob", "trees")["runtime"]
    assert "textWithheld" not in shown and PRINTED["trees"] in shown["message"], shown


def test_a_failure_withheld_from_an_editor_leaves_his_solve_its_own_last_error(client, flow, monkeypatch):
    """bob's Solve tried ``failed`` and failed on an error of its own; then
    alice played it, and it failed on her salaries. On his Solve's next pass
    her failure, whose text he may not read, says that the node's code
    failed and not why: it does not take the place of the error his own
    last attempt left, which the pass still carries, and the pass still
    starts from the node's code."""
    from utk_curio.backend.app.agents.application.solve import rounds

    _play(client, flow, "alice", "failed")
    batch, spec, nodes = _batch(flow, "bob")
    own = "NameError: name 'stops' is not defined"
    batch.results["failed"] = {"status": "failed", "attempts": [
        {"verdict": "fail", "kind": "execution-error", "stderrTail": own, "code": "# node failed\nreturn stops"},
    ]}
    handed: dict = {}

    def _rounds(*_args, **kwargs):
        handed.update(kwargs)
        return iter(())

    monkeypatch.setattr(rounds, "_verified_content_rounds", _rounds)
    batch._run_verified_worker("failed", nodes["failed"], spec, None)

    carried = handed.get("carry_forward") or {}
    assert carried.get("error") == own, (
        f"alice's withheld failure took the place of the error bob's own last attempt left: {handed}"
    )
    assert handed["start_from_current"] is True, handed
    assert PRINTED["failed"] not in json.dumps(handed.get("recorded_failure")), handed


# ---------------------------------------------------------------------------
# A read that names no one
# ---------------------------------------------------------------------------

def test_a_read_on_a_jobs_thread_that_names_no_one_reads_no_ones_text(app, client, flow):
    """A job's thread holds no request. A read of a run's text there that
    names no one is for whoever the job is for, who may be any member: it
    reads as no one, and hands neither alice's text nor bob's, though it
    still says how each run went."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.domain import node_context
    from utk_curio.backend.app.projects import storage as projects_storage

    _salaries_and_what_printed_them(client, flow)
    _validate(flow, "bob", "bus")
    spec = projects_storage.read_spec(flow.key, flow.pid)
    seen: dict = {}

    def job():
        try:
            with app.app_context():
                seen["reads"] = {node_id: tools.execute_read_tool(
                    "node.runtime.read", user_key=flow.key, project_id=flow.pid,
                    target={"kind": "node", "targetId": node_id}, params={},
                ) for node_id in ("salaries", "bus")}
                seen["context"] = node_context.compose_node_context(flow.key, flow.pid, spec, "printed")
        except Exception as error:  # noqa: BLE001 - the test reports it
            seen["error"] = repr(error)

    thread = threading.Thread(target=job)
    thread.start()
    thread.join(timeout=60)
    assert not thread.is_alive() and "error" not in seen, seen

    for node_id, (status, text) in seen["reads"].items():
        assert status == "ok", text
        assert PRINTED[node_id] not in text, f"a read that names no one handed what {node_id} printed: {text}"
        assert json.loads(text)["status"] == "ok", text
    context = json.dumps(seen["context"])
    for node_id in ("salaries", "printed"):
        assert PRINTED[node_id] not in context, (
            f"a node context composed for no one holds what alice's {node_id} printed: {context}"
        )
    assert seen["context"]["runtime"]["status"] == "ok", seen["context"]["runtime"]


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


def test_an_editors_node_reads_how_the_owners_runs_went_and_their_text_once_their_datasets_resolve_for_him(
    client, flow,
):
    """bob's canvas reads alice's runs as his agent does (``GET /nodeRuntime``,
    the node's Last run). On main it read his own store, where her dataflow
    keeps nothing, so it showed nothing of them, not even how they went. Her
    runs on her salaries, which the dataflow does not list, show him their
    status, where they ran, when and for how long, and none of what they
    printed; her chart's render report shows him its kind and status. Her run
    on her street trees, which it lists, shows him what it printed. Once she
    lists her salaries, so do the runs on them."""
    _play(client, flow, "alice", "salaries")
    _play(client, flow, "alice", "failed")
    _play(client, flow, "alice", "trees")
    reported = client.post("/nodeRuntime", json={
        "dataflowId": flow.pid, "nodeId": "trees", "status": "error",
        "message": f"the chart drew nothing of {PRINTED['trees']}", "kind": "empty-render",
    }, headers=auth_headers(flow.tokens["alice"]))
    assert reported.status_code == 204, reported.get_data(as_text=True)

    for node_id, status in (("salaries", "ok"), ("failed", "error")):
        answer = _node_runtime(client, flow, "bob", node_id)
        run = answer["run"]
        assert run is not None, f"bob's node read nothing of alice's run of {node_id}: {answer}"
        assert run["status"] == status and run["origin"] == "sandbox", run
        assert run.get("startedAt") and isinstance(run.get("durationMs"), int), run
        assert run.get("textWithheld") is True, run
        assert PRINTED[node_id] not in json.dumps(answer), f"bob's node read what alice's {node_id} printed: {answer}"
        assert "ranBy" not in run and "reads" not in run, run
    trees = _node_runtime(client, flow, "bob", "trees")
    assert trees["run"] is not None and PRINTED["trees"] in (trees["run"].get("stdoutTail") or ""), trees
    render = trees["render"]
    assert render is not None, f"bob's node read nothing of alice's render report: {trees}"
    assert render["status"] == "error" and render.get("kind") == "empty-render", render
    assert render.get("startedAt") and render.get("textWithheld") is True, render
    assert "drew nothing" not in json.dumps(render), render

    _install(client, flow.tokens["alice"], flow.pid, flow.datasets["salaries"])
    for node_id in ("salaries", "failed"):
        answer = _node_runtime(client, flow, "bob", node_id)
        assert PRINTED[node_id] in json.dumps(answer), (
            f"bob's node does not read what alice's {node_id} printed once she lists her salaries: {answer}"
        )


def test_an_editor_reads_what_his_own_validation_printed(app, client, flow):
    """The member who ran it reads everything: bob's validation of ``bus``,
    on his own bus stops, in alice's journal, still shows him its rows."""
    _validate(flow, "bob", "bus")

    assert PRINTED["bus"] in _agent_reads(app, flow, "bob", "bus")
    assert PRINTED["bus"] in str(_build_context(flow, "bob", "bus")["runtime"].get("message") or "")


def test_the_owner_reads_what_an_editors_validation_on_her_listed_dataset_printed(app, client, flow):
    """bob's build validates ``trees``, on the street trees alice's dataflow
    lists, and the run is journaled in her dataflow: her agent and her node
    read what it printed, since the trees resolve for her own runs too."""
    _validate(flow, "bob", "trees")

    assert PRINTED["trees"] in _agent_reads(app, flow, "alice", "trees")
    assert PRINTED["trees"] in json.dumps(_node_runtime(client, flow, "alice", "trees"))


def test_the_owners_chat_turn_reads_what_her_own_run_printed(client, flow, monkeypatch):
    """alice asks her Researcher, attached to ``salaries``, what it printed.
    The turn runs as a job, on a thread of its own, in her request taken on
    again (``turn_jobs``, ``askers.as_asked``), and its tool round names no
    reader, so its ``node.runtime.read`` reads as that request's account,
    hers: the model is handed what her own run printed. A read for no one
    hands no run's text, so this is the path a chat turn's reads hang on."""
    _play(client, flow, "alice", "salaries")
    calls: list = []

    def _fake_stream(config, messages, usage_out=None, **kwargs):
        calls.append(messages)
        if len(calls) == 1:
            yield '```curio.v1\n{"toolRequest": {"tool": "node.runtime.read", "params": {}}}\n```'
        else:
            yield "It printed her salaries."

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.stream_chat_turn", _fake_stream)
    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn",
                        lambda config, messages, **kwargs: "Her salaries")
    headers = auth_headers(flow.tokens["alice"])
    coord = "agent.curio.researcher@1"
    client.post(f"/api/agents/projects/{flow.pid}/install", data=json.dumps({"coord": coord}), headers=headers)
    attached = client.post(f"/api/agents/projects/{flow.pid}/attachments", data=json.dumps({
        "coord": coord, "target": {"kind": "node", "targetId": "salaries"},
    }), headers=headers)
    assert attached.status_code == 201, attached.get_data(as_text=True)
    resp = client.post(
        f"/api/agents/projects/{flow.pid}/attachments/{attached.get_json()['attachmentId']}/run/stream",
        data=json.dumps({"message": "What did salaries print?"}), headers=headers,
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    resp.get_data(as_text=True)  # followed to the turn's end

    assert len(calls) == 2, calls
    handed = calls[1][-1]["content"]
    assert handed.startswith("[tool result] node.runtime.read: ok"), handed
    assert PRINTED["salaries"] in handed, f"alice's own chat turn was not handed what her own run printed: {handed}"


# ---------------------------------------------------------------------------
# Runs on a result an editor's earlier run kept
# ---------------------------------------------------------------------------

def _on_the_trees(client, flow) -> SimpleNamespace:
    """A second dataflow of alice's, bob invited, that lists her street trees:
    ``trees`` loads them, ``fromtrees`` prints what it returns and
    ``failedtrees`` fails on it, ``fromtrees2`` prints what ``fromtrees``
    returns, and ``fromgpu`` what the browser made of ``gpu``."""
    other = _another_dataflow(client, flow, [
        _node("trees", flow.datasets["trees"]), *(
            _node(node_id, None) for node_id in ("fromtrees", "fromtrees2", "failedtrees", "gpu", "fromgpu")
        ),
    ])
    _install(client, flow.tokens["alice"], other.pid, flow.datasets["trees"])
    return other


def _output_of(node_id: str) -> dict:
    """The input a node reads what a run of *node_id* returned by."""
    return {"path": f"art-{node_id}", "dataType": "dataframe"}


def test_an_editor_reads_what_the_owners_plays_on_his_earlier_result_printed(app, client, flow):
    """bob plays ``trees``, and alice plays two nodes on his result: one
    prints its rows, one fails with a traceback that quotes them. They are of
    the street trees, which bob may read, so his agent, his node and his build
    read both. alice's page is told nothing of what her runs read."""
    other = _on_the_trees(client, flow)
    _play(client, other, "bob", "trees")

    for node_id in ("fromtrees", "failedtrees"):
        reply = _play(client, other, "alice", node_id, _output_of("trees"))
        assert "reads" not in reply, reply
        read = _agent_reads(app, other, "bob", node_id)
        assert PRINTED[node_id] in read, f"bob's agent did not read what alice's {node_id} printed: {read}"
        shown = _node_runtime(client, other, "bob", node_id)["run"]
        assert PRINTED[node_id] in json.dumps(shown), f"bob's node did not read what alice's {node_id} printed: {shown}"
        assert "textWithheld" not in shown and "reads" not in shown and "ranBy" not in shown, shown
        runtime = _build_context(other, "bob", node_id)["runtime"]
        assert PRINTED[node_id] in str(runtime.get("message") or ""), runtime


def test_an_editor_reads_what_a_run_on_two_earlier_results_in_a_row_printed(app, client, flow):
    """bob plays ``trees``, then ``fromtrees`` on it, and alice plays
    ``fromtrees2`` on that: it read what bob's first run had."""
    other = _on_the_trees(client, flow)
    _play(client, other, "bob", "trees")
    _play(client, other, "bob", "fromtrees", _output_of("trees"))

    _play(client, other, "alice", "fromtrees2", _output_of("fromtrees"))

    read = _agent_reads(app, other, "bob", "fromtrees2")
    assert PRINTED["fromtrees2"] in read, f"bob's agent did not read what alice's fromtrees2 printed: {read}"


def test_an_editor_reads_what_a_run_on_one_value_of_an_earlier_result_printed(app, client, flow, monkeypatch):
    """bob's run of ``trees`` hands on several values, each stored under a
    name of its own, and alice plays ``fromtrees`` on one of them."""
    from utk_curio.backend.app.runs import kept

    other = _on_the_trees(client, flow)
    with monkeypatch.context() as stored:
        stored.setattr(kept, "describe_session", lambda _session: {"bytes": 10, "ids": ["art-trees", "art-trees-2"]})
        _play(client, other, "bob", "trees")

    _play(client, other, "alice", "fromtrees", _output_of("trees-2"))

    read = _agent_reads(app, other, "bob", "fromtrees")
    assert PRINTED["fromtrees"] in read, f"bob's agent did not read what alice's fromtrees printed: {read}"


def _reads_only_how_it_went(app, client, other, node_id: str) -> None:
    """bob reads how alice's last run of *node_id* went, and none of its text."""
    read = _agent_reads(app, other, "bob", node_id)
    shown = _node_runtime(client, other, "bob", node_id)["run"]
    for text in (read, json.dumps(shown)):
        assert PRINTED[node_id] not in text, f"bob read what alice's {node_id} printed: {text}"
    assert shown["status"] == "ok" and shown.get("startedAt") and shown.get("textWithheld") is True, shown


def test_an_editor_reads_none_of_what_a_run_on_what_a_browser_made_printed(app, client, flow):
    """guard: a browser ran ``gpu`` on what ``trees`` returned, and bob's
    canvas stored what it made. What the document of ``gpu`` loads itself is
    not known here, only what its input had read, so what alice's play on it
    printed is hers alone."""
    other = _on_the_trees(client, flow)
    _play(client, other, "bob", "trees")
    drew = client.post("/processJavaScriptCode", data=json.dumps({
        "code": "// # node gpu\nconst __wrapper = [1, 2];\nreturn __wrapper;", "nodeType": "AUTK_GRAMMAR",
        "nodeId": "gpu", "dataflowId": other.pid, "input": "", "inputTypes": [], "saveOutputDataset": False,
        "resultOf": {"nodeType": "curio.builtin/autk-grammar@1", "inputSlots": [0], "input": _output_of("trees"),
                     "code": json.dumps({"compute": [{"type": "gpgpu", "shader": "x"}]})},
    }), headers=auth_headers(flow.tokens["bob"]))
    assert drew.status_code == 200 and drew.get_json()["output"]["path"] == "art-gpu", drew.get_data(as_text=True)

    _play(client, other, "alice", "fromgpu", _output_of("gpu"))

    _reads_only_how_it_went(app, client, other, "fromgpu")


def test_an_editor_reads_none_of_what_a_run_on_a_result_that_does_not_say_what_it_read_printed(app, client, flow):
    """guard: a result kept before results said what their runs had read."""
    from utk_curio.backend.app.runs import kept

    other = _on_the_trees(client, flow)
    kept.keep(other.pid, "trees", "a-key", "kept-before", _output_of("trees"),
              made_by=kept.account_private(flow.people["bob"].id))

    _play(client, other, "alice", "fromtrees", _output_of("trees"))

    _reads_only_how_it_went(app, client, other, "fromtrees")


def test_an_editor_reads_none_of_what_the_owners_runs_on_a_result_her_saved_key_made_printed(app, client, flow):
    """guard: alice plays ``keyed`` with her key, ``fromkey`` on it and
    ``fromkey2`` on that: every one read what only she may."""
    resp = client.put("/api/users/me/connection-keys/census",
                      json={"host": "api.census.gov", "value": KEY_VALUE}, headers=auth_headers(flow.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    other = _keyed_flow(client, flow)

    _play(client, other, "alice", "keyed")
    _play(client, other, "alice", "fromkey", _output_of("keyed"))
    _play(client, other, "alice", "fromkey2", _output_of("fromkey"))

    for node_id in ("keyed", "fromkey", "fromkey2"):
        _reads_only_how_it_went(app, client, other, node_id)


def test_what_a_run_read_is_not_found_on_a_visitors_result_or_on_one_a_saved_key_made(client, flow):
    """The one lookup asks the kept results as no member, so it finds what
    bob's run had read, and nothing on a dashboard visitor's result or on one
    his key or alice's made, though each says what its run had read."""
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.runs import kept

    read = {"datasets": [flow.datasets["trees"]], "collections": []}
    bob = kept.account_private(flow.people["bob"].id)
    results = {"art-bobs": (bob, None), "art-visitors": (kept.MADE_BY_VIEWER, None),
               "art-his-key": (bob, bob), "art-her-key": (kept.MADE_BY_OWNER, kept.OWNER_ONLY)}
    for name, (made_by, private_to) in results.items():
        kept.keep(flow.pid, "trees", f"key-{name}", f"kept-{name}", {"path": name, "dataType": "dataframe"},
                  made_by=made_by, private_to=private_to, reads=read)

    found = runtime_journal.reads_of_outputs(flow.key, flow.pid, list(results))
    assert dict(zip(results, found)) == {
        "art-bobs": read, "art-visitors": None, "art-his-key": None, "art-her-key": None,
    }


# ---------------------------------------------------------------------------
# What a read costs
# ---------------------------------------------------------------------------

def test_a_plan_solve_looks_up_a_dataset_once_for_all_its_reads_of_a_runs_text(client, flow, monkeypatch):
    """The builds of bob's plan Solve each read alice's runs on her salaries:
    the batch's pool looks her salaries up for him once, as it looks up the
    paths its rounds read, and its later reads use what that lookup found.
    The builds run as the pool's threads run them (``_on_a_pool_thread``)."""
    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    _salaries_and_what_printed_them(client, flow)
    batch, spec, nodes = _batch(flow, "bob")
    asked: list = []
    resolve = DatasetCatalogService.resolve_execution_paths

    def counted(self, ids, *args, **kwargs):
        asked.append(sorted(ids))
        return resolve(self, ids, *args, **kwargs)

    monkeypatch.setattr(DatasetCatalogService, "resolve_execution_paths", counted)
    builds = batch._on_a_pool_thread(
        lambda: [batch._worker_inputs(node_id, nodes[node_id], spec, None)["nodeContext"]
                 for node_id in ("salaries", "printed")],
    )
    contexts = builds()

    assert len(asked) == 1, f"the batch looked alice's salaries up for bob more than once: {asked}"
    for context in contexts:
        assert PRINTED["salaries"] not in json.dumps(context), context


def test_a_lookup_that_fails_is_not_kept_for_the_rest_of_a_plan_solve(client, flow, monkeypatch):
    """On bob's plan Solve, the lookup of whether he may read alice's street
    trees fails: the build it was for reads none of what her run on them
    printed, failing closed. The batch keeps nothing of a lookup that
    failed, so once the database answers again the next build looks again,
    and reads it: the trees her dataflow lists are his to read."""
    from utk_curio.backend.app.datasets.service import DatasetCatalogService
    from utk_curio.backend.app.execution import run_text

    _play(client, flow, "alice", "trees")
    batch, spec, nodes = _batch(flow, "bob")
    failing = {"now": True}
    resolve = DatasetCatalogService.resolve_execution_paths

    def flaky(self, ids, *args, **kwargs):
        if failing["now"]:
            raise RuntimeError("the database went away")
        return resolve(self, ids, *args, **kwargs)

    monkeypatch.setattr(DatasetCatalogService, "resolve_execution_paths", flaky)
    build = run_text.carrying(
        lambda: batch._worker_inputs("trees", nodes["trees"], spec, None)["nodeContext"]["runtime"],
        batch.dataset_lookups, batch.text_lookups,
    )
    first = build()
    failing["now"] = False
    second = build()

    assert first.get("textWithheld") is True and "message" not in first, first
    assert PRINTED["trees"] in str(second.get("message") or ""), (
        f"the batch kept a lookup that failed, so bob's next build reads no text of the listed trees' run: {second}"
    )


# ---------------------------------------------------------------------------
# Every reader names who reads
# ---------------------------------------------------------------------------

#: The app's readers of a run's text, and the keyword each call names its
#: reader with. A call that names no one reads as the request's account, else
#: as no one, who reads no run's text: on a job's thread, which holds no
#: request, the person the job is for reads only what a call names them for.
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

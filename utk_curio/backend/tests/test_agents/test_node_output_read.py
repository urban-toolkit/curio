"""``node.output.read``: what a node made, as the asker's canvas shows it.

alice owns a dataflow, a Python node feeding a chart, beside an Autark map
that loads its own data, and invited bob to edit it; carol was never invited.
Each asker, alice, bob, carol and a run for no one, reads the dataflow's last
result of a node, whoever ran it, else its saved output, and never a dashboard
viewer's; one a saved key of bob's made he alone reads. A chart's output is
what it is given. A node only a browser runs has none on the server, and a node
of another dataflow is not this one's. What a read holds keeps none of the
asker's saved keys, and a read past the byte cap reads nothing. A hosted guest
with a copy of an example reads its own play's output, and one without reads
the example's saved output.

The sandbox is a fake, as in ``test_runs/test_editor_runs_kept.py``: a play
answers an artifact of its own, and a read of an output's first rows answers a
table that names the output it read.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
AUTARK = "curio.builtin/autk-grammar"
TOKENS = {"bob": "bob-token-for-output-reads", "carol": "carol-token-for-output-reads"}
#: A stand-in for a saved key of bob's: its name, its host and its value. None is a real key.
BOB_KEY = ("bobs-weather", "weather.bob.example", "not-a-real-key-bob-0042")
#: Two visitors' sign-ins to the shared guest account.
VISITOR_A = "output-reads-visitor-a"
VISITOR_B = "output-reads-visitor-b"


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


@pytest.fixture()
def sandbox(monkeypatch):
    """A play answers an artifact of its own, named after its node and its
    turn. A read of an output's first rows answers a table whose ``made``
    names the output it read and whose ``note`` holds what ``cells`` gives
    it, and is noted with what it names."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import output_reads

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    state = {"made": {}, "plays": 0, "reads": [], "cells": {}}

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        state["plays"] += 1
        made = f"art-{node}-{state['plays']}"
        state["made"][body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": "dataframe"}})

    def sessions(method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state["made"].get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})

    def read(method, path, *, label, timeout, **kwargs):
        params = dict(kwargs["params"])
        state["reads"].append({**params, "account": kwargs.get("account")})
        name = params["fileName"]
        return _Reply({
            "dataType": "dataframe", "data": {"made": [name], "note": [state["cells"].get(name, "")]},
            "totalRows": 40,
        })

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    monkeypatch.setattr(output_reads, "sandbox_request", read)
    return state


def _account(db, username: str):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKENS[username]))
    db.session.commit()
    return user


@pytest.fixture()
def people(db, user_and_token, tmp_curio):
    alice, alice_token = user_and_token
    return SimpleNamespace(
        alice=alice, bob=_account(db, "bob"), carol=_account(db, "carol"),
        tokens={"alice": alice_token, **TOKENS},
    )


def _content(node: str) -> str:
    return f"# node {node}\nreturn input_0"


def _nodes() -> list:
    return [
        {"id": "a", "type": CODE, "content": _content("a")},
        {"id": "chart", "type": CHART, "content": "{}"},
        # It loads a layer of its own and draws it, so only a browser runs it.
        {"id": "map", "type": AUTARK, "content": json.dumps({"data": [{"name": "parks"}], "map": {}})},
    ]


def _dataflow(client, token, name, nodes, edges=()) -> str:
    resp = client.post("/api/projects", data=json.dumps({
        "name": name,
        "spec": {"dataflow": {"name": name, "nodes": list(nodes), "edges": list(edges)}},
        "outputs": [],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _alices(client, people) -> str:
    """alice's dataflow, a to its chart beside the map, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access

    project_id = _dataflow(
        client, people.tokens["alice"], "Street trees", _nodes(),
        [{"id": "a-chart", "source": "a", "target": "chart", "targetHandle": "in"}],
    )
    access.add_editor(people.alice, project_id, "bob")
    return project_id


def _as_a_play_posts(code: str) -> str:
    """``playIndent`` in ``PythonInterpreter.ts``."""
    return "".join("    " + line + "\n" for line in code.split("\n"))


def _play(client, token, project_id, node) -> str:
    """A play posted as the canvas posts it, so the dataflow keys it as a run
    of its step: its output's name."""
    resp = client.post("/processPythonCode", data=json.dumps({
        "code": _as_a_play_posts(_content(node)), "nodeType": f"{CODE}@1",
        "nodeId": node, "dataflowId": project_id, "input": "", "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["output"]["path"]


def _record_as_saved(user_key, project_id, names: dict):
    """*names* (``{node id: output name}``) recorded as the nodes' saved
    outputs, each with a computed dataset of its node, as a save records them."""
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects import storage

    for node in names:
        install_computed_file_for_node(user_key, b"a\n1\n", f"{node}.csv", "csv", node_id=node, dataflow_id=project_id)
    storage.record_outputs(user_key, project_id, [{"node_id": node, "filename": name} for node, name in names.items()])


def _a_viewers_result(db, project_id, node, name):
    """A dashboard viewer's run's kept output of *node*, newer than alice's
    and under the key hers is kept under."""
    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
    from utk_curio.common.kept_sessions import new_session_id

    hers = KeptStepOutput.query.filter_by(project_id=project_id, node_id=node, made_by=kept.MADE_BY_OWNER).one()
    now = naive_utc_now()
    db.session.add(KeptStepOutput(
        project_id=project_id, node_id=node, step_key=hers.step_key, session_id=new_session_id(),
        output=json.dumps({"path": name, "dataType": "dataframe"}), output_path=name,
        artifact_ids=json.dumps([name]), size_bytes=10, made_by=kept.MADE_BY_VIEWER,
        created_at=now, used_at=now,
    ))
    db.session.commit()


def _ask(app, owner_key, project_id, node_id, user=None, token=None):
    """``(status, text)`` of node.output.read of *node_id*, asked by *user*
    in a request signed in as *token*, as a chat turn's job asks it, or, with
    no *user*, by no one, signed in to nothing. pytest-flask holds a request
    through each test, whose ``g`` the requests made in it share: a read
    takes off the user it put there, and no one's read any user left there."""
    from flask import g

    from utk_curio.backend.app.agents.application import tools

    def ask():
        return tools.execute_read_tool(
            "node.output.read", user_key=owner_key, project_id=project_id, target=None,
            params={"nodeId": node_id}, reader=user,
        )

    if user is None:
        g.pop("user", None)
        return ask()
    with app.test_request_context(headers={"Authorization": f"Bearer {token}"}):
        g.user = user
        try:
            return ask()
        finally:
            g.pop("user", None)


def _read(app, owner_key, project_id, node_id, user=None, token=None) -> dict:
    status, text = _ask(app, owner_key, project_id, node_id, user, token)
    assert status == "ok", text
    return json.loads(text)


def _made(read: dict):
    """``(where the read came from, the output it read)``."""
    return read["source"], read["output"]["sampleRows"][0]["made"]


def _reads_of_each(app, people, project_id, node_id="a") -> dict:
    """What each asker's read of *node_id* answers, by who asks."""
    owner_key = str(people.alice.id)
    askers = {who: (getattr(people, who), people.tokens[who]) for who in ("alice", "bob", "carol")}
    return {
        **{who: _read(app, owner_key, project_id, node_id, *asker) for who, asker in askers.items()},
        "no one": _read(app, owner_key, project_id, node_id),
    }


def test_each_asker_reads_the_dataflows_last_result_else_its_saved_output_and_never_a_viewers(
    app, client, db, people, sandbox,
):
    """guard, the owner's rule: a result is the dataflow's, whoever ran it.
    Whoever asks, it is read for the account whose run made it, a saved
    output for the owner's."""
    project_id = _alices(client, people)
    _record_as_saved(str(people.alice.id), project_id, {"a": "saved-a"})
    everyone = ("alice", "bob", "carol", "no one")
    before = _reads_of_each(app, people, project_id)
    hers = _play(client, people.tokens["alice"], project_id, "a")
    after_hers = _reads_of_each(app, people, project_id)
    his = _play(client, people.tokens["bob"], project_id, "a")
    _a_viewers_result(db, project_id, "a", "art-a-viewer")
    after_his = _reads_of_each(app, people, project_id)

    assert [{who: _made(read) for who, read in reads.items()} for reads in (before, after_hers, after_his)] == [
        dict.fromkeys(everyone, made) for made in (("saved", "saved-a"), ("last", hers), ("last", his))
    ]
    alices, bobs = str(people.alice.id), str(people.bob.id)
    assert [read["account"] for read in sandbox["reads"]] == [alices] * 8 + [bobs] * 4
    # The shape a Solve reads: its kind, columns, the table's rows and its first rows.
    assert after_hers["alice"]["output"]["kind"] == "table"
    assert after_hers["alice"]["output"]["rowCount"] == 40
    assert [column["name"] for column in after_hers["alice"]["output"]["columns"]] == ["made", "note"]
    assert "art-a-viewer" not in json.dumps([sandbox["reads"], after_his])


def test_a_result_a_saved_key_made_is_read_by_its_runner_alone(app, client, people, sandbox, monkeypatch):
    """bob's play used a key he saved: his agent reads what it made, everyone
    else's the result before it."""
    from utk_curio.backend.app.execution import node_exec

    project_id = _alices(client, people)
    hers = _play(client, people.tokens["alice"], project_id, "a")
    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"k": "v"})
    his = _play(client, people.tokens["bob"], project_id, "a")

    assert {who: _made(read) for who, read in _reads_of_each(app, people, project_id).items()} == {
        "alice": ("last", hers), "bob": ("last", his), "carol": ("last", hers), "no one": ("last", hers),
    }


def test_every_read_names_a_session_and_one_of_a_saved_output_reads_its_file(app, client, db, people, sandbox):
    """A read of the dataflow's last result goes under the kept session that
    made it, whoever asks; one of a saved output under a session of its own,
    and reads the saved output's file."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.common.kept_sessions import is_kept_session, new_session_id
    from utk_curio.sandbox.util.parsers import session_may_read

    owner_key = str(people.alice.id)
    project_id = _alices(client, people)
    _record_as_saved(owner_key, project_id, {"a": "saved-a"})
    _read(app, owner_key, project_id, "a")
    hers = _play(client, people.tokens["alice"], project_id, "a")
    made_in = KeptStepOutput.query.filter_by(project_id=project_id, output_path=hers).one().session_id

    _read(app, owner_key, project_id, "a", people.alice, people.tokens["alice"])
    _read(app, owner_key, project_id, "a")
    saved, *last = sandbox["reads"]
    alone = output_reads.output_read(None, project_id, "saved-a", sign_in=None)

    assert [(read["fileName"], read["sessionId"], read.get("savedPath")) for read in last] == [(hers, made_in, None)] * 2
    assert saved["fileName"] == "saved-a" and saved["savedPath"]
    for session in (saved["sessionId"], alone.session):
        assert session and not is_kept_session(session) and session not in people.tokens.values()
        assert not any(
            session_may_read(stored, session)
            for stored in (made_in, new_session_id(), people.tokens["alice"], people.tokens["bob"])
        )
    # Read for the owner's account, as a dashboard's page reads a saved output.
    assert saved["account"] == owner_key == output_reads.reader_account(None, project_id)
    assert output_reads.reader_account(people.bob, project_id, alone) == owner_key
    assert all(read["maxRows"] == 3 for read in sandbox["reads"])


def test_a_charts_output_is_the_data_it_is_given(app, client, people, sandbox):
    owner_key = str(people.alice.id)
    project_id = _alices(client, people)
    hers = _play(client, people.tokens["alice"], project_id, "a")

    read = _read(app, owner_key, project_id, "chart", people.alice, people.tokens["alice"])

    assert _made(read) == ("last", hers)


def test_a_node_only_a_browser_runs_has_no_output_on_the_server(app, client, people, sandbox):
    owner_key = str(people.alice.id)
    project_id = _alices(client, people)
    _record_as_saved(owner_key, project_id, {"map": "saved-map"})

    read = _read(app, owner_key, project_id, "map", people.alice, people.tokens["alice"])

    assert read == {"nodeId": "map", "status": "browser-only"}
    assert sandbox["reads"] == []


def test_a_node_with_no_result_and_no_saved_output_has_none(app, client, people, sandbox):
    owner_key = str(people.alice.id)
    project_id = _alices(client, people)

    read = _read(app, owner_key, project_id, "a", people.bob, people.tokens["bob"])

    assert read == {"nodeId": "a", "status": "no-output"}


def test_a_node_of_another_dataflow_is_not_in_this_one(app, client, people, sandbox):
    from utk_curio.backend.app.agents.domain import agent_text

    owner_key = str(people.alice.id)
    project_id = _alices(client, people)
    _dataflow(client, people.tokens["alice"], "Elsewhere", [{"id": "elsewhere", "type": CODE, "content": _content("e")}])

    status, text = _ask(app, owner_key, project_id, "elsewhere", people.alice, people.tokens["alice"])

    assert (status, text) == ("error", agent_text.message("tools.node-not-in-spec", node_id=repr("elsewhere")))
    assert sandbox["reads"] == []


def test_a_saved_key_in_a_cell_comes_back_redacted(app, client, people, sandbox):
    from utk_curio.backend.app.users.connection_keys import default_store

    owner_key = str(people.alice.id)
    project_id = _alices(client, people)
    name, host, value = BOB_KEY
    default_store().put(str(people.bob.id), name, host, value, "query:key")
    his = _play(client, people.tokens["bob"], project_id, "a")
    sandbox["cells"][his] = f"https://{host}/v1?key={value}"

    status, text = _ask(app, owner_key, project_id, "a", people.bob, people.tokens["bob"])

    assert status == "ok", text
    assert value not in text
    assert f"«redacted:{name}»" in json.loads(text)["output"]["sampleRows"][0]["note"]


def test_a_read_past_the_byte_cap_reads_nothing(app, client, people, sandbox, monkeypatch):
    from utk_curio.backend.app.agents.application import node_outputs

    owner_key = str(people.alice.id)
    project_id = _alices(client, people)
    hers = _play(client, people.tokens["alice"], project_id, "a")
    sandbox["cells"][hers] = "x" * (node_outputs.MAX_BYTES + 1)

    read = _read(app, owner_key, project_id, "a", people.alice, people.tokens["alice"])

    assert read == {"nodeId": "a", "source": "last", "output": {"status": "too-large"}}


@pytest.fixture()
def example(client, db, monkeypatch, tmp_curio):
    """An example the shared guest owns, one node a, saved as the local guest
    saves one, with sign-in off, its output saved. The visitors come with it
    on, as on a Curio started with ``--deploy``, and each opens it once, as
    their canvases do."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.users.models import User, UserSession

    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    db.session.add(UserSession(user_id=guest.id, token=VISITOR_A))
    db.session.add(UserSession(user_id=guest.id, token=VISITOR_B))
    db.session.commit()
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    example_id = _dataflow(client, VISITOR_A, "Example", [{"id": "a", "type": CODE, "content": _content("a")}])
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    _record_as_saved(GUEST_KEY, example_id, {"a": "saved-example-a"})
    for token in (VISITOR_A, VISITOR_B):
        resp = client.get(f"/api/projects/{example_id}", query_string={"results": "last"},
                          headers=auth_headers(token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
    return SimpleNamespace(id=example_id, guest=guest, key=GUEST_KEY)


def test_a_hosted_guest_reads_its_own_play_on_its_copy_and_one_without_the_examples_saved_output(
    app, client, example, sandbox,
):
    from utk_curio.backend.app.projects import visitor_copies

    made = _play(client, VISITOR_A, example.id, "a")
    with app.test_request_context(headers={"Authorization": f"Bearer {VISITOR_A}"}):
        own = visitor_copies.for_request(example.guest, example.id, make=True)
    assert own != example.id

    reads = {
        "A, on its copy": _read(app, example.key, own, "a", example.guest, VISITOR_A),
        "B, with no copy": _read(app, example.key, example.id, "a", example.guest, VISITOR_B),
    }

    assert {who: _made(read) for who, read in reads.items()} == {
        "A, on its copy": ("last", made),
        "B, with no copy": ("saved", "saved-example-a"),
    }

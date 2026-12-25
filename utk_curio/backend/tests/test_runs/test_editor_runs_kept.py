"""A dataflow keeps one set of results, whoever ran them, and whoever opens it reads them.

alice owns a dataflow and invited bob and dave to edit it. carol was never
invited: she opens it by its link, as a caller with no sign-in does. A play of
bob's on it, as each step of his run on the server, runs in a kept session of
its own when every input is the dataflow's: an output the runs of its owner or
of its editors kept, whoever ran it, or one it saved. What he ran is then the
dataflow's, as what alice ran is:

- whoever opens the dataflow opens with each node's last result, and reads it
  on the dataflow's routes, the file a Data Export's names too; alice and her
  editors read it on the routes that name no dataflow too;
- it lives 7 days, and each node's last one for as long as the dataflow has the
  node, whoever ran it and whether or not they still edit it, bounded by no
  budget;
- it is out of date, or not, for whoever opens the dataflow alike, whoever has
  the datasets its run read;
- what a person's saved key made, and what was made from it, is theirs alone.
  Everyone else reads the result before it.

What carol runs on those results stays in her tab
(``test_owner_runs_kept.py``).

The sandbox is a fake, as in ``test_owner_runs_kept.py``. The tests name only
what main has, so each fails there at its own assertion.
"""
from __future__ import annotations

import io
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
from utk_curio.backend.tests._support.result_copies import copied_by_name
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.common.kept_sessions import account_of, is_kept_session, new_session_id

CODE = "curio.builtin/python-computation"
TOKENS = {name: f"{name}-token-for-kept-runs" for name in ("bob", "dave", "carol")}
#: Whoever opens the dataflow: its owner, its editors, someone with its link,
#: and a caller with no sign-in.
EVERYONE = ("alice", "bob", "dave", "carol", None)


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
    """A run answers an artifact named after its node, and its turn from the
    second on, which is all its session made; a read is noted with the session
    it names."""
    from utk_curio.backend import config
    from utk_curio.backend.app.api import routes as api_routes
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    state = {"runs": {}, "made": {}, "reads": [], "turns": {}}

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        turn = state["turns"][node] = state["turns"].get(node, 0) + 1
        name = f"art-{node}" if turn == 1 else f"art-{node}-{turn}"
        state["runs"][node] = body
        state["made"][body.get("output_session") or body["session_id"]] = name
        return _Reply({"stdout": [], "stderr": "", "output": {"path": name, "dataType": "dataframe"}})

    def sessions(method, path, **kwargs):
        if path.endswith("/copy"):
            return _Reply(copied_by_name(kwargs["data"]))
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state["made"].get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})

    def read(method, path, *, label, timeout, **kwargs):
        state["reads"].append(kwargs["params"])
        return _Reply({"rows": []})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    monkeypatch.setattr(api_routes, "_sandbox_call", read)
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
def people(db, user_and_token):
    alice, alice_token = user_and_token
    return SimpleNamespace(
        alice=alice, bob=_account(db, "bob"), dave=_account(db, "dave"), carol=_account(db, "carol"),
        tokens={"alice": alice_token, **TOKENS},
    )


def _content(node: str) -> str:
    return f"# node {node}\nreturn input_0"


def _alices(client, people, nodes=(), edges=()) -> str:
    """alice's dataflow of *nodes*, with bob and dave invited to edit it."""
    from utk_curio.backend.app.projects import access

    resp = client.post("/api/projects", data=json.dumps({
        "name": "Street trees",
        "spec": {"dataflow": {"name": "Street trees", "nodes": list(nodes), "edges": list(edges)}},
        "outputs": [],
    }), headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    project_id = resp.get_json()["id"]
    for editor in ("bob", "dave"):
        access.add_editor(people.alice, project_id, editor)
    return project_id


def _play(client, token, project_id, node, *, input_path=""):
    response = client.post("/processPythonCode", data=json.dumps({
        "code": f"    # node {node}\n    return input_0\n",
        "nodeType": "PYTHON_COMPUTATION", "nodeId": node, "dataflowId": project_id,
        "input": {"path": input_path, "dataType": "dataframe" if input_path else "str"},
        "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def _sign_in(db, user, token):
    from utk_curio.backend.app.users.models import UserSession

    db.session.add(UserSession(user_id=user.id, token=token))
    db.session.commit()
    return token


def _read(client, sandbox, token, name, project_id=None, read="get") -> str:
    """The session a *read* of *name* under the sign-in *token* goes to, on
    the route of *project_id*, or on the one that names no dataflow."""
    route = f"/api/projects/{project_id}/outputs/{read}" if project_id else f"/{read}"
    response = client.get(route, query_string={"fileName": name}, headers=auth_headers(token))
    assert response.status_code == 200, response.get_data(as_text=True)
    return sandbox["reads"][-1]["sessionId"]


def _entry(project_id, node, *, made, private_to, made_by, size=10, path=None):
    path = path or f"art-{node}"
    return KeptStepOutput(
        project_id=project_id, node_id=node, step_key=f"key-{node}", session_id=new_session_id(),
        output=json.dumps({"path": path, "dataType": "dataframe"}), output_path=path,
        artifact_ids=json.dumps([path]), size_bytes=size, private_to=private_to, made_by=made_by,
        created_at=made, used_at=made,
    )


def test_what_an_editor_plays_is_kept_and_read_by_whoever_opens_the_dataflow(client, db, people, sandbox):
    """carol reads it on the dataflow's route, which names what she opened,
    and under her own sign-in on the one that names nothing."""
    project_id = _alices(client, people)

    _play(client, people.tokens["bob"], project_id, "a")
    session = sandbox["runs"]["a"]["session_id"]
    entry = KeptStepOutput.query.filter_by(project_id=project_id, node_id="a").one_or_none()
    tokens = {**people.tokens, "bob, signed in again": _sign_in(db, people.bob, "bob-token-later")}

    assert {
        "ran in a kept session": is_kept_session(session),
        "imports stay his": sandbox["runs"]["a"]["imports_session"],
        "kept as": entry and (entry.made_by, entry.private_to),
        "read on the dataflow's route": {who: _read(client, sandbox, token, "art-a", project_id)
                                         for who, token in tokens.items()},
        "read on /get": {who: _read(client, sandbox, token, "art-a") for who, token in tokens.items()},
    } == {
        "ran in a kept session": True,
        "imports stay his": people.tokens["bob"],
        "kept as": (f"account:{people.bob.id}", None),
        "read on the dataflow's route": dict.fromkeys(tokens, session),
        "read on /get": {**dict.fromkeys(tokens, session), "carol": people.tokens["carol"]},
    }


def test_whoever_opens_the_dataflow_downloads_the_file_a_result_names(client, people, sandbox):
    """A Data Export's Download, of a file bob's run wrote. On her duplicate,
    which shows that result while no run of its own made one, alice still
    downloads it, from the copy of it her duplicate has in her account."""
    project_id = _alices(client, people, [_node("a")])
    _play(client, people.tokens["bob"], project_id, "a")
    session = sandbox["runs"]["a"]["session_id"]

    assert {
        who: _read(client, sandbox, token, "art-a", project_id, "output-file") for who, token in people.tokens.items()
    } == dict.fromkeys(people.tokens, session)

    copy = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(people.tokens["alice"]))
    assert copy.status_code == 201, copy.get_data(as_text=True)
    copy_id = copy.get_json()["id"]
    [own] = [entry.session_id for entry in KeptStepOutput.query.filter_by(project_id=copy_id)]
    assert own != session and account_of(own) == account_of(session) == str(people.alice.id)
    assert _read(client, sandbox, people.tokens["alice"], "art-a", copy_id, "output-file") == own


def test_a_members_run_reads_what_any_of_the_dataflows_runs_kept(client, people, sandbox):
    """bob's on alice's, hers on his and dave's on his, each kept in its turn."""
    project_id = _alices(client, people)
    for who, node, read in (("alice", "a", ""), ("bob", "b", "art-a"), ("alice", "c", "art-b"), ("dave", "d", "art-b")):
        _play(client, people.tokens[who], project_id, node, input_path=read)

    assert {node: is_kept_session(run["session_id"]) for node, run in sandbox["runs"].items()} == dict.fromkeys("abcd", True)
    assert {e.node_id: (e.made_by, e.private_to) for e in KeptStepOutput.query.filter_by(project_id=project_id)} == {
        "a": ("owner", None), "b": (f"account:{people.bob.id}", None),
        "c": ("owner", None), "d": (f"account:{people.dave.id}", None),
    }


def _record_as_saved(user, project_id, names: dict):
    """*names* (``{node id: output name}``) recorded as the nodes' saved
    outputs in alice's manifest, each with a computed dataset of its node,
    as a save records them."""
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    user_key = _user_dir_key(user)
    for node in names:
        install_computed_file_for_node(user_key, b"a\n1\n", f"{node}.csv", "csv", node_id=node, dataflow_id=project_id)
    storage.record_outputs(user_key, project_id, [{"node_id": node, "filename": name} for node, name in names.items()])


def test_an_editors_play_on_a_saved_output_her_run_made_is_kept(client, db, people, sandbox):
    """bob's node below a node whose output alice's run made, kept and saved,
    reads that saved output, the dataflow's own: his run is kept. A saved
    output another kept run made, one the dataflow's runs did not keep, keeps
    his run in his own session, since his kept session would read that run's
    artifact, whoever's it is."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    project_id = _alices(client, people)
    hers_session = new_session_id()
    hers = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="a", session_id=hers_session)
    theirs = save_to_duckdb(pd.DataFrame({"n": [2]}), node_id="t", session_id=new_session_id())
    now = naive_utc_now()
    db.session.add(KeptStepOutput(
        project_id=project_id, node_id="a", step_key="a" * 64, session_id=hers_session,
        output=json.dumps({"path": hers, "dataType": "dataframe"}), output_path=hers,
        artifact_ids=json.dumps([hers]), made_by="owner", created_at=now, used_at=now,
    ))
    db.session.commit()
    _record_as_saved(people.alice, project_id, {"a": hers, "t": theirs})

    _play(client, people.tokens["bob"], project_id, "b", input_path=hers)
    _play(client, people.tokens["bob"], project_id, "c", input_path=theirs)

    on_hers, on_theirs = sandbox["runs"]["b"], sandbox["runs"]["c"]
    assert {
        "on her saved output, kept": is_kept_session(on_hers["session_id"]),
        "read from its file": bool(on_hers["saved_paths"][hers]["path"]),
        "on another kept run's": on_theirs["session_id"],
    } == {
        "on her saved output, kept": True,
        "read from its file": True,
        "on another kept run's": people.tokens["bob"],
    }


def test_each_nodes_last_result_outlives_its_days_whoever_ran_it(app, client, db, people, monkeypatch):
    """A tab's own output lives an hour and the viewers' share a budget; an
    editor's, as alice's, live their 7 days, whatever their size. Past them
    each node keeps one result, the last, whoever ran it, also once he no
    longer edits her dataflow. One his key made takes no shared one's place:
    everyone else still reads that."""
    from utk_curio.backend.app.projects import access

    project_id = _alices(client, people)
    monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 100)
    monkeypatch.setattr(kept, "forget_sessions", lambda sessions: None)
    now = naive_utc_now()
    his = f"account:{people.bob.id}"
    for path, node, age, made_by, private_to in (
        ("lately", "l", timedelta(hours=2), his, None),
        ("big", "b", timedelta(minutes=10), his, None),
        ("bigger", "b", timedelta(minutes=9), his, None),
        ("hers", "a", timedelta(days=20), "owner", None),
        ("his", "a", timedelta(days=9), his, None),
        ("last", "a", timedelta(days=8), his, None),
        ("hers, on his", "h", timedelta(days=9), "owner", None),
        ("his, before", "h", timedelta(days=10), his, None),
        ("shared", "k", timedelta(days=20), "owner", None),
        ("keyed", "k", timedelta(days=10), his, his),
        ("keyed, last", "k", timedelta(days=9), his, his),
    ):
        db.session.add(_entry(
            project_id, node, made=now - age, private_to=private_to, made_by=made_by, size=60, path=path,
        ))
    db.session.commit()

    def left_by_a_sweep() -> set:
        kept.prune(now)
        return {e.output_path for e in KeptStepOutput.query.filter_by(project_id=project_id)}

    left = {"lately", "big", "bigger", "last", "hers, on his", "shared", "keyed, last"}
    assert left_by_a_sweep() == left
    access.remove_editor(people.alice, project_id, people.bob.id)
    assert left_by_a_sweep() == left


def test_a_viewers_run_is_handed_no_result_that_is_an_editors_alone_through_a_wrapper(client, db, people):
    """A dashboard viewer's step runs in a kept session, which reads any kept
    output: one a wrapper among its inputs names must be the dataflow's own.
    What bob ran is, but for what his key made."""
    from utk_curio.backend.app.execution.node_exec import _foreign_wrapped

    project_id = _alices(client, people)
    now, his = naive_utc_now(), f"account:{people.bob.id}"
    for node, made_by, private_to in (("hers", "owner", None), ("his", his, None), ("keyed", his, his)):
        db.session.add(_entry(project_id, node, made=now, private_to=private_to, made_by=made_by))
    db.session.commit()

    assert {node: _foreign_wrapped(project_id, [f"art-{node}"], {}) for node in ("hers", "his", "keyed")} == {
        "hers": False, "his": False, "keyed": True,
    }


def _as_a_play_posts(code: str) -> str:
    """``playIndent`` in ``PythonInterpreter.ts``."""
    return "".join("    " + line + "\n" for line in code.split("\n"))


def _play_as_the_canvas(client, token, project_id, node, *, content=None, reads=None) -> str:
    """A play posted as the canvas posts it, so the dataflow keys it as a
    run of its step, on the output *reads* names: its output's name."""
    resp = client.post("/processPythonCode", data=json.dumps({
        "code": _as_a_play_posts(content or _content(node)), "nodeType": f"{CODE}@1",
        "nodeId": node, "dataflowId": project_id, "saveOutputDataset": False,
        **({"input": {"path": reads, "dataType": "dataframe"}, "inputSlots": [0]} if reads else {"input": ""}),
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["output"]["path"]


def _opens(client, people, project_id, who) -> dict:
    """``{node: (the output *who* opens it with, whether it is out of date)}``:
    alice by its own route, everyone else by its link, one of them with no
    sign-in."""
    link = "" if who == "alice" else "/shared"
    resp = client.get(f"/api/projects/{project_id}{link}", query_string={"results": "last"},
                      headers=auth_headers(people.tokens[who]) if who else {})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {o["node_id"]: (o["filename"], bool(o.get("stale"))) for o in resp.get_json()["outputs"]}


def _what_everyone_opens(client, people, project_id) -> dict:
    return {who: _opens(client, people, project_id, who) for who in EVERYONE}


def _node(node, last_line=""):
    return {"id": node, "type": CODE, "content": _content(node) + last_line}


def _changes(client, people, project_id, nodes, edges=()):
    """alice saves her dataflow with *nodes* as they are now."""
    resp = client.put(f"/api/projects/{project_id}", data=json.dumps({
        "name": "Street trees",
        "spec": {"dataflow": {"name": "Street trees", "nodes": list(nodes), "edges": list(edges)}},
    }), headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def test_whoever_opens_the_dataflow_opens_with_each_nodes_last_result(client, people, sandbox):
    """guard, the owner's rule: results are the dataflow's, whoever ran them,
    and its link is what lets a person read them."""
    project_id = _alices(client, people, [_node("a"), _node("b")])
    hers = _play_as_the_canvas(client, people.tokens["alice"], project_id, "a")
    his = _play_as_the_canvas(client, people.tokens["bob"], project_id, "b")

    assert _what_everyone_opens(client, people, project_id) == dict.fromkeys(
        EVERYONE, {"a": (hers, False), "b": (his, False)},
    )

    newer = _play_as_the_canvas(client, people.tokens["dave"], project_id, "a")

    assert newer != hers
    assert _what_everyone_opens(client, people, project_id) == dict.fromkeys(
        EVERYONE, {"a": (newer, False), "b": (his, False)},
    )


def test_what_an_editors_browser_made_of_a_step_is_the_dataflows(client, people, sandbox):
    """An Autark step only a browser runs, on its GPU: his canvas stores what
    it made. Whoever opens the dataflow opens with it, and a canvas of hers
    that draws it is told so by its name and stores nothing
    (``resultOf.storedAs``)."""
    grammar, document = "curio.builtin/autk-grammar", json.dumps({"compute": [{"type": "gpgpu", "shader": "x"}]})
    project_id = _alices(client, people, [{"id": "gpu", "type": grammar, "content": document}])

    def stores(who, **step) -> str:
        resp = client.post("/processJavaScriptCode", data=json.dumps({
            "code": "// # node gpu\nreturn [1, 2];", "nodeType": "AUTK_GRAMMAR", "nodeId": "gpu",
            "dataflowId": project_id, "input": "", "saveOutputDataset": False,
            "resultOf": {"nodeType": f"{grammar}@1", "code": document, "input": "", "inputSlots": [], **step},
        }), headers=auth_headers(people.tokens[who]))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()["output"]["path"]

    his = stores("bob")
    hers = stores("alice", storedAs=his)

    assert (hers, KeptStepOutput.query.filter_by(project_id=project_id).count()) == (his, 1)
    assert _what_everyone_opens(client, people, project_id) == dict.fromkeys(EVERYONE, {"gpu": (his, False)})


@pytest.mark.parametrize("runner", ["alice", "bob"], ids=["owner", "editor"])
def test_a_result_of_a_dataset_only_its_runner_has_is_out_of_date_for_no_one(client, people, sandbox, runner):
    """The dataflow does not list the dataset, so no one else's run would find
    it. Nothing changed, so nothing is out of date, whoever opens the dataflow,
    whether what a saved output was made from is saved too or not, and also
    once the kept ones are gone."""
    from utk_curio.backend.extensions import db

    token = people.tokens[runner]
    imported = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(b"tree,species\n1,elm\n"), "trees.csv")}, content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)
    reads_it = f'# node a\nreturn curio_load_data("{imported.get_json()["id"]}")'
    project_id = _alices(
        client, people, [{"id": "a", "type": CODE, "content": reads_it}, _node("b")],
        [{"id": "a-b", "source": "a", "target": "b", "targetHandle": "in"}],
    )
    made_a = _play_as_the_canvas(client, token, project_id, "a", content=reads_it)
    made_b = _play_as_the_canvas(client, token, project_id, "b", reads=made_a)
    current = dict.fromkeys(EVERYONE, {"a": (made_a, False), "b": (made_b, False)})
    assert _what_everyone_opens(client, people, project_id) == current

    for saved in ({"b": made_b}, {"a": made_a, "b": made_b}):
        _record_as_saved(people.alice, project_id, saved)
        assert _what_everyone_opens(client, people, project_id) == current
    KeptStepOutput.query.filter_by(project_id=project_id).delete()
    db.session.commit()
    assert _what_everyone_opens(client, people, project_id) == current


def test_what_changed_since_is_out_of_date_for_whoever_opens_the_dataflow(client, people, sandbox):
    """The last result of a node bob ran, and alice's saved output of another."""
    project_id = _alices(client, people, [_node("a"), _node("b"), _node("c")])
    his = _play_as_the_canvas(client, people.tokens["bob"], project_id, "a")
    hers = _play_as_the_canvas(client, people.tokens["alice"], project_id, "b")
    same = _play_as_the_canvas(client, people.tokens["bob"], project_id, "c")
    _record_as_saved(people.alice, project_id, {"b": hers})
    assert _what_everyone_opens(client, people, project_id) == dict.fromkeys(
        EVERYONE, {"a": (his, False), "b": (hers, False), "c": (same, False)},
    )

    _changes(client, people, project_id, [_node("a", "  # edited"), _node("b", "  # edited"), _node("c")])

    assert _what_everyone_opens(client, people, project_id) == dict.fromkeys(
        EVERYONE, {"a": (his, True), "b": (hers, True), "c": (same, False)},
    )


@pytest.mark.parametrize("runner", ["alice", "bob"], ids=["owner", "editor"])
def test_what_a_saved_key_made_and_what_was_made_from_it_is_its_runners_alone(
    client, people, sandbox, monkeypatch, runner,
):
    """A node's code can return the key itself. Its runner opens with what
    their key made and reads it; everyone else opens with the result before
    it, which its runner's run takes nowhere, and reads the other under their
    own sign-in."""
    from utk_curio.backend.app.execution import node_exec

    whose = getattr(people, runner).id
    monkeypatch.setattr(
        node_exec, "resolve_secrets",
        lambda code, user, **_: {"pin": "4711"} if "# node k" in code and user.id == whose else {},
    )
    project_id = _alices(client, people, [_node("k"), _node("below")],
                         [{"id": "k-below", "source": "k", "target": "below", "targetHandle": "in"}])

    def runs(who) -> dict:
        above = _play_as_the_canvas(client, people.tokens[who], project_id, "k")
        return {"k": above, "below": _play_as_the_canvas(client, people.tokens[who], project_id, "below", reads=above)}

    before, theirs = runs("dave"), runs(runner)

    assert _what_everyone_opens(client, people, project_id) == {
        who: {node: (name, False) for node, name in (theirs if who == runner else before).items()} for who in EVERYONE
    }
    for name in theirs.values():
        reads = {who: _read(client, sandbox, token, name, project_id) for who, token in people.tokens.items()}
        runners_own = reads.pop(runner)
        assert is_kept_session(runners_own), f"{runner} does not read {name}"
        assert reads == {who: token for who, token in people.tokens.items() if who != runner}

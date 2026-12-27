"""``dashboard.try``: the View Analyst tries the dashboard's controls as a visitor of its page does.

alice's dashboard pins Grid, a Python node whose code reads its own Period,
and the chart Grid feeds. A try runs it with the values the agent picks as a
viewer's run that keeps nothing (``runs/viewer.py``, ``Try``) and reads what
the chart draws, as ``node.output.read`` describes an output, with up to 20 of
its rows. The sandbox is a fake: a node's run answers an artifact named after
the node and its turn, and a read of an output's first rows answers a row
naming the output and the session it was read under, or those of the table a
test gives.

The app runs on a SQLite file, as on a server: two runs that end together,
or a run's thread and the test's requests, use the database at once, which
the in-memory engine's one connection does not allow.
"""
from __future__ import annotations

import itertools
import json
import threading
import time
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.curio_account import curios_key, hosted_guests, signed_in_as_curio
from utk_curio.backend.tests._support.run_stops import every_stop_told
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_execution.test_run_tiles import (  # noqa: F401 - fixtures
    calls,
    service,
    source,
    sources,
)

CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
AUTARK = "curio.builtin/autk-grammar"
BOB_TOKEN = "bob-token-for-dashboard-tries"
VISITOR_A = "dashboard-try-visitor-a"
VISITOR_B = "dashboard-try-visitor-b"
MONTH = {"grid": {"period": "Month"}}


def _period() -> dict:
    return {
        "name": "period", "type": "choice", "label": "Period", "default": "Date",
        "options": {"choices": ["Date", "Month", "Year"], "display": "radio"},
    }


def _nodes(grid_code: str = "return [!! period !!]") -> list:
    """Grid, pinned with its Period and a Note, a text no viewer changes,
    feeds the pinned chart."""
    return [
        {"id": "grid", "type": CODE, "content": f"# node grid\n{grid_code}", "dashboardPinned": True,
         "metadata": {"widgets": [_period(), {"name": "note", "type": "text", "label": "Note", "default": ""}]}},
        {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True},
    ]


EDGES = [{"id": "grid-chart", "source": "grid", "target": "chart"}]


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


class _Sandbox:
    """Runs a node as an artifact named after it and its turn, holding the
    nodes in *hold* until released; forgets the sessions it is asked to; and
    answers a read of an output's first rows with a row naming the output
    and the session it was read under, or with as many as it asks for of
    *table*, a table's columns, when a test gives one."""

    def __init__(self):
        self.lock = threading.Lock()
        self.runs, self.reads, self.forgotten = [], [], []
        self.made = {}
        self.table = None
        #: The type of what each node makes, as the sandbox names it.
        self.kind = "dataframe"
        self.hold = set()
        self.gate = threading.Event()

    def run(self, method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        if node in self.hold:
            assert self.gate.wait(timeout=30), "the test never released the gate"
        with self.lock:
            self.runs.append((node, body))
            made = f"art-{node}-{len(self.runs)}"
            self.made[body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": self.kind}})

    def sessions(self, method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/forget"):
            with self.lock:
                self.forgotten.extend(named)
            return _Reply({"forgotten": len(named)})
        return _Reply({"sessions": {s: {"bytes": 10, "ids": [self.made.get(s, "")]} for s in named}})

    def read(self, method, path, *, label, timeout, **kwargs):
        params = dict(kwargs["params"])
        with self.lock:
            self.reads.append({**params, "account": kwargs.get("account")})
        table = self.table or {"made": [params["fileName"]], "session": [params["sessionId"]]}
        return _Reply({
            "dataType": "dataframe", "totalRows": max(map(len, table.values())),
            "data": {name: values[:params["maxRows"]] for name, values in table.items()},
        })

    def session_of(self, node: str) -> str:
        """The session the last run of *node* was given."""
        return [body["session_id"] for name, body in self.runs if name == node][-1]


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """The app on a SQLite file (``_unit_fixtures.app_on_a_file``), as
    ``test_runs``' ``app`` is, so each thread gets a connection of its own, as
    on a server. The in-memory engine the other agent tests use hands every
    thread the same connection."""
    from utk_curio.backend.tests._unit_fixtures import app_on_a_file

    with app_on_a_file(tmp_path / "dashboard-try.db") as application:
        yield application


@pytest.fixture()
def sandbox(monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs import jobs, kept, viewer

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    viewer.reset()
    fake = _Sandbox()
    monkeypatch.setattr(node_exec, "sandbox_request", fake.run)
    monkeypatch.setattr(kept, "sandbox_request", fake.sessions)
    monkeypatch.setattr(output_reads, "sandbox_request", fake.read)
    yield fake
    fake.gate.set()


@pytest.fixture()
def saved(monkeypatch):
    """The dashboard's saved outputs, as a load lists those it can read:
    Grid's."""
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.schemas import OutputRef
    from utk_curio.backend.app.runs import viewer

    refs = [OutputRef(node_id="grid", filename="saved-grid", data_type="str")]
    monkeypatch.setattr(
        viewer, "_saved_state", lambda user_key, project_id: (storage.read_spec(user_key, project_id), list(refs)),
    )
    return refs


def _dataflow(client, token, name, nodes, edges=EDGES) -> str:
    resp = client.post("/api/projects", data=json.dumps({
        "name": name,
        "spec": {"dataflow": {"name": name, "nodes": list(nodes), "edges": list(edges)}},
        "outputs": [],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


@pytest.fixture()
def alices(client, db, user_and_token, tmp_curio, sandbox, saved):
    """alice's dashboard, with bob invited to edit it."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.users.models import User, UserSession

    alice, token = user_and_token
    bob = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(bob)
    db.session.flush()
    db.session.add(UserSession(user_id=bob.id, token=BOB_TOKEN))
    db.session.commit()
    project_id = _dataflow(client, token, "Shade dashboard", _nodes())
    access.add_editor(alice, project_id, "bob")
    return SimpleNamespace(id=project_id, key=str(alice.id), alice=alice, token=token, bob=bob)


def _ask(app, owner_key, project_id, user, token, params) -> tuple[str, str]:
    """dashboard.try of *project_id* with *params*, asked by *user* in a
    request signed in as *token*, as a chat turn's job asks it."""
    from flask import g

    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.extensions import db

    with app.test_request_context(headers={"Authorization": f"Bearer {token}"}):
        g.user = user
        answer = tools.execute_read_tool(
            "dashboard.try", user_key=owner_key, project_id=project_id, target=None, params=params, reader=user,
        )
    db.session.rollback()
    return answer


def _tried(app, owner_key, project_id, user, token, values=None) -> dict:
    status, text = _ask(app, owner_key, project_id, user, token, {"values": values or MONTH})
    assert status == "ok", text
    return json.loads(text)


def _tiles(tried: dict) -> dict:
    return {tile["nodeId"]: tile for tile in tried["tiles"]}


def _made(drawn: dict) -> tuple:
    """``(the output a source's read names, the session it was read under)``."""
    row = drawn["output"]["sampleRows"][0]
    return row["made"], row["session"]


def _kept_rows() -> int:
    from utk_curio.backend.app.runs.models import KeptStepOutput

    return KeptStepOutput.query.count()


def test_each_tile_shows_what_the_run_made_of_the_values_it_tried(app, alices, sandbox):
    tiles = _tiles(_tried(app, alices.key, alices.id, alices.alice, alices.token))

    assert [name for name, _body in sandbox.runs] == ["grid"]
    assert "Month" in sandbox.runs[0][1]["code"]
    assert tiles["grid"]["drawsFrom"] == []
    [drawn] = tiles["chart"]["drawsFrom"]
    assert drawn["nodeId"] == "grid"
    assert _made(drawn) == ("art-grid-1", sandbox.session_of("grid"))
    assert tiles["chart"]["title"]


@pytest.mark.parametrize("count, shows", [(5, 5), (21, 20)], ids=["5-rows", "21-rows"])
def test_a_tile_shows_the_first_20_rows_it_draws_from(app, alices, sandbox, count, shows):
    """As ``dataflow.try`` shows a node's: a chart of the top five needs all
    five to be told."""
    sandbox.table = {"zip": [60601 + n for n in range(count)], "buildings": [count - n for n in range(count)]}

    [drawn] = _tiles(_tried(app, alices.key, alices.id, alices.alice, alices.token))["chart"]["drawsFrom"]

    assert [row["zip"] for row in drawn["output"]["sampleRows"]] == sandbox.table["zip"][:shows]
    assert drawn["output"]["rowCount"] == count


def test_a_try_reads_a_list_a_tile_draws_that_is_too_large_to_read_once(app, alices, sandbox):
    """A read takes a list whole however many rows it asks for."""
    sandbox.kind = "list"
    sandbox.table = {"area": ["x" * 30_000] * 21}

    [drawn] = _tiles(_tried(app, alices.key, alices.id, alices.alice, alices.token))["chart"]["drawsFrom"]

    assert drawn["output"] == {"status": "too-large"}
    assert [read["maxRows"] for read in sandbox.reads] == [20]


def test_a_try_too_long_for_one_answer_shows_three_rows_of_what_each_tile_draws(app, alices, sandbox, monkeypatch):
    """Rather than the first tiles' twenty rows and nothing of the last."""
    from utk_curio.backend.app.agents.application import tools

    def rows(tried) -> int:
        [drawn] = _tiles(tried)["chart"]["drawsFrom"]
        return len(drawn["output"]["sampleRows"])

    sandbox.table = {"zip": [60601 + n for n in range(21)]}
    whole = _tried(app, alices.key, alices.id, alices.alice, alices.token)
    assert rows(whole) == 20

    monkeypatch.setattr(tools, "TOOL_RESULT_MAX_CHARS", len(json.dumps(whole, ensure_ascii=False)) - 1)
    assert rows(_tried(app, alices.key, alices.id, alices.alice, alices.token)) == 3


def test_an_editors_try_reads_the_same_tiles(app, alices, sandbox):
    tiles = _tiles(_tried(app, alices.key, alices.id, alices.bob, BOB_TOKEN))

    [drawn] = tiles["chart"]["drawsFrom"]
    assert _made(drawn) == ("art-grid-1", sandbox.session_of("grid"))


def test_a_try_keeps_nothing_and_changes_nothing_saved(app, alices, sandbox, monkeypatch):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.runs import viewer

    journal, forgotten = [], []
    monkeypatch.setattr(
        "utk_curio.backend.app.execution.runtime_journal.record_execution", lambda *a, **kw: journal.append(a),
    )
    real_forget = viewer.forget_unkept

    def forget(project_id, media_key, outputs):
        forgotten.extend(outputs)
        real_forget(project_id, media_key, outputs)

    monkeypatch.setattr(viewer, "forget_unkept", forget)
    before = (storage.spec_revision(alices.key, alices.id), json.dumps(storage.read_spec(alices.key, alices.id)),
              json.dumps(storage.read_manifest(alices.key, alices.id)), _kept_rows())

    _tried(app, alices.key, alices.id, alices.alice, alices.token)

    session = sandbox.session_of("grid")
    assert (storage.spec_revision(alices.key, alices.id), json.dumps(storage.read_spec(alices.key, alices.id)),
            json.dumps(storage.read_manifest(alices.key, alices.id)), _kept_rows()) == before
    assert journal == []
    assert session in sandbox.forgotten
    assert forgotten == [(session, media_dirs.kept_media_name(session))]


def test_a_try_reuses_what_a_viewers_run_kept_and_forgets_none_of_it(app, client, db, alices, sandbox):
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.app.runs.models import KeptStepOutput

    started = client.post(f"/api/projects/{alices.id}/dashboard/runs", data=json.dumps({"values": MONTH}),
                          headers={"Content-Type": "application/json"})
    assert started.status_code == 202, started.get_data(as_text=True)
    viewer.REGISTRY.get_job(started.get_json()["runId"]).thread.join(timeout=30)
    db.session.rollback()
    kept = KeptStepOutput.query.one()

    tiles = _tiles(_tried(app, alices.key, alices.id, alices.alice, alices.token))

    assert len(sandbox.runs) == 1, "the try ran what a viewer's run kept"
    [drawn] = tiles["chart"]["drawsFrom"]
    assert _made(drawn) == (kept.output_path, kept.session_id)
    assert kept.session_id not in sandbox.forgotten
    assert KeptStepOutput.query.count() == 1


def test_a_try_joins_no_visitors_run_and_no_visitor_joins_it(app, client, alices, sandbox, monkeypatch):
    from flask import g

    from utk_curio.backend.app.runs import viewer

    look_up, looked = viewer.kept_reply, threading.Semaphore(0)

    def kept_reply(*asked):
        found = look_up(*asked)
        looked.release()
        return found

    monkeypatch.setattr(viewer, "kept_reply", kept_reply)

    def visitor():
        resp = client.post(f"/api/projects/{alices.id}/dashboard/runs", data=json.dumps({"values": MONTH}),
                           headers={"Content-Type": "application/json"})
        assert resp.status_code == 202, resp.get_data(as_text=True)
        return resp.get_json()

    sandbox.hold.add("grid")
    first = visitor()
    with app.test_request_context(headers={"Authorization": f"Bearer {alices.token}"}):
        g.user = alices.alice
        trial = viewer.Try(alices.key, False, lambda *read: None)
        tried = viewer.start_viewer_run(alices.id, MONTH, address="", trial=trial)
    second = visitor()
    # Neither ends before both looked for a kept output, or the later would reuse what the first one made.
    both = [looked.acquire(timeout=30) for _run in (first, tried)]
    sandbox.gate.set()
    for run_id in {first["runId"], tried["runId"], second["runId"]}:
        viewer.REGISTRY.get_job(run_id).thread.join(timeout=30)

    assert both == [True, True], "a run never looked for a kept output"
    assert tried["joined"] is False and tried["runId"] != first["runId"]
    assert second["joined"] is True and second["runId"] == first["runId"]
    assert [name for name, _body in sandbox.runs] == ["grid", "grid"]


def test_two_runs_at_work_at_once_each_hold_a_connection_of_their_own(app):
    """A try and a visitor's run that end together prune the kept outputs
    together (``viewer._run_events``), each on its job's thread, in the app's
    context its start handed it (``job_registry``). Each thread works on a
    database connection of its own, as on a server: CPython's sqlite3 lets no
    two threads use one connection at once."""
    from utk_curio.backend.app.common.job_registry import app_context_at_hand
    from utk_curio.backend.extensions import db

    app_context = app_context_at_hand()
    both = threading.Barrier(2, timeout=10)
    held, failed = [None, None], []

    def at_work(slot):
        try:
            with app_context():
                held[slot] = db.session.connection().connection.dbapi_connection
                both.wait()
        except Exception as exc:  # noqa: BLE001 - asserted on the test's thread
            failed.append(repr(exc))

    threads = [threading.Thread(target=at_work, args=(slot,)) for slot in (0, 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert failed == [] and None not in held, (failed, held)
    first, second = held
    assert first is not second, "two runs' threads at work at once share one database connection"


def test_a_text_widgets_value_is_refused_and_runs_nothing(app, alices, sandbox):
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.app.runs.service import RunError

    # A visitor's page sending it is answered 422 (``viewer_routes.start``).
    with pytest.raises(RunError) as refused:
        viewer.start_viewer_run(alices.id, {"grid": {"note": "x"}}, address="")
    status, text = _ask(app, alices.key, alices.id, alices.alice, alices.token, {"values": {"grid": {"note": "x"}}})

    assert refused.value.status == 422
    assert (status, text) == ("refused", agent_text.message(
        "dashboard-try.values-refused", problems=" ".join(refused.value.extra["problems"])))
    assert sandbox.runs == []


def test_a_node_that_reads_a_key_fails_with_the_viewers_message(app, client, user_and_token, tmp_curio, sandbox, saved):
    from utk_curio.backend.app.runs import viewer

    alice, token = user_and_token
    project_id = _dataflow(client, token, "Keyed", _nodes('key = curio_secret("weather")\nreturn [!! period !!]'))

    tiles = _tiles(_tried(app, str(alice.id), project_id, alice, token))

    assert sandbox.runs == []
    assert tiles["chart"]["drawsFrom"] == [{"nodeId": "grid", "status": "failed", "error": viewer.NO_KEYS_MESSAGE}]


def test_a_tile_only_a_browser_computes_is_named(app, client, user_and_token, tmp_curio, sandbox, saved):
    from utk_curio.backend.app.projects.schemas import OutputRef

    alice, token = user_and_token
    saved[:] = [OutputRef(node_id="after", filename="saved-after", data_type="str")]
    compute = json.dumps({"compute": [{
        "dataRef": "input_0", "attributes": {"v": "properties.count"},
        "outputColumnName": "doubled", "wgslFunction": ["return v * 2.0;"],
    }]})
    nodes = [
        _nodes()[0],
        {"id": "gpu", "type": AUTARK, "content": compute},
        {"id": "after", "type": CODE, "content": "# node after\nreturn input_0"},
        {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True, "title": "Doubled counts"},
    ]
    edges = [
        {"id": "grid-gpu", "source": "grid", "target": "gpu"},
        {"id": "gpu-after", "source": "gpu", "target": "after"},
        {"id": "after-chart", "source": "after", "target": "chart"},
    ]
    project_id = _dataflow(client, token, "On the GPU", nodes, edges)

    tried = _tried(app, str(alice.id), project_id, alice, token)

    assert _tiles(tried)["chart"]["drawsFrom"] == [{"nodeId": "after", "status": "computed in the browser"}]
    assert tried["needTheBrowser"] == [_tiles(tried)["chart"]["title"]]


def test_a_try_with_no_request_is_refused_and_runs_nothing(app, alices, sandbox):
    """A thread of a job that took no request, as a Solve's does: the test's
    own request context is its thread's alone."""
    from utk_curio.backend.app.agents.application import tools

    answers = []

    def on_a_thread_of_its_own():
        with app.app_context():
            answers.append(tools.execute_read_tool(
                "dashboard.try", user_key=alices.key, project_id=alices.id, target=None,
                params={"values": MONTH}, reader=alices.alice,
            ))

    thread = threading.Thread(target=on_a_thread_of_its_own)
    thread.start()
    thread.join(timeout=30)

    assert answers == [("refused", agent_text.message("dashboard-try.no-request"))]
    assert sandbox.runs == []


@pytest.mark.parametrize(("params", "message_id", "named"), [
    ({"value": MONTH}, "dashboard-try.unknown-params", {"unknown": "value", "keys": "values"}),
    ({"values": {}}, "dashboard-try.values-not-map", {}),
    ({"values": {"grid": "Month"}}, "dashboard-try.values-not-map", {}),
])
def test_a_call_the_model_can_fix_is_refused_with_what_to_give(app, alices, sandbox, params, message_id, named):
    assert _ask(app, alices.key, alices.id, alices.alice, alices.token, params) == (
        "refused", agent_text.message(message_id, **named))
    assert sandbox.runs == []


@pytest.fixture()
def example(client, db, monkeypatch, tmp_curio, sandbox, saved):
    """An example Curio's account owns, and two hosted guests, signed in to
    the shared guest account with sign-in on, as on a Curio started with
    ``--deploy``, each with their own copy of it, made as their canvas makes
    it. *key* is the guests' store's, which holds the copies, and *curio*
    Curio's, which holds the example."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.projects import visitor_copies

    guest = hosted_guests(VISITOR_A, VISITOR_B)
    _curio, curios_token = signed_in_as_curio()
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    example_id = _dataflow(client, curios_token, "Example", _nodes())
    copies = {}
    for token in (VISITOR_A, VISITOR_B):
        resp = client.get(f"/api/projects/{example_id}", query_string={"results": "last"}, headers=auth_headers(token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        with client.application.test_request_context(headers={"Authorization": f"Bearer {token}"}):
            copies[token] = visitor_copies.for_request(guest, example_id, make=True)
    assert len({example_id, *copies.values()}) == 3
    return SimpleNamespace(id=example_id, guest=guest, key=GUEST_KEY, curio=curios_key(), copies=copies)


def test_a_hosted_guests_try_runs_their_own_copy_and_leaves_nothing_on_the_example(app, example, sandbox):
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage

    own = example.copies[VISITOR_A]
    with dataflow_docs.writing(example.key, own, dataflow_docs.person(example.guest.id, "save")) as spec:
        grid = next(node for node in spec["dataflow"]["nodes"] if node["id"] == "grid")
        grid["content"] = "# node grid\nreturn [!! period !!] * 2"
    shipped = storage.read_spec(example.curio, example.id), storage.spec_revision(example.curio, example.id)

    tiles = _tiles(_tried(app, example.key, own, example.guest, VISITOR_A))

    [(name, body)] = sandbox.runs
    assert name == "grid" and "* 2" in body["code"]
    # It runs as the guests' account, whose the copy is, never as Curio.
    assert body["user_key"] == example.key != example.curio
    assert _made(tiles["chart"]["drawsFrom"][0]) == ("art-grid-1", sandbox.session_of("grid"))
    assert shipped[0] is not None
    assert (storage.read_spec(example.curio, example.id), storage.spec_revision(example.curio, example.id)) == shipped
    assert _kept_rows() == 0


def test_a_trys_step_is_started_by_the_person_who_asked_the_agent(app, alices, example, sandbox, monkeypatch):
    """bob's try of alice's dashboard, and a hosted guest's of their own
    copy's: bob's account, and the address the guest's turn was asked from,
    never the dashboard's owner and never a dashboard's visitor."""
    from utk_curio.backend.app.common.asker import Asker
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import visitor_copies

    made = []
    execute = node_exec._execute

    def noted(user, session_token, run, *, language):
        made.append(run.started_by)
        return execute(user, session_token, run, language=language)

    monkeypatch.setattr(node_exec, "_execute", noted)

    _tried(app, alices.key, alices.id, alices.bob, BOB_TOKEN)
    # A turn runs in a request of its own, which names no address: the one
    # the visitor asked from is carried to it.
    with visitor_copies.serving(VISITOR_A, "203.0.113.7"):
        _tried(app, example.key, example.copies[VISITOR_A], example.guest, VISITOR_A)

    assert made == [Asker(f"account:{alices.bob.id}", False), Asker("address:203.0.113.7", True)]


@pytest.mark.parametrize("asker", ["alice", "bob"])
def test_a_trys_map_tiles_count_as_its_askers_and_are_added_to_no_account(
    app, client, alices, sandbox, source, calls, asker,
):
    """alice's dashboard reads map tiles of her photo. A try asks for them for
    whoever asked the agent, alice or bob, and adds nothing to her account, nor
    to his: the server has them, once."""
    from utk_curio.backend.app.common.asker import Asker
    from utk_curio.backend.app.projects import access

    photo, tiles = tile_runs.add_photo(alices.alice, source)["id"], tile_runs.tiles_of(source)
    code, digest = tile_runs.code_of(photo, tiles), tile_runs.digest_of(source)
    aerial = _dataflow(client, alices.token, "Aerial dashboard", _nodes(f"period = [!! period !!]\n{code}"))
    access.add_editor(alices.alice, aerial, "bob")
    user, token = {"alice": (alices.alice, alices.token), "bob": (alices.bob, BOB_TOKEN)}[asker]
    before = [tile_runs.held_by(member) for member in (alices.alice, alices.bob)]

    _tried(app, alices.key, aerial, user, token)

    assert [body["tiles"] for _node, body in sandbox.runs] == [tile_runs.asked_for(code, photo, digest, tiles)]
    assert calls.askers == [Asker(f"account:{user.id}", False)]
    assert tile_runs.stored(digest) == tile_runs.names_of(tiles)
    assert [tile_runs.held_by(member) for member in (alices.alice, alices.bob)] == before


def test_one_persons_eleventh_try_in_a_minute_is_refused_while_another_guests_is_not(
    app, example, sandbox, monkeypatch,
):
    from utk_curio.backend.app.runs import viewer

    # Every try within the same minute: no budget fills again while they run.
    monkeypatch.setattr(viewer, "time", SimpleNamespace(monotonic=lambda: 1000.0, perf_counter=time.perf_counter))

    def ask(token):
        return _ask(app, example.key, example.copies[token], example.guest, token, {"values": MONTH})

    firsts = [ask(VISITOR_A)[0] for _ in range(viewer.RUNS_PER_ADDRESS_PER_MINUTE)]
    eleventh = ask(VISITOR_A)
    other = ask(VISITOR_B)

    assert firsts == ["ok"] * viewer.RUNS_PER_ADDRESS_PER_MINUTE
    assert eleventh == ("refused", agent_text.message("dashboard-try.too-many", tries=viewer.RUNS_PER_ADDRESS_PER_MINUTE))
    assert other[0] == "ok", other


# ---------------------------------------------------------------------------
# A try that ends before its run does
# ---------------------------------------------------------------------------

class _EndedTry:
    """alice's try of her dashboard, which ends while its step is on its way:
    each try's own stop (:attr:`trials`), each call that tells the sandbox of
    a stop (:attr:`stops`), after which the sandbox holds no node any more,
    and what the monitor counted, from nothing."""

    def __init__(self, app, alices, sandbox, monkeypatch, folder):
        from utk_curio.backend.app.execution import sandbox_client
        from utk_curio.backend.app.monitor import history
        from utk_curio.backend.app.runs import viewer

        self.app, self.alices, self.sandbox = app, alices, sandbox
        self.trials, self.run_ids, self.stops = [], [], []
        start = viewer.start_viewer_run

        def starting(*args, trial, **kwargs):
            self.trials.append(trial)
            started = start(*args, trial=trial, **kwargs)
            self.run_ids.append(started["runId"])
            return started

        def told(method, path, **kwargs):
            self.stops.append((method, path, kwargs.get("json")))
            sandbox.gate.set()
            return _Reply({"stopped": 1})

        monkeypatch.setattr(viewer, "start_viewer_run", starting)
        monkeypatch.setattr(sandbox_client, "sandbox_request", told)
        monkeypatch.setattr(history, "_folder", lambda: folder)

    def answer(self, ends) -> tuple[str, str]:
        """What the try answers in a turn that ends once ``ends()`` says so."""
        from utk_curio.backend.app.agents.infrastructure import providers

        alices = self.alices
        with providers.bounded(ends):
            return _ask(self.app, alices.key, alices.id, alices.alice, alices.token, {"values": MONTH})

    def counted(self) -> dict:
        """What the monitor holds once the try's run has ended: the nodes'
        runs and their errors, and the Usage tab's rows, a run of a dashboard
        among them."""
        from utk_curio.backend.app.monitor import counters, errors, usage
        from utk_curio.backend.app.runs import viewer

        for run_id in self.run_ids:
            viewer.REGISTRY.get_job(run_id).thread.join(timeout=30)
        every_stop_told()
        usage.HISTORY.flush()
        return {
            "nodes": counters.snapshot()["total"],
            "errors": [entry["summary"] for entry in errors.snapshot()["errors"] if entry["source"] == "node"],
            "usage": [(row["key"], row["count"], row["failed"]) for row in usage.HISTORY.rows()
                      if row["key"] != "request"],
        }


#: A try that ended counts as one run of its dashboard, not failed, and as no
#: run of a node.
ONE_RUN = {"nodes": 0, "errors": [], "usage": [("run", 1, 0)]}


@pytest.fixture()
def ended_try(app, alices, sandbox, monkeypatch, tmp_curio):
    from utk_curio.backend.app.monitor import counters, errors, usage

    every_stop_told()
    ended = _EndedTry(app, alices, sandbox, monkeypatch, tmp_curio / "monitor")
    for record in (counters, errors, usage):
        record.reset()
    yield ended
    for record in (counters, errors, usage):
        record.reset()


@pytest.mark.parametrize("ended_by, answer", [
    ("its turn", "stopped"), ("its turn", "whole"), ("its turn", "none"), ("its longest wait", "stopped"),
])
def test_a_try_that_ends_ends_its_step_in_the_sandbox_and_nothing_records_the_step(
    ended_try, sandbox, monkeypatch, ended_by, answer,
):
    """Its turn's Stop or clock, or the longest a try waits, comes while Grid
    runs in the sandbox. The sandbox is told once, by the key Grid's request
    carried. Whatever it answers then, that Grid's run was stopped, all Grid
    made, or nothing, no tile reads it, what Grid made is forgotten, and Grid
    counts neither as run nor as failed."""
    from utk_curio.backend.app.agents.application import dashboard_tries
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox import run_place

    began = threading.Event()

    def run(method, path, **kwargs):
        began.set()
        reply = sandbox.run(method, path, **kwargs)
        if answer == "none":
            raise SandboxTransportError({"error": "sandbox_timeout", "message": "The sandbox did not respond."}, 504)
        return _Reply(run_place.stopped_reply()) if answer == "stopped" else reply

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    sandbox.hold.add("grid")
    ends = began.is_set
    if ended_by == "its longest wait":
        # Once Grid runs, more than the longest wait passes between two looks
        # at the clock.
        looks = itertools.count(1)
        monkeypatch.setattr(dashboard_tries, "time", SimpleNamespace(
            monotonic=lambda: next(looks) * (dashboard_tries.MAX_WAIT_S + 1) if began.is_set() else 0,
        ))
        ends = threading.Event().is_set

    assert ended_try.answer(ends) == ("error", agent_text.message("dashboard-try.out-of-time"))
    assert ended_try.counted() == ONE_RUN
    [(name, body)] = sandbox.runs
    assert name == "grid"
    assert ended_try.stops == [("post", "/stop", {"key": body["stop_key"]})]
    assert sandbox.reads == []
    assert sandbox.forgotten == [body["session_id"]]
    assert _kept_rows() == 0


@pytest.mark.parametrize("on_its_way", ["waits for a place", "downloads a file it reads", "downloads its map tiles"])
def test_a_try_that_ends_before_its_step_goes_sends_no_step(ended_try, sandbox, monkeypatch, on_its_way):
    """Grid waits for a place among the dashboards' steps, or its data or its
    map tiles are still on their way, when the try ends. Grid's code never
    reaches the sandbox, which is told nothing, and a file or a tile that
    could not be downloaded by then is no failure of Grid's."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.execution import node_exec, tile_asks, tile_words
    from utk_curio.backend.app.execution.run_tiles import Brought, Looked
    from utk_curio.backend.app.runs import viewer

    reached = threading.Event()

    def until_the_try_ends():
        reached.set()
        assert ended_try.trials[0].stop.wait(timeout=30), "the try never ended"

    class _Places:
        """The places of the dashboards' steps, none free until the try ends."""

        def __enter__(self):
            until_the_try_ends()

        def __exit__(self, *raised):
            return None

    def resolve(code, dataflow_id, account, formats=None):
        if formats is not None:  # the run's own read of its data, not its key's
            until_the_try_ends()
            left_out_files.unavailable("datasets/stop.probe@1/data/probe.csv", "probe.csv could not be downloaded")
        return {}

    def bring(*_asked):
        until_the_try_ends()
        return Brought(refused=tile_asks.Refused(tile_words.NOT_NOW, in_code=False))

    if on_its_way == "waits for a place":
        monkeypatch.setattr(viewer, "_SLOTS", _Places())
    elif on_its_way == "downloads a file it reads":
        monkeypatch.setattr(node_exec, "resolve_dataset_paths", resolve)
    else:
        monkeypatch.setattr(Looked, "bring", bring)

    assert ended_try.answer(reached.is_set) == ("error", agent_text.message("dashboard-try.out-of-time"))
    assert ended_try.counted() == ONE_RUN
    assert sandbox.runs == [] and ended_try.stops == []
    assert _kept_rows() == 0

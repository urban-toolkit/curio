"""What runs on a copy of a dataflow reads the copy's own saved files.

Duplicate, and a save of a dataflow someone else shared, bring the original's
saved outputs into the copying account's Data Catalog under the names the
original's runs gave them (``test_datasets/test_save_a_copy_outputs.py``).
What reads such an output on the copy, a play, a dashboard viewer's step or an
agent's try, reads it from the copy's own file, and what it makes goes to the
kept session it is kept or forgotten by (``node_exec._input_access``).

That is so on a copy with no record of the original's result: one made before
copies got them (``test_copies_bring_results.py``), or of a saved output whose
result is gone. So each copy here loses the record it came with.

Load's output is the one saved. Draw, pinned, has a Period, and two pinned
charts show Below and Mix, which reads Load beside Draw. The sandbox is its
own routes in this process. The copy's file is given rows of its own, so what
a node made says which file it read.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_save_a_copy_outputs import _account
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import CODE, _edge, _opens, _play
from utk_curio.common.kept_sessions import SESSION_HEADER, is_kept_session, new_session_id

ORIGINALS, COPYS = [1, 2], [10, 20]
CODES = {
    "load": f"return pd.DataFrame({{'n': {ORIGINALS}}})",
    "draw": "period = [!! period !!]\nreturn input_0",
    "below": "return input_0",
    "mix": "return pd.concat([input_0, input_1])",
}
#: Draw's code as the canvas sends it, its Period filled in.
DATED = CODES["draw"].replace("[!! period !!]", '"Date"')
PERIOD = {
    "name": "period", "type": "choice", "label": "Period", "default": "Date",
    "options": {"choices": ["Date", "Month"], "display": "radio"},
}
MONTH = {"draw": {"period": "Month"}}
EDGES = [
    _edge("load", "draw"), _edge("draw", "below"), _edge("draw", "mix"), _edge("load", "mix", "in_1"),
    _edge("below", "below-chart"), _edge("mix", "mix-chart"),
]
BOB_TOKEN = "bob-token-789"


def _spec(**codes) -> dict:
    nodes = [{"id": node, "type": CODE, "content": code} for node, code in {**CODES, **codes}.items()]
    nodes[1].update(dashboardPinned=True, metadata={"widgets": [PERIOD]})
    nodes += [{"id": f"{node}-chart", "type": "curio.builtin/vis-vega", "content": "{}", "dashboardPinned": True}
              for node in ("below", "mix")]
    return {"dataflow": {"name": "Trees", "nodes": nodes, "edges": EDGES}}


class _Reply:
    def __init__(self, answer):
        self.status_code, self.ok = answer.status_code, answer.status_code < 400
        self.text, self.headers = answer.get_data(as_text=True), dict(answer.headers)

    def json(self):
        return json.loads(self.text)

    def iter_content(self, chunk_size=1):
        yield self.text.encode("utf-8")

    def close(self):
        pass


@pytest.fixture()
def sandbox(in_process_sandbox, monkeypatch):  # noqa: F811 - the fixture above
    """Each run sent to the sandbox, in order."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec, sandbox_client
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs import viewer
    from utk_curio.sandbox.app import app as sandbox_app

    runs = []

    def ask(method, path, *, params=None, data=None, headers=None, **_more):
        params = dict(params or {})
        session = params.pop("sessionId", None)
        if path == "/exec":
            runs.append(json.loads(data))
        return _Reply(sandbox_app.test_client().open(
            path, method=method.upper(), data=data, query_string=params,
            headers={**(headers or {}), **({SESSION_HEADER: session} if session else {})},
        ))

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    viewer.reset()
    for module in (node_exec, kept, output_reads, sandbox_client):
        monkeypatch.setattr(module, "sandbox_request", ask)
    return runs


def _asked(client, token, method, path, **body) -> dict:
    resp = client.open(path, method=method, data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code in (200, 201), resp.get_data(as_text=True)
    return resp.get_json()


@pytest.fixture(params=["alice's", "bob's"])
def copied(request, client, db, user_and_token, sandbox):
    """A copy of alice's dataflow, whose Load she ran and saved: her own, or
    bob's of the one she shared."""
    from utk_curio.backend.app.projects import services

    user, token = user_and_token
    original = _asked(client, token, "POST", "/api/projects", name="Trees", spec=_spec(), outputs=[])["id"]
    loaded = _play(client, token, original, "load", content=CODES["load"])
    saved = [{"node_id": "load", "filename": loaded, "data_type": "dataframe"}]
    _asked(client, token, "PUT", f"/api/projects/{original}", outputs=saved)
    if request.param == "alice's":
        copy = _asked(client, token, "POST", f"/api/projects/{original}/duplicate")
    else:
        user, token = _account(db, "bob", BOB_TOKEN), BOB_TOKEN
        copy = _asked(client, token, "POST", "/api/projects", name="Trees (copy)", spec=_spec(), outputs=saved,
                      copy_of=original)
    kept.forget_node(copy["id"], "load")
    file = Path(services.saved_output_of(copy["id"], loaded).path)
    table = pd.read_parquet(file).assign(n=COPYS)
    file.unlink()  # a link to the original's
    table.to_parquet(file)
    sandbox.clear()
    return SimpleNamespace(id=copy["id"], original=original, user=user, token=token, loaded=loaded)


def _stored(name):
    """What is kept as *name*, whichever session made it: in the account it
    names, or in the store."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    return load_from_duckdb(name, kept.session_of(name))


def _rows(made: dict) -> dict:
    return {node: list(_stored(name)["n"]) for node, name in made.items()}


def _visited(client, project_id) -> dict:
    """What the dashboard's nodes make for a visitor who picks Month:
    ``{node: its output}``."""
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.extensions import db

    resp = client.post(f"/api/projects/{project_id}/dashboard/runs", data=json.dumps({"values": MONTH}),
                       headers={"Content-Type": "application/json"})
    assert resp.status_code == 202, resp.get_data(as_text=True)
    viewer.REGISTRY.get_job(resp.get_json()["runId"]).thread.join(timeout=60)
    db.session.rollback()
    kept_for_viewers = KeptStepOutput.query.filter_by(project_id=project_id, made_by=kept.MADE_BY_VIEWER)
    return {entry.node_id: entry.output_path for entry in kept_for_viewers}


def test_a_play_on_a_copy_reads_its_file_and_is_kept(client, copied, sandbox):
    """It shows on the next open. Each runs in the kept session it is made in,
    which reads nothing of the original's: Load's output is named by the
    copy's file, and what the copy's own runs kept by its session."""
    from utk_curio.backend.app.projects import services

    made = {"draw": _play(client, copied.token, copied.id, "draw", inputs=[copied.loaded], content=DATED)}
    made["below"] = _play(client, copied.token, copied.id, "below", inputs=[made["draw"]], content=CODES["below"])
    made["mix"] = _play(client, copied.token, copied.id, "mix", inputs=[made["draw"], copied.loaded],
                        content=CODES["mix"])

    assert _rows(made) == {"draw": COPYS, "below": COPYS, "mix": COPYS * 2}
    assert _opens(client, copied.token, copied.id) == ({"load": copied.loaded, **made}, [])
    draw, below, mix = sandbox
    assert all(is_kept_session(run["session_id"]) and "output_session" not in run for run in sandbox)
    assert len({draw["session_id"], below["session_id"], mix["session_id"]}) == 3
    file = {"path": str(services.saved_output_of(copied.id, copied.loaded).path), "dataType": "dataframe"}
    drawn = {"session": draw["session_id"]}
    assert [run["saved_paths"] for run in sandbox] == [
        {copied.loaded: file}, {made["draw"]: drawn}, {made["draw"]: drawn, copied.loaded: file},
    ]


def test_a_visitor_of_a_copys_dashboard_sees_what_its_file_makes(client, copied):
    assert _rows(_visited(client, copied.id)) == {"draw": COPYS, "below": COPYS, "mix": COPYS * 2}


@pytest.mark.parametrize("copied", ["bob's"], indirect=True)
def test_the_originals_dashboard_reads_as_it_did(client, copied, sandbox):
    """guard: in each step's own kept session."""
    made = _visited(client, copied.original)

    assert _rows(made) == {"draw": ORIGINALS, "below": ORIGINALS, "mix": ORIGINALS * 2}
    assert {(is_kept_session(run["session_id"]), "output_session" in run) for run in sandbox} == {(True, False)}


def test_an_agents_try_on_a_copy_reads_its_file(copied):
    from utk_curio.backend.app.agents.application import dataflow_tries
    from utk_curio.backend.app.projects.services import _user_dir_key

    status, text = dataflow_tries.run(
        _user_dir_key(copied.user), copied.id, {"asker": copied.user, "target": None, "attachment_id": "evaluator-1"},
        {"nodeIds": ["draw"], "values": MONTH},
    )

    assert status == "ok", text
    [draw] = json.loads(text)["nodes"]
    assert [row["n"] for row in draw["output"]["sampleRows"]] == COPYS


def test_a_widget_that_reads_a_copys_output_reads_its_file(copied):
    """On the canvas, and on its dashboard, whose step has no node id and a
    kept session of its own."""
    from utk_curio.backend.app.execution.node_exec import NodeRun, input_value

    read = [
        input_value(copied.user, session, NodeRun(
            code="", node_type=CODE, node_id=node, dataflow_id=copied.id,
            input={"path": copied.loaded, "dataType": "dataframe"},
        ), 0)
        for session, node in ((copied.token, "draw"), (new_session_id(), None))
    ]

    assert [value["n"] for value in read] == [COPYS, COPYS]


@pytest.mark.parametrize("theirs_too", [False, True])
def test_a_visitors_step_below_a_wrapper_runs_when_all_it_names_is_the_copys(client, copied, sandbox, theirs_too):
    """guard: and does not run when the wrapper names another dataflow's
    output too."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    theirs = save_to_duckdb(pd.DataFrame({"n": [777]}), node_id="n", session_id=new_session_id())
    names = [copied.loaded, theirs] if theirs_too else [copied.loaded]
    wrapper = {"dataType": "outputs", "data": [{"path": name, "dataType": "dataframe"} for name in names]}
    _asked(client, copied.token, "PUT", f"/api/projects/{copied.id}",
           spec=_spec(draw=f"period = [!! period !!]\nreturn {wrapper}"))

    made = _visited(client, copied.id)

    if theirs_too:
        assert "below" not in made
        assert made["draw"] not in [run["file_path"] for run in sandbox]
    else:
        assert [list(table["n"]) for table in _stored(made["below"])] == [COPYS]


@pytest.mark.parametrize("copied", ["alice's"], indirect=True)
def test_an_invited_editors_play_on_a_copy_reads_its_file_and_is_kept_as_his(client, db, copied):
    from utk_curio.backend.app.projects import access

    bob = _account(db, "bob", BOB_TOKEN)
    access.add_editor(copied.user, copied.id, "bob")

    drawn = _play(client, BOB_TOKEN, copied.id, "draw", inputs=[copied.loaded], content=DATED)

    assert _rows({"draw": drawn}) == {"draw": COPYS}
    [entry] = KeptStepOutput.query.filter_by(project_id=copied.id)
    assert (entry.output_path, entry.made_by, entry.private_to) == (drawn, kept.account_private(bob.id), None)

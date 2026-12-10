"""A Solve reads the outputs its runs made, to say what each holds, for the
account those runs are made for: the account the Solve works for, and for an
editor its owner invited, him, then her (``runner.run_account``). The backend
names that account in the ``X-Curio-Account`` header of each read
(``runner.load_artifact_preview``), and the sandbox makes the read as that
account's system account. So are the first rows its rounds read of the
datasets their code reads (``verified_loop.VerifiedRounds._datasets_read``),
on a thread of the Solve's that serves no request (``reads.read``)."""
from __future__ import annotations

import json
import types

import pytest

from utk_curio.backend.tests.test_agents.test_cuts_keep_no_key import KEY, PID, PY, _batch

#: The header a read names its account in, then the owners it reads for.
ACCOUNT_HEADER = "X-Curio-Account"

#: The editor the owner invited, as the request that asked for a Solve
#: hands its account to the Solve's thread.
EDITOR = types.SimpleNamespace(id=77, is_guest=False, username="bob")


class _Preview:
    """The sandbox's answer to a read of an output's first rows, streamed."""

    status_code = 200
    ok = True

    def iter_content(self, chunk_size=1):
        yield json.dumps({"dataType": "dataframe", "data": {"area": ["Loop"]}}).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _heard(monkeypatch) -> list:
    """The account each read of an output's first rows names, in order, None
    for one that names none."""
    import requests

    heard = []

    def get(url, params=None, timeout=None, headers=None, stream=False):
        heard.append((headers or {}).get(ACCOUNT_HEADER))
        return _Preview()

    monkeypatch.setattr(requests, "get", get)
    return heard


def test_a_node_solves_results_are_read_for_the_account_its_rounds_run_for(app, tmp_curio, monkeypatch):
    from utk_curio.backend.app.agents.application.solve import node_solve

    heard = _heard(monkeypatch)
    handed = {}

    def rounds(*args, **kwargs):
        handed.update(kwargs)
        return {"verdict": "fail", "attempts": [], "rounds": 0}
        yield  # the rounds are a generator

    monkeypatch.setattr(node_solve.agents_rounds, "_verified_content_rounds", rounds)
    monkeypatch.setattr(node_solve.agents_dataflow_block, "compose", lambda *args, **kwargs: "")
    node = {"id": "n1", "type": PY, "title": "Load", "goal": "load the counts", "content": ""}
    spec = {"dataflow": {"nodes": [node], "edges": []}}
    with app.test_request_context():
        list(node_solve._run_node_loop(
            KEY, PID, "att-1", None, spec, node, None, "coord", "s1", "e1", None,
            manifest={}, grounding_base={"keys": KEY}, dataset_paths={}, catalog_rows=None, acting_user=None,
        ))
        handed["result_summary_fn"]("art-n1")

    assert heard == [KEY]


@pytest.mark.parametrize("acting, expected", [
    (None, KEY),
    (EDITOR, f"77,{KEY}"),
], ids=["the-account-it-works-for", "an-editor-the-owner-invited"])
def test_a_solve_batchs_results_are_read_for_the_account_its_runs_run_for(app, tmp_curio, monkeypatch, acting, expected):
    heard = _heard(monkeypatch)
    batch = _batch()
    batch.schema_cache = {}
    batch.solve_ground = {"keys": KEY}
    batch.acting_user = acting

    with app.test_request_context():
        batch.schema_of_artifact("art-n1")

    assert heard == [expected]


def _heard_by_the_sandbox(monkeypatch) -> list:
    """The account each read the backend asks the sandbox's ``/read`` for
    names (its ``X-Curio-Account`` header, None for none), in order; each
    answered by the sandbox's own route in this process, with its isolation
    off, as a sandbox whose read processes this process does not see."""
    from urllib.parse import urlsplit

    import requests

    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app import api

    heard = []

    def post(url, timeout=None, **kwargs):
        headers = dict(kwargs.get("headers") or {})
        heard.append(headers.get(ACCOUNT_HEADER))
        with monkeypatch.context() as inside:
            inside.setenv("CURIO_ISOLATION", "off")
            inside.setattr(api, "_isolation_state", False)
            response = api.app.test_client().open(
                urlsplit(url).path, method="POST", json=kwargs.get("json"), headers=headers,
            )
            try:
                answered = requests.models.Response()
                answered.status_code = response.status_code
                answered.headers.update(dict(response.headers))
                answered._content = response.get_data()
                answered._content_consumed = True
                answered.url = url
            finally:
                response.close()
        return answered

    monkeypatch.setattr(sandbox_client._sandbox_session, "post", post)
    return heard


def _on_a_thread_of_its_own(app, work):
    """What *work* returns, run on a thread that holds the app's context and
    no request, as a Solve's pool runs its rounds (``job_registry``); what
    it raised, raised here."""
    import threading

    from flask import has_request_context

    done: dict = {}

    def run():
        try:
            with app.app_context():
                done["in a request"] = has_request_context()
                done["returned"] = work()
        except Exception as exc:  # noqa: BLE001 - raised again on the test's thread
            done["raised"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=120)
    assert not thread.is_alive(), "the thread did not end"
    if "raised" in done:
        raise done["raised"]
    assert done["in a request"] is False
    return done["returned"]


@pytest.mark.parametrize("acting, expected", [
    (None, KEY),
    (EDITOR, f"77,{KEY}"),
], ids=["the-account-it-works-for", "an-editor-the-owner-invited"])
def test_the_first_rows_a_solves_rounds_read_of_a_json_dataset_are_read_for_the_account_its_runs_run_for(
    app, tmp_curio, monkeypatch, acting, expected,
):
    """The rows a round's null-column check reads of a JSON dataset its code
    reads, read on a thread that serves no request, as a Solve's pool reads
    them, name the account the rounds' runs run for and the owners they read
    for, and hold the dataset's rows."""
    from utk_curio.backend.app.agents.application.solve.verified_loop import VerifiedRounds

    data = tmp_curio / "datasets" / "counts.json"
    data.parent.mkdir(parents=True, exist_ok=True)
    data.write_text(json.dumps([{"area": "Loop", "count": 1}, {"area": "Pilsen", "count": 2}]), encoding="utf-8")
    heard = _heard_by_the_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    rounds = object.__new__(VerifiedRounds)
    rounds.user_key, rounds.project_id, rounds.acting_user = KEY, PID, acting
    rounds.node = {"id": "n1", "type": PY, "title": "Counts", "goal": "load the counts", "content": ""}
    rounds.candidate = 'import pandas as pd\nreturn pd.read_json(curio_data_path("imported.xcounts"))'
    rounds.dataset_paths = {"imported.xcounts": str(data)}
    rounds.dataset_formats = {"imported.xcounts": {"format": "json"}}
    rounds.grounding_base = {"keys": KEY}

    summaries = _on_a_thread_of_its_own(app, rounds._datasets_read)

    assert heard == [expected]
    assert [[column["name"] for column in summary["columns"]] for summary in summaries] == [["area", "count"]]


@pytest.mark.parametrize("acting, expected", [
    (None, KEY),
    (EDITOR, f"77,{KEY}"),
], ids=["the-account-it-works-for", "an-editor-the-owner-invited"])
def test_the_first_rows_a_solves_rounds_read_of_a_parquet_dataset_are_read_for_the_account_its_runs_run_for(
    app, tmp_curio, monkeypatch, acting, expected,
):
    """The rows a round's null-column check reads of a Parquet dataset its
    code reads, by the read ``parquet.first_rows`` on a thread that serves
    no request, as a Solve's pool reads them, name the account the rounds'
    runs run for and the owners they read for, and hold the dataset's
    rows."""
    import pandas as pd

    from utk_curio.backend.app.agents.application.solve.verified_loop import VerifiedRounds

    data = tmp_curio / "datasets" / "counts.parquet"
    data.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"area": ["Loop", "Pilsen"], "count": [1, 2]}).to_parquet(data)
    heard = _heard_by_the_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    rounds = object.__new__(VerifiedRounds)
    rounds.user_key, rounds.project_id, rounds.acting_user = KEY, PID, acting
    rounds.node = {"id": "n1", "type": PY, "title": "Counts", "goal": "load the counts", "content": ""}
    rounds.candidate = 'import pandas as pd\nreturn pd.read_parquet(curio_data_path("imported.xcounts"))'
    rounds.dataset_paths = {"imported.xcounts": str(data)}
    rounds.dataset_formats = {"imported.xcounts": {"format": "parquet"}}
    rounds.grounding_base = {"keys": KEY}

    summaries = _on_a_thread_of_its_own(app, rounds._datasets_read)

    assert heard == [expected]
    assert [[column["name"] for column in summary["columns"]] for summary in summaries] == [["area", "count"]]


def test_a_json_dataset_a_solves_rounds_cannot_read_now_is_described_by_none_of_its_rows_and_the_log_says_why(
    app, tmp_curio, monkeypatch, caplog,
):
    """A JSON dataset a round's code reads whose read cannot be made now,
    here as the folder its first rows are written to cannot be made, is
    described by none of its rows, as an unread one is, never as one that
    holds none, and the log says why in the refusal's words."""
    import errno
    import logging
    import os
    import tempfile

    from utk_curio.backend.app.agents.application.solve.verified_loop import VerifiedRounds

    data = tmp_curio / "datasets" / "counts.json"
    data.parent.mkdir(parents=True, exist_ok=True)
    data.write_text(json.dumps([{"area": "Loop", "count": 1}, {"area": "Pilsen", "count": 2}]), encoding="utf-8")
    real_mkdtemp = tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        if kwargs.get("prefix") == "curio-preview-":
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    rounds = object.__new__(VerifiedRounds)
    rounds.user_key, rounds.project_id, rounds.acting_user = KEY, PID, None
    rounds.node = {"id": "n1", "type": PY, "title": "Counts", "goal": "load the counts", "content": ""}
    rounds.candidate = 'import pandas as pd\nreturn pd.read_json(curio_data_path("imported.xcounts"))'
    rounds.dataset_paths = {"imported.xcounts": str(data)}
    rounds.dataset_formats = {"imported.xcounts": {"format": "json"}}
    rounds.grounding_base = {"keys": KEY}

    with caplog.at_level(logging.WARNING):
        summaries = _on_a_thread_of_its_own(app, rounds._datasets_read)

    assert summaries == []
    said = f"Could not make a folder for this read: {os.strerror(errno.ENOSPC)}"
    assert any(
        "imported.xcounts" in record.getMessage() and said in record.getMessage() for record in caplog.records
    ), [record.getMessage() for record in caplog.records]

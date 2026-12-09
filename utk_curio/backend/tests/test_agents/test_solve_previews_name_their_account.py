"""A Solve reads the outputs its runs made, to say what each holds, for the
account those runs are made for: the account the Solve works for, and for an
editor its owner invited, him, then her (``runner.run_account``). The backend
names that account in the ``X-Curio-Account`` header of each read
(``runner.load_artifact_preview``), and the sandbox makes the read as that
account's system account."""
from __future__ import annotations

import json
import types

import pytest

from utk_curio.backend.tests.test_agents.test_cuts_keep_no_key import KEY, PID, PY, _batch

#: The header a read names its account in, then the owners it reads for.
ACCOUNT_HEADER = "X-Curio-Account"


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
    (types.SimpleNamespace(id=77, is_guest=False, username="bob"), f"77,{KEY}"),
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

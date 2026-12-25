"""Playwright E2E: ``scripts/examples_in_browser.py``, which has Chrome run what
the server leaves of the dataflows Curio ships once a deploy ran them.

``interaction-autark`` leaves an Autark node that computes on the GPU, and the
pool, the map and the plot below it. The script's page runs them as Curio's own
account, and whoever opens the dataflow then finds the computed result beside
those of the nodes the server ran. How the command runs them on the server is
``test_runs/test_examples_command.py``'s.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_examples_in_browser_e2e.py -v
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from utk_curio.cli import dataflow, examples

from .utils import REPO_ROOT, stub_db_user

pytestmark = [pytest.mark.examples, pytest.mark.accounts]


@pytest.fixture()
def script():
    path = Path(REPO_ROOT, "scripts", "examples_in_browser.py")
    spec = importlib.util.spec_from_file_location("_scripts_examples_in_browser", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_page_runs_what_the_server_left_and_whoever_opens_the_dataflow_finds_its_result(
    page, frontend_server: str, current_server: str, script,
):
    token = stub_db_user(current_server, username="curio", name="Curio")["token"]
    ask, visitor = (dataflow.asking(urlsplit(current_server).port, who) for who in (token, ""))
    [row] = [row for row in examples.shipped(ask) if row["name"] == "interaction-autark"]
    as_shipped = ask("GET", f"/api/projects/{row['id']}")["spec"]

    [(_row, run, _seconds, wrong)] = examples._ended(ask, [row])
    assert wrong == []
    left = [step for step in run["steps"] if step["status"] in examples.LEFT]
    assert [step["nodeId"] for step in left] == ["ia-compute", "ia-pool", "ia-map", "ia-plot"]
    assert script.not_stored(ask, row, run) == [left[0]["label"]], "only the node that computes makes a result"

    page.context.add_cookies([{"name": "session_token", "value": token, "url": frontend_server}])
    assert script.run_in(page, ask, row, frontend_server) == []

    opened = visitor("GET", f"/api/projects/{row['id']}/shared?results=last")
    assert {output["node_id"] for output in opened["outputs"]} >= {"ia-data", "ia-compute"}
    assert ask("GET", f"/api/projects/{row['id']}")["spec"] == as_shipped, "the page's visit changed Curio's dataflow"

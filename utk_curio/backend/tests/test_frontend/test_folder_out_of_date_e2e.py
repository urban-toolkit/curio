"""Playwright E2E: a node that lists a folder outside Curio is out of date once
a file came there while its dataflow was closed.

A model writes its runs in a folder. Ana's dataflow lists them, and a Data Pool
shows the list. She runs it and leaves. Opened again with nothing new in the
folder, the node that lists it has its check mark. She leaves, the model writes
a run, and she opens the dataflow once more: the node has no check mark, the
Data Pool shows the list she left, and no node ran by itself. Her Run All shows
the new run's row, and the check mark is back.

The folder is on the computer Curio runs on, which may not be this test's, so
code that runs there writes the files.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_folder_out_of_date_e2e.py -v
"""
from __future__ import annotations

import re
import textwrap
import uuid

import pytest
from playwright.sync_api import expect

from .utils import (
    SandboxRuns,
    api_json,
    node_locator,
    require_owner_view,
    run_all_and_wait,
    stub_login_and_enter_workflow,
)

pytestmark = pytest.mark.accounts

NAME = "Runs in a folder"
PYTHON = "curio.builtin/python-computation"
LISTS, POOL = "lists-the-runs", "shows-the-runs"


def _spec(folder: str) -> dict:
    lists = f'''import os
import pandas as pd

folder = curio_data_path("{folder}")
return pd.DataFrame({{"run": sorted(os.listdir(folder))}})
'''
    nodes = [
        {"id": node_id, "type": node_type, "x": x, "y": 0, "content": content, "in": "DEFAULT", "out": "DEFAULT",
         "goal": "", "metadata": {"keywords": []}}
        for node_id, node_type, x, content in ((LISTS, PYTHON, 0, lists), (POOL, "curio.builtin/data-pool", 650, ""))
    ]
    edges = [{"id": f"reactflow__edge-{LISTS}out-{POOL}in", "source": LISTS, "target": POOL}]
    return {"dataflow": {"name": NAME, "task": "", "timestamp": 0, "provenance_id": NAME, "nodes": nodes, "edges": edges}}


def _the_model_writes(backend: str, token: str, folder: str, run: str) -> None:
    """The file of *run* in *folder*, on the computer Curio runs on."""
    code = f"import os\nos.makedirs({folder!r}, exist_ok=True)\nopen(os.path.join({folder!r}, {run!r}), 'w').close()\nreturn 1"
    reply = api_json(f"{backend}/processPythonCode", token, method="POST", timeout=120, payload={
        "code": textwrap.indent(code, "    "), "nodeType": PYTHON, "input": "", "saveOutputDataset": False,
    })
    assert reply["output"]["path"], reply


def test_a_file_that_came_while_the_dataflow_was_closed_takes_the_check_mark_until_run_all_shows_it(
    app_frontend, current_server, page,
):
    folder, base = f"/tmp/curio-e2e-runs-{uuid.uuid4().hex}", app_frontend.base_url
    session = stub_login_and_enter_workflow(
        page, frontend_url=base, backend_url=current_server, name="Ana", username=f"folder_{uuid.uuid4().hex[:8]}",
        project_name=NAME, project_spec=_spec(folder),
    )
    require_owner_view(page)
    token, project_id = session["token"], session["project"]["id"]
    rows = node_locator(page, POOL).locator("table").first.locator("tbody tr")
    mark = node_locator(page, LISTS).locator('[data-curio-node-icon] [data-tooltip="Executed"]')
    first, second = re.compile("monday"), re.compile("tuesday")

    def left_and_opened_again(meanwhile=lambda: None) -> list:
        """The nodes that ran as the dataflow was opened."""
        page.goto(f"{base}/projects")
        page.wait_for_load_state("domcontentloaded")
        meanwhile()
        runs = SandboxRuns(page, token, project_id)
        page.goto(f"{base}/dataflow/{project_id}")
        expect(rows).to_have_text([first], timeout=60000)
        return runs.stop()

    _the_model_writes(current_server, token, folder, "monday.json")
    node_locator(page, LISTS).wait_for(state="visible", timeout=45000)
    run_all_and_wait(page)
    expect(rows).to_have_text([first], timeout=60000)

    assert left_and_opened_again() == []
    expect(mark).to_have_count(1, timeout=30000)

    ran = left_and_opened_again(lambda: _the_model_writes(current_server, token, folder, "tuesday.json"))
    assert ran == [], "a node ran as the dataflow was opened"
    expect(mark).to_have_count(0)

    run_all_and_wait(page)
    expect(rows).to_have_text([first, second], timeout=60000)
    expect(mark).to_have_count(1, timeout=30000)

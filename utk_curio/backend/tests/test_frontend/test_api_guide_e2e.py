"""Playwright E2E: the code of docs/API.md, run as the guide gives it.

A program signs in, makes a dataflow, adds nodes, changes the code of one,
runs them and reads what they return. A canvas opened on the dataflow
meanwhile shows each change, and what the run made, with no reload.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from .utils import (
    REPO_ROOT, api_json, node_locator, read_node_output_text, wait_for_dataflow_open, wait_for_node_code, wait_for_node_done,
)

pytestmark = pytest.mark.no_accounts


def test_the_guides_program_builds_a_dataflow_an_open_canvas_follows(app_frontend, current_server):
    guide = Path(REPO_ROOT, "docs", "API.md").read_text(encoding="utf-8")
    connect, make, add_nodes, change_code, run = re.findall(r"```python\n(.*?)```", guide, re.DOTALL)
    assert '"http://localhost:5002"' in connect
    program: dict = {}
    exec(connect.replace("http://localhost:5002", current_server), program)
    exec(make, program)
    page = app_frontend.page
    try:
        app_frontend.goto_page(f"/dataflow/{program['dataflow']}")
        wait_for_dataflow_open(page)
        assert page.locator(".react-flow__node").count() == 0

        exec(add_nodes, program)
        wait_for_node_code(page, "largest", "return input_0.nlargest(2, 'area')")
        node_locator(page, "roofs").wait_for()
        page.locator(".react-flow__edge").wait_for(state="attached")
        exec(change_code, program)
        wait_for_node_code(page, "largest", "return input_0.nlargest(1, 'area')")

        exec(run, program)
        assert program["run"]["status"] == "succeeded", program["run"]
        assert program["rows"] == {"roof": ["B"], "area": [340]}
        wait_for_node_done(page, "largest", node_type="PYTHON")
        assert program["output"] in read_node_output_text(page, "largest")
    finally:
        api_json(f"{current_server}/api/projects/{program['dataflow']}", program["token"], method="DELETE")

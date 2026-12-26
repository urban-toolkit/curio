"""Playwright E2E: Monaco, the code editor, comes only with a page that shows one.

It is 4 MB in files of its own, which ``components/editing/Editor.tsx`` asks for
when an editor is drawn, the canvas as it opens, and the gallery ahead of it,
once it is idle. ``window.monaco`` is set as they load
(``components/editing/monacoSetup.ts``), so a page where it is undefined never
loaded them: sign-in here, and a dashboard of charts in
``test_dashboard_page_e2e.py``'s
``test_the_owner_opens_a_dashboard_that_draws_without_a_run``. A dashboard's
tile that shows its node's code does load it, which that module's
``test_scenarios_get_a_column_each_under_a_header_in_their_color`` holds.

On the canvas the editor has to come from this Curio: one drawn before Monaco
was handed to its React wrapper downloads Monaco from a CDN.
"""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

from .utils import (
    no_host_but_the_stacks,
    node_locator,
    read_node_code,
    require_owner_view,
    run_node_and_wait,
    stub_db_login,
    stub_login_and_enter_workflow,
    wait_for_projects_page,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

NODE = "typed-node"
CODE = "return 40 + 2"
TYPED = "  # typed"


def _spec() -> dict:
    return {
        "dataflow": {
            "name": "Editor on demand",
            "task": "",
            "timestamp": 1789193389280,
            "provenance_id": "Editor on demand",
            "nodes": [{
                "id": NODE,
                "type": "curio.builtin/python-computation",
                "x": 0,
                "y": 0,
                "content": CODE,
                "in": "DEFAULT",
                "out": "DEFAULT",
                "goal": "",
                "metadata": {"keywords": []},
            }],
            "edges": [],
        }
    }


def test_the_sign_in_page_never_loads_the_code_editor(app_frontend: "FrontendPage", page):
    page.goto(f"{app_frontend.base_url}/auth/signin")
    page.get_by_role("button", name="Sign in", exact=True).wait_for(timeout=45000)
    page.wait_for_load_state("networkidle")

    assert page.evaluate("typeof window.monaco") == "undefined", "the sign-in page loaded the code editor"


def test_the_gallery_loads_the_code_editor_ahead_of_the_canvas(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """So the first dataflow somebody opens from it shows its editors at once."""
    stub_db_login(
        page, app_frontend.base_url, current_server,
        username=f"on_demand_{uuid.uuid4().hex[:8]}", name="Editor On Demand",
        project_name="Editor on demand", project_spec=_spec(),
    )
    page.goto(f"{app_frontend.base_url}/projects")
    wait_for_projects_page(page, timeout=45000)
    page.wait_for_function("typeof window.monaco === 'object'", timeout=30000)


def test_a_nodes_editor_takes_typing_and_runs_with_nothing_from_outside_the_stack(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    with no_host_but_the_stacks(page):
        stub_login_and_enter_workflow(
            page,
            frontend_url=app_frontend.base_url,
            backend_url=current_server,
            username=f"on_demand_{uuid.uuid4().hex[:8]}",
            name="Editor On Demand",
            project_name="Editor on demand",
            project_spec=_spec(),
        )
        require_owner_view(page)
        node = node_locator(page, NODE)
        node.wait_for(state="visible", timeout=45000)

        lines = node.locator(".monaco-editor .view-lines").first
        lines.wait_for(state="visible", timeout=30000)
        assert read_node_code(page, NODE) == CODE
        lines.click()
        page.keyboard.press("ControlOrMeta+End")
        page.keyboard.type(TYPED)
        assert read_node_code(page, NODE) == CODE + TYPED

        output = run_node_and_wait(page, NODE, node_type="PYTHON_COMPUTATION", timeout_ms=120000)
        assert "Saved to file" in output, f"the node ran to {output!r}"

"""Playwright E2E: an agent's widget value runs its node from the tab whose chat asked.

Ana owns a dataflow with "Run stale nodes automatically" on: a Python node
that reads a slider of its own, ``factor``, with the Node Builder on it. She
has the dataflow open in two tabs, each bound to its doc, and each ran it.

In her first tab she asks the Node Builder, in its chat, to set the factor to
7, and it does. That tab runs the node with the new value as a value set there
runs it: once, on the server, as an automatic run. Her second tab, as any tab
whose chat did not ask, takes the value through the doc, shows the node out of
date and runs nothing.

The model is the scripted one, its replies kept for the Node Builder's
attachment.
"""

from __future__ import annotations

import json
import re
import time
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_auto_run_e2e import _runs, _toggle, _view_menu, _wait_for_output
from .utils import (
    api_json,
    node_locator,
    read_node_output_text,
    run_all_and_wait,
    script_agent_replies,
    stub_db_login,
    use_scripted_llm,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER, OWNER_NAME = "agent_auto_run_e2e", "Agent Auto Run"
AGENT = "agent.curio.node-builder@1"
PYTHON = "curio.builtin/python-computation"
READS = "agent-reads-factor"
#: The mark a node's header shows once it ran, which a node out of date has not.
EXECUTED = '[data-curio-node-icon] [data-tooltip="Executed"]'
REPLY = "The factor is 7 now."


def _spec() -> dict:
    slider = {"name": "factor", "type": "slider", "label": "Factor", "default": 2,
              "options": {"min": 0, "max": 10, "step": 1}}
    node = {"id": READS, "type": PYTHON, "x": 700, "y": 80,
            "content": "value = [!! factor !!]\nprint(f'<<A {value * 10}>>')\nreturn value * 10\n",
            "metadata": {"widgets": [slider]}}
    return {
        "name": "Agent auto-run",
        "dataflow": {"name": "Agent auto-run", "nodes": [node], "edges": [], "autoRun": True,
                     "task": "", "timestamp": 0, "provenance_id": "Agent auto-run"},
    }


def _settings_tail(node_id: str, widgets: dict) -> str:
    request = {"toolRequest": {"tool": "node.settings.write", "params": {"nodeId": node_id, "widgets": widgets}}}
    return "```curio.v1\n" + json.dumps(request) + "\n```"


def _open(page, base: str, project_id: str) -> None:
    """Open the dataflow, and wait until its room names this tab its owner and
    the canvas is bound to the dataflow's doc."""
    page.goto(f"{base}/dataflow/{project_id}", timeout=120000)
    node_locator(page, READS).wait_for(timeout=45000)
    try:
        page.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)
        page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
    except Exception as exc:  # noqa: BLE001 - said in the test's words
        raise AssertionError("the dataflow's room never named this tab its owner, with its doc bound") from exc


def _auto_run_is_on(page) -> None:
    _view_menu(page).click()
    expect(_toggle(page)).to_have_attribute("aria-pressed", "true", timeout=15000)
    page.keyboard.press("Escape")
    expect(_toggle(page)).to_have_count(0)


def _open_chat(page):
    opener = page.get_by_role("button", name=re.compile(r"^Open chat with Node Builder")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    panel = page.get_by_role("dialog", name=re.compile(r"^Chat with Node Builder"))
    expect(panel).to_be_visible(timeout=20000)
    return panel


@pytest.fixture()
def tabs_context(browser):
    context = browser.new_context(viewport={"width": 1280, "height": 768}, reduced_motion="reduce")
    try:
        yield context
    finally:
        context.close()


def test_an_agents_widget_value_runs_its_node_in_the_askers_tab_and_leaves_it_out_of_date_in_another(
    app_frontend: "FrontendPage", current_server: str, tabs_context,
):
    base, backend = app_frontend.base_url, current_server
    asker = tabs_context.new_page()
    login = stub_db_login(asker, frontend_url=base, backend_url=backend, username=OWNER, name=OWNER_NAME,
                          project_name="Agent auto-run", project_spec=_spec())
    token, project_id = login["token"], login["project"]["id"]
    use_scripted_llm(backend, token)
    agents = f"{backend}/api/agents/projects/{project_id}"
    api_json(f"{agents}/install", token, method="POST", payload={"coord": AGENT})
    attachment = api_json(f"{agents}/attachments", token, method="POST",
                          payload={"coord": AGENT, "target": {"kind": "node", "targetId": READS}})["attachmentId"]

    # Two tabs of Ana's on the dataflow, auto-run on in each, and each ran it.
    _open(asker, base, project_id)
    other = tabs_context.new_page()
    _open(other, base, project_id)
    for page in (asker, other):
        _auto_run_is_on(page)
        run_all_and_wait(page)
        expect(node_locator(page, READS).locator(EXECUTED)).to_have_count(1, timeout=30000)
    _wait_for_output(asker, READS, "<<A 20>>", "After Run All")
    before = len(_runs(backend, token, project_id))

    # Ana asks in her first tab, and the Node Builder sets the factor to 7.
    script_agent_replies(backend, _settings_tail(READS, {"factor": 7}), REPLY,
                         attachment=attachment, dataflow=project_id)
    chat = _open_chat(asker)
    chat.get_by_role("textbox", name=re.compile(r"^Message ")).fill("Set the factor to 7.")
    chat.get_by_role("button", name="Send", exact=True).click()

    # Her other tab takes the value through the doc: the node is out of date there.
    expect(node_locator(other, READS).locator(EXECUTED)).to_have_count(0, timeout=60000)
    # The tab whose chat asked runs the node with it, as a value set there runs it.
    _wait_for_output(asker, READS, "<<A 70>>",
                     "In the tab whose chat asked, once the agent set the factor to 7 with auto-run on")
    expect(chat.get_by_text(REPLY)).to_be_visible(timeout=60000)

    # Once, as an automatic run of the node: the other tab started none.
    time.sleep(3)
    runs = _runs(backend, token, project_id)
    assert len(runs) == before + 1, f"the agent's value started {len(runs) - before} runs: {runs[:3]}"
    auto = api_json(f"{backend}/api/runs/{runs[0]['id']}", token, dataflow=project_id)
    assert auto["trigger"] == "auto", auto
    assert [step["nodeId"] for step in auto["steps"]] == [READS], auto["steps"]
    expect(node_locator(other, READS).locator(EXECUTED)).to_have_count(0)
    assert "<<A 70>>" not in read_node_output_text(other, READS)

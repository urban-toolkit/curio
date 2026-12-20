"""Playwright E2E: the View Analyst pins a node, and the dashboard shows it.

Ana owns a dataflow whose chart draws a producer's rows through a Data Pool,
with the View Analyst on its canvas, and Ben, an editor she invited, has it
open too. Ana runs the chart, then asks the View Analyst in its chat to put
the chart on the dashboard; on Curio's scripted model it pins the chart with
dashboard.write.

The pin lands at once as the agent's change, with its Undo in Ana's chat, and
Ben's tab shows the chart pinned. Ana's tab, whose ask it was, saves the
output the tile draws, as her own pin does, so the dashboard page opens with
the chart drawn from that saved output and starts no run.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from .utils import (
    api_json,
    assert_vega_canvas_rendered,
    node_locator,
    play_node,
    script_agent_replies,
    stub_db_login,
    use_scripted_llm,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER_NAME, EDITOR_NAME = "Pin Owner", "Pin Editor"
AGENT = "agent.curio.view-analyst@1"
AGENT_NAME = "View Analyst"
NAME = "The View Analyst pins"
PRODUCER, POOL, CHART = "pin-producer", "pin-pool", "pin-chart"
#: Three bars, so "the chart drew" and "the chart drew the saved rows" are
#: the same assertion.
PRODUCER_CODE = (
    "import pandas as pd\n\n"
    "return pd.DataFrame({'category': ['a', 'b', 'c'], 'count': [3, 7, 5]})\n"
)
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": "bar",
    "encoding": {
        "x": {"field": "category", "type": "nominal"},
        "y": {"field": "count", "type": "quantitative"},
    },
}, indent=2)
#: A pinned node's header offers to unpin it.
PINNED = '[data-tooltip="Unpin from dashboard"]'


def _node(node_id: str, node_type: str, x: int, content: str = "") -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": 0, "in": "DEFAULT", "out": "DEFAULT",
        "goal": "", "metadata": {"keywords": []}, "content": content,
    }


def _spec() -> dict:
    """Producer, then a Data Pool, then a Vega-Lite chart; nothing pinned. The
    producer's own Save output is off, which the e2e stack turns on for every
    node by default, so only a pin saves its output."""
    return {
        "dataflow": {
            "name": NAME, "task": "", "description": "", "packages": [], "datasets": [],
            "nodes": [
                {**_node(PRODUCER, "curio.builtin/data-loading", 0, PRODUCER_CODE), "saveOutputDataset": False},
                _node(POOL, "curio.builtin/data-pool", 700),
                _node(CHART, "curio.builtin/vis-vega", 1400, CHART_SPEC),
            ],
            "edges": [
                {"id": f"reactflow__edge-{PRODUCER}out-{POOL}in", "source": PRODUCER, "target": POOL},
                {"id": f"reactflow__edge-{POOL}out-{CHART}in", "source": POOL, "target": CHART},
            ],
        },
    }


def _pin_tail(node_id: str) -> str:
    """The model's reply that pins *node_id*, as the fenced protocol carries it."""
    request = {"toolRequest": {"tool": "dashboard.write", "params": {"pin": [node_id]}}}
    return "```curio.v1\n" + json.dumps(request) + "\n```"


class _Dataflow:
    """Ana's dataflow, and a browser for each person who opens it."""

    def __init__(self, base: str, backend: str, browser):
        self.base, self.backend, self.browser = base, backend, browser
        self.contexts = []
        self.tokens: dict[str, str] = {}
        self.project_id = None
        suffix = uuid.uuid4().hex[:8]
        self.owner, self.editor = f"dash_pin_owner_{suffix}", f"dash_pin_editor_{suffix}"

    def person(self, username: str, name: str, *, owns: bool = False):
        context = self.browser.new_context(viewport={"width": 1280, "height": 768}, reduced_motion="reduce")
        self.contexts.append(context)
        page = context.new_page()
        login = stub_db_login(
            page, frontend_url=self.base, backend_url=self.backend, username=username, name=name,
            **({"project_name": NAME, "project_spec": _spec()} if owns else {}),
        )
        self.tokens[username] = login["token"]
        if owns:
            self.project_id = login["project"]["id"]
        return page

    def attach_agent(self) -> None:
        """The View Analyst on the canvas, answering on Ana's scripted model."""
        token = self.tokens[self.owner]
        use_scripted_llm(self.backend, token)
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", token, method="POST", payload={"coord": AGENT})
        api_json(f"{base}/attachments", token, method="POST", payload={"coord": AGENT, "target": {"kind": "canvas"}})

    def invite(self, username: str) -> None:
        api_json(f"{self.backend}/api/projects/{self.project_id}/editors", self.tokens[self.owner],
                 method="POST", payload={"username": username})

    def open(self, page, role: str) -> None:
        """Open the dataflow's link, and wait until its room names this tab
        *role* and the canvas is bound to the dataflow's doc."""
        page.goto(f"{self.base}/dataflow/{self.project_id}", timeout=120000)
        for node_id in (PRODUCER, POOL, CHART):
            node_locator(page, node_id).wait_for(timeout=30000)
        try:
            page.locator(f'[data-curio-room-role="{role}"]').wait_for(state="attached", timeout=30000)
            page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
        except Exception as exc:  # noqa: BLE001 - said in the test's words
            raise AssertionError(f"the dataflow's room never named this tab its {role}, with its doc bound") from exc

    def saved(self) -> dict:
        return api_json(f"{self.backend}/api/projects/{self.project_id}", self.tokens[self.owner])

    def close(self) -> None:
        for context in self.contexts:
            context.close()


@pytest.fixture()
def dataflow(app_frontend: "FrontendPage", current_server: str, browser):
    opened = _Dataflow(app_frontend.base_url, current_server, browser)
    try:
        yield opened
    finally:
        opened.close()


def _open_chat(page):
    """Click the View Analyst's avatar in the canvas's dock, and return its chat panel."""
    opener = page.get_by_role("button", name=re.compile(rf"^Open chat with {AGENT_NAME}")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    panel = page.get_by_role("dialog", name=re.compile(rf"^Chat with {AGENT_NAME}"))
    expect(panel).to_be_visible(timeout=20000)
    return panel


def _wait_until(check, what: str, timeout: float = 30.0):
    """Poll *check* until it gives something true, or fail saying *what* never came."""
    deadline = time.time() + timeout
    found = check()
    while not found and time.time() < deadline:
        time.sleep(0.25)
        found = check()
    assert found, f"{what} within {timeout:.0f}s"
    return found


def _starts_a_run(request) -> bool:
    """A viewer's run started (``POST /api/projects/<id>/dashboard/runs``)."""
    return request.method == "POST" and urlsplit(request.url).path.endswith("/dashboard/runs")


def test_the_view_analyst_pins_a_chart_a_second_tab_shows_it_and_the_dashboard_draws_its_saved_data(dataflow):
    owner = dataflow.person(dataflow.owner, OWNER_NAME, owns=True)
    dataflow.attach_agent()
    editor = dataflow.person(dataflow.editor, EDITOR_NAME)
    dataflow.invite(dataflow.editor)
    dataflow.open(owner, "owner")
    dataflow.open(editor, "editor")

    # Ana runs the chart, so her canvas holds the rows the tile draws.
    play_node(owner, CHART)
    wait_for_node_done(owner, CHART, node_type="vis-vega", timeout_ms=180000)
    assert_vega_canvas_rendered(owner, CHART, timeout=60000)
    for page in (owner, editor):
        expect(node_locator(page, CHART).locator(PINNED)).to_have_count(0)
    assert dataflow.saved()["outputs"] == [], "an output was saved before anything was pinned"

    # Ana asks in the View Analyst's chat; its scripted model pins the chart.
    script_agent_replies(
        dataflow.backend, _pin_tail(CHART), "The chart is on the dashboard.", dataflow=dataflow.project_id,
    )
    panel = _open_chat(owner)
    panel.get_by_role("textbox", name=re.compile(r"^Message ")).fill("Put the chart on the dashboard.")
    panel.get_by_role("button", name="Send", exact=True).click()

    # It lands at once as the agent's change, with its Undo.
    card = panel.get_by_role("group", name="Change: Changed the dashboard").first
    expect(card).to_be_visible(timeout=60000)
    expect(card.get_by_text(re.compile(r"^Pinned "))).to_be_visible(timeout=10000)
    expect(card.get_by_role("button", name="Undo")).to_be_visible(timeout=10000)
    expect(panel.get_by_text("The chart is on the dashboard.")).to_be_visible(timeout=30000)

    # Ben's tab shows the chart pinned, and so does Ana's.
    expect(node_locator(editor, CHART).locator(PINNED)).to_have_count(1, timeout=30000)
    expect(node_locator(owner, CHART).locator(PINNED)).to_have_count(1, timeout=30000)
    _wait_until(
        lambda: next(n for n in dataflow.saved()["spec"]["dataflow"]["nodes"] if n["id"] == CHART)
        .get("dashboardPinned") is True,
        "the saved dataflow never held the chart pinned",
    )

    # Ana's tab saves the output the tile draws, as her own pin does: the
    # producer's, since the pool passes its rows through and the chart draws them.
    recorded = _wait_until(
        lambda: [output["node_id"] for output in dataflow.saved()["outputs"]] or None,
        "Ana's tab never saved the output the pinned chart draws",
    )
    assert recorded == [PRODUCER], f"the pin saved {recorded!r}; the tile draws the producer's output alone"

    # The dashboard page shows the tile from its saved data: nothing runs.
    page = owner.context.new_page()
    started: list[str] = []
    page.on("request", lambda request: started.append(request.url) if _starts_a_run(request) else None)
    page.goto(f"{dataflow.base}/dashboard/{dataflow.project_id}")
    page.get_by_test_id("open-dataflow-link").wait_for(state="visible", timeout=45000)
    assert_vega_canvas_rendered(page, CHART, timeout=90000)
    assert started == [], f"opening the dashboard started a run: {started!r}"
    visible = page.evaluate(
        "() => window.__curio_reactFlow.getNodes()"
        ".filter((n) => n.style?.display !== 'none').map((n) => n.id)"
    )
    assert visible == [CHART], f"tiles on the page: {visible!r}"

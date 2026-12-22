"""Playwright E2E: the builder's chat says while its check runs a node, and Stop ends the turn and the node.

Ana owns a dataflow of one Python node, Grid, with the Node Builder attached
to it. Ben, an editor she invited, has it open too, and both have the Node
Builder's chat open.

Ana asks the Node Builder to check the code it wrote for Grid, and it hands
the code to the builders' check. Before the Evaluator reads a word, Curio
runs Grid once as a try that keeps nothing, and the run takes its time: the
test rig holds it. Ana's chat says what runs and that nothing it makes is
kept, and its status names Grid and counts the run's own time; Ben's open
chat says the same, with no reload. Ana presses Stop while Grid still runs:
Send comes back at once, and the stopped reply says who stopped it, and that
nothing the run makes is kept and Grid's code stays as the builder wrote it.

That hold keeps Grid out of the sandbox. In the second test nothing is held:
Grid is a JavaScript node that takes two minutes, and the sandbox runs it as
Ana presses Stop. The sandbox ends it within seconds.

The model is the scripted one, its replies kept for Ana's dataflow; in the
first test runs on the server are held (``/api/testing/run-hold``) from Ana's
ask to the test's end, and let go then.
"""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import (
    api_json,
    held_server_nodes,
    hold_server_runs,
    node_locator,
    save_workflow_test_screenshot,
    script_agent_replies,
    stub_db_login,
    use_scripted_llm,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER, EDITOR = "check_run_owner_e2e", "check_run_editor_e2e"
OWNER_NAME, EDITOR_NAME = "Ana", "Ben"
NODE_BUILDER = "agent.curio.node-builder@1"
PYTHON = "curio.builtin/python-computation"
JAVASCRIPT = "curio.builtin/js-computation"
#: JavaScript that takes two minutes, far past what a Stop may take.
TWO_MINUTES = "await new Promise((next) => setTimeout(next, 120000));\nreturn 1;"
#: How soon after Stop the sandbox must have ended the node, in seconds.
ENDS_WITHIN = 30
GRID = "check-run-grid"
CHAT = '[role="dialog"][aria-label^="Chat with Node Builder"]'
FRAMES = "builders-check-run"
#: What the builder's model writes: its request of the check, then (never
#: reached here) the Evaluator's answer and its own last.
REQUEST = ('```curio.v1\n{"delegateRequest": {"capability": "content.quality.evaluate", '
           '"inputs": {"intent": "Check that Grid returns one row"}}}\n```')
RUNNING = "Running Grid once for the Evaluator's check. Nothing it makes is kept."
STOPPED_NOTE = ("Stopped while Grid ran for the check. Nothing the run makes is kept, "
                "and Grid's code stays as the builder wrote it.")


def _spec(node_type: str = PYTHON, content: str = "return 1") -> dict:
    node = {"id": GRID, "type": node_type, "x": 0, "y": 0, "title": "Grid", "content": content,
            "goal": "Return one row"}
    return {"name": "Check run", "dataflow": {"name": "Check run", "nodes": [node], "edges": []}}


class _Room:
    """Ana's dataflow, its Node Builder on Grid, and a browser for each person who opens it."""

    def __init__(self, base: str, backend: str, browser):
        self.base, self.backend, self.browser = base, backend, browser
        self.contexts = []
        self.tokens: dict[str, str] = {}
        self.project_id = None

    def person(self, username: str, name: str, *, owns: dict | None = None):
        """*name*'s own browser page, with the dataflow *owns* made as theirs."""
        context = self.browser.new_context(viewport={"width": 1280, "height": 768}, reduced_motion="reduce")
        self.contexts.append(context)
        page = context.new_page()
        login = stub_db_login(
            page, frontend_url=self.base, backend_url=self.backend, username=username, name=name,
            **({"project_name": "Check run", "project_spec": owns} if owns else {}),
        )
        self.tokens[username] = login["token"]
        if owns:
            self.project_id = login["project"]["id"]
        return page

    def attach_builder(self) -> str:
        """The Node Builder on Grid, answering on Ana's scripted model; its attachment's id."""
        use_scripted_llm(self.backend, self.tokens[OWNER])
        base = f"{self.backend}/api/agents/projects/{self.project_id}"
        api_json(f"{base}/install", self.tokens[OWNER], method="POST", payload={"coord": NODE_BUILDER})
        return api_json(f"{base}/attachments", self.tokens[OWNER], method="POST",
                        payload={"coord": NODE_BUILDER, "target": {"kind": "node", "targetId": GRID}})["attachmentId"]

    def invite(self, username: str) -> None:
        api_json(f"{self.backend}/api/projects/{self.project_id}/editors", self.tokens[OWNER],
                 method="POST", payload={"username": username})

    def open(self, page, role: str) -> None:
        """Open the dataflow, and wait until its room names this tab *role* and
        its canvas is bound to the dataflow's doc."""
        page.goto(f"{self.base}/dataflow/{self.project_id}", timeout=120000)
        node_locator(page, GRID).wait_for(timeout=30000)
        try:
            page.locator(f'[data-curio-room-role="{role}"]').wait_for(state="attached", timeout=30000)
            page.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
        except Exception as exc:  # noqa: BLE001 - said in the test's words
            raise AssertionError(f"the dataflow's room never named this tab its {role}") from exc

    def close(self) -> None:
        for context in self.contexts:
            try:
                context.close()
            except Exception:  # noqa: BLE001 - a context the test closed already
                pass


@pytest.fixture()
def room(app_frontend: "FrontendPage", current_server: str, browser):
    opened = _Room(app_frontend.base_url, current_server, browser)
    try:
        yield opened
    finally:
        opened.close()


def _open_chat(page):
    """The Node Builder's chat, opened from its badge in the canvas's dock."""
    opener = page.get_by_role("button", name=re.compile(r"^Open chat with Node Builder")).first
    expect(opener).to_be_visible(timeout=20000)
    opener.click()
    panel = page.locator(CHAT)
    expect(panel).to_be_visible(timeout=20000)
    return panel


def _wait_until_held(backend: str, timeout: float = 30.0) -> None:
    """Wait until a node of a run on the server waits at the test rig's hold."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if held_server_nodes(backend) >= 1:
            return
        time.sleep(0.1)
    raise AssertionError("no node of the check's run waited at the hold")


def _nodes_in_the_sandbox(room) -> int | None:
    """How many node runs the sandbox has now, those of every backend process
    (``/api/monitor``), or None when one of them did not say."""
    body = api_json(f"{room.backend}/api/monitor", room.tokens[OWNER])
    if (body.get("backendProcesses") or {}).get("missing"):
        return None
    return body["execution"]["backend"]["inFlight"]


def _wait_for_nodes_in_the_sandbox(room, count: int, timeout: float, failure: str) -> None:
    """Wait until the sandbox has *count* node runs."""
    deadline = time.monotonic() + timeout
    while (running := _nodes_in_the_sandbox(room)) != count:
        assert time.monotonic() < deadline, f"{failure}: it has {running} node runs after {timeout:.0f} s"
        time.sleep(0.25)


def test_the_builders_chat_says_while_its_check_runs_grid_and_stop_ends_the_turn_at_once(room):
    owner = room.person(OWNER, OWNER_NAME, owns=_spec())
    room.attach_builder()
    editor = room.person(EDITOR, EDITOR_NAME)
    room.invite(EDITOR)
    room.open(owner, "owner")
    room.open(editor, "editor")
    ana, ben = _open_chat(owner), _open_chat(editor)
    script_agent_replies(room.backend, REQUEST, "[note] The code returns one row.\nVerdict: fits",
                         "The check found nothing that contradicts the goal.", dataflow=room.project_id)
    hold_server_runs(room.backend, True)
    try:
        ana.get_by_role("textbox", name=re.compile(r"^Message ")).fill("Check the code you wrote for Grid")
        ana.get_by_role("button", name="Send", exact=True).click()

        # While Grid runs for the check: what runs, and the run's own clock.
        expect(ana.get_by_text(RUNNING, exact=True)).to_be_visible(timeout=30000)
        expect(ana.get_by_text(re.compile(r"^Running Grid for the check… · \d+:\d{2}$"))).to_be_visible(
            timeout=10000)
        # Ben's open chat follows Ana's turn.
        expect(ben.get_by_text(RUNNING, exact=True)).to_be_visible(timeout=30000)
        _wait_until_held(room.backend)
        save_workflow_test_screenshot(owner, FRAMES, test_name="check-running", clip_selector=CHAT)

        # Stop ends the turn at once, while Grid still runs.
        ana.get_by_role("button", name="Stop", exact=True).click()
        expect(ana.get_by_role("button", name="Send", exact=True)).to_be_visible(timeout=10000)
        expect(ana.get_by_text(re.compile(r"^Stopped by Ana after \d+s$"))).to_be_visible(timeout=10000)
        expect(ana.get_by_text(STOPPED_NOTE, exact=True)).to_be_visible(timeout=10000)
        assert held_server_nodes(room.backend) >= 1, "Grid's run ended before the turn's Stop was told"
    finally:
        hold_server_runs(room.backend, False)
    deadline = time.monotonic() + 30
    while held_server_nodes(room.backend) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert held_server_nodes(room.backend) == 0, "Grid's run still waits after the hold was let go"


def test_stop_ends_the_node_the_check_runs_in_the_sandbox(room):
    """Ana presses Stop while the sandbox runs Grid for the check: Grid's code
    ends there within seconds, not after its two minutes."""
    owner = room.person(OWNER, OWNER_NAME, owns=_spec(JAVASCRIPT, TWO_MINUTES))
    room.attach_builder()
    room.open(owner, "owner")
    ana = _open_chat(owner)
    script_agent_replies(room.backend, REQUEST, "[note] The code returns one row.\nVerdict: fits",
                         "The check found nothing that contradicts the goal.", dataflow=room.project_id)
    _wait_for_nodes_in_the_sandbox(room, 0, 60, "the sandbox still runs a node of an earlier test")

    ana.get_by_role("textbox", name=re.compile(r"^Message ")).fill("Check the code you wrote for Grid")
    ana.get_by_role("button", name="Send", exact=True).click()
    expect(ana.get_by_text(RUNNING, exact=True)).to_be_visible(timeout=30000)
    _wait_for_nodes_in_the_sandbox(room, 1, 30, "the sandbox never ran Grid for the check")
    # Past five seconds of the run's own clock Node runs Grid's code.
    expect(ana.get_by_text(re.compile(
        r"^Running Grid for the check… · (0:0[5-9]|0:[1-5]\d|[1-9]\d*:\d{2})$"))).to_be_visible(timeout=20000)

    ana.get_by_role("button", name="Stop", exact=True).click()
    expect(ana.get_by_role("button", name="Send", exact=True)).to_be_visible(timeout=10000)
    expect(ana.get_by_text(STOPPED_NOTE, exact=True)).to_be_visible(timeout=10000)
    _wait_for_nodes_in_the_sandbox(room, 0, ENDS_WITHIN, "Ana pressed Stop and the sandbox still runs Grid")

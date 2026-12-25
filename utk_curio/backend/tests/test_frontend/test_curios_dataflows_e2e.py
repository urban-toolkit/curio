"""Playwright E2E: Curio's dataflows beside one's own, and how a change to one is kept.

One account named Curio owns the shipped dataflows. Every account's gallery
lists them beside its own, filtered by user, and the canvas of one of them says
how to keep a change:

* an account copies it, and the copy opens with the change and its result. It
  joins no room there: the canvas is that tab's alone, and names an id of its
  own, so any backend process answers it (e2e-desktop's stack runs two);
* a hosted guest works on a copy of its own, kept for the visit, and creates an
  account to keep it. Once signed up, the account has the change and its
  result, and the guest's sign-in is over.

The dataflow whose code the tests change is a stand-in for a shipped one: with
sign-in, ``/api/testing/stub-project`` asked for the shared guest gives it to
Curio's own account. Its node computes bars, and a chart draws them, so what
the chart draws says which code its result is of (test_run_all_reuse_e2e.py).
A frame of the canvas shows each message: an account's over its change, and a
guest's with an agent on the canvas, the dock and the title in rows below it.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_curios_dataflows_e2e.py -v --with-examples
"""
from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING
from urllib.error import HTTPError
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from .test_run_all_reuse_e2e import BARS_CODE, BARS_ID, BENS, BENS_CODE, _reopen, _spec_of_bars, _wait_for_bars
from .utils import (
    DEFAULT_TEST_PASSWORD,
    KEEP_VEGA_VIEWS_INIT,
    SandboxRuns,
    api_json,
    named_dataflow,
    node_locator,
    project_card,
    read_node_code,
    require_owner_view,
    run_all_and_wait,
    save_workflow_test_screenshot,
    set_node_code,
    signup_e2e_user,
    stub_db_login,
    wait_for_changes_kept,
    wait_for_projects_page,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

FOR_AN_ACCOUNT = "This is Curio's dataflow. Copy it to your account to keep your changes."
FOR_A_GUEST = "This is Curio's dataflow. Create an account and copy it to keep your changes."
COPY = "Copy to my account"
CREATE = "Create an account"
#: A shipped dataflow of a loader and a chart.
SHIPPED = "Vega-Lite chained transforms"
BARS = "Bars of Curio's"
AGENT = "agent.curio.dataflow-builder@1"
DOCK = '[role="toolbar"][aria-label="Canvas agents"]'
FRAMES = "curios-dataflow"

# How many lines an element's text takes.
_LINES_JS = """(el) => {
    const text = document.createRange();
    text.selectNodeContents(el);
    return new Set([...text.getClientRects()].map((r) => Math.round(r.top))).size;
}"""

# The boxes of the three rows at the top of the canvas, and of the rail of
# tools beside the last one, as the page lays them out now.
_ROWS_JS = """() => {
    const box = (selector) => {
        const el = document.querySelector(selector);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {left: r.left, right: r.right, top: r.top, bottom: r.bottom};
    };
    return {
        message: box('[data-testid="curios-message"]'),
        dock: box('[role="toolbar"][aria-label="Canvas agents"]'),
        title: box('[data-curio-canvas-title] h1'),
        tools: box('#tools-palette-dock'),
        window: {left: 0, right: window.innerWidth, top: 0, bottom: window.innerHeight},
    };
}"""


class _Asked:
    """What *page* asks the backend with its sign-in from now on: the dataflow
    each request names, by its path, and what a process refused as another's."""

    def __init__(self, page):
        self.named, self.refused = [], []
        page.on("request", self._sent)
        page.on("response", lambda answer: self.refused.append(answer.url) if answer.status == 421 else None)

    def _sent(self, request) -> None:
        if "authorization" in request.headers:
            self.named.append((urlsplit(request.url).path, request.headers.get("x-curio-dataflow")))

    def names(self, *paths: str) -> set:
        return {name for path, name in self.named if path in paths}


def _token(page) -> str:
    """The sign-in the page's browser holds."""
    return next(c["value"] for c in page.context.cookies() if c["name"] == "session_token")


def _message(page):
    return page.get_by_test_id("curios-message")


def _says(page, words: str, button: str) -> None:
    """The canvas shows Curio's message, *words* and one button, and none of
    what someone else's dataflow says."""
    expect(_message(page)).to_contain_text(words, timeout=45000)
    expect(_message(page).get_by_role("button")).to_have_text([button])
    expect(page.get_by_test_id("shared-view-banner")).to_have_count(0)


def _opened_copy(page, of: str) -> str:
    """Wait until the page opens another dataflow than *of*, its copy: the copy's id."""
    page.wait_for_url(re.compile(rf".*/dataflow/(?!{re.escape(of)}$)[0-9a-f-]{{36}}$"), timeout=60000)
    return page.url.rsplit("/", 1)[1]


def _curios_bars(backend: str) -> str:
    """A dataflow of Curio's whose node computes the bars its chart draws,
    with one name in its row and on its canvas, as a shipped one has."""
    guest = api_json(f"{backend}/api/auth/signin/guest", "", method="POST", payload={})
    spec = _spec_of_bars()
    spec["dataflow"]["name"] = BARS
    return api_json(
        f"{backend}/api/testing/stub-project", "", method="POST",
        payload={"username": guest["user"]["username"], "name": BARS, "spec": spec},
    )["id"]


def _changes_and_runs_it(page) -> None:
    """Change the code of the bars' node, and run the dataflow: the chart draws the change's bars."""
    node_locator(page, BARS_ID).wait_for(state="visible", timeout=45000)
    set_node_code(page, BARS_ID, BENS_CODE)
    run_all_and_wait(page, timeout_ms=180000)
    _wait_for_bars(page, BENS, "After the change ran on Curio's dataflow")


def _has_the_change_and_its_result(page, app_frontend, copy: str) -> None:
    """The dataflow *copy* is the account's own, and it opens with the change
    and the change's bars, which its next Run All uses as they are."""
    require_owner_view(page)
    expect(_message(page)).to_have_count(0)
    # A page of its own, so the chart it reads is the one the copy drew.
    _reopen(page, app_frontend, copy)
    _wait_for_bars(page, BENS, "The account's copy, opened")
    assert read_node_code(page, BARS_ID) == BENS_CODE
    require_owner_view(page)
    runs = SandboxRuns(page, _token(page), copy)
    run_all_and_wait(page, timeout_ms=180000)
    _wait_for_bars(page, BENS, "After the copy's Run All")
    assert runs.stop() == [], "the copy computed a result that was copied with it"


@pytest.mark.examples
def test_the_gallery_lists_curios_dataflows_beside_the_accounts_own(
    app_frontend: "FrontendPage", frontend_server: str, current_server: str, page,
):
    signup_e2e_user(page, frontend_server, name="Ana Costa", username=f"by_user_{uuid.uuid4().hex[:10]}")
    wait_for_projects_page(page, timeout=30000)
    rail = page.get_by_role("complementary", name="Filter dataflows")
    cards = page.locator("[data-curio-projects-scroll] [data-project-id]")

    def entry(label: str, count: int):
        return rail.get_by_role("button", name=re.compile(rf"^{re.escape(label)}\s*{count}$"))

    shipped = {row["id"] for row in api_json(f"{current_server}/api/projects", _token(page))}
    assert shipped, "the stack lists no shipped dataflow; start it with the examples (--with-examples)"

    # A new account lands on every dataflow, and all of them are Curio's.
    expect(page.get_by_text(
        "Your dataflows and Curio's. Open one to see its results, or start a new one.")).to_be_visible(timeout=30000)
    expect(cards).to_have_count(len(shipped), timeout=30000)
    expect(entry("Curio", len(shipped))).to_be_visible()

    # It has none of its own yet, and is shown the way to Curio's.
    entry("Ana Costa (you)", 0).click()
    expect(cards).to_have_count(0)
    expect(page.get_by_role("heading", name="You have no dataflows of your own yet")).to_be_visible()
    page.get_by_role("button", name="See Curio's dataflows").click()
    expect(cards).to_have_count(len(shipped))
    expect(entry("Curio", len(shipped))).to_have_attribute("aria-pressed", "true")

    # A card of Curio's says so, and offers what an account does with it.
    card = project_card(page, SHIPPED).first
    expect(card.get_by_text("By Curio", exact=True)).to_be_visible()
    card.click(button="right")
    menu = page.get_by_role("menu", name="Dataflow actions")
    expect(menu.get_by_role("menuitem")).to_have_text(["Open dataflow", COPY])
    # Its details offer the same, the copy's label whole on one line.
    assert page.get_by_role("button", name=COPY, exact=True).evaluate(_LINES_JS) == 1
    curios = card.get_attribute("data-project-id")
    menu.get_by_role("menuitem", name=COPY).click()

    # The copy opens, as the account's own, and the gallery lists it so.
    copy = _opened_copy(page, curios)
    require_owner_view(page)
    expect(_message(page)).to_have_count(0)
    page.goto(f"{frontend_server}/projects")
    wait_for_projects_page(page, timeout=30000)
    entry("Ana Costa (you)", 1).click()
    expect(cards).to_have_count(1, timeout=30000)
    expect(cards.first).to_have_attribute("data-project-id", copy)
    expect(cards.first.get_by_text("By Curio", exact=True)).to_have_count(0)


@pytest.mark.examples
def test_an_account_joins_no_room_of_curios_and_its_copys_own(
    app_frontend: "FrontendPage", frontend_server: str, page,
):
    sockets: list[str] = []
    page.on("websocket", lambda socket: sockets.append(socket.url))
    asked = _Asked(page)
    signup_e2e_user(page, frontend_server, name="Ana Costa", username=f"no_room_{uuid.uuid4().hex[:10]}")
    wait_for_projects_page(page, timeout=30000)

    card = project_card(page, SHIPPED).first
    card.wait_for(state="visible", timeout=30000)
    curios = card.get_attribute("data-project-id")
    card.dblclick()
    page.wait_for_url(f"**/dataflow/{curios}", timeout=15000)
    _says(page, FOR_AN_ACCOUNT, COPY)
    expect(page.locator(DOCK)).to_have_count(0)
    [own] = asked.names(f"/api/projects/{curios}", f"/api/projects/{curios}/shared")
    assert own not in (curios, None), f"the page's load of {curios} named {own}, so one process answers everyone's"

    _message(page).get_by_role("button", name=COPY).click()
    copy = _opened_copy(page, curios)
    expect(page.locator("[data-curio-canvas-title] h1")).to_have_text(f"{SHIPPED} (copy)", timeout=45000)
    expect(_message(page)).to_have_count(0)
    # The copy's room is the account's to join, so a socket by then is the copy's alone.
    page.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)
    assert [url for url in sockets if curios in url] == [], "the account's page opened a socket for a room of Curio's"
    assert [url for url in sockets if copy in url], f"no socket names the copy {copy}: {sockets}"
    assert asked.names(f"/api/projects/{copy}") == {copy}
    assert asked.refused == []


def test_an_account_finds_its_change_and_its_result_in_the_copy_it_makes(
    app_frontend: "FrontendPage", current_server: str, page,
):
    base, backend = app_frontend.base_url, current_server
    curios = _curios_bars(backend)
    page.add_init_script(KEEP_VEGA_VIEWS_INIT)
    page.emulate_media(reduced_motion="reduce")
    token = stub_db_login(page, frontend_url=base, backend_url=backend, username="curios_bars_ana", name="Ana Costa")["token"]
    asked = _Asked(page)
    page.goto(f"{base}/dataflow/{curios}")
    _says(page, FOR_AN_ACCOUNT, COPY)

    _changes_and_runs_it(page)
    [own] = asked.names("/processPythonCode")
    assert own not in (curios, None) and asked.refused == [], (own, asked.refused)
    save_workflow_test_screenshot(page, FRAMES, test_name="an-account", sweep_toasts=True)
    _message(page).get_by_role("button", name=COPY).click()

    _has_the_change_and_its_result(page, app_frontend, _opened_copy(page, curios))
    # Curio's own is as it was.
    spec = api_json(f"{backend}/api/projects/{curios}/shared", token)["spec"]
    assert [n["content"] for n in spec["dataflow"]["nodes"] if n["id"] == BARS_ID] == [BARS_CODE]


def test_a_hosted_guests_change_and_its_result_are_in_the_account_it_creates(
    app_frontend: "FrontendPage", current_server: str, page,
):
    base, backend = app_frontend.base_url, current_server
    curios = _curios_bars(backend)
    page.add_init_script(KEEP_VEGA_VIEWS_INIT)
    page.emulate_media(reduced_motion="reduce")
    # A browser with no account is signed in to the shared guest account.
    page.goto(f"{base}/dataflow/{curios}")
    _says(page, FOR_A_GUEST, CREATE)
    page.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)

    _changes_and_runs_it(page)
    wait_for_changes_kept(page)
    expect(page.locator("[data-curio-save-state]")).to_have_text("Kept for this visit")
    guests = _token(page)
    named = named_dataflow(backend, guests, curios)

    # With an agent on the canvas the dock shows, a row below the message, and
    # the title is a row below the dock.
    agents = f"{backend}/api/agents/projects/{curios}"
    api_json(f"{agents}/install", guests, method="POST", payload={"coord": AGENT}, dataflow=named)
    api_json(f"{agents}/attachments", guests, method="POST",
             payload={"coord": AGENT, "target": {"kind": "canvas"}}, dataflow=named)
    page.reload()
    _says(page, FOR_A_GUEST, CREATE)
    expect(page.locator(DOCK)).to_be_visible(timeout=30000)
    rows = page.evaluate(_ROWS_JS)
    assert rows["message"]["bottom"] <= rows["dock"]["top"] and rows["dock"]["bottom"] <= rows["title"]["top"], (
        f"the message, the dock and the title run into each other: {rows}"
    )
    assert rows["tools"]["right"] <= rows["title"]["left"], f"the rail of tools covers the title: {rows}"
    assert rows["message"]["left"] >= 0 and rows["message"]["right"] <= rows["window"]["right"], rows
    _wait_for_bars(page, BENS, "The guest's copy, loaded again")
    save_workflow_test_screenshot(page, FRAMES, test_name="a-guest-with-an-agent", sweep_toasts=True)

    # The guest creates an account, and the copy comes along.
    _message(page).get_by_role("button", name=CREATE).click()
    page.wait_for_url("**/auth/signup", timeout=30000)
    expect(page.get_by_test_id("guest-copy-note")).to_have_text(
        f"Curio then copies {BARS} to your account, with your changes and their results.")
    page.get_by_label("Name", exact=True).fill("Ana Costa")
    page.get_by_label("Username").fill(f"was_a_guest_{uuid.uuid4().hex[:10]}")
    page.get_by_label("Password", exact=True).fill(DEFAULT_TEST_PASSWORD)
    page.get_by_label("Confirm Password").fill(DEFAULT_TEST_PASSWORD)
    page.get_by_role("button", name=CREATE).click()

    copy = _opened_copy(page, curios)
    assert _token(page) != guests
    _has_the_change_and_its_result(page, app_frontend, copy)
    # The guest's sign-in is over.
    with pytest.raises(HTTPError) as refused:
        api_json(f"{backend}/api/auth/me", guests)
    assert refused.value.code == 401

"""Playwright E2E: each page loads its own part of the app, and no page is shown empty.

``src/index.tsx`` is the main script, which every page loads. Each page's own
part is files of its own beside it (``src/pages/pageParts.tsx``), named after
their content, so a deploy gives a part that changed another name and takes the
old file away.

* The sign-in page loads the main script and nothing else. The canvas and its
  kinds of node came to it too while the app was one script of 6.7 MB.
* A tab left open across a deploy can ask for a part that is gone. The browser
  opens the address whole, once. If that did not help, the page says so, rather
  than open it again and again. The same holds for a window's part, such as a
  dataset's details, whose page loads each time.
* From the gallery to a dataflow and back, and from the sign-in form to the
  gallery, some page is always on the screen, however long the next one's part
  takes.

The same rules without a browser: ``src/tests/pages/pageParts.test.tsx`` and
``src/tests/standalone/pageMoves.test.tsx``.
"""
from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .utils import node_locator, stub_db_login, wait_for_projects_page

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

#: What the sign-in page's scripts may come to, before compression: 6.7 MB
#: while every page loaded the whole app, 0.7 with its parts.
SIGN_IN_LIMIT_BYTES = 1_500_000

#: The settings page's own part, a page nothing loads ahead of its turn.
SETTINGS_PART = re.compile(r"/settings\.[0-9a-f]{20}\.js$")

#: The part of a dataset's details, a window that a dataset's own link opens.
DETAILS_PART = re.compile(r"/dataset-details\.[0-9a-f]{20}\.js$")
DATASET = "data.utk.acs-neighborhood-profile"

#: How long every answer takes on the slow line. A page that waited for its
#: part with nothing on it would be empty for at least this long. Drawing the
#: next page takes far less, a loaded runner's included.
SLOW_MS = 1000

NODE = "kept-node"
PASSWORD = "Str0ng_Pa55!"

#: Times, frame by frame, how long the page has nothing on it: no text, no
#: picture, and not the spinner a page loads under. Notes that spinner besides,
#: while no list of dataflows is there.
WATCH_THE_PAGE_JS = """() => {
    const seen = { frames: 0, longestEmptyMs: 0, spinner: false };
    window.__curioTestPage = seen;
    let emptySince = null;
    const look = (now) => {
        const root = document.getElementById('root');
        const spinner = root && root.querySelector('.spinner-border');
        const something = spinner || (root && (root.innerText.trim() || root.querySelector('img, svg, canvas')));
        if (something) emptySince = null;
        else emptySince = emptySince ?? now;
        seen.frames += 1;
        seen.longestEmptyMs = Math.max(seen.longestEmptyMs, emptySince === null ? 0 : now - emptySince);
        if (spinner && !document.querySelector('[data-curio-projects-scroll]')) seen.spinner = true;
        requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
}"""


def _spec() -> dict:
    return {
        "dataflow": {
            "name": "Page parts",
            "task": "",
            "timestamp": 1789193389280,
            "provenance_id": "Page parts",
            "nodes": [{
                "id": NODE,
                "type": "curio.builtin/python-computation",
                "x": 0,
                "y": 0,
                "content": "return 40 + 2",
                "in": "DEFAULT",
                "out": "DEFAULT",
                "goal": "",
                "metadata": {"keywords": []},
            }],
            "edges": [],
        }
    }


def _sign_in(page, app_frontend, current_server) -> dict:
    return stub_db_login(
        page, app_frontend.base_url, current_server,
        username=f"parts_{uuid.uuid4().hex[:8]}", name="Page Parts", password=PASSWORD,
        project_name="Page parts", project_spec=_spec(),
    )


def _on_a_slow_line(page) -> None:
    """Every answer takes SLOW_MS from now on, and the browser keeps no file."""
    line = page.context.new_cdp_session(page)
    line.send("Network.enable")
    line.send("Network.setCacheDisabled", {"cacheDisabled": True})
    line.send("Network.emulateNetworkConditions", {
        "offline": False, "latency": SLOW_MS, "downloadThroughput": -1, "uploadThroughput": -1,
    })


def _whole_loads(page) -> list[str]:
    """Each address the tab loads whole from now on."""
    opened: list[str] = []

    def note(request):
        if request.is_navigation_request() and request.frame == page.main_frame:
            opened.append(request.url)

    page.on("request", note)
    return opened


def _says_it_did_not_load(page) -> None:
    alert = page.get_by_role("alert").filter(has_text="This page did not load.")
    expect(alert).to_be_visible(timeout=45000)
    # Long enough for a page that opened itself again and again to show.
    page.wait_for_timeout(2000)


def _never_empty(page, when: str) -> dict:
    seen = page.evaluate("() => window.__curioTestPage")
    assert seen["frames"] > 0, "the page drew no frame while it was watched"
    assert seen["longestEmptyMs"] < SLOW_MS / 2, f"{when}, the page was empty for {seen['longestEmptyMs']:.0f} ms"
    return seen


def test_the_sign_in_page_loads_the_main_script_alone(app_frontend: "FrontendPage", page):
    answers = []
    page.on("response", lambda answer: answers.append(answer) if answer.request.resource_type == "script" else None)
    page.goto(f"{app_frontend.base_url}/auth/signin")
    page.get_by_role("button", name="Sign in", exact=True).wait_for(timeout=45000)
    page.wait_for_load_state("networkidle")

    sizes = {answer.url.rsplit("/", 1)[1]: len(answer.body()) for answer in answers if answer.ok}
    assert sizes, "the page loaded no script at all, so this measured nothing"
    total = sum(sizes.values())
    assert total < SIGN_IN_LIMIT_BYTES, f"the sign-in page loads {total / 1e6:.1f} MB of scripts: {sizes}"


@pytest.mark.parametrize("comes_back", [True, False], ids=["until-the-page-opens-whole", "for-good"])
def test_a_part_that_is_gone_opens_the_address_whole_once(
    app_frontend: "FrontendPage", current_server: str, page, comes_back: bool,
):
    _sign_in(page, app_frontend, current_server)
    page.goto(f"{app_frontend.base_url}/projects")
    wait_for_projects_page(page, timeout=45000)
    asked: list[str] = []
    opened = _whole_loads(page)

    def answer(route):
        asked.append(route.request.url)
        # The file a deploy took away: the page that comes asks for the new one.
        if comes_back and opened:
            route.continue_()
        else:
            route.fulfill(status=404, body="")

    page.route(SETTINGS_PART, answer)
    page.get_by_role("link", name="API Settings", exact=True).click()

    if comes_back:
        page.get_by_role("heading", name="API Settings", exact=True).wait_for(timeout=30000)
    else:
        _says_it_did_not_load(page)
    assert asked, "the settings page asked for no part of its own"
    assert len(opened) == 1, f"the address was opened whole {len(opened)} times: {opened}"
    assert "/settings" in page.url


def test_a_window_whose_part_is_gone_opens_its_page_whole_once(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _sign_in(page, app_frontend, current_server)
    page.route(DETAILS_PART, lambda route: route.fulfill(status=404, body=""))
    opened = _whole_loads(page)
    page.goto(f"{app_frontend.base_url}/catalog/data/{DATASET}")

    _says_it_did_not_load(page)
    assert len(opened) == 2, f"after the link itself, the page was opened whole {len(opened) - 1} times"


def test_the_gallery_a_dataflow_and_back_never_show_an_empty_page(
    app_frontend: "FrontendPage", current_server: str, page,
):
    project = _sign_in(page, app_frontend, current_server)["project"]["id"]
    _on_a_slow_line(page)
    page.goto(f"{app_frontend.base_url}/projects")
    card = page.locator(f'[data-project-id="{project}"]')
    card.wait_for(timeout=45000)
    page.evaluate(WATCH_THE_PAGE_JS)

    card.dblclick()
    node_locator(page, NODE).wait_for(state="visible", timeout=45000)
    _never_empty(page, "Opening a dataflow from the gallery")

    page.go_back()
    card.wait_for(timeout=45000)
    _never_empty(page, "Going back to the gallery")


def test_signing_in_goes_from_the_form_to_the_gallery(app_frontend: "FrontendPage", current_server: str, page):
    session = _sign_in(page, app_frontend, current_server)
    page.context.clear_cookies()
    _on_a_slow_line(page)
    page.goto(f"{app_frontend.base_url}/auth/signin")
    page.locator("#signin-identifier").fill(session["user"]["username"])
    page.locator("#signin-password").fill(PASSWORD)
    page.evaluate(WATCH_THE_PAGE_JS)
    page.get_by_role("button", name="Sign in", exact=True).click()

    page.locator(f'[data-project-id="{session["project"]["id"]}"]').wait_for(timeout=45000)
    seen = _never_empty(page, "Signing in")
    assert not seen["spinner"], "a spinner showed between the form and the gallery"

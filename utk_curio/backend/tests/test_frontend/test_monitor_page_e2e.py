"""Playwright E2E: the monitor page renders its two tabs, polls, pauses and logs a
browser error, its Usage tab counts a node's run, and its LLM performance section
counts an agent's turn on Curio's own model.

The first test exercises the whole chain end to end -- the React page, the real
backend, the sandbox proxy, real SQL and the public error ingest -- without
running a node or loading a dataflow, so it stays cheap. It opens /monitor on
its Status tab, then the Usage tab by a click (/monitor/usage), and Status again.
On the Status tab it reads the status row: no check runs under ``--testing``, so
the test sets what the checks found as they keep it
(``/api/testing/monitor-status``), then reads each chip's words, its times in
the browser's time zone, the caption's count and a hover card. Then it gives
this Curio an endpoint file of two models of its own
(``/api/testing/llm-deployment``) and reads the AI row under the status row:
the models in the file's order, the first Curio's default, each waiting for
its first check, then what the checks found, set the same way, and a hover
card.

The browser-error step is the only coverage that path gets anywhere: the
window handler, the public POST, the ring buffer and the render are four
separate pieces and nothing else joins them up.

The second makes the scripted provider this Curio's own endpoint
(``/api/testing/llm-deployment``), which the monitor counts and a key a user
set for their own is not, under a model name of the test's own
(:data:`SCRIPTED_MODEL`), so no other test's requests count on it; runs one
scripted agent turn on it (``utils/scripted_llm.py``); and reads its requests
and their times back from the route and from the page, opened on the Usage tab
by its URL, then its line in the Status tab's AI row, with its tokens, requests
and failed requests over the 7 days the route counts.

The third runs two Python nodes through the backend as Play does
(``/processPythonCode``), one that fails, and reads them in the Usage tab's
``node.python`` measure, on the route and on the page.

The monitor's measures are histories every backend process writes into one
file each, kept across restarts, so a test has every process write what it
holds (``/api/testing/monitor-flush``) before each read, and reads what it
added.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from .utils import (
    api_json,
    captured_agent_calls,
    hover_until_tooltip_says,
    move_pointer_away,
    no_tooltip,
    script_agent_replies,
    stub_db_user,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

# An IPv4 in the rendered aggregate panels would mean a sign-in source leaked.
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# An address, not any "@": the hardware panel names the CPU, and an Intel
# model reads "Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz".
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

#: The months as the status row writes a day other than today.
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
#: A moment's year, month, day, hours and minutes in the browser's time zone,
#: and the browser's now's.
LOCAL_PARTS = """(stamp) => {
    const parts = (moment) => [moment.getFullYear(), moment.getMonth(), moment.getDate(),
                               moment.getHours(), moment.getMinutes()];
    return {at: parts(new Date(stamp)), now: parts(new Date())};
}"""
#: Whether the status row comes before the deployment.
STATUS_FIRST = """() => {
    const status = document.querySelector('[data-testid="monitor-status"]');
    const deployment = document.querySelector('[data-testid="monitor-deployment"]');
    return Boolean(status && deployment
                   && status.compareDocumentPosition(deployment) & Node.DOCUMENT_POSITION_FOLLOWING);
}"""
#: Whether the AI row comes after the status row and before the deployment.
AI_BETWEEN = """() => {
    const [status, ai, deployment] = ["monitor-status", "monitor-ai", "monitor-deployment"].map(
        (id) => document.querySelector(`[data-testid="${id}"]`));
    const before = (first, second) => Boolean(first && second
        && first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);
    return before(status, ai) && before(ai, deployment);
}"""
#: A chip's words before the first check, the status row's and the AI row's.
WAITING = "Waiting for the first check"
#: What the AI row's figures cover, after its caption's count.
AI_FIGURES = "Tokens, requests and failed over the last 7 days."
#: The key of the AI row's endpoint file, which no request is sent with.
AI_ROW_KEY = "not-a-key"
#: Counts as the monitor's tables write them, in the browser's own Intl with
#: formatCount's options (diagnosticsBundle.ts): 950, 1.2K, 3.4M.
SHORT_COUNTS = """(counts) => counts.map((count) =>
    new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(count))"""


def _stamp(moment: datetime) -> str:
    """*moment* as the status row's file keeps it."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _shown(page, stamp: str) -> str:
    """*stamp* as the status row shows it, in the browser's time zone: "14:05"
    on the browser's today, "Dec 3, 09:12" on another day, with its year in
    another year."""
    local = page.evaluate(LOCAL_PARTS, stamp)
    year, month, day, hours, minutes = local["at"]
    clock = f"{hours:02d}:{minutes:02d}"
    if local["at"][:3] == local["now"][:3]:
        return clock
    in_year = "" if year == local["now"][0] else f", {year}"
    return f"{MONTHS[month]} {day}{in_year}, {clock}"


def _status_chip(page, item_id: str):
    """The chip of the status row's item *item_id*: its row's second part."""
    return page.locator(f'[data-status-item="{item_id}"] > span').nth(1)


def _status_row_says_what_the_checks_found(page, status_route: str) -> None:
    """Before the first check every item waits; once the checks found an
    item offline since an earlier day, one with a query issue that worked a
    minute ago and one online, each chip says so in words, the caption counts
    what is online of what is set up, and a hover card gives the details."""
    status = page.get_by_test_id("monitor-status")
    status.wait_for(timeout=30000)
    assert page.evaluate(STATUS_FIRST), "the status row is not above the deployment"
    caption = page.get_by_test_id("monitor-status-caption")
    expect(caption).to_have_text("First check running")
    expect(status.get_by_role("heading", name="Curio's services")).to_be_visible()
    expect(status.get_by_role("heading", name="Discovery sources")).to_be_visible()
    expect(_status_chip(page, "overpass")).to_have_text("Waiting for the first check")
    source = status.get_by_test_id("monitor-status-discovery").locator("[data-status-item]").first
    source_id = source.get_attribute("data-status-item")
    assert source_id, "the Discovery sources card lists no item"

    now = datetime.now(timezone.utc)
    checked = _stamp(now - timedelta(minutes=1))
    worked = _stamp(now - timedelta(days=3))
    began = _stamp(now - timedelta(days=5))
    api_json(status_route, "", method="POST", payload={
        "lastRound": checked,
        "items": {
            "overpass": {"state": "offline", "reason": "timed_out", "lastOnline": worked,
                         "lastChecked": checked, "since": began},
            "nominatim": {"state": "query_issue", "reason": "no_results", "lastOnline": checked,
                          "lastChecked": checked, "since": began},
            source_id: {"state": "online", "lastOnline": checked, "lastChecked": checked, "since": began},
        },
    })
    # The page asks again within its next poll.
    expect(_status_chip(page, "overpass")).to_have_text(
        f"Offline, last online {_shown(page, worked)}", timeout=30000
    )
    expect(_status_chip(page, "nominatim")).to_have_text(f"Query issue, last worked {_shown(page, checked)}")
    expect(_status_chip(page, source_id)).to_have_text("Online")
    rows = status.get_by_test_id("monitor-status-item")
    set_up = rows.count() - rows.filter(has_text="Not set up").count()
    expect(caption).to_have_text(f"1 of {set_up} online. Checked every hour; last check {_shown(page, checked)}.")
    hover_until_tooltip_says(page, '[data-status-item="overpass"]', "Overpass's status card", [
        "OpenStreetMap Overpass",
        "Offline: timed out",
        f"Last online {_shown(page, worked)} (3 d ago)",
        f"Last checked {_shown(page, checked)}",
        "Used for OSM loads in Autark maps and JavaScript nodes",
    ])
    # Escape hides the card and the pointer leaves its item, so no card covers
    # what the steps after this one press, Pause among them.
    page.keyboard.press("Escape")
    move_pointer_away(page, '[data-status-item="overpass"]')
    no_tooltip(page, "Overpass's status card, once the pointer left it", timeout=5000)


def _endpoint_file(first: str, second: str) -> str:
    """An endpoint file of one endpoint offering *first* and *second*, at an
    address no request reaches: nothing is asked of it under ``--testing``."""
    return ("[AI row test]\nbase_url=https://gateway.invalid/v1\n"
            f"api_key={AI_ROW_KEY}\nmodels={first},{second}\n")


def _model_chip(page, model_id: str):
    """The chip of the AI row's model *model_id*."""
    return page.locator(f'[data-model-status="{model_id}"]')


def _ai_row_says_what_the_checks_found(page, current_server: str, status_route: str) -> None:
    """With an endpoint file of two models, the AI row lists both under the
    status row, in the file's order, the first marked as Curio's default,
    each waiting for its first check, with no tokens, requests or failures
    over the last 7 days; once the checks found one online and one offline
    with an HTTP status, each chip says so in words, the caption counts the
    models online, and a hover card gives the details. The row names neither
    the address nor the key."""
    suffix = uuid.uuid4().hex[:8]
    first, second = f"ai-row-first-{suffix}", f"ai-row-second-{suffix}"
    first_id, second_id = f"llm:{first}", f"llm:{second}"
    api_json(f"{current_server}/api/testing/llm-deployment", "", method="POST",
             payload={"file": _endpoint_file(first, second)})
    ai = page.get_by_test_id("monitor-ai")
    # The page lists the new models within its next poll.
    ai.wait_for(timeout=30000)
    assert page.evaluate(AI_BETWEEN), "the AI row is not between the status row and the deployment"
    expect(ai.get_by_role("heading", name="AI", exact=True)).to_be_visible()
    expect(ai.locator("thead th")).to_have_text(
        ["Model", "Status", "Input tokens", "Output tokens", "Requests", "Failed"])
    lines = ai.get_by_test_id("monitor-ai-model")
    expect(lines).to_have_count(2)
    assert [lines.nth(at).get_attribute("data-model-id") for at in range(2)] == [first_id, second_id]
    # The first cell is the model's name, then the default's mark.
    expect(lines.nth(0).locator("td")).to_have_text([f"{first}Curio default", WAITING, "0", "0", "0", "0"])
    expect(lines.nth(1).locator("td")).to_have_text([second, WAITING, "0", "0", "0", "0"])
    caption = page.get_by_test_id("monitor-ai-caption")
    expect(caption).to_have_text(f"First check running. {AI_FIGURES}")

    now = datetime.now(timezone.utc)
    checked = _stamp(now - timedelta(minutes=1))
    worked = _stamp(now - timedelta(days=2))
    began = _stamp(now - timedelta(days=5))
    api_json(status_route, "", method="POST", payload={
        "lastRound": checked,
        "items": {
            first_id: {"state": "online", "lastOnline": checked, "lastChecked": checked, "since": began},
            second_id: {"state": "offline", "reason": "http_status", "httpStatus": 502, "lastOnline": worked,
                        "lastChecked": checked, "since": began},
        },
    })
    # The page asks again within its next poll.
    expect(_model_chip(page, first_id)).to_have_text("Online", timeout=30000)
    expect(_model_chip(page, second_id)).to_have_text(f"Offline, last online {_shown(page, worked)}")
    expect(caption).to_have_text(
        f"1 of 2 online. Checked every hour; last check {_shown(page, checked)}. {AI_FIGURES}")
    # The card shows anywhere on the model's line, as a status item's shows
    # anywhere on its row: on its name, its chip and a count alike. It is the
    # line's only hover: no cell asks for one of its own.
    second_line = f'[data-testid="monitor-ai-model"][data-model-id="{second_id}"]'
    for cell, part in ((1, "name"), (2, "chip"), (5, "requests")):
        hover_until_tooltip_says(page, f"{second_line} > td:nth-child({cell})",
                                 f"the second model's status card, on its {part}", [
                                     second,
                                     "Offline: HTTP 502",
                                     f"Last online {_shown(page, worked)} (2 d ago)",
                                     f"Last checked {_shown(page, checked)}",
                                     "Used for agent runs of accounts that pick it in API Settings",
                                 ], absent=("Curio's default",))
    expect(ai.locator("[data-tooltip]")).to_have_count(0)
    expect(ai.locator("[data-tooltip-content]")).to_have_count(2)
    expect(ai.locator("tr[data-tooltip-content]")).to_have_count(2)
    page.keyboard.press("Escape")
    move_pointer_away(page, second_line)
    no_tooltip(page, "the second model's status card, once the pointer left its line", timeout=5000)
    text = ai.inner_text()
    assert "gateway" not in text and AI_ROW_KEY not in text, text
    assert EMAIL.search(text) is None and IPV4.search(text) is None, text


def test_monitor_page_shows_stats_errors_and_polls(app_frontend: FrontendPage, page, current_server: str):
    base = app_frontend.base_url
    # The status row as a start before its first check has it.
    status_route = f"{current_server}/api/testing/monitor-status"
    api_json(status_route, "", method="POST", payload={"items": {}})

    # 120s, matching test_feature_tour_video and test_walkthrough_videos. The
    # harness serves the frontend through webpack-dev-server, which opens its
    # port before it has finished the first compile, so the default 30s races
    # that build on a cold cache.
    page.goto(f"{base}/monitor", timeout=120000)
    page.wait_for_load_state("domcontentloaded")

    # 1. Every section of the Status tab renders, the tab /monitor opens on.
    for heading in ("Status", "Deployment", "Hardware", "Execution", "Accounts and content", "Storage",
                    "Recent errors"):
        page.get_by_role("heading", name=heading, exact=True).wait_for(timeout=30000)
    expect(page.get_by_role("tab", name="Status", exact=True)).to_have_attribute("aria-selected", "true")

    # 2. The status row, first: no check runs under --testing, so the test
    #    sets what the checks found, and puts the row back as it found it.
    #    Then the AI row under it, of an endpoint file the test sets and
    #    takes back, so no later test of the stack finds its models.
    try:
        _status_row_says_what_the_checks_found(page, status_route)
    finally:
        api_json(status_route, "", method="POST", payload={"items": {}})
    try:
        _ai_row_says_what_the_checks_found(page, current_server, status_route)
    finally:
        api_json(f"{current_server}/api/testing/llm-deployment", "", method="DELETE")
        api_json(status_route, "", method="POST", payload={"items": {}})

    # 3. Real numbers arrived. The harness always has at least the shared guest
    #    account, so this is >= 1 without being a flaky exact figure.
    accounts = page.get_by_test_id("monitor-accounts")
    accounts.wait_for(timeout=15000)
    assert re.search(r"\d", accounts.inner_text())

    # 4. The hardware section is populated from the host, not left as dashes.
    hardware = page.get_by_test_id("monitor-hardware").inner_text()
    assert re.search(r"\d", hardware), hardware

    # 5. A real poll happens: the stamp moves on its own.
    updated = page.get_by_text(re.compile(r"^Last updated")).inner_text()
    page.wait_for_timeout(6500)
    assert page.get_by_text(re.compile(r"^Last updated")).inner_text() != updated

    # 6. Pausing stops it, and resuming starts it again.
    page.get_by_role("button", name="Pause").click()
    paused_at = page.get_by_text(re.compile(r"^Last updated")).inner_text()
    page.wait_for_timeout(6500)
    assert page.get_by_text(re.compile(r"^Last updated")).inner_text() == paused_at
    page.get_by_role("button", name="Resume").click()

    # 7. The diagnostics bundle is what a user actually hands over.
    page.get_by_role("button", name="Copy diagnostics").click()
    page.get_by_role("button", name="Copied").wait_for(timeout=10000)

    # 8. The aggregate panels name nobody. Scoped to those panels rather than
    #    the whole body: the error log is raw by design, so a body-wide
    #    assertion would now be wrong rather than strict.
    for panel in ("monitor-status", "monitor-deployment", "monitor-hardware", "monitor-execution",
                  "monitor-accounts", "monitor-storage"):
        text = page.get_by_test_id(panel).inner_text()
        assert EMAIL.search(text) is None, f"{panel} rendered an email-shaped string"
        assert IPV4.search(text) is None, f"{panel} rendered an IP-shaped string"

    # 9. The Usage tab, by a click: its path, its sections, the LLM performance
    #    among them, its numbers, and its panels name nobody either.
    page.get_by_role("tab", name="Usage", exact=True).click()
    page.wait_for_url(re.compile(r"/monitor/usage$"), timeout=30000)
    expect(page.get_by_role("tab", name="Usage", exact=True)).to_have_attribute("aria-selected", "true")
    for heading in ("Activity", "Sessions seen", "Average time", "By measure", "LLM performance"):
        page.get_by_role("heading", name=heading, exact=True).wait_for(timeout=30000)
    page.locator('[data-testid="monitor-usage-measures"] tr[data-measure="node.python"]').wait_for(timeout=30000)
    for panel in ("monitor-usage", "monitor-usage-measures", "monitor-llm-performance"):
        text = page.get_by_test_id(panel).inner_text()
        assert EMAIL.search(text) is None, f"{panel} rendered an email-shaped string"
        assert IPV4.search(text) is None, f"{panel} rendered an IP-shaped string"

    # Back to Status, by a click, where the errors are.
    page.get_by_role("tab", name="Status", exact=True).click()
    page.wait_for_url(re.compile(r"/monitor$"), timeout=30000)
    page.get_by_role("heading", name="Recent errors").wait_for(timeout=30000)

    # 10. A browser error travels: window handler -> public POST -> ring buffer
    #    -> render. The marker makes it unambiguous which entry is ours, on a
    #    stack whose log still holds an earlier run's too.
    #
    # LAST on purpose, and nothing may click after it. This harness serves the
    # frontend through webpack-dev-server, whose client shows a full-page
    # overlay iframe on any window error and swallows every pointer event
    # behind it. The overlay is a dev-server feature that does not exist in a
    # built bundle, so working around it here beats weakening the test: the
    # assertion below reads the DOM rather than clicking, so the overlay
    # cannot affect it.
    marker = f"curio-e2e-marker-{uuid.uuid4().hex[:6]}"
    page.evaluate(
        """(marker) => {
            window.dispatchEvent(new ErrorEvent('error', {
                message: marker,
                error: new Error(marker),
            }));
        }""",
        marker,
    )
    page.get_by_text(marker).wait_for(timeout=30000)


#: The agent the turn runs: one that attaches to the canvas, so the dataflow
#: needs no node.
RESEARCHER = "agent.curio.researcher@1"
#: The model the turn runs on, the same in every run of the test: the history
#: outlives a run, and past eight models the page's chart joins those with the
#: fewest requests into one line, so a new name each run would not always show.
SCRIPTED_MODEL = "scripted-monitor-performance"
#: The windows the route views the requests in.
WINDOWS = ("24h", "7d", "90d")
#: A duration as the page writes it (``formatMs``): "850 ms", "1.2 s".
SHOWN_DURATION = re.compile(r"\d+ ms|\d+\.\d s")


def _scripted_model(current_server: str, token: str, model: str):
    """The route's body and *model*'s stats in each window (None in a window
    with no request of it), once every backend process wrote what it holds of
    the history."""
    api_json(f"{current_server}/api/testing/monitor-flush", token, method="POST", payload={})
    body = api_json(f"{current_server}/api/monitor/llm", token)
    return body, {window: next((entry for entry in body["views"][window]["models"] if entry["model"] == model),
                               None)
                  for window in WINDOWS}


def _counts(stats: dict | None) -> tuple[int, int]:
    """A window's requests and failed requests, none in a window with no request."""
    return (stats["requests"], stats["failed"]) if stats else (0, 0)


def _tokens(stats: dict | None) -> tuple[int, int]:
    """A window's input and output tokens, none in a window with no request."""
    return (stats["inputTokens"], stats["outputTokens"]) if stats else (0, 0)


def test_a_turn_on_curios_own_model_shows_in_llm_performance(app_frontend: FrontendPage, page,
                                                             current_server: str):
    # 1. The scripted provider is this Curio's own endpoint while the test
    #    runs, under a model name of this test's own, so a user with no LLM
    #    configuration of their own runs on it, and the monitor counts its
    #    requests and no other test's. Put back whatever happens, so no later
    #    test of the stack finds the stand-in.
    suffix, model = uuid.uuid4().hex[:8], SCRIPTED_MODEL
    session = stub_db_user(current_server, username=f"monitor_llm_{suffix}",
                           name="Monitor Performance", project_name="Monitor performance")
    token = session["token"]
    dataflow = session["project"]["id"]
    api_json(f"{current_server}/api/testing/llm-deployment", token, method="POST",
             payload={"scripted": True, "model": model})
    try:
        # The history is kept across restarts, so what it held before the
        # turn is read first.
        _, before = _scripted_model(current_server, token, model)
        base = f"{current_server}/api/agents/projects/{dataflow}"
        if RESEARCHER not in {row["dirName"] for row in api_json(base, token)["agents"]}:
            api_json(f"{base}/install", token, method="POST", payload={"coord": RESEARCHER})
        attachment = api_json(f"{base}/attachments", token, method="POST",
                              payload={"coord": RESEARCHER, "target": {"kind": "canvas"}})
        script_agent_replies(current_server, "The monitor times this turn.", dataflow=dataflow)
        run = api_json(f"{base}/attachments/{attachment['attachmentId']}/run", token, method="POST",
                       payload={"message": "How long did this take?"}, timeout=60.0)
        assert "The monitor times this turn." in run["reply"], run["reply"]

        # 2. The route counts each of the turn's calls once, on Curio's own
        #    model, the conversation's title among them, each with its time,
        #    and none failed.
        calls = [call for call in captured_agent_calls(current_server, dataflow=dataflow)
                 if call["model"] == model]
        assert calls, captured_agent_calls(current_server, dataflow=dataflow)
        body, after = _scripted_model(current_server, token, model)
        for window in WINDOWS:
            assert after[window] is not None, (window, body["views"][window]["models"])
            (requests, failed), (requests_before, failed_before) = _counts(after[window]), _counts(before[window])
            assert (requests - requests_before, failed - failed_before) == (len(calls), 0), (window, before, after)
            assert after[window]["averageMs"] is not None and after[window]["p95Ms"] is not None, after[window]
            # The scripted provider reports each call's tokens, as a model's endpoint does.
            tokens, tokens_before = _tokens(after[window]), _tokens(before[window])
            assert tokens[0] > tokens_before[0] and tokens[1] > tokens_before[1], (window, before, after)
        assert model in {row["model"] for row in body["views"]["24h"]["rows"]}, body["views"]["24h"]["rows"]

        # 3. The page shows them on its Usage tab, opened by its URL: the
        #    model's row in the By model table, over the 7 days it shows
        #    first, and its line in the chart.
        week = after["7d"]
        page.goto(f"{app_frontend.base_url}/monitor/usage", timeout=120000)
        expect(page.get_by_role("tab", name="Usage", exact=True)).to_have_attribute("aria-selected", "true",
                                                                                    timeout=30000)
        page.get_by_role("heading", name="LLM performance").wait_for(timeout=30000)
        row = page.locator(f'[data-testid="monitor-llm-models"] tr[data-model="{model}"]')
        row.wait_for(timeout=30000)
        cells = row.locator("td")
        assert cells.nth(1).get_attribute("data-tooltip") == f"{week['requests']:,} requests", row.inner_text()
        average = cells.nth(3).inner_text().strip()
        assert SHOWN_DURATION.fullmatch(average), row.inner_text()
        assert cells.nth(3).get_attribute("data-tooltip") == f"{week['averageMs']:,} ms", row.inner_text()
        if week["averageMs"] < 1000:
            assert average == f"{week['averageMs']} ms", row.inner_text()
        section = page.get_by_test_id("monitor-llm-performance")
        section.locator('[role="img"] svg').first.wait_for(timeout=30000)
        section.locator("svg text", has_text=model).first.wait_for(timeout=30000)

        # 4. The Status tab's AI row, by a click: the model, this Curio's only
        #    one and so its default, with its tokens, requests and failed
        #    requests over the same 7 days, as the route counts them.
        page.get_by_role("tab", name="Status", exact=True).click()
        page.wait_for_url(re.compile(r"/monitor$"), timeout=30000)
        line = page.locator(f'[data-testid="monitor-ai-model"][data-model-id="llm:{model}"]')
        line.wait_for(timeout=30000)
        expect(line.locator("td").first).to_have_text(f"{model}Curio default")
        # Each count as the line shows it: the route's 7-day figure, written
        # as the monitor writes a count (formatCount: 950, 1.2K, 3.4M). The
        # line's card is its only hover, so no cell has a tooltip of its own.
        figures = [week["inputTokens"], week["outputTokens"], week["requests"], week["failed"]]
        cells = line.locator("td")
        for at, shown in enumerate(page.evaluate(SHORT_COUNTS, figures), start=2):
            expect(cells.nth(at)).to_have_text(shown)
        expect(line.locator("[data-tooltip]")).to_have_count(0)
    finally:
        api_json(f"{current_server}/api/testing/llm-deployment", token, method="DELETE")


def _python_runs(current_server: str, token: str) -> dict:
    """The Usage tab's Python node runs in each window, once every backend
    process wrote what it holds of the history."""
    api_json(f"{current_server}/api/testing/monitor-flush", token, method="POST", payload={})
    body = api_json(f"{current_server}/api/monitor/usage", token)
    return {window: next(each for each in body["views"][window]["measures"] if each["key"] == "node.python")
            for window in WINDOWS}


def test_a_node_run_shows_in_the_usage_tab(app_frontend: FrontendPage, page, current_server: str):
    # 1. Two Python nodes run through the backend as Play runs them, one of
    #    which fails, on a dataflow of the test's own. The history is kept
    #    across restarts, so what it held before is read first.
    suffix = uuid.uuid4().hex[:8]
    session = stub_db_user(current_server, username=f"monitor_usage_{suffix}",
                           name="Monitor Usage", project_name="Monitor usage")
    token = session["token"]
    dataflow = session["project"]["id"]
    before = _python_runs(current_server, token)
    paths = []
    # Bodies indented, as the canvas sends a node's code.
    for code in ("    return 21 * 2\n", "    raise ValueError('the monitor counts this run as failed')\n"):
        reply = api_json(
            f"{current_server}/processPythonCode", token, method="POST",
            payload={
                "code": code, "nodeType": "curio.builtin/python-computation", "dataflowId": dataflow,
                "input": {"path": "", "dataType": ""}, "saveOutputDataset": False,
            },
            timeout=120, dataflow=dataflow,
        )
        paths.append((reply.get("output") or {}).get("path"))
    assert bool(paths[0]) and not paths[1], paths

    # 2. The route counts both, the second as failed, each with its time, in
    #    every window.
    after = _python_runs(current_server, token)
    for window in WINDOWS:
        added = (after[window]["count"] - before[window]["count"], after[window]["failed"] - before[window]["failed"])
        assert added == (2, 1), (window, before[window], after[window])
        assert after[window]["averageMs"] is not None and after[window]["p95Ms"] is not None, after[window]

    # 3. The page shows them on its Usage tab, opened by its URL: the Python
    #    row of the By measure table, over the 7 days it shows first.
    page.goto(f"{app_frontend.base_url}/monitor/usage", timeout=120000)
    expect(page.get_by_role("tab", name="Usage", exact=True)).to_have_attribute("aria-selected", "true",
                                                                                timeout=30000)
    row = page.locator('[data-testid="monitor-usage-measures"] tr[data-measure="node.python"]')
    row.wait_for(timeout=30000)
    cells = row.locator("td")
    week = after["7d"]
    expect(cells.nth(1)).to_have_attribute("data-tooltip", f"{week['count']:,} runs", timeout=30000)
    expect(cells.nth(2)).to_have_attribute(
        "data-tooltip", f"{week['failed']:,} of {week['count']:,} runs failed", timeout=30000)
    assert SHOWN_DURATION.fullmatch(cells.nth(3).inner_text().strip()), row.inner_text()
    assert cells.nth(3).get_attribute("data-tooltip") == f"{week['averageMs']:,} ms", row.inner_text()

"""Whole-run (Run All) state, and holding a run open on purpose."""

import json
import re
import time
from urllib.error import HTTPError, URLError

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .db_stubs import _get_json, _post_json, api_json


# ---------------------------------------------------------------------------
# Whole-run (Run All) state
# ---------------------------------------------------------------------------

#: The Run All control is ONE button whose accessible name flips with the run
#: (``ToolsMenu.tsx``: ``aria-label={isRunActive ? "Cancel run" : "Run all nodes"}``).
#: A locator written for one of the two names stops matching the moment the run
#: changes state, so a click on it can wait out its whole budget for an element
#: that is right there - the CI signature is a timeout with no "locator resolved
#: to" line in the call log. Match either name and read the state from
#: ``data-run-active``, never from which locator happens to resolve.
RUN_ALL_BUTTON_NAME = re.compile(r"^(Run all nodes|Cancel run)$")

#: Where the button is: the canvas's rail, or the notebook view's page, which
#: has no rail.
RUN_ALL_ROOT_SELECTOR = "#tools-menu, #notebook-run-all"

#: The same element, for JS that has to reach it inside the page.
RUN_ALL_BUTTON_SELECTOR = (
    '#tools-menu button[aria-label="Run all nodes"], '
    '#tools-menu button[aria-label="Cancel run"], '
    '#notebook-run-all button[aria-label="Run all nodes"], '
    '#notebook-run-all button[aria-label="Cancel run"]'
)


def run_all_button(page):
    """The Run All / Cancel button, in whichever state it currently is."""
    return page.get_by_role("button", name=RUN_ALL_BUTTON_NAME)


# Record every transition of the run guard, so a test can prove a run STARTED
# without having to catch it mid-flight. A run whose nodes all report in the
# tick they were triggered is over before any locator can resolve - there is no
# minimum in-flight window (providers/flow/useRunAll.ts sets isRunActive true in runAllNodes
# and false in finishRunAll, which fires as soon as the last node of the last
# level reports). Mutation records survive that; a locator cannot.
#
# Counted off ``record.oldValue`` rather than the live attribute: several
# mutations can arrive in one callback, and reading the DOM then reports only
# the final state. The attribute is either absent or "true", so a record whose
# oldValue was "true" is an end and any other record is a start.
#
# Observed on the button's root (the rail's ``#tools-menu``, or the notebook
# view's ``#notebook-run-all``) with subtree, so a re-created button is still
# watched.
_WATCH_RUN_ALL_JS = """(rootSelector) => {
    const root = document.querySelector(rootSelector);
    if (!root) return false;
    if (window.__curioRunWatch) window.__curioRunWatch.observer.disconnect();
    const watch = { started: 0, ended: 0 };
    watch.observer = new MutationObserver((records) => {
        for (const record of records) {
            if (record.attributeName !== 'data-run-active') continue;
            if (record.oldValue === 'true') watch.ended += 1;
            else watch.started += 1;
        }
    });
    watch.observer.observe(root, {
        subtree: true,
        attributes: true,
        attributeFilter: ['data-run-active'],
        attributeOldValue: true,
    });
    window.__curioRunWatch = watch;
    return true;
}"""

_READ_RUN_WATCH_JS = """() => window.__curioRunWatch
    ? { started: window.__curioRunWatch.started,
        ended: window.__curioRunWatch.ended }
    : null"""


def watch_run_all(page) -> None:
    """Start recording run-guard transitions. Call BEFORE clicking Run All."""
    assert page.evaluate(_WATCH_RUN_ALL_JS, RUN_ALL_ROOT_SELECTOR), (
        "no Run all button (#tools-menu or #notebook-run-all) is on the page; there is nothing to watch a run on"
    )


def wait_for_run_all_to_end(page, *, timeout_ms: int = 180000,
                            start_timeout_ms: int = 15000) -> dict:
    """Wait for the run :func:`watch_run_all` is watching to start and end.

    Returns ``{"started": n, "ended": n}``. Both halves of #271 without catching
    the run mid-flight: ``started`` says the click was accepted, so the guard
    had been released, and the wait says the run ended on its own rather than
    wedging every later click.

    The two waits are separate so a refused click fails in *start_timeout_ms*
    rather than sitting out the whole run budget - a guard that was never
    released is not going to release itself three minutes later.
    """
    try:
        page.wait_for_function(
            "() => (window.__curioRunWatch?.started || 0) > 0",
            timeout=start_timeout_ms,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            "Run All was never accepted: the run guard never went active "
            f"within {start_timeout_ms} ms of the click. That is #271 - the "
            "click was refused or silently dropped."
        ) from None
    try:
        page.wait_for_function(
            f"() => {{ const b = document.querySelector({RUN_ALL_BUTTON_SELECTOR!r});"
            " return !!b && b.getAttribute('data-run-active') !== 'true'; }",
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the run did not end within {timeout_ms} ms (guard transitions: "
            f"{page.evaluate(_READ_RUN_WATCH_JS)}); a node is holding its level"
        ) from None
    return page.evaluate(_READ_RUN_WATCH_JS)


def run_all_and_wait(page, *, timeout_ms: int = 180000) -> dict:
    """Click Run All, prove the run started, and wait for it to end."""
    watch_run_all(page)
    run_all_button(page).click()
    return wait_for_run_all_to_end(page, timeout_ms=timeout_ms)


def wait_for_run_guard_released(page, *, timeout_ms: int) -> None:
    """Block until no run holds the run guard.

    Playing one node runs its stale ancestors too (``playNodesUpTo``), and it
    takes the same guard as Run All (``isRunActive``, mirrored on the Run All
    button as ``data-run-active``). The played node can report Done before that
    run ends: an Autark map that already drew from its input stays Done while
    the ancestors it waits on re-run. Waiting on the guard waits for the whole
    run the click started.
    """
    try:
        page.wait_for_function(
            f"() => {{ const b = document.querySelector({RUN_ALL_BUTTON_SELECTOR!r});"
            " return !b || b.getAttribute('data-run-active') !== 'true'; }",
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the run a node's Play started did not end within {timeout_ms} ms"
        ) from None


# ---------------------------------------------------------------------------
# Holding a run open on purpose
# ---------------------------------------------------------------------------

# A run executes its nodes in two places, and a hold holds both:
#
# - On the server, for a signed-in owner: the canvas saves and starts a run the
#   backend executes, out of the page's reach. ``/api/testing/run-hold`` makes
#   each node such a run is about to execute wait for the release
#   (``runs/jobs.py``). Stop does not end that wait, as it does not answer a
#   request the page holds.
# - In the page: every node execution leaves the browser as one POST, Python
#   and data-loading nodes through ``/processPythonCode`` (PythonInterpreter.ts)
#   and an Autark data section through ``/processJavaScriptCode``
#   (JavaScriptInterpreter.ts). That is a guest's whole run, and the part of a
#   server run that only a browser can do.
#
# A level cannot advance until its nodes report, so holding those holds the
# run - which is how a test that needs the button to say "Cancel run" gets a
# window it owns instead of one it races.
#
# The page's requests are wrapped in the page rather than through
# ``page.route``: the sync API runs a route handler on the dispatcher thread, so
# blocking in one blocks the very wait it was supposed to make winnable.
_HOLD_NODE_EXEC_JS = r"""() => {
    if (window.__curioHeldExec) return true;
    const real = window.fetch.bind(window);
    const state = { real, held: [], seen: 0 };
    window.__curioHeldExec = state;
    window.fetch = (input, init) => {
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        if (!/\/process(Python|JavaScript)Code/.test(url)) return real(input, init);
        state.seen += 1;
        return new Promise((resolve, reject) => {
            state.held.push(() => real(input, init).then(resolve, reject));
        });
    };
    return true;
}"""

_RELEASE_NODE_EXEC_JS = """() => {
    const state = window.__curioHeldExec;
    if (!state) return 0;
    window.fetch = state.real;
    window.__curioHeldExec = null;
    const waiting = state.held.length;
    for (const send of state.held) send();
    return waiting;
}"""


def backend_url_of(page) -> str:
    """The backend *page* talks to, read the way ``utils/backendUrl.ts`` reads it."""
    return str(page.evaluate(
        "() => window.__CURIO_BACKEND_URL__"
        " || document.querySelector('meta[name=\"curio-backend-url\"]')?.getAttribute('content')"
        " || window.location.origin"
    )).rstrip("/")


def hold_server_runs(backend_url: str, hold: bool) -> int:
    """Hold or release runs on the server. Returns how many nodes were waiting."""
    return int(_post_json(f"{backend_url}/api/testing/run-hold", {"hold": hold})["waiting"])


def held_server_nodes(backend_url: str) -> int:
    """How many nodes of runs on the server are held right now."""
    return int(_get_json(f"{backend_url}/api/testing/run-hold")["waiting"])


def hold_node_execution(page) -> None:
    """Hold every node execution until it is released, on the server and in the page.

    Gives the caller a run that provably cannot end: the level's nodes are
    waiting on a release that has not come yet. Always pair it with
    :func:`release_node_execution`, including on the failure path - a hold left
    standing costs the run its whole timeout.
    """
    page.evaluate(_HOLD_NODE_EXEC_JS)
    hold_server_runs(backend_url_of(page), True)


def wait_for_held_node_execution(page, *, count: int = 1,
                                 timeout_ms: int = 60000) -> None:
    """Wait until at least *count* node executions are being held.

    Also the tripwire for the hold itself: if node execution ever stops going
    through the server's hold or the page's ``fetch``, this fails loudly
    instead of quietly leaving the test racing the run again.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    while held_node_executions(page) < count:
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"no run was held: {held_node_executions(page)} of {count} node "
                "execution(s) are waiting. Either the run never started, or node "
                "execution no longer waits at the server's run hold or goes out "
                "over window.fetch as /processPythonCode or /processJavaScriptCode."
            )
        page.wait_for_timeout(100)


def held_node_executions(page) -> int:
    """How many node executions are held right now (0 when not holding)."""
    in_page = int(page.evaluate(
        "() => window.__curioHeldExec ? window.__curioHeldExec.held.length : 0"
    ))
    return in_page + held_server_nodes(backend_url_of(page))


def release_node_execution(page) -> int:
    """Let every held execution go and stop holding. Returns how many were let go."""
    in_page = int(page.evaluate(_RELEASE_NODE_EXEC_JS))
    return in_page + hold_server_runs(backend_url_of(page), False)


# ---------------------------------------------------------------------------
# The server's part of a run
# ---------------------------------------------------------------------------

#: A run's statuses while the server still runs its part (``runs/models.py``,
#: ``ACTIVE_RUN_STATUSES``). Past them the server has written how its part
#: ended, and the page plays the nodes only a browser runs
#: (``useServerRun.ts``, ``finish``).
SERVER_PART_GOING = ("queued", "running")


def wait_for_server_part_to_end(page, token: str, project_id: str, *,
                                timeout_ms: int) -> dict:
    """Wait until the newest run of *project_id*, the dataflow open on *page*,
    has ended its part on the server, and return its record
    (``GET /api/runs/<id>``, with its steps).

    A signed-in owner's Run All runs on the server, and the page plays the
    nodes only a browser runs, an Autark node among them, once every node the
    server runs has its outcome. Such a node is asked nothing before that,
    however long the nodes before it take, so this is what to wait for before
    timing what the node does when asked. A read the backend is slow to answer
    is read again until *timeout_ms*; the failure names the steps still going.
    Between reads it waits on the page's clock, as the waits above do, so the
    page's route handlers keep running.
    """
    backend_url = backend_url_of(page)
    deadline = time.monotonic() + timeout_ms / 1000
    record: dict = {}
    seen = "no run of the dataflow yet"
    while True:
        try:
            runs = api_json(f"{backend_url}/api/projects/{project_id}/runs?limit=1&mine=1", token)["runs"]
            if runs:
                # Named by its dataflow, which its path does not hold: the
                # run is live in the backend process that owns it.
                record = api_json(f"{backend_url}/api/runs/{runs[0]['id']}", token, dataflow=project_id)
                if record["status"] not in SERVER_PART_GOING:
                    return record
                seen = f"run {record['id']} is {record['status']}"
        except HTTPError:
            raise
        except (TimeoutError, URLError) as exc:
            seen = f"the backend did not answer a read of the run: {exc}"
        if time.monotonic() >= deadline:
            going = [
                f"{step.get('label') or step['nodeId']} ({step['nodeId']}) {step['status']}"
                for step in record.get("steps") or []
                if step["status"] in ("pending", "running")
            ]
            raise AssertionError(
                f"the run's part on the server did not end within {timeout_ms} ms ({seen}); "
                f"its steps still going: {going or 'none read'}"
            )
        page.wait_for_timeout(500)


# ---------------------------------------------------------------------------
# Which nodes went to the sandbox
# ---------------------------------------------------------------------------

def _reached_the_sandbox(request) -> bool:
    """Whether the node run *request* posted reached the sandbox: its reply
    reused nothing (a request of a Run All may be answered with what the
    node's last run kept, ``reused``), and does not say which package the node
    needs in place of running it (``missingModule``, ``package-needed``). A
    request with no reply to read counts as sent."""
    try:
        response = request.response()
        reply = response.json() if response is not None else {}
    except Exception:  # noqa: BLE001 - a reply that cannot be read counts as a run
        return True
    if not isinstance(reply, dict):
        return True
    return not reply.get("reused") and (reply.get("missingModule") or {}).get("reason") != "package-needed"


class SandboxRuns:
    """The Python nodes sent to the sandbox from the moment this is made.

    A run goes to the server for a signed-in owner and stays in the page
    otherwise (``FlowProvider``'s ``runsOnServer``), so this reads both: each
    ``/processPythonCode`` post the page makes whose reply reused nothing,
    and each step a new run on the server executed (role ``run``, ended
    ``ok`` or ``error``, with no ``reusedMadeAt``: a step that reused what
    its node's last run kept sent the sandbox nothing). Without a *token* and
    *project_id* only the page is read. With *javascript*, the page's
    ``/processJavaScriptCode`` posts are read as well, an Autark node's load
    among them. After :meth:`stop`, ``server_steps`` holds every step of those
    runs, as the runs API gives it.
    """

    def __init__(self, page, token: str | None = None, project_id: str | None = None, *, javascript: bool = False):
        self._page = page
        self._posts = ("/processPythonCode", "/processJavaScriptCode") if javascript else ("/processPythonCode",)
        self._backend = backend_url_of(page)
        self._token = token
        self._project_id = project_id
        self._from_page: list[tuple[str, object]] = []
        self.server_steps: list[dict] = []
        self._earlier_runs = {run["id"] for run in self._runs()}
        page.on("request", self._record)

    def _record(self, request) -> None:
        if request.method != "POST" or not request.url.endswith(self._posts):
            return
        try:
            body = json.loads(request.post_data or "{}")
        except ValueError:
            body = {}
        self._from_page.append((str(body.get("nodeId")), request))

    def _runs(self) -> list[dict]:
        if not (self._token and self._project_id):
            return []
        url = f"{self._backend}/api/projects/{self._project_id}/runs?limit=50"
        return api_json(url, self._token)["runs"]

    def new_steps(self) -> list[dict]:
        """Every step of the runs on the server made since this was made, as they stand now."""
        steps: list[dict] = []
        for summary in reversed(self._runs()):
            if summary["id"] not in self._earlier_runs:
                steps += api_json(f"{self._backend}/api/runs/{summary['id']}", self._token,
                                  dataflow=self._project_id)["steps"]
        return steps

    def stop(self) -> list[str]:
        """Stop reading the page; the node ids sent, the page's first, then each new run's, oldest run first."""
        self._page.remove_listener("request", self._record)
        self.server_steps = self.new_steps()
        on_page = [node for node, request in self._from_page if _reached_the_sandbox(request)]
        on_server = [
            step["nodeId"] for step in self.server_steps
            if step["role"] == "run" and step["status"] in ("ok", "error") and not step.get("reusedMadeAt")
        ]
        return on_page + on_server

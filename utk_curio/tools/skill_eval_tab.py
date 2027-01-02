#!/usr/bin/env python3
"""What a visual run of ``agent_eval.py skills`` has beside its backend: a sandbox, the built page and a Chrome tab.

The runner (``skill_eval_runner.py``) starts the page's server, one for the
whole run, and a sandbox for each worker, and ends them as it ends. Each
worker (``skill_eval_worker.py``) serves its own backend on a thread
(:func:`serve`) and holds one browser (:class:`Tab`), in which each run's
dataflow is open, signed in as the run's account, while its question is
asked. Nothing here is imported for a run of the text set, and Playwright only
where a browser is started.

``agent_eval.py run`` opens what it built in such a tab too, one for the whole
process, at the address of the Curio it drives, and presses Run all there
(:meth:`Tab.run_all`).

    python utk_curio/tools/skill_eval_tab.py [--page URL]

opens the built page, or the one at URL, in that Chrome and fails unless its
WebGPU adapter is a real GPU: the Skill evaluations workflow asks it before the
first question, and before the first build.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import Future, wait
from pathlib import Path

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from utk_curio.backend.app.agents.evaluation import skill_evals  # noqa: E402
from utk_curio.common import llm_endpoint  # noqa: E402

#: Where the page and the backend it asks are: a page at any other host than
#: localhost is in no secure context, and a browser gives such a page no WebGPU.
HOST = "localhost"
#: The built page a deployed Curio serves.
PAGE = REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows" / "dist"
#: What neither the process that runs node code nor the browser holds of the evaluated endpoint.
ENDPOINT = (skill_evals.ENV_BASE_URL, skill_evals.ENV_API_KEY)
#: How long a server may take to answer, and a dataflow to open and draw, in seconds.
STARTS_S, OPENS_S = 180, 180
#: How long a browser may take to start, and a tab to close or to be pictured, in seconds.
LAUNCHES_S, ENDS_S = 60, 20
#: How long a tab's Run all may take, and its charts and maps to draw once it
#: has ended, in seconds.
RUNS_S, DRAWS_S = 1200, 60
#: How often the tab is looked at while its dataflow opens or runs, in
#: milliseconds, and how many looks in a row must find it open, or its run
#: ended: a view can draw again as an input comes in.
LOOK_MS, STILL = 250, 4


class Fault(Exception):
    """The test failed, not the model it asks: a node that did not finish, a
    view that did not draw, a tab that did not open or did not answer, a
    network that could not be checked again."""


# --- The servers ----------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _answers(url: str, going: Callable[[], bool]) -> bool:
    """Whether *url* comes to answer while its server is *going*, within :data:`STARTS_S`."""
    until = time.monotonic() + STARTS_S
    while going() and time.monotonic() < until:
        with contextlib.suppress(urllib.error.URLError, OSError):
            with urllib.request.urlopen(url, timeout=5) as answer:
                if answer.status == 200:
                    return True
        time.sleep(0.25)
    return False


class Server:
    """A server the runner starts for a visual run: its process, whose output
    is one stream, its *address* and the path that says it answers, *live*."""

    def __init__(self, command: list, address: str, live: str, *, cwd: Path, env: Mapping):
        self.address, self.live = address, live
        self.process = subprocess.Popen(command, cwd=cwd, env=dict(env), stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")

    def answers(self) -> bool:
        return _answers(self.address + self.live, lambda: self.process.poll() is None)

    def close(self) -> None:
        """End it: nothing else does, as a sandbox started with the reloader off outlives its parent."""
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()


def beside_a_sandbox() -> dict:
    """What a worker's environment holds so that it and its sandbox are one
    Curio: the sandbox's address and the token its routes ask for, which the
    worker's ``sandbox_client`` reads as it is imported, and the address of
    the worker's own backend, which :func:`serve` listens at and the sandbox's
    Node asks (``backend_address.backend_base_url``)."""
    return {"FLASK_SANDBOX_HOST": "127.0.0.1", "FLASK_SANDBOX_PORT": str(_free_port()),
            "FLASK_BACKEND_HOST": HOST, "FLASK_BACKEND_PORT": str(_free_port()),
            "CURIO_SANDBOX_TOKEN": secrets.token_urlsafe(32), "CURIO_SKIP_DEP_INSTALL": "1", "CURIO_ISOLATION": "off"}


def sandbox_environment(worker: Mapping) -> dict:
    """The environment of the sandbox of the worker whose own is *worker*: the
    same state folder, shared data, packages, addresses and token, and neither
    the endpoint the evaluations ask nor what only a backend may hold. Node
    code runs in the sandbox's process, with isolation off: every node of a
    visual run is code this repository holds, since no agent that answers in
    one writes any (``skill_evals._looks``)."""
    held = {key: value for key, value in llm_endpoint.without_backend_only(worker).items() if key not in ENDPOINT}
    return {**held, "FLASK_USE_RELOADER": "0", "CURIO_ISOLATION": "off"}


def sandbox(worker: Mapping, cwd: Path) -> Server:
    """The sandbox of the worker whose environment is *worker*, started in *cwd*."""
    return Server([sys.executable, "-u", "-m", "utk_curio.sandbox.server"],
                  f"http://{worker['FLASK_SANDBOX_HOST']}:{worker['FLASK_SANDBOX_PORT']}", "/live",
                  cwd=cwd, env=sandbox_environment(worker))


def built_page() -> Path:
    """The folder of the built page. Raises ``FileNotFoundError``, saying how
    to get one, when there is none."""
    if not (PAGE / "index.html").is_file():
        raise FileNotFoundError(
            f"no built page at {PAGE}: a visual run opens it in Chrome. Build it with `npm ci` and `npm run build` in "
            f"{PAGE.parent}")
    return PAGE


def page_server(cwd: Path) -> Server:
    """The built page, served as a deployed Curio serves it."""
    port = _free_port()
    served = "from utk_curio.cli.static_server import run_spa_static_server; "
    served += f"run_spa_static_server({str(built_page())!r}, {port}, host={HOST!r})"
    return Server([sys.executable, "-u", "-c", served], f"http://{HOST}:{port}", "/", cwd=cwd,
                  env={**sandbox_environment(os.environ), "PYTHONPATH": str(REPO_ROOT)})


def serve(app) -> str:
    """Serve *app*, a worker's own backend with its Socket.IO, on a thread of
    this process, as ``backend/server.py`` serves one, which makes an app of
    its own when it is imported; its address, which its sandbox was told
    (:func:`beside_a_sandbox`)."""
    from werkzeug.serving import WSGIRequestHandler

    from utk_curio.common.request_deadline import RequestHeadDeadline

    host, port = os.environ["FLASK_BACKEND_HOST"], int(os.environ["FLASK_BACKEND_PORT"])
    handler = type("RequestHandler", (RequestHeadDeadline, WSGIRequestHandler), {})
    serving = threading.Thread(target=app.extensions["socketio"].run, args=(app,), name="skill-eval-backend",
                               daemon=True, kwargs={"host": host, "port": port, "debug": False, "use_reloader": False,
                                                    "allow_unsafe_werkzeug": True, "request_handler": handler})
    serving.start()
    address = f"http://{host}:{port}"
    if not _answers(f"{address}/live", serving.is_alive):
        raise RuntimeError("the worker's backend did not answer on its port")
    return address


# --- The tab --------------------------------------------------------------------------

#: The dataflow as the tab holds it: the role its room gives the tab, whether
#: the canvas is bound to the dataflow's doc, and each node, whether it is on
#: the page, its input, what its last draw or run came to, with the ``kind`` of
#: a view that had nothing to draw (``renderCauses.json``), and, when it shows
#: nothing, what it says in its place (``NodeEmptyState.tsx``). Of an input it
#: tells what a node's summary reads (``nodeRuntimeSummary.ts``), no rows.
_CANVAS_JS = """() => {
    const brief = (value) => Array.isArray(value) ? value.map(brief)
        : value && typeof value === 'object' ? { dataType: value.dataType, dataset: value.dataset, path: value.path }
        : value;
    const said = ({ code, outputType, dataType, kind, content } = {}) =>
        ({ code, outputType, dataType, kind, content: code === 'error' ? String(content ?? '') : undefined });
    const shown = (node) => document.querySelector(`.react-flow__node[data-id="${CSS.escape(node.id)}"]`);
    return {
        role: document.querySelector('[data-curio-room-role]')?.getAttribute('data-curio-room-role') ?? null,
        bound: !!window.__curio_awareness,
        nodes: Object.fromEntries((window.__curio_reactFlow?.getNodes() ?? []).map((node) => [node.id, {
            shown: !!shown(node), empty: shown(node)?.querySelector('[data-curio-node-empty]')?.textContent,
            input: brief(node.data?.input), output: said(node.data?.output ?? undefined),
        }])),
    };
}"""
#: The whole dataflow in sight, clear of the page's bar and its palettes (``MainCanvas.tsx``), for a picture of it.
_WHOLE_JS = "() => window.__curio_fitViewWithMenuOffset?.({ padding: 0.05 })"
#: The one button that runs every node, whose name says whether a run goes (``RunAllButton.tsx``).
_RUN_ALL = re.compile("^(Run all nodes|Cancel run)$")


def _waits_for(canvas: Mapping | None, nodes: Mapping, views: Iterable) -> str | None:
    """What a tab that shows *canvas* (:data:`_CANVAS_JS`) still waits for
    before its dataflow is open: each of *nodes*, named by its id, on the
    page, and each of *views* drawn. None once it waits for nothing. Raises
    :class:`Fault` for a view that failed to draw."""
    if canvas is None:
        return "its page to load"
    held = canvas["nodes"]
    absent = [name for node, name in nodes.items() if not (held.get(node) or {}).get("shown")]
    if absent:
        return f"{', '.join(absent)} on its canvas"
    if canvas["role"] != "owner" or not canvas["bound"]:
        return "the dataflow's room to name it the owner's"
    for view in views:
        output = held[view]["output"]
        if output.get("code") == "error":
            raise Fault(f"{nodes[view]} did not draw in the tab: {output.get('content')}")
    drawing = [nodes[view] for view in views if held[view]["output"].get("code") != "success"]
    return f"{', '.join(drawing)} to draw" if drawing else None


class Tab:
    """A worker's browser, and the tab its run's dataflow is open in. Each
    call has a time limit: past it the browser is stuck and is ended, so the
    next tab opens in a new one."""

    def __init__(self, page: str, backend: str):
        self.page_address, self.backend = page, backend
        # The browser's driver starts with this process's environment, and Chrome with the driver's.
        for name in ENDPOINT:
            os.environ.pop(name, None)
        self._chrome = _Chrome(page, backend)

    def _ask(self, limit: float, call: Callable, *given):
        """What *call*, one of the browser's, answers. Raises :class:`Fault`
        when it has not after *limit* seconds."""
        chrome = self._chrome
        asked = chrome.ask(call, *given)
        if wait([asked], timeout=limit).done:
            return asked.result()
        self._chrome = _Chrome(self.page_address, self.backend)
        self._chrome.said = chrome.said
        chrome.end(asked)
        raise Fault(f"the tab did not answer in {limit} s")

    def open(self, project_id: str, token: str, nodes: Mapping, views: Iterable) -> dict:
        """Open the dataflow *project_id*, signed in as *token*, in a new
        browser context, and wait until its room names the tab the owner's,
        each of *nodes* (a name by its id) is on its canvas and each of
        *views* has drawn. Each node's state then: its ``input`` and its
        ``output``. Raises :class:`Fault` when it does not come to that."""
        return self._ask(LAUNCHES_S + OPENS_S, _Chrome.open, project_id, token, dict(nodes), list(views))

    def run_all(self) -> dict:
        """Press Run all in the open dataflow and wait for the run's end, when
        every chart, map and pool has drawn what it was given: each node's
        state then, as :meth:`open` gives it. Raises :class:`Fault` when it
        does not come to that; what a node failed with is in its state."""
        return self._ask(RUNS_S + DRAWS_S + ENDS_S, _Chrome.run_all)

    def close(self, *, browser: bool = False) -> None:
        """Close the tab, and the *browser* with it when asked, so the next
        one opens in a new one. Raises :class:`Fault` for a tab that does not
        close, whose browser is ended all the same."""
        self._ask(ENDS_S, _Chrome.close, browser)

    def picture(self, path: Path, *, whole: bool = False) -> list[str]:
        """Keep the tab as it looks now, or with the *whole* dataflow in its
        window, at *path*, a PNG, and return the last lines its console said
        of what failed. Nothing for a tab that is gone."""
        with contextlib.suppress(Fault):
            self._ask(ENDS_S, _Chrome.picture, path, whole)
        return self._chrome.said[-5:]

    def adapter(self) -> Mapping | None:
        """What Chrome gives of its WebGPU adapter (:data:`_ADAPTER_JS`), in the built page."""
        return self._ask(LAUNCHES_S + OPENS_S, _Chrome.adapter)


class _Chrome:
    """One browser and the tab open in it, on a thread of their own, which
    alone may touch Playwright's objects, while the worker's thread runs the
    agent's turn. It is a daemon, so a stuck one keeps no process from its end."""

    def __init__(self, page: str, backend: str):
        self.page_address, self.backend = page, backend
        self._playwright = self._browser = self._context = self._page = None
        #: What the tab's console said of what failed there.
        self.said: list[str] = []
        #: What this process had started before: none of it is this browser's driver.
        self._others = set(psutil.Process().children())
        self._asks: queue.SimpleQueue = queue.SimpleQueue()
        threading.Thread(target=self._answer, name="skill-eval-tab", daemon=True).start()

    def ask(self, call: Callable, *given) -> Future:
        """What *call*, one of the calls below, answers, once the thread made it."""
        asked: Future = Future()
        self._asks.put((asked, call, given))
        return asked

    def _answer(self) -> None:
        for asked, call, given in iter(self._asks.get, None):
            try:
                asked.set_result(call(self, *given))
            except Exception as error:  # noqa: BLE001 - raised where it was asked
                asked.set_exception(error)

    def end(self, stuck: Future) -> None:
        """End a browser whose call *stuck* never came back: Chrome first, for
        want of which the call fails and its thread ends, then Playwright's
        driver, which started Chrome and may be what hangs."""
        self._asks.put(None)
        drivers, browsers = set(psutil.Process().children()) - self._others, []
        for driver in drivers:
            with contextlib.suppress(psutil.Error):
                browsers += driver.children(recursive=True)
        for processes in filter(None, (browsers, drivers)):
            for process in processes:
                with contextlib.suppress(psutil.Error):
                    process.kill()
            wait([stuck], timeout=5)

    # On the thread.

    def _launch(self):
        from playwright.sync_api import sync_playwright

        from utk_curio.backend.tests._support.chrome_flags import launch_flags

        if self._playwright is None:
            self._playwright = sync_playwright().start()
        headless, flags = launch_flags(sys.platform, True, os.environ.get("CURIO_WEBGPU_BACKEND", "hardware"))
        return self._playwright.chromium.launch(channel="chrome", headless=headless, args=flags)

    def _new_page(self, token: str | None = None):
        from utk_curio.cli.static_server import sign_in_cookie

        if self._browser is None:
            self._browser = self._launch()
        self._context = self._browser.new_context(viewport={"width": 1600, "height": 900}, reduced_motion="reduce")
        if token:
            self._context.add_cookies([{"name": sign_in_cookie(""), "value": token, "url": self.page_address}])
        self._context.add_init_script(f"window.__CURIO_BACKEND_URL__ = {json.dumps(self.backend)};")
        self.said = []
        page = self._context.new_page()
        page.on("pageerror", lambda error: self.said.append(str(error)))
        page.on("console", lambda message: self.said.append(message.text) if message.type in ("error", "warning")
                else None)
        return page

    def open(self, project_id: str, token: str, nodes: dict, views: list) -> dict:
        from playwright.sync_api import Error as PlaywrightError

        try:
            self._page = self._new_page(token)
            until, open_for = time.monotonic() + OPENS_S, 0
            self._page.goto(f"{self.page_address}/dataflow/{project_id}", timeout=OPENS_S * 1000)
        except PlaywrightError as error:
            raise Fault(f"the tab did not open: {error}") from error
        while True:
            canvas = None
            with contextlib.suppress(PlaywrightError):  # the page may still be loading
                canvas = self._page.evaluate(_CANVAS_JS)
            left = _waits_for(canvas, nodes, views)
            open_for = 0 if left else open_for + 1
            if open_for == STILL:
                return canvas["nodes"]
            if not self._browser.is_connected():
                raise Fault("the browser went away as its tab opened")
            if left and time.monotonic() > until:
                raise Fault(f"the tab still waited for {left} after {OPENS_S} s")
            with contextlib.suppress(PlaywrightError):
                self._page.wait_for_timeout(LOOK_MS)

    def run_all(self) -> dict:
        from playwright.sync_api import Error as PlaywrightError

        try:
            button = self._page.get_by_role("button", name=_RUN_ALL)
            button.click(timeout=ENDS_S * 1000)
            until, drawn_by, ended_for, nodes = time.monotonic() + RUNS_S, None, 0, {}
            while ended_for < STILL:
                self._page.wait_for_timeout(LOOK_MS)
                if button.get_attribute("data-run-active") == "true":
                    drawn_by, ended_for = None, 0
                    if time.monotonic() > until:
                        raise Fault(f"the tab's Run all still went after {RUNS_S} s")
                    continue
                # A chart can still be drawing what the run gave it as the run ends.
                drawn_by = drawn_by or time.monotonic() + DRAWS_S
                nodes = self._page.evaluate(_CANVAS_JS)["nodes"]
                drawing = any((node["output"] or {}).get("code") == "exec" for node in nodes.values())
                ended_for = 0 if drawing and time.monotonic() < drawn_by else ended_for + 1
            return nodes
        except PlaywrightError as error:
            raise Fault(f"the tab did not run the dataflow: {error}") from error

    def close(self, browser: bool) -> None:
        with contextlib.suppress(Exception):  # of a driver that is gone nothing more is asked
            from playwright.sync_api import Error as PlaywrightError

            for end in (self._context and self._context.close, browser and self._browser and self._browser.close,
                        browser and self._playwright and self._playwright.stop):
                if end:
                    with contextlib.suppress(PlaywrightError):  # a browser that is gone closes nothing
                        end()
        self._context = self._page = None
        if browser:
            self._browser = self._playwright = None

    def picture(self, path: Path, whole: bool) -> None:
        from utk_curio.backend.tests._support.map_canvases import map_canvases_painted

        if self._page is not None:
            with contextlib.suppress(Exception):
                if whole:
                    self._page.evaluate(_WHOLE_JS)
                    self._page.wait_for_timeout(LOOK_MS * STILL)
                # Once as it is, so a page that paints no map in still leaves a picture.
                self._page.screenshot(path=str(path))
                with map_canvases_painted(self._page):
                    self._page.screenshot(path=str(path))

    def adapter(self) -> Mapping | None:
        page = self._new_page()
        page.goto(self.page_address, timeout=OPENS_S * 1000)
        return page.evaluate(_ADAPTER_JS)


# --- The GPU --------------------------------------------------------------------------

#: What Chrome gives of its WebGPU adapter, asked as the app's own probe asks
#: (``webgpuSupport.ts``), which only a page that draws nodes loads: once the
#: page has drawn a frame, or for 10 s has not, then again after a null for up
#: to 30 s, while a GPU that several jobs share may still be starting.
_ADAPTER_JS = """async () => {
    const wait = (ms) => new Promise((done) => setTimeout(done, ms));
    const until = Date.now() + 30_000;
    await Promise.race([wait(10_000), new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn)))]);
    let adapter = await navigator.gpu?.requestAdapter();
    while (!adapter && navigator.gpu && Date.now() < until) {
        await wait(500);
        adapter = await navigator.gpu.requestAdapter();
    }
    if (!adapter) return null;
    const { vendor, architecture, device, description } = adapter.info ?? {};
    return { info: [vendor, architecture, device, description].filter(Boolean).join(' '),
             fallback: !!adapter.isFallbackAdapter, gives: !!(await adapter.requestDevice().catch(() => null)) };
}"""
#: The words of an adapter that draws on the CPU.
_SOFTWARE = ("llvmpipe", "swiftshader", "lavapipe", "software")


def no_real_gpu(adapter: Mapping | None) -> str | None:
    """Why *adapter*, what Chrome gives of its own (:data:`_ADAPTER_JS`), is no
    real GPU; None when it is one."""
    if adapter is None:
        return "Chrome has no WebGPU adapter"
    if adapter["fallback"] or any(word in adapter["info"].lower() for word in _SOFTWARE):
        return f"Chrome's WebGPU adapter draws on the CPU: {adapter['info'] or 'it says no more'}"
    return None if adapter["gives"] else f"Chrome's WebGPU adapter gives no device: {adapter['info']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail unless Chrome draws the page on a real GPU.")
    parser.add_argument("--page", help="the address of a running Curio's page (default: the built page of this checkout)")
    page = parser.parse_args(argv).page
    server = None if page else page_server(REPO_ROOT)
    tab = Tab(page or server.address, "")
    if server:
        # Nothing reads its log, which would stop it once the pipe is full.
        threading.Thread(target=lambda: [None for _ in server.process.stdout], daemon=True).start()

    try:
        if server and not server.answers():
            print("FAILED: the built page's server did not answer", file=sys.stderr)
            return 1
        found = tab.adapter()
        problem = no_real_gpu(found)
    except Fault as fault:
        problem = str(fault)
    finally:
        with contextlib.suppress(Fault):
            tab.close(browser=True)
        if server:
            server.close()
    print(f"FAILED: {problem}" if problem else f"OK: Chrome draws on {found['info']}")
    return 1 if problem else 0


if __name__ == "__main__":
    raise SystemExit(main())

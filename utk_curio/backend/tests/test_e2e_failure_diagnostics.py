"""What ``test_frontend/diagnostics.py`` leaves behind when an e2e test fails.

The module runs inside the Playwright harness, but it only ever talks to a
page, a browser context and a pytest item, so a fake of each is enough to pin
what it writes and, above all, that it never raises.
"""

import os
import types

import pytest

from utk_curio.backend.tests._support import map_canvases
from utk_curio.backend.tests.test_frontend import diagnostics
from utk_curio.backend.tests.test_frontend.utils import db_stubs


class _Tracing:
    def __init__(self):
        self.calls = []

    def start(self, **kwargs):
        self.calls.append(("start", kwargs))

    def start_chunk(self, **kwargs):
        self.calls.append(("start_chunk", kwargs))

    def stop_chunk(self, path=None):
        self.calls.append(("stop_chunk", path))
        if path:
            with open(path, "wb") as handle:
                handle.write(b"PK")

    def stop(self):
        self.calls.append(("stop", None))


class _Page:
    url = "http://localhost:8080/dataflow/abc"

    def __init__(self, *, nodes=(), log=None, screenshot_error=None, closed=False, url=None):
        self.context = types.SimpleNamespace(tracing=_Tracing())
        self._nodes = list(nodes)
        self._screenshot_error = screenshot_error
        self._closed = closed
        self.evaluated = False
        self.shot = False
        if url is not None:
            self.url = url
        if log is not None:
            self._curio_browser_log = log

    def is_closed(self):
        return self._closed

    def on(self, _event, _handler):
        pass

    def screenshot(self, path, full_page, timeout):
        if self._screenshot_error:
            raise self._screenshot_error
        self.shot = True
        with open(path, "wb") as handle:
            handle.write(b"\x89PNG")

    def evaluate(self, _js):
        self.evaluated = True
        return self._nodes


def _item(nodeid="tests/test_frontend/test_workflows.py::T::test_node_execution[06.json]",
          **funcargs):
    return types.SimpleNamespace(nodeid=nodeid, funcargs=funcargs)


@pytest.fixture(autouse=True)
def failure_root(tmp_path, monkeypatch):
    monkeypatch.setenv(diagnostics.DIR_ENV, str(tmp_path))
    monkeypatch.delenv(diagnostics.TRACE_ENV, raising=False)
    monkeypatch.setattr(diagnostics, "_signed_in", [], raising=False)
    return tmp_path


POOL = {"id": "whatif-pool", "type": "react-flow__node-DATA_POOL",
        "status": None, "text": "Data Pool No data"}
DATA = {"id": "whatif-data", "type": "react-flow__node-AUTK_GRAMMAR",
        "status": "done", "text": "Autark Done"}


def test_a_failure_leaves_screenshot_node_states_and_browser_log():
    page = _Page(nodes=[DATA, POOL], log=[
        {"kind": "console", "type": "error", "text": "boom",
         "location": {"url": "bundle.js", "lineNumber": 7}},
        {"kind": "pageerror", "message": "TypeError: x is undefined"},
    ])
    written = diagnostics.finish(_item(workflow_page=page), failed=True)

    names = sorted(os.path.basename(p) for p in written)
    assert names == ["browser-log.txt", "nodes.txt", "screenshot.png"]
    with open(next(p for p in written if p.endswith("nodes.txt"))) as handle:
        nodes = handle.read()
    assert "whatif-pool  status=-" in nodes and "Data Pool No data" in nodes
    assert "whatif-data  status=done" in nodes
    with open(next(p for p in written if p.endswith("browser-log.txt"))) as handle:
        log = handle.read()
    assert "[error] boom  (bundle.js:7)" in log
    assert "[pageerror] TypeError: x is undefined" in log


def test_a_pass_leaves_nothing(failure_root):
    assert diagnostics.finish(_item(workflow_page=_Page(nodes=[POOL])), failed=False) == []
    assert list(failure_root.iterdir()) == []


def test_the_test_id_becomes_a_safe_directory(failure_root):
    path = diagnostics.failure_dir("tests/a.py::T::t[06 what-if.json-chromium]@wf-06")
    assert os.path.dirname(path) == str(failure_root)
    assert all(c.isalnum() or c in "_.-" for c in os.path.basename(path))


def test_the_workflow_page_is_preferred_and_closed_pages_are_skipped():
    workflow_page, page = _Page(), _Page()
    assert diagnostics.page_for(_item(workflow_page=workflow_page, page=page)) is workflow_page
    assert diagnostics.page_for(_item(workflow_page=_Page(closed=True), page=page)) is page
    assert diagnostics.page_for(_item()) is None


def _sign_in(monkeypatch, *pages):
    """Sign someone in on each page as a test does, through stub_db_login, with
    stand-ins for its HTTP half and the cookie."""
    monkeypatch.setattr(db_stubs, "stub_db_user", lambda *_args, **_kwargs: {"token": "t"})
    monkeypatch.setattr(db_stubs, "install_session_cookie", lambda *_args, **_kwargs: None)
    for page in pages:
        db_stubs.stub_db_login(page, "http://localhost:8080", "http://localhost:5002",
                               username="ana", name="Ana")


def test_a_test_with_a_window_for_each_person_shows_the_first_it_signed_in(monkeypatch):
    """The View Analyst's shared-room tests open a window for Ana and one for
    Bob. Their failure screenshot was the ``page`` fixture's, which they never
    use: a blank page under the failed test on the CI report."""
    blank = _Page(url="about:blank")
    ana, bob = _Page(nodes=[DATA]), _Page(nodes=[POOL])
    _sign_in(monkeypatch, ana, bob)

    written = diagnostics.finish(_item(page=blank), failed=True)

    assert (ana.shot, bob.shot, blank.shot) == (True, False, False)
    with open(next(p for p in written if p.endswith("nodes.txt"))) as handle:
        assert "whatif-data" in handle.read()


def test_a_window_the_test_opened_shows_when_it_signed_no_one_in():
    blank, opened = _Page(url="about:blank"), _Page(nodes=[DATA])
    browser = types.SimpleNamespace(contexts=[
        types.SimpleNamespace(pages=[blank]),
        types.SimpleNamespace(pages=[_Page(url="about:blank"), _Page(closed=True), opened]),
    ])

    diagnostics.finish(_item(page=blank, browser=browser), failed=True)

    assert (opened.shot, blank.shot) == (True, False)


def test_the_tests_own_page_still_shows_once_it_left_about_blank(monkeypatch):
    page, ana = _Page(), _Page()
    _sign_in(monkeypatch, ana)

    diagnostics.finish(_item(page=page), failed=True)

    assert (page.shot, ana.shot) == (True, False)


def test_the_pages_a_test_signed_in_are_forgotten_at_its_end(monkeypatch):
    ana = _Page()
    _sign_in(monkeypatch, ana)
    diagnostics.finish(_item(page=_Page()), failed=False)

    blank = _Page(url="about:blank")
    diagnostics.finish(_item(page=blank), failed=True)

    assert (blank.shot, ana.shot) == (True, False)


def test_a_page_signed_in_leaves_its_browser_log(monkeypatch):
    blank, ana = _Page(url="about:blank"), _Page()
    said = {}
    ana.on = lambda event, handler: said.setdefault(event, handler)
    _sign_in(monkeypatch, ana)
    said["console"](types.SimpleNamespace(type="error", text="boom", location={}))

    written = diagnostics.finish(_item(page=blank), failed=True)

    with open(next(p for p in written if p.endswith("browser-log.txt"))) as handle:
        assert "boom" in handle.read()


def test_a_hung_page_skips_the_node_query():
    """evaluate() has no timeout; asking a hung page would hang the run."""
    page = _Page(nodes=[POOL], screenshot_error=type("TimeoutError", (Exception,), {})("15s"))
    written = diagnostics.finish(_item(workflow_page=page), failed=True)
    assert not page.evaluated
    assert written == []
    errors_file = os.path.join(diagnostics.failure_dir(_item().nodeid),
                               "diagnostics-errors.txt")
    with open(errors_file) as handle:
        errors = handle.read()
    assert "did not respond" in errors


def test_a_failing_diagnostic_never_raises():
    page = _Page(nodes=[POOL], screenshot_error=RuntimeError("target closed"))
    written = diagnostics.finish(_item(workflow_page=page), failed=True)
    assert [os.path.basename(p) for p in written] == ["nodes.txt"]


class _MapPage(_Page):
    """A page with an Autark map, which a screenshot on the GPU runner shows only
    while the frame captures' painting holds it (_support/map_canvases.py)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.painted = False
        self.shots = []

    def evaluate(self, js):
        if js == map_canvases.PAINT_MAP_CANVASES_JS:
            self.painted = True
            return 1
        if js == map_canvases.UNPAINT_MAP_CANVASES_JS:
            self.painted = False
            return None
        return super().evaluate(js)

    def screenshot(self, path, full_page, timeout):
        super().screenshot(path, full_page, timeout)
        self.shots.append("map" if self.painted else "blank map")


def test_the_screenshot_shows_the_autark_maps_as_a_frame_does():
    """Example 30's failure screenshot showed its map blank under the legend,
    while its frames showed the map: the screenshot left out the WebGPU canvas,
    which frame captures paint in. The page is left as it was."""
    page = _MapPage(nodes=[DATA])
    written = diagnostics.finish(_item(workflow_page=page), failed=True)
    assert "screenshot.png" in [os.path.basename(p) for p in written]
    assert page.shots[-1] == "map"
    assert not page.painted


def test_tracing_is_off_unless_asked_for():
    context = types.SimpleNamespace(tracing=_Tracing())
    diagnostics.start_tracing(context)
    assert context.tracing.calls == []


def test_a_trace_records_snapshots_without_screenshots(monkeypatch):
    """What CI runs: the action log and DOM snapshots, but no per-action shots."""
    monkeypatch.setenv(diagnostics.TRACE_ENV, "1")
    context = types.SimpleNamespace(tracing=_Tracing())

    diagnostics.start_tracing(context)

    assert context.tracing.calls[0] == ("start", {"screenshots": False, "snapshots": True})


def test_full_adds_per_action_screenshots(monkeypatch):
    """What the manual repro job runs, where the extra cost is worth it."""
    monkeypatch.setenv(diagnostics.TRACE_ENV, "full")
    context = types.SimpleNamespace(tracing=_Tracing())

    diagnostics.start_tracing(context)

    assert context.tracing.calls[0] == ("start", {"screenshots": True, "snapshots": True})


def test_a_traced_failure_keeps_its_chunk(monkeypatch):
    monkeypatch.setenv(diagnostics.TRACE_ENV, "1")
    page = _Page(nodes=[POOL])
    diagnostics.start_tracing(page.context)
    item = _item(workflow_page=page)

    diagnostics.start_trace_chunk(item)
    written = diagnostics.finish(item, failed=True)

    assert [call[0] for call in page.context.tracing.calls] == [
        "start", "start_chunk", "stop_chunk"]
    assert page.context.tracing.calls[-1][1].endswith("trace.zip")
    assert "trace.zip" in [os.path.basename(p) for p in written]


def test_a_test_on_any_page_leaves_its_browser_log():
    # Not only workflow_page: a test on the plain `page` fixture leaves its
    # console too, which is what explains a failure there.
    page = _Page(nodes=[POOL])
    handlers = {}
    page.on = lambda event, handler: handlers.setdefault(event, handler)
    item = _item(page=page)

    diagnostics.start_trace_chunk(item)
    handlers["console"](types.SimpleNamespace(type="error", text="boom", location={}))
    handlers["pageerror"](RuntimeError("bad state"))
    written = diagnostics.finish(item, failed=True)

    with open(next(p for p in written if p.endswith("browser-log.txt"))) as handle:
        log = handle.read()
    assert "boom" in log and "bad state" in log


def test_a_traced_pass_discards_its_chunk(monkeypatch):
    monkeypatch.setenv(diagnostics.TRACE_ENV, "1")
    page = _Page()
    diagnostics.start_tracing(page.context)
    item = _item(workflow_page=page)

    diagnostics.start_trace_chunk(item)
    assert diagnostics.finish(item, failed=False) == []
    assert page.context.tracing.calls[-1] == ("stop_chunk", None)

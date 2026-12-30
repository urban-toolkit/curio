"""A dashboard viewer changes a pinned control and the dataflow runs again on
the server (komar41's #1117), which never changes the dataflow or its
owner's Data Catalog.

The dashboard here pins a Python node, Grid, whose code reads its own widget,
Period, as ``[!! period !!]``, and the chart Grid feeds. The
sandbox is a fake behind ``sandbox_request``: it answers a node's run with an
artifact named after the node, and records what the backend asks it to
describe and forget. ``viewer`` is imported inside each test, so a checkout
without it fails each test on its own.
"""
from __future__ import annotations

import json
import threading
from datetime import timedelta

import pytest

from utk_curio.backend.tests._support import map_tiles as tiles
from utk_curio.backend.tests._support.own_autark_package import OWN_AUTARK, hold_own_package

CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
TOKEN_HEADER = "X-Curio-Run-Token"


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _period(**fields):
    return {
        "name": "period", "type": "choice", "label": "Period", "default": "Date",
        "options": {"choices": ["Date", "Month", "Year"], "display": "radio"}, **fields,
    }


def _day():
    """A date widget, Day, saved at Dec 21."""
    return {"name": "day", "type": "date", "label": "Day", "default": "2027-12-21"}


def _nodes(*, grid_code="return [!! period !!]", grid_widgets=None, extra=()):
    """Grid, pinned, reading widgets of its own (Period unless *grid_widgets*
    are given), feeds the pinned chart."""
    return [
        {"id": "grid", "type": CODE, "content": f"# node grid\n{grid_code}", "dashboardPinned": True,
         "metadata": {"widgets": list(grid_widgets) if grid_widgets is not None else [_period()]}},
        {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True},
        *extra,
    ]


EDGES = [{"id": "grid-chart", "source": "grid", "target": "chart"}]


def _create(client, token, nodes=None, edges=EDGES, name="Shade dashboard"):
    resp = client.post("/api/projects", data=json.dumps({
        "name": name,
        "spec": {"dataflow": {"name": name, "nodes": list(nodes or _nodes()), "edges": list(edges)}},
        "outputs": [],
    }), headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


class Reply:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.text = json.dumps(body)

    def json(self):
        return self._body


class PageReply(Reply):
    """A reply whose body is a page, not JSON, as an error the sandbox did
    not answer itself is."""

    def __init__(self, status_code):
        super().__init__(None, status_code)
        self.text = "<!doctype html>\n<title>500 Internal Server Error</title>"

    def json(self):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")


class FakeSandbox:
    """Runs a node as an artifact named after it; describes and forgets the
    sessions it is asked about, and stores a page's result as ``page-<n>``.
    *hold* keeps the named nodes running; *outputs* gives a node's output
    instead, ``(path, dataType)`` from a callable. *derive* runs a node's
    code instead, a callable handed the body the backend sent (its
    ``media_dir`` among it). *store_takes_s* is how long a store takes: one
    given less time is stored all the same, and its caller gets the timeout
    ``sandbox_request`` raises. *store_answer*, when set, is what a store
    answers instead of an output, as a store that failed does."""

    def __init__(self):
        self.lock = threading.Lock()
        self.runs = []
        self.made = {}
        self.forgotten = []
        self.stored = []
        self.hold = set()
        self.outputs = {}
        self.derive = {}
        self.store_takes_s = 0
        self.store_answer = None
        self.gate = threading.Event()
        self.started = threading.Event()

    def release(self):
        self.gate.set()

    def __call__(self, method, path, **kwargs):
        body = json.loads(kwargs.get("data") or "{}")
        if path == "/artifact-sessions/describe":
            with self.lock:
                return Reply({"sessions": {
                    sid: {"bytes": 100, "ids": [self.made[sid]] if sid in self.made else []}
                    for sid in body["sessionIds"]
                }})
        if path == "/artifact-sessions/forget":
            with self.lock:
                self.forgotten.extend(body["sessionIds"])
            return Reply({"forgotten": len(body["sessionIds"])})
        if path == "/artifact-sessions/store":
            with self.lock:
                self.stored.append(body)
                if self.store_answer is not None:
                    return self.store_answer
                path_out = f"page-{len(self.stored)}"
                self.made[body["sessionId"]] = path_out
            if kwargs["timeout"] < self.store_takes_s:
                from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

                raise SandboxTransportError({
                    "error": "sandbox_timeout",
                    "message": f"The sandbox did not respond within {kwargs['timeout']}s on {path}.",
                }, 504)
            return Reply({"output": {"path": path_out, "dataType": "dict"}})
        node_id = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        self.started.set()
        if node_id in self.hold:
            assert self.gate.wait(timeout=30), "the test never released the gate"
        if node_id in self.derive:
            self.derive[node_id](body)
        with self.lock:
            self.runs.append((node_id, body))
            path_out, kind = (
                self.outputs[node_id]() if node_id in self.outputs else (f"art-{node_id}-{len(self.runs)}", "str")
            )
            self.made[body["session_id"]] = path_out
        return Reply({"stdout": [f"ran {node_id}"], "stderr": "",
                      "output": {"path": path_out, "dataType": kind}})


@pytest.fixture()
def proxy_hops():
    """The proxies in front of the backend: one, as the hosted stacks run
    (``--proxy-hops 1``). A test parametrized on it runs behind that many."""
    return 1


@pytest.fixture(autouse=True)
def _signed_in_instance(monkeypatch, proxy_hops):
    """An instance with sign-in (``--deploy``) behind *proxy_hops* proxies:
    the backend reads a visitor's address from the X-Forwarded-For they add."""
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    monkeypatch.setattr(config, "CURIO_PROXY_HOPS", proxy_hops)


@pytest.fixture()
def app(_signed_in_instance, app):
    """test_runs' app, built once the instance above is set. pytest-flask's
    own autouse fixture asks for the app before this module's run, and
    ``create_app`` reads the proxies when it builds the app."""
    return app


@pytest.fixture()
def sandbox(monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs, kept, viewer

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    viewer.reset()
    fake = FakeSandbox()
    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", fake)
    monkeypatch.setattr("utk_curio.backend.app.runs.viewer.sandbox_request", fake)
    monkeypatch.setattr("utk_curio.backend.app.runs.kept.sandbox_request", fake)
    yield fake
    fake.release()


@pytest.fixture()
def saved(monkeypatch):
    """The dashboard's saved outputs, as a load lists those it can read:
    Grid's, unless a test empties the list."""
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.schemas import OutputRef
    from utk_curio.backend.app.runs import kept, viewer

    refs = [OutputRef(node_id="grid", filename="saved-grid", data_type="str")]
    monkeypatch.setattr(
        viewer, "_saved_state",
        lambda user_key, project_id: (storage.read_spec(user_key, project_id), list(refs)),
    )
    return refs


def _run(client, project_id, values=None, *, address="10.0.0.1", **names):
    """A page's start with *values*; *names* is the rest of its body."""
    return client.post(
        f"/api/projects/{project_id}/dashboard/runs",
        data=json.dumps({"values": values or {}, **names}),
        headers={"Content-Type": "application/json", "X-Forwarded-For": address},
    )


def _wait(run_id):
    from utk_curio.backend.app.runs import kept, viewer
    from utk_curio.backend.extensions import db

    job = viewer.REGISTRY.get_job(run_id)
    assert job is not None
    job.thread.join(timeout=30)
    assert not job.thread.is_alive()
    db.session.rollback()
    return job


def _events(client, project_id, run_id, token):
    resp = client.get(f"/api/projects/{project_id}/dashboard/runs/{run_id}/stream", headers={TOKEN_HEADER: token})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    events = []
    for block in resp.get_data(as_text=True).strip().split("\n\n"):
        kind = block.split("\n", 1)[0].removeprefix("event: ")
        events.append((kind, json.loads(block.split("data: ", 1)[1])))
    return events


def _month(client, project_id):
    started = _run(client, project_id, {"grid": {"period": "Month"}})
    assert started.status_code == 202, started.get_data(as_text=True)
    body = started.get_json()
    _wait(body["runId"])
    return body


class TestAViewerRunsTheDashboard:
    def test_a_changed_choice_runs_the_node_that_reads_it_with_the_new_value(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)

        body = _month(client, pid)

        assert body["runId"] and body["token"] and body["joined"] is False
        assert [node for node, _ in sandbox.runs] == ["grid"]
        assert '"Month"' in sandbox.runs[0][1]["code"]
        finished = [p for k, p in _events(client, pid, body["runId"], body["token"]) if k == "step_finished"]
        assert [(p["nodeId"], p["status"]) for p in finished] == [("grid", "ok")]
        assert finished[0]["output"]["path"] == "art-grid-1"
        # Every artifact the output holds, which the page reads through the
        # dashboard's output routes; no reply and no printed text.
        assert finished[0]["artifactIds"] == ["art-grid-1"]
        assert "reply" not in finished[0] and "stdoutTail" not in finished[0]

    def test_a_changed_date_runs_the_node_that_reads_it_with_the_date_written_as_the_canvas_writes_it(
        self, client, user_and_token, sandbox, saved,
    ):
        _, token = user_and_token
        pid = _create(client, token, _nodes(grid_code="return [!! day !!]", grid_widgets=[_day()]))

        started = _run(client, pid, {"grid": {"day": "2027-06-21"}})

        assert started.status_code == 202, started.get_data(as_text=True)
        _wait(started.get_json()["runId"])
        assert [node for node, _ in sandbox.runs] == ["grid"]
        # A text literal, as the canvas writes a date (codeReferences.cases.json).
        code = sandbox.runs[0][1]["code"]
        assert 'return "2027-06-21"' in code, code
        assert "2027-12-21" not in code, code

    def test_the_same_values_again_come_from_the_kept_output_with_no_run(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)

        first = _month(client, pid)
        second = _month(client, pid)

        assert len(sandbox.runs) == 1, "the second viewer's values ran again"
        outputs = [
            (p["output"]["path"], p["artifactIds"]) for k, p in _events(client, pid, second["runId"], second["token"])
            if k == "step_finished"
        ]
        assert outputs == [("art-grid-1", ["art-grid-1"])]
        assert first["runId"] != second["runId"]

    def test_the_saved_values_with_every_tile_saved_need_no_run(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)

        for values in ({}, {"grid": {"period": "Date"}}):
            resp = _run(client, pid, values)
            assert resp.status_code == 200, resp.get_data(as_text=True)
            assert resp.get_json() == {"runId": None, "token": None, "joined": False, "nodeIds": []}
        assert sandbox.runs == []

    def test_a_dashboard_whose_tiles_read_no_node_runs_nothing(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        nodes = [node for node in _nodes() if node["id"] == "chart"]
        pid = _create(client, token, nodes, edges=[])

        resp = _run(client, pid, {})

        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json() == {"runId": None, "token": None, "joined": False, "nodeIds": []}
        assert sandbox.runs == []

    def test_a_tile_with_no_saved_output_runs_the_nodes_before_it_on_open(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)
        saved.clear()

        started = _run(client, pid, {})
        assert started.status_code == 202, started.get_data(as_text=True)
        _wait(started.get_json()["runId"])

        assert [node for node, _ in sandbox.runs] == ["grid"]
        assert '"Date"' in sandbox.runs[0][1]["code"]

    def test_what_a_visit_made_for_a_tile_with_no_saved_output_answers_the_next_visit(
        self, client, user_and_token, sandbox, saved,
    ):
        """With no saved output, the first visit runs the nodes and keeps what
        they made; the next visitor's page gets it with nothing run again."""
        _, token = user_and_token
        pid = _create(client, token)
        saved.clear()

        for _ in range(2):
            resp = _run(client, pid, {})
            assert resp.status_code == 202, resp.get_data(as_text=True)
            started = resp.get_json()
            assert started["nodeIds"] == ["grid"]
            _wait(started["runId"])

        assert [node for node, _ in sandbox.runs] == ["grid"]
        finished = [p for k, p in _events(client, pid, started["runId"], started["token"]) if k == "step_finished"]
        assert [(p["nodeId"], p["output"]["path"]) for p in finished] == [("grid", "art-grid-1")]

    def test_a_node_the_change_does_not_reach_keeps_its_saved_output(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.projects.schemas import OutputRef

        _, token = user_and_token
        nodes = _nodes(grid_code="return input_0 + [!! period !!]", extra=[
            {"id": "load", "type": CODE, "content": "# node load\nreturn 'rows'"},
        ])
        pid = _create(client, token, nodes, EDGES + [{"id": "load-grid", "source": "load", "target": "grid"}])
        saved.append(OutputRef(node_id="load", filename="saved-load", data_type="str"))

        _month(client, pid)

        assert [node for node, _ in sandbox.runs] == ["grid"]
        assert sandbox.runs[0][1]["file_path"] == "saved-load"

    def test_a_node_that_reads_a_key_keeps_its_saved_output_when_the_change_does_not_reach_it(
        self, client, user_and_token, sandbox, saved,
    ):
        """A viewer's run uses no key, and needs none here: the owner's saved
        output answers for the node, and the nodes below run on it."""
        from utk_curio.backend.app.projects.schemas import OutputRef

        _, token = user_and_token
        nodes = _nodes(grid_code="return input_0 + [!! period !!]", extra=[
            {"id": "load", "type": CODE, "content": "# node load\nkey = curio_secret('weather')\nreturn 'rows'"},
        ])
        pid = _create(client, token, nodes, EDGES + [{"id": "load-grid", "source": "load", "target": "grid"}])
        saved.append(OutputRef(node_id="load", filename="saved-load", data_type="str"))

        body = _month(client, pid)

        assert body["nodeIds"] == ["grid"]
        assert [node for node, _ in sandbox.runs] == ["grid"]
        assert sandbox.runs[0][1]["file_path"] == "saved-load"


def _own_widget_nodes(*, chart_content="{}", chart_widgets=()):
    """Grid, pinned, reading a Period widget of its own, feeds the pinned chart."""
    return [
        {"id": "grid", "type": CODE, "content": "# node grid\nreturn [!! period !!]", "dashboardPinned": True,
         "metadata": {"widgets": [_period()]}},
        {"id": "chart", "type": CHART, "content": chart_content, "dashboardPinned": True,
         "metadata": {"widgets": list(chart_widgets)}},
    ]


class TestAPinnedNodesOwnWidgets:
    """A pinned node's widgets are its tile's controls (#1117): a viewer's
    change to a pinned code node's own widget runs it with the new value, and
    the tile below it shows what it made."""

    def test_a_pinned_code_nodes_own_widget_reruns_it_for_the_tile_below(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token, _own_widget_nodes())

        started = _run(client, pid, {"grid": {"period": "Month"}})

        assert started.status_code == 202, started.get_data(as_text=True)
        body = started.get_json()
        assert body["nodeIds"] == ["grid"]
        _wait(body["runId"])
        assert [node for node, _ in sandbox.runs] == ["grid"]
        assert '"Month"' in sandbox.runs[0][1]["code"]
        finished = [p for k, p in _events(client, pid, body["runId"], body["token"]) if k == "step_finished"]
        assert [(p["nodeId"], p["status"]) for p in finished] == [("grid", "ok")]

    def test_its_saved_value_needs_no_run(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token, _own_widget_nodes())

        resp = _run(client, pid, {"grid": {"period": "Date"}})

        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json() == {"runId": None, "token": None, "joined": False, "nodeIds": []}
        assert sandbox.runs == []

    def test_a_pinned_charts_own_widget_runs_nothing_on_the_server(self, client, user_and_token, sandbox, saved):
        """The chart draws with its new value in the page; the server takes
        the value and runs no node for it."""
        _, token = user_and_token
        opacity = {"name": "opacity", "type": "slider", "label": "Opacity", "default": 1,
                   "options": {"min": 0.1, "max": 1, "step": 0.1}}
        pid = _create(client, token, _own_widget_nodes(
            chart_content='{"mark": {"type": "bar", "opacity": [!! opacity !!]}}', chart_widgets=[opacity],
        ))

        resp = _run(client, pid, {"grid": {"period": "Date"}, "chart": {"opacity": 0.5}})

        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json() == {"runId": None, "token": None, "joined": False, "nodeIds": []}
        assert sandbox.runs == []


class TestRefusedValues:
    @pytest.mark.parametrize("values, words", [
        ({"grid": {"period": "Week"}}, "Pick one of the choices"),
        ({"grid": {"nope": 1}}, "not a control"),
        # A widget of a node that is not pinned.
        ({"hidden": {"period": "Month"}}, "not a control"),
        ({"note": {"note": "x"}}, "not a control"),
        ("Month", "must map"),
        # A date the month does not have, a date with a time, and a number.
        ({"grid": {"day": "2027-02-30"}}, "Day: Enter a date."),
        ({"grid": {"day": "2027-06-21T12:00:00"}}, "Day: Enter a date."),
        ({"grid": {"day": 20270621}}, "Day: Enter a date."),
    ])
    def test_a_value_that_is_not_a_controls_or_does_not_suit_it_is_refused(
        self, client, user_and_token, sandbox, saved, values, words,
    ):
        _, token = user_and_token
        note = {"id": "note", "type": CODE, "content": "# node note\nreturn [!! note !!]", "dashboardPinned": True,
                "metadata": {"widgets": [{"name": "note", "type": "text", "default": ""}]}}
        hidden = {"id": "hidden", "type": CODE, "content": "# node hidden\nreturn [!! period !!]",
                  "metadata": {"widgets": [_period()]}}
        pid = _create(client, token, _nodes(grid_widgets=[_period(), _day()], extra=[note, hidden]))

        resp = client.post(
            f"/api/projects/{pid}/dashboard/runs", data=json.dumps({"values": values}),
            headers={"Content-Type": "application/json"},
        )

        assert resp.status_code in (400, 422), resp.get_data(as_text=True)
        assert words in resp.get_json()["error"]
        assert sandbox.runs == []

    def test_text_text_lists_files_and_datasets_are_read_only_as_the_contract_says(self):
        from utk_curio.backend.app.runs import kept, viewer
        from utk_curio.common import shared_constants

        assert viewer.READ_ONLY_WIDGET_KINDS == {"text", "text-list", "file", "dataset"}
        assert viewer.READ_ONLY_WIDGET_KINDS == set(shared_constants.read("dashboardRuns")["readOnlyWidgetKinds"])
        spec = {"dataflow": {"nodes": [
            {"id": "p", "dashboardPinned": True, "metadata": {"widgets": [
                {"name": kind.replace("-", "_"), "type": kind}
                for kind in ("text", "text-list", "file", "dataset", "slider", "date")
            ]}},
            {"id": "q", "metadata": {"widgets": [{"name": "k", "type": "slider"}]}},
        ]}}
        assert set(viewer.dashboard_controls(spec)) == {("p", "slider"), ("p", "date")}

    def test_a_node_that_reads_a_key_stops_with_the_message(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.runs import kept, viewer

        _, token = user_and_token
        pid = _create(client, token, _nodes(grid_code='key = curio_secret("weather")\nreturn [!! period !!]'))

        body = _month(client, pid)

        assert sandbox.runs == []
        finished = [p for k, p in _events(client, pid, body["runId"], body["token"]) if k == "step_finished"]
        assert finished[0]["status"] == "error"
        assert finished[0]["stderrTail"] == viewer.NO_KEYS_MESSAGE


class TestAPageOpenedUnderAnotherSignIn:
    """A dashboard's page names the dataflow it was opened on in every request,
    a hosted guest's its own copy (``projects/visitor_copies.py``). Another tab
    of the browser can sign in to an account, or sign out, while the page is
    open."""

    @pytest.mark.parametrize("signed_in", [True, False], ids=["an-account", "no-sign-in"])
    def test_a_start_that_names_a_copy_its_sign_in_does_not_have_is_refused(
        self, client, user_and_token, sandbox, saved, signed_in,
    ):
        """The copy is another sign-in's, so the start is not run as this
        one's: nothing runs, and the answer says to load the page again."""
        from utk_curio.backend.app.projects.visitor_copies import copy_id
        from utk_curio.common.backend_processes import ROUTE_HEADER

        _, token = user_and_token
        pid = _create(client, token)

        resp = client.post(
            f"/api/projects/{pid}/dashboard/runs", data=json.dumps({"values": {"grid": {"period": "Month"}}}),
            headers={
                "Content-Type": "application/json", ROUTE_HEADER: copy_id("a-hosted-guests-sign-in", pid),
                **(_auth(token) if signed_in else {}),
            },
        )

        body = resp.get_json()
        assert (resp.status_code, body.get("code")) == (409, "opened-as-another"), body.get("error")
        assert "another sign-in" in body["error"] and "Load it again" in body["error"]
        assert sandbox.runs == []

    @pytest.mark.parametrize("signed_in, named", [(True, True), (False, True), (False, False)],
                             ids=["its-owner", "its-owner-signed-out-elsewhere", "naming-none"])
    def test_a_start_that_names_the_dashboards_own_dataflow_or_none_runs(
        self, client, user_and_token, sandbox, saved, signed_in, named,
    ):
        """The page of the dataflow's owner names the dataflow itself, as it
        does for anyone who opens its link: once another tab signs out, its
        start is a visitor's who sends no sign-in. A program that asks for the
        run names no dataflow."""
        from utk_curio.common.backend_processes import ROUTE_HEADER

        _, token = user_and_token
        pid = _create(client, token)

        resp = client.post(
            f"/api/projects/{pid}/dashboard/runs", data=json.dumps({"values": {"grid": {"period": "Month"}}}),
            headers={
                "Content-Type": "application/json", **({ROUTE_HEADER: pid} if named else {}),
                **(_auth(token) if signed_in else {}),
            },
        )

        assert resp.status_code == 202, resp.get_data(as_text=True)
        _wait(resp.get_json()["runId"])
        assert [node for node, _ in sandbox.runs] == ["grid"]


class TestNothingIsSaved:
    def test_the_spec_manifest_catalog_runs_and_journal_are_untouched(self, client, db, user_and_token, sandbox, saved, monkeypatch):
        from utk_curio.backend.app.projects import storage
        from utk_curio.backend.app.projects.services import _user_dir_key
        from utk_curio.backend.app.runs.models import DataflowRun

        user, token = user_and_token
        pid = _create(client, token)
        ukey = _user_dir_key(user)
        spec_before = json.dumps(storage.read_spec(ukey, pid), sort_keys=True)
        manifest_before = json.dumps(storage.read_manifest(ukey, pid), sort_keys=True)
        revision_before = storage.spec_revision(ukey, pid)
        installs, journal = [], []
        monkeypatch.setattr(
            "utk_curio.backend.app.datasets.application.auto_install.auto_install_node_output",
            lambda **kw: installs.append(kw) or {"status": "skipped"},
        )
        monkeypatch.setattr(
            "utk_curio.backend.app.execution.runtime_journal.record_execution",
            lambda *a, **kw: journal.append(a),
        )

        _month(client, pid)

        assert json.dumps(storage.read_spec(ukey, pid), sort_keys=True) == spec_before
        assert json.dumps(storage.read_manifest(ukey, pid), sort_keys=True) == manifest_before
        assert storage.spec_revision(ukey, pid) == revision_before
        assert sandbox.runs[0][1]["save_dataset"] is False
        assert installs == [] and journal == []
        assert db.session.query(DataflowRun).count() == 0

    def test_the_dashboard_payload_never_carries_a_viewers_output(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)

        _month(client, pid)
        payload = client.get(f"/api/projects/{pid}/dashboard")

        assert "art-grid-1" not in payload.get_data(as_text=True)


def _tried(client, project_id, period, address, **names):
    """A visitor's try of *period*, run to its end; its start's status."""
    resp = _run(client, project_id, {"grid": {"period": period}}, address=address, **names)
    if resp.status_code == 202:
        _wait(resp.get_json()["runId"])
    return resp.status_code


class TestLimits:
    def test_the_limiter_counts_each_forwarded_addresses_tries_on_its_own(self, client, user_and_token, sandbox, saved, monkeypatch):
        from utk_curio.backend.app.common.address_limiter import AddressLimiter
        from utk_curio.backend.app.runs import kept, viewer

        _, token = user_and_token
        pid = _create(client, token)
        monkeypatch.setattr(viewer, "_LIMITER", AddressLimiter(2, 100))

        statuses = [_tried(client, pid, period, "10.0.0.1") for period in ("Month", "Year", "Month")]
        other = _tried(client, pid, "Year", "10.0.0.2")

        assert statuses == [202, 202, 429]
        assert other == 202

    def test_opening_the_page_costs_the_address_nothing(self, client, user_and_token, sandbox, saved, monkeypatch):
        """A tile with no saved output runs with the saved values at each
        visit, the first making it and the rest getting it kept: only the
        values a visitor tries count against its address's budget."""
        from utk_curio.backend.app.common.address_limiter import AddressLimiter
        from utk_curio.backend.app.runs import kept, viewer

        _, token = user_and_token
        pid = _create(client, token)
        # No saved output, so each open starts a run.
        saved.clear()
        monkeypatch.setattr(viewer, "_LIMITER", AddressLimiter(1, 100))

        opens = [_tried(client, pid, "Date", "10.0.0.1") for _ in range(4)]
        tries = [_tried(client, pid, period, "10.0.0.1") for period in ("Month", "Year")]

        assert opens == [202, 202, 202, 202]
        assert tries == [202, 429]

    @pytest.mark.parametrize("proxy_hops", [0])
    def test_with_no_proxy_named_a_forwarded_address_is_not_believed(self, client, user_and_token, sandbox, saved, monkeypatch):
        """Without ``--proxy-hops`` anyone reaching the backend could write
        X-Forwarded-For, so a new address there is no new budget."""
        from utk_curio.backend.app.common.address_limiter import AddressLimiter
        from utk_curio.backend.app.runs import kept, viewer

        _, token = user_and_token
        pid = _create(client, token)
        monkeypatch.setattr(viewer, "_LIMITER", AddressLimiter(2, 100))

        statuses = [
            _tried(client, pid, period, f"10.0.0.{n}") for n, period in enumerate(("Month", "Year", "Month"), start=1)
        ]

        assert statuses == [202, 202, 429]

    def test_a_dashboard_runs_at_most_two_at_once(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)
        saved.clear()
        sandbox.hold = {"grid"}

        first = _run(client, pid, {"grid": {"period": "Date"}})
        second = _run(client, pid, {"grid": {"period": "Month"}})
        third = _run(client, pid, {"grid": {"period": "Year"}})

        assert (first.status_code, second.status_code) == (202, 202)
        assert third.status_code == 429, third.get_data(as_text=True)
        sandbox.release()
        _wait(first.get_json()["runId"])
        _wait(second.get_json()["runId"])

    def test_a_request_for_values_already_running_joins_that_run(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)
        sandbox.hold = {"grid"}

        first = _run(client, pid, {"grid": {"period": "Month"}}).get_json()
        assert sandbox.started.wait(timeout=10)
        second = _run(client, pid, {"grid": {"period": "Month"}}).get_json()

        assert second["runId"] == first["runId"] and second["joined"] is True
        assert second["token"] == first["token"]
        sandbox.release()
        _wait(first["runId"])
        assert len(sandbox.runs) == 1

    def test_the_owners_own_runs_still_start_while_viewers_run(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.runs import jobs

        _, token = user_and_token
        pid = _create(client, token)
        sandbox.hold = {"grid"}
        viewer_run = _run(client, pid, {"grid": {"period": "Month"}}).get_json()
        assert sandbox.started.wait(timeout=10)

        owner_run = client.post(f"/api/projects/{pid}/runs", data=json.dumps({}), headers=_auth(token))

        assert owner_run.status_code == 202, owner_run.get_data(as_text=True)
        sandbox.release()
        _wait(viewer_run["runId"])
        job = jobs.REGISTRY.get_job(owner_run.get_json()["id"])
        job.thread.join(timeout=30)

    def test_viewers_take_at_most_half_the_isolated_pool(self, monkeypatch):
        from utk_curio.common.exec_pool import exec_parallelism

        assert exec_parallelism({"CURIO_EXEC_PARALLELISM": "8"}) == 8
        assert exec_parallelism({"CURIO_EXEC_PARALLELISM": "nonsense"}) >= 2
        from utk_curio.backend.app.runs import kept, viewer

        assert 1 <= viewer.STEP_SLOTS <= max(1, exec_parallelism() // 2)


class TestFollowingAndReading:
    def test_a_run_is_followed_with_its_token_only(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token)
        body = _month(client, pid)
        stream = f"/api/projects/{pid}/dashboard/runs/{body['runId']}/stream"

        assert client.get(stream).status_code == 403
        assert client.get(stream, headers={TOKEN_HEADER: "not-it"}).status_code == 403
        other = _create(client, token, name="Another dashboard")
        assert client.get(
            f"/api/projects/{other}/dashboard/runs/{body['runId']}/stream", headers={TOKEN_HEADER: body["token"]},
        ).status_code == 404
        assert client.get(stream, headers={TOKEN_HEADER: body["token"]}).status_code == 200

    def test_an_output_is_read_in_its_own_session_and_only_on_its_dashboard(self, client, user_and_token, sandbox, saved, monkeypatch):
        from utk_curio.backend.app.api import routes as api_routes
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        _month(client, pid)
        entry = KeptStepOutput.query.filter_by(project_id=pid).one()
        asked = []

        class Stream:
            ok = True
            status_code = 200
            headers = {"Content-Type": "application/json"}

            def iter_content(self, chunk_size):
                yield b'{"dataType": "str", "data": "Month"}'

            def close(self):
                pass

        def sandbox_call(method, path, **kwargs):
            asked.append(kwargs["params"])
            return Stream()

        monkeypatch.setattr(api_routes, "_sandbox_call", sandbox_call)
        read = client.get(f"/api/projects/{pid}/dashboard/outputs/get?fileName={entry.output_path}")
        other = _create(client, token, name="Another dashboard")
        elsewhere = client.get(f"/api/projects/{other}/dashboard/outputs/get?fileName={entry.output_path}")
        unknown = client.get(f"/api/projects/{pid}/dashboard/outputs/get?fileName=someone-elses-artifact")

        assert read.status_code == 200 and read.get_json()["data"] == "Month"
        assert asked == [{"fileName": entry.output_path, "sessionId": entry.session_id}]
        assert entry.session_id.startswith("kept-") and entry.session_id != token
        assert (elsewhere.status_code, unknown.status_code) == (404, 404)

    def test_a_file_a_viewers_run_wrote_downloads_in_its_session_and_only_on_its_dashboard(
        self, client, user_and_token, sandbox, saved, monkeypatch,
    ):
        """A Data Export's file, asked by its output's id: the sandbox reads it
        in the kept session that made it, and the name it is saved under comes
        through."""
        from utk_curio.backend.app.api import routes as api_routes
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        _month(client, pid)
        entry = KeptStepOutput.query.filter_by(project_id=pid).one()
        asked = []

        class File:
            ok = True
            status_code = 200
            headers = {"Content-Type": "text/csv", "Content-Disposition": "attachment; filename=month.csv"}

            def iter_content(self, chunk_size):
                yield b"month\nJune\n"

            def close(self):
                pass

        def sandbox_call(method, path, **kwargs):
            asked.append((path, kwargs["params"]))
            return File()

        monkeypatch.setattr(api_routes, "_sandbox_call", sandbox_call)
        read = client.get(f"/api/projects/{pid}/dashboard/outputs/output-file?fileName={entry.output_path}")
        other = _create(client, token, name="Another dashboard")
        elsewhere = client.get(f"/api/projects/{other}/dashboard/outputs/output-file?fileName={entry.output_path}")

        assert read.status_code == 200, read.get_data(as_text=True)
        assert read.get_data() == b"month\nJune\n"
        assert read.headers["Content-Disposition"] == "attachment; filename=month.csv"
        assert asked == [("/output-file", {"fileName": entry.output_path, "sessionId": entry.session_id})]
        assert elsewhere.status_code == 404

    def test_the_run_token_may_be_sent_cross_origin(self, client, user_and_token):
        from utk_curio.backend.app import CORS_HEADERS

        _, token = user_and_token
        pid = _create(client, token)
        allowed = {name.strip().lower() for name in CORS_HEADERS["Access-Control-Allow-Headers"].split(",")}
        preflight = client.options(f"/api/projects/{pid}/dashboard/runs/x/stream", headers={
            "Origin": "http://localhost:8080", "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": TOKEN_HEADER.lower(),
        })

        assert TOKEN_HEADER.lower() in allowed
        assert preflight.status_code == 204
        assert TOKEN_HEADER.lower() in preflight.headers["Access-Control-Allow-Headers"].lower()


class TestKeys:
    def test_a_new_curio_version_or_package_or_dataset_changes_the_key(self, tmp_path, monkeypatch):
        import utk_curio
        from utk_curio.backend.app.runs import kept, viewer

        dataset = tmp_path / "trees.csv"
        dataset.write_text("a\n1\n")

        def key(**changes):
            fields = dict(packages="p1", node_type=CODE, engine="python", code="return 1", input_ref=None,
                          input_slots=None, datasets={"trees": kept._file_identity(str(dataset))})
            fields.update(changes)
            return kept.step_key(**fields)

        base = key()
        assert key() == base
        assert key(packages="p2") != base
        assert key(code="return 2") != base
        assert key(input_ref={"path": "saved-load-2", "dataType": "str"}) != base
        dataset.write_text("a\n1\n2\n")
        reimported = key()
        assert reimported != base, "re-importing a dataset under the same id kept the old key"
        monkeypatch.setattr(utk_curio, "__version__", "99.0.0")
        assert key() != reimported, "a new Curio version kept the old key"

    def test_a_step_keys_the_same_whichever_spelling_its_type_came_in(self):
        """The canvas posts a node's type with its version
        (``curio.builtin/python-computation@1``), and a saved dataflow may
        hold it without one, as the shipped examples do, or by its old name:
        an owner's play keys its step as a viewer's run of the step does."""
        from utk_curio.backend.app.runs import kept

        def key(node_type):
            return kept.step_key(packages="p1", node_type=node_type, engine="python", code="return 1",
                                 input_ref=None, input_slots=None, datasets={})

        assert key("curio.builtin/python-computation@1") == key("curio.builtin/python-computation")
        assert key("PYTHON_COMPUTATION") == key("curio.builtin/python-computation")
        assert key("curio.builtin/data-loading") != key("curio.builtin/python-computation")

    def test_an_owners_upgrade_runs_the_step_again(self, client, user_and_token, sandbox, saved, monkeypatch):
        import utk_curio

        _, token = user_and_token
        pid = _create(client, token)
        _month(client, pid)
        monkeypatch.setattr(utk_curio, "__version__", "99.0.0")

        _month(client, pid)

        assert len(sandbox.runs) == 2


def _kept_entry(pid, *, days=0, hours=0, size=100, private=False, used_days=None, made_by="viewer"):
    """A kept output of Grid on *pid*, made *days* and *hours* ago and last
    used *used_days* ago: its id and its session."""
    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
    from utk_curio.backend.extensions import db
    from utk_curio.common.kept_sessions import new_session_id

    now = naive_utc_now()
    entry = KeptStepOutput(
        project_id=pid, node_id="grid", step_key="k" * 64, session_id=new_session_id(),
        output=json.dumps({"path": "p", "dataType": "str"}), output_path="p",
        artifact_ids='["p"]', size_bytes=size, private_to="t" * 64 if private else None, made_by=made_by,
        created_at=now - timedelta(days=days, hours=hours),
        used_at=now - timedelta(days=used_days if used_days is not None else days, hours=hours),
    )
    db.session.add(entry)
    db.session.commit()
    return entry.id, entry.session_id


def _session_of(sandbox, node_id):
    """The session the fake sandbox's last run of *node_id* was given."""
    return [body["session_id"] for node, body in sandbox.runs if node == node_id][-1]


class TestKeptOutputsGo:
    def _entry(self, pid, **fields):
        return _kept_entry(pid, **fields)

    def test_an_output_goes_seven_days_after_it_was_made_and_a_tabs_own_after_an_hour(self, client, user_and_token, sandbox):
        from utk_curio.backend.app.runs import kept, viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        assert kept.KEPT_DAYS == 7
        fresh = self._entry(pid, days=6)
        old = self._entry(pid, days=8)
        # Counted from when it was made: a visit since does not keep it longer.
        old_used_today = self._entry(pid, days=8, used_days=0)
        tab_fresh = self._entry(pid, private=True)
        tab_old = self._entry(pid, private=True, hours=2)

        assert kept.prune() == 3

        left = {row.id for row in KeptStepOutput.query.all()}
        assert left == {fresh[0], tab_fresh[0]}
        assert sorted(sandbox.forgotten) == sorted([old[1], old_used_today[1], tab_old[1]])

    def test_a_visit_within_seven_days_gets_what_was_kept_and_one_after_them_runs_and_keeps_it_anew(
        self, client, user_and_token, sandbox, saved, monkeypatch,
    ):
        """What a run kept answers the same values until 7 days after it was
        made, and no longer, whether or not a sweep has run: at day 6 nothing
        runs and the kept output comes back; at day 8 the same values run
        again, and what that run makes is kept in its place."""
        from utk_curio.backend.app.runs import kept, viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        _month(client, pid)
        made = KeptStepOutput.query.filter_by(project_id=pid).one()
        made_at, made_session = made.created_at, made.session_id

        def visit(days: int) -> list:
            """The same values *days* days after the output was made: what each step answered."""
            monkeypatch.setattr(kept, "naive_utc_now", lambda: made_at + timedelta(days=days))
            body = _month(client, pid)
            return [
                (payload["nodeId"], payload["output"]["path"])
                for kind, payload in _events(client, pid, body["runId"], body["token"]) if kind == "step_finished"
            ]

        assert visit(6) == [("grid", "art-grid-1")]
        assert len(sandbox.runs) == 1, "a visit within the 7 days ran the step again"
        assert sandbox.forgotten == []

        assert visit(8) == [("grid", "art-grid-2")]
        assert len(sandbox.runs) == 2, "a visit past the 7 days did not run the step again"
        left = [row.output_path for row in KeptStepOutput.query.filter_by(project_id=pid).all()]
        assert left == ["art-grid-2"], f"what is kept now: {left!r}"
        assert sandbox.forgotten == [made_session]

    def test_what_a_first_visit_ran_for_a_tile_with_no_saved_output_serves_visits_for_seven_days(
        self, client, user_and_token, sandbox, saved, monkeypatch,
    ):
        """A tile with no saved output: the first visit runs its nodes and keeps
        what they made. A visit 6 days later gets that with nothing run; one 8
        days later runs them again and keeps the new output in its place
        (owner, 10-25)."""
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        saved.clear()

        def visit() -> list:
            """A visit with the saved values: what each step answered."""
            resp = _run(client, pid, {})
            assert resp.status_code == 202, resp.get_data(as_text=True)
            body = resp.get_json()
            _wait(body["runId"])
            return [
                (payload["nodeId"], payload["output"]["path"])
                for kind, payload in _events(client, pid, body["runId"], body["token"]) if kind == "step_finished"
            ]

        assert visit() == [("grid", "art-grid-1")]
        made = KeptStepOutput.query.filter_by(project_id=pid).one()
        made_at, made_session = made.created_at, made.session_id

        monkeypatch.setattr(kept, "naive_utc_now", lambda: made_at + timedelta(days=6))
        assert visit() == [("grid", "art-grid-1")]
        assert len(sandbox.runs) == 1, "a visit within the 7 days ran the step again"

        monkeypatch.setattr(kept, "naive_utc_now", lambda: made_at + timedelta(days=8))
        assert visit() == [("grid", "art-grid-2")]
        assert len(sandbox.runs) == 2, "a visit past the 7 days did not run the step again"
        left = [row.output_path for row in KeptStepOutput.query.filter_by(project_id=pid).all()]
        assert left == ["art-grid-2"], f"what is kept now: {left!r}"
        assert sandbox.forgotten == [made_session]

    def test_a_visit_shows_the_dataflows_last_result_however_old_it_is(
        self, client, user_and_token, sandbox, saved, monkeypatch,
    ):
        """guard: a visit reuses a node's last result as the owner's own runs
        do (``test_run_all_reuses_kept.py``), past the 7 days a visit's own
        result is kept."""
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput
        from utk_curio.backend.extensions import db

        _, token = user_and_token
        pid = _create(client, token)
        _month(client, pid)
        KeptStepOutput.query.filter_by(project_id=pid).update({"made_by": kept.MADE_BY_OWNER})
        db.session.commit()
        made_at = KeptStepOutput.query.filter_by(project_id=pid).one().created_at

        def runs_after_a_visit(days: int) -> int:
            monkeypatch.setattr(kept, "naive_utc_now", lambda: made_at + timedelta(days=days))
            _month(client, pid)
            return len(sandbox.runs)

        assert [runs_after_a_visit(days) for days in (6, 8, 400)] == [1, 1, 1]
        left = {row.output_path: row.made_by for row in KeptStepOutput.query.filter_by(project_id=pid)}
        assert left == {"art-grid-1": kept.MADE_BY_OWNER}

    def test_a_tabs_own_output_serves_its_tab_for_an_hour_whether_or_not_a_sweep_ran(
        self, client, user_and_token, sandbox,
    ):
        from utk_curio.backend.app.runs import kept, viewer

        _, token = user_and_token
        pid = _create(client, token)
        stale = self._entry(pid, private=True, hours=2)

        # Two hours old and not swept yet: its tab no longer gets it.
        assert kept.kept_output(pid, "k" * 64, "t" * 64) is None
        self._entry(pid, private=True)
        assert kept.kept_output(pid, "k" * 64, "t" * 64) is not None
        # The sweep takes the stale one only.
        assert kept.prune() == 1
        assert sandbox.forgotten == [stale[1]]

    def test_the_sweep_runs_a_minute_after_start_then_every_six_hours_and_never_under_testing(self, app, monkeypatch):
        """With no visit at all, what is past its time still goes on time."""
        from utk_curio.backend import config
        from utk_curio.backend.app.datasets.install import media_grants
        from utk_curio.backend.app.runs import kept, viewer

        monkeypatch.setattr(kept, "_prune_timer", None)
        kept.start_prune_scheduler(app)
        assert kept._prune_timer is None, "a sweep was scheduled under --testing"

        swept, done = [], []

        def prune(now=None):
            swept.append(now)
            done.append("kept outputs")
            return 0

        monkeypatch.setattr(kept, "prune", prune)
        monkeypatch.setattr(kept, "sweep_store_quietly", lambda: done.append("store"))
        monkeypatch.setattr(kept, "sweep_kept_media_quietly", lambda: done.append("runs' folders"))
        monkeypatch.setattr(kept, "sweep_tiles_quietly", lambda: done.append("map tiles"))
        monkeypatch.setattr(media_grants, "open_saved_outputs_quietly", lambda: done.append("saved outputs"))
        # The scheduler starts only outside the test rig. The flag also picks
        # the state folder (``curio_root``), so it is off only while the
        # scheduler starts.
        with monkeypatch.context() as starting:
            starting.setattr(config, "_is_testing", lambda: False)
            kept.start_prune_scheduler(app)
        first = kept._prune_timer
        try:
            assert first is not None and first.daemon and first.interval == 60
            first.cancel()
            first.function()
            assert swept == [None]
            assert done == ["kept outputs", "store", "runs' folders", "map tiles", "saved outputs"]
            assert kept._prune_timer.interval == kept.PRUNE_INTERVAL_HOURS * 3600 == 6 * 3600
        finally:
            kept._prune_timer.cancel()

    def test_a_dashboard_past_its_size_drops_the_least_recently_used(self, client, user_and_token, sandbox, monkeypatch):
        from utk_curio.backend.app.runs import kept, viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 250)
        stale = self._entry(pid, size=100, used_days=3)
        recent = self._entry(pid, size=100, used_days=1)
        newest = self._entry(pid, size=100, used_days=0)

        kept.prune()

        assert {row.id for row in KeptStepOutput.query.all()} == {recent[0], newest[0]}
        assert sandbox.forgotten == [stale[1]]

    def test_the_viewers_budget_never_evicts_the_owners_outputs(
        self, client, user_and_token, sandbox, monkeypatch,
    ):
        """Visitors trying values never evict what the owner's runs kept: the
        viewers' outputs past their budget drop their least recently used, and
        the owner's, though older still, stay (``test_owner_runs_kept`` pins
        that no budget evicts them at all)."""
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 250)
        owners = [self._entry(pid, size=100, used_days=5, made_by=kept.MADE_BY_OWNER) for _ in range(2)]
        stale = self._entry(pid, size=100, used_days=3)
        recent = self._entry(pid, size=100, used_days=1)
        newest = self._entry(pid, size=100, used_days=0)

        assert kept.prune() == 1

        left = {row.id for row in KeptStepOutput.query.all()}
        assert left == {owners[0][0], owners[1][0], recent[0], newest[0]}
        assert sandbox.forgotten == [stale[1]]

    def test_deleting_the_dataflow_forgets_its_outputs(self, client, user_and_token, sandbox):
        from utk_curio.backend.app.runs.models import KeptStepOutput

        _, token = user_and_token
        pid = _create(client, token)
        _, session = self._entry(pid)

        resp = client.delete(f"/api/projects/{pid}", headers=_auth(token))

        assert resp.status_code in (200, 204), resp.get_data(as_text=True)
        assert KeptStepOutput.query.filter_by(project_id=pid).count() == 0
        assert sandbox.forgotten == [session]


#: An Autark node that computes over its input: a step only a browser runs.
AUTARK = "curio.builtin/autk-grammar"
COMPUTE = json.dumps({"compute": [{
    "dataRef": "input_0", "attributes": {"v": "properties.count"},
    "outputColumnName": "doubled", "wgslFunction": ["return v * 2.0;"],
}]})
#: What a page sends of that node: one layer, as Autark hands it on.
LAYER = {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": []}, "layerName": "grid"}

#: What a page is told of a result that names what it may not hand on.
NAMES_OUTPUTS = "A page's result of a step must hold its layers, not name outputs."


def _raster_of(name):
    """A Python node's raster as an Autark node hands it on: by the output it
    was read from, *name*, and its part there."""
    return {"dataType": "raster", "data": "dem.tif", "artifact": name, "part": 1, "layerName": "input_1"}


def _with_a_layer(layer):
    """What a page sends of a step that hands on LAYER and *layer*."""
    return {"dataType": "outputs", "data": [LAYER, layer]}


def _grid():
    """Grid, pinned with its own Period, which its code reads."""
    return {"id": "grid", "type": CODE, "content": "# node grid\nreturn [!! period !!]", "dashboardPinned": True,
            "metadata": {"widgets": [_period()]}}


def _gpu_nodes():
    """Grid, pinned with its Period, then the GPU step the page runs, then
    After, which the chart reads."""
    return [
        _grid(),
        {"id": "gpu", "type": AUTARK, "content": COMPUTE},
        {"id": "after", "type": CODE, "content": "# node after\nreturn input_0"},
        {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True},
    ]


GPU_EDGES = [
    {"id": "grid-gpu", "source": "grid", "target": "gpu"},
    {"id": "gpu-after", "source": "gpu", "target": "after"},
    {"id": "after-chart", "source": "after", "target": "chart"},
]


def _keep_step(client, project_id, run_id, token, node_id="gpu", value=None):
    return client.post(
        f"/api/projects/{project_id}/dashboard/runs/{run_id}/steps/{node_id}",
        data=json.dumps({"value": LAYER if value is None else value}),
        headers={"Content-Type": "application/json", TOKEN_HEADER: token},
    )


def _on_the_page(client, project_id, browser_outputs, token, values=None, **names):
    headers = {"Content-Type": "application/json", "X-Forwarded-For": "10.0.0.1"}
    if token:
        headers[TOKEN_HEADER] = token
    return client.post(
        f"/api/projects/{project_id}/dashboard/runs",
        data=json.dumps({
            "values": values or {"grid": {"period": "Month"}}, "browserOutputs": browser_outputs, **names,
        }),
        headers=headers,
    )


class TestControlsFedByAnotherNode:
    """Grid, a code node pinned for its Period, picks from what Walls makes, a
    step only a browser runs. Walls' output is saved with the dataflow and not
    in the page, whose tiles draw none of it."""

    NODES = [
        {"id": "city", "type": CODE, "content": "# node city\nreturn 1"},
        {"id": "walls", "type": AUTARK, "content": COMPUTE},
        _grid(),
        {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True},
    ]
    EDGES = [
        {"id": "city-walls", "source": "city", "target": "walls", "targetHandle": "in"},
        {"id": "walls-grid", "source": "walls", "target": "grid", "targetHandle": "in"},
        {"id": "grid-chart", "source": "grid", "target": "chart", "targetHandle": "in"},
    ]

    @staticmethod
    def _saves(saved, *node_ids):
        from utk_curio.backend.app.projects.schemas import OutputRef

        saved[:] = [OutputRef(node_id=node_id, filename=f"saved-{node_id}", data_type="dict") for node_id in node_ids]

    def test_a_change_runs_the_node_alone_on_the_saved_output_and_asks_the_page_for_no_step(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.runs import viewer

        _, token = user_and_token
        pid = _create(client, token, self.NODES, self.EDGES)
        self._saves(saved, "city", "walls", "grid")

        started = _month(client, pid)

        assert started["nodeIds"] == ["grid"] and viewer._RUNS[started["runId"]]["browserSteps"] == []
        [(node, body)] = sandbox.runs
        assert node == "grid" and "saved-walls" in json.dumps(body)

    def test_the_page_opens_with_no_run_where_that_output_alone_is_not_saved(self, client, user_and_token, sandbox, saved):
        _, token = user_and_token
        pid = _create(client, token, self.NODES, self.EDGES)
        self._saves(saved, "grid")

        resp = _run(client, pid)

        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["runId"] is None and sandbox.runs == []

    def test_a_step_left_to_the_page_gets_what_only_the_controls_brought(self, client, user_and_token, sandbox, saved):
        """Walls reads City too, which reaches the page's tiles through the
        controls alone. So the page lacks City's saved output: the run makes it
        for the page, and Walls after the change of a control above it."""
        _, token = user_and_token
        nodes = [
            {"id": "day", "type": CODE, "content": "# node day\nreturn [!! day !!]", "dashboardPinned": True,
             "metadata": {"widgets": [_day()]}},
            {**self.NODES[0]},
            self.NODES[1],
            self.NODES[2],
            {"id": "map", "type": CHART, "content": "{}", "dashboardPinned": True},
        ]
        edges = [
            {"id": "day-walls", "source": "day", "target": "walls", "targetHandle": "in"},
            {"id": "city-walls", "source": "city", "target": "walls", "targetHandle": "in_1"},
            {"id": "city-grid", "source": "city", "target": "grid", "targetHandle": "in"},
            {"id": "walls-map", "source": "walls", "target": "map", "targetHandle": "in"},
        ]
        pid = _create(client, token, nodes, edges)
        self._saves(saved, "day", "city", "walls")

        started = _run(client, pid, {"day": {"day": "2027-06-21"}})
        assert started.status_code == 202, started.get_data(as_text=True)
        body = started.get_json()
        _wait(body["runId"])

        assert sorted(node for node, _ in sandbox.runs) == ["city", "day"]
        steps = {p["nodeId"]: p["status"] for k, p in _events(client, pid, body["runId"], body["token"]) if k == "step_finished"}
        assert steps == {"day": "ok", "city": "ok", "walls": "browser"}


class TestTheStepsLeftToThePage:
    """A step only a browser runs is the page's: the run ends asking for it,
    the page sends what it made, and its next start runs the steps below on
    that, all of it kept for that page alone."""

    @pytest.fixture()
    def gpu(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.projects.schemas import OutputRef

        _, token = user_and_token
        saved[:] = [OutputRef(node_id="after", filename="saved-after", data_type="str")]
        return _create(client, token, nodes=_gpu_nodes(), edges=GPU_EDGES)

    def test_the_run_ends_asking_the_page_for_its_step(self, client, gpu, sandbox):
        from utk_curio.backend.app.runs import kept, viewer

        started = _month(client, gpu)
        events = _events(client, gpu, started["runId"], started["token"])

        steps = {payload["nodeId"]: payload["status"] for kind, payload in events if kind == "step_finished"}
        assert steps == {"grid": "ok", "gpu": "browser", "after": "waiting"}
        assert events[-1][0] == "run_finished" and events[-1][1]["status"] == "needs_canvas"
        assert [node for node, _body in sandbox.runs] == ["grid"]
        assert viewer._RUNS[started["runId"]]["browserSteps"] == ["gpu"]

    def test_what_the_page_sends_is_kept_for_it_alone(self, client, gpu, sandbox):
        from utk_curio.backend.app.runs import kept, viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        started = _month(client, gpu)
        sent = _keep_step(client, gpu, started["runId"], started["token"])

        assert sent.status_code == 200, sent.get_data(as_text=True)
        output = sent.get_json()["output"]
        assert output == {"path": "page-1", "dataType": "dict"}
        # Written to the sandbox as it came, in a dashboard session of its own.
        assert sandbox.stored[0]["value"] == LAYER
        entry = KeptStepOutput.query.filter_by(project_id=gpu, output_path="page-1").one()
        assert entry.node_id == "gpu"
        assert entry.private_to == kept.digest(started["token"])
        # Read with no token, as another page would, it is not found.
        assert client.get(f"/api/projects/{gpu}/dashboard/outputs/get?fileName=page-1").status_code == 404

    def test_a_result_the_sandbox_takes_35_s_to_store_is_kept(self, client, gpu, sandbox):
        """On a loaded runner (run 42237534188, 11-06 15:11) the sandbox took 20
        to 35 s to store each GPU step's result of a Crown Heights dashboard,
        and the backend gave each store 30 s: the slowest were lost, and their
        page ended its run. A page's result gets the time the canvas's
        results get (``/storeOutput``)."""
        from utk_curio.backend.app.runs.models import KeptStepOutput

        sandbox.store_takes_s = 35
        started = _month(client, gpu)
        sent = _keep_step(client, gpu, started["runId"], started["token"])

        assert sent.status_code == 200, sent.get_data(as_text=True)
        path = sent.get_json()["output"]["path"]
        assert KeptStepOutput.query.filter_by(project_id=gpu, output_path=path).count() == 1

    def test_a_store_that_runs_out_of_time_answers_the_sandboxs_status_and_words(self, client, gpu, sandbox):
        """The page puts a failed keep's ``error`` on the node, so it carries
        the sandbox's words, under the sandbox's 504 rather than a 500."""
        from utk_curio.backend.app.runs.models import KeptStepOutput

        sandbox.store_takes_s = 10 ** 6
        started = _month(client, gpu)
        sent = _keep_step(client, gpu, started["runId"], started["token"])

        assert sent.status_code == 504, sent.get_data(as_text=True)
        assert sent.get_json()["error"].startswith("The sandbox did not respond within")
        # Nothing is kept for the page's step (the run keeps Grid's own output).
        assert KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").count() == 0

    def test_a_result_the_store_could_not_write_now_is_refused_503_in_the_stores_words(self, client, gpu, sandbox):
        """The store answers 503 in its own words when it could not write
        the result's table now, out of room or for an input or output error
        (the sandbox's ``api._not_written_now``): the page is told so under
        503, in those words, no output is kept for its step, and what the
        store made of it is forgotten."""
        from utk_curio.backend.app.runs.models import KeptStepOutput

        said = "This node's output could not be written now: No space left on device"
        sandbox.store_answer = Reply({"error": said}, 503)
        started = _month(client, gpu)
        sent = _keep_step(client, gpu, started["runId"], started["token"])

        assert (sent.status_code, sent.get_json()) == (503, {"error": said})
        assert KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").count() == 0
        assert sandbox.stored and sandbox.stored[0]["sessionId"] in sandbox.forgotten

    def test_a_result_the_store_refuses_as_nested_too_deep_is_refused_422_in_the_stores_words(
        self, client, gpu, sandbox,
    ):
        """The store answers 400 in its own words when it refuses the result
        itself, nested deeper than it writes (the sandbox's
        ``/artifact-sessions/store``): the page is told so under 422, as a
        result of another shape is, in those words, which say the result
        could not be kept, no output is kept for its step, and what the
        store made of it is forgotten."""
        from utk_curio.backend.app.runs.models import KeptStepOutput

        said = "the value is nested too deep to write as JSON"
        sandbox.store_answer = Reply({"error": said}, 400)
        started = _month(client, gpu)
        sent = _keep_step(client, gpu, started["runId"], started["token"])

        assert (sent.status_code, sent.get_json()) == (
            422, {"error": f"The page's result could not be kept: {said}."},
        )
        assert KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").count() == 0
        assert sandbox.stored and sandbox.stored[0]["sessionId"] in sandbox.forgotten

    @pytest.mark.parametrize("answer", [
        pytest.param(Reply({"error": "the rows could not be stored"}, 500), id="500-in-words"),
        pytest.param(PageReply(500), id="500-a-page"),
        pytest.param(Reply({}, 503), id="503-without-words"),
        pytest.param(Reply({"output": {}}, 200), id="200-without-an-output"),
    ])
    def test_a_result_the_store_could_not_keep_otherwise_is_refused_502(self, client, gpu, sandbox, answer):
        """A store that fails otherwise, with another status or with a 503
        that carries none of its words, is answered 502 in the dashboard's
        own words, no output is kept for the page's step, and what the store
        made of it is forgotten."""
        from utk_curio.backend.app.runs.models import KeptStepOutput

        sandbox.store_answer = answer
        started = _month(client, gpu)
        sent = _keep_step(client, gpu, started["runId"], started["token"])

        assert (sent.status_code, sent.get_json()) == (
            502, {"error": "The page's result could not be kept; change the control to run again."},
        )
        assert KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").count() == 0
        assert sandbox.stored and sandbox.stored[0]["sessionId"] in sandbox.forgotten

    def test_a_pages_result_alone_over_the_dashboards_budget_is_not_kept(self, client, gpu, sandbox, monkeypatch):
        """A page's result whose size alone is more than the dashboard keeps
        of its viewers' outputs (``MAX_KEPT_BYTES``) is not kept: the page
        is told so, under 413, and its session goes."""
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        started = _month(client, gpu)
        monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 99)
        sent = _keep_step(client, gpu, started["runId"], started["token"])

        assert sent.status_code == 413, sent.get_data(as_text=True)
        assert KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").count() == 0
        assert sandbox.stored and sandbox.stored[0]["sessionId"] in sandbox.forgotten

    def test_a_page_sends_only_what_its_run_left_to_it(self, client, gpu, sandbox, monkeypatch):
        from utk_curio.backend.app.runs import kept, viewer

        started = _month(client, gpu)
        run_id, token = started["runId"], started["token"]

        assert _keep_step(client, gpu, run_id, "another-token").status_code == 403
        assert _keep_step(client, gpu, run_id, token, node_id="grid").status_code == 409
        for wrong in (
            {"dataType": "str", "data": "x"}, {"dataType": "geodataframe"}, ["not", "an", "object"],
            {"dataType": "raster"}, {"dataType": "raster", "data": "dem.tif"},
        ):
            assert _keep_step(client, gpu, run_id, token, value=wrong).status_code == 422, wrong
        monkeypatch.setattr(viewer, "MAX_TAB_RESULT_BYTES", 10)
        assert _keep_step(client, gpu, run_id, token).status_code == 413
        assert sandbox.stored == []

    def test_a_page_hands_on_its_layers_and_never_names_an_output(self, client, gpu, sandbox):
        """The steps below read the page's result in a kept session, which
        reads what any kept run made, and the sandbox reads each output a
        result of several names (``worker._expand_outputs_wrapper``)."""
        started = _month(client, gpu)
        run_id, token = started["runId"], started["token"]
        layers = {"dataType": "outputs", "data": [LAYER, {**LAYER, "layerName": "roads"}]}

        assert _keep_step(client, gpu, run_id, token, value=layers).status_code == 200
        for named in (
            {"dataType": "outputs", "data": [LAYER, {"path": "1700000000000_deadbeef", "dataType": "dataframe"}]},
            {"dataType": "outputs", "data": ["1700000000000_deadbeef"]},
        ):
            assert _keep_step(client, gpu, run_id, token, value=named).status_code == 422, named
        assert [stored["value"] for stored in sandbox.stored] == [layers]

    def test_a_page_hands_on_the_raster_its_step_made(self, client, gpu, sandbox):
        """A step that gives cells, such as the shade on open ground, hands on
        one raster, which holds them. It is kept as it came, for this page
        alone, as rows are, and one that names an output too is refused as a
        layer that does."""
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        grid = {"crs": "EPSG:32618", "width": 1, "height": 1, "originX": 0, "originY": 3, "resX": 3, "resY": -3}
        cells = {"type": "FeatureCollection", "features": [], "grid": grid}
        raster = {"dataType": "raster", "data": cells, "layerName": "shade"}
        started = _month(client, gpu)
        run_id, token = started["runId"], started["token"]
        sent = _keep_step(client, gpu, run_id, token, value=raster)

        assert sent.status_code == 200, sent.get_data(as_text=True)
        assert [stored["value"] for stored in sandbox.stored] == [raster]
        entry = KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").one()
        assert entry.private_to == kept.digest(token)
        named = _keep_step(client, gpu, run_id, token, value={**raster, "path": "1700000000000_deadbeef"})
        assert (named.status_code, named.get_json()["error"]) == (422, NAMES_OUTPUTS)
        assert len(sandbox.stored) == 1

    def test_a_pages_result_holds_its_layers_not_a_python_raster(self, client, gpu, sandbox):
        """A Python node's raster in a page's result, itself or in an
        ``outputs`` envelope, gets the words a result that names an output
        gets."""
        started = _month(client, gpu)
        run_id, token = started["runId"], started["token"]
        raster = {"dataType": "raster", "data": "dem.tif", "artifact": "1700000000000_deadbeef", "part": 1}

        for held in (
            {"dataType": "outputs", "data": [LAYER, raster]},
            {"dataType": "outputs", "data": [LAYER, {"dataType": "outputs", "data": [raster]}]},
        ):
            sent = _keep_step(client, gpu, run_id, token, value=held)
            assert sent.status_code == 422, held
            assert sent.get_json()["error"] == "A page's result of a step must hold its layers, not name outputs."
        assert sandbox.stored == []

    @pytest.mark.parametrize("alone", [False, True], ids=["beside-a-layer", "alone"])
    def test_a_page_hands_on_a_raster_of_the_node_that_feeds_its_step_by_its_name(self, client, gpu, sandbox, alone):
        """As the step hands it on on the canvas: the maps below ask for the
        raster by the output it was read from. The result is kept as it came,
        for this page alone, as any other is."""
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        started = _month(client, gpu)
        value = _raster_of("art-grid-1") if alone else _with_a_layer(_raster_of("art-grid-1"))
        sent = _keep_step(client, gpu, started["runId"], started["token"], value=value)

        assert sent.status_code == 200, sent.get_data(as_text=True)
        assert [stored["value"] for stored in sandbox.stored] == [value]
        entry = KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").one()
        assert entry.private_to == kept.digest(started["token"])

    def test_a_pages_result_keeps_a_raster_that_holds_no_data(self, client, gpu, sandbox):
        """As the step hands on an output that is one raster: the name alone,
        which opens nothing itself, so the result is kept whatever it names."""
        started = _month(client, gpu)
        value = _with_a_layer({"dataType": "raster", "artifact": "1700000000000_deadbeef", "layerName": "input_1"})

        sent = _keep_step(client, gpu, started["runId"], started["token"], value=value)

        assert sent.status_code == 200, sent.get_data(as_text=True)
        assert [stored["value"] for stored in sandbox.stored] == [value]

    def test_a_page_hands_on_no_raster_of_a_node_that_does_not_feed_its_step(
        self, client, user_and_token, gpu, sandbox,
    ):
        """An output of a node below the step, one another dataflow holds, one
        a run made for another page and one nobody holds: none is a raster of
        the node that feeds the step, as this page reads it, so nothing is
        kept."""
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        other = _create(client, user_and_token[1], nodes=_gpu_nodes(), edges=GPU_EDGES, name="Another dashboard")
        _kept_entry(other)
        assert KeptStepOutput.query.filter_by(project_id=other, node_id="grid").one().output_path == "p"
        tiles.keep(tiles.Sandbox(), gpu, tiles.Output("art-after"), node_id="after")
        tiles.keep(
            tiles.Sandbox(), gpu, tiles.Output("art-other-page"),
            node_id="grid", private_to=kept.digest("another-token"),
        )
        started = _month(client, gpu)

        def sent(name):
            return _keep_step(
                client, gpu, started["runId"], started["token"], value=_with_a_layer(_raster_of(name)),
            )

        assert sent("art-grid-1").status_code == 200
        for name in ("art-after", "p", "art-other-page", "1700000000000_deadbeef"):
            answer = sent(name)
            assert (answer.status_code, answer.get_json()["error"]) == (422, NAMES_OUTPUTS), name
        assert len(sandbox.stored) == 1
        assert KeptStepOutput.query.filter_by(project_id=gpu, node_id="gpu").count() == 1

    @pytest.mark.parametrize("hidden", [
        {"dataType": "outputs", "data": [_raster_of("art-grid-1")]},
        {"dataType": "list", "data": [_raster_of("art-grid-1")]},
        {**_raster_of("art-grid-1"), "path": "art-grid-1"},
        {**_raster_of("art-grid-1"), "part": "1"},
        {**_raster_of("art-grid-1"), "part": -1},
        {**_raster_of("art-grid-1"), "artifact": " "},
    ], ids=["in-several", "in-a-list", "as-an-output", "a-part-in-words", "a-part-before-the-first", "with-no-name"])
    def test_a_page_hands_on_a_rasters_name_as_a_layer_itself_and_no_other_way(self, client, gpu, sandbox, hidden):
        started = _month(client, gpu)
        run_id, token = started["runId"], started["token"]
        plain = _with_a_layer(_raster_of("art-grid-1"))

        assert _keep_step(client, gpu, run_id, token, value=plain).status_code == 200
        answer = _keep_step(client, gpu, run_id, token, value=_with_a_layer(hidden))
        assert (answer.status_code, answer.get_json()["error"]) == (422, NAMES_OUTPUTS)
        assert [stored["value"] for stored in sandbox.stored] == [plain]

    def test_a_raster_the_step_above_left_out_is_kept_for_the_page_that_names_it(
        self, client, user_and_token, sandbox, saved,
    ):
        """Two Autark steps in a row: the page sends the first's layer alone,
        then names the raster in what the second made. It is still a raster of
        the node that feeds them both, so it is kept, and read by this page
        alone."""
        from utk_curio.backend.app.projects.schemas import OutputRef
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        saved[:] = [OutputRef(node_id="after", filename="saved-after", data_type="str")]
        pid = _create(
            client, user_and_token[1], nodes=[*_gpu_nodes(), {"id": "again", "type": AUTARK, "content": COMPUTE}],
            edges=[
                {"id": "grid-gpu", "source": "grid", "target": "gpu"},
                {"id": "gpu-again", "source": "gpu", "target": "again"},
                {"id": "again-after", "source": "again", "target": "after"},
                {"id": "after-chart", "source": "after", "target": "chart"},
            ],
        )
        first = _month(client, pid)
        page = _keep_step(client, pid, first["runId"], first["token"]).get_json()["output"]["path"]
        second = _on_the_page(client, pid, {"gpu": page}, first["token"])
        assert second.status_code == 202, second.get_data(as_text=True)
        second = second.get_json()
        _wait(second["runId"])

        value = _with_a_layer(_raster_of("art-grid-1"))
        sent = _keep_step(client, pid, second["runId"], second["token"], node_id="again", value=value)

        assert sent.status_code == 200, sent.get_data(as_text=True)
        assert [stored["value"] for stored in sandbox.stored] == [LAYER, value]
        entry = KeptStepOutput.query.filter_by(project_id=pid, node_id="again").one()
        assert entry.private_to == kept.digest(first["token"])
        unread = client.get(f"/api/projects/{pid}/dashboard/outputs/get?fileName={entry.output_path}")
        assert unread.status_code == 404

    def test_the_next_start_runs_the_steps_below_on_what_the_page_sent(self, client, gpu, sandbox):
        from utk_curio.backend.app.runs import kept, viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        first = _month(client, gpu)
        page = _keep_step(client, gpu, first["runId"], first["token"]).get_json()["output"]["path"]

        resp = _on_the_page(client, gpu, {"gpu": page}, first["token"])
        assert resp.status_code == 202, resp.get_data(as_text=True)
        second = resp.get_json()
        _wait(second["runId"])

        assert second["token"] == first["token"]
        events = _events(client, gpu, second["runId"], second["token"])
        steps = {payload["nodeId"]: payload["status"] for kind, payload in events if kind == "step_finished"}
        # The page's result stands in for the GPU step, which no longer runs.
        assert steps["after"] == "ok" and "gpu" not in steps
        assert steps.get("grid", "ok") == "ok"
        assert events[-1][1]["status"] == "succeeded"
        # Grid ran in the first run only; After ran on the page's result.
        assert [node for node, _body in sandbox.runs] == ["grid", "after"]
        assert page in json.dumps(sandbox.runs[1][1])
        after = KeptStepOutput.query.filter_by(project_id=gpu, node_id="after").one()
        assert after.private_to == kept.digest(first["token"])

    def test_what_is_made_from_a_pages_result_gets_no_media_links(self, client, gpu, sandbox):
        """The server cannot check what a page sends, so rows made from it
        could name any of the owner's files: the dashboard links none of
        them, with the run's token or without."""
        from utk_curio.backend.app.runs.models import KeptStepOutput

        first = _month(client, gpu)
        page = _keep_step(client, gpu, first["runId"], first["token"]).get_json()["output"]["path"]
        resp = _on_the_page(client, gpu, {"gpu": page}, first["token"])
        assert resp.status_code == 202, resp.get_data(as_text=True)
        _wait(resp.get_json()["runId"])
        after = KeptStepOutput.query.filter_by(project_id=gpu, node_id="after").one()
        asked = json.dumps({
            "fileName": after.output_path, "files": [{"datasetId": SURVEY, "fileId": "0" * 16, "kept": None}],
        })

        for headers in ({}, {TOKEN_HEADER: first["token"]}):
            res = client.post(f"/api/projects/{gpu}/dashboard/media", data=asked,
                              headers={"Content-Type": "application/json", **headers})
            assert res.status_code == 404, (headers, res.get_data(as_text=True))

    def test_another_page_runs_its_own_step_and_cannot_name_the_first_ones(self, client, gpu, sandbox):
        first = _month(client, gpu)
        page = _keep_step(client, gpu, first["runId"], first["token"]).get_json()["output"]["path"]
        second = _month(client, gpu)

        # The shared step came back kept; the browser's step is the new page's to run.
        assert second["token"] != first["token"]
        events = _events(client, gpu, second["runId"], second["token"])
        steps = {payload["nodeId"]: payload["status"] for kind, payload in events if kind == "step_finished"}
        assert steps == {"grid": "ok", "gpu": "browser", "after": "waiting"}
        assert [node for node, _body in sandbox.runs] == ["grid"]
        assert _on_the_page(client, gpu, {"gpu": page}, second["token"]).status_code == 404
        assert _on_the_page(client, gpu, {"gpu": page}, None).status_code == 403

    def test_the_start_that_goes_on_from_the_page_costs_nothing_once(self, client, gpu, sandbox, monkeypatch):
        """The run that left the step to the page was counted; the start the
        page makes with its result is not, but a page that sends results again
        pays for each start that follows."""
        from utk_curio.backend.app.common.address_limiter import AddressLimiter
        from utk_curio.backend.app.runs import kept, viewer

        monkeypatch.setattr(viewer, "_LIMITER", AddressLimiter(1, 100))
        first = _month(client, gpu)
        run_id, token = first["runId"], first["token"]

        page = _keep_step(client, gpu, run_id, token).get_json()["output"]["path"]
        goes_on = _on_the_page(client, gpu, {"gpu": page}, token)
        assert goes_on.status_code == 202, goes_on.get_data(as_text=True)
        _wait(goes_on.get_json()["runId"])

        again = _keep_step(client, gpu, run_id, token, value={**LAYER, "layerName": "again"})
        assert again.status_code == 200, again.get_data(as_text=True)
        resp = _on_the_page(client, gpu, {"gpu": again.get_json()["output"]["path"]}, token)
        assert resp.status_code == 429, resp.get_data(as_text=True)


#: Two scenarios of two GPU steps each, as the Crown Heights shadow dashboard
#: has them: the page runs all four side by side on Grid, none below another.
FOUR_GPU = ("gpu-a1", "gpu-a2", "gpu-b1", "gpu-b2")


def _four_gpu_nodes():
    """Grid, pinned with its Period; under it scenario A's two GPU steps and
    scenario B's two; then each scenario's After, which reads its own two and a
    chart reads."""
    return [
        _grid(),
        *({"id": node_id, "type": AUTARK, "content": COMPUTE} for node_id in FOUR_GPU),
        {"id": "after-a", "type": CODE, "content": "# node after-a\nreturn [input_0, input_1]"},
        {"id": "after-b", "type": CODE, "content": "# node after-b\nreturn [input_0, input_1]"},
        {"id": "chart-a", "type": CHART, "content": "{}", "dashboardPinned": True},
        {"id": "chart-b", "type": CHART, "content": "{}", "dashboardPinned": True},
    ]


FOUR_GPU_EDGES = [
    *({"id": f"grid-{node_id}", "source": "grid", "target": node_id} for node_id in FOUR_GPU),
    {"id": "gpu-a1-after-a", "source": "gpu-a1", "target": "after-a", "targetHandle": "in"},
    {"id": "gpu-a2-after-a", "source": "gpu-a2", "target": "after-a", "targetHandle": "in_1"},
    {"id": "gpu-b1-after-b", "source": "gpu-b1", "target": "after-b", "targetHandle": "in"},
    {"id": "gpu-b2-after-b", "source": "gpu-b2", "target": "after-b", "targetHandle": "in_1"},
    {"id": "after-a-chart-a", "source": "after-a", "target": "chart-a"},
    {"id": "after-b-chart-b", "source": "after-b", "target": "chart-b"},
]


class TestFourStepsLeftToThePage:
    """Four steps only a browser runs, two to a scenario: the run asks the
    page for all four at once, the page sends each one's result as its step
    finishes, and a step below them runs once the page's start names both of
    its own."""

    @pytest.fixture()
    def four(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.projects.schemas import OutputRef

        _, token = user_and_token
        saved[:] = [
            OutputRef(node_id=node_id, filename=f"saved-{node_id}", data_type="str")
            for node_id in ("after-a", "after-b")
        ]
        return _create(client, token, nodes=_four_gpu_nodes(), edges=FOUR_GPU_EDGES)

    @staticmethod
    def _send(client, project_id, started, order):
        """The page sends what it made of each step in *order*, as each one
        finishes: ``{nodeId: the output it was kept as}``."""
        pages = {}
        for node_id in order:
            sent = _keep_step(
                client, project_id, started["runId"], started["token"],
                node_id=node_id, value={**LAYER, "layerName": node_id},
            )
            assert sent.status_code == 200, sent.get_data(as_text=True)
            pages[node_id] = sent.get_json()["output"]["path"]
        return pages

    def test_the_run_ends_asking_the_page_for_all_four_at_once(self, client, four, sandbox):
        from utk_curio.backend.app.runs import viewer

        started = _month(client, four)
        events = _events(client, four, started["runId"], started["token"])

        steps = {payload["nodeId"]: payload["status"] for kind, payload in events if kind == "step_finished"}
        assert steps == {
            "grid": "ok", **{node_id: "browser" for node_id in FOUR_GPU},
            "after-a": "waiting", "after-b": "waiting",
        }
        assert events[-1][0] == "run_finished" and events[-1][1]["status"] == "needs_canvas"
        assert [node for node, _body in sandbox.runs] == ["grid"]
        assert sorted(viewer._RUNS[started["runId"]]["browserSteps"]) == sorted(FOUR_GPU)

    def test_the_page_sends_each_steps_result_in_whatever_order_they_finish(self, client, four, sandbox):
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        started = _month(client, four)
        order = ["gpu-b2", "gpu-a1", "gpu-b1", "gpu-a2"]

        pages = self._send(client, four, started, order)

        # Each written to the sandbox as it came, and kept as that step's, for this page alone.
        assert [stored["value"]["layerName"] for stored in sandbox.stored] == order
        assert len(set(pages.values())) == len(FOUR_GPU)
        for node_id, path in pages.items():
            entry = KeptStepOutput.query.filter_by(project_id=four, output_path=path).one()
            assert entry.node_id == node_id
            assert entry.private_to == kept.digest(started["token"])

    def test_the_next_start_naming_all_four_runs_each_scenarios_step_on_its_own_two(self, client, four, sandbox):
        from utk_curio.backend.app.runs import kept, viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        first = _month(client, four)
        pages = self._send(client, four, first, ["gpu-b2", "gpu-a1", "gpu-b1", "gpu-a2"])

        resp = _on_the_page(client, four, pages, first["token"])
        assert resp.status_code == 202, resp.get_data(as_text=True)
        second = resp.get_json()
        _wait(second["runId"])

        assert second["token"] == first["token"]
        events = _events(client, four, second["runId"], second["token"])
        steps = {payload["nodeId"]: payload["status"] for kind, payload in events if kind == "step_finished"}
        # The page's results stand in for the four GPU steps, which no longer run.
        assert steps["after-a"] == "ok" and steps["after-b"] == "ok"
        assert not set(FOUR_GPU) & set(steps)
        assert steps.get("grid", "ok") == "ok"
        assert events[-1][1]["status"] == "succeeded"
        assert viewer._RUNS[second["runId"]]["browserSteps"] == []
        # Grid ran in the first run only; each scenario's After ran once, in either order.
        ran = [node for node, _body in sandbox.runs]
        assert ran[0] == "grid" and sorted(ran[1:]) == ["after-a", "after-b"]
        # Each read its own scenario's two results, on the circles they are wired to.
        bodies = dict(sandbox.runs)
        for after, pair in (("after-a", ("gpu-a1", "gpu-a2")), ("after-b", ("gpu-b1", "gpu-b2"))):
            body = bodies[after]
            assert body["dataType"] == "outputs", body
            assert [ref["path"] for ref in body["file_path"]] == [pages[node_id] for node_id in pair], body
            assert body["input_slots"] == [0, 1], body
            entry = KeptStepOutput.query.filter_by(project_id=four, node_id=after).one()
            assert entry.private_to == kept.digest(first["token"])

    def test_a_next_start_missing_one_leaves_the_steps_below_it_waiting(self, client, four, sandbox):
        from utk_curio.backend.app.runs import viewer

        first = _month(client, four)
        # The page could not make scenario B's second step: it names the other three.
        pages = self._send(client, four, first, ["gpu-a1", "gpu-a2", "gpu-b1"])

        resp = _on_the_page(client, four, pages, first["token"])
        assert resp.status_code == 202, resp.get_data(as_text=True)
        second = resp.get_json()
        _wait(second["runId"])

        events = _events(client, four, second["runId"], second["token"])
        steps = {payload["nodeId"]: payload["status"] for kind, payload in events if kind == "step_finished"}
        # Scenario B's After keeps waiting, and the run asks the page for the missing step again.
        assert steps["gpu-b2"] == "browser" and steps["after-b"] == "waiting"
        assert events[-1][1]["status"] == "needs_canvas"
        assert viewer._RUNS[second["runId"]]["browserSteps"] == ["gpu-b2"]
        # Scenario A's After has both of its own and runs; After B never ran.
        assert steps["after-a"] == "ok"
        assert not {"gpu-a1", "gpu-a2", "gpu-b1"} & set(steps)
        assert [node for node, _body in sandbox.runs] == ["grid", "after-a"]


def _tile_on_gpu_nodes():
    """Grid, pinned with its Period, then the GPU step the page runs, which a
    pinned chart reads directly: nothing on the server comes after it."""
    return [
        _grid(),
        {"id": "gpu", "type": AUTARK, "content": COMPUTE},
        {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True},
    ]


TILE_ON_GPU_EDGES = [
    {"id": "grid-gpu", "source": "grid", "target": "gpu"},
    {"id": "gpu-chart", "source": "gpu", "target": "chart"},
]


class TestATilesOwnStepLeftToThePage:
    """A tile reads a step only a browser runs directly: the run leaves the
    step to the page with nothing on the server after it, so it ends
    ``succeeded``; the start that names what the page made of it runs
    nothing more, and the tile shows the page's result."""

    @pytest.fixture()
    def tile(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.projects.schemas import OutputRef

        saved[:] = [OutputRef(node_id="gpu", filename="saved-gpu", data_type="dict")]
        return _create(client, user_and_token[1], nodes=_tile_on_gpu_nodes(), edges=TILE_ON_GPU_EDGES)

    def test_the_run_leaves_the_tiles_step_to_the_page_with_nothing_after_it(self, client, tile, sandbox):
        from utk_curio.backend.app.runs import viewer

        started = _month(client, tile)
        events = _events(client, tile, started["runId"], started["token"])

        steps = {payload["nodeId"]: payload["status"] for kind, payload in events if kind == "step_finished"}
        assert steps == {"grid": "ok", "gpu": "browser"}
        assert events[-1][0] == "run_finished" and events[-1][1]["status"] == "succeeded"
        assert viewer._RUNS[started["runId"]]["browserSteps"] == ["gpu"]

    def test_the_start_naming_what_the_page_made_of_it_runs_nothing_more(self, client, tile, sandbox):
        first = _month(client, tile)
        page = _keep_step(client, tile, first["runId"], first["token"]).get_json()["output"]["path"]

        resp = _on_the_page(client, tile, {"gpu": page}, first["token"])

        # Planned again, the step would go back to the page, and the page
        # would send it again, without end.
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json() == {"runId": None, "token": None, "joined": False, "nodeIds": []}
        assert [node for node, _body in sandbox.runs] == ["grid"]


@pytest.mark.parametrize("node_type", [AUTARK, OWN_AUTARK], ids=["curios-own", "own-package"])
class TestAnAutarkNodesOwnWidgets:
    """The widgets of a pinned Autark node that computes are its tile's
    controls, whether the node is Curio's own or one its owner saved into a
    package: a viewer's change leaves its step to the page, which computes
    with the new value."""

    def test_a_compute_nodes_changed_widget_leaves_its_step_to_the_page(
        self, client, user_and_token, sandbox, saved, node_type,
    ):
        from utk_curio.backend.app.projects.schemas import OutputRef

        user, token = user_and_token
        hold_own_package(user)
        saved.append(OutputRef(node_id="own", filename="saved-own", data_type="list"))
        factor = {"name": "factor", "type": "slider", "label": "Factor", "default": 2,
                  "options": {"min": 1, "max": 5, "step": 1}}
        pid = _create(client, token, [
            {"id": "grid", "type": CODE, "content": "# node grid\nreturn 'rows'"},
            {"id": "own", "type": node_type, "content": COMPUTE.replace("2.0", "[!! factor !!]"),
             "dashboardPinned": True, "metadata": {"widgets": [factor]}},
            {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True},
        ], [
            {"id": "grid-own", "source": "grid", "target": "own"},
            {"id": "own-chart", "source": "own", "target": "chart"},
        ])

        started = _run(client, pid, {"own": {"factor": 3}})

        assert started.status_code == 202, started.get_data(as_text=True)
        body = started.get_json()
        _wait(body["runId"])
        events = _events(client, pid, body["runId"], body["token"])
        assert [(p["nodeId"], p["status"]) for k, p in events if k == "step_finished"] == [("own", "browser")]
        assert events[-1][0] == "run_finished" and events[-1][1]["status"] == "succeeded"
        # Grid keeps its saved output, which the page holds.
        assert sandbox.runs == []


POOL = "curio.builtin/data-pool"


def _gpu_on_ground_nodes(*extra):
    """Grid, pinned with its Period, which its code reads, and Ground, which
    reads no control; the GPU step the page runs on both; then After, which the
    chart reads. No tile reads Ground."""
    return [
        _grid(),
        {"id": "ground", "type": CODE, "content": "# node ground\nreturn 'open ground'"},
        {"id": "gpu", "type": AUTARK, "content": COMPUTE},
        {"id": "after", "type": CODE, "content": "# node after\nreturn input_0"},
        {"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True},
        *extra,
    ]


GPU_ON_GROUND_EDGES = [
    {"id": "grid-gpu", "source": "grid", "target": "gpu", "targetHandle": "in"},
    {"id": "ground-gpu", "source": "ground", "target": "gpu", "targetHandle": "in_1"},
    {"id": "gpu-after", "source": "gpu", "target": "after"},
    {"id": "after-chart", "source": "after", "target": "chart"},
]


class TestASavedInputOfAStepLeftToThePage:
    """The page plays a step left to it on what it holds, the tiles' saved
    outputs and its own results, and on what the run sends: the dashboard's
    routes read only what runs kept. A node feeding that step whose saved
    output no tile reads, as the Crown Heights shadow dashboard's open-ground
    grid feeds its GPU steps, runs in the viewer's run, and its output
    reaches the page as a step's does."""

    @pytest.fixture()
    def owner(self, user_and_token, sandbox, saved):
        from utk_curio.backend.app.projects.schemas import OutputRef

        saved[:] = [
            OutputRef(node_id=node_id, filename=f"saved-{node_id}", data_type="str")
            for node_id in ("ground", "after")
        ]
        return user_and_token[1]

    @staticmethod
    def _steps(events):
        return {payload["nodeId"]: payload for kind, payload in events if kind == "step_finished"}

    def test_a_saved_input_no_tile_reads_runs_and_the_page_can_read_it(self, client, owner, sandbox):
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        project_id = _create(client, owner, nodes=_gpu_on_ground_nodes(), edges=GPU_ON_GROUND_EDGES)
        started = _month(client, project_id)
        events = _events(client, project_id, started["runId"], started["token"])

        steps = self._steps(events)
        assert {node_id: step["status"] for node_id, step in steps.items()} == {
            "grid": "ok", "ground": "ok", "gpu": "browser", "after": "waiting",
        }
        assert events[-1][1]["status"] == "needs_canvas"
        assert sorted(node for node, _body in sandbox.runs) == ["grid", "ground"]
        # Kept for every page: the dashboard's routes read it with no token.
        path = steps["ground"]["output"]["path"]
        assert path.startswith("art-ground-"), path
        assert KeptStepOutput.query.filter_by(project_id=project_id, node_id="ground").one().private_to is None
        assert kept.readable_output(project_id, path, None).node_id == "ground"

    def test_the_start_that_goes_on_from_the_page_does_not_run_it_again(self, client, owner, sandbox):
        project_id = _create(client, owner, nodes=_gpu_on_ground_nodes(), edges=GPU_ON_GROUND_EDGES)
        first = _month(client, project_id)
        page = _keep_step(client, project_id, first["runId"], first["token"]).get_json()["output"]["path"]

        resp = _on_the_page(client, project_id, {"gpu": page}, first["token"])
        assert resp.status_code == 202, resp.get_data(as_text=True)
        second = resp.get_json()
        _wait(second["runId"])

        steps = self._steps(_events(client, project_id, second["runId"], second["token"]))
        assert steps["after"]["status"] == "ok" and not {"ground", "gpu"} & set(steps)
        ran = [node for node, _body in sandbox.runs]
        assert sorted(ran[:2]) == ["grid", "ground"] and ran[2:] == ["after"]

    def test_a_saved_input_a_tile_reads_is_the_one_the_page_opened_with(self, client, owner, sandbox):
        nodes = _gpu_on_ground_nodes({"id": "ground-chart", "type": CHART, "content": "{}", "dashboardPinned": True})
        edges = [*GPU_ON_GROUND_EDGES, {"id": "ground-ground-chart", "source": "ground", "target": "ground-chart"}]
        project_id = _create(client, owner, nodes=nodes, edges=edges)
        started = _month(client, project_id)

        steps = self._steps(_events(client, project_id, started["runId"], started["token"]))
        # The page holds Ground's saved output, which a tile reads: nothing runs it again.
        assert {node_id: step["status"] for node_id, step in steps.items()} == {
            "grid": "ok", "gpu": "browser", "after": "waiting",
        }
        assert [node for node, _body in sandbox.runs] == ["grid"]

    def test_a_saved_input_that_reaches_the_step_through_a_pool_runs_too(self, client, owner, sandbox, saved):
        from utk_curio.backend.app.projects.schemas import OutputRef

        # The pool's output is saved too: it forwards Ground's, which the page cannot read either.
        saved.append(OutputRef(node_id="pool", filename="saved-pool", data_type="str"))
        nodes = _gpu_on_ground_nodes({"id": "pool", "type": POOL, "content": ""})
        edges = [edge for edge in GPU_ON_GROUND_EDGES if edge["id"] != "ground-gpu"] + [
            {"id": "ground-pool", "source": "ground", "target": "pool"},
            {"id": "pool-gpu", "source": "pool", "target": "gpu", "targetHandle": "in_1"},
        ]
        project_id = _create(client, owner, nodes=nodes, edges=edges)
        started = _month(client, project_id)

        steps = self._steps(_events(client, project_id, started["runId"], started["token"]))
        assert {node_id: step["status"] for node_id, step in steps.items()} == {
            "grid": "ok", "ground": "ok", "pool": "forwarded", "gpu": "browser", "after": "waiting",
        }
        assert sorted(node for node, _body in sandbox.runs) == ["grid", "ground"]


class TestARasterMadeAgain:
    """What the steps a page plays saved names a raster of Grid's that the
    dataflow no longer has, as the page's maps were told. The page names the
    output its maps read in a start (``again``), and in each start after it:
    those steps then count as not saved, so Grid makes a raster again, and the
    page plays them on it."""

    @pytest.fixture()
    def dashboard(self, client, user_and_token, sandbox, monkeypatch):
        """Makes a dashboard of *nodes* and *edges* that saved what each of its
        nodes made: its id, and those outputs by their node, the charts' left
        out."""
        store = tiles.Sandbox()
        tiles.tells_what_outputs_name(monkeypatch, store)
        user, token = user_and_token
        names = {CODE: (), AUTARK: (("a-raster-that-is-gone", 1),)}

        def make(nodes, edges):
            pid = _create(client, token, nodes=nodes, edges=edges)
            return pid, {
                node["id"]: tiles.save(
                    store, user, pid, tiles.Output(node["id"], rasters=names[node["type"]]), node_id=node["id"],
                )
                for node in nodes if node["type"] in names
            }

        return make

    @staticmethod
    def _to_its_end(client, project_id, started):
        """The run that *started* answered, once it is over: its answer, each
        step as it finished, and how the run ended."""
        assert started.status_code == 202, started.get_data(as_text=True)
        run = started.get_json()
        assert run["runId"], run
        _wait(run["runId"])
        events = _events(client, project_id, run["runId"], run["token"])
        steps = {payload["nodeId"]: payload for kind, payload in events if kind == "step_finished"}
        return run, steps, events[-1][1]["status"]

    @staticmethod
    def _statuses(steps):
        return {node_id: step["status"] for node_id, step in steps.items()}

    def test_the_page_plays_each_autark_step_the_raster_comes_through(self, client, dashboard, sandbox):
        """Two in a row, the first of them read by the second alone. The start
        that goes on from the page's result of the first names the same output,
        and leaves the second to the page."""
        relay = {"id": "relay", "type": AUTARK, "content": COMPUTE}
        pid, saved = dashboard([*_tile_on_gpu_nodes(), relay], [
            {"id": "grid-gpu", "source": "grid", "target": "gpu"},
            {"id": "gpu-relay", "source": "gpu", "target": "relay"},
            {"id": "relay-chart", "source": "relay", "target": "chart"},
        ])
        again, values, page = [saved["relay"]], {"grid": {"period": "Date"}}, {}

        def played(run, node_id):
            """The page's result of *node_id*, which hands on Grid's raster, sent to the run that left it."""
            sent = _keep_step(client, pid, run["runId"], run["token"], node_id=node_id,
                              value=_with_a_layer(_raster_of("art-grid-1")))
            assert sent.status_code == 200, sent.get_data(as_text=True)
            page[node_id] = sent.get_json()["output"]["path"]

        first, steps, ended = self._to_its_end(client, pid, _run(client, pid, values, again=again))
        assert (self._statuses(steps), ended) == (
            {"grid": "ok", "gpu": "browser", "relay": "waiting"}, "needs_canvas",
        )
        played(first, "gpu")
        second, steps, ended = self._to_its_end(
            client, pid, _on_the_page(client, pid, page, first["token"], values, again=again),
        )
        assert (self._statuses(steps), ended) == ({"relay": "browser"}, "succeeded")
        played(second, "relay")
        third = _on_the_page(client, pid, page, first["token"], values, again=again)

        assert (third.status_code, third.get_json()["nodeIds"]) == (200, []), third.get_data(as_text=True)
        assert [node for node, _body in sandbox.runs] == ["grid"]

    def test_a_change_of_another_control_keeps_the_raster_that_was_made(self, client, dashboard, sandbox):
        """Day feeds a chart beside the map. The start with its new value names
        the same output, so the step is the page's to play again, on what was
        kept of Grid."""
        day = {"id": "day", "type": CODE, "content": "# node day\nreturn [!! day !!]", "dashboardPinned": True,
               "metadata": {"widgets": [_day()]}}
        pid, saved = dashboard(
            [*_tile_on_gpu_nodes(), day, {"id": "day-chart", "type": CHART, "content": "{}", "dashboardPinned": True}],
            [*TILE_ON_GPU_EDGES, {"id": "day-day-chart", "source": "day", "target": "day-chart"}],
        )

        opened, changed = (
            self._to_its_end(client, pid, _run(client, pid, values, again=[saved["gpu"]]))[1]
            for values in ({}, {"day": {"day": "2027-12-22"}})
        )

        assert self._statuses(opened) == {"grid": "ok", "gpu": "browser"}
        assert self._statuses(changed) == {"grid": "ok", "gpu": "browser", "day": "ok"}
        assert [steps["grid"]["output"]["path"] for steps in (opened, changed)] == ["art-grid-1", "art-grid-1"]
        assert [node for node, _body in sandbox.runs] == ["grid", "day"]

    def test_it_costs_the_address_what_the_same_start_costs_without_it(self, client, dashboard, monkeypatch):
        """Nothing with the saved values, as an opening, and a run with the
        values a visitor tries."""
        from utk_curio.backend.app.common.address_limiter import AddressLimiter
        from utk_curio.backend.app.runs import viewer

        pid, saved = dashboard(_tile_on_gpu_nodes(), TILE_ON_GPU_EDGES)
        monkeypatch.setattr(viewer, "_LIMITER", AddressLimiter(1, 100))

        statuses = [
            _tried(client, pid, period, "10.0.0.1", again=[saved["gpu"]])
            for period in ("Date", "Date", "Date", "Month", "Year")
        ]

        assert statuses == [202, 202, 202, 202, 429]

    def test_two_pages_that_ask_for_it_at_once_share_the_run(self, client, dashboard, sandbox):
        pid, saved = dashboard(_tile_on_gpu_nodes(), TILE_ON_GPU_EDGES)
        sandbox.hold = {"grid"}

        first = _run(client, pid, again=[saved["gpu"]]).get_json()
        assert first["runId"], first
        assert sandbox.started.wait(timeout=10)
        second = _run(client, pid, again=[saved["gpu"]]).get_json()

        assert (second["runId"], second["token"], second["joined"]) == (first["runId"], first["token"], True)
        sandbox.release()
        _wait(first["runId"])
        assert [node for node, _body in sandbox.runs] == ["grid"]

    def test_a_node_that_reads_a_key_makes_no_raster_and_its_run_leaves_the_page_no_step(
        self, client, dashboard, sandbox,
    ):
        from utk_curio.backend.app.runs import viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        grid, *below = _tile_on_gpu_nodes()
        reads_a_key = {**grid, "content": '# node grid\nkey = curio_secret("weather")\nreturn [!! period !!]'}
        pid, saved = dashboard([reads_a_key, *below], TILE_ON_GPU_EDGES)

        _, steps, ended = self._to_its_end(client, pid, _run(client, pid, again=[saved["gpu"]]))

        assert (self._statuses(steps), ended) == ({"grid": "error", "gpu": "skipped"}, "failed")
        assert steps["grid"]["stderrTail"] == viewer.NO_KEYS_MESSAGE
        assert sandbox.runs == [] and KeptStepOutput.query.filter_by(project_id=pid).count() == 0


class TestAWrapperAStepReads:
    """A viewer's step runs in a kept session of its own, which reads what any
    kept run made, and the sandbox reads each output a wrapper among its
    inputs names (``worker._expand_outputs_wrapper``). Node code can write a
    wrapper naming any output, so a step reads one only when what it names is
    its dataflow's."""

    def _below_a_wrapper(self, client, token, sandbox, name_of):
        """A dashboard whose Grid answers a wrapper naming what *name_of*
        gives for the dataflow, and whose After reads Grid."""
        from utk_curio.common.kept_sessions import new_session_id
        from utk_curio.sandbox.util.parsers import save_to_duckdb

        after = {"id": "after", "type": CODE, "content": "# node after\nreturn input_0"}
        pid = _create(client, token, nodes=_nodes(extra=[after]), edges=[
            {"id": "grid-after", "source": "grid", "target": "after"},
            {"id": "after-chart", "source": "after", "target": "chart"},
        ])
        wrapper = save_to_duckdb(
            {"dataType": "outputs", "data": [{"path": name_of(pid), "dataType": "dataframe"}]},
            node_id="grid", session_id=new_session_id(),
        )
        sandbox.outputs["grid"] = lambda: (wrapper, "dict")
        return pid

    @staticmethod
    def _table(session):
        import pandas as pd

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        return save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id=session)

    def test_a_step_does_not_read_what_another_dataflow_kept(self, client, user_and_token, sandbox, saved):
        from utk_curio.common.kept_sessions import new_session_id

        _, token = user_and_token
        theirs = self._table(new_session_id())
        pid = self._below_a_wrapper(client, token, sandbox, lambda _pid: theirs)

        _month(client, pid)

        assert [node for node, _ in sandbox.runs] == ["grid"]

    def test_a_step_reads_what_its_dataflow_kept(self, client, user_and_token, sandbox, saved):
        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
        from utk_curio.backend.extensions import db
        from utk_curio.common.kept_sessions import new_session_id

        _, token = user_and_token

        def kept_for(pid):
            session = new_session_id()
            mine = self._table(session)
            now = naive_utc_now()
            db.session.add(KeptStepOutput(
                project_id=pid, node_id="earlier", step_key="e" * 64, session_id=session,
                output=json.dumps({"path": mine, "dataType": "dataframe"}), output_path=mine,
                artifact_ids=json.dumps([mine]), made_by=kept.MADE_BY_OWNER, created_at=now, used_at=now,
            ))
            db.session.commit()
            return mine

        pid = self._below_a_wrapper(client, token, sandbox, kept_for)

        _month(client, pid)

        assert [node for node, _ in sandbox.runs] == ["grid", "after"]


#: The committed street survey: three photos and a video, in a folder of the repo.
SURVEY = "data.curio.storage-survey"
#: The owner's overlay of a photo, and the viewer's.
OWNERS, VIEWERS = (200, 30, 30), (30, 200, 30)


def _png(colour) -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), colour).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture()
def survey(monkeypatch, client, user_and_token):
    """The committed street survey in the owner's Data Catalog, its source
    read where the repo holds it: the ids of its photos."""
    from pathlib import Path

    import pandas as pd

    from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage

    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(Path(__file__).resolve().parents[4] / "discovery"))
    _, token = user_and_token
    item = client.get(f"/api/datasets/{SURVEY}", headers=_auth(token))
    assert item.status_code == 200, item.get_data(as_text=True)
    index = pd.read_parquet(item.get_json()["path"])
    return index[index["kind"] == "image"]["file_id"].tolist()


class TestWhatAViewersRunDerives:
    """A viewer's run that draws an overlay of a photo, as Image Segmentation
    does, draws it under the id the owner's run of the same node gave the
    owner's overlay (``curio_derived_file``: the photo, the time and the
    model's tag). It is kept where the viewer's kept output is: the owner's
    file keeps its bytes, each row reads the file its own run wrote, and the
    sweep takes the viewer's with its kept output. New names are imported
    inside each test, so a checkout without them fails each on its own."""

    @staticmethod
    def _owners_overlay(user, photo):
        """The overlay the owner's own run of Grid drew, in that run's folder
        of the owner's media folder, as every run writes."""
        from pathlib import Path

        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.common.kept_sessions import new_session_id
        from utk_curio.sandbox.util.collections import make_collection_helpers

        owners_run = media_dirs.derived_root(str(user.id), kept=media_dirs.kept_media_name(new_session_id()))
        derive = make_collection_helpers(None, {}, str(owners_run))["curio_derived_file"]
        row = derive(SURVEY, photo, 0, "png", kind="image", tag="seg")
        Path(row["path"]).write_bytes(_png(OWNERS))
        return row

    @staticmethod
    def _viewers_grid_draws(sandbox, photo):
        """Grid's code on the server: one overlay of *photo*, written where
        ``curio_derived_file`` says at the media directory the backend sent;
        the rows it gave."""
        from pathlib import Path

        from utk_curio.sandbox.util.collections import make_collection_helpers

        rows = []

        def draw(body):
            derive = make_collection_helpers(None, {}, body["media_dir"])["curio_derived_file"]
            row = derive(SURVEY, photo, 0, "png", kind="image", tag="seg")
            Path(row["path"]).write_bytes(_png(VIEWERS))
            rows.append(row)

        sandbox.derive["grid"] = draw
        return rows

    def test_a_viewers_run_with_other_values_leaves_the_owners_derived_file_as_it_was(
        self, client, user_and_token, sandbox, saved, survey,
    ):
        from pathlib import Path

        user, token = user_and_token
        pid = _create(client, token)
        owners = self._owners_overlay(user, survey[0])
        viewers = self._viewers_grid_draws(sandbox, survey[0])

        _month(client, pid)

        assert len(viewers) == 1, "the viewer's run did not run Grid"
        assert Path(owners["path"]).read_bytes() == _png(OWNERS), (
            f"the viewer's run wrote its overlay over the owner's: both at {viewers[0]['path']}"
        )
        assert Path(viewers[0]["path"]).read_bytes() == _png(VIEWERS)

    def test_each_rows_url_reads_the_file_its_own_run_wrote(self, client, user_and_token, sandbox, saved, survey):
        user, token = user_and_token
        pid = _create(client, token)
        owners = self._owners_overlay(user, survey[0])
        viewers = self._viewers_grid_draws(sandbox, survey[0])

        _month(client, pid)

        auth = {"Authorization": f"Bearer {token}"}
        assert viewers[0]["image_url"] != owners["image_url"], "the viewer's row names the owner's file"
        theirs = client.get(owners["image_url"], headers=auth)
        assert (theirs.status_code, theirs.data == _png(OWNERS)) == (200, True), theirs.status_code
        mine = client.get(viewers[0]["image_url"], headers=auth)
        assert (mine.status_code, mine.data == _png(VIEWERS)) == (200, True), mine.status_code

    def test_the_sweep_takes_the_viewers_file_with_its_kept_output(
        self, client, user_and_token, sandbox, saved, survey, monkeypatch,
    ):
        from pathlib import Path

        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        user, token = user_and_token
        pid = _create(client, token)
        owners = self._owners_overlay(user, survey[0])
        viewers = self._viewers_grid_draws(sandbox, survey[0])
        _month(client, pid)
        made_at = KeptStepOutput.query.filter_by(project_id=pid).one().created_at
        monkeypatch.setattr(kept, "naive_utc_now", lambda: made_at + timedelta(days=kept.KEPT_DAYS + 1))

        assert kept.prune() == 1

        assert not Path(viewers[0]["path"]).exists(), "the viewer's overlay outlived its kept output"
        assert Path(owners["path"]).read_bytes() == _png(OWNERS)
        gone = client.get(viewers[0]["image_url"], headers={"Authorization": f"Bearer {token}"})
        assert gone.status_code == 404, "a swept overlay was read as another"

    def test_a_step_that_keeps_no_output_leaves_nothing_it_derived(
        self, client, user_and_token, sandbox, saved, survey,
    ):
        from pathlib import Path

        user, token = user_and_token
        pid = _create(client, token)
        owners = self._owners_overlay(user, survey[0])
        viewers = self._viewers_grid_draws(sandbox, survey[0])
        sandbox.outputs["grid"] = lambda: ("", "str")

        _month(client, pid)

        assert len(viewers) == 1
        assert not Path(viewers[0]["path"]).exists(), "a step that kept nothing left its overlay behind"
        assert Path(owners["path"]).read_bytes() == _png(OWNERS)

    def test_a_viewers_kept_output_counts_the_files_its_step_derived(
        self, client, user_and_token, sandbox, saved, survey,
    ):
        """What a viewer's step derives counts toward the dashboard's budget
        of its viewers' outputs (``MAX_KEPT_BYTES``), beside the table it
        returned: the kept output's size is its session's bytes and its
        folder's."""
        from pathlib import Path

        from utk_curio.backend.app.runs.models import KeptStepOutput

        _user, token = user_and_token
        pid = _create(client, token)
        viewers = self._viewers_grid_draws(sandbox, survey[0])
        _month(client, pid)

        entry = KeptStepOutput.query.filter_by(project_id=pid, node_id="grid").one()
        derived = Path(viewers[0]["path"]).stat().st_size
        assert entry.size_bytes == 100 + derived, (
            f"the viewer's kept output counts {entry.size_bytes} bytes: its table is 100 and its overlay {derived}"
        )

    def test_a_runs_folder_size_counts_no_file_a_link_leads_to(self, client, user_and_token, sandbox, saved, tmp_path):
        """A kept output's size counts the regular files of its run's own
        folder: where a link stands in place of that folder, the files of the
        folder it leads to count nothing, and the size is the table's alone."""
        import os
        from pathlib import Path

        from utk_curio.backend.app.runs.models import KeptStepOutput

        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "frames.bin").write_bytes(b"x" * 4096)

        def draw(body):
            run = Path(body["media_dir"])
            run.mkdir(parents=True)
            (run / "overlay.png").write_bytes(b"overlay")
            os.rename(run, run.with_name("moved"))
            run.symlink_to(elsewhere, target_is_directory=True)

        sandbox.derive["grid"] = draw
        _user, token = user_and_token
        pid = _create(client, token)
        _month(client, pid)

        entry = KeptStepOutput.query.filter_by(project_id=pid, node_id="grid").one()
        assert entry.size_bytes == 100, (
            f"the viewer's kept output counts {entry.size_bytes} bytes: its table is 100, and its run's folder a link"
        )

    def test_a_runs_folder_its_size_does_not_read_whole_counts_past_the_dashboards_budget(
        self, client, user_and_token, sandbox, saved, monkeypatch,
    ):
        """A kept output's size reads its run's folder within a budget of
        entries: a folder holding more counts as more than the dashboard
        keeps of its viewers' outputs (``MAX_KEPT_BYTES``), once the budget's
        entries and one more were read of it. So the step keeps no output:
        its session and its folder go at the run's end, and the dataflow's
        older viewers' outputs stay."""
        from pathlib import Path

        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.backend.app.runs import viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput
        from utk_curio.backend.tests._support.folder_links import Pulled

        files = [f"{index:04d}.png" for index in range(30)]
        folders = []

        def draw(body):
            run = Path(body["media_dir"])
            run.mkdir(parents=True)
            for name in files:
                (run / name).write_bytes(b"frame")
            folders.append(run)

        sandbox.derive["grid"] = draw
        monkeypatch.setattr(media_dirs, "RUN_FOLDER_ENTRIES", 10)
        pulled = Pulled(monkeypatch)
        read_at_keep = []
        real_keep = viewer.keep

        def keep(*args, **kwargs):
            read_at_keep.append(pulled.of(files))
            return real_keep(*args, **kwargs)

        monkeypatch.setattr(viewer, "keep", keep)
        pid = _create(client, user_and_token[1])
        older = _kept_entry(pid, size=100, used_days=3)
        _month(client, pid)

        assert read_at_keep and read_at_keep[0] <= 11, (
            f"the kept output's size read {read_at_keep[:1]} of the {len(files)} files of its run's folder"
        )
        assert {row.id for row in KeptStepOutput.query.filter_by(project_id=pid).all()} == {older[0]}, (
            "an output whose run's folder was not read whole was kept, or an older viewer's output went for it"
        )
        assert _session_of(sandbox, "grid") in sandbox.forgotten, "the step's session outlived its run"
        assert older[1] not in sandbox.forgotten
        assert folders and not folders[0].exists(), "the run's folder outlived its run"

    def test_a_runs_folder_holding_a_folder_that_cannot_be_listed_counts_past_the_dashboards_budget(
        self, client, user_and_token, sandbox, saved, monkeypatch,
    ):
        """A kept output's size reads its run's folder and the folders in it:
        one that cannot be listed, here out of open files, leaves the size
        not known, which counts as more than the dashboard keeps of its
        viewers' outputs (``MAX_KEPT_BYTES``), not as the bytes of the files
        read. So the step keeps no output: what it made and its run's folder
        go at the run's end, and the dataflow's older viewers' outputs stay."""
        import errno
        import os
        from pathlib import Path

        from utk_curio.backend.app.runs import viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput
        from utk_curio.sandbox.isolation import exec_folders

        folders, failed, failed_at_keep = [], [], []
        listing = exec_folders.Folder.scan

        def draw(body):
            run = Path(body["media_dir"])
            (run / "frames").mkdir(parents=True)
            (run / "overlay.png").write_bytes(b"overlay")
            (run / "frames" / "0.png").write_bytes(b"x" * 400)
            folders.append(run)

        def scan(folder):
            # Until the step's output is kept, the folder in its run's folder
            # cannot be listed; the run's end lists it to remove it.
            if folders and not failed_at_keep and Path(folder.path).parts[-2:] == (folders[0].name, "frames"):
                failed.append(folder.path)
                raise OSError(errno.EMFILE, os.strerror(errno.EMFILE), folder.path)
            yield from listing(folder)

        real_keep = viewer.keep

        def keep(*args, **kwargs):
            failed_at_keep.append(len(failed))
            return real_keep(*args, **kwargs)

        sandbox.derive["grid"] = draw
        monkeypatch.setattr(exec_folders.Folder, "scan", scan)
        monkeypatch.setattr(viewer, "keep", keep)
        pid = _create(client, user_and_token[1])
        older = _kept_entry(pid, size=100, used_days=3)
        _month(client, pid)

        assert failed_at_keep and failed_at_keep[0] >= 1, (
            f"the kept output's size met no folder it could not list ({failed_at_keep[:1]})"
        )
        assert {row.id for row in KeptStepOutput.query.filter_by(project_id=pid).all()} == {older[0]}, (
            "an output whose run's folder held a folder that could not be listed was kept with the size of "
            "the files read, or an older viewer's output went for it"
        )
        assert _session_of(sandbox, "grid") in sandbox.forgotten, "what the step made outlived its run"
        assert older[1] not in sandbox.forgotten
        assert folders and not folders[0].exists(), "the run's folder outlived its run"

    def test_a_viewers_output_alone_over_the_dashboards_budget_is_not_kept_and_no_other_goes(
        self, client, user_and_token, sandbox, saved, monkeypatch,
    ):
        """A viewer's step whose output alone, the files it derived counted
        in, is more than the dashboard keeps of its viewers' outputs
        (``MAX_KEPT_BYTES``) keeps no output: its session and its run's
        folder go at the run's end, and the dataflow's older viewers'
        outputs stay."""
        from pathlib import Path

        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        folders = []

        def draw(body):
            run = Path(body["media_dir"])
            run.mkdir(parents=True)
            (run / "frames.bin").write_bytes(b"x" * 400)
            folders.append(run)

        sandbox.derive["grid"] = draw
        monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 250)
        pid = _create(client, user_and_token[1])
        older = _kept_entry(pid, size=100, used_days=3)
        _month(client, pid)

        assert {row.id for row in KeptStepOutput.query.filter_by(project_id=pid).all()} == {older[0]}, (
            "an output over the dashboard's budget alone was kept, or an older viewer's output went for it"
        )
        assert _session_of(sandbox, "grid") in sandbox.forgotten, "the step's session outlived its run"
        assert older[1] not in sandbox.forgotten
        assert folders and not folders[0].exists(), "the run's folder outlived its run"

    def test_a_step_whose_inputs_folders_are_not_known_keeps_no_output(
        self, client, user_and_token, sandbox, saved, survey, monkeypatch,
    ):
        """A step whose inputs' runs' folders are not known, as when the
        record of a saved output it reads cannot be read now
        (``kept.folders_named_by`` answers None), keeps no output that could
        leave one out: what it made and its run's folder go at the run's
        end, as an output too big to keep does."""
        from pathlib import Path

        from utk_curio.backend.app.runs import viewer
        from utk_curio.backend.app.runs.models import KeptStepOutput

        viewers = self._viewers_grid_draws(sandbox, survey[0])
        monkeypatch.setattr(viewer, "folders_named_by", lambda *args, **kwargs: None)
        pid = _create(client, user_and_token[1])
        _month(client, pid)

        assert len(viewers) == 1, "the viewer's run did not run Grid"
        assert KeptStepOutput.query.filter_by(project_id=pid).count() == 0, (
            "a step whose inputs' folders are not known kept its output"
        )
        assert _session_of(sandbox, "grid") in sandbox.forgotten, "the step's session outlived its run"
        assert not Path(viewers[0]["path"]).exists(), "the step's overlay outlived its run"

    def test_a_later_step_that_reads_an_output_too_big_to_keep_keeps_its_folder(
        self, client, user_and_token, sandbox, saved, survey, monkeypatch,
    ):
        """A step whose output alone is more than the dashboard keeps of its
        viewers' outputs keeps none, but a later step of the run reads it,
        and its rows may hand on the files the first derived: the later
        step's kept output names the first's folder, which stays with it,
        and its row still reads the overlay once the run is over."""
        from pathlib import Path

        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput

        token = user_and_token[1]
        after = {"id": "after", "type": CODE, "content": "# node after\nreturn input_0"}
        pid = _create(client, token, nodes=_nodes(extra=[after]), edges=[
            {"id": "grid-after", "source": "grid", "target": "after"},
            {"id": "after-chart", "source": "after", "target": "chart"},
        ])
        viewers = self._viewers_grid_draws(sandbox, survey[0])
        monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 100 + len(_png(VIEWERS)) - 1)
        _month(client, pid)

        assert [run[0] for run in sandbox.runs] == ["grid", "after"]
        assert [row.node_id for row in KeptStepOutput.query.filter_by(project_id=pid).all()] == ["after"]
        assert _session_of(sandbox, "grid") in sandbox.forgotten, "the first step's session outlived its run"
        overlay = Path(viewers[0]["path"])
        assert overlay.exists(), "the first step's folder went though the later step's rows name it"
        read = client.get(viewers[0]["image_url"], headers={"Authorization": f"Bearer {token}"})
        assert (read.status_code, read.data == _png(VIEWERS)) == (200, True), read.status_code

    def test_a_viewer_with_no_account_sees_the_overlay_its_run_drew(
        self, client, user_and_token, sandbox, saved, survey, monkeypatch,
    ):
        """The page asks the dashboard for a link to the overlay its run's row
        names, with no sign-in: the link reads the viewer's overlay, read from
        the run's kept output in its own session, and the owner's overlay of
        the same id gets none."""
        from urllib.parse import parse_qs, urlparse

        from utk_curio.backend.app.api import routes as api_routes
        from utk_curio.backend.app.runs.models import KeptStepOutput

        user, token = user_and_token
        pid = _create(client, token)
        self._owners_overlay(user, survey[0])
        viewers = self._viewers_grid_draws(sandbox, survey[0])
        _month(client, pid)
        entry = KeptStepOutput.query.filter_by(project_id=pid).one()
        row = viewers[0]
        read = []

        class Envelope:
            """Grid's output as the sandbox's ``/get`` sends it: the row it derived."""

            status_code = 200

            def json(self):
                columns = ("dataset_id", "file_id", "kind", "thumbnail", "image_url")
                return {"dataType": "dataframe", "data": {column: [row[column]] for column in columns}}

            def close(self):
                pass

        def sandbox_call(method, path, **kwargs):
            read.append((path, kwargs.get("params")))
            return Envelope()

        monkeypatch.setattr(api_routes, "_sandbox_call", sandbox_call)
        kept_folder = parse_qs(urlparse(row["image_url"]).query).get("kept", [None])[0]
        asked = client.post(f"/api/projects/{pid}/dashboard/media", data=json.dumps({
            "fileName": entry.output_path,
            "files": [
                {"datasetId": SURVEY, "fileId": row["file_id"], "kept": kept_folder},
                {"datasetId": SURVEY, "fileId": row["file_id"], "kept": None},
            ],
        }), headers={"Content-Type": "application/json"})

        assert asked.status_code == 200, asked.get_data(as_text=True)
        assert kept_folder is not None, f"the viewer's row names no folder of its run: {row['image_url']}"
        links = asked.get_json()["links"]
        assert [(link["fileId"], link["kept"]) for link in links] == [(row["file_id"], kept_folder)]
        overlay = client.get(f"{links[0]['url']}?variant=original")
        assert (overlay.status_code, overlay.data == _png(VIEWERS)) == (200, True), overlay.status_code
        assert read == [("/get", {"fileName": entry.output_path, "sessionId": entry.session_id})]

    def test_a_file_a_later_steps_rows_name_stays_until_that_steps_output_goes(
        self, client, user_and_token, sandbox, saved, survey, monkeypatch,
    ):
        """Grid draws the overlay, and After hands Grid's rows on, so After's
        rows name the overlay in Grid's folder. Grid's kept output goes first,
        a day before After's: After's row still reads the overlay, which goes
        with After's output."""
        from pathlib import Path

        from utk_curio.backend.app.runs import kept
        from utk_curio.backend.app.runs.models import KeptStepOutput
        from utk_curio.backend.extensions import db

        user, token = user_and_token
        after = {"id": "after", "type": CODE, "content": "# node after\nreturn input_0"}
        pid = _create(client, token, nodes=_nodes(extra=[after]), edges=[
            {"id": "grid-after", "source": "grid", "target": "after"},
            {"id": "after-chart", "source": "after", "target": "chart"},
        ])
        viewers = self._viewers_grid_draws(sandbox, survey[0])
        _month(client, pid)
        assert [node for node, _body in sandbox.runs] == ["grid", "after"]
        grid = KeptStepOutput.query.filter_by(project_id=pid, node_id="grid").one()
        made_at = KeptStepOutput.query.filter_by(project_id=pid, node_id="after").one().created_at
        grid.created_at = made_at - timedelta(days=kept.KEPT_DAYS + 1)
        db.session.commit()
        overlay = Path(viewers[0]["path"])

        assert kept.prune() == 1
        assert overlay.exists(), "Grid's output went and took the overlay After's rows still name"
        read = client.get(viewers[0]["image_url"], headers={"Authorization": f"Bearer {token}"})
        assert (read.status_code, read.data == _png(VIEWERS)) == (200, True), read.status_code

        monkeypatch.setattr(kept, "naive_utc_now", lambda: made_at + timedelta(days=kept.KEPT_DAYS + 1))
        assert kept.prune() == 1
        assert not overlay.exists(), "the overlay outlived the last kept output that named it"

    def test_the_sweep_takes_a_folder_no_kept_output_names(self, client, db, user_and_token, sandbox, saved, survey):
        """A step's folder no kept output names: one a backend that stopped
        between the step's write and its keep leaves, or one whose dataflow's
        row was dropped with its spec file gone (``list_projects``). The sweep
        takes it once nothing has been written in it for 7 days
        (``KEPT_MEDIA_GRACE_SECONDS``), and never a folder a kept output names."""
        import time
        from pathlib import Path

        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.backend.app.projects import repositories as repo
        from utk_curio.backend.app.runs import kept
        from utk_curio.common.kept_sessions import new_session_id

        user, token = user_and_token
        pid = _create(client, token)
        viewers = self._viewers_grid_draws(sandbox, survey[0])
        _month(client, pid)
        named = Path(viewers[0]["path"])
        stray = media_dirs.derived_root(str(user.id), kept=media_dirs.kept_media_name(new_session_id()))
        (stray / "overlays").mkdir(parents=True)
        (stray / "overlays" / "0-seg.png").write_bytes(_png(VIEWERS))
        later = time.time() + kept.KEPT_MEDIA_GRACE_SECONDS + 60

        assert kept.sweep_kept_media() == 0, "a folder its step may still be writing in went"
        assert kept.sweep_kept_media(now=later) == 1
        assert not stray.exists(), "a folder no kept output names stayed"
        assert named.exists(), "the sweep took a folder a kept output names"

        repo.delete_project_row(pid, user.id)
        db.session.commit()
        assert kept.sweep_kept_media(now=later) == 1
        assert not named.exists(), "a dropped dataflow's folder stayed"

    def test_the_folder_a_viewers_step_writes_in_is_the_one_its_rows_name(self, user_and_token):
        """The backend names a step's folder (``media_dirs``), and the sandbox
        reads the name back from the media directory it is handed
        (``collections.kept_of``): the two agree on the layout."""
        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.common.kept_sessions import new_session_id
        from utk_curio.sandbox.util.collections import KEPT_NAME_RE, kept_of

        user, _token = user_and_token
        name = media_dirs.kept_media_name(new_session_id())
        assert KEPT_NAME_RE.match(name)
        assert kept_of(str(media_dirs.derived_root(str(user.id), kept=name))) == name
        media = media_dirs.media_work_root(str(user.id))
        assert kept_of(str(media)) is None
        assert kept_of(str(media / media_dirs.VISITORS / ("v" + "0" * 32))) is None

"""Whole builds: when one works, which requests are built, and a capture that asks no model.

``agent_eval.py run`` has the Dataflow Builder make a dataflow from each
request of ``docs/examples/prompts``, runs it, opens it in Chrome and says
whether it works (``evaluation/builds.py``, ``evaluation/live.py``). Here
Curio and Chrome are stand-ins that answer as the real ones do, so nothing
calls a model, starts a server or opens a browser.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.evaluation import builds, live
from utk_curio.backend.app.agents.evaluation.canonical import TemplateFacts
from utk_curio.backend.app.agents.evaluation.fixtures import fixture_paths, load_fixture
from utk_curio.backend.app.agents.evaluation.report import RunReport
from utk_curio.backend.tests._support import map_canvases
from utk_curio.tools import agent_eval, skill_eval_tab

LOADER, CODE, CHART, POOL, VIEW = (
    "test.kit/load", "test.kit/code", "test.kit/chart", "test.kit/pool", "test.kit/view")
TEMPLATES = {
    LOADER: TemplateFacts("load", category="data", has_code=True, loads_dataset=True),
    CODE: TemplateFacts("code", has_code=True),
    CHART: TemplateFacts("chart", category="vis_grammar", has_grammar=True, view=True),
    POOL: TemplateFacts("pool", category="data", behavior="data-pool"),
    VIEW: TemplateFacts("view", category="vis_simple"),
}


def _node(node_id: str, kind: str, content: str = "x") -> dict:
    return {"id": node_id, "type": f"{kind}@1", "content": content}


def _spec(*nodes: dict) -> dict:
    return {"dataflow": {"nodes": list(nodes), "edges": []}}


def _step(node_id: str, status: str = "ok", role: str = "run", **more) -> dict:
    return {"nodeId": node_id, "label": node_id.title(), "role": role, "status": status, **more}


def _shown(code: str = "success", content: str | None = None, empty: str | None = None, kind: str | None = None) -> dict:
    return {"shown": True, "output": {"code": code, "content": content, "kind": kind}, "empty": empty}


#: A view that ran and had nothing to draw, as its page says it.
NOTHING = _shown("error", "rendered nothing: no geometry", "No geometry to draw", kind="empty-render:nothing-drawn")


WHOLE = _spec(_node("load", LOADER), _node("code", CODE), _node("chart", CHART), _node("view", VIEW, ""))
STEPS = [_step("load"), _step("code"), _step("chart", "forwarded", "forward"), _step("view", "forwarded", "forward")]
DRAWN = {node: _shown() for node in ("load", "code", "chart", "view")}


def _problems(spec=WHOLE, *, steps=STEPS, error=None, shown=DRAWN, example=WHOLE, meant=()) -> list[tuple]:
    found = builds.problems(spec, example=example, templates=TEMPLATES, shown=shown, meant=meant,
                            run=None if steps is None else {"id": "r", "steps": steps, "error": error})
    return [(one["part"], one.get("name"), one["error"]) for one in found]


def test_a_dataflow_whose_nodes_all_finished_and_whose_views_all_drew_works():
    assert _problems() == []
    assert builds.parts_done([], ran=True, looked=True) == {"built": True, "ran": True, "drew": True}


def test_a_node_that_failed_or_never_finished_says_why():
    steps = [_step("load", "error", stderrTail="KeyError: 'year'\n"), _step("code", "skipped", skipReason="Load failed"),
             _step("chart", "waiting", "forward"), _step("view", "cancelled", "forward")]
    assert _problems(steps=steps) == [
        ("ran", "Load", "KeyError: 'year'"), ("ran", "Code", "Load failed"),
        ("ran", "Chart", "it never finished: the run left it waiting"),
        ("ran", "View", "it never finished: the run left it cancelled")]
    # One the run has nothing of, one that gave no reason, and a run that ended of itself.
    assert _problems(steps=[_step("load", "error", stderrTail=" \n"), *STEPS[2:]]) == [
        ("ran", "Load", "it failed and gave no reason"), ("ran", "code", "the run has no step of it")]
    assert _problems(error="The run was interrupted.") == [("ran", None, "The run was interrupted.")]
    assert _problems(steps=[], error="it did not start (400): nothing to run") == [
        ("ran", None, "it did not start (400): nothing to run")]


def test_a_view_that_failed_drew_nothing_or_is_not_there_says_so():
    """What a page says decides it: a chart can read success while its node
    says it has nothing to show, as a Simple View of no rows does."""
    shown = {**DRAWN, "chart": _shown("error", "rendered nothing: no marks"), "view": _shown(empty="No rows to show")}
    assert _problems(shown=shown) == [
        ("drew", "Chart", "rendered nothing: no marks"), ("drew", "View", "it shows nothing: No rows to show")]
    assert _problems(shown={**DRAWN, "chart": _shown("", None)}) == [("drew", "Chart", "it drew nothing")]
    assert _problems(shown={**DRAWN, "chart": _shown("exec")}) == [("drew", "Chart", "it never finished drawing")]
    assert _problems(shown={"load": _shown(), "code": _shown(), "view": _shown()}) == [
        ("drew", "Chart", "it is not on the page")]


def test_a_view_is_right_to_draw_nothing_only_where_its_fixture_says_so():
    """Example 13 shows what a map says of a frame with no geometry, which its
    request asks to see. A view that failed says another thing, and a request
    that asks for no such view gets none spared."""
    def meant(shown, *nodes: str, asked: bool) -> set:
        return builds.meant_to_draw_nothing(WHOLE, templates=TEMPLATES, shown=shown,
                                            declared={"nodes": list(nodes), "asked": asked, "reason": "on purpose"})

    shown, both = {**DRAWN, "chart": NOTHING}, {**DRAWN, "chart": NOTHING, "view": NOTHING}
    # The dataflow Curio ships: the views its fixture names, and no other.
    assert meant(shown, "chart", asked=False) == {"chart"} and meant(both, "chart", asked=True) == {"chart"}
    # A build of it: as many, where its request asks to see that.
    assert meant(shown, "another", asked=True) == {"chart"}
    assert meant(both, "another", asked=True) == meant(shown, "another", asked=False) == set()
    failed = {**DRAWN, "chart": _shown("error", "Invalid specification")}
    assert meant(failed, "chart", asked=True) == meant(failed, "another", asked=True) == set()
    assert meant(None, "chart", asked=True) == set()
    assert builds.meant_to_draw_nothing(WHOLE, templates=TEMPLATES, shown=shown, declared={}) == set()
    # Spared, it keeps nothing from working, and the other still does.
    assert _problems(shown=shown, meant={"chart"}) == []
    assert _problems(shown=both, meant={"chart"}) == [("drew", "View", "rendered nothing: no geometry")]


def test_a_node_the_server_only_passes_through_can_still_fail_on_the_page():
    spec = _spec(_node("load", LOADER), _node("pool", POOL, ""), _node("chart", CHART))
    steps = [_step("load"), _step("pool", "forwarded", "forward"), _step("chart", "forwarded", "forward")]
    shown = {"load": _shown(), "pool": _shown("error", "it takes no raster"), "chart": _shown()}
    assert _problems(spec, steps=steps, shown=shown) == [("ran", "Pool", "it takes no raster")]


def test_a_dataflow_that_is_empty_unwritten_or_draws_nothing_it_should_does_not_work():
    """The three ways a build could pass with nothing in it: no node at all, a
    chart nobody wrote, which the canvas draws as Curio's starter, and no view
    where the dataflow Curio ships has one."""
    assert _problems(_spec(), steps=[], shown={}) == [("built", None, "the dataflow has no node")]
    for blank in ("", "  ", "{}", None):
        unwritten = _spec(_node("load", LOADER), _node("code", CODE), {**_node("chart", CHART), "content": blank}, _node("view", VIEW, ""))
        assert _problems(unwritten) == [("built", "Chart", "nobody wrote what it holds")]
    no_view = _spec(_node("load", LOADER), _node("code", CODE))
    assert _problems(no_view, steps=STEPS[:2]) == [
        ("built", None, "it has no chart, map or Simple View, and the dataflow Curio ships has 2")]
    # A dataflow that draws nothing is right where Curio's own draws nothing.
    assert _problems(no_view, steps=STEPS[:2], example=no_view) == []


def test_nothing_is_said_of_what_a_dataflow_drew_when_no_browser_opened_it():
    assert _problems(shown=None) == []
    assert builds.parts_done([], ran=True, looked=False) == {"built": True, "ran": True, "drew": None}
    assert builds.parts_done([], ran=False, looked=False) == {"built": None, "ran": None, "drew": None}
    # What is known to be wrong is said all the same: an empty dataflow was not built, and nothing of it ran.
    assert builds.parts_done([{"part": "built"}], ran=False, looked=False) == {"built": False, "ran": None, "drew": None}


def test_every_shipped_template_that_draws_says_so_in_its_manifest():
    """What draws is read from the manifests: a chart's or a map's ``view``,
    and the Simple View's category."""
    templates = agent_eval.template_index()
    drawing = {name for name, facts in templates.items() if facts.draws}
    assert {"curio.builtin/vis-vega", "curio.builtin/vis-simple", "curio.builtin/autk-grammar"} <= drawing
    assert not {"curio.builtin/data-loading", "curio.builtin/data-pool", "curio.builtin/python-computation"} & drawing


# --- the driver -----------------------------------------------------------------------

FIXTURES = {path.stem.removesuffix(".prompt"): load_fixture(path) for path in fixture_paths()}
WIDGET = FIXTURES["widget"]
SHIPPED = json.loads(WIDGET.source_path.read_text(encoding="utf-8"))


class Curio(live.HttpClient):
    """A Curio that runs whatever it holds: each request it was sent
    (``asked``), its projects by id, and a run of two looks for each start, in
    which the nodes of ``failing`` fail. One that ``refuses`` starts none."""

    def __init__(self, token: str = "one", world: dict | None = None):
        super().__init__(base_url="http://localhost:1", token=token)
        self.world = world if world is not None else {"asked": [], "projects": {}, "runs": {}, "busy": 0}
        self.asked = self.world["asked"]

    def request(self, path: str, *, method: str = "GET", payload=None):
        self.asked.append((method, path, payload, self.token))
        projects, runs, path = self.world["projects"], self.world["runs"], path.split("?")[0]
        if (method, path) == ("POST", "/api/projects"):
            projects[f"p{len(projects)}"] = payload["spec"]
            return 201, {"id": f"p{len(projects) - 1}"}
        parts = path.strip("/").split("/")
        if method == "POST" and path.endswith("/install"):
            return 200, {}
        if parts[:2] == ["api", "projects"] and len(parts) == 3:
            return 200, {"spec": projects[parts[2]]}
        if method == "POST" and path.endswith("/cancel"):
            return 202, {}
        if parts[:2] == ["api", "projects"] and parts[3:] == ["runs"] and method == "POST":
            if self.world.get("refuses"):
                return 400, {"error": "The dataflow has a cycle."}
            if self.world["busy"]:
                self.world["busy"] -= 1
                return 409, {"error": "This dataflow is already running."}
            return 202, self.start(parts[2])
        if parts[:2] == ["api", "projects"] and parts[3:] == ["runs"]:
            return 200, {"runs": [run for run in reversed(runs.values()) if run["project"] == parts[2]][:1]}
        if parts[:2] == ["api", "runs"] and len(parts) == 3:
            runs[parts[2]]["status"] = "succeeded"
            return 200, runs[parts[2]]
        raise AssertionError(f"it asked for {method} {path}")

    def start(self, project: str) -> dict:
        steps = [_step(node["id"], "error" if node["id"] in self.world.get("failing", ()) else "ok", stderrTail="KeyError: 'n'")
                 for node in builds.nodes_of(self.world["projects"][project])]
        run = {"id": f"r{len(self.world['runs'])}", "project": project, "status": "running", "steps": steps, "error": None}
        self.world["runs"][run["id"]] = run
        return dict(run)


class Tab:
    """A Chrome tab that shows every node of the dataflow it opened as drawn,
    but those of *states*, by their ids."""

    def __init__(self, curio: Curio, faults: int = 0, starts: bool = True, states: dict | None = None):
        self.curio, self.faults, self.starts, self.open_now, self.calls = curio, faults, starts, None, []
        self.states = states or {}

    def open(self, project_id, token, nodes, views):
        assert self.open_now is None, "two dataflows were open in the one tab"
        self.calls.append(("open", project_id, token))
        self.open_now = (project_id, nodes)
        return {}

    def run_all(self):
        if self.faults:
            self.faults -= 1
            raise skill_eval_tab.Fault("the tab did not answer in 10 s")
        if self.starts:
            self.curio.start(self.open_now[0])
        return {node: self.states.get(node) or _shown() for node in self.open_now[1]}

    def picture(self, path: Path, *, whole: bool = False):
        path.write_bytes(b"png")
        return ["a line of its console"]

    def close(self, *, browser: bool = False):
        self.calls.append(("close", browser))
        self.open_now = None


@pytest.fixture(autouse=True)
def _no_waits(monkeypatch):
    monkeypatch.setattr(live.time, "sleep", lambda seconds: None)


def _capture(tmp_path, curio: Curio, tab: Tab, fixtures=(WIDGET,), **more) -> live.LiveRun:
    run = live.LiveRun(
        client=curio, templates=agent_eval.template_index(), report=RunReport(run_id="r"), shipped=True,
        look=agent_eval._looker(tab, tmp_path), kept=agent_eval._keeper(tmp_path), **more)
    run.run(list(fixtures), examples=agent_eval._examples_for(fixtures))
    return run


def test_a_capture_loads_runs_and_opens_the_shipped_dataflow_and_asks_no_agent(tmp_path, monkeypatch):
    """What the no-model scope does, which alone runs without the owner's
    word: not one request to an agent's route, and no read of what answers."""
    monkeypatch.setattr(live.LiveRun, "provider_record", lambda self: pytest.fail("a capture read its model"))
    for name in ("_solve", "_install_and_attach", "run_fixture"):
        monkeypatch.setattr(live.LiveRun, name, lambda self, *given, **more: pytest.fail("a capture started an agent"))
    curio = Curio()
    tab = Tab(curio)
    run = _capture(tmp_path, curio, tab)
    assert [path for _, path, _, _ in curio.asked if "/agents" in path] == []
    assert not any(path.startswith("/api/agents") for _, path, _, _ in curio.asked)
    created = next(payload for method, path, payload, _ in curio.asked if (method, path) == ("POST", "/api/projects"))
    assert created["spec"] == SHIPPED and created["name"] == live.PROJECT_NAME
    # Every node is computed again on the server, then the page runs them all.
    assert [payload for _, path, payload, _ in curio.asked if path.endswith("/runs")][0] == {"fresh": True}
    assert tab.calls == [("open", "p0", "one"), ("close", False)]
    [record] = run.report.attempts
    assert (record.works, record.error, record.fault, record.score) == (True, None, None, None)
    kept = json.loads((tmp_path / "widget" / "build.json").read_text(encoding="utf-8"))
    assert kept["works"] is True and kept["parts"] == {"built": True, "ran": True, "drew": True}
    assert kept["request"] == WIDGET.prompt and len(kept["nodes"]) == len(builds.nodes_of(SHIPPED))
    assert (tmp_path / "widget" / "page.png").is_file()


def test_a_shipped_dataflow_whose_views_draw_nothing_on_purpose_works_and_says_which(tmp_path):
    fixture = FIXTURES["13-vega-lite-geometry-columns"]
    named = fixture.draws_nothing["nodes"]
    curio = Curio()
    [record] = _capture(tmp_path, curio, Tab(curio, states=dict.fromkeys(named, NOTHING)), [fixture]).report.attempts
    assert (record.works, record.problems) == (True, [])
    assert {node["node"] for node in record.nodes if node["page"].get("meant")} == set(named)
    # Those of a fixture that names none keep it from working.
    fixture, curio = FIXTURES["vega"], Curio()
    nodes = builds.nodes_of(json.loads(fixture.source_path.read_text(encoding="utf-8")))
    [chart] = [node["id"] for node in nodes if node["type"].startswith("curio.builtin/vis-vega")]
    [record] = _capture(tmp_path, curio, Tab(curio, states={chart: NOTHING}), [fixture]).report.attempts
    assert record.works is False and [one["node"] for one in record.problems] == [chart]


def test_the_command_runs_a_capture_without_the_word_a_model_needs(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(live.LIVE_ENV_FLAG, raising=False)
    curio = Curio()
    monkeypatch.setattr(live, "new_account", lambda base_url: curio)
    monkeypatch.setattr(skill_eval_tab, "Tab", lambda page, backend: Tab(curio))
    asked = ["run", "--shipped", "--sign-up", "--page", "http://localhost:2/", "--only", "widget", "--out", str(tmp_path)]
    assert agent_eval.main(asked) == 0
    assert "1 of 1 work" in capsys.readouterr().out
    assert not any("/agents" in path for _, path, _, _ in curio.asked)
    # The same words without --shipped ask a model, which needs the owner's.
    assert agent_eval.main([word for word in asked if word != "--shipped"]) == 3


def test_a_run_builds_what_needs_nothing_it_has_not_and_names_the_rest(tmp_path):
    """The fourth tier needs a GPU or the open web: each of its requests is
    named as not covered with its written reason, and none is asked for."""
    curio = Curio()
    chosen = [WIDGET, FIXTURES["07-autark-gpu-shader"]]
    run = _capture(tmp_path, curio, Tab(curio), chosen)
    assert [record.fixture_id for record in run.report.attempts] == ["widget"]
    [note] = run.report.notes
    assert note.startswith("07-autark-gpu-shader: not covered. ") and "WebGPU" in note
    alone = live.LiveRun(client=curio, templates={}, report=RunReport(run_id="r"))
    covered = [fixture for fixture in FIXTURES.values() if not alone.skip_reasons(fixture)]
    assert len(covered) == 52 and {fixture.tier for fixture in covered} == {"T0", "T1", "T2"}


def test_several_are_built_at_once_each_in_an_account_of_its_own_and_one_at_a_time_in_the_tab(tmp_path):
    world = {"asked": [], "projects": {}, "runs": {}, "busy": 0}
    accounts, both = iter(range(9)), threading.Barrier(2, timeout=30)

    def account():
        both.wait()  # two at once, or this breaks
        return Curio(f"account-{next(accounts)}", world)

    tab = Tab(Curio(world=world))
    chosen = [FIXTURES[name] for name in ("widget", "image", "vega", "multi-input")]
    run = _capture(tmp_path, tab.curio, tab, chosen, account=account, jobs=2)
    assert sorted(record.fixture_id for record in run.report.attempts) == sorted(f.fixture_id for f in chosen)
    assert all(record.works for record in run.report.attempts)
    assert len({token for call, *rest in tab.calls if call == "open" for token in rest[1:]}) == 4


def test_a_start_refused_for_now_is_asked_again_and_a_run_past_its_time_is_cancelled(tmp_path, monkeypatch):
    curio = Curio()
    curio.world["busy"] = 2
    run = live.LiveRun(client=curio, templates={}, report=RunReport(run_id="r"))
    curio.world["projects"]["p"] = WHOLE
    assert run._run_dataflow("p")["status"] == "succeeded"
    assert [path for method, path, _, _ in curio.asked if method == "POST"] == ["/api/projects/p/runs"] * 3
    monkeypatch.setattr(live, "RUN_S", -1)
    cancelled = []
    monkeypatch.setattr(Curio, "request", lambda self, path, *, method="GET", payload=None: (
        cancelled.append((method, path)) or (202, {"id": "r9", "status": "running", "steps": []})))
    assert run._run_dataflow("p")["error"].startswith("it still ran after")
    assert cancelled[-1] == ("POST", "/api/runs/r9/cancel")


def test_a_tab_that_never_shows_the_dataflow_is_tried_once_more_and_says_nothing_of_the_build(tmp_path):
    """A browser that failed is no failure of the dataflow: a second one is
    opened, and a build neither could show is not judged."""
    curio = Curio()
    tab = Tab(curio, faults=1)
    [record] = _capture(tmp_path, curio, tab).report.attempts
    assert record.works is True and tab.calls == [
        ("open", "p0", "one"), ("close", True), ("open", "p0", "one"), ("close", False)]
    [record] = _capture(tmp_path, curio, Tab(curio, faults=2)).report.attempts
    assert (record.works, record.fault) == (None, "the tab did not answer in 10 s")
    assert record.parts == {"built": True, "ran": True, "drew": None}
    # A Run all that started no run shows what an earlier one left.
    [record] = _capture(tmp_path, curio, Tab(curio, starts=False)).report.attempts
    assert (record.works, record.fault) == (None, "the page's Run all started no run")
    # Where the server's own run failed, no browser is needed to say so.
    curio.world["failing"] = {builds.nodes_of(SHIPPED)[0]["id"]}
    [record] = _capture(tmp_path, curio, Tab(curio, faults=2)).report.attempts
    assert record.works is False and [one["error"] for one in record.problems] == ["KeyError: 'n'"]
    assert record.parts == {"built": True, "ran": False, "drew": None} and record.fault


def test_a_dataflow_that_could_not_start_or_never_ended_does_not_work_and_says_why(tmp_path, monkeypatch):
    """A start Curio refuses on the server it refuses in the page too, which
    then shows a run an agent made earlier, or none."""
    for earlier in (False, True):
        curio = Curio()
        if earlier:
            curio.world["projects"]["p0"] = SHIPPED
            curio.start("p0")
            curio.world["projects"].clear()  # the dataflow the capture makes is p0 again
        curio.world["refuses"] = True
        [record] = _capture(tmp_path, curio, Tab(curio, starts=False)).report.attempts
        assert (record.works, record.fault) == (False, None)
        assert [one["error"] for one in record.problems] == ["it did not start (400): The dataflow has a cycle."]
    # One that goes on past its time is cancelled, and no page runs it once more.
    monkeypatch.setattr(live, "RUN_S", -1)
    curio = Curio()
    tab = Tab(curio)
    [record] = _capture(tmp_path, curio, tab).report.attempts
    assert record.works is False and record.parts["drew"] is None and tab.calls == []


# --- a Solve, followed ----------------------------------------------------------------


def _pass(number: int, *targets: str) -> tuple:
    return "solve_pass", {"pass": number, "targets": list(targets)}


def _tried(node: str, times: int) -> list:
    return [("node_round", {"nodeId": node, "round": at + 1}) for at in range(times)]


def _done(**statuses: str) -> tuple:
    return "done", {"results": {node: {"status": status} for node, status in statuses.items()}}


class Solving(live.HttpClient):
    """A Curio whose each stream tells the next of *streams*: its events, a
    silence (None), or the refusal of its start, a status."""

    def __init__(self, *streams):
        super().__init__(base_url="http://localhost:1", token="t")
        self.streams, self.asked = list(streams), []

    def request(self, path, *, method="GET", payload=None):
        self.asked.append((path.rpartition("/a/")[2], payload))
        return 200, {}

    def events(self, path, *, method="GET", payload=None):
        self.asked.append((path.rpartition("/a/")[2], payload))
        told = self.streams.pop(0)
        if isinstance(told, int):
            raise live.LiveEvalRefused(f"refused ({told})", told)
        for event in told:
            if event is None:
                raise TimeoutError("nothing came")
            yield event


def _solved(client: Solving, left: float = 60) -> tuple:
    run = live.LiveRun(client=client, templates={}, report=RunReport(run_id="r"))
    results, tries = run._solve("p", "a", live.time.monotonic() + left)
    return results, tries, run.notes


def test_the_nodes_with_tries_left_are_solved_on_when_another_spent_its_own():
    client = Solving(
        [_pass(1, "x", "y"), *_tried("x", 10), *_tried("y", 2), _pass(2, "x", "y"), _done(x="failed", y="failed", z="solved")],
        [_pass(1, "y"), *_tried("y", 1), _done(y="solved")])
    results, tries, _ = _solved(client)
    assert {node: result["status"] for node, result in results.items()} == {"x": "failed", "y": "solved", "z": "solved"}
    assert tries == {"x": 10, "y": 3}
    assert client.asked == [("solve/stream", {"verify": True}), ("solve/cancel", {}),
                            ("solve/stream", {"verify": True, "nodeIds": ["y"]})]


def test_a_solve_that_spent_its_own_time_is_asked_again_for_what_is_left():
    """Curio gives one Solve a quarter of an hour, half of a build's time. After
    one that tried nothing in it none is asked: the next would try nothing
    either."""
    def spent(**statuses: str) -> tuple:
        return "done", {**_done(**statuses)[1], "endedBy": "budget"}

    client = Solving([_pass(1, "x", "y"), *_tried("x", 1), *_tried("y", 3), spent(x="solved", y="failed")],
                     [_pass(1, "y"), *_tried("y", 2), spent(y="pending")], [_pass(1, "y"), spent(y="pending")])
    results, tries, _ = _solved(client)
    assert {node: result["status"] for node, result in results.items()} == {"x": "solved", "y": "pending"}
    assert tries == {"x": 1, "y": 5}
    assert client.asked == [("solve/stream", {"verify": True})] + [
        ("solve/stream", {"verify": True, "nodeIds": ["y"]})] * 2
    # Past the build's time none is asked again, and one that ended for another reason has ended.
    for left, end in ((-1, spent(x="failed")), (60, _done(x="failed"))):
        client = Solving([_pass(1, "x"), *_tried("x", 1), end])
        assert _solved(client, left)[1] == {"x": 1}
        assert [path for path, _ in client.asked].count("solve/stream") == 1


def test_a_stream_followed_again_tells_every_try_again_and_each_counts_once():
    """A Solve goes on at the server while its stream is silent or lost, and
    the next one tells it from its start."""
    client = Solving([_pass(1, "x"), *_tried("x", 2), None], [*_tried("x", 1), None],
                     [_pass(1, "x"), *_tried("x", 3), _done(x="solved")])
    results, tries, _ = _solved(client)
    assert results == {"x": {"status": "solved"}} and tries == {"x": 3}
    assert [path for path, _ in client.asked] == ["solve/stream", "jobs/stream", "jobs/stream"]


def test_a_solve_that_goes_on_waiting_is_cancelled_since_nobody_is_there():
    """A download it waits for comes within the minute, and the next pass
    goes on with it; a person's pick never comes."""
    waits = [("solve_waiting", {"seconds": 10})]
    client = Solving([_pass(1, "x"), *waits * 5, _pass(2, "x"), *waits * 5, _done(x="solved")])
    assert _solved(client)[0] == {"x": {"status": "solved"}}
    assert [path for path, _ in client.asked] == ["solve/stream"]
    client = Solving([_pass(1, "x"), *waits * 8, _done(x="pending")])
    assert _solved(client)[0] == {"x": {"status": "pending"}}
    assert [path for path, _ in client.asked] == ["solve/stream", "solve/cancel"]


def test_a_solve_is_cancelled_once_at_its_time_and_followed_until_it_ends(monkeypatch):
    client = Solving([_pass(1, "x"), *_tried("x", 1), None], [_pass(1, "x"), *_tried("x", 2), _done(x="pending")])
    results, tries, _ = _solved(client, left=-1)
    assert results == {"x": {"status": "pending"}} and tries == {"x": 2}
    assert [path for path, _ in client.asked] == ["solve/stream", "solve/cancel", "jobs/stream"]
    # One that never ends is given up, so the builds after it are made.
    monkeypatch.setattr(live, "STOPS_S", 0)
    with pytest.raises(live.LiveEvalRefused, match="it went on for 0 minutes after it was stopped"):
        _solved(Solving([_pass(1, "x"), None]), left=-1)


def test_a_plan_with_nothing_to_solve_is_no_failure():
    results, tries, notes = _solved(Solving(409))
    assert (results, tries) == ({}, {}) and notes == ["nothing was solved: refused (409)"]
    with pytest.raises(live.LiveEvalRefused, match="refused \\(500\\)"):
        _solved(Solving(500))


def test_every_run_of_an_agent_is_found_in_a_chat_and_counted_once():
    child = {"executionId": "c", "pins": {"coord": "builder", "model": "m"}, "usage": {"inputTokens": 5, "outputTokens": 1},
             "status": "ok"}
    turns = [{"role": "user", "text": "draw"}, {"role": "agent", "execution": {
        "executionId": "t", "pins": {"coord": "planner", "model": "m"}, "status": "ok",
        "usage": {"inputTokens": 7, "outputTokens": 2, "cacheReadTokens": 3}, "delegations": [child]}},
        {"role": "agent", "execution": {"executionId": "s", "pins": {"coord": "planner", "model": "m"}, "usage": None,
                                        "status": "ok", "delegations": [child]}}]
    runs = {run["executionId"]: run for run in builds.agent_runs(turns)}
    assert {name: (run["coord"], run["model"]) for name, run in runs.items()} == {
        "t": ("planner", "m"), "c": ("builder", "m"), "s": ("planner", "m")}
    assert builds.spent(runs.values()) == {"inputTokens": 12, "outputTokens": 3, "cacheReadTokens": 3}


# --- the tab --------------------------------------------------------------------------


class _Page:
    """A page whose Run all goes for *going* looks, then has ended, its chart
    drawn *draws* looks later."""

    def __init__(self, going: int, draws: int = 0):
        self.going, self.draws, self.clicks = going, draws, 0

    def get_by_role(self, role, name):
        assert role == "button" and name.match("Run all nodes") and name.match("Cancel run")
        return self

    def click(self, timeout):
        self.clicks += 1

    def wait_for_timeout(self, ms):
        self.going -= 1

    def get_attribute(self, name):
        assert name == "data-run-active"
        return "true" if self.going >= 0 else None

    def evaluate(self, script):
        return {"nodes": {"load": {"shown": True, "output": None},
                          "chart": _shown("exec" if -self.going <= self.draws else "success")}}


def test_the_tab_waits_until_what_its_run_gave_has_drawn(monkeypatch):
    """Opus's first build of example 03 drew its line a moment after its run
    ended, and was called one whose chart drew nothing (53248372191)."""
    tab = skill_eval_tab.Tab("http://localhost:1", "http://localhost:2")
    page = tab._chrome._page = _Page(going=2, draws=9)
    assert tab.run_all()["chart"] == _shown()
    assert page.going == -(page.draws + skill_eval_tab.STILL)
    # One that never ends its drawing is told as it stands, and keeps no build waiting.
    monkeypatch.setattr(skill_eval_tab, "DRAWS_S", 0)
    tab._chrome._page = _Page(going=2, draws=10**9)
    assert tab.run_all()["chart"] == _shown("exec")


def test_the_tab_waits_until_its_run_all_has_ended(monkeypatch):
    tab = skill_eval_tab.Tab("http://localhost:1", "http://localhost:2")
    page = tab._chrome._page = _Page(going=7)
    assert tab.run_all() == {"load": {"shown": True, "output": None}, "chart": _shown()}
    assert page.clicks == 1 and page.going == -skill_eval_tab.STILL
    monkeypatch.setattr(skill_eval_tab, "RUNS_S", 0)
    tab._chrome._page = _Page(going=10**9)
    with pytest.raises(skill_eval_tab.Fault, match="Run all still went after"):
        tab.run_all()


class _Map(_Page):
    """A page with an Autark map, which a screenshot on a GPU leaves blank but
    while its canvas is painted in."""

    def __init__(self, paints: bool = True):
        super().__init__(going=0)
        self.paints, self.painted = paints, False

    def evaluate(self, script):
        if script == map_canvases.PAINT_MAP_CANVASES_JS and not self.paints:
            raise RuntimeError("the page went away")
        if script in (map_canvases.PAINT_MAP_CANVASES_JS, map_canvases.UNPAINT_MAP_CANVASES_JS):
            self.painted = script == map_canvases.PAINT_MAP_CANVASES_JS
            return 1
        return None

    def screenshot(self, path):
        Path(path).write_text("its map" if self.painted else "a blank map", encoding="utf-8")


def test_a_picture_of_the_tab_shows_its_maps(tmp_path):
    tab, kept = skill_eval_tab.Tab("http://localhost:1", "http://localhost:2"), tmp_path / "page.png"
    page = tab._chrome._page = _Map()
    tab.picture(kept, whole=True)
    assert kept.read_text(encoding="utf-8") == "its map" and not page.painted
    # One whose maps cannot be painted in is pictured all the same.
    tab._chrome._page = _Map(paints=False)
    tab.picture(kept)
    assert kept.read_text(encoding="utf-8") == "a blank map"

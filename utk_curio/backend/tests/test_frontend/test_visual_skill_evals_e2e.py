"""Playwright E2E: the skill evaluations' visual set, whose dataflow ran and is open in a Chrome tab when its question is asked.

``agent_eval.py skills --set visual`` runs here as the Skill evaluations
workflow runs it (``skill_eval_runner.run``): one worker, which is a backend,
the sandbox beside it, the built page and a Chrome of its own. The stack the
other browser tests drive takes no part.

The skill is a copy of one Curio ships with an ``evals/visual.json`` written
here. A loader makes sixteen buildings, which a Vega-Lite chart draws, taking a
click by the building's id, and an Autark map draws too, selecting by the same
id. Another loader makes four walks, one of which ends 1.8 m short of the next,
for a map of their own, whose network the worker checks again after the run, on
the sandbox that ran it. A third loads two street photos of the sample Curio
ships, which a Simple View shows. The model is a server of this module's
(:class:`Model`) behind an OpenAI-compatible API: it passes the trial of its
tools, misreads the trial of pictures once, picks no skill for a question,
looks at the chart, at the map and at a photo, selects buildings on the map and
answers; and it grades, failing each assertion that a check decides, so only
the checks can pass those.

The second question finds the worker's browser killed as it is asked: the run
is the test's fault, not a wrong answer. A capture then has a picture taken of
every view, and of the photo a check asks for, with no model at all. Last, a
tab whose page hangs, and one whose browser's driver does, are given up after
their limit.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pandas
import pytest

from .diagnostics import failure_dir
from .test_agent_view_select_map_e2e import MAP_SPEC, TALL, UNITS_CODE, _node

pytestmark = pytest.mark.accounts

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL, AGENT = "vega-lite-views", "agent.curio.view-analyst@1"
UNITS, CHART, MAP = "buildings", "heights-chart", "heights-map"
WALKS, WALKS_MAP = "walks", "walks-map"
PHOTOS, PHOTO_CARDS = "street-photos", "photo-cards"
#: Two photos of different photographers, whom each row names (``creator``).
SAMPLE = "data.curio.mapillary-sample"
PHOTOS_CODE = f'return curio_load_collection("{SAMPLE}").head(2)\n'
WALKS_CODE = """import geopandas as gpd
from shapely.geometry import LineString

# In metres: s1 ends 1.8 m short of s2.
lines = [[(0, 0), (100, 0), (200, 0)], [(100, 0), (100, 98.2)], [(0, 100), (200, 100)], [(200, 0), (200, 100)]]
walks = [LineString([(447000 + x, 4636000 + y) for x, y in line]) for line in lines]
rows = {"segment_id": [f"s{n}" for n in range(len(walks))], "length_m": [walk.length for walk in walks]}
return gpd.GeoDataFrame(rows, geometry=walks, crs="EPSG:32616").to_crs("EPSG:4326")
"""
WALKS_SPEC = json.dumps({"map": {"layerRefs": [{
    "dataRef": "input_0", "title": "Length, in metres", "getFnv": "length_m", "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateViridis", "isPick": True, "selectFields": ["segment_id"],
}]}}, indent=2)
#: The colour of the chart's bars, which nothing else in it has.
RED = (204, 0, 0)
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "width": 320, "height": 140,
    "params": [{"name": "picked", "select": {"type": "point", "fields": ["building_id"]}}],
    "mark": {"type": "bar", "color": "#cc0000"},
    "encoding": {"x": {"field": "building_id", "type": "ordinal"},
                 "y": {"field": "height_m", "type": "quantitative"}},
}, indent=2)
FLOW = {"dataflow": {
    "name": "Building heights", "task": "", "description": "", "packages": [], "datasets": [],
    "nodes": [
        _node(UNITS, "curio.builtin/data-loading", 0, 0, UNITS_CODE),
        _node(CHART, "curio.builtin/vis-vega", 700, 0, CHART_SPEC),
        _node(MAP, "curio.builtin/autk-grammar", 700, 600, MAP_SPEC),
        _node(WALKS, "curio.builtin/data-loading", 0, 1200, WALKS_CODE),
        _node(WALKS_MAP, "curio.builtin/autk-grammar", 700, 1200, WALKS_SPEC),
        _node(PHOTOS, "curio.builtin/data-loading", 0, 1800, PHOTOS_CODE),
        _node(PHOTO_CARDS, "curio.builtin/vis-simple", 700, 1800, ""),
    ],
    "edges": [{"id": f"reactflow__edge-{source}out-{view}in", "source": source, "target": view,
               "sourceHandle": "out", "targetHandle": "in"}
              for source, view in ((UNITS, CHART), (UNITS, MAP), (WALKS, WALKS_MAP), (PHOTOS, PHOTO_CARDS))],
}}

#: What a person clicked in the chart before asking, as their tab tells it.
SELECTED = [{"node": CHART, "field": "building_id", "rows": 1, "keys": [2001]}]
ASKED = "Which buildings are 80 m or taller? Select them on the map."
CLOSED = "What does the chart show, now that nobody has it open?"
ANSWER = "Twelve buildings are 80 m or taller. I selected them on the map."
VISUAL = {
    "skill_name": SKILL, "agent": AGENT, "dataflow": "evals/flow.json",
    "evals": [
        {"id": 1, "prompt": ASKED, "expected_output": "The twelve tall buildings, selected on the map.",
         "target": {"kind": "node", "node": CHART}, "selected": SELECTED,
         "network": {"node": WALKS_MAP, "tolerance": 3},
         "assertions": ["The agent saw the chart.", "The agent saw the map.",
                        "The buildings of 80 m and up are selected on the map, and no other.",
                        "The answer says how many buildings that is.", "The walks are as they were.",
                        "The agent saw the second photo."],
         "checks": [{"assertion": 1, "kind": "picture", "node": CHART},
                    {"assertion": 2, "kind": "picture", "node": MAP},
                    {"assertion": 3, "kind": "selection", "node": MAP, "field": "building_id", "values": TALL},
                    {"assertion": 5, "kind": "network", "left": [{"kind": "end", "line": "s1"}]},
                    {"assertion": 5, "kind": "network", "lines": ["s0", "s1", "s2", "s3"]},
                    {"assertion": 6, "kind": "picture", "node": PHOTO_CARDS, "row": 1}]},
        {"id": 2, "prompt": CLOSED, "expected_output": "What the chart shows.",
         "assertions": ["The answer names a building."]},
    ],
}
#: What the model does when it is asked, a call at a time, before it answers.
CALLS = [("view__picture", {"nodeId": CHART}), ("view__picture", {"nodeId": MAP}),
         ("node__output__picture", {"nodeId": PHOTO_CARDS, "row": 1}),
         ("view__select", {"nodeId": MAP, "where": {"column": "height_m", "op": ">=", "value": 80}})]


def _chunks(text: str, call: tuple | None):
    """A reply as an OpenAI-compatible server streams it: its text, or its one
    call, then why it ended and what it spent."""
    def chunk(delta: dict, reason: str | None = None) -> dict:
        return {"id": "chat-1", "object": "chat.completion.chunk", "created": 0, "model": "looker",
                "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}

    if call:
        function = {"name": call[0], "arguments": json.dumps(call[1])}
        yield chunk({"role": "assistant", "tool_calls": [
            {"index": 0, "id": f"call-{uuid.uuid4().hex[:8]}", "type": "function", "function": function}]})
    else:
        yield chunk({"role": "assistant", "content": text})
    yield chunk({}, "tool_calls" if call else "stop")
    yield {**chunk({}), "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}


def _of_the_workers_browser() -> list:
    """The processes of the browser of the worker this test's run started,
    each after what it is: ``driver``, Playwright's, or its own name."""
    import psutil

    children, found = [], []
    for process in psutil.Process().children(recursive=True):
        with contextlib.suppress(psutil.Error):
            if any(part.endswith("skill_eval_worker.py") for part in process.cmdline()):
                children += process.children(recursive=True)
    for child in children:
        with contextlib.suppress(psutil.Error):
            found.append(("driver" if "run-driver" in child.cmdline() else child.name().lower(), child))
    return found


def _kill_the_workers_browser() -> int:
    """End that browser, as a crash ends one; how many of its processes there were."""
    import psutil

    found = [process for what, process in _of_the_workers_browser() if "chrome" in what]
    for process in found:
        with contextlib.suppress(psutil.Error):
            process.kill()
    return len(found)


def _started_with() -> dict:
    """The names of the variables that browser's processes started with, by
    what each is, but for one that shows none, as a sandboxed one of Chrome's."""
    import psutil

    held: dict = {}
    for what, process in _of_the_workers_browser():
        with contextlib.suppress(psutil.Error):
            held.setdefault(what, set()).update(process.environ())
    return held


class Model:
    """A model behind an OpenAI-compatible API on this computer, and what it was sent."""

    def __init__(self):
        self.key = uuid.uuid4().hex + uuid.uuid4().hex
        #: The keys it was asked with, each request of a run's turn, and the prompts it graded.
        self.keys, self.turns, self.graded, self.killed = set(), [], [], []
        #: The question of each pick it was asked for.
        self.picks: list = []
        #: How many times it was shown the trial's picture, and what the browser of its last run started with.
        self.trials, self.started_with = 0, {}
        model = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                model.keys.add(self.headers.get("Authorization", "").removeprefix("Bearer "))
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                reply = model.answer(body["messages"], [tool["function"]["name"] for tool in body.get("tools") or []])
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in _chunks(*reply):
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

            def log_message(self, *_args):
                """Nothing: a request's line would hold no more than its path."""

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, messages: list, tools: list) -> tuple:
        """The reply to *messages*, as ``(text, call)``."""
        said = json.dumps(messages)
        if len(tools) == 1:  # the trial of its tools
            return "", (tools[0], {})
        pictures = sum(said.count(f"data:image/{kind};base64,") for kind in ("png", "jpeg"))
        if not tools and pictures:  # the trial of its sight, which it misreads the first time
            self.trials += 1
            return "47" if self.trials > 1 else "It shows a street.", None
        if not tools and "<available_skills>" in said:  # which skills its question needs, before its turn
            self.picks.append(next(prompt for prompt in (ASKED, CLOSED) if prompt in said))
            return "none", None
        if not tools:
            self.graded.append(next(prompt for prompt in (ASKED, CLOSED) if prompt in said))
            passed = [False, False, False, True, False, False] if ASKED in said else [True]
            return json.dumps({"assertion_results": [
                {"text": "", "passed": one, "evidence": "the test's grader"} for one in passed]}), None
        done = sum(message["role"] == "tool" for message in messages)
        self.turns.append({"asked": ASKED if ASKED in said else CLOSED, "done": done,
                           "pictures": pictures, "messages": messages})
        if CLOSED in said:
            if done:
                return "I could not see it.", None
            self.started_with = _started_with()
            self.killed.append(_kill_the_workers_browser())
            return "", CALLS[0]
        return ("", CALLS[done]) if done < len(CALLS) else (ANSWER, None)

    def asked(self, prompt: str) -> list:
        return [turn for turn in self.turns if turn["asked"] == prompt]


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _run(out: Path, endpoint: dict, scope: dict) -> SimpleNamespace:
    """``agent_eval.py skills`` on *scope* of the visual set of one skill, on
    one worker whose endpoint is *endpoint*, as variables: its exit code and
    its folder."""
    from utk_curio.backend.app.agents.evaluation import skill_evals
    from utk_curio.tools import skill_eval_runner

    skill = out / SKILL
    (skill / "evals").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "skills" / SKILL / "SKILL.md", skill)
    (skill / "evals" / "visual.json").write_text(json.dumps(VISUAL), encoding="utf-8")
    (skill / "evals" / "flow.json").write_text(json.dumps(FLOW), encoding="utf-8")
    (out / "scope.json").write_text(json.dumps({"set": "visual", **scope}), encoding="utf-8")
    args = argparse.Namespace(skills="", pilot=None, runs=1, jobs=1, only=None, out=out / "runs", resume=None,
                              full_trigger_runs=False, hand=False, scope=out / "scope.json")
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(skill_evals, "skill_folders", lambda: (skill,))
        for name in ("CURIO_EVAL_BASE_URL", "CURIO_EVAL_API_KEY", "CURIO_EVAL_MODEL", "CURIO_EVAL_GRADER_MODEL"):
            patched.delenv(name, raising=False)
        for name, value in endpoint.items():
            patched.setenv(name, value)
        code = skill_eval_runner.run(args)
    (folder,) = (out / "runs").glob("skills-*")
    return SimpleNamespace(code=code, folder=folder)


MEASURES = {"measures": {SKILL: {"kinds": ["task"], "runs": 1, "conditions": ["with_skill"]}}}


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """The skill's two questions, each asked once with the skill."""
    model = Model()
    try:
        endpoint = {"CURIO_EVAL_BASE_URL": model.url, "CURIO_EVAL_API_KEY": model.key, "CURIO_EVAL_MODEL": "looker"}
        yield SimpleNamespace(model=model, **vars(_run(tmp_path_factory.mktemp("visual"), endpoint, MEASURES)))
    finally:
        model.server.shutdown()


@contextlib.contextmanager
def _kept_when_it_fails(request, folder: Path):
    """Keep the run's folder, its logs and its tab's last look among them,
    beside what else a failed test leaves, and say what its logs end with."""
    try:
        yield
    except BaseException:
        shutil.copytree(folder, Path(failure_dir(request.node.nodeid)) / "run", dirs_exist_ok=True)
        for log in sorted((folder / "logs").glob("*.log")):
            print(f"--- {log.name}\n" + "\n".join(log.read_text(encoding="utf-8").splitlines()[-25:]))
        raise


def _pixels(path: Path) -> tuple:
    """The share of the pixels of the picture at *path* that are opaque, and those pixels."""
    from PIL import Image

    pixels = list(Image.open(path).convert("RGBA").get_flattened_data())
    solid = [pixel[:3] for pixel in pixels if pixel[3] >= 250]
    return len(solid) / len(pixels), solid


def _assert_the_pictures_are_drawn(outputs: Path, names: list) -> None:
    """``pictures/`` holds *names*: the chart, its red bars drawn, then maps
    and photos, each opaque and in many colours
    (``node_drawings.assert_autark_map_drawn``)."""
    chart, *others = sorted((outputs / "pictures").iterdir())
    assert [path.name for path in (chart, *others)] == names
    bars = _pixels(chart)[1].count(RED)
    assert bars > 500, f"the chart's picture holds {bars} pixels of its bars"
    for path in others:
        opaque, drawn = _pixels(path)
        assert opaque > 0.5 and len(set(drawn)) > 8, f"{path.name}: {opaque:.0%} opaque, {len(set(drawn))} colours"


def test_a_question_finds_its_dataflow_ran_and_open_and_its_checks_read_what_the_agent_saw_and_selected(ran, request):
    model, outputs = ran.model, ran.folder / SKILL / "eval-1" / "with_skill" / "run-1" / "outputs"
    with _kept_when_it_fails(request, ran.folder):
        record = _json(outputs.parent / "run.json")
        assert "error" not in record and (ran.code, record["attempts"]) == (0, 1), record
        # It misread the trial's picture once, was shown it again, and never after that.
        assert (record["takesPictures"], model.trials, record["used"]) == (True, 2, True), record
        # Each question asked for its pick, the second in both of its tries, and the record says how long it took.
        assert model.picks == [ASKED, CLOSED, CLOSED]
        assert record["pickedSkills"] == [] and 0 <= record["pickSeconds"] < record["seconds"], record

        # The request after each look carries the picture it gave, and each later one keeps it.
        turns = model.asked(ASKED)
        assert [(turn["done"], turn["pictures"]) for turn in turns] == [(0, 0), (1, 1), (2, 2), (3, 3), (4, 3)]
        # Beside the question: the chart, as it stands in the tab, and what the person selected there.
        said = "\n".join(str(message["content"]) for message in turns[0]["messages"])
        assert "Selections in the user's views: " + json.dumps(SELECTED, separators=(",", ":")) in said
        chart = json.loads(said.split("Target node: ", 1)[1].split("\n")[0])
        assert chart["current_input"].startswith("geodataframe from artifact "), chart
        assert chart["current_output"].startswith("success: geodataframe artifact "), chart

        _assert_the_pictures_are_drawn(outputs, ["01.png", "02.png", "03.jpg"])
        state = _json(outputs / "state.json")
        assert [(shown["node"], shown["row"], shown["file"]) for shown in state["pictures"]] == [
            (CHART, None, "pictures/01.png"), (MAP, None, "pictures/02.png"), (PHOTO_CARDS, 1, "pictures/03.jpg")]
        # The photo is credited to the photographer its own row names, and to no other.
        index = pandas.read_parquet(REPO_ROOT / "datasets" / f"{SAMPLE}@1" / "data" / "index.parquet")
        first, second = index.creator[:2]
        assert [shown["credit"] for shown in state["pictures"]] == [None, None, second], state["pictures"]
        assert first != second, "the two photos no longer tell whose credit it is"
        ((_view, entry),) = state["selections"][MAP].items()
        assert (entry["field"], sorted(entry["values"])) == ("building_id", TALL)
        network = state["network"]
        assert [(one["kind"], one["line"], one["to"]) for one in network["problems"]] == [("end", "s1", "s2")], network
        assert (network["key"], network["lines"]) == ("segment_id", ["s0", "s1", "s2", "s3"])
        assert [call["arguments"] for call in _json(outputs / "all-calls.json")] == [asked for _, asked in CALLS]
        # What it changed is the agent's alone, and nothing the tab wrote as it opened.
        ((changed,),) = _json(outputs / "changes.json")["changed"]["nodes"].values()
        assert (changed["id"], list(changed["changes"])) == (MAP, ["metadata.sharedSelections"]), changed

        # The grader failed what the checks decide, and passed the rest: the score is the checks'.
        scored = _json(ran.folder / "benchmark.json")
        assert scored["cases"][f"{SKILL}/1"]["with_skill"] == [1.0], scored
        assert [item["assertion"] for item in scored["disagreements"]] == [1, 2, 3, 5, 6]
        assert _json(ran.folder / "run.json")["set"] == "visual"
        assert f"| {SKILL} | 100% " in (ran.folder / "summary.md").read_text(encoding="utf-8")

        assert model.keys == {model.key}
        leaked = [path for path in ran.folder.rglob("*") if path.is_file() and model.key.encode() in path.read_bytes()]
        assert not leaked, leaked


def test_a_run_whose_tab_closed_is_the_tests_fault_and_is_not_graded(ran, request):
    folder = ran.folder / SKILL / "eval-2" / "with_skill" / "run-1"
    with _kept_when_it_fails(request, ran.folder):
        record = _json(folder / "run.json")
        assert len(ran.model.killed) == 2 and all(ran.model.killed), ran.model.killed
        # Tried once more, in a new browser, which was killed too.
        assert record["attempts"] == 2 and "the tab sent no picture: " in record["fault"], record
        assert record["error"].startswith("a fault of the test, not of the model: "), record
        assert "grading" not in record and not (folder / "grading.json").exists()
        assert ran.model.graded == [ASKED]
        scored = _json(ran.folder / "benchmark.json")
        assert f"{SKILL}/2" not in scored["cases"] and scored["overall"]["errors"]["count"] == 1, scored


def test_the_browser_and_its_driver_start_with_neither_the_endpoint_nor_its_key(ran):
    held = ran.model.started_with
    assert "PATH" in held.get("driver", ()) and "PATH" in held.get("chrome", ()), held
    assert not {"CURIO_EVAL_BASE_URL", "CURIO_EVAL_API_KEY"} & set().union(*held.values())


def test_a_capture_takes_a_picture_of_every_view_and_asks_no_model(tmp_path, request):
    ran = _run(tmp_path, {}, {**MEASURES, "capture": True})
    with _kept_when_it_fails(request, ran.folder):
        (path,) = ran.folder.glob(f"{SKILL}/capture/*/run-1/run.json")
        record = _json(path)
        assert ran.code == 0 and "error" not in record, record
        assert (record["pickedSkills"], record["pickSeconds"]) == (None, None), record
        # Every view, then the photo a check asks for, in the row that names it.
        assert [(look["node"], look.get("row")) for look in record["looks"]] == [
            (CHART, None), (MAP, None), (WALKS_MAP, None), (PHOTO_CARDS, 1)]
        _assert_the_pictures_are_drawn(path.parent / "outputs", ["01.png", "02.png", "03.png", "04.jpg"])


def test_the_workflows_check_finds_chrome_drawing_on_the_gpu():
    """``skill_eval_tab.py`` alone, which the Skill evaluations workflow runs
    before the first question: this job's runner has WebGPU on its GPU."""
    ran = subprocess.run([sys.executable, str(REPO_ROOT / "utk_curio" / "tools" / "skill_eval_tab.py")],
                         capture_output=True, text=True, timeout=300, check=False)
    assert ran.returncode == 0 and ran.stdout.startswith("OK: Chrome draws on "), (ran.stdout, ran.stderr[-2000:])


#: A dataflow's page as a tab reads one, its one node drawn. That of the dataflow ``hangs`` starts, once it
#: loaded, a script that never ends.
PAGE = b"""<!doctype html><div data-curio-room-role="owner"></div><div class="react-flow__node" data-id="n"></div>
<script>
window.__curio_awareness = {};
window.__curio_reactFlow = { getNodes: () => [{ id: 'n', data: { output: { code: 'success' } } }] };
if (location.pathname.endsWith('/hangs')) addEventListener('load', () => setTimeout(() => { for (;;); }, 300));
</script>"""


@pytest.fixture()
def pages():
    """The address of a server whose every page is :data:`PAGE`."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE)

        def log_message(self, *_args):
            """Nothing."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://localhost:{server.server_address[1]}"
    server.shutdown()


def _still_going(processes: list) -> list:
    """Those of *processes* that run: a zombie, which only waits to be reaped, runs nothing."""
    import psutil

    going = []
    for process in processes:
        with contextlib.suppress(psutil.Error):
            if process.status() != psutil.STATUS_ZOMBIE:
                going.append(process)
    return going


@pytest.mark.parametrize("hangs", ["the page", "the driver"])
def test_a_tab_that_hangs_is_given_up_with_its_browser_and_the_next_opens_in_another(pages, monkeypatch, hangs):
    import psutil

    from utk_curio.tools import skill_eval_tab

    def threads() -> int:
        return sum(thread.name == "skill-eval-tab" for thread in threading.enumerate())

    def opened(dataflow: str) -> str:
        return tab.open(dataflow, "token", {"n": "Its node"}, ["n"])["n"]["output"]["code"]

    others, waiting = set(psutil.Process().children()), threads()
    tab = skill_eval_tab.Tab(pages, "")
    try:
        assert opened("opens") == "success"
        (driver,) = set(psutil.Process().children()) - others
        started = [driver, *driver.children(recursive=True)]
        with pytest.raises(skill_eval_tab.Fault, match="the tab did not answer in "), monkeypatch.context() as soon:
            for limit in ("LAUNCHES_S", "OPENS_S", "ENDS_S"):
                soon.setattr(skill_eval_tab, limit, 5)
            if hangs == "the page":
                opened("hangs")
            else:
                driver.suspend()
                tab.close()
        # Nothing of the browser given up goes on, nor does the thread that waited for it.
        until = time.monotonic() + 10
        while (_still_going(started) or threads() > waiting + 1) and time.monotonic() < until:
            time.sleep(0.1)
        assert len(started) > 1 and not _still_going(started)
        assert threads() == waiting + 1
        assert opened("opens") == "success"
    finally:
        tab.close(browser=True)


def test_nothing_a_run_started_outlives_it(ran):
    import psutil

    left = []
    for process in psutil.Process().children(recursive=True):
        with contextlib.suppress(psutil.Error):
            command = " ".join(process.cmdline())
            if any(name in command for name in ("skill_eval_worker", "utk_curio.sandbox.server", "static_server")):
                left.append(command[:200])
    assert not left, left

"""The report of whole builds: what each model's builds came to, what they cost, and what fails the run.

``scripts/builds_report.py`` reads the folders ``agent_eval.py run`` leaves for
each model and writes the page and the summary of the Skill evaluations
workflow's job ``builds``. These hand it folders made here and read both.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load(name: str):
    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_scripts_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


report = _load("builds_report")

OPUS, GEMMA = "claude-opus-5-6", "openai/gemma-4"
SCOPE = {"measure": "builds", "set": "builds", "builds": ["widget", "vega"], "why": ["the dispatch asked for builds"],
         "uncovered": {"07-autark-gpu-shader": "gpu"}}
TRACE = "Traceback (most recent call last):\n  File \"node.py\", line 2\nKeyError: '<year>'"


def _build(out: Path, model: str, name: str, *, works: bool | None = True, problems=(), **more) -> None:
    from PIL import Image

    wrong = {problem["part"] for problem in problems}
    folder = out / "results" / report.shared.slug(model) / "eval-1" / name
    folder.mkdir(parents=True)
    (folder / "build.json").write_text(json.dumps({
        "fixtureId": name, "works": works, "problems": list(problems), "request": f"Draw <{name}> for me.",
        "parts": {part: part not in wrong for part in ("built", "ran", "drew")}, "latencyMs": 900_000, "agentsMs": 150_000,
        "usage": {"inputTokens": 0, "outputTokens": 0}, "score": None, **more}), encoding="utf-8")
    Image.new("RGB", (1600, 900), "white").save(folder / "page.png")


def _reported(out: Path, models, scope=SCOPE, **more):
    runs, problems = report.build(out, list(models), scope=scope, **more)
    return runs, problems, (out / "summary.md").read_text(encoding="utf-8"), (out / report.PAGE).read_text(encoding="utf-8")


def test_each_build_has_its_row_and_each_model_its_total(tmp_path):
    used = {"inputTokens": 1_000_000, "outputTokens": 50_000, "cacheReadTokens": 600_000}
    _build(tmp_path, OPUS, "widget", usage=used, score={"total": 0.92})
    _build(tmp_path, OPUS, "vega", works=False, usage={"inputTokens": 500_000, "outputTokens": 10_000}, score={"total": 0.5},
           problems=[{"part": "ran", "node": "n", "name": "Load violations", "error": TRACE}])
    _build(tmp_path, GEMMA, "widget", usage=used)
    _, problems, summary, page = _reported(tmp_path, [OPUS, GEMMA])
    # Cached reads at their own rate: 0.4 M at $4, 0.6 M at $0.20 and 0.05 M at $20.
    assert ("| widget | claude-opus-5-6 | yes | yes | yes | yes | 92% | 2.5 | 1,000,000 in (600,000 cached), 50,000 out | $2.72 |"
            in summary)
    assert "| vega | claude-opus-5-6 | no | yes | no | yes | 50% | 2.5 | 500,000 in, 10,000 out | $2.20 |" in summary
    assert ("| claude-opus-5-6 | 1 of 2 | 2 of 2 | 1 of 2 | 2 of 2 | 71% | 5 | 1,500,000 in (600,000 cached), 60,000 out | $4.92 |"
            in summary)
    # A model with no price has none invented, and a build with no result says so.
    assert "| widget | openai/gemma-4 | yes | yes | yes | yes |  | 2.5 | 1,000,000 in (600,000 cached), 50,000 out |  |" in summary
    assert "| vega | openai/gemma-4 | no result |" in summary
    assert "- 07-autark-gpu-shader: gpu" in summary and "07-autark-gpu-shader: gpu" in page
    # A build that does not work is a measure, and fails nothing; one that is not there does.
    assert problems == ["openai/gemma-4: 1 of 2 have no result: vega"]


def test_the_page_shows_each_request_its_picture_and_every_error_whole(tmp_path):
    _build(tmp_path, OPUS, "widget", pageSaid=["a warning of a page that worked"], nodes=[
        {"name": "Plain <map>", "page": {"error": "rendered nothing: no geometry", "meant": True}},
        {"name": "Bars", "page": {"error": None}}, {"name": "Never opened"}])
    _build(tmp_path, OPUS, "vega", works=False, pageSaid=["WebGL: <context> lost"],
           problems=[{"part": "ran", "node": "n", "name": "Load violations", "error": TRACE},
                     {"part": "built", "error": "the dataflow has no node"}])
    _, _, _, page = _reported(tmp_path, [OPUS], run_url="https://ci.example.test/runs/7")
    assert "Draw &lt;widget&gt; for me." in page and page.count('<img src="data:image/jpeg;base64,') == 2
    assert "<b>ran</b>, Load violations: <pre>Traceback" in page and "KeyError: &#x27;&lt;year&gt;&#x27;</pre>" in page
    assert "<b>built</b>, the dataflow: the dataflow has no node" in page
    assert "Plain &lt;map&gt; draws nothing, as it is meant to: rendered nothing: no geometry" in page
    assert page.count("as it is meant to") == 1
    assert "WebGL: &lt;context&gt; lost" in page and "a warning of a page that worked" not in page
    assert '<a href="#vega">vega</a>' in page and '<h2 id="vega">vega</h2>' in page
    assert 'href="https://ci.example.test/runs/7"' in page and "CC BY-SA 4.0" in page


def test_what_kept_a_build_from_being_measured_fails_the_run(tmp_path):
    _build(tmp_path, OPUS, "widget", works=None, error="POST /api/projects -> 500: {}")
    _build(tmp_path, OPUS, "vega", works=None, fault="the tab did not answer in 20 s")
    probes = {OPUS: {"ok": True, "seconds": 1.0}, GEMMA: {"ok": False, "error": "APITimeoutError"}}
    _, problems, _, page = _reported(tmp_path, [OPUS, GEMMA], probes=probes, exits={OPUS: 1})
    assert problems == [f"{OPUS}'s driver ended with 1", f"{OPUS}: 2 of 2 could not be judged: widget, vega",
                        f"{GEMMA} did not answer its probe: APITimeoutError"]
    assert "It could not be judged: the tab did not answer in 20 s" in page


def test_a_build_known_not_to_work_says_so_though_chrome_never_showed_it(tmp_path):
    _build(tmp_path, OPUS, "widget", works=False, fault="the tab did not answer in 20 s",
           problems=[{"part": "ran", "node": "n", "name": "Load violations", "error": TRACE}])
    _build(tmp_path, OPUS, "vega")
    _, problems, _, page = _reported(tmp_path, [OPUS])
    assert problems == [] and "Chrome did not show it: the tab did not answer in 20 s" in page
    assert "It could not be judged" not in page


@pytest.mark.parametrize("works, fails", [(True, []), (False, ["1 of the dataflows Curio ships do not work: vega"])])
def test_a_capture_fails_for_a_shipped_dataflow_that_does_not_work(tmp_path, works, fails):
    _build(tmp_path, "no-model", "widget")
    _build(tmp_path, "no-model", "vega", works=works, problems=[] if works else [
        {"part": "drew", "node": "n", "name": "Bars", "error": "rendered nothing: no marks"}])
    _, problems, summary, page = _reported(tmp_path, ["no-model"], {**SCOPE, "capture": True})
    assert problems == fails
    # It asked no model and compares nothing, so neither is a column.
    assert "| Build | Works | Ran | Drew | Minutes |" in summary and "Tokens" not in summary and "How close" not in summary
    assert "with no model asked" in page


def test_the_report_can_be_written_again_from_its_folder(tmp_path, capsys):
    for name in SCOPE["builds"]:
        _build(tmp_path, OPUS, name)
    (tmp_path / "scope.json").write_text(json.dumps(SCOPE), encoding="utf-8")
    assert report.main([str(tmp_path)]) == 0
    assert "| claude-opus-5-6 | 2 of 2 |" in capsys.readouterr().out

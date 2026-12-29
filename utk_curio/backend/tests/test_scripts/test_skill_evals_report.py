"""The Skill evaluations workflow's report, and what fails a run of it.

``scripts/skill_evals_report.py`` reads each model's ``agent_eval.py skills``
folder and writes ``curio-skill-evals-report.html``, the job summary and each
model's numbers for the next runs to compare with; its :func:`gate` decides
whether the run fails. These feed it run folders made up here, shaped as the
runner writes them, and check the real floors and prices files' shape.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load(name: str):
    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_scripts_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


report = _load("skill_evals_report")

WHOLE = {"kinds": ["trigger", "task"], "runs": 3, "conditions": ["with_skill", "without_skill"], "cases": None}
SMOKE = {"kinds": ["task"], "runs": 1, "conditions": ["with_skill"], "cases": 1}
HAIKU, GEMMA = "claude-haiku-5-5", "gemma4"


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _turn(protocol: str) -> dict:
    return {"role": "agent", "text": "Done.", "execution": {"pins": {"toolProtocol": protocol}}}


def _results(out: Path) -> Path:
    """One model's run folder: trees measured whole (a failed assertion, a cut
    call, a fenced turn and a trigger run left in an error), birds by its
    smoke case."""
    folder = out / "results" / report.slug(HAIKU) / "skills-20261104-200000"
    _write(folder / "run.json", {"run": folder.name, "model": HAIKU, "runs": 3, "kinds": ["trigger", "task"],
                                 "commit": "abc123", "measures": {"trees": WHOLE, "birds": SMOKE}})
    _write(folder / "summary.json", {"finished": "2026-11-04T21:00:00+00:00", "skills": [
        {"skill": "trees", "errors": 1,
         "triggers": {"queries": 2, "judged": 1, "passed": 1, "should_trigger_rate": 0.5,
                      "should_not_trigger_rate": 0.0, "errors": 1, "runs": 5, "handed_off": 0},
         "benchmark": {"with_skill": {"pass_rate": {"mean": 0.5}, "runs": 2, "used": {"runs": 1}},
                       "without_skill": {"pass_rate": {"mean": 0.25}, "runs": 2}}},
        {"skill": "birds", "errors": 0, "triggers": None,
         "benchmark": {"with_skill": {"pass_rate": {"mean": 0.5}, "runs": 1, "used": {"runs": 1}},
                       "without_skill": {"pass_rate": {"mean": None}, "runs": 0}}},
    ]})
    run = folder / "trees" / "eval-1" / "with_skill" / "run-1"
    _write(run / "run.json", {
        "kind": "task", "skill": "trees", "key": "eval-1/with_skill/run-1", "condition": "with_skill", "run": 1,
        # The first asked for the pick of the message's skills, which its own small limit cut: no call counts it.
        "case": 1, "seconds": 90.0, "modelCalls": [
            {"pick": True, "outputTokens": 96, "cut": True}, {"outputTokens": 10, "cut": True}, {"outputTokens": 20}],
        "timing": {"input_tokens": 1_000_000, "output_tokens": 100_000},
        "grading": {"assertion_results": [
            {"text": "The answer names the <b>oak</b>.", "passed": False, "evidence": "It names elms."},
            {"text": "The answer counts trees.", "passed": True, "evidence": "12 trees."}],
            "summary": {"passed": 1, "failed": 1, "total": 2, "pass_rate": 0.5},
            "grader": {"model": HAIKU, "attempts": 1, "inputTokens": 1_000_000, "outputTokens": 100_000}},
    })
    _write(run / "transcript.json", [{"role": "user", "text": "Count."}, _turn("native"), _turn("fenced")])
    trigger = folder / "trees" / "triggers" / "q01" / "run-1"
    _write(trigger / "run.json", {"kind": "trigger", "skill": "trees", "key": "triggers/q01/run-1", "run": 1,
                                  "query": 1, "error": "the run answered 502: Connection error.", "seconds": 30.0,
                                  "modelCalls": [], "timing": {"input_tokens": 0, "output_tokens": 0}})
    smoke = folder / "birds" / "eval-1" / "with_skill" / "run-1"
    _write(smoke / "run.json", {
        "kind": "task", "skill": "birds", "key": "eval-1/with_skill/run-1", "condition": "with_skill", "run": 1,
        "case": 1, "seconds": 60.0, "modelCalls": [{"outputTokens": 5}],
        "timing": {"input_tokens": 0, "output_tokens": 0},
        "grading": {"assertion_results": [{"text": "It counts robins.", "passed": True, "evidence": ""}],
                    "summary": {"passed": 1, "failed": 0, "total": 1, "pass_rate": 1.0}}})
    _write(smoke / "transcript.json", [_turn("native")])
    return folder


def _twice(folder: Path) -> None:
    """Each test case's run with the skill, run a second time: a compare
    pairs only the cases both runs measured more than once."""
    for run in sorted(folder.glob("*/eval-*/with_skill/run-1")):
        shutil.copytree(run, run.with_name("run-2"))


def _config(tmp_path: Path) -> tuple[Path, Path, Path]:
    floors, prices, previous = tmp_path / "floors.json", tmp_path / "prices.json", tmp_path / "previous"
    _write(floors, {"floors": {HAIKU: {"trees": 0.6, "birds": 0.9}}})
    _write(prices, {"prices": {HAIKU: {"input": 0.10, "output": 0.50}}})
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {"trees": {"with_skill": 0.4}}})
    return floors, prices, previous


def test_a_model_s_name_becomes_a_folder_and_artifact_name():
    assert report.slug("openai/Qwen/Qwen3.8-27B") == "openai-Qwen-Qwen3.8-27B"
    assert report.slug(HAIKU) == HAIKU


def test_each_skill_is_read_from_its_summary_and_its_runs_records(tmp_path):
    floors, prices, previous = _config(tmp_path)
    folder = _results(tmp_path)
    run = report.read_model(HAIKU, report.run_folder(folder.parent), floors=report.load_config(floors, "floors"),
                            previous=json.loads((previous / f"{HAIKU}.json").read_text(encoding="utf-8")),
                            price=report.load_config(prices, "prices")[HAIKU])
    rows = {row.skill: row for row in run.rows}
    trees, birds = rows["trees"], rows["birds"]
    assert (trees.with_rate, trees.without_rate, round(trees.delta, 4), trees.used) == (0.5, 0.25, 0.25, 1)
    assert trees.whole and not birds.whole
    assert (trees.runs, trees.errors, trees.model_calls, trees.cut_calls) == (2, 1, 2, 1)
    assert dict(trees.turns) == {"native": 1, "fenced": 1}
    # The grader's tokens count too.
    assert (trees.input_tokens, trees.output_tokens) == (2_000_000, 200_000)
    assert round(run.dollars, 4) == round((2_000_000 * 0.10 + 200_000 * 0.50) / 1e6, 4)
    assert report._change(trees) == "+10"
    assert [failure["assertion"] for failure in trees.failures] == ["The answer names the <b>oak</b>."]
    assert trees.failures[0]["path"] == f"{HAIKU}/{folder.name}/trees/eval-1/with_skill/run-1"
    assert trees.triggers["should_trigger_rate"] == 0.5 and birds.triggers is None


def test_the_node_fails_on_a_probe_an_error_and_a_runner_and_a_floor_only_informs(tmp_path):
    floors, prices, previous = _config(tmp_path)
    _results(tmp_path)
    runs, problems = report.build(tmp_path, [HAIKU, GEMMA], scope={"measure": "changed", "why": ["trees changed"]},
                                  probes={HAIKU: {"ok": True, "seconds": 1.2},
                                          GEMMA: {"ok": False, "error": "APIConnectionError: Connection error."}},
                                  exits={HAIKU: 1}, previous=previous, floors=floors, prices=prices)
    text = "\n".join(problems)
    assert f"{GEMMA} did not answer its probe: APIConnectionError" in text
    assert f"{HAIKU}'s runner ended with 1" in text
    assert f"{HAIKU}: 1 run(s) left in an error" in text and "triggers/q01/run-1" in text
    assert len(problems) == 3
    # trees passed 50% with the skill, under its floor of 60%: the report says so, and nothing fails.
    summary = (tmp_path / report.SUMMARY).read_text(encoding="utf-8")
    assert "floor" not in text and "60% (under)" in summary
    # birds is under its floor too, but its smoke case is held to no floor.
    assert "90% (under)" not in summary


def test_a_skill_shown_worse_than_main_s_last_run_fails_the_run(tmp_path):
    """A run fails where the paired compare with main's last run of the
    model shows a skill worse, and passes where it shows none different."""
    from utk_curio.backend.app.agents.evaluation import benchmark

    floors, prices, previous = _config(tmp_path)
    folder = _results(tmp_path)
    (folder / "trees" / "triggers").joinpath("q01", "run-1", "run.json").unlink()
    _twice(folder)
    scored = benchmark.score(folder)
    higher = json.loads(json.dumps(scored))
    for entry in higher["cases"].values():
        entry["with_skill"] = [1.0 for _ in entry.get("with_skill") or []]
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {}, "benchmark": higher})
    probes = {HAIKU: {"ok": True, "seconds": 1.0}}
    runs, problems = report.build(tmp_path, [HAIKU], scope={}, probes=probes, exits={HAIKU: 0},
                                  previous=previous, floors=floors, prices=prices)
    # trees passed half of what main's run passed whole; birds passed all, as main did.
    assert runs[0].compared["skills"]["trees"]["success"]["verdict"] == benchmark.WORSE
    assert problems == [f"{HAIKU}: trees is shown worse than main's last run: success -50 [-50, -50] points"]
    assert "**Failed:**" in (tmp_path / report.SUMMARY).read_text(encoding="utf-8")
    # The same run against main's own numbers shows nothing different, and passes.
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {}, "benchmark": scored})
    _, problems = report.build(tmp_path, [HAIKU], scope={}, probes=probes, exits={HAIKU: 0},
                               previous=previous, floors=floors, prices=prices)
    assert problems == []
    # A smoke run, each case once, is paired with nothing: one failed run shows no skill worse.
    for second in folder.glob("*/eval-*/with_skill/run-2"):
        shutil.rmtree(second)
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {}, "benchmark": higher})
    _, problems = report.build(tmp_path, [HAIKU], scope={}, probes=probes, exits={HAIKU: 0},
                               previous=previous, floors=floors, prices=prices)
    assert problems == []


def test_a_run_with_nothing_wrong_passes(tmp_path):
    floors, prices, previous = _config(tmp_path)
    folder = _results(tmp_path)
    (folder / "trees" / "triggers").joinpath("q01", "run-1", "run.json").unlink()
    _write(floors, {"floors": {HAIKU: {"trees": 0.5}}})
    _, problems = report.build(tmp_path, [HAIKU], scope={}, probes={HAIKU: {"ok": True, "seconds": 1.0}},
                               exits={HAIKU: 0}, previous=previous, floors=floors, prices=prices)
    assert problems == []
    assert "**Passed:**" in (tmp_path / report.SUMMARY).read_text(encoding="utf-8")


def test_the_page_the_summary_and_the_numbers_later_runs_compare_with(tmp_path):
    floors, prices, previous = _config(tmp_path)
    _results(tmp_path)
    report.build(tmp_path, [HAIKU, GEMMA], scope={"measure": "changed", "why": ["trees changed"]},
                 probes={HAIKU: {"ok": True, "seconds": 1.2}, GEMMA: {"ok": False, "error": "502"}},
                 previous=previous, floors=floors, prices=prices, run_url="https://example.invalid/run/1",
                 page_url="https://example.invalid/page")
    page = (tmp_path / report.PAGE).read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>") and page.rstrip().endswith("</html>")
    for text in (HAIKU, GEMMA, "trees", "birds", "60% (under)", "trees changed",
                 "The answer names the &lt;b&gt;oak&lt;/b&gt;.", f"{HAIKU}/skills-20261104-200000/trees/eval-1",
                 "https://example.invalid/run/1", "abc123"):
        assert text in page, text
    assert "<b>oak</b>" not in page
    summary = (tmp_path / report.SUMMARY).read_text(encoding="utf-8")
    assert "**Failed:**" in summary and "[Open curio-skill-evals-report.html](https://example.invalid/page)" in summary
    assert f"| `{HAIKU}` | answered in 1.2 s |" in summary and "$0.30" in summary
    assert "| trees | triggers, cases x3 both ways | 50% | 25% | +25 | +10 | 60% (under) | 1 of 2 |" in summary
    numbers = json.loads((tmp_path / report.SUMMARIES / f"{HAIKU}.json").read_text(encoding="utf-8"))
    assert numbers["commit"] == "abc123" and numbers["finished"] == "2026-11-04T21:00:00+00:00"
    assert numbers["skills"]["trees"] == {"with_skill": 0.5, "without_skill": 0.25, "whole": True,
                                          "should_trigger": 0.5, "should_not_trigger": 0.0}
    # A model that ran nothing leaves no numbers to compare with.
    assert not (tmp_path / report.SUMMARIES / f"{GEMMA}.json").exists()


def test_the_page_the_summary_and_the_numbers_name_the_web_search_the_runs_asked(tmp_path):
    """Each model's ``run.json`` names the web search its runs' web.search
    asked (``skill_eval_runner``): the page and the summary name it under
    their heading, before any table, and each model's numbers keep it. So a
    skill whose agents search the web, research-notes and fact-checking among
    them, is read against runs of the same search. A run whose record names
    no search names none."""
    floors, prices, previous = _config(tmp_path)
    folder = _results(tmp_path)
    search = "SearXNG searxng/searxng:2026.11.11-626105eec at searxng:8080"
    meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    _write(folder / "run.json", {**meta, "search": search})
    build = {"scope": {"measure": "changed", "why": ["research-notes changed"]},
             "probes": {HAIKU: {"ok": True, "seconds": 1.0}}, "previous": previous, "floors": floors,
             "prices": prices}
    report.build(tmp_path, [HAIKU], **build)
    page = (tmp_path / report.PAGE).read_text(encoding="utf-8")
    summary = (tmp_path / report.SUMMARY).read_text(encoding="utf-8")
    assert f"Web search: <b>{search}</b>" in page
    assert f"Web search: **{search}**" in summary
    assert page.index("Web search:") < page.index("<table") and summary.index("Web search:") < summary.index("| Model")
    numbers = json.loads((tmp_path / report.SUMMARIES / f"{HAIKU}.json").read_text(encoding="utf-8"))
    assert numbers.get("search") == search
    _write(folder / "run.json", meta)
    report.build(tmp_path, [HAIKU], **build)
    for name in (report.PAGE, report.SUMMARY):
        assert "Web search:" not in (tmp_path / name).read_text(encoding="utf-8"), name


def test_the_page_and_the_summary_name_the_test_cases_recorded_results_answered(tmp_path):
    """They stand beside the search the other runs asked, each skill's test
    cases named once, however many models ran them."""
    floors, prices, previous = _config(tmp_path)
    folder = _results(tmp_path)
    meta = {**json.loads((folder / "run.json").read_text(encoding="utf-8")), "search": "searxng:8080"}
    _write(folder / "run.json", {**meta, "recordedSearches": {"trees": [2, 7]}})
    other = tmp_path / "results" / report.slug(GEMMA) / folder.name
    shutil.copytree(folder, other)
    _write(other / "run.json", {**meta, "model": GEMMA, "recordedSearches": {"trees": [2], "birds": [1]}})
    build = {"scope": {}, "probes": {name: {"ok": True, "seconds": 1.0} for name in (HAIKU, GEMMA)},
             "previous": previous, "floors": floors, "prices": prices}
    report.build(tmp_path, [HAIKU, GEMMA], **build)
    page = (tmp_path / report.PAGE).read_text(encoding="utf-8")
    summary = (tmp_path / report.SUMMARY).read_text(encoding="utf-8")
    assert "Answered from recorded results instead, the same in every run: <b>birds 1, trees 2 and 7</b>." in page
    assert "Web search: **searxng:8080**. Answered from recorded results instead: **birds 1, trees 2 and 7**." in summary
    for each in (folder, other):
        _write(each / "run.json", meta)
    report.build(tmp_path, [HAIKU, GEMMA], **build)
    for name in (report.PAGE, report.SUMMARY):
        text = (tmp_path / name).read_text(encoding="utf-8")
        assert "searxng:8080" in text and "recorded results" not in text, name


def test_the_page_and_the_summary_say_how_long_each_model_s_runs_waited_for_their_pick(tmp_path):
    """Of the seconds its runs' records hold: the middle one, what the slowest
    twentieth of them took at least, and how many runs got no answer. A run
    that asked for no pick is in none of these, and a model whose runs asked
    for none has no row."""
    heading = "The pick of a message's skills"
    floors, prices, previous = _config(tmp_path)
    folder = _results(tmp_path)
    shutil.copytree(folder, tmp_path / "results" / report.slug(GEMMA) / folder.name)
    build = {"scope": {}, "previous": previous, "floors": floors, "prices": prices}

    def told() -> tuple[str, str]:
        report.build(tmp_path, [HAIKU, GEMMA], **build)
        return tuple((tmp_path / name).read_text(encoding="utf-8") for name in (report.PAGE, report.SUMMARY))

    assert not [text for text in told() if heading in text]
    first = folder / "trees" / "eval-1" / "with_skill" / "run-1"
    record = json.loads((first / "run.json").read_text(encoding="utf-8"))
    # 41 runs waited 0.1 s to 4.1 s, the slowest two for no answer. One more asked for none.
    for tenths in range(42):
        _write(first.with_name(f"run-{tenths + 2}") / "run.json", {
            **record, "run": tenths + 2, "pickSeconds": tenths / 10 if tenths else None,
            "pickedSkills": ["oaks"] if 0 < tenths < 40 else None})
    page, summary = told()
    table = summary.split(f"### {heading}")[1].split("###")[0]
    assert f"| {HAIKU} | 41 | 2.1 s | 3.9 s or more | 2 |" in table and GEMMA not in table, table
    cells = "".join(f'<td class="num">{text}</td>' for text in ("41", "2.1 s", "3.9 s or more", "2"))
    assert f"<h2>{heading}</h2>" in page and f"<tr><td>{HAIKU}</td>{cells}</tr>" in page

    run = _visual_results(tmp_path / "visual") / "birds" / "eval-1" / "with_skill" / "run-1" / "run.json"
    _write(run, {**json.loads(run.read_text(encoding="utf-8")), "pickSeconds": 1.5, "pickedSkills": []})
    page, summary, _ = _build_visual(tmp_path / "visual", run.parents[4])
    assert f"<h2>{heading}</h2>" in page and f"| {HAIKU} | 1 | 1.5 s | 1.5 s or more | 0 |" in summary, summary


def test_the_benchmark_s_leaderboard_and_main_s_last_run(tmp_path):
    """The page and the summary hold the benchmark of each model's run: its
    leaderboard, each skill's success per model, and the run against main's
    last run of the model, case by case, or why they do not compare."""
    from utk_curio.backend.app.agents.evaluation import benchmark

    floors, prices, previous = _config(tmp_path)
    folder = _results(tmp_path)
    _twice(folder)
    scored = benchmark.score(folder)
    # trees passed half its assertions, birds all of its one: 75% over both cases.
    assert scored["overall"]["success"]["value"] == 0.75
    lower = json.loads(json.dumps(scored))
    for entry in lower["cases"].values():
        entry["with_skill"] = [0.0 for _ in entry.get("with_skill") or []]
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {}, "benchmark": lower})
    runs, _ = report.build(tmp_path, [HAIKU], scope={}, probes={HAIKU: {"ok": True, "seconds": 1.0}},
                           previous=previous, floors=floors, prices=prices)
    assert runs[0].scored["cases"] == scored["cases"]
    assert runs[0].compared["overall"]["success"]["verdict"] == benchmark.BETTER
    summary = (tmp_path / report.SUMMARY).read_text(encoding="utf-8")
    assert f"### Benchmark, version {scored['version']}" in summary
    assert f"| {HAIKU} | 75% [50, 100] |" in summary
    assert "Against main's last run" in summary and "every case both measured: better, +75" in summary
    page = (tmp_path / report.PAGE).read_text(encoding="utf-8")
    assert "Each skill's success per model" in page and "Fails on (under 50%)" in page
    numbers = json.loads((tmp_path / report.SUMMARIES / f"{HAIKU}.json").read_text(encoding="utf-8"))
    assert numbers["benchmark"]["cases"] == scored["cases"]

    # A run of main on another set is not compared, and the page says why.
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {}, "benchmark": {**lower, "version": "another"}})
    report.build(tmp_path, [HAIKU], scope={}, probes={HAIKU: {"ok": True, "seconds": 1.0}}, previous=previous,
                 floors=floors, prices=prices)
    assert ("No comparison with main's last run: the two runs measured different sets"
            in (tmp_path / report.SUMMARY).read_text(encoding="utf-8"))
    # Nor one another model graded, such as a run of main that graded itself
    # against a run the benchmark's fixed grader graded.
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {}, "benchmark": {**lower, "grader": "grader-model"}})
    report.build(tmp_path, [HAIKU], scope={}, probes={HAIKU: {"ok": True, "seconds": 1.0}}, previous=previous,
                 floors=floors, prices=prices)
    assert ("No comparison with main's last run: the two runs were graded by different models"
            in (tmp_path / report.SUMMARY).read_text(encoding="utf-8"))


def _visual_results(out: Path, *, blind: bool = False, takes_pictures: bool = True) -> Path:
    """One model's run folder of the visual set: birds' case 1, whose check
    says no picture of the chart was seen though the grader passed it, and
    whose other assertion failed; its case 2, which the test itself failed;
    and its case 3, which met all but the look it asks for."""
    from PIL import Image

    folder = out / "results" / HAIKU / "skills-20261226-120000"
    more = {"blind": True} if blind else {}
    _write(folder / "run.json", {"run": folder.name, "model": HAIKU, "runs": 1, "kinds": ["task"], "set": "visual",
                                 "measures": {"birds": {**SMOKE, "cases": None}}, **more})
    _write(folder / "summary.json", {"skills": [{"skill": "birds", "errors": 1, "benchmark": {
        "with_skill": {"pass_rate": {"mean": 0.5}, "runs": 2, "used": {"runs": 2}}}}]})
    said = {**more, **({} if blind else {"takesPictures": takes_pictures})}
    for case, passed in ((1, [True, False]), (3, [False, True])):
        run = folder / "birds" / f"eval-{case}" / "with_skill" / "run-1"
        _write(run / "run.json", {
            "kind": "task", "skill": "birds", "condition": "with_skill", "run": 1, "case": case, "seconds": 12.0,
            **said, "grading": {"assertion_results": [
                {"text": f"Case {case} saw the chart.", "passed": passed[0], "evidence": "It says so."},
                {"text": f"Case {case} counts the robins.", "passed": passed[1], "evidence": "It counts none."}]}})
        _write(run / "transcript.json", [_turn("native")])
    failed = folder / "birds" / "eval-2" / "with_skill" / "run-1"
    _write(failed / "run.json", {"kind": "task", "skill": "birds", "condition": "with_skill", "run": 1, "case": 2,
                                 **said, "fault": "Robins did not draw in the tab: no rows",
                                 "error": "a fault of the test, not of the model: Robins did not draw in the tab"})
    outputs = folder / "birds" / "eval-1" / "with_skill" / "run-1" / "outputs"
    (outputs / "pictures").mkdir(parents=True)
    Image.new("RGBA", (900, 300), (0, 0, 0, 0)).save(outputs / "pictures" / "01.png")
    Image.new("RGB", (1024, 768), "navy").save(outputs / "pictures" / "02.jpg")
    nests = {"node": "map", "view": "streets", "title": "Nests", "file": "pictures/01.png"}
    photo = {"node": "photos", "row": 4, "title": "Photos", "file": "pictures/02.jpg", "credit": "ana <b>"}
    chart = {"node": "chart", "title": "Counts", "file": None}
    _write(outputs / "state.json", {"pictures": [nests, photo, nests, chart]})
    return folder


def _birds(tmp_path: Path) -> dict:
    """birds' visual cases, each with a check that its first assertion's picture was seen."""
    from utk_curio.backend.app.agents.evaluation import checks, skill_evals

    context = skill_evals.Context(agent="agent.curio.view-analyst@1", dataflow=None)
    look = checks.Check(assertion=1, kind="picture", holds={"node": "chart"})
    cases = tuple(skill_evals.Case(id=at, prompt="Look.", expected_output="", assertions=("a", "b"), context=context,
                                   checks=(look,)) for at in (1, 2, 3))
    return {"birds": skill_evals.SkillEvals("birds", tmp_path, cases, (), context, skill_evals.VISUAL)}


def _build_visual(tmp_path: Path, folder: Path, **scope) -> tuple[str, str, list]:
    from utk_curio.backend.app.agents.evaluation import benchmark

    meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    # The version is a hash of the skill's file, which birds has none of.
    _write(folder / "run.json", {**meta, "benchmarkVersion": "v"})
    _write(folder / "benchmark.json", benchmark.score(folder, _birds(tmp_path)))
    floors, prices, previous = _config(tmp_path)
    _write(previous / f"{report.slug(HAIKU)}.json", {"skills": {"birds": {"with_skill": 0.9}}})
    _, problems = report.build(tmp_path, [HAIKU], scope={"measure": "visual", "set": "visual", **scope},
                               probes={HAIKU: {"ok": True, "seconds": 1.0}}, previous=previous, floors=floors,
                               prices=prices)
    assert not (tmp_path / report.PAGE).exists(), "the visual set wrote the text set's page"
    return ((tmp_path / report.VISUAL_PAGE).read_text(encoding="utf-8"),
            (tmp_path / report.SUMMARY).read_text(encoding="utf-8"), problems)


def test_the_visual_set_s_page_shows_what_a_run_was_sent_beside_what_it_failed(tmp_path):
    import base64
    import io
    import re

    from PIL import Image

    page, summary, problems = _build_visual(tmp_path, _visual_results(tmp_path))
    assert "<h1>Skill evaluations, the visual set</h1>" in page and "## Skill evaluations, the visual set" in summary
    assert "skill-evals-visual-results" in page
    # The rates and the failed assertions are the benchmark's: a check decided the first of each case.
    assert "| birds | cases x1 with the skill | 25% |" in summary and "birds: 3 failed assertion(s)" in page
    assert "| -65 |" in summary, "25% is 65 points under main's last run"
    assert "Case 1 saw the chart." in page and "Its check decides it." in page
    # The run's pictures follow the last of its failed assertions, once each, small, one the model never got left out.
    shown = re.findall(r'<img src="data:image/jpeg;base64,([^"]+)" alt="([^"]*)">', page)
    assert [alt for _, alt in shown] == ["Nests, streets", "Photos, row 4, photo by ana &lt;b&gt;"]
    sizes = [Image.open(io.BytesIO(base64.b64decode(data))).size for data, _ in shown]
    assert sizes == [(report.SMALL, 87), (report.SMALL, 195)], sizes
    assert page.index("Case 1 counts the robins.") < page.index("<figure>") < page.index("Case 3 saw the chart.")
    assert "CC BY-SA 4.0" in page and "ana <b>" not in page
    # A fault of the test fails the run and is none of the model's errors.
    assert "The test failed, not the model" in page and ", 1 fault(s) of the test" in page
    assert problems == [f"{HAIKU}: the test itself failed 1 run(s), tried twice, which count nowhere, such as "
                        f"{HAIKU}/skills-20261226-120000/birds/eval-2/with_skill/run-1: "
                        "Robins did not draw in the tab: no rows"]
    assert f"| `{HAIKU}` | answered in 1.0 s | 3 | 0 |" in summary


def test_the_visual_set_s_page_says_who_takes_no_pictures_and_what_a_blind_run_answered(tmp_path):
    page, summary, problems = _build_visual(tmp_path / "text", _visual_results(tmp_path / "text", takes_pictures=False))
    said = f"{HAIKU} takes no pictures, so no score counts the 3 case(s) that ask for one: birds/1, birds/2, birds/3."
    assert said in page and said in summary
    # What no score counts is no failure of the model's; a fault of the test still is the run's.
    assert "birds: 0 failed assertion(s), 0 error(s), 1 fault(s) of the test" in page and "<figure>" not in page
    assert "Failed assertions" not in summary and len(problems) == 1, summary
    # Another worker found that it takes them: its run of a case counts, and lists what it failed.
    folder = _visual_results(tmp_path / "two", takes_pictures=False)
    run = folder / "birds" / "eval-1" / "with_skill" / "run-1"
    shutil.copytree(run, run.with_name("run-2"))
    record = json.loads((run / "run.json").read_text(encoding="utf-8"))
    _write(run.with_name("run-2") / "run.json", {**record, "run": 2, "takesPictures": True})
    page, _, _ = _build_visual(tmp_path / "two", folder)
    assert "birds: 2 failed assertion(s)" in page
    assert "Case 1, with_skill run 2: " in page and "with_skill run 1: " not in page
    page, summary, _ = _build_visual(tmp_path / "blind", _visual_results(tmp_path / "blind", blind=True), blind=True)
    said = (f"{HAIKU} was sent no picture. It answered 1 case(s) right all the same, which do not test seeing: "
            "birds/3.")
    assert said in page and said in summary
    assert not list((tmp_path / "blind" / report.SUMMARIES).iterdir()), "a later run would compare with a blind one"
    assert "| birds | cases x1 with the skill | 25% |" in summary
    assert "| -65 |" not in summary, "a blind run was compared with one that was sent its pictures"


def _captured(tmp_path, looks: list, seen: list) -> str:
    """The page of a capture that looked at *looks* in one dataflow, and has a picture of each of *seen*."""
    from PIL import Image

    folder = tmp_path / "results" / "no-model" / "skills-20261226-120000"
    _write(folder / "run.json", {"run": folder.name, "model": "no-model", "kinds": ["capture"], "set": "visual",
                                 "capture": True, "measures": {"birds": {**SMOKE, "cases": None}}})
    _write(folder / "summary.json", {"skills": [{"skill": "birds", "errors": 0, "benchmark": None}]})
    run = folder / "birds" / "capture" / "nests-1" / "run-1"
    _write(run / "run.json", {"kind": "capture", "skill": "birds", "looks": looks})
    _write(run / "outputs" / "state.json", {"pictures": [
        {**one, "title": "Nests", "file": f"pictures/{number:02d}.png"} for number, one in enumerate(seen, start=1)]})
    (run / "outputs" / "pictures").mkdir()
    for number in range(1, len(seen) + 1):
        Image.new("RGB", (900, 300), "navy").save(run / "outputs" / "pictures" / f"{number:02d}.png")
    _, problems = report.build(tmp_path, ["no-model"], scope={"measure": "visual-capture", "set": "visual",
                                                              "capture": True}, exits={"no-model": 0})
    page = (tmp_path / report.VISUAL_PAGE).read_text(encoding="utf-8")
    assert problems == [] and "<h3>nests-1, of birds</h3>" in page
    return page


def test_a_capture_s_page_shows_each_view_of_each_dataflow_and_names_those_with_no_picture(tmp_path):
    looks = [{"node": "map", "name": "Nests", "view": "streets"}, {"node": "map", "name": "Nests", "view": "table"}]
    page = _captured(tmp_path, looks, [{"node": "map", "view": "streets"}])
    assert page.count("<figure>") == 1 and "No picture of Nests table." in page


def test_a_capture_s_page_shows_the_photos_it_looked_at_and_says_so_of_a_dataflow_with_nothing_to_see(tmp_path):
    looks = [{"node": "cards", "name": "Nests", "row": row} for row in (0, 4)]
    page = _captured(tmp_path / "photos", looks, [{"node": "cards", "view": None, "row": 4, "credit": "Ana"}])
    assert page.count("<figure>") == 1 and "Nests, row 4, photo by Ana" in page
    assert "No picture of Nests row 0." in page and "draws no view" not in page
    assert "It draws no view" in _captured(tmp_path / "table", [], [])


def _as_grader(agree: int, of: int = 20) -> dict:
    """A model's grades of the grader truth, as ``benchmark.agreement`` counts them."""
    return {"answers": of, "errors": 0, "input_tokens": 1000, "output_tokens": 100, "floor": 0.9,
            "unchecked": {"agreement": {"value": agree / of, "count": agree, "of": of},
                          "false_passes": {"value": 0.1, "count": 1, "of": 10},
                          "false_fails": {"value": 0.0, "count": 0, "of": 10}},
            "checked": {"agreement": {"value": 1.0, "count": 5, "of": 5},
                        "false_passes": {"value": 0.0, "count": 0, "of": 2},
                        "false_fails": {"value": 0.0, "count": 0, "of": 3}},
            "usable": agree / of >= 0.9}


def test_a_run_of_the_graders_shows_each_model_s_agreement_and_names_the_best_usable_one(tmp_path):
    """A ``graders`` run graded the grader truth's prepared answers and ran no
    skill: the summary and the page show each model's agreement, the best
    first, and name the best usable grader. Its grades are no failed
    assertions of a skill, and later runs do not compare with it."""
    floors, prices, previous = _config(tmp_path)
    graders = {"kinds": ["grade"], "runs": 1, "conditions": ["with_skill"], "cases": None}
    for model, agree in ((GEMMA, 16), (HAIKU, 19)):
        folder = tmp_path / "results" / report.slug(model) / "skills-20261104-220000"
        _write(folder / "run.json", {"run": folder.name, "model": model, "kinds": ["trigger", "task"],
                                     "measures": {"trees": graders}})
        _write(folder / "summary.json", {"skills": [{"skill": "trees", "errors": 0, "triggers": None,
                                                     "benchmark": None}]})
        _write(folder / "benchmark.json", {"version": "v1", "model": model, "cases": {}, "queries": {},
                                           "skills": {}, "overall": {}, "disagreements": [],
                                           "as_grader": _as_grader(agree)})
        _write(folder / "trees" / "truth" / "eval-1" / "no-count" / "run-1" / "run.json", {
            "kind": "grade", "skill": "trees", "case": 1, "run": 1, "answer": "no-count", "fails": [1],
            "grading": {"assertion_results": [{"text": "It counts oaks.", "passed": False, "evidence": "None."}]}})
    scope = {"measure": "graders", "why": ["the dispatch asked for the graders"], "measures": {}}
    probes = {HAIKU: {"ok": True, "seconds": 1.0}, GEMMA: {"ok": True, "seconds": 1.0}}
    runs, problems = report.build(tmp_path, [HAIKU, GEMMA], scope=scope, probes=probes, previous=previous,
                                  floors=floors, prices=prices)
    assert problems == []
    assert (runs[0].runs, runs[0].input_tokens, runs[0].output_tokens) == (20, 1000, 100)
    summary = (tmp_path / report.SUMMARY).read_text(encoding="utf-8")
    assert "### Graders" in summary and "Best usable grader: `claude-haiku-5-5`." in summary
    assert summary.index(f"| {HAIKU} | 20 |") < summary.index(f"| {GEMMA} | 20 |")
    assert "| 95% (19 of 20) |" in summary and "| 80% (16 of 20) |" in summary and "no, under 90%" in summary
    assert "Failed assertions" not in summary and "### Benchmark" not in summary
    page = (tmp_path / report.PAGE).read_text(encoding="utf-8")
    assert "<h2>Graders</h2>" in page and "graded the grader truth" in page
    assert not list((tmp_path / report.SUMMARIES).glob("*.json"))


def test_the_floors_and_the_prices_files_hold_what_the_report_reads():
    from utk_curio.backend.app.agents.evaluation import skill_evals

    floors = json.loads(report.FLOORS.read_text(encoding="utf-8"))
    assert isinstance(floors.get("about"), str) and isinstance(floors.get("floors"), dict)
    shipped = {evals.name for evals in skill_evals.shipped_evals()}
    for model, per_skill in floors["floors"].items():
        assert isinstance(model, str) and model and isinstance(per_skill, dict), model
        for skill, floor in per_skill.items():
            assert skill in shipped, f"{model}'s floor names {skill}, which holds no evals/evals.json"
            assert isinstance(floor, (int, float)) and 0 <= floor <= 1, (model, skill, floor)
    prices = json.loads(report.PRICES.read_text(encoding="utf-8"))
    assert isinstance(prices.get("about"), str) and prices.get("prices")
    for model, price in prices["prices"].items():
        assert set(price) == {"input", "output"}, model
        assert all(isinstance(value, (int, float)) and value >= 0 for value in price.values()), model

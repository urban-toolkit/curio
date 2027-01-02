"""What a run of the Skill evaluations workflow measures: what its scope asks, or what the branch changes.

``scripts/ci_skill_eval_scope.py`` runs first in that workflow and decides
whether it calls a model at all, and on which skills. For ``auto``, a changed
skill is measured whole, every skill's test cases for a core skill or a change
to which core skills the preamble places, a skill's test cases for a page its
body renders, and nothing for anything else, agent text and code among it, since
the evaluations measure skills. A wrong answer either spends the
owner's model server on nothing or lets a skill change go unmeasured, so these
feed it changes shaped like a diff, on a small tree of skills, and check the
real tree's core skills and rendered pages too.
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


scope = _load("ci_skill_eval_scope")
Change = scope.Change


def _skill(root: Path, folder: str, *, description: str = "Use this skill when counting trees.",
           queries: list | None = None) -> None:
    path = root / folder
    (path / "evals").mkdir(parents=True)
    (path / "SKILL.md").write_text(
        f"---\nname: {path.name}\ndescription: >-\n  {description}\nlicense: MIT\n---\n## Body\n", encoding="utf-8")
    (path / "evals" / "evals.json").write_text(json.dumps({
        "skill_name": path.name, "evals": [{"id": 1}],
        "trigger_queries": queries if queries is not None else [{"query": "q", "should_trigger": True}],
    }), encoding="utf-8")


@pytest.fixture()
def tree(tmp_path):
    """Three skills of skills/ (one of them core, placed by the preamble), one
    of a package, one without evaluations, and the base entry of agents/."""
    for name in ("trees", "birds", "nodes"):
        _skill(tmp_path, f"skills/{name}")
    _skill(tmp_path, "packages/curio.parks@1/skills/parks")
    (tmp_path / "skills" / "drafts").mkdir()
    (tmp_path / "skills" / "drafts" / "SKILL.md").write_text("---\nname: drafts\n---\n", encoding="utf-8")
    base = tmp_path / "agents" / "agent.curio.builtin@1"
    base.mkdir(parents=True)
    (base / "manifest.json").write_text(json.dumps({"kind": "base"}), encoding="utf-8")
    (base / "default_preamble.md").write_text("You are Curio.\n{{skill:nodes}}\n", encoding="utf-8")
    (base / "tools.md").write_text("## tools\nNo skill here.\n", encoding="utf-8")
    # A README that shows the placeholder as an example places nothing.
    (base / "README.md").write_text("Write {{skill:trees}} to place a skill.\n", encoding="utf-8")
    return tmp_path


def _old(tree: Path, edits: dict | None = None):
    """A reader of main's text: the tree as it is, with *edits* (path to old text, None if absent)."""
    edits = edits or {}

    def old_text(path: str):
        if path in edits:
            return edits[path]
        file = tree / path
        return file.read_text(encoding="utf-8") if file.is_file() else None

    return old_text


def _measures(found: dict) -> dict:
    return {name: (m["kinds"], m["runs"], tuple(m["conditions"]), m["cases"])
            for name, m in found["measures"].items()}


WHOLE = (["trigger", "task"], 3, ("with_skill", "without_skill"), None)
CASES = (["task"], 3, ("with_skill", "without_skill"), None)
SMOKE = (["task"], 1, ("with_skill",), 1)
GRADERS = (["grade"], 1, ("with_skill",), None)


def test_the_core_skills_are_those_the_base_entry_s_pages_place(tree):
    assert scope.core(tree) == ({"agents/agent.curio.builtin@1/default_preamble.md"}, {"nodes"})
    assert sorted(scope.skills_with_evals(tree)) == ["birds", "nodes", "parks", "trees"]


def test_a_changed_skill_s_body_measures_its_test_cases_both_ways(tree):
    found = scope.from_changes([Change("M", "skills/trees/SKILL.md")], root=tree, old_text=_old(tree))
    assert _measures(found) == {"trees": CASES}
    assert found["measure"] == "changed"


def test_a_new_skill_or_a_new_description_or_new_trigger_queries_measures_its_triggers_too(tree):
    new = scope.from_changes([Change("A", "skills/trees/SKILL.md"), Change("A", "skills/trees/evals/evals.json")],
                             root=tree, old_text=_old(tree, {"skills/trees/SKILL.md": None}))
    assert _measures(new) == {"trees": WHOLE}
    old_skill = (tree / "skills/trees/SKILL.md").read_text(encoding="utf-8").replace("counting", "naming")
    described = scope.from_changes([Change("M", "skills/trees/SKILL.md")], root=tree,
                                   old_text=_old(tree, {"skills/trees/SKILL.md": old_skill}))
    assert _measures(described) == {"trees": WHOLE}
    asked = scope.from_changes([Change("M", "skills/trees/evals/evals.json")], root=tree,
                               old_text=_old(tree, {"skills/trees/evals/evals.json": json.dumps(
                                   {"skill_name": "trees", "trigger_queries": []})}))
    assert _measures(asked) == {"trees": WHOLE}
    # A test case's change alone keeps the triggers out.
    cases = scope.from_changes([Change("M", "skills/trees/evals/evals.json")], root=tree,
                               old_text=_old(tree, {"skills/trees/evals/evals.json": json.dumps({
                                   "skill_name": "trees", "evals": [],
                                   "trigger_queries": [{"query": "q", "should_trigger": True}]})}))
    assert _measures(cases) == {"trees": CASES}


def test_a_package_s_skill_is_a_skill_too(tree):
    found = scope.from_changes([Change("M", "packages/curio.parks@1/skills/parks/SKILL.md")], root=tree,
                               old_text=_old(tree))
    assert _measures(found) == {"parks": CASES}


def test_a_core_skill_or_the_core_skills_a_page_places_measure_every_skill_s_test_cases(tree):
    preamble = "agents/agent.curio.builtin@1/default_preamble.md"
    for path, edits in (("skills/nodes/SKILL.md", None), (preamble, {preamble: "You are Curio.\n"})):
        found = scope.from_changes([Change("M", path)], root=tree, old_text=_old(tree, edits))
        assert found["measure"] == "core", path
        assert _measures(found) == {name: CASES for name in ("birds", "nodes", "parks", "trees")}, path
    # The preamble's other words are no skill's: they measure nothing.
    words = scope.from_changes([Change("M", preamble)], root=tree,
                               old_text=_old(tree, {preamble: "You are Curio, plainly.\n{{skill:nodes}}\n"}))
    assert words["measures"] == {} and words["measure"] == "none"
    # A core skill's own evaluations are in no prompt: they measure it alone.
    own = scope.from_changes([Change("M", "skills/nodes/evals/evals.json")], root=tree, old_text=_old(tree))
    assert own["measure"] == "changed" and _measures(own) == {"nodes": CASES}
    # A changed skill keeps its triggers beside a core change.
    old_skill = (tree / "skills/trees/SKILL.md").read_text(encoding="utf-8").replace("counting", "naming")
    both = scope.from_changes([Change("M", "skills/nodes/SKILL.md"), Change("M", "skills/trees/SKILL.md")],
                              root=tree, old_text=_old(tree, {"skills/trees/SKILL.md": old_skill}))
    assert _measures(both)["trees"] == WHOLE and _measures(both)["birds"] == CASES


def test_a_page_a_skill_s_body_renders_measures_that_skill_s_test_cases(tree):
    """A page of the base entry that a skill's body renders, through a marker
    whose field reads it or through ``{{include:<page>}}``, is that skill's
    text: its test cases both ways, and nothing of the other skills."""
    base = tree / "agents" / "agent.curio.builtin@1"
    (base / "autark-grammar.md").write_text("## region\nThe grammar.\n", encoding="utf-8")
    (base / "rules").mkdir()
    (base / "rules" / "plan-rules.md").write_text("## rules\nA plan.\n", encoding="utf-8")
    for name, marker in (("birds", "{{autk.grammar}}"), ("trees", "{{include:rules/plan-rules.md}}")):
        skill = tree / "skills" / name / "SKILL.md"
        skill.write_text(skill.read_text(encoding="utf-8") + f"{marker}\n", encoding="utf-8")
    grammar = "agents/agent.curio.builtin@1/autark-grammar.md"
    rules = "agents/agent.curio.builtin@1/rules/plan-rules.md"
    assert scope.rendered(tree) == {grammar: {"birds"}, rules: {"trees"}}
    found = scope.from_changes([Change("M", grammar)], root=tree, old_text=_old(tree))
    assert found["measure"] == "changed"
    assert _measures(found) == {"birds": CASES}
    found = scope.from_changes([Change("M", rules)], root=tree, old_text=_old(tree))
    assert _measures(found) == {"trees": CASES}
    # A core skill is in every prompt, and so is a page its body renders.
    nodes = tree / "skills" / "nodes" / "SKILL.md"
    nodes.write_text(nodes.read_text(encoding="utf-8") + "{{include:rules/plan-rules.md}}\n", encoding="utf-8")
    found = scope.from_changes([Change("M", rules)], root=tree, old_text=_old(tree))
    assert found["measure"] == "core"
    assert _measures(found) == {name: CASES for name in ("birds", "nodes", "parks", "trees")}


def test_agent_text_or_code_alone_measures_nothing(tree):
    """The evaluations measure skills: a branch that changes agent text or
    code and no skill measures nothing, and a skill it changes beside them is
    measured alone."""
    for path in ("agents/agent.curio.builtin@1/tools.md", "utk_curio/backend/app/agents/application/tools.py",
                 "utk_curio/tools/skill_eval_worker.py", "packages/curio.parks@1/manifest.json",
                 "docs/schemas/trill.v1.json", ".github/workflows/skill-evals.yml",
                 "scripts/ci_skill_evals.py", "scripts/skill_eval_floors.json"):
        found = scope.from_changes([Change("M", path)], root=tree, old_text=_old(tree))
        assert found["measures"] == {} and found["measure"] == "none", path
        assert found["why"] == ["no skill changed, so the evaluations measure nothing"], path
    mixed = scope.from_changes([Change("M", "agents/agent.curio.builtin@1/tools.md"),
                                Change("M", "skills/trees/SKILL.md")], root=tree, old_text=_old(tree))
    assert mixed["measure"] == "changed"
    assert _measures(mixed) == {"trees": CASES}


def test_anything_else_measures_nothing(tree):
    for path in ("docs/USAGE.md", "utk_curio/frontend/urban-workflows/src/App.tsx",
                 "packages/curio.parks@1/sources/index.tsx", ".github/workflows/docker-compose.yml"):
        found = scope.from_changes([Change("M", path)], root=tree, old_text=_old(tree))
        assert found["measures"] == {} and found["measure"] == "none", path
    gone = scope.from_changes([Change("D", "skills/gone/SKILL.md")], root=tree, old_text=_old(tree))
    assert gone["measures"] == {} and any("is gone" in line for line in gone["why"])
    unevaluated = scope.from_changes([Change("M", "skills/drafts/SKILL.md")], root=tree, old_text=_old(tree))
    assert unevaluated["measures"] == {} and any("no evals/evals.json" in line for line in unevaluated["why"])


def _event(tree, event, *, value="auto", ref="feat/x"):
    called = []

    def changes():
        called.append(True)
        return [Change("M", "skills/trees/SKILL.md")], _old(tree)

    found = scope.for_event(event=event, ref=ref, value=value, root=tree, changes=changes)
    return found, bool(called)


def test_only_a_run_started_by_hand_measures_and_a_before_run_s_auto_measures_nothing(tree):
    for kwargs in ({"event": "push"}, {"event": "schedule"}, {"event": "pull_request", "value": "full"},
                   {"event": "workflow_dispatch", "ref": "tmp/skill-evals-before"}):
        found, read = _event(tree, **kwargs)
        assert found["measures"] == {} and not read, kwargs
    # A before-run asked for a measure gets it.
    found, read = _event(tree, "workflow_dispatch", value="smoke", ref="tmp/skill-evals-before")
    assert found["measure"] == "smoke" and not read
    found, read = _event(tree, "workflow_dispatch")
    assert _measures(found) == {"trees": CASES} and read


def test_a_dispatch_measures_what_its_input_says(tree):
    found, read = _event(tree, "workflow_dispatch", value="full")
    assert _measures(found) == {name: WHOLE for name in ("birds", "nodes", "parks", "trees")} and not read
    assert _measures(_event(tree, "workflow_dispatch", value="core")[0])["parks"] == CASES
    assert _measures(_event(tree, "workflow_dispatch", value="smoke")[0])["birds"] == SMOKE
    assert _measures(_event(tree, "workflow_dispatch", value="trees, parks")[0]) == {"trees": WHOLE, "parks": WHOLE}
    assert _event(tree, "workflow_dispatch", value="none")[0]["measures"] == {}
    found, read = _event(tree, "workflow_dispatch")
    assert _measures(found) == {"trees": CASES} and read
    with pytest.raises(ValueError, match="no skill holds evals/evals.json named nowhere"):
        _event(tree, "workflow_dispatch", value="trees,nowhere")


def test_a_dispatch_of_the_graders_grades_the_grader_truth_of_each_skill_that_holds_one(tree):
    """``graders`` has each model grade the prepared answers of every skill
    that holds an ``evals/truth.json``, once, and runs nothing else."""
    for folder in ("skills/trees", "packages/curio.parks@1/skills/parks"):
        (tree / folder / "evals" / scope.TRUTH_FILE).write_text('{"answers": []}', encoding="utf-8")
    found, read = _event(tree, "workflow_dispatch", value="graders")
    assert found["measure"] == "graders" and not read
    assert _measures(found) == {"trees": GRADERS, "parks": GRADERS}
    assert found["measures"]["trees"] == scope.GRADERS and scope.GRADERS["kinds"] == [scope.GRADE]


ONCE = (["task"], 1, ("with_skill",), None)


def test_a_dispatch_of_the_visual_set_measures_the_skills_that_hold_it(tree):
    """Each of its four values measures the skills that hold an
    ``evals/visual.json`` and says so (``set``); every other value measures
    what it did, a skill that holds one among them."""
    before = {value: _event(tree, "workflow_dispatch", value=value)[0] for value in ("smoke", "core", "full")}
    assert _event(tree, "workflow_dispatch", value="visual")[0]["measures"] == {}
    for folder in ("skills/trees", "packages/curio.parks@1/skills/parks"):
        (tree / folder / "evals" / scope.VISUAL_FILE).write_text('{"evals": []}', encoding="utf-8")
    said = {"visual": (CASES, {}), "visual-smoke": (ONCE, {}), "visual-blind": (ONCE, {"blind": True}),
            "visual-capture": (ONCE, {"capture": True})}
    for value, (measure, more) in said.items():
        found, read = _event(tree, "workflow_dispatch", value=value)
        assert _measures(found) == {"trees": measure, "parks": measure} and not read, value
        assert {key: found[key] for key in ("set", "blind", "capture") if key in found} == {"set": "visual", **more}
        assert found["measure"] == value and found["why"][1] == "2 skill(s) hold evals/visual.json"
    assert {value: _event(tree, "workflow_dispatch", value=value)[0] for value in before} == before
    assert not any("set" in found for found in before.values())


def test_a_dispatch_of_whole_builds_asks_for_requests_and_measures_no_skill(tree):
    """``builds`` and ``builds-capture`` ask for every request that needs
    neither a GPU nor the open web, ``builds:<names>`` for those it names, and
    each says which requests it leaves out and why."""
    prompts = tree / "docs" / "examples" / "prompts"
    (prompts / "dataflows").mkdir(parents=True)
    for file, needs in (("01-one", []), ("02-two", ["gpu"]), ("dataflows/three", ["package-enlist:templates"]),
                        ("dataflows/four", ["external-network", "gpu"])):
        (prompts / f"{file}.prompt.json").write_text(json.dumps(
            {"fixtureId": file.rpartition("/")[2], "capability": {"tier": "T0", "needs": needs}}), encoding="utf-8")
    left_out = {"02-two": "gpu", "four": "gpu, external-network"}
    for value, asked, more in (("builds", ["01-one", "three"], {}), ("builds-capture", ["01-one", "three"], {"capture": True}),
                               ("builds: three, three", ["three"], {})):
        found, read = _event(tree, "workflow_dispatch", value=value)
        assert (found["builds"], found["measures"], found["uncovered"]) == (asked, {}, left_out) and not read, value
        assert {key: found[key] for key in ("set", "capture") if key in found} == {"set": "builds", **more}
        assert found["measure"] == value.partition(":")[0]
    for value, why in (("builds:01-one,five", "five is no request"), ("builds:four", "four needs gpu and external-network"),
                       ("builds:", "asks for no builds"), ("builds-all", "asks for no builds")):
        with pytest.raises(ValueError, match=why):
            _event(tree, "workflow_dispatch", value=value)


def test_the_builds_covered_are_the_requests_the_driver_takes_and_the_smoke_is_five_of_them():
    """The script reads the requests without the backend, the driver
    (``live.LiveRun.skip_reasons``) by each request's written skips: both
    leave out the fourth tier alone."""
    from utk_curio.backend.app.agents.evaluation import fixtures, live

    every = fixtures.load_fixtures()
    run = live.LiveRun(client=None, templates={}, report=live.RunReport(run_id="r"))
    covered = scope.from_input("builds", root=REPO_ROOT)["builds"]
    assert covered == [one.fixture_id for one in every if not run.skip_reasons(one)]
    assert covered == [one.fixture_id for one in every if one.tier != "T3"]
    smoke = scope.from_input("builds-smoke", root=REPO_ROOT)["builds"]
    assert len(set(smoke)) == 5 and set(smoke) < set(covered)


@pytest.mark.parametrize("value, asks", [
    ("builds", True), ("builds-smoke", True), ("builds:widget", True),
    ("builds-capture", False), (" builds-capture ", False), ("visual", False), ("full", False),
])
def test_only_whole_builds_that_a_model_makes_have_the_workflow_hand_out_the_endpoint(tmp_path, monkeypatch, value, asks):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("SKILL_EVALS", value)
    assert scope.main(["--github"]) == 0
    written = output.read_text(encoding="utf-8").splitlines()
    assert written[0].startswith("skill_evals={") and "error" not in json.loads(written[0].split("=", 1)[1])
    assert written[1:] == (["asks=models"] if asks else [])


def test_a_change_to_the_visual_set_alone_measures_nothing_under_auto(tree):
    evals = tree / "skills" / "trees" / "evals"
    (evals / "visual.json").write_text(json.dumps(
        {"dataflow": "evals/seen.json", "evals": [{"id": 1, "dataflow": "evals/both.json"}]}), encoding="utf-8")
    text = json.loads((evals / "evals.json").read_text(encoding="utf-8"))
    (evals / "evals.json").write_text(json.dumps({**text, "dataflow": "evals/both.json"}), encoding="utf-8")
    alone = [Change("A", "skills/trees/evals/visual.json"), Change("M", "skills/trees/evals/seen.json")]
    found = scope.from_changes(alone, root=tree, old_text=_old(tree, {"skills/trees/evals/visual.json": None}))
    assert found["measures"] == {} and found["measure"] == "none", found
    assert all(any(change.path in line for line in found["why"]) for change in alone), found["why"]
    # One the text set reads too, a core skill's, and the skill's own text beside them, measure as they did.
    for change, measured in (("skills/trees/evals/both.json", {"trees": CASES}),
                             ("skills/trees/evals/other.json", {"trees": CASES}),
                             ("skills/trees/SKILL.md", {"trees": CASES}), ("skills/nodes/evals/visual.json", {})):
        found = scope.from_changes([*alone, Change("M", change)], root=tree, old_text=_old(tree))
        assert _measures(found) == measured, change
    # A dataflow it named on main and no longer does was the visual set's too.
    gone = scope.from_changes([Change("D", "skills/trees/evals/old.json")], root=tree, old_text=_old(tree, {
        "skills/trees/evals/visual.json": json.dumps({"dataflow": "evals/old.json"})}))
    assert gone["measures"] == {}, gone


def test_the_scope_names_each_set_s_file_as_its_reader_does():
    from utk_curio.backend.app.agents.evaluation import skill_evals

    assert {"text": scope.EVALS_FILE, "visual": scope.VISUAL_FILE} == skill_evals.FILES
    assert {scope.from_input(value, root=REPO_ROOT)["set"] for value in scope.VISUAL} == {skill_evals.VISUAL}


def test_each_measure_is_one_the_evaluations_read(tree):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    found = scope.from_changes([Change("M", "skills/nodes/SKILL.md"), Change("M", "agents/x.md")], root=tree,
                               old_text=_old(tree))
    read = skill_evals.measures(json.loads(json.dumps(found)))
    assert all(measure.whole for measure in read.values())
    assert skill_evals.Measure.from_dict(scope.WHOLE).whole and skill_evals.Measure.from_dict(scope.CASES).whole
    assert not skill_evals.Measure.from_dict(scope.SMOKE).whole
    assert skill_evals.Measure.from_dict(scope.GRADERS).kinds == (skill_evals.GRADE,)
    assert scope.RUNS == skill_evals.RUNS


def test_the_scope_finds_the_grader_truth_where_its_reader_reads_it():
    from utk_curio.backend.app.agents.evaluation import grader_truth

    assert scope.TRUTH_FILE == grader_truth.TRUTH_FILE


def test_on_github_a_scope_goes_to_the_step_s_output_or_nothing_and_a_failure_is_written_down(tmp_path, monkeypatch):
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    assert scope.main(["--github"]) == 0
    assert output.read_text(encoding="utf-8") == "skill_evals=\n"
    assert "- a push event measures nothing: the workflow measures when it is started" in summary.read_text(
        encoding="utf-8")

    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("SKILL_EVALS", "smoke")
    assert scope.main(["--github"]) == 0
    written = output.read_text(encoding="utf-8")
    assert written.startswith("skill_evals={") and "\n" not in written.rstrip("\n")
    assert json.loads(written.split("=", 1)[1])["measure"] == "smoke"

    # A failure while reading the run is written down for the run to fail on.
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("SKILL_EVALS", "auto")
    monkeypatch.setenv("HEAD_REF", "feat/x")
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    assert scope.main(["--github"]) == 0
    assert "error" in json.loads(output.read_text(encoding="utf-8").split("=", 1)[1])


def test_main_s_core_skills_are_the_preamble_s():
    pages, placed = scope.core(REPO_ROOT)
    assert placed == {"nodes", "node-control", "compatibility"}
    assert pages == {"agents/agent.curio.builtin@1/default_preamble.md"}
    shipped = scope.skills_with_evals(REPO_ROOT)
    assert placed <= set(shipped) and {"vega-lite-charts", "rasterization"} <= set(shipped)


def test_the_pages_the_scope_finds_in_each_skill_s_body_are_those_its_render_reads(monkeypatch):
    """The scope runs without the backend, so it finds the pages a skill's body
    renders from its markers (FIELD_PAGES). A render of each shipped skill
    notes each page of the base entry whose text it reads, and the two must
    agree: a field that comes to read a page fails here until FIELD_PAGES
    names it. A page whose path alone is checked, as loading the agents'
    manifests for ``{{agent.name:<id>}}`` checks the preamble's, puts none of
    its text in the body. Before FIELD_PAGES, a change to autark-grammar.md,
    which autark's ``{{autk.grammar}}`` renders, gave autark one smoke case."""
    from utk_curio.backend.app.agents.domain import agent_text

    read: set[str] = set()
    page_text, include = agent_text.page_text, agent_text.include

    def noted_text(page: str) -> str:
        read.add(page)
        return page_text(page)

    def noted_include(page: str, including: tuple[str, ...]) -> str:
        read.add(page)
        return include(page, including)

    monkeypatch.setattr(agent_text, "page_text", noted_text)
    monkeypatch.setattr(agent_text, "include", noted_include)
    entry = scope.base_entry(REPO_ROOT).relative_to(REPO_ROOT).as_posix()
    found: dict[str, set[str]] = {}
    for name, folder in sorted(scope.skills_with_evals(REPO_ROOT).items()):
        read.clear()
        agent_text.render(REPO_ROOT / folder / "SKILL.md")
        for page in read:
            found.setdefault(f"{entry}/{page}", set()).add(name)
    assert scope.rendered(REPO_ROOT) == found
    assert "autark" in found[f"{entry}/autark-grammar.md"]

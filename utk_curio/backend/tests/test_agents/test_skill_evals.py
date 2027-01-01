"""Every skill Curio ships holds its evaluations, as agentskills.io lays them out, and their runs count as its guides say.

Each skill of ``skills/``, and each skill a package Curio ships ships, holds
``evals/evals.json`` (https://agentskills.io/skill-creation/evaluating-skills):
test cases, each with its assertions, and, for a skill a chat loads with
skill.read, about twenty trigger queries, eight to ten that should load it
and eight to ten that should not
(https://agentskills.io/skill-creation/optimizing-descriptions). The queries
run where a chat lists the skill and is not handed it, so loading it is the
chat's own choice. ``agent_eval.py skills`` runs them against a live model,
which only CI's skill-evals job does: these tests read the files, and count
runs made up here.

A skill's listing leaves the ``evals/`` at its root out, as the packager of
agentskills.io's skill-creator does: no run is offered its evaluations, no
skill.read reads one, and no export carries one.

New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS = REPO_ROOT / "agents"
#: How many trigger queries of each label a skill a chat loads holds.
EACH_SIDE = range(8, 11)


def _skill_evals():
    from utk_curio.backend.app.agents.evaluation import skill_evals

    return skill_evals


def _manifests() -> dict[str, dict]:
    """Each agent Curio ships, by its coord, as its manifest is written."""
    found = {}
    for path in sorted(AGENTS.glob("*/manifest.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("kind") != "base":
            found[path.parent.name] = manifest
    return found


def _placed(coord: str) -> frozenset[str]:
    from utk_curio.backend.app.agents.application import skill_runs
    from utk_curio.backend.app.agents.domain import builtin

    return skill_runs.placed_in(builtin.read_prompt_text(coord, "system"), skill_runs.shipped_skills())


def _packages_of(dataflow: Path | None) -> set[str]:
    if dataflow is None:
        return set()
    spec = json.loads(dataflow.read_text(encoding="utf-8"))
    return {p.get("id") if isinstance(p, dict) else p for p in (spec.get("dataflow") or {}).get("packages") or []}


def _package_of(folder: Path) -> str | None:
    """The package whose ``skills/`` holds *folder*, by its folder's name."""
    parts = folder.relative_to(REPO_ROOT).parts
    return parts[1] if parts[0] == "packages" else None


def _chat_lists(coord: str, name: str, folder: Path, dataflow: Path | None) -> str | None:
    """Why a chat of *coord* on *dataflow* does not list *name* for skill.read
    to load, or None when it does."""
    manifest = _manifests().get(coord)
    if manifest is None:
        return f"{coord} is no agent Curio ships"
    if not (manifest.get("catalog") or {}).get("listed"):
        return f"{coord} has no chat"
    package = _package_of(folder)
    if package is not None:
        if package not in _packages_of(dataflow):
            return f"its dataflow does not use {package}"
    elif manifest.get("skills") is not None and name not in manifest["skills"]:
        return f"{coord}'s manifest does not name {name}"
    instruction = (manifest.get("prompts") or {}).get("instruction") or {}
    if name in (instruction.get("skills") or ()):
        return f"{coord}'s instruction hands {name} to every chat"
    if name in _placed(coord):
        return f"{coord}'s preamble holds {name}"
    return None


def _write_skill(folder: Path, evals: dict) -> None:
    (folder / "evals" / "files").mkdir(parents=True)
    (folder / "references" / "evals").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\ndescription: Use this skill when counting street trees.\n---\n## Trees\n",
        encoding="utf-8",
    )
    (folder / "evals" / "evals.json").write_text(json.dumps(evals), encoding="utf-8")
    (folder / "evals" / "files" / "flow.json").write_text("{}", encoding="utf-8")
    (folder / "references" / "species.md").write_text("Oak, elm, maple.\n", encoding="utf-8")
    (folder / "references" / "evals" / "counted.md").write_text("Kept.\n", encoding="utf-8")


def _evals(name: str = "street-trees") -> dict:
    return {
        "skill_name": name,
        "agent": "agent.you.tree-counter@1",
        "evals": [{"id": 1, "prompt": "Count the oaks.", "expected_output": "A count.",
                   "assertions": ["The answer counts oaks.", "The answer names its source."]}],
        "trigger_queries": [{"query": "How many oaks are on my street?", "should_trigger": True},
                            {"query": "Rename the chart.", "should_trigger": False}],
    }


# --- The listing ----------------------------------------------------------------------


def test_a_skills_listing_leaves_its_root_evals_folder_out(tmp_path):
    """The files a skill lists, those skill.read reads and those an export
    carries leave out the ``evals/`` at its root, and keep a folder of that
    name deeper in the skill."""
    from utk_curio.backend.app.agents.application import skill_runs
    from utk_curio.backend.app.agents.domain import skills
    from utk_curio.backend.app.agents.repositories import user_skills

    folder = tmp_path / "street-trees"
    _write_skill(folder, _evals())
    skill = skills.parse(folder)
    assert skills.EVALS_DIR == "evals"
    assert skill.files == ("references/evals/counted.md", "references/species.md")
    assert skills.listed_files(folder) == skill.files
    run = skill_runs.RunSkills(catalog=(skill,))
    assert "evals.json" not in skill_runs.content(skill, readable=True)
    for path in ("evals/evals.json", "evals/files/flow.json"):
        assert skill_runs.read(run, {"name": "street-trees", "path": path})[0] == "refused", path
    assert skill_runs.read(run, {"name": "street-trees", "path": "references/evals/counted.md"})[0] == "ok"
    assert sorted(user_skills.read_files(folder)) == ["SKILL.md", "references/evals/counted.md",
                                                      "references/species.md"]


# --- The files ------------------------------------------------------------------------


def test_every_skill_curio_ships_holds_its_evaluations_in_the_format():
    """Every skill of ``skills/`` and every skill a shipped package ships holds
    ``evals/evals.json``, which reads: its name, at least two test cases of at
    least two assertions each, and the agent, dataflow and target each runs
    on, each dataflow a file and each node one its dataflow holds."""
    skill_evals = _skill_evals()
    folders = skill_evals.skill_folders()
    assert len(folders) >= 23, folders
    for folder in folders:
        assert skill_evals.evals_file(folder).is_file(), f"{folder.name} holds no evals/evals.json"
        evals = skill_evals.read(folder)
        assert evals.name == folder.name
        assert len(evals.cases) >= 2, folder.name
        for case in evals.cases:
            assert len(case.assertions) >= 2, (folder.name, case.id)
            assert case.context.agent in _manifests(), (folder.name, case.id, case.context.agent)
    assert [e.name for e in skill_evals.shipped_evals()] == [folder.name for folder in folders]


def test_a_skill_a_chat_loads_has_about_twenty_trigger_queries_and_any_other_none():
    """A skill some agent's chat lists for skill.read, and is not handed,
    holds eight to ten queries that should load it and eight to ten that
    should not. A skill no chat loads that way, one the preamble holds or an
    instruction hands to every chat, holds none: no run could measure them."""
    skill_evals = _skill_evals()
    for folder in skill_evals.skill_folders():
        evals = skill_evals.read(folder)
        loads = [coord for coord in _manifests()
                 if _chat_lists(coord, evals.name, folder, evals.context.dataflow) is None]
        should = sum(1 for query in evals.queries if query.should_trigger)
        should_not = len(evals.queries) - should
        if loads:
            assert should in EACH_SIDE and should_not in EACH_SIDE, (evals.name, should, should_not, loads)
        else:
            assert not evals.queries, (evals.name, "no chat loads it")


def test_trigger_queries_run_where_a_chat_lists_the_skill_and_is_not_handed_it():
    """A skill's trigger queries run on its file's top-level agent, attached
    to the canvas, whose chat lists the skill and is not handed it, on a
    dataflow that uses the skill's package when a package ships it."""
    skill_evals = _skill_evals()
    for folder in skill_evals.skill_folders():
        evals = skill_evals.read(folder)
        if not evals.queries:
            continue
        assert evals.context.target == skill_evals.CANVAS, evals.name
        assert _chat_lists(evals.context.agent, evals.name, folder, evals.context.dataflow) is None, (
            evals.name, _chat_lists(evals.context.agent, evals.name, folder, evals.context.dataflow))


def test_a_package_skills_test_cases_run_on_a_dataflow_that_uses_its_package():
    """A package's skill reaches the agents on a dataflow that uses the
    package, so each of its test cases runs on one."""
    skill_evals = _skill_evals()
    for folder in skill_evals.skill_folders():
        package = _package_of(folder)
        if package is None:
            continue
        evals = skill_evals.read(folder)
        for case in evals.cases:
            assert package in _packages_of(case.context.dataflow), (evals.name, case.id)


def test_every_node_a_shipped_check_names_is_one_its_case_dataflow_holds():
    """A check that names a node decides from that node's calls or content,
    so the node is one of its test case's dataflow: a check on a node the
    dataflow does not hold decides from nothing the run could do. Every
    check's format is read with its file (``skill_evals.read``)."""
    skill_evals = _skill_evals()
    named = 0
    for evals in skill_evals.shipped_evals():
        for case in evals.cases:
            for check in case.checks:
                node = check.holds.get("node")
                if node is None:
                    continue
                named += 1
                where = (evals.name, case.id, check.as_dict())
                assert case.context.dataflow is not None, where
                spec = json.loads(case.context.dataflow.read_text(encoding="utf-8"))
                nodes = (spec.get("dataflow") or {}).get("nodes") or []
                ids = {str(n.get("id")) for n in nodes if isinstance(n, dict)}
                assert str(node) in ids, where
    assert named, "no shipped check names a node"


def test_a_file_that_breaks_the_format_is_refused_naming_each_problem(tmp_path):
    skill_evals = _skill_evals()
    folder = tmp_path / "street-trees"
    broken = _evals("other-name")
    broken["evals"] += [{"id": 2, "prompt": "", "assertions": []},
                        {"id": 1, "prompt": "Again.", "expected_output": "x", "assertions": ["x"]}]
    broken["trigger_queries"] += [{"query": "Rename the chart.", "should_trigger": False},
                                  {"query": "Count the elms.", "should_trigger": "no"}]
    broken["target"] = {"kind": "node"}
    _write_skill(folder, broken)
    try:
        skill_evals.read(folder)
    except skill_evals.EvalsError as exc:
        message = str(exc)
    else:
        raise AssertionError("the file was read")
    for problem in ("skill_name must be 'street-trees'", "evals[2]: prompt must be text",
                    "evals[2]: expected_output must be text", "evals[2]: assertions must be a list",
                    "evals[1]: id must be a whole number no other test case has",
                    "trigger_queries[3] repeats an earlier query", "trigger_queries[4] must be",
                    "the top level: target must be"):
        assert problem in message, (problem, message)


def test_a_trigger_query_that_hands_the_chat_its_skill_is_refused_naming_what_hands_it(tmp_path):
    """A trigger query measures whether a chat loads its skill by itself, so
    one that hands the chat the skill as a person's message does is refused,
    naming what hands it, matched as a chat matches it: ``/<name>`` before the
    first other word, and each word or phrase of the skill's ``curio-asks``
    whole, in any case, a phrase's words apart by any spaces or line breaks.
    A word inside a longer one, ``/<name>`` after another word, and a skill
    with no ``curio-asks`` hand nothing. A ``SKILL.md`` that does not read is
    named too."""
    skill_evals = _skill_evals()
    asking = _evals()
    asking["trigger_queries"] = [
        {"query": "How many OAK trees are on my block?", "should_trigger": True},
        {"query": "Which oak's leaves turn first?", "should_trigger": True},
        {"query": "Count every street\ntree   here.", "should_trigger": True},
        {"query": "/street-trees Count the elms.", "should_trigger": True},
        {"query": "Is oakmoss a tree?", "should_trigger": False},
        {"query": "Count the elms, /street-trees style.", "should_trigger": False},
    ]
    folder = tmp_path / "asks" / "street-trees"
    _write_skill(folder, asking)
    (folder / "SKILL.md").write_text(
        "---\nname: street-trees\ndescription: Use this skill when counting street trees.\n"
        "metadata:\n  curio-asks: oak, Street  Tree\n---\n## Trees\n",
        encoding="utf-8",
    )
    try:
        skill_evals.read(folder)
    except skill_evals.EvalsError as exc:
        message = str(exc)
    else:
        raise AssertionError("the file was read")
    for problem in ("trigger_queries[1] holds 'oak'", "trigger_queries[2] holds 'oak'",
                    "trigger_queries[3] holds 'street tree'", "trigger_queries[4] starts with /street-trees"):
        assert f"{problem}, which hands the chat the skill" in message, (problem, message)
    for index in (5, 6):
        assert f"trigger_queries[{index}]" not in message, (index, message)

    plain = tmp_path / "plain" / "street-trees"
    queries = [item for item in asking["trigger_queries"] if not item["query"].startswith("/")]
    _write_skill(plain, {**asking, "trigger_queries": queries})
    assert [query.query for query in skill_evals.read(plain).queries] == [item["query"] for item in queries]

    unread = tmp_path / "unread" / "street-trees"
    _write_skill(unread, _evals())
    (unread / "SKILL.md").write_text("---\nname: street-trees\n---\n## Trees\n", encoding="utf-8")
    try:
        skill_evals.read(unread)
    except skill_evals.EvalsError as exc:
        assert "street-trees/SKILL.md" in str(exc), str(exc)
    else:
        raise AssertionError("a SKILL.md with no description was read")


def test_a_case_names_the_model_packages_its_account_holds_and_a_malformed_list_is_refused(tmp_path):
    """``models``, at the top level or on a test case, names the model packages
    Curio ships that a run's evaluation account holds; a case's own replaces
    the top level's, and a run's task carries them to its worker. Anything but
    a list of shipped model packages, each once, is refused by name."""
    skill_evals = _skill_evals()
    ddrnet = "model.curio.ddrnet23-slim@1"
    folder = tmp_path / "street-trees"
    evals = _evals()
    evals["models"] = [ddrnet]
    evals["evals"].append({**evals["evals"][0], "id": 2, "models": []})
    _write_skill(folder, evals)
    read = skill_evals.read(folder)
    assert read.context.models == (ddrnet,)
    assert [case.context.models for case in read.cases] == [(ddrnet,), ()]
    tasks = skill_evals.plan([read], runs=1, kinds=(skill_evals.TASK,))
    assert [task.context.models for task in tasks] == [(ddrnet,), (ddrnet,), (), ()]
    assert all(skill_evals.Task.from_dict(json.loads(json.dumps(task.as_dict()))) == task for task in tasks)
    # A file that names none holds none.
    assert skill_evals.read(_named(tmp_path / "street-oaks")).context.models == ()

    broken = _evals()
    broken["models"] = ddrnet
    broken["evals"].append({**broken["evals"][0], "id": 2, "models": [
        "ddrnet23-slim", 7, "curio.vega-lite@1", "model.curio.ghost@1", ddrnet, ddrnet]})
    _write_skill(tmp_path / "street-elms", {**broken, "skill_name": "street-elms"})
    try:
        skill_evals.read(tmp_path / "street-elms")
    except skill_evals.EvalsError as exc:
        message = str(exc)
    else:
        raise AssertionError("the file was read")
    for problem in ("the top level: models must be a list of the model packages its account holds",
                    "evals[2]: models[1] must name a model package as <id>@<major>, not 'ddrnet23-slim'",
                    "evals[2]: models[2] must name a model package as <id>@<major>, not 7",
                    "evals[2]: models[3] 'curio.vega-lite@1' is no model package Curio ships",
                    "evals[2]: models[4] 'model.curio.ghost@1' is no model package Curio ships",
                    f"evals[2]: models names {ddrnet!r} twice"):
        assert problem in message, (problem, message)


def test_a_case_names_the_other_dataflows_its_account_holds_and_a_malformed_list_is_refused(tmp_path):
    """``projects``, at the top level or on a test case, names the other
    dataflows a run's evaluation account holds, each by a path as
    ``dataflow``'s is; a case's own replaces the top level's, and a run's task
    carries them to its worker. Anything but a list of files that are there,
    each once, is refused by name."""
    skill_evals = _skill_evals()
    parks = "docs/examples/dataflows/lower-manhattan-park-shade.json"
    folder = tmp_path / "street-trees"
    evals = _evals()
    evals["projects"] = [parks, "evals/files/flow.json"]
    evals["evals"].append({**evals["evals"][0], "id": 2, "projects": []})
    _write_skill(folder, evals)
    read = skill_evals.read(folder)
    held = (REPO_ROOT / parks, folder / "evals" / "files" / "flow.json")
    assert [case.context.projects for case in read.cases] == [held, ()]
    tasks = skill_evals.plan([read], runs=1, kinds=(skill_evals.TASK,))
    assert [task.context.projects for task in tasks] == [held, held, (), ()]
    assert all(skill_evals.Task.from_dict(json.loads(json.dumps(task.as_dict()))) == task for task in tasks)
    # A file that names none holds none.
    assert skill_evals.read(_named(tmp_path / "street-oaks")).context.projects == ()

    broken = _evals("street-elms")
    broken["projects"] = [parks, parks]
    broken["evals"].append({**broken["evals"][0], "id": 2, "projects": ["docs/examples/dataflows/no-such-park.json"]})
    _write_skill(tmp_path / "street-elms", broken)
    try:
        skill_evals.read(tmp_path / "street-elms")
    except skill_evals.EvalsError as exc:
        message = str(exc)
    else:
        raise AssertionError("the file was read")
    assert ("the top level: projects must be a list of the other dataflows its account holds, each a path, once"
            in message), message
    assert "evals[2]" in message and "no-such-park.json" in message, message


def _named(folder: Path) -> Path:
    _write_skill(folder, _evals(folder.name))
    return folder


# --- Counting -------------------------------------------------------------------------


def test_trigger_rates_and_the_benchmark_count_as_agentskills_io_says(tmp_path):
    """A query passes on a trigger rate above one half when it should
    trigger, below it when it should not, and a run that failed counts in
    neither. A run whose chat delegated its work, before it loaded the skill,
    to a run Curio hands the skill did not load it, and is counted as handed
    off. The benchmark holds each
    condition's mean pass rate over its
    graded runs, the difference, and the runs with the skill split by
    whether the skill reached the model."""
    skill_evals = _skill_evals()
    folder = tmp_path / "street-trees"
    _write_skill(folder, _evals())
    evals = skill_evals.read(folder)

    def trigger(query, triggered, error=None, handed_off=None):
        return {"kind": "trigger", "skill": "street-trees", "query": query, "triggered": triggered,
                **({"error": error} if error else {}), **({"handedOff": handed_off} if handed_off else {})}

    rows = skill_evals.trigger_results(evals, [
        trigger(1, True), trigger(1, True), trigger(1, False, handed_off="node.content.generate"),
        trigger(2, True), trigger(2, False), trigger(2, False, error="the run answered 502"),
    ])
    assert rows == [
        {"query": "How many oaks are on my street?", "should_trigger": True, "triggers": 2, "runs": 3,
         "errors": 0, "handed_off": 1, "trigger_rate": 0.6667, "passed": True},
        {"query": "Rename the chart.", "should_trigger": False, "triggers": 1, "runs": 2, "errors": 1,
         "handed_off": 0, "trigger_rate": 0.5, "passed": False},
    ]
    assert skill_evals.trigger_summary(rows) == {
        "queries": 2, "judged": 2, "passed": 1, "should_trigger_rate": 0.6667,
        "should_not_trigger_rate": 0.5, "errors": 1, "runs": 5, "handed_off": 1,
    }

    def task(condition, rate, used=None, error=None):
        record = {"kind": "task", "skill": "street-trees", "case": 1, "condition": condition, "run": 1,
                  "used": used, "timing": {"duration_ms": 2000, "total_tokens": 100}}
        if error:
            record["error"] = error
        else:
            record["grading"] = {"summary": {"pass_rate": rate, "passed": 0, "failed": 0, "total": 2}}
        return record

    bench = skill_evals.benchmark(evals, [
        task("with_skill", 1.0, used=True), task("with_skill", 0.5, used=False), task("with_skill", 1.0, used=True),
        task("without_skill", 0.0), task("without_skill", 0.5), task("without_skill", 0.0),
        task("without_skill", None, error="the grader failed"),
    ])
    summary = bench["run_summary"]
    assert summary["with_skill"]["pass_rate"]["mean"] == 0.8333
    assert summary["without_skill"]["pass_rate"]["mean"] == 0.1667
    assert (summary["with_skill"]["runs"], summary["without_skill"]["runs"]) == (3, 3)
    assert summary["without_skill"]["errors"] == 1
    assert summary["delta"]["pass_rate"] == 0.6667
    assert summary["with_skill"]["used"] == {"runs": 2, "pass_rate": 1.0}
    assert summary["with_skill"]["not_used"] == {"runs": 1, "pass_rate": 0.5}
    assert summary["delta"]["time_seconds"] == 0.0 and summary["with_skill"]["tokens"]["mean"] == 100.0
    assert len(bench["runs"]) == 7
    assert skill_evals.grading_summary([{"passed": True}, {"passed": False}, {"passed": True}]) == {
        "passed": 2, "failed": 1, "total": 3, "pass_rate": 0.6667,
    }


def test_each_query_and_test_case_runs_three_times_in_each_of_its_conditions(tmp_path):
    skill_evals = _skill_evals()
    folder = tmp_path / "street-trees"
    _write_skill(folder, _evals())
    tasks = skill_evals.plan([skill_evals.read(folder)])
    assert [task.key for task in tasks] == [
        "triggers/q01/run-1", "triggers/q01/run-2", "triggers/q01/run-3",
        "triggers/q02/run-1", "triggers/q02/run-2", "triggers/q02/run-3",
        "eval-1/with_skill/run-1", "eval-1/with_skill/run-2", "eval-1/with_skill/run-3",
        "eval-1/without_skill/run-1", "eval-1/without_skill/run-2", "eval-1/without_skill/run-3",
    ]
    assert {task.condition for task in tasks if task.kind == "trigger"} == {"with_skill"}
    assert all(skill_evals.Task.from_dict(task.as_dict()) == task for task in tasks)


def test_a_grade_run_grades_each_prepared_answer_of_a_case_and_runs_no_agent(tmp_path):
    """A grade run takes a prepared answer of the grader truth to its case's
    grader: one run per answer and run, keyed under ``truth/``, holding the
    answer whole. An answer of a case the skill does not have is left out,
    and a measure of grade runs reads in the format."""
    skill_evals = _skill_evals()
    folder = tmp_path / "street-trees"
    _write_skill(folder, _evals())
    golden = {"case": 1, "name": "golden", "kind": "golden", "fails": [], "reply": "Twelve oaks, from the census.",
              "changes": {"changed": {}, "cards": [], "awaiting_review": []}, "calls": []}
    mutant = {**golden, "name": "no-source", "kind": "mutant", "fails": [2], "reply": "Twelve oaks."}
    stray = {**golden, "case": 9, "name": "golden"}
    tasks = skill_evals.plan([skill_evals.read(folder)], runs=2, kinds=(skill_evals.GRADE,),
                             answers={"street-trees": [golden, mutant, stray]})
    assert [task.key for task in tasks] == [
        "truth/eval-1/golden/run-1", "truth/eval-1/golden/run-2",
        "truth/eval-1/no-source/run-1", "truth/eval-1/no-source/run-2"]
    assert {task.kind for task in tasks} == {skill_evals.GRADE}
    assert tasks[2].answer == mutant and tasks[2].assertions == (
        "The answer counts oaks.", "The answer names its source.")
    assert all(skill_evals.Task.from_dict(task.as_dict()) == task for task in tasks)
    # No answers, no grade runs; and a plan without the kind makes none.
    assert skill_evals.plan([skill_evals.read(folder)], kinds=(skill_evals.GRADE,)) == []
    assert all(task.kind != skill_evals.GRADE for task in skill_evals.plan(
        [skill_evals.read(folder)], answers={"street-trees": [golden]}))
    measure = skill_evals.Measure.from_dict({"kinds": ["grade"], "runs": 1})
    assert measure.kinds == ("grade",) and not measure.whole
    assert [task.key for task in skill_evals.plan_measured(
        [skill_evals.read(folder)], {"street-trees": measure}, {"street-trees": [golden]})] == [
        "truth/eval-1/golden/run-1"]


def test_a_scope_measures_each_skill_as_its_measure_says(tmp_path):
    """A scope (``scripts/ci_skill_eval_scope.py``) names each skill's
    measure: a whole one runs everything three times both ways and is what a
    floor reads; a smoke one runs the first test case once, with the skill;
    a skill the scope does not name does not run; and a measure that breaks
    the format is refused naming each problem."""
    skill_evals = _skill_evals()
    trees, birds = tmp_path / "street-trees", tmp_path / "street-birds"
    _write_skill(trees, _evals())
    second = _evals("street-birds")
    second["evals"].append({"id": 2, "prompt": "Count the robins.", "expected_output": "A count.",
                            "assertions": ["The answer counts robins."]})
    _write_skill(birds, second)
    (tmp_path / "street-lights").mkdir()
    evals = [skill_evals.read(trees), skill_evals.read(birds)]

    scope = {"measures": {"street-trees": {}, "street-birds": {"kinds": ["task"], "runs": 1,
                                                              "conditions": ["with_skill"], "cases": 1}}}
    chosen = skill_evals.measures(scope)
    assert chosen["street-trees"].whole and not chosen["street-birds"].whole
    tasks = skill_evals.plan_measured(evals, chosen)
    assert [task.path for task in tasks if task.skill == "street-trees"] == [
        task.path for task in skill_evals.plan([evals[0]])]
    assert [task.path for task in tasks if task.skill == "street-birds"] == ["street-birds/eval-1/with_skill/run-1"]
    assert skill_evals.plan_measured(evals, {"street-lights": skill_evals.Measure()}) == []
    assert skill_evals.Measure.from_dict(chosen["street-birds"].as_dict()) == chosen["street-birds"]
    # The test cases alone, both ways, are whole too: a floor reads only those.
    assert skill_evals.Measure(kinds=("task",)).whole

    try:
        skill_evals.measures({"measures": {"street-trees": {"kinds": ["guess"], "runs": 0,
                                                            "conditions": ["half"]}}})
    except skill_evals.EvalsError as exc:
        message = str(exc)
    else:
        raise AssertionError("a measure that breaks the format was read")
    for problem in ("kinds must name", "conditions must name", "runs must be a whole number"):
        assert problem in message, message
    try:
        skill_evals.measures({"skills": {}})
    except skill_evals.EvalsError as exc:
        assert "measures" in str(exc)
    else:
        raise AssertionError("a scope without measures was read")


# --- The endpoint ---------------------------------------------------------------------


def test_the_endpoint_comes_from_three_variables_and_no_output_may_hold_it(tmp_path):
    """The endpoint is read from the three variables, a missing one named by
    its name alone; its ``repr`` names the model alone; and a file under a
    run's folder that holds its key, its base URL, its host and port or its
    host is found."""
    skill_evals = _skill_evals()
    env = {"CURIO_EVAL_BASE_URL": "https://models.example.org:8443/v1/", "CURIO_EVAL_API_KEY": "not-a-real-key-0123",
           "CURIO_EVAL_MODEL": "a-model"}
    try:
        skill_evals.Endpoint.from_env({"CURIO_EVAL_MODEL": "a-model"})
    except LookupError as exc:
        assert str(exc) == "set CURIO_EVAL_BASE_URL, CURIO_EVAL_API_KEY", exc
    else:
        raise AssertionError("an endpoint was read without its URL and key")
    endpoint = skill_evals.Endpoint.from_env(env)
    assert repr(endpoint) == "Endpoint(model='a-model')"
    assert endpoint.secrets() == {
        "eval-api-key": "not-a-real-key-0123", "eval-base-url": "https://models.example.org:8443/v1/",
        "eval-base-url-bare": "https://models.example.org:8443/v1", "eval-endpoint": "models.example.org:8443",
        "eval-host": "models.example.org",
    }
    (tmp_path / "skill" / "triggers").mkdir(parents=True)
    (tmp_path / "skill" / "clean.json").write_text('{"model": "a-model"}', encoding="utf-8")
    for at, secret in enumerate(("not-a-real-key-0123", "models.example.org", "https://models.example.org:8443/v1")):
        (tmp_path / "skill" / "triggers" / f"{at}.log").write_text(f"failed at {secret} once", encoding="utf-8")
    assert skill_evals.leaks(tmp_path, endpoint) == ["skill/triggers/0.log", "skill/triggers/1.log",
                                                     "skill/triggers/2.log"]
    loopback = skill_evals.Endpoint(base_url="http://127.0.0.1:9/v1", api_key="not-a-real-key-0123", model="m")
    assert "eval-host" not in loopback.secrets() and loopback.secrets()["eval-endpoint"] == "127.0.0.1:9"


def test_a_change_card_tells_the_grader_whether_it_offers_its_undo():
    """The grader reads each change card of a run's reply as the chat shows
    it: what it says, and ``undo``, whether it offers its Undo, which the
    chat's card does while its change has an id and is not undone. Anything
    else the reply holds is no change card."""
    skill_evals = _skill_evals()
    change_cards = getattr(skill_evals, "change_cards", None)
    assert change_cards is not None, "the grader is not told whether a change card offers its Undo"
    content = [
        {"type": "text", "text": "The code is back."},
        {"type": "change", "changeId": "c1", "status": "applied", "tool": "node.content.write", "kind": "content",
         "summary": "Replaced the content of the node", "lines": ["Python Computation node"], "nodeId": "n1",
         "preview": "return 1"},
        {"type": "change", "changeId": "c2", "status": "undone", "tool": "node.create", "kind": "node",
         "summary": "Added a node", "lines": [], "nodeId": "n2", "nodeType": "curio.builtin/python-computation"},
        {"type": "change", "status": "applied", "tool": "node.settings.write", "kind": "settings",
         "summary": "Changed the node's settings", "lines": [], "nodeId": "n3"},
    ]
    assert change_cards(content) == [
        {"tool": "node.content.write", "kind": "content", "summary": "Replaced the content of the node",
         "lines": ["Python Computation node"], "nodeId": "n1", "undo": True},
        {"tool": "node.create", "kind": "node", "summary": "Added a node", "lines": [], "nodeId": "n2",
         "nodeType": "curio.builtin/python-computation", "undo": False},
        {"tool": "node.settings.write", "kind": "settings", "summary": "Changed the node's settings", "lines": [],
         "nodeId": "n3", "undo": False},
    ]


def test_a_report_card_reaches_the_grader_as_part_of_the_reply():
    """A reply that ends with a report card, as the Evaluator's do, reads to
    the grader with the card after its words, all the chat's card shows: the
    verdict and findings the model wrote, and the checks and the tries its
    calls answered, with the rows a check fails and what each try made, whom
    it was asked by left out. A reply with no card reads as it is, so the
    grade of every other skill's runs reads what it read before."""
    from utk_curio.backend.app.agents.domain import agent_text
    from utk_curio.tools import skill_eval_worker

    skill_evals = _skill_evals()
    report_cards = getattr(skill_evals, "report_cards", None)
    assert report_cards is not None, "the grader is not shown the report card a reply ends with"
    report = {
        "type": "report", "verdict": "Not right: 1 problem",
        "findings": [{"kind": "problem", "title": "Top zip codes keeps the zip codes with the least green roof.",
                      "evidence": "`top.sort_values(by='VEGETATED_SQFT', ascending=True)`"}],
        "checks": [{"nodeId": "roofs-top-zips", "title": "Top zip codes", "source": "last", "rows": 10, "checks": [
            {"check": "VEGETATED_SQFT above 1,000", "passed": False, "failing": 2, "failingRows": {
                "columns": ["VEGETATED_SQFT", "ZIP"], "rows": [{"VEGETATED_SQFT": 12, "ZIP": "60601"},
                                                               {"VEGETATED_SQFT": 40, "ZIP": "60602"}]}}]}],
        "tries": [{"try": 1, "controls": [{"nodeId": "roofs-top-zips", "widget": "top_n",
                                           "label": "How many zip codes", "value": 25, "now": 10}],
                   "nodes": [{"nodeId": "roofs-top-zips", "title": "Top zip codes", "status": "ran", "rows": 25}],
                   "note": "The chart draws 25 bars."}],
        "askedBy": {"account": "41", "name": "Eval"},
    }
    change = {"type": "change", "changeId": "c1", "status": "applied", "tool": "node.create", "kind": "node",
              "summary": "Added a node", "lines": []}
    cards = report_cards([change, report])
    assert cards == [{key: value for key, value in report.items() if key not in ("type", "askedBy")}]
    assert report_cards([change]) == []

    words = "No. This is advice: I changed nothing and kept nothing."
    graded = skill_eval_worker._graded_reply({"reply": f"\n{words}\n", "content": [change, report]})
    told = agent_text.section("skill-evals.md", "grader-report")
    assert graded == words + "\n\n" + agent_text.fill(
        told, {"report": json.dumps(cards, indent=2, ensure_ascii=False)}, "skill-evals.md")
    shown = json.loads(graded[graded.index("\n[") + 1:])
    assert shown == cards
    assert shown[0]["checks"][0]["checks"][0]["failingRows"]["rows"][0] == {"VEGETATED_SQFT": 12, "ZIP": "60601"}
    assert shown[0]["tries"][0]["nodes"][0]["rows"] == 25
    assert "askedBy" not in graded and '"Eval"' not in graded
    # The card's place in the grader's words, and a reply with no card.
    assert "<report>" in agent_text.fill(told, {"report": "<report>"}, "skill-evals.md")
    assert skill_eval_worker._graded_reply({"reply": f" {words} ", "content": [change]}) == words
    assert skill_eval_worker._graded_reply({"reply": "", "content": [report]}).startswith(told.split("{report}")[0])


def test_the_rows_of_a_candidates_card_reach_the_grader_under_the_reply():
    """A reply that offers data to pick from may say no more than "pick one",
    since the chat shows its card under it. The grader reads each row with its
    lane, its probe and its download steps left out, before a report card and
    after the reply's words. On 2027-01-01 graders that were shown no row
    failed 19 of the 48 points that checks had decided on answers with such a
    card, each of them met."""
    from utk_curio.backend.app.agents.domain import agent_text
    from utk_curio.tools import skill_eval_worker

    skill_evals = _skill_evals()
    oaks = {"name": "Street oaks", "datasetId": "data.city.oaks", "fit": {"score": 90, "rationale": "Every oak"}}
    elms = {"name": "Street elms", "sourceId": "source.city@1", "resourceId": "elms", "access": "fetchable"}
    probed = {"verification": {"status": "verified"}, "accessWhy": "It answered with data", "downloadSteps": ["Open it"]}
    card = {"type": "datasetCandidates", "lanes": {"catalog": [oaks], "external": [{**elms, **probed}]}}
    rows = [{"lane": "catalog", **oaks}, {"lane": "external", **elms}]
    assert skill_evals.candidate_rows([card]) == rows

    told = agent_text.section("skill-evals.md", "grader-candidates")
    offer = agent_text.fill(told, {"candidates": json.dumps(rows, indent=2, ensure_ascii=False)}, "skill-evals.md")
    graded = skill_eval_worker._graded_reply({"reply": "Pick one.", "content": [card]})
    assert graded == f"Pick one.\n\n{offer}"
    assert json.loads(graded[graded.index("\n[") + 1:]) == rows
    # A reply that is its card alone, and one that ends with a report card too.
    assert skill_eval_worker._graded_reply({"reply": "", "content": [card]}) == offer
    both = skill_eval_worker._graded_reply({"reply": "Pick one.", "content": [
        {"type": "report", "verdict": "Nothing is wrong", "findings": []}, card]})
    assert both.startswith(f"Pick one.\n\n{offer}\n\n") and "Nothing is wrong" in both[len(offer):]


def test_the_graders_words_are_a_page_of_the_base_entry_with_a_place_for_each_value():
    from utk_curio.backend.app.agents.domain import agent_text

    assert "skill-evals.md" in agent_text.pages()
    assert agent_text.section("skill-evals.md", "grader").startswith("You grade one answer")
    values = {name: f"<{name}>" for name in
              ("prompt", "expected_output", "assertions", "reply", "changes", "tools")}
    filled = agent_text.fill(agent_text.section("skill-evals.md", "grader-task"), values, "skill-evals.md")
    assert all(f"<{name}>" in filled for name in values)

"""Skill evaluations, as agentskills.io describes them: what each skill's ``evals/evals.json`` holds, and how its runs are counted.

A skill's folder may hold ``evals/evals.json``
(https://agentskills.io/skill-creation/evaluating-skills), which its listing
leaves out (``domain/skills.py``), so no run is offered it:

- ``skill_name``: the skill's name, its folder's.
- ``evals``: test cases, each an ``id``, a ``prompt`` (a realistic user
  message), an ``expected_output`` (what success looks like) and
  ``assertions`` (what a grader checks the answer against).
- ``trigger_queries``, for a skill a chat loads with ``skill.read``: about
  twenty queries, each a ``query`` and whether it ``should_trigger`` the
  skill, half of each (https://agentskills.io/skill-creation/optimizing-descriptions).
  No query may hand the chat the skill as a person's message does, through
  ``/<name>`` before its first other word (``skill_format.named_in``) or a
  word or phrase of the skill's ``curio-asks`` (``skill_format.asks_held``):
  its runs could not measure whether the chat loads the skill by itself.

Curio's own fields say where a test case runs, at the top level and on any
test case: ``agent``, the agent whose chat runs it (``<id>@<major>``);
``dataflow``, the dataflow its project starts as (a path in Curio's shipped
folders, or in the skill's folder when it starts with ``evals/``); and
``target``, what the agent is attached to (``{"kind": "canvas"}``, the
default, or ``{"kind": "node", "node": <id>}``); and ``models``, the model
packages Curio ships that the run's evaluation account holds, each
``<id>@<major>``, which its worker adds to the account before the run, as the
Model Catalog's Add adds one, so ``models.search`` lists them (none by
default). A test case may also hold ``checks``: assertions decided from a
run's own record, with no model (``checks.py``).

``agent_eval.py skills`` runs each trigger query and each test case three
times (:data:`RUNS`):

- **Trigger rate:** a query's runs that loaded the skill, of its runs. A
  query that should trigger passes above :data:`THRESHOLD`, one that should
  not below it. A run whose chat delegated its work, before it loaded the
  skill, to a run Curio hands the skill handed the work to the skill without
  consulting it, so it did not load it (``handed_off`` counts those runs).
- **Task result:** each test case with the skill (``with_skill``: the agent
  as Curio ships it) and without it (``without_skill``: the same agent with
  the skill taken out of every run's skills: its catalog, what it is handed
  and its preamble). A grader checks each answer against the assertions, and
  ``benchmark.json`` sets the two side by side.
- **Grade runs:** each prepared answer of the grader truth
  (``grader_truth.py``), graded by the model measured with no run of the
  agent. The benchmark counts how often those grades agree with the truth
  (``benchmark.agreement``).

A run that failed (an error) is counted apart: it is left out of every rate.

The endpoint is read from three variables, :data:`ENV_BASE_URL`,
:data:`ENV_API_KEY` and :data:`ENV_MODEL`. Nothing is written with the key
or the base URL: every output is scrubbed of them (:meth:`Endpoint.secrets`),
and :func:`leaks` reads each output file again for them. An error's words lose
every other host they name too (:func:`without_hosts`): a gateway's error names
the model's own server behind it.
"""

from __future__ import annotations

import json
import os
import re
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from utk_curio import shipped
from utk_curio.backend.app.agents.domain import skills as skill_format
from utk_curio.backend.app.agents.evaluation import checks as case_checks
from utk_curio.backend.app.packages.service import PACKAGE_DIR_RE as _PACKAGE
from utk_curio.common.redaction import REDACTED_TEMPLATE

#: The file of a skill's ``evals/`` folder that holds its evaluations.
EVALS_FILE = "evals.json"
#: How many times each query and each test case runs, in each condition.
RUNS = 3
#: The trigger rate a query that should trigger passes above, and one that
#: should not passes below.
THRESHOLD = 0.5
#: The two conditions a test case runs in.
WITH_SKILL = "with_skill"
WITHOUT_SKILL = "without_skill"
CONDITIONS = (WITH_SKILL, WITHOUT_SKILL)
#: The two kinds of run.
TRIGGER = "trigger"
TASK = "task"
#: The run that grades a prepared answer of a test case, with no run of the
#: agent: the grader truth's (``grader_truth.py``), graded by the model measured.
GRADE = "grade"
KINDS = (TRIGGER, TASK, GRADE)
#: The variables the endpoint is read from.
ENV_BASE_URL = "CURIO_EVAL_BASE_URL"
ENV_API_KEY = "CURIO_EVAL_API_KEY"
ENV_MODEL = "CURIO_EVAL_MODEL"
#: What a run's agent is attached to when its test case names nothing.
CANVAS = "canvas"
NODE = "node"
#: The kind of package a ``models`` entry names, as its manifest says it.
MODEL_KIND = "model"
#: Where a skill's own files for its evaluations start, in a ``dataflow`` path.
_OWN_PREFIX = f"{skill_format.EVALS_DIR}/"
#: Hosts a needle is not searched for by name alone: Curio's own text names them.
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


class EvalsError(ValueError):
    """An ``evals/evals.json`` that cannot be read, naming every problem."""


@dataclass(frozen=True)
class Context:
    """Where a run happens: the agent whose chat runs it, the dataflow its
    project starts as, what the agent is attached to, and the model packages
    its account holds."""

    agent: str
    #: The dataflow's file, or None for an empty dataflow.
    dataflow: Path | None
    #: ``canvas``, or ``node`` with :attr:`node`.
    target: str = CANVAS
    node: str | None = None
    #: The model packages its evaluation account holds, each ``<id>@<major>``.
    models: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "agent": self.agent,
            "dataflow": str(self.dataflow) if self.dataflow else None,
            "target": self.target,
            "node": self.node,
            "models": list(self.models),
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "Context":
        dataflow = data.get("dataflow")
        return cls(agent=data["agent"], dataflow=Path(dataflow) if dataflow else None,
                   target=data.get("target") or CANVAS, node=data.get("node"),
                   models=tuple(data.get("models") or ()))


@dataclass(frozen=True)
class Case:
    """One test case of ``evals``."""

    id: int
    prompt: str
    expected_output: str
    assertions: tuple[str, ...]
    context: Context
    #: The assertions its run's record decides, with no model (``checks.py``).
    checks: tuple = ()


@dataclass(frozen=True)
class Query:
    """One query of ``trigger_queries``, by its place in the list (from 1)."""

    index: int
    query: str
    should_trigger: bool


@dataclass(frozen=True)
class SkillEvals:
    """A skill's ``evals/evals.json``, read."""

    name: str
    #: The skill's folder.
    folder: Path
    cases: tuple[Case, ...]
    queries: tuple[Query, ...]
    #: Where the trigger queries run: the file's top-level fields.
    context: Context

    @property
    def file(self) -> Path:
        return self.folder / skill_format.EVALS_DIR / EVALS_FILE


# --- Reading ------------------------------------------------------------------------


def evals_file(folder) -> Path:
    """Where the skill in *folder* keeps its evaluations."""
    return Path(folder) / skill_format.EVALS_DIR / EVALS_FILE


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _context(data: Mapping, folder: Path, default: Context | None, where: str,
             problems: list[str]) -> Context | None:
    """The context *data* names, each field it leaves out taken from *default*."""
    agent = data.get("agent", default.agent if default else None)
    if not _text(agent) or "@" not in agent:
        problems.append(f"{where}: agent must name an agent as <id>@<major>, not {agent!r}")
        return None
    dataflow = default.dataflow if default else None
    if "dataflow" in data:
        dataflow = _dataflow_path(data["dataflow"], folder, where, problems)
    target, node = (default.target, default.node) if default else (CANVAS, None)
    if "target" in data:
        raw = data["target"]
        kind = raw.get("kind") if isinstance(raw, Mapping) else None
        if kind == CANVAS:
            target, node = CANVAS, None
        elif kind == NODE and _text(raw.get("node")):
            target, node = NODE, raw["node"]
        else:
            problems.append(f"{where}: target must be {{\"kind\": \"canvas\"}} or a node by its id, not {raw!r}")
    if target == NODE and node and dataflow is not None and dataflow.is_file():
        ids = {n.get("id") for n in _nodes(dataflow)}
        if node not in ids:
            problems.append(f"{where}: the dataflow holds no node {node!r}")
    models = default.models if default else ()
    if "models" in data:
        models = _models(data["models"], where, problems)
    return Context(agent=agent, dataflow=dataflow, target=target, node=node, models=models)


def _models(raw, where: str, problems: list[str]) -> tuple[str, ...]:
    """The model packages *raw* names: each a model package Curio ships, as
    ``<id>@<major>``, once."""
    if not isinstance(raw, list):
        problems.append(f"{where}: models must be a list of the model packages its account holds, each "
                        f"<id>@<major>, not {raw!r}")
        return ()
    found: list[str] = []
    for at, name in enumerate(raw, start=1):
        if not _text(name) or not _PACKAGE.match(name):
            problems.append(f"{where}: models[{at}] must name a model package as <id>@<major>, not {name!r}")
        elif not _ships_model(name):
            problems.append(f"{where}: models[{at}] {name!r} is no model package Curio ships")
        elif name in found:
            problems.append(f"{where}: models names {name!r} twice")
        else:
            found.append(name)
    return tuple(found)


def _ships_model(name: str) -> bool:
    """Whether Curio ships a package *name* (``<id>@<major>``) of kind ``model``."""
    try:
        manifest = json.loads((shipped.path("packages") / name / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, Mapping) and manifest.get("kind") == MODEL_KIND


def _dataflow_path(value, folder: Path, where: str, problems: list[str]) -> Path | None:
    if value is None:
        return None
    if not _text(value):
        problems.append(f"{where}: dataflow must be a path, not {value!r}")
        return None
    try:
        path = folder / value if value.startswith(_OWN_PREFIX) else shipped.path(value)
    except ValueError as exc:
        problems.append(f"{where}: {exc}")
        return None
    if ".." in Path(value).parts or not path.is_file():
        problems.append(f"{where}: the dataflow {value!r} is no file")
        return None
    return path


def _nodes(dataflow: Path) -> list[dict]:
    try:
        spec = json.loads(dataflow.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    nodes = (spec.get("dataflow") or {}).get("nodes") if isinstance(spec, dict) else None
    return [n for n in nodes if isinstance(n, dict)] if isinstance(nodes, list) else []


def _case(raw, folder: Path, default: Context | None, seen: set, problems: list[str]) -> Case | None:
    where = f"evals[{raw.get('id') if isinstance(raw, Mapping) else '?'}]"
    if not isinstance(raw, Mapping):
        problems.append(f"{where} is no object")
        return None
    case_id = raw.get("id")
    if not isinstance(case_id, int) or isinstance(case_id, bool) or case_id in seen:
        problems.append(f"{where}: id must be a whole number no other test case has")
        return None
    seen.add(case_id)
    for key in ("prompt", "expected_output"):
        if not _text(raw.get(key)):
            problems.append(f"{where}: {key} must be text")
    assertions = raw.get("assertions")
    if not isinstance(assertions, list) or not assertions or not all(_text(a) for a in assertions):
        problems.append(f"{where}: assertions must be a list of statements")
        assertions = []
    context = _context(raw, folder, default, where, problems)
    found = case_checks.read(raw.get("checks"), len(assertions), where, problems)
    if context is None or not _text(raw.get("prompt")) or not _text(raw.get("expected_output")):
        return None
    return Case(id=case_id, prompt=raw["prompt"], expected_output=raw["expected_output"],
                assertions=tuple(assertions), context=context, checks=found)


def _queries(raw, skill: skill_format.Skill | None, problems: list[str]) -> tuple[Query, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        problems.append("trigger_queries must be a list")
        return ()
    listed = {skill.name, *(folder.name for folder in skill_folders())} if skill else set()
    found: list[Query] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        query = item.get("query") if isinstance(item, Mapping) else None
        should = item.get("should_trigger") if isinstance(item, Mapping) else None
        if not _text(query) or not isinstance(should, bool):
            problems.append(f"trigger_queries[{index}] must be a query and should_trigger, true or false")
            continue
        if query in seen:
            problems.append(f"trigger_queries[{index}] repeats an earlier query")
            continue
        seen.add(query)
        handing = _hands_the_chat(query, skill, listed)
        if handing:
            problems.append(f"trigger_queries[{index}] {handing}, which hands the chat the skill")
            continue
        found.append(Query(index=index, query=query, should_trigger=should))
    return tuple(found)


def _hands_the_chat(query: str, skill: skill_format.Skill | None, listed: set[str]) -> str | None:
    """What in *query* hands the chat *skill* as a person's message does:
    ``/<name>`` before its first other word, each name one of *listed*, the
    skills Curio ships and *skill* (``skill_format.named_in``), or a word or
    phrase of *skill*'s ``curio-asks`` (``skill_format.asks_held``). None when
    nothing does."""
    if skill is None:
        return None
    if skill.name in skill_format.named_in(query, listed):
        return f"starts with /{skill.name}"
    held = skill_format.asks_held(query, skill)
    if held:
        return "holds " + ", ".join(repr(phrase) for phrase in held)
    return None


def read(folder) -> SkillEvals:
    """The evaluations of the skill in *folder*. Raises :class:`EvalsError`
    naming every problem of its ``evals/evals.json``, and its ``SKILL.md``'s
    when it does not read as Curio reads a skill it ships, strictly."""
    folder = Path(folder)
    file = evals_file(folder)
    where = f"{folder.name}/{skill_format.EVALS_DIR}/{EVALS_FILE}"
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalsError(f"{where} cannot be read: {exc}") from None
    if not isinstance(data, Mapping):
        raise EvalsError(f"{where} is no JSON object")
    problems: list[str] = []
    try:
        skill = skill_format.parse(folder)
    except skill_format.SkillError as exc:
        skill = None
        problems.append(str(exc))
    if data.get("skill_name") != folder.name:
        problems.append(f"skill_name must be {folder.name!r}, its folder's name")
    default = _context(data, folder, None, "the top level", problems)
    cases_raw = data.get("evals")
    if not isinstance(cases_raw, list) or not cases_raw:
        problems.append("evals must be a list of test cases")
        cases_raw = []
    seen: set = set()
    cases = [_case(raw, folder, default, seen, problems) for raw in cases_raw]
    queries = _queries(data.get("trigger_queries"), skill, problems)
    if problems or default is None:
        raise EvalsError(f"{where}: " + "; ".join(problems))
    return SkillEvals(name=folder.name, folder=folder, cases=tuple(c for c in cases if c),
                      queries=queries, context=default)


def skill_folders() -> tuple[Path, ...]:
    """The folders of every skill Curio ships: those of ``skills/``, then
    those each package Curio ships keeps in its ``skills/``."""
    packaged = sorted(path.parent for path in shipped.path("packages").glob(f"*/skills/*/{skill_format.SKILL_FILE}"))
    return (*skill_format.shipped_folders(), *packaged)


def shipped_evals() -> tuple[SkillEvals, ...]:
    """The evaluations of every skill Curio ships that holds them."""
    return tuple(read(folder) for folder in skill_folders() if evals_file(folder).is_file())


# --- Planning -----------------------------------------------------------------------


@dataclass(frozen=True)
class Task:
    """One run: a trigger query's or a test case's, in one condition."""

    kind: str
    skill: str
    #: The run's folder in the results, from the skill's: ``triggers/q07/run-2``
    #: or ``eval-3/with_skill/run-1``.
    key: str
    condition: str
    run: int
    message: str
    context: Context
    #: A trigger query's place and label.
    query: int | None = None
    should_trigger: bool | None = None
    #: A test case's id, what success looks like, and its assertions.
    case: int | None = None
    expected_output: str | None = None
    assertions: tuple[str, ...] = ()
    #: The prepared answer a grade run grades: its ``name``, ``kind``,
    #: ``fails``, ``reply``, ``changes`` and ``calls``.
    answer: Mapping | None = None

    @property
    def path(self) -> str:
        return f"{self.skill}/{self.key}"

    def as_dict(self) -> dict:
        return {
            "kind": self.kind, "skill": self.skill, "key": self.key, "condition": self.condition,
            "run": self.run, "message": self.message, "context": self.context.as_dict(),
            "query": self.query, "should_trigger": self.should_trigger, "case": self.case,
            "expected_output": self.expected_output, "assertions": list(self.assertions),
            "answer": dict(self.answer) if self.answer is not None else None,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "Task":
        values = dict(data)
        values["context"] = Context.from_dict(data["context"])
        values["assertions"] = tuple(data.get("assertions") or ())
        return cls(**values)


def plan(evals: Iterable[SkillEvals], *, runs: int = RUNS, kinds: Iterable[str] = (TRIGGER, TASK),
         conditions: Iterable[str] = CONDITIONS, cases: int | None = None,
         answers: Mapping[str, Iterable[Mapping]] | None = None) -> list[Task]:
    """Every run of *evals*, *runs* times each: each trigger query (with the
    skill, as it ships), then each test case in each of *conditions*, with
    the skill and without it; only the first *cases* test cases when it is
    given. A grade run grades each of a skill's prepared *answers*, by skill:
    each a ``case``, ``name``, ``kind``, ``fails``, ``reply``, ``changes``
    and ``calls`` (the runner reads them from ``grader_truth.py``)."""
    kinds = set(kinds)
    conditions = [condition for condition in CONDITIONS if condition in set(conditions)]
    tasks: list[Task] = []
    for skill in evals:
        if TRIGGER in kinds:
            for query in skill.queries:
                for run in range(1, runs + 1):
                    tasks.append(Task(
                        kind=TRIGGER, skill=skill.name, key=f"triggers/q{query.index:02d}/run-{run}",
                        condition=WITH_SKILL, run=run, message=query.query, context=skill.context,
                        query=query.index, should_trigger=query.should_trigger,
                    ))
        if TASK in kinds:
            for case in skill.cases[:cases]:
                for condition in conditions:
                    for run in range(1, runs + 1):
                        tasks.append(Task(
                            kind=TASK, skill=skill.name, key=f"eval-{case.id}/{condition}/run-{run}",
                            condition=condition, run=run, message=case.prompt, context=case.context,
                            case=case.id, expected_output=case.expected_output, assertions=case.assertions,
                        ))
        if GRADE in kinds:
            by_id = {case.id: case for case in skill.cases}
            for answer in (answers or {}).get(skill.name) or ():
                case = by_id.get(answer.get("case"))
                if case is None:
                    continue
                for run in range(1, runs + 1):
                    tasks.append(Task(
                        kind=GRADE, skill=skill.name, key=f"truth/eval-{case.id}/{answer['name']}/run-{run}",
                        condition=WITH_SKILL, run=run, message=case.prompt, context=case.context,
                        case=case.id, expected_output=case.expected_output, assertions=case.assertions,
                        answer=answer,
                    ))
    return tasks


@dataclass(frozen=True)
class Measure:
    """What one evaluation measures of one skill: which kinds of run, how
    many runs of each, in which conditions, and how many of its test cases
    (from the first; None for all). The default is the whole of it, which a
    skill's floor is held to (:attr:`whole`)."""

    kinds: tuple[str, ...] = (TRIGGER, TASK)
    runs: int = RUNS
    conditions: tuple[str, ...] = CONDITIONS
    cases: int | None = None

    @property
    def whole(self) -> bool:
        """Whether its test cases run as a floor reads them: every case,
        :data:`RUNS` times, with the skill and without it."""
        return (TASK in self.kinds and self.runs >= RUNS and set(self.conditions) == set(CONDITIONS)
                and self.cases is None)

    def as_dict(self) -> dict:
        return {"kinds": list(self.kinds), "runs": self.runs, "conditions": list(self.conditions),
                "cases": self.cases}

    @classmethod
    def from_dict(cls, data, where: str = "a measure") -> "Measure":
        """The measure *data* names, each field it leaves out the whole one's.
        Raises :class:`EvalsError` naming what is wrong with it."""
        if not isinstance(data, Mapping):
            raise EvalsError(f"{where} is no object")
        kinds = tuple(data.get("kinds") or (TRIGGER, TASK))
        conditions = tuple(data.get("conditions") or CONDITIONS)
        runs, cases = data.get("runs", RUNS), data.get("cases")
        problems = []
        if not kinds or not set(kinds) <= set(KINDS):
            problems.append(f"kinds must name {', '.join(KINDS[:-1])} or {KINDS[-1]}, not {list(kinds)}")
        if not conditions or not set(conditions) <= set(CONDITIONS):
            problems.append(f"conditions must name {' or '.join(CONDITIONS)}, not {list(conditions)}")
        for key, value in (("runs", runs), ("cases", cases)):
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
                problems.append(f"{key} must be a whole number above 0")
        if runs is None:
            problems.append("runs must be a whole number above 0")
        if problems:
            raise EvalsError(f"{where}: " + "; ".join(problems))
        return cls(kinds=kinds, runs=runs, conditions=conditions, cases=cases)


def measures(data) -> dict[str, Measure]:
    """The measure of each skill a scope names, ``{skill: measure}``, from
    its ``measures`` (``scripts/ci_skill_eval_scope.py`` writes it). Raises
    :class:`EvalsError` naming what is wrong with it."""
    found = data.get("measures") if isinstance(data, Mapping) else None
    if not isinstance(found, Mapping):
        raise EvalsError("a scope's measures must be an object of skills")
    return {str(name): Measure.from_dict(value, f"the measure of {name}") for name, value in found.items()}


def plan_measured(evals: Iterable[SkillEvals], chosen: Mapping[str, Measure],
                  answers: Mapping[str, Iterable[Mapping]] | None = None) -> list[Task]:
    """Every run of each skill of *evals* that *chosen* measures, as its
    measure says; a grade run grades each of the skill's *answers*."""
    tasks: list[Task] = []
    for skill in evals:
        measure = chosen.get(skill.name)
        if measure is not None:
            tasks.extend(plan([skill], runs=measure.runs, kinds=measure.kinds, conditions=measure.conditions,
                              cases=measure.cases, answers=answers))
    return tasks


# --- Counting -----------------------------------------------------------------------


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 4) if values else None


def _stddev(values: list[float]) -> float | None:
    return round(statistics.pstdev(values), 4) if len(values) > 1 else (0.0 if values else None)


def _stat(values: list[float]) -> dict:
    return {"mean": _mean(values), "stddev": _stddev(values),
            "min": min(values) if values else None, "max": max(values) if values else None}


def trigger_results(skill: SkillEvals, results: Iterable[Mapping]) -> list[dict]:
    """Each trigger query of *skill* as agentskills.io's script reports it,
    from its runs' *results*: how many runs loaded the skill, of how many ran
    without an error, the rate, and whether the query passed. A run whose
    chat delegated its work, before loading the skill, to a run Curio hands
    the skill did not load it; how many did is ``handed_off``."""
    by_query: dict[int, list[Mapping]] = {}
    for result in results:
        if result.get("kind") == TRIGGER and result.get("skill") == skill.name:
            by_query.setdefault(result["query"], []).append(result)
    rows = []
    for query in skill.queries:
        runs = by_query.get(query.index, [])
        ok = [r for r in runs if not r.get("error")]
        triggers = sum(1 for r in ok if r.get("triggered"))
        rate = triggers / len(ok) if ok else None
        passed = None if rate is None else (rate > THRESHOLD if query.should_trigger else rate < THRESHOLD)
        rows.append({
            "query": query.query, "should_trigger": query.should_trigger, "triggers": triggers,
            "runs": len(ok), "errors": len(runs) - len(ok),
            "handed_off": sum(1 for r in ok if r.get("handedOff") and not r.get("triggered")),
            "trigger_rate": None if rate is None else round(rate, 4), "passed": passed,
        })
    return rows


def trigger_summary(rows: list[dict]) -> dict | None:
    """What a skill's trigger queries came to: how many passed, the mean rate
    of those that should trigger and of those that should not."""
    if not rows:
        return None
    judged = [row for row in rows if row["passed"] is not None]
    should = [row["trigger_rate"] for row in judged if row["should_trigger"]]
    should_not = [row["trigger_rate"] for row in judged if not row["should_trigger"]]
    return {
        "queries": len(rows), "judged": len(judged), "passed": sum(1 for row in judged if row["passed"]),
        "should_trigger_rate": _mean(should), "should_not_trigger_rate": _mean(should_not),
        "errors": sum(row["errors"] for row in rows),
        "runs": sum(row["runs"] for row in rows), "handed_off": sum(row["handed_off"] for row in rows),
    }


def benchmark(skill: SkillEvals, results: Iterable[Mapping]) -> dict:
    """*skill*'s test cases with the skill and without it, from their runs'
    *results*, as agentskills.io's ``benchmark.json``: each condition's pass
    rate, time and tokens over its runs, and the difference. A run with the
    skill also says whether the skill reached the model (loaded with
    ``skill.read``, handed, or in its preamble), and the pass rate is split by
    that too."""
    runs = [r for r in results if r.get("kind") == TASK and r.get("skill") == skill.name]
    summary: dict = {}
    listed = []
    means: dict[str, dict[str, float | None]] = {}
    for condition in CONDITIONS:
        mine = [r for r in runs if r.get("condition") == condition]
        graded = [r for r in mine if not r.get("error") and isinstance(r.get("grading"), Mapping)]
        values = {
            "pass_rate": [r["grading"]["summary"]["pass_rate"] for r in graded],
            "time_seconds": [r["timing"]["duration_ms"] / 1000 for r in graded],
            "tokens": [float(r["timing"]["total_tokens"]) for r in graded],
        }
        means[condition] = {key: statistics.fmean(found) if found else None for key, found in values.items()}
        entry = {**{key: _stat(found) for key, found in values.items()},
                 "runs": len(graded), "errors": len(mine) - len(graded)}
        if condition == WITH_SKILL:
            used = [r for r in graded if r.get("used")]
            entry["used"] = {"runs": len(used), "pass_rate": _mean([r["grading"]["summary"]["pass_rate"]
                                                                     for r in used])}
            entry["not_used"] = {"runs": len(graded) - len(used), "pass_rate": _mean(
                [r["grading"]["summary"]["pass_rate"] for r in graded if not r.get("used")])}
        summary[condition] = entry
        for r in mine:
            listed.append({
                "eval_id": r.get("case"), "configuration": condition, "run_number": r.get("run"),
                "result": None if r.get("error") else {
                    **{k: r["grading"]["summary"][k] for k in ("pass_rate", "passed", "failed", "total")},
                    "time_seconds": r["timing"]["duration_ms"] / 1000, "tokens": r["timing"]["total_tokens"],
                } if isinstance(r.get("grading"), Mapping) else None,
                "used": r.get("used"), "error": r.get("error"),
            })
    delta = {}
    for key in ("pass_rate", "time_seconds", "tokens"):
        a, b = means[WITH_SKILL][key], means[WITHOUT_SKILL][key]
        delta[key] = None if a is None or b is None else round(a - b, 4)
    summary["delta"] = delta
    return {"skill_name": skill.name, "run_summary": summary, "runs": listed}


#: What a grader reads of what a change card says.
_CARD_KEYS = ("tool", "kind", "summary", "lines", "nodeId", "nodeType")


def change_cards(content: Iterable[Mapping]) -> list[dict]:
    """What a grader reads of a run's change cards, the ``change`` parts of
    its reply's *content*: what each says, and ``undo``, whether it offers its
    Undo, as the chat's card does while its change has an id and is not
    undone (``AgentChangeCard``)."""
    return [
        {**{key: part[key] for key in _CARD_KEYS if key in part},
         "undo": bool(part.get("changeId")) and part.get("status") != "undone"}
        for part in content or () if isinstance(part, Mapping) and part.get("type") == "change"
    ]


#: What a grader leaves out of a report card: its type, and whom it was asked by.
_REPORT_LEFT_OUT = ("type", "askedBy")


def report_cards(content: Iterable[Mapping]) -> list[dict]:
    """What a grader reads of a run's report cards, the ``report`` parts of
    its reply's *content*: all the chat's card shows (``AgentReportCard``),
    the verdict, the findings with their evidence, the checks with the rows
    that fail and the values tried, but whom it was asked by. The model
    wrote the verdict and the findings in its reply's block; Curio added the
    checks and the tries the run made."""
    return [
        {key: value for key, value in part.items() if key not in _REPORT_LEFT_OUT}
        for part in content or () if isinstance(part, Mapping) and part.get("type") == "report"
    ]


def grading_summary(results: list[Mapping]) -> dict:
    """The ``summary`` of a ``grading.json``, from its assertion results."""
    passed = sum(1 for r in results if r.get("passed") is True)
    total = len(results)
    return {"passed": passed, "failed": total - passed, "total": total,
            "pass_rate": round(passed / total, 4) if total else 0.0}


def projection(results: Iterable[Mapping], planned: Iterable[Task], jobs: int) -> dict:
    """How long *planned* would take on *jobs* workers, at the mean time each
    kind of run took in *results*, and the runs it holds of each kind."""
    took: dict[str, list[float]] = {TRIGGER: [], TASK: []}
    for result in results:
        if result.get("seconds") is not None:
            took.setdefault(result.get("kind"), []).append(float(result["seconds"]))
    counts = {TRIGGER: 0, TASK: 0}
    for task in planned:
        counts[task.kind] = counts.get(task.kind, 0) + 1
    means = {kind: _mean(values) for kind, values in took.items()}
    known = [means[kind] for kind in counts if counts[kind] and means.get(kind) is not None]
    fallback = statistics.fmean(known) if known else None
    total = 0.0
    for kind, count in counts.items():
        mean = means.get(kind) if means.get(kind) is not None else fallback
        total += count * (mean or 0.0)
    return {"runs": counts, "mean_seconds": means, "jobs": jobs,
            "hours": round(total / max(1, jobs) / 3600, 2) if fallback is not None else None}


# --- The endpoint, and what is never written ----------------------------------------


@dataclass(frozen=True)
class Endpoint:
    """The OpenAI-compatible endpoint a run's model calls go to, from the
    environment. Its ``repr`` names the model alone."""

    base_url: str = field(repr=False)
    api_key: str = field(repr=False)
    model: str

    @classmethod
    def from_env(cls, env: Mapping | None = None) -> "Endpoint":
        """The endpoint the three variables name. Raises ``LookupError``
        naming those that are not set (never their values)."""
        env = os.environ if env is None else env
        names = (ENV_BASE_URL, ENV_API_KEY, ENV_MODEL)
        missing = [name for name in names if not str(env.get(name) or "").strip()]
        if missing:
            raise LookupError("set " + ", ".join(missing))
        return cls(base_url=env[ENV_BASE_URL].strip(), api_key=env[ENV_API_KEY].strip(),
                   model=env[ENV_MODEL].strip())

    def secrets(self) -> dict[str, str]:
        """What scrubbing takes out of every output, by the name it is
        replaced with: the key, the base URL, its host and port, its host."""
        parts = urlsplit(self.base_url)
        found = {"eval-api-key": self.api_key, "eval-base-url": self.base_url}
        if self.base_url.rstrip("/") != self.base_url:
            found["eval-base-url-bare"] = self.base_url.rstrip("/")
        if parts.netloc:
            found["eval-endpoint"] = parts.netloc
        if parts.hostname and parts.hostname not in _LOOPBACK:
            found["eval-host"] = parts.hostname
        return found

    def needles(self) -> list[bytes]:
        """What :func:`leaks` looks for in each output: every value
        :meth:`secrets` names, however short."""
        return sorted({value.encode("utf-8") for value in self.secrets().values() if value}, key=len, reverse=True)


#: What stands in place of a host an error names.
_HOST = REDACTED_TEMPLATE.format(name="host")
#: The last label that makes a bare name a host's: one of these, which servers'
#: names end with, or a country's two letters, but for those that end a file's.
_HOST_ENDS = "|".join((
    "com", "org", "net", "edu", "gov", "mil", "io", "ai", "dev", "app", "cloud", "run", "space", "site", "online",
    "tech", "xyz", "network", "local", "localdomain", "localhost", "internal", "intranet", "lan", "home", "corp",
    "svc", "cluster", "test", "example", "invalid",
))
_FILE_ENDS = "|".join(("py", "md", "js", "ts", "sh", "so", "db", "gz", "id"))
#: The ways an error names a host. A dotted name of Curio's own, such as a
#: module, a tool, an agent or a file, is in none of them.
_HOST_FORMS = tuple(re.compile(form, re.IGNORECASE) for form in (
    # In a URL, with its user and its port.
    r"(?<=://)[^\s/?#'\"<>\\]+",
    # In quotes, after a word that says it is one.
    r"(?<=\bhost=['\"])[^'\"]+|(?<=\bhost['\"]: ['\"])[^'\"]+|(?<=\bhostname ['\"])[^'\"]+|(?<=\bresolve ['\"])[^'\"]+",
    # As an IP address, of either kind.
    r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\.?\w)",
    r"(?<![\w:.])(?=[0-9a-f:.]*::|(?:[0-9a-f]+:){7})[0-9a-f:.]*:[0-9a-f:.]*[0-9a-f](?!\w)",
    # Before its port, a container's one word among them.
    r"(?<![\w.-])(?=[\w.-]*[a-z])\w[\w.-]*(?<!\.py)(?<!\.c)(?=:\d{2,5}(?![\w:]|\.\d))",
    # Alone, as several labels, those a certificate's wildcard stands before among them.
    rf"(?<![\w.-])(?:\*?\.)?(?!utk_curio\.)(?:[\w-]+\.)+"
    rf"(?:{_HOST_ENDS}|(?!(?:{_FILE_ENDS})\b)[a-z]{{2}})(?![\w@-]|\.\w)",
))


def without_hosts(text: str) -> str:
    """*text*, an error's words or a line of a log, with every host it names
    taken out and its other words kept. A gateway's error names the model's
    own server behind it, which no value of :meth:`Endpoint.secrets` is."""
    for form in _HOST_FORMS:
        text = form.sub(_HOST, text)
    return text


def leaks(folder: Path, endpoint: Endpoint) -> list[str]:
    """The files under *folder* that hold the endpoint's key, base URL or
    host, by their paths there: none, after a run whose writes were all
    scrubbed."""
    needles = endpoint.needles()
    found = []
    for path in sorted(Path(folder).rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        data = path.read_bytes()
        if any(needle in data for needle in needles):
            found.append(path.relative_to(folder).as_posix())
    return found

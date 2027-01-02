"""A dataflow run on the server: Run All, a node's play button, or an
automatic run after a widget change (#845), with no browser needed.

:func:`plan_run` decides what runs, as Run All and ``playNodesUpTo`` decide it
on the canvas: every node, or one or several nodes and the ancestors whose
outputs the canvas could not reuse, in the levels
``run_plan.topological_levels`` gives.
:func:`run_events` walks the plan level by level, as ``useRunAll`` does:

- every node of a level starts at once; the sandbox's own pool sets how many
  really run together;
- a node fed by one that failed or was skipped is skipped, with a reason that
  names that node, and the other branches go on;
- a node fed by one only the browser can make waits for a tab;
- while a node runs, what it reads that downloads on first use says how far
  it has come, as ``step_progress`` events of its step
  (``left_out_files.reporting``), with no message once those downloads are
  over and the node runs;
- each executed node gets its code and input the way Play shapes them:
  references resolved (``WorkflowSpec.node_code``), every line indented by
  four spaces, one upstream's output as it is, several as an ``outputs``
  bundle in circle order, and a Data Pool's by its tabs (:func:`step_input`);
- an Autark node whose document only loads data gets its document with its
  references resolved and no input, as its run in the browser reads none; the
  caller's *execute* compiles it as the browser does, and a failed attempt is
  tried once more, as ``runDataInBackend`` tries it, but not one that was
  stopped (``run_place.STOPPED``);
- a sandbox that cannot be asked fails that node, as the browser shows it.

Executing a node is the caller's *execute* (``node_exec`` in a real run), and
the engine writes nothing: it yields ``(kind, payload)`` events and the caller
records them.

The headless runner in ``runner.py`` (Solve's validation and an agent's run
through a node) still walks its own way: one node after another, stopping at
the first failure, with seeded code sent straight to the sandbox. Both read
upstreams, input circles, references and roles from the same places.
"""
from __future__ import annotations

import contextlib
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from itertools import islice, product
from typing import Callable, Iterator, Optional

from utk_curio.backend.app.common import record_clock, sink_keys
from utk_curio.backend.app.execution.autk_spec_kind import is_autk_data_node, reads_input_tables
from utk_curio.backend.app.execution.code_references import (
    CodeReferenceError,
    is_picked,
    picked_by,
    picked_choices,
    with_picks_as_saved,
)
from utk_curio.backend.app.execution.run_plan import (
    EACH,
    ancestors,
    goes_by_tabs,
    is_data_pool,
    missing_type_message,
    node_role,
    topological_levels,
)
from utk_curio.backend.app.execution.workflow_spec import WorkflowSpec, input_by_tabs, parse_workflow_dict
from utk_curio.common import redaction
from utk_curio.sandbox import run_place

#: How much of a node's stdout and stderr an event carries: the end.
TAIL_CHARS = 4000

CYCLE_REASON = "It is part of a cycle, so a run cannot put it in order."
#: How often an Autark data node is tried before its failure stands, as
#: ``autkLayerMaterialize.ts::runDataInBackend`` tries it.
AUTK_DATA_ATTEMPTS = 2
#: What a node passes downstream: an artifact reference, or an ``outputs``
#: bundle's ``data``, with the tables with no rows a page names beside a Data
#: Pool's tabs (``workflow_spec.with_every_tab``).
_INPUT_KEYS = ("path", "filename", "dataset", "dataType", "data", "noRows")


class PlanError(ValueError):
    """The run cannot be planned, e.g. its target is not in the dataflow."""


@dataclass
class Step:
    node_id: str
    label: str
    node_type: str
    engine: str
    level: int
    role: str
    node: dict = field(repr=False)
    content: str = field(default="", repr=False)
    #: An Autark node whose document only loads data (``autk_spec_kind``): run
    #: as the JavaScript its document compiles to, on no input, unless
    #: :attr:`autk_input`.
    autk_data: bool = False
    #: Such a node whose data section reads tables of its input
    #: (``autk_spec_kind.reads_input_tables``): its compiled document finds
    #: them in the input, which it runs on, as the node's run in the browser does.
    autk_input: bool = False
    #: How a node goes by the tables, the layers or the tabs of its input
    #: (``run_plan.goes_by_tabs``), one that shows them as it hands it on by
    #: each; None for a node that reads its input whole.
    by_tabs: Optional[str] = None


def reads_no_input(step: "Step") -> bool:
    """Whether *step* runs on no input: an Autark data node whose data section
    reads no table of its input."""
    return step.autk_data and not step.autk_input


@dataclass
class Plan:
    spec: WorkflowSpec
    steps: dict
    levels: list
    unplanned: dict
    reuse: dict
    target_node_id: Optional[str] = None
    target_node_ids: list = field(default_factory=list)
    #: The nodes that hand on their input, and the Data Pools among them, those
    #: whose outputs the run reuses too.
    forwards: frozenset = frozenset()
    pools: frozenset = frozenset()


def node_label(node: dict, labels: Optional[dict] = None) -> str:
    """What a run calls a node: the name its canvas header shows
    (``node_names.saved_node_label``, with *labels* the project's template
    labels), which also titles the output the run saves (#775)."""
    from utk_curio.backend.app.execution.node_names import saved_node_label

    return saved_node_label(node, labels) or str(node.get("id") or "")


def play_indent(code: str) -> str:
    """Indent every line by four spaces and end each with a newline, exactly as
    ``PythonInterpreter.ts`` does before posting a node's code."""
    return "".join("    " + line + "\n" for line in code.split("\n"))


def passed_on(output: dict) -> dict:
    """What a node hands the nodes below it of its *output*: its reference."""
    return {k: v for k, v in output.items() if k in _INPUT_KEYS}


#: The function that stands in the call of a document whose package is not here (:func:`sent_code`).
NOBODYS_FUNCTION = "a_package:its_function"


def sent_code(plan: "Plan", step: "Step", picked: Optional[dict] = None, node=None) -> str:
    """*step*'s code as a run sends it: its widgets, its wired circles and its
    selection tags written in, as the canvas and the headless runner resolve
    them, a dataset widget an input picks as the dataset the value *picked*
    holds for that circle picks (``workflow_spec.picked_inputs``), and a menu's
    pick as it is saved, once it is in the list *picked* holds. *node* stands
    in for the plan's own. Python is
    indented as ``PythonInterpreter.ts`` posts it;
    JavaScript goes as written, as ``JavaScriptInterpreter.ts`` posts it (an
    indented ``import`` is no longer a module's own), and so does an Autark
    document, one only a browser runs among them, whose references resolve as
    a spec's do. A document that a function of its package takes goes as the
    call of it, in Python (``document_call.as_call``), and so does one of a
    node no installed package provides, whose function nobody here knows: no
    run sends that code, and it tells the node's stored result. Raises
    ``CodeReferenceError`` for a reference that names nothing."""
    document = step.autk_data or step.role == "browser"
    language = "json" if document else "javascript" if step.engine == "javascript" else "python"
    node = node or next(n for n in plan.spec.nodes if n.id == step.node_id)
    try:
        code = plan.spec.node_code(node, language, step.content, picked=picked)
    except CodeReferenceError:
        if step.role != "missing":
            raise
        code = plan.spec.node_code(replace(node, runs=NOBODYS_FUNCTION), language, step.content, picked=picked)
    return play_indent(code) if language == "python" else code


def document_inputs(plan: "Plan", step: "Step", input_ref) -> dict:
    """What an Autark document's layer chips go by, as on its page: the data
    type of what each circle of *step* holds, ``{circle: {"dataType"}}``. One
    of a circle that holds one table names that table, ``input_0``. Empty for
    a step that holds no document."""
    if not (step.autk_data or step.role == "browser"):
        return {}
    slots, held = plan.spec.input_slots(step.node_id), input_ref if isinstance(input_ref, dict) else {}
    each = [held] if len(slots) == 1 else held.get("data") or []
    return {slot: {"dataType": ref.get("dataType")} for slot, ref in zip(slots, each) if isinstance(ref, dict)}


def picked_values(plan: "Plan", step: "Step", input_ref, read) -> dict:
    """What *step*'s run reads of the circles a dataset widget of its node is
    picked by or a menu lists, before it writes the node's code: each one's
    data type, and
    the value ``read(step, input_ref, circle)`` gives (``workflow_spec.picked_inputs``),
    the caller's read as the step's own run would read that input. Several
    inputs on the node's one circle, as a Data Pool gathers them, pick a dataset
    by the first, and a menu takes none of them. Beside them, what a document's
    layer chips go by (:func:`document_inputs`). Empty
    for a node with no such widget. Raises ``CodeReferenceError`` when a read
    fails."""
    from utk_curio.backend.app.execution.workflow_spec import picked_inputs

    node = next(n for n in plan.spec.nodes if n.id == step.node_id)
    types = document_inputs(plan, step, input_ref)
    if step.autk_data or not node.widgets:
        return types
    refs = plan.spec.input_refs(step.node_id, input_ref)
    gathered = input_ref.get("data") if refs and input_ref.get("dataType") == "outputs" else None
    if len(refs) == 1 and isinstance(gathered, list) and len(gathered) > 1:
        refs = {slot: {**ref, "several": True} for slot, ref in refs.items() if isinstance(ref, dict)}
    reader = None if read is None else (lambda slot, _ref: read(step, input_ref, slot))
    return {**types, **picked_inputs(node.widgets, refs, reader)}


#: The most choices told apart of a node whose data its inputs pick, a widget's
#: with another's (:func:`codes_to_pick`).
MAX_PICKS = 64


def codes_to_pick(plan: "Plan", step: "Step") -> list[str]:
    """*step*'s code (:func:`sent_code`) with each dataset its inputs can pick
    for its widgets written in, in the order the widgets give them: what a run
    of it sends is one of these, for whoever tells a result by its code and
    reads no input. At most :data:`MAX_PICKS`, and none for a node whose
    inputs pick nothing. A menu beside them is written with its pick as it is
    saved."""
    node = next(n for n in plan.spec.nodes if n.id == step.node_id)
    node = replace(node, widgets=with_picks_as_saved(node.widgets))
    widgets = [w for w in node.widgets if w.get("type") == "dataset" and is_picked(w)]
    addresses = [picked_by(widget) for widget in widgets]
    if step.autk_data or not widgets or None in addresses:
        return []
    codes = []
    for values in islice(product(*map(picked_choices, widgets)), MAX_PICKS):
        picked: dict = {}
        for (slot, key), value in zip(addresses, values):
            on_it = {"dataType": "str", "value": value} if key is None else {"dataType": "dict", "value": {}}
            held = picked.setdefault(slot, on_it)["value"]
            if key is not None and isinstance(held, dict):
                held[key] = value
        # Two widgets one circle picks take no pair of choices it cannot hold.
        with contextlib.suppress(CodeReferenceError):
            codes.append(sent_code(plan, step, picked, node))
    return codes


def _is_ref(value) -> bool:
    return isinstance(value, dict) and bool(value.get("path") or value.get("data"))


def plan_run(
    spec_dict: dict,
    *,
    target_node_id: Optional[str] = None,
    target_node_ids: Optional[list] = None,
    reuse: Optional[dict] = None,
    templates: Optional[dict] = None,
    labels: Optional[dict] = None,
    packages=None,
) -> Plan:
    """What a run of *spec_dict* executes.

    Without a target, every node. With *target_node_id*, or several nodes in
    *target_node_ids*, those nodes and their ancestors, less the ancestors in
    *reuse* (``{nodeId: output}``): the outputs a canvas still holds for nodes
    it judged need no new run. A target is always a step. *labels*
    (``node_names.template_labels``) name each step as its node's header does.
    *packages* (a ``TemplateGrammars``, the account's when the run has one)
    reads what each node's template declares (``run_plan.node_role``).
    """
    spec = parse_workflow_dict(spec_dict, templates=templates, labels=labels)
    saved = {
        n["id"]: n for n in ((spec_dict or {}).get("dataflow") or {}).get("nodes") or []
        if isinstance(n, dict) and n.get("id")
    }
    all_ids = [n.id for n in spec.nodes]
    targets = [target_node_id] if target_node_id else list(target_node_ids or [])
    kept_reuse: dict = {}
    if targets:
        for node_id in targets:
            if node_id not in saved:
                raise PlanError(f"node {node_id!r} is not in the dataflow")
        wanted = set().union(*(ancestors(node_id, spec.edges) for node_id in targets))
        kept_reuse = {
            node_id: passed_on(ref)
            for node_id, ref in (reuse or {}).items()
            if node_id in wanted and node_id not in targets and _is_ref(ref)
        }
        run_ids = [n for n in all_ids if n in wanted and n not in kept_reuse]
    else:
        run_ids = list(all_ids)
    run_set = set(run_ids)
    edges = [e for e in spec.edges if e.get("source") in run_set and e.get("target") in run_set]
    levels = topological_levels(run_ids, edges)
    levelled = {node_id for level in levels for node_id in level}
    unplanned = {n: CYCLE_REASON for n in run_ids if n not in levelled}

    by_id = {n.id: n for n in spec.nodes}
    steps: dict = {}
    placed = [(index, node_id) for index, level in enumerate(levels) for node_id in level]
    placed += [(len(levels), node_id) for node_id in unplanned]
    if packages is None:
        from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

        packages = TemplateGrammars.for_account()
    roles = {
        node_id: node_role(saved.get(node_id, {}), templates, packages)
        for node_id in [*(node_id for _level, node_id in placed), *kept_reuse]
    }
    forwards = frozenset(node_id for node_id, role in roles.items() if role == "forward")
    for level, node_id in placed:
        parsed = by_id[node_id]
        node, role = saved.get(node_id, {}), roles[node_id]
        autk_data = role == "run" and is_autk_data_node(node, packages)
        steps[node_id] = Step(
            node_id=node_id,
            label=node_label(node, labels),
            node_type=parsed.raw_type,
            # The compiled document is JavaScript, whatever the template says.
            engine="javascript" if autk_data else parsed.engine,
            level=level,
            role=role,
            node=node,
            content=parsed.content or "",
            autk_data=autk_data,
            autk_input=autk_data and reads_input_tables(node),
            by_tabs=EACH if role == "forward" else goes_by_tabs(node, packages),
        )
    return Plan(
        spec=spec, steps=steps, levels=levels, unplanned=unplanned,
        reuse=kept_reuse, target_node_id=target_node_id or None,
        target_node_ids=[] if target_node_id else targets,
        forwards=forwards,
        pools=frozenset(node_id for node_id in forwards if is_data_pool(saved.get(node_id, {}), packages)),
    )


def node_input(spec: WorkflowSpec, node_id: str, outputs: dict):
    """What *node_id* reads: nothing, one upstream's output, or an ``outputs``
    bundle in circle order. ``None`` until every wired circle has a value, as
    on the canvas, where a node never runs on part of its inputs."""
    upstreams = spec.upstream_nodes(node_id)
    if not upstreams:
        return None
    values = [outputs.get(upstream) for upstream in upstreams]
    if any(value is None for value in values):
        return None
    if len(values) == 1:
        return values[0]
    return {"dataType": "outputs", "data": values}


def step_input(plan: Plan, node_id: str, outputs: dict):
    """What a run of *plan* gives the step *node_id* to read: nothing when it
    reads none (:func:`reads_no_input`), else :func:`node_input`, or
    :func:`tabs_input` for a node the sandbox runs: one that hands its input on
    hands it on whole, and a browser runs on its page's own tabs."""
    step = plan.steps[node_id]
    if reads_no_input(step):
        return None
    return tabs_input(plan, node_id, outputs) if step.role == "run" else node_input(plan.spec, node_id, outputs)


def tabs_input(plan: Plan, node_id: str, outputs: dict):
    """What reaches *node_id*, by the tabs of a Data Pool above it when it goes
    by them (:attr:`Step.by_tabs`), as its page shows it."""
    how = plan.steps[node_id].by_tabs
    if how is None:
        return node_input(plan.spec, node_id, outputs)
    return input_by_tabs(plan.spec, node_id, outputs, forwards=plan.forwards, pools=plan.pools, how=how)


def _tail(text, keys=None) -> str:
    """The end of what a node printed that its step keeps: its last
    :data:`TAIL_CHARS` characters, holding none of *keys*, the keys its run
    was handed, in a form the redactor reads (``redaction.redact_tail``)."""
    if isinstance(text, list):
        text = "\n".join(str(line) for line in text)
    return redaction.redact_tail(str(text or ""), keys, TAIL_CHARS)


@dataclass
class _Outcome:
    status: str
    output: dict
    stdout: str = ""
    stderr: str = ""
    reply: dict = field(default_factory=dict)
    started_at: float = 0.0
    finished_at: float = 0.0


def _now() -> float:
    """When a step starts or ends, in seconds as ``time.time()`` gives them,
    on the record clock (``common/record_clock.py``): the system clock, but in
    an e2e test that fixes the times its captures show, as a node's
    provenance shows its runs'."""
    return record_clock.utc_now().timestamp()


def _execute_step(plan: Plan, step: Step, input_ref, execute, report=None, read=None, keys=None) -> _Outcome:
    """Run *step* on this thread, a thread of the level's pool; each download
    on first use its run makes reports its progress to *report*. *read* reads
    a value on one of its circles for a dataset widget it picks
    (:func:`picked_values`). *keys(step, code)* gives the keys the step's run
    is handed, which the end of what it printed is kept without
    (:func:`_tail`)."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    started = _now()
    try:
        sent = sent_code(plan, step, picked_values(plan, step, input_ref, read))
    except CodeReferenceError as exc:
        # The node's own failure, reported without asking the sandbox.
        return _Outcome("error", {}, stderr=str(exc), started_at=started, finished_at=_now())
    attempts = AUTK_DATA_ATTEMPTS if step.autk_data else 1
    with left_out_files.reporting(report):
        for _attempt in range(attempts):
            outcome = _attempt_step(step, sent, input_ref, execute, started, keys=keys)
            if outcome.status == "ok" or outcome.reply.get(run_place.STOPPED):
                break
    return outcome


def _progress_payload(step: Step, progress) -> dict:
    """A ``step_progress`` event of *step*: what its node does as it runs,
    the *progress* of a download (``left_out_files.Progress``), or no message
    once its downloads are over (None)."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    return {"nodeId": step.node_id, **left_out_files.progress_fields(progress)}


def _handed_back(work: Callable, step: Step, arrivals: "queue.Queue") -> None:
    """Run *work* and hand what it made to the run's thread, its outcome or
    what it raised, which that thread raises as a future's result would.
    Something is always handed back, so the run's thread never waits for a
    step that ended."""
    try:
        handed = ("finished", step, work())
    except Exception as exc:  # noqa: BLE001 - raised again on the run's thread
        handed = ("raised", step, exc)
    except BaseException:
        arrivals.put(("raised", step, RuntimeError(f"the step of node {step.node_id!r} ended with no outcome")))
        raise
    arrivals.put(handed)


def _attempt_step(step: Step, sent: str, input_ref, execute, started: float, keys=None) -> _Outcome:
    """One attempt of *step*'s run. *keys(step, code)* gives the keys it is
    handed, which the end of what it printed is kept without (:func:`_tail`):
    keys that cannot be read fail this node only, as a sandbox that cannot be
    asked does. What the step keeps of why it could not be asked is the end
    of that message, kept by the one rule for a kept text
    (``redaction.kept_cut``), holding none of the keys it was handed."""
    handed = None
    try:
        handed = keys(step, sent) if keys is not None else None
        reply = execute(step, sent, input_ref) or {}
    except Exception as exc:  # a sandbox that cannot be asked fails this node only
        payload = getattr(exc, "payload", None)
        message = (payload or {}).get("message") if isinstance(payload, dict) else None
        said = redaction.kept_cut(message or f"{type(exc).__name__}: {exc}", handed, TAIL_CHARS, end=True)
        return _Outcome("error", {}, stderr=said, started_at=started, finished_at=_now())
    output = reply.get("output") if isinstance(reply.get("output"), dict) else {}
    ok = bool(output.get("path"))
    return _Outcome(
        "ok" if ok else "error", output,
        stdout=_tail(reply.get("stdout"), handed), stderr=_tail(reply.get("stderr"), handed),
        reply=reply, started_at=started, finished_at=_now(),
    )


def _blocked(plan: Plan, node_id: str, status: dict) -> Optional[tuple[str, str]]:
    """Why *node_id* does not run: ``("skipped", reason)`` when a node feeding
    it failed or was skipped, ``("waiting", reason)`` when one only the
    browser makes, else ``None``."""
    waiting_on = None
    for upstream in plan.spec.upstream_nodes(node_id):
        if upstream in plan.reuse:
            continue
        state = status.get(upstream)
        name = plan.steps[upstream].label if upstream in plan.steps else upstream
        if state in ("error", "skipped", "cancelled", "interrupted"):
            return "skipped", (
                f'No data yet: The node feeding this one, "{name}", failed. '
                "Open it to see the error."
            )
        if state in ("browser", "waiting") and waiting_on is None:
            waiting_on = name
    if waiting_on is not None:
        return "waiting", (
            f'Waits for the canvas: "{waiting_on}" makes its data in the browser, '
            "so this node runs when the dataflow is open."
        )
    return None


def _reply_kept_of(plan: Plan, step: Step, input_ref, stored, read) -> Optional[dict]:
    """What *stored* has of *step*, a node no installed package provides: the
    reply of the result a run kept of it, or None."""
    if stored is None:
        return None
    try:
        return stored(step, sent_code(plan, step, picked_values(plan, step, input_ref, read)), input_ref)
    except Exception:  # noqa: BLE001 - its code names nothing, or no lookup: it fails as a node nothing runs
        return None


def _finished(step: Step, status: str, **fields) -> tuple[str, dict]:
    payload = {"nodeId": step.node_id, "status": status}
    payload.update({k: v for k, v in fields.items() if v is not None})
    return "step_finished", payload


def run_events(
    plan: Plan,
    execute: Callable,
    *,
    cancelled: Optional[threading.Event] = None,
    wrap: Callable = lambda fn: fn,
    read: Optional[Callable] = None,
    keys: Optional[Callable] = None,
    stored: Optional[Callable] = None,
) -> Iterator[tuple[str, dict]]:
    """Walk *plan* and yield its events.

    *execute(step, code, input_ref)* runs one node and returns its reply
    (``stdout``, ``stderr``, ``output``, ...); *wrap* wraps the work handed to
    the level's threads (an app context in a real run). *read(step,
    input_ref, circle)* gives the value on one of a step's circles, read as
    its run would read that input, for a dataset widget it picks
    (:func:`picked_values`); without it such a widget picks nothing and its
    node fails, saying its input has no value yet. *keys(step, code)* gives
    the keys *execute* hands the step's run, which the end of what it printed
    is kept without (:func:`_tail`); without it, a step's run is handed none.
    *stored(step, code, input_ref)* gives the reply of the result a run kept
    of a node no installed package provides, or None, which fails it.
    Once *cancelled* is set, nothing new starts, not even a step already
    announced (``step_started``), and a node that finishes afterwards is
    cancelled and its output dropped. A node that runs then goes on to its
    end, unless *cancelled* is the stop its run was sent with
    (``run_stop.RunStop``), which ends it.
    """
    cancelled = cancelled or threading.Event()
    outputs: dict = {node_id: dict(ref) for node_id, ref in plan.reuse.items()}
    status: dict = {}
    counts = {"ok": 0, "failed": 0, "skipped": 0, "waiting": 0}

    def settle(step: Step, state: str, **fields):
        status[step.node_id] = state
        if state == "ok":
            counts["ok"] += 1
        elif state == "error":
            counts["failed"] += 1
        elif state == "skipped":
            counts["skipped"] += 1
        elif state == "waiting":
            counts["waiting"] += 1
        return _finished(step, state, **fields)

    yield "run_started", {"nodeIds": list(plan.steps)}
    for node_id, reason in plan.unplanned.items():
        yield settle(plan.steps[node_id], "skipped", skipReason=reason)

    for level in plan.levels:
        ready = []
        for node_id in level:
            step = plan.steps[node_id]
            if cancelled.is_set():
                yield settle(step, "cancelled")
                continue
            blocked = _blocked(plan, node_id, status)
            if blocked is not None:
                yield settle(step, blocked[0], skipReason=blocked[1])
                continue
            input_ref = step_input(plan, node_id, outputs)
            if step.role == "forward":
                if input_ref is not None:
                    outputs[node_id] = input_ref
                yield settle(step, "forwarded")
            elif step.role == "browser":
                yield settle(step, "browser")
            elif step.role == "missing":
                # No installed package provides its type, so nothing can run
                # it: it answers with the result a run kept of it, as a copy of
                # a dataflow brings the results its original's packages made, or
                # it fails, naming the type, and what it feeds is skipped.
                reply = wrap(lambda s=step, i=input_ref: _reply_kept_of(plan, s, i, stored, read))()
                if reply is None:
                    yield settle(step, "error", stderrTail=missing_type_message(step.node_type))
                else:
                    outputs[node_id] = passed_on(reply["output"])
                    yield settle(step, "ok", output=reply["output"], reply=reply)
            else:
                ready.append((step, input_ref))
        if not ready:
            continue
        with ThreadPoolExecutor(max_workers=len(ready)) as pool:
            # What the level's steps hand back, in the order they do: the
            # progress of their downloads as they go, then their outcomes.
            arrivals: queue.Queue = queue.Queue()
            running = 0
            for step, input_ref in ready:
                if cancelled.is_set():
                    yield settle(step, "cancelled")
                    continue
                yield "step_started", {"nodeId": step.node_id, "startedAt": _now()}
                if cancelled.is_set():
                    # A Stop that came as the step was told it starts: it
                    # never runs.
                    yield settle(step, "cancelled")
                    continue
                work = wrap(lambda s=step, i=input_ref: _execute_step(
                    plan, s, i, execute, report=lambda progress, s=s: arrivals.put(("progress", s, progress)),
                    read=read, keys=keys,
                ))
                # In the run's scope of keys (``sink_keys``): a text a step
                # sends without naming its dataflow, a log line, holds none.
                pool.submit(sink_keys.carrying(_handed_back), work, step, arrivals)
                running += 1
            while running:
                kind, step, handed = arrivals.get()
                if kind == "progress":
                    if not cancelled.is_set():
                        yield "step_progress", _progress_payload(step, handed)
                    continue
                running -= 1
                if kind == "raised":
                    raise handed
                outcome = handed
                timing = {
                    "startedAt": outcome.started_at,
                    "finishedAt": outcome.finished_at,
                    "durationMs": int((outcome.finished_at - outcome.started_at) * 1000),
                }
                if cancelled.is_set():
                    yield settle(step, "cancelled", **timing)
                    continue
                if outcome.status == "ok":
                    outputs[step.node_id] = passed_on(outcome.output)
                # The reply Play would have had, its stdout and stderr cut to
                # the same tails: the event log is kept in memory.
                reply = (
                    {**outcome.reply, "stdout": outcome.stdout, "stderr": outcome.stderr}
                    if outcome.reply else None
                )
                yield settle(
                    step, outcome.status,
                    output=outcome.output or None,
                    stdoutTail=outcome.stdout,
                    stderrTail=outcome.stderr,
                    reply=reply,
                    **timing,
                )

    if cancelled.is_set():
        final = "cancelled"
    elif counts["failed"]:
        final = "failed"
    elif counts["waiting"]:
        final = "needs_canvas"
    else:
        final = "succeeded"
    yield "run_finished", {"status": final, **counts}

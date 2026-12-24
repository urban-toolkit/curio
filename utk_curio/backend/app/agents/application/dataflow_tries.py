"""``dataflow.try`` ("Try other values"): an agent runs the nodes it names on
the server with widget values it picks laid over the dataflow's own, and
reads what each made.

A try is a run of its own, never a run on the server (``runs/service.py``'s
``start_run``, which lists, journals, keeps and records its steps). Its steps
are built as a dashboard viewer's run builds them (``runs/viewer.py``'s
``_run_events``), with no node id and no dataset saved, so no step writes the
runtime journal, keeps or installs an output, and they run as the person who
asked: their account, sign-in and saved keys, and the datasets their runs
may read, in a session of its own (``common/kept_sessions.py``). The values
are laid over a copy of the dataflow as it is now (``dataflow_docs.read``,
``viewer._with_values``). The code nodes a try names always run; their
ancestors the values do not reach (``viewer._reached``) hand on the
outputs the asker's canvas shows them (:func:`_shown`), and the rest run,
but a node only above one that hands on what the canvas shows, which no
step of the try reads (:func:`_read_by_what_runs`). A named view the server
hands on, such as a chart, none of whose inputs a step of the try made,
hands on what the canvas shows, and is read as ``node.output.read`` reads
it; one handed what the try made of some inputs and what the canvas shows
of others is not read, and its entry says why.

At most the validation's node limit runs (``runner.validation_node_limit``),
each node within ``--validation-exec-timeout`` (``runner.exec_timeout_s``),
on a thread of its own that holds a place among its asker's agent jobs
until the try ends and is forgotten (:class:`TryRun`). The turn waits for
it, and the turn's Stop or its clock ends that wait at once: the steps not
yet started never start, nothing more of what the try made is read, and the
turn is told nothing was kept, while the sandbox ends the steps it runs,
with every process their code started (``execution/run_stop.py``). The
place is held until those steps have ended, which a Python step already
running in a sandbox started without isolation does by itself. A step only
a browser runs is named, not run.
The outputs of the named nodes are read and described as
``upstream_schema.summarize`` describes an input, holding none of the
asker's saved keys, and the checks the call gives a named node run on the
whole of its output, as ``node.check`` runs them (``node_checks``), or its
entry says why they did not; then the session and the folders the steps
derived in are forgotten: the dataflow, its saved outputs and its widgets
are as they were. Each try is kept on the turn for its report, numbered in
the order the turn ran them, with the checks its call gave (:data:`KEPT`).

The builders' check runs a code node's own step as such a try before it
judges the node's code (:func:`for_a_check`, ``builders_check.py``): once,
with no values, as the person who asked, on what its inputs show on that
person's canvas, so no node above it runs, kept on no turn, the node's
output read with each column's empty values counted as ``node.check``
counts them. What only the asker may see of it, its output's first rows and
what a failed step printed, comes to the check whole only when everyone in
the dataflow may see the asker's own results (:func:`_rows_for_everyone`);
else the rows are left out, and of what the step printed the check holds
only the line that names its error, which can quote a value the step read
(:func:`_for_everyone`). A chart's or a map's spec is not run: the check is
told what its inputs hand it.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Callable, Optional

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import node_checks
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import upstream_schema
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.common import job_registry
from utk_curio.backend.app.projects import visitor_copies

log = logging.getLogger(__name__)

TOOL = "dataflow.try"
#: What the call takes; one node may be named alone (``nodeId``) too.
PARAMS = ("nodeIds", "values", "checks")
_ONE_NODE = "nodeId"
#: Where a turn keeps its tries, for its report.
KEPT = "dataflowTries"
#: The most bytes of a named node's first rows a try reads, as an agent's
#: read of an output reads them.
MAX_BYTES = 512_000
#: What each engine status of a step reads as in the answer.
_STATUS = {
    "ok": "ran", "forwarded": "ran", "error": "failed", "skipped": "skipped", "waiting": "skipped",
    "browser": "not run", "cancelled": "stopped", "interrupted": "stopped",
}


def _refused(text: str) -> tuple[str, str]:
    return "refused", agents_tool_rounds.ParamRefusal(text)


def _not_run(text: str) -> tuple[str, str]:
    return "error", agents_tool_rounds.NotRun(text)


def _call(params: dict, target: Optional[dict]) -> tuple[Optional[list], Optional[dict], dict, Optional[str]]:
    """The nodes a call names to run, the values it lays over theirs or
    their ancestors' (``{nodeId: {widget: value}}``, none for a try of the
    values as they are) and the checks it runs on what named nodes make
    (``{nodeId: [check, ...]}``, as ``node.check`` takes them), or what the
    model must give instead."""
    unknown = sorted(str(key) for key in set(params) - set(PARAMS) - {_ONE_NODE})
    if unknown:
        return None, None, {}, agent_text.message(
            "dataflow-try.unknown-params", unknown=", ".join(unknown), keys=", ".join(PARAMS),
        )
    named = params.get("nodeIds")
    if named is None and isinstance(params.get(_ONE_NODE), str) and params[_ONE_NODE]:
        named = [params[_ONE_NODE]]
    if named is None:
        attached = tools._resolve_node_id(target, {})
        named = [attached] if attached else []
    if not isinstance(named, list) or not all(isinstance(node_id, str) and node_id for node_id in named):
        return None, None, {}, agent_text.message("dataflow-try.node-ids-not-list")
    if not named:
        return None, None, {}, agent_text.message("dataflow-try.nothing-named")
    values = params.get("values") if params.get("values") is not None else {}
    if not isinstance(values, dict) or not all(
            isinstance(node_id, str) and isinstance(chosen, dict) for node_id, chosen in values.items()):
        return None, None, {}, agent_text.message("dataflow-try.values-not-map")
    checks = params.get("checks") if params.get("checks") is not None else {}
    if not isinstance(checks, dict):
        return None, None, {}, agent_text.message("dataflow-try.checks-not-map")
    for node_id, listed in checks.items():
        problems = node_checks.check_problems(listed)
        if problems:
            return None, None, {}, agent_text.message("dataflow-try.checks-refused", node_id=node_id,
                                                      problems="; ".join(problems))
    stray = [node_id for node_id in checks if node_id not in named]
    if stray:
        return None, None, {}, agent_text.message("dataflow-try.checks-not-named", nodes=", ".join(stray))
    return list(dict.fromkeys(named)), values, checks, None


def _problems(spec: dict, named: list, values: dict) -> list:
    """What is wrong with the nodes *named* and the *values* on *spec*, one
    line each: a node the dataflow does not hold, a widget its node does not
    have or that only shows a value, a value its widget does not take."""
    from utk_curio.backend.app.execution.code_references import check_widget_value
    from utk_curio.backend.app.runs.viewer import READ_ONLY_WIDGET_KINDS

    nodes = {
        node["id"]: node for node in (spec.get("dataflow") or {}).get("nodes") or []
        if isinstance(node, dict) and node.get("id")
    }
    problems = [
        agent_text.message("tools.node-not-in-spec", node_id=repr(node_id))
        for node_id in list(named) + list(values) if node_id not in nodes
    ]
    for node_id, chosen in values.items():
        widgets = ((nodes.get(node_id) or {}).get("metadata") or {}).get("widgets")
        by_name = {
            widget["name"]: widget for widget in widgets if isinstance(widget, dict) and isinstance(widget.get("name"), str)
        } if isinstance(widgets, list) else {}
        for name, value in chosen.items():
            widget = by_name.get(name)
            if node_id in nodes and widget is None:
                problems.append(agent_text.message(
                    "dataflow-try.no-widget", node_id=node_id, name=name, widgets=", ".join(sorted(by_name)) or "none",
                ))
            elif widget is not None and widget.get("type") in READ_ONLY_WIDGET_KINDS:
                problems.append(agent_text.message("dataflow-try.read-only-widget", node_id=node_id, name=name))
            elif widget is not None:
                problem = check_widget_value(widget, value)
                if problem:
                    problems.append(f"{widget.get('label') or name} on {node_id}: {problem}")
    return list(dict.fromkeys(problems))


def _shown(asker, user_key: str, project_id: str, spec: dict) -> dict:
    """What each node of *spec*, the dataflow *project_id* that *user_key*
    stores, shows *asker* now, ``{nodeId: {"path", "dataType"}}``, as their
    canvas opens it (``runs/reopen.py``'s ``last_results``), less what
    something changed since, from the results ``output_reads.shown_to``
    names, the rule ``node.output.read`` reads by. Nothing runs and nothing
    is written."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs.reopen import last_results

    to = output_reads.shown_to(asker, user_key, project_id)
    terms = dict(to.terms)
    if terms.pop("kept", True):
        refs = last_results(to.owner, user_key, to.dataflow, spec, to.saved, **terms)
    else:
        refs = to.saved
    return {
        ref.node_id: {"path": ref.filename, "dataType": ref.data_type or ""}
        for ref in refs if getattr(ref, "filename", None)
    }


class _Trial:
    """One try's run (``run_engine.run_events``'s callbacks): the session its
    steps run in, the folders they derive in, the keys taken out of what it
    answers, the person they run as, by id, and whether it was stopped."""

    def __init__(self, asker_id, project_id: str, plan, keys: dict):
        from utk_curio.backend.app.execution.run_stop import RunStop
        from utk_curio.common.kept_sessions import new_session_id

        self.asker_id = asker_id
        self.project_id = project_id
        self.plan = plan
        self.session = new_session_id()
        # Set, no step starts and the sandbox ends the ones it runs.
        self.cancelled = RunStop()
        self._lock = threading.Lock()
        self.media: list = []
        # Every saved key of the asker's, then each key a step is handed: an
        # output reused from what the canvas shows may hold one no step of
        # the try was handed.
        self.keys: dict = dict(keys)

    def asker(self):
        """The person the try runs as, read again on the thread that asks."""
        from utk_curio.backend.app.users.models import User
        from utk_curio.backend.extensions import db

        return db.session.get(User, self.asker_id)

    def execute(self, step, code, input_ref):
        """Run *step* as the asker, in the try's session, with no node id and
        nothing saved, within the validation's time limit; what it derives
        goes in a folder of its own, forgotten with the try. A test rig's
        hold of the runs on the server holds it too (``runs/jobs.py``)."""
        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.backend.app.execution import node_exec, run_starter, runner
        from utk_curio.backend.app.runs import jobs as run_jobs
        from utk_curio.backend.app.runs.kept import step_call
        from utk_curio.common.kept_sessions import new_session_id

        run_jobs.hold_point()
        asker = self.asker()
        call = step_call(self.plan, step, code, input_ref)
        kept_media = media_dirs.kept_media_name(new_session_id())
        with self._lock:
            self.media.append(kept_media)
        node_run = node_exec.NodeRun(
            code=call.code, node_type=step.node_type,
            # No node id: the try writes nothing to the runtime journal, keeps
            # no output and installs nothing, as a dashboard viewer's step.
            node_id=None, input=call.input, dataflow_id=self.project_id, node_name=step.label,
            save_output_dataset=False, input_slots=call.slots, kept_media=kept_media,
            timeout_s=runner.exec_timeout_s(), stop=self.cancelled, started_by=run_starter.of(asker),
        )
        run_node = node_exec.execute_js_node if call.engine == "javascript" else node_exec.execute_python_node
        reply, _status = run_node(asker, self.session, node_run)
        return reply

    def read(self, step, input_ref, slot):
        """The value on one of *step*'s circles, for a dataset widget it
        picks, read as its run reads that input: in the try's session."""
        from utk_curio.backend.app.execution import node_exec, run_starter

        asker = self.asker()
        node_run = node_exec.NodeRun(
            code="", node_type=step.node_type, node_id=None, input=input_ref, dataflow_id=self.project_id,
            node_name=step.label, save_output_dataset=False,
            input_slots=tuple(self.plan.spec.input_slots(step.node_id)) or None, started_by=run_starter.of(asker),
        )
        return node_exec.input_value(asker, self.session, node_run, slot)

    def handed(self, step, code) -> dict:
        """The saved keys *step*'s run is handed, the asker's own, kept to
        take out of what the try answers."""
        from utk_curio.backend.app.execution import node_exec

        keys = node_exec.resolve_secrets(code, self.asker(), touch=False) or {}
        with self._lock:
            self.keys.update(keys)
        return keys

    def forget(self, user_key: str) -> None:
        """Forget what the try's steps made and derived: its session's
        outputs and its steps' folders, in *user_key*'s media folder."""
        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.backend.app.runs.kept import forget_sessions

        forget_sessions([self.session])
        with self._lock:
            media = list(self.media)
        if media:
            media_dirs.forget_kept(user_key, media)


def _driven(trial: _Trial, stopping) -> tuple[dict, dict, set]:
    """Drive *trial*'s plan, its steps on the engine's threads, each in an app
    context of this thread's app and for the visitor this thread serves; a
    Stop of the turn cancels the steps not yet started and ends those that
    run. Every step's last event, by node id; the outputs each node hands on,
    those its values do not reach among them; and the nodes whose outputs the
    try made."""
    from utk_curio.backend.app.execution.run_engine import node_input, passed_on, run_events

    def wrap(fn):
        return job_registry.in_app_context(visitor_copies.carrying(fn))

    plan = trial.plan
    settled: dict = {}
    outputs = {node_id: dict(ref) for node_id, ref in plan.reuse.items()}
    made: set = set()
    for kind, payload in run_events(plan, trial.execute, cancelled=trial.cancelled, wrap=wrap,
                                    read=trial.read, keys=trial.handed):
        if stopping():
            trial.cancelled.set()
        if kind != "step_finished":
            continue
        node_id, status = payload.get("nodeId"), payload.get("status")
        settled[node_id] = payload
        if status == "ok" and isinstance(payload.get("output"), dict):
            outputs[node_id] = passed_on(payload["output"])
            made.add(node_id)
        elif status == "forwarded":
            handed = node_input(plan.spec, node_id, outputs)
            if handed is not None:
                outputs[node_id] = handed
                if all(upstream in made for upstream in plan.spec.upstream_nodes(node_id)):
                    made.add(node_id)
    return settled, outputs, made


#: How often a turn that waits for its try looks at its Stop and its clock.
LOOK_S = 0.25


class TryRun:
    """A try (:class:`_Trial`) driven on a thread of its own, which holds a
    place among its asker's agent jobs (``agent_jobs.run_a_try``) until the
    try's steps end (:func:`_driven`), *answer* has read what they made and
    *forget* has forgotten it, whether or not a turn still waits for it: a
    turn whose Stop or clock ends its wait (:meth:`wait`) is answered at
    once, its try starts no step and reads nothing more, and the sandbox ends
    the steps it runs (``trial.cancelled``, a ``RunStop``). The person the
    place is counted for is *person*, the attachment *attachment_id*."""

    def __init__(self, trial: _Trial, person: str, attachment_id: str, answer: Callable, forget: Callable):
        self.trial = trial
        self.person = person
        self.attachment_id = attachment_id
        self._answer = answer
        self._forget = forget
        self._lock = threading.Lock()
        self.done = threading.Event()
        # Whether the turn stopped waiting for the try (wait).
        self.left = False
        # When the try started, and when its steps ended, by the wall clock.
        self.started_at: Optional[float] = None
        self.ended_at: Optional[float] = None
        self.result = None
        self.failure: Optional[BaseException] = None
        # Why the try did not start (agent_jobs.JobRefused), or None.
        self.refused = None

    def start(self, stopping: Callable[[], bool]) -> bool:
        """Take the try's place and start it on a thread of its own, or here
        when the turn is stopping already, so none of its steps runs
        (``run_engine.run_events``). False, with :attr:`refused`, when no
        place is free or a reset of the test rig holds the start."""
        try:
            place = agent_jobs.a_try_place(self.person, self.trial.project_id, self.attachment_id)
        except agent_jobs.JobRefused as refused:
            return self._refuse(refused)
        self.started_at = time.time()
        if stopping():
            try:
                self._body(stopping)
            finally:
                self._end(place)
            return True
        body = job_registry.in_app_context(visitor_copies.carrying(lambda: self._body(stopping)))

        def run() -> None:
            try:
                body()
            except Exception as exc:  # noqa: BLE001 - said to the turn that waits, or logged
                self.failure = self.failure or exc
            finally:
                self._end(place)

        try:
            agent_jobs.run_a_try(place, run)
        except agent_jobs.JobRefused as refused:
            return self._refuse(refused)
        except Exception:
            # No thread runs the try, whose place went back: nothing waits.
            self.done.set()
            raise
        return True

    def _refuse(self, refused) -> bool:
        self.refused = refused
        self.done.set()
        return False

    def _body(self, stopping: Callable[[], bool]) -> None:
        """Drive the try's steps, read what they made (*answer*), then forget
        it; what raised is kept for the turn that waits."""
        try:
            ran = _driven(self.trial, stopping)
            self.ended_at = time.time()
            self.result = self._answer(ran)
        except Exception as exc:  # noqa: BLE001 - raised to the turn that waits (outcome), or logged
            self.failure = exc
        finally:
            if self.ended_at is None:
                self.ended_at = time.time()
            try:
                self._forget()
            except Exception as exc:  # noqa: BLE001 - raised to the turn that waits (outcome), or logged
                if self.failure is None:
                    self.failure = exc

    def _end(self, place) -> None:
        """Give the try's place back, then tell the turn that waits that it
        ended; what raised in a try no turn waits for any more is logged."""
        agent_jobs.try_place_back(place)
        with self._lock:
            self.done.set()
            left = self.left
        if left and self.failure is not None:
            log.warning("A try whose turn stopped waiting for it failed", exc_info=self.failure)

    def wait(self, stopping: Callable[[], bool]) -> bool:
        """Wait for the try to end: True once it did, False as soon as
        *stopping* says the turn stops first. Then the try starts no step
        and reads nothing more, and the sandbox is told to end the steps it
        runs (``trial.cancelled``), which nothing here waits for: the try
        holds its place until they have ended."""
        while not self.done.wait(LOOK_S):
            if not stopping():
                continue
            with self._lock:
                if self.done.is_set():
                    return True
                self.left = True
            self.trial.cancelled.set()
            return False
        return True

    def outcome(self):
        """What *answer* answered, once the try ended; what raised in it is
        raised here."""
        if self.failure is not None:
            raise self.failure
        return self.result

    def duration_ms(self) -> int:
        """How long the try's steps ran, until now while they run."""
        started = self.started_at if self.started_at is not None else time.time()
        ended = self.ended_at if self.ended_at is not None else time.time()
        return int(max(ended - started, 0.0) * 1000)


def _first_rows(name: str, session: str, *, account, owners) -> Optional[dict]:
    """The envelope of the first rows of the output *name* a try's step made,
    read under the try's *session* for *account*, as the canvas's preview
    reads one; None when the sandbox does not read it, or its answer holds
    more than :data:`MAX_BYTES`."""
    from utk_curio.backend.app.api.routes import SANDBOX_PREVIEW_TIMEOUT
    from utk_curio.backend.app.execution.sandbox_client import sandbox_request

    params = {"fileName": name, "sessionId": session, "maxRows": upstream_schema.MAX_SAMPLE_ROWS}
    response = sandbox_request(
        "get", "/get", label="/get tried output rows", timeout=SANDBOX_PREVIEW_TIMEOUT, params=params,
        stream=True, account=account, owners=owners,
    )
    try:
        chunks, total = [], 0
        for chunk in response.iter_content(chunk_size=32_768):
            total += len(chunk or b"")
            if total > MAX_BYTES:
                return None
            chunks.append(chunk or b"")
    finally:
        response.close()
    if not response.ok:
        return None
    try:
        body = json.loads(b"".join(chunks).decode("utf-8", "replace"))
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _output(trial: _Trial, ref: dict, *, account, owners) -> Optional[dict]:
    """The output *ref* a try's step made, described as an input is
    (``upstream_schema.summarize``), holding none of the try's keys (the
    asker's saved keys); None when none of it could be read."""
    from utk_curio.backend.app.execution.node_exec import input_names, parse_input_ref

    parts = []
    for name in input_names(parse_input_ref(ref)):
        try:
            preview = _first_rows(name, trial.session, account=account, owners=owners)
        except Exception:  # noqa: BLE001 - an output not read is said so
            log.warning("A try could not read the output %s", name, exc_info=True)
            preview = None
        summary = upstream_schema.summarize(preview, trial.keys) if preview else None
        if isinstance(summary, dict) and isinstance(preview.get("totalRows"), int) and "rowCount" in summary:
            summary["rowCount"] = preview["totalRows"]
        if summary:
            parts.append(summary)
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {"kind": "parts", "parts": parts}


def _own_read(trial: _Trial, ref: dict, owners) -> tuple:
    """How the first stored output *ref* names, which a step of the try
    made, is read: under the try's session, for the accounts *owners*;
    with how many outputs *ref* names. ``(None, 0)`` when it names none."""
    from utk_curio.backend.app.execution.node_exec import input_names, parse_input_ref
    from utk_curio.backend.app.projects import output_reads

    names = input_names(parse_input_ref(ref))
    if not names:
        return None, 0
    return output_reads.OutputRead(file_name=names[0], session=trial.session, saved_path=None,
                                   owners=list(owners)), len(names)


def _checks_on(read, parts: int, node_id: str, checks: list, *, account, keys) -> dict:
    """What *checks* answer on the whole of the stored output *read* names,
    the first of the *parts* outputs *node_id* hands on, read for
    *account*, as ``node.check`` answers them, holding none of *keys* (the
    asker's saved keys): ``checks``, with ``checksNote`` when the node hands
    on several outputs, of which the first is checked; or ``checksNotRun``,
    why not."""
    from utk_curio.backend.app.projects import output_reads

    try:
        answer = output_reads.output_check(read, checks, account=account)
    except output_reads.MatchRefused as refused:
        return {"checksNotRun": node_checks.refusal_words(refused, node_id)}
    except Exception:  # noqa: BLE001 - checks not run are said so
        log.warning("A try could not check the output %s", read.file_name, exc_info=True)
        return {"checksNotRun": agent_text.message("dataflow-try.output-unread")}
    answers = answer.get("checks") if isinstance(answer.get("checks"), list) else []
    found = {"checks": [node_checks.result(check, one, keys) for check, one in zip(checks, answers)]}
    if parts > 1:
        found["checksNote"] = agent_text.message("dataflow-try.checked-first-part", count=parts)
    return found


def _checked(trial: _Trial, node_id: str, ref: dict, checks: list, *, account, owners) -> dict:
    """What *checks* answer on the whole of the output *ref* the try's step
    of *node_id* made, read under the try's session for *account*
    (:func:`_checks_on`)."""
    read, parts = _own_read(trial, ref, owners)
    if read is None:
        return {"checksNotRun": agent_text.message("dataflow-try.output-unread")}
    return _checks_on(read, parts, node_id, checks, account=account, keys=trial.keys)


def _empties(read, output: dict, *, account) -> None:
    """Count the empty values of each column *output* describes on the whole
    of the stored table *read* names, read for *account*, as ``node.check``'s
    notEmpty check counts them (a missing value, NaN or a text of spaces),
    into the column's ``empty``. A column no check could read keeps no
    count."""
    from utk_curio.backend.app.projects import output_reads

    columns = [column for column in output.get("columns") or []
               if isinstance(column, dict) and isinstance(column.get("name"), str)]
    for start in range(0, len(columns), node_checks.MOST_CHECKS):
        batch = columns[start:start + node_checks.MOST_CHECKS]
        checks = [{"check": "notEmpty", "column": column["name"]} for column in batch]
        try:
            answer = output_reads.output_check(read, checks, account=account)
        except Exception:  # noqa: BLE001 - columns not counted keep no count
            log.warning("A try could not count the empty values of %s", read.file_name, exc_info=True)
            return
        answers = answer.get("checks") if isinstance(answer.get("checks"), list) else []
        for column, one in zip(batch, answers):
            if isinstance(one, dict) and not one.get("reason"):
                column["empty"] = one["failing"] if isinstance(one.get("failing"), int) else 0


def _handed_on_as_shown(trial: _Trial, node_id: str, settled: dict, made: set) -> bool:
    """Whether the try's step of *node_id* handed on what the asker's canvas
    shows: a view the server hands on (``forwarded``), none of whose inputs
    a step of the try made."""
    return ((settled.get(node_id) or {}).get("status") == "forwarded"
            and not any(upstream in made for upstream in trial.plan.spec.upstream_nodes(node_id)))


def _as_shown(trial: _Trial, node_id: str, checks: list, *, user_key: str, spec: dict, empties: bool) -> tuple:
    """What *node_id*, a named node the try hands on as the asker's canvas
    shows it (:func:`_handed_on_as_shown`), hands on, read as
    ``node.output.read`` reads that node, and what *checks* answer on it as
    ``node.check`` runs them; with *empties*, each column's empty values
    counted (:func:`_empties`): ``(output, checked)``."""
    from utk_curio.backend.app.projects import output_reads

    unread = agent_text.message("dataflow-try.shown-unread")
    try:
        found = node_outputs.to_read(spec, node_id, user_key=user_key, project_id=trial.project_id,
                                     reader=trial.asker())
    except Exception:  # noqa: BLE001 - an output not read is said so
        log.warning("A try could not read what node %s hands on", node_id, exc_info=True)
        found = None
    if found is None or found.status or not found.reads:
        return {"unread": unread}, ({"checksNotRun": unread} if checks else None)
    account = output_reads.reader_account(found.reader, found.dataflow)
    output = node_outputs.output_of([node_outputs.described(node_outputs.first_rows(one, account=account),
                                                            found.keys) for one in found.reads])
    if empties and len(found.reads) == 1:
        _empties(found.reads[0], output, account=account)
    checked = _checks_on(found.reads[0], len(found.reads), node_id, checks, account=account,
                         keys=found.keys) if checks else None
    return output, checked


def _entry(step, event: Optional[dict], output: Optional[dict], checked: Optional[dict] = None,
           keys: Optional[dict] = None) -> dict:
    """What the answer says of *step*: its title, how its step ended and
    why, the end of what a failed step printed holding none of *keys* (the
    try's, :class:`_Trial`), and, for a named node the try ran, its output
    (*output*) and what its checks answered (*checked*, :func:`_checked`)."""
    from utk_curio.backend.app.execution.run_engine import TAIL_CHARS
    from utk_curio.common import redaction

    status = (event or {}).get("status") or "cancelled"
    entry = {"nodeId": step.node_id, "title": step.label, "status": _STATUS.get(status, status)}
    if status == "error":
        entry["error"] = redaction.redact_tail((event or {}).get("stderrTail") or "", keys, TAIL_CHARS)
    elif status in ("skipped", "waiting"):
        entry["why"] = (event or {}).get("skipReason") or ""
    elif status == "browser":
        entry["why"] = agent_text.message("dataflow-try.in-the-browser")
    elif status in ("cancelled", "interrupted"):
        entry["why"] = agent_text.message("dataflow-try.stopped")
    if output is not None:
        entry["output"] = output
    entry.update(checked or {})
    return entry


def _made(trial: _Trial, node_id: str, ref: dict, checks: Optional[list], *, account, owners,
          empties: bool) -> tuple:
    """What *node_id*'s step of the try made, *ref*: its output read
    (:func:`_output`), what *checks* answer on it (:func:`_checked`) and,
    with *empties*, each column's empty values counted (:func:`_empties`):
    ``(output, checked)``. Once the try is stopped (``trial.cancelled``),
    nothing more of it is read."""
    if trial.cancelled.is_set():
        return None, None
    output = _output(trial, ref, account=account, owners=owners)
    if output is None:
        output = {"unread": agent_text.message("dataflow-try.output-unread")}
    if trial.cancelled.is_set():
        return output, None
    checked = _checked(trial, node_id, ref, checks, account=account, owners=owners) if checks else None
    read, parts = _own_read(trial, ref, owners)
    if empties and read is not None and parts == 1 and not trial.cancelled.is_set():
        _empties(read, output, account=account)
    return output, checked


def _answer(trial: _Trial, named: list, values: dict, checks: dict, ran: tuple, *, user_key: str, spec: dict,
            empties: bool = False) -> dict:
    """The try's answer: the values tried, then each step's entry in the
    order the plan runs them, a named node's with its output read and its
    checks run once the try made it (:func:`_made`), or once it handed on
    what the canvas shows (:func:`_as_shown`, on *spec*, the dataflow
    *user_key* stores as it is now), or why it holds none of the try's: a
    view handed what the try made of some inputs and what the canvas shows
    of others is not read, and checks that did not run say why. With
    *empties*, each column a named node's output describes holds its count
    of empty values (:func:`_empties`). Once the try is stopped, nothing
    more is read."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account_for
    from utk_curio.backend.app.execution.node_exec import library_keys_of, owners_packages_for

    settled, outputs, made = ran
    asker = trial.asker()
    account = read_account_for(asker)
    owners = library_keys_of(owners_packages_for(asker, trial.project_id)).get("library_keys", [])
    order = [node_id for level in trial.plan.levels for node_id in level]
    order += [node_id for node_id in trial.plan.steps if node_id not in order]
    entries = []
    for node_id in order:
        output = checked = None
        forwarded = (settled.get(node_id) or {}).get("status") == "forwarded"
        if node_id in named and node_id in made and node_id in outputs:
            output, checked = _made(trial, node_id, outputs[node_id], checks.get(node_id), account=account,
                                    owners=owners, empties=empties)
        elif node_id in named and node_id in outputs and forwarded and not trial.cancelled.is_set():
            if _handed_on_as_shown(trial, node_id, settled, made):
                output, checked = _as_shown(trial, node_id, checks.get(node_id), user_key=user_key, spec=spec,
                                            empties=empties)
            else:
                partly = agent_text.message("dataflow-try.view-partly-tried")
                output, checked = {"unread": partly}, ({"checksNotRun": partly} if checks.get(node_id) else None)
        if node_id in named and checks.get(node_id) and checked is None:
            checked = {"checksNotRun": agent_text.message("dataflow-try.checks-no-output")}
        entries.append(_entry(trial.plan.steps[node_id], settled.get(node_id), output, checked, trial.keys))
    return {"values": values, "nodes": entries, "kept": agent_text.message("dataflow-try.kept-nothing")}


def _kept(loop_ctx: dict, spec: dict, record: dict, named: list, checks: dict) -> dict:
    """The try *record* answered, kept on the turn for its report
    (:data:`KEPT`), numbered in the order the turn ran its tries: each value
    tried with its widget's label, its units and the value it holds now
    (*spec*, the dataflow as it is now), each named node with its rows and
    how many of its checks failed, and the *checks* its call gave, by node,
    so a later turn can run the same try again. The record, with its
    number."""
    nodes = {node.get("id"): node for node in (spec.get("dataflow") or {}).get("nodes") or []
             if isinstance(node, dict)}
    controls = []
    for node_id, chosen in record["values"].items():
        widgets = ((nodes.get(node_id) or {}).get("metadata") or {}).get("widgets")
        by_name = {widget.get("name"): widget for widget in widgets if isinstance(widget, dict)} \
            if isinstance(widgets, list) else {}
        for name, value in chosen.items():
            widget = by_name.get(name) or {}
            label = widget.get("label") if isinstance(widget.get("label"), str) and widget["label"].strip() else name
            control = {"nodeId": node_id, "widget": name, "label": label, "value": value,
                       "now": widget.get("value", widget.get("default"))}
            units = (widget.get("options") or {}).get("units") if isinstance(widget.get("options"), dict) else None
            if isinstance(units, str) and units.strip():
                control["units"] = units.strip()
            controls.append(control)
    shown = []
    for entry in record["nodes"]:
        if entry["nodeId"] not in named:
            continue
        output = entry.get("output") if isinstance(entry.get("output"), dict) else {}
        one = {"nodeId": entry["nodeId"], "title": entry["title"], "status": entry["status"]}
        if isinstance(output.get("rowCount"), int):
            one["rows"] = output["rowCount"]
        if isinstance(entry.get("checks"), list):
            one["checks"] = len(entry["checks"])
            one["failed"] = sum(1 for check in entry["checks"] if not check.get("passed"))
        shown.append(one)
    tries = loop_ctx.setdefault(KEPT, [])
    numbered = {"try": len(tries) + 1, **record}
    kept = {"try": numbered["try"], "controls": controls, "nodes": shown}
    given = {node_id: list(listed) for node_id, listed in checks.items() if listed}
    if given:
        kept["checks"] = given
    tries.append(kept)
    return numbered


def _plan(asker, user_key: str, project_id: str, spec: dict, named: list, values: dict):
    """The try's plan (``run_engine.plan_run``) of *spec* with *values* laid
    over it: the nodes *named*, the code nodes among them always run,
    whatever the canvas shows of them, and their ancestors, less the ancestors the values do not
    reach, which hand on what the asker's canvas shows them, and less those
    above them, which no step of the try reads (:func:`_read_by_what_runs`);
    and the nodes the values reach (``viewer._reached``)."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.run_engine import plan_run
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.backend.app.runs import viewer

    overlaid = viewer._with_values(spec, values)
    templates = roster_templates(user_key, project_id)
    labels = template_labels(user_key, project_id)
    packages = TemplateGrammars.for_account(user_key)
    reached = viewer._reached(
        parse_workflow_dict(spec, templates=templates, labels=labels),
        parse_workflow_dict(overlaid, templates=templates, labels=labels),
    )
    try:
        shown = _shown(asker, user_key, project_id, spec)
    except Exception:  # noqa: BLE001 - with nothing shown, every ancestor runs
        log.warning("A try could not read what dataflow %s shows; its ancestors run", project_id, exc_info=True)
        shown = {}
    reuse = {node_id: ref for node_id, ref in shown.items() if node_id not in reached}
    plan = plan_run(overlaid, target_node_ids=named, reuse=reuse,
                    templates=templates, labels=labels, packages=packages)
    return _read_by_what_runs(plan, named), reached


def _read_by_what_runs(plan, named: list):
    """*plan*, a try's plan of the nodes *named* (``run_engine.plan_run``),
    cut to those nodes and the steps whose outputs they read through the
    steps the try runs: a node above an ancestor that hands on what the
    canvas shows (``plan.reuse``) is read by no step of the try, so it does
    not run, as the builders' check's run is cut to its node's own step
    (:func:`_its_own_step`)."""
    from dataclasses import replace

    kept: set = set()
    waiting = [node_id for node_id in named if node_id in plan.steps]
    while waiting:
        node_id = waiting.pop()
        if node_id in kept:
            continue
        kept.add(node_id)
        waiting += [upstream for upstream in plan.spec.upstream_nodes(node_id)
                    if upstream in plan.steps and upstream not in plan.reuse]
    if len(kept) == len(plan.steps):
        return plan
    levels = [[node_id for node_id in level if node_id in kept] for level in plan.levels]
    return replace(plan, steps={node_id: step for node_id, step in plan.steps.items() if node_id in kept},
                   levels=[level for level in levels if level],
                   unplanned={node_id: why for node_id, why in plan.unplanned.items() if node_id in kept})


def run(user_key: str, project_id: str, loop_ctx: dict, params: dict) -> tuple[str, str]:
    """``dataflow.try`` on the dataflow *project_id* that *user_key* stores,
    for the person the turn asks for (``loop_ctx["asker"]``, else the
    request's account): the nodes the call names run with its values laid
    over the dataflow's (:func:`_tried`), answered node by node and kept on
    the turn for its report (:func:`_kept`). A refused call runs nothing."""
    named, values, checks, problem = _call(params, loop_ctx.get("target"))
    if problem is not None:
        return _refused(problem)
    status, record, spec = _tried(user_key, project_id, loop_ctx, named, values, checks)
    if status != "ok":
        return status, record
    return "ok", tools._truncate(json.dumps(_kept(loop_ctx, spec, record, named, checks), ensure_ascii=False))


def for_a_check(user_key: str, project_id: str, loop_ctx: dict, node_id: str, spec: dict, *,
                own_code: bool = True):
    """The run the builders' check is handed of *node_id*, a node of *spec*,
    the dataflow *project_id* that *user_key* stores as the check's context
    read it (``builders_check.py``), for the person the turn asks for,
    decided before anything runs.

    Only a node a run executes is run, and only its own step: once, as it
    is, as a try of no values kept on no turn, on what each of its inputs
    shows on that person's canvas, so no node above it runs. That run is
    returned not yet started (:class:`TryRun`), its place among the asker's
    agent jobs taken as it starts; its answer is ``{"nodes": [its entry]}``,
    as a try answers it, each column of its output counted for its empty
    values. Unless everyone in the dataflow may see the asker's own results
    (:func:`_rows_for_everyone`), its first rows are left out, and of what a
    failed step printed it holds only the line that names its error
    (:func:`_for_everyone`), which can quote a value the step read.

    Else ``{"notRun": why}``, in words written for the check: a chart, a map
    or a node only a browser runs, whose spec is not run, with ``inputs``,
    what each of its inputs hands it as the canvas shows it
    (:func:`_handed_to`); a code node whose code the check does not judge
    (*own_code* false), one an input of which shows no output, or one the
    asker's saved keys could not be read for; and the server's error words
    when the turn has no asker. Any other error on the server raises."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.run_engine import plan_run
    from utk_curio.backend.app.execution.run_plan import node_role
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    asker = loop_ctx.get("asker") or agents_askers.person()
    if asker is None or getattr(asker, "id", None) is None:
        return {"notRun": agent_text.message("builders-check.server-error")}
    node = next((one for one in (spec.get("dataflow") or {}).get("nodes") or []
                 if isinstance(one, dict) and one.get("id") == node_id), {})
    templates = roster_templates(user_key, project_id)
    labels = template_labels(user_key, project_id)
    packages = TemplateGrammars.for_account(user_key)
    if node_role(node, templates, packages) in ("forward", "browser"):
        return {"notRun": agent_text.message("builders-check.spec-not-run"),
                "inputs": _handed_to(asker, user_key, project_id, spec, node_id, templates, labels)}
    if not own_code:
        return {"notRun": agent_text.message("builders-check.not-the-nodes-code")}
    plan = plan_run(spec, target_node_ids=[node_id], reuse=_on_the_canvas(asker, user_key, project_id, spec),
                    templates=templates, labels=labels, packages=packages)
    unshown = [plan.steps[upstream].label if upstream in plan.steps else upstream
               for upstream in plan.spec.upstream_nodes(node_id) if upstream not in plan.reuse]
    if unshown:
        return {"notRun": agent_text.message("builders-check.input-not-shown",
                                             inputs=", ".join(f'"{title}"' for title in unshown))}
    person = agents_askers.keys_account(user_key, asker)
    try:
        saved = agents_askers.saved_key_values(person)
    except Exception:  # noqa: BLE001 - a run whose keys cannot be read runs nothing, told why
        log.warning("The builders' check could not read the saved keys of %s", user_key, exc_info=True)
        return {"notRun": agent_text.message("builders-check.keys-unread")}
    trial = _Trial(asker.id, project_id, _its_own_step(plan, node_id), saved)
    exec_key = _exec_key(asker)

    def answer(ran: tuple) -> dict:
        entries = _answer(trial, [node_id], {}, {}, ran, user_key=user_key, spec=spec, empties=True)["nodes"]
        if not _rows_for_everyone(trial, ran[1].get(node_id) if node_id in ran[2] else None,
                                  user_key=user_key, project_id=project_id):
            _for_everyone(entries, trial.keys)
        return {"nodes": entries}

    return TryRun(trial, person, str(loop_ctx.get("attachment_id") or ""), answer,
                  lambda: _forget(trial, exec_key, node_id))


def _its_own_step(plan, node_id: str):
    """*plan*, a try's plan of *node_id* whose inputs each hand on what the
    canvas shows (``plan.reuse``), cut to *node_id*'s own step, so no node
    above it runs, as one above an input that shows an output would
    otherwise."""
    from dataclasses import replace

    unplanned = {one: why for one, why in plan.unplanned.items() if one == node_id}
    return replace(plan, steps={node_id: plan.steps[node_id]}, levels=[] if unplanned else [[node_id]],
                   unplanned=unplanned)


def _on_the_canvas(asker, user_key: str, project_id: str, spec: dict) -> dict:
    """What each node of *spec*, the dataflow *project_id* that *user_key*
    stores, shows *asker*, as their canvas opens it, a node a run forwards
    showing what it is given (``reopen.shown_outputs``, the rule
    ``node.output.read`` reads by): ``{nodeId: output reference}``. Nothing
    runs and nothing is written."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs.reopen import shown_outputs

    to = output_reads.shown_to(asker, user_key, project_id)
    outputs, _roles = shown_outputs(to.owner, user_key, to.dataflow, spec, to.saved, **to.terms)
    return outputs


def _handed_to(asker, user_key: str, project_id: str, spec: dict, node_id: str, templates, labels) -> list:
    """What each input of *node_id*, a node of *spec*, hands it as *asker*'s
    canvas shows it, in circle order: the input's id and title, and its
    output as ``node.output.read`` describes one without its first rows
    (its kind, its columns with their types and its row count), or its
    status when it shows none."""
    from utk_curio.backend.app.execution.run_engine import node_label
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.backend.app.projects import output_reads

    nodes = {one.get("id"): one for one in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(one, dict)}
    handed = []
    for upstream in parse_workflow_dict(spec, templates=templates, labels=labels).upstream_nodes(node_id):
        entry = {"nodeId": upstream, "title": node_label(nodes.get(upstream) or {"id": upstream}, labels)}
        try:
            found = node_outputs.to_read(spec, upstream, user_key=user_key, project_id=project_id, reader=asker)
            if found.status:
                entry["status"] = found.status
            else:
                account = output_reads.reader_account(found.reader, found.dataflow)
                entry["output"] = node_outputs.output_of([
                    node_outputs.described(node_outputs.first_rows(one, account=account), found.keys)
                    for one in found.reads])
                _without_rows(entry["output"])
        except Exception:  # noqa: BLE001 - an input not read is said so
            log.warning("The builders' check could not read input %s of node %s", upstream, node_id, exc_info=True)
            entry["output"] = {"status": "unreadable"}
        handed.append(entry)
    return handed


def _rows_for_everyone(trial: _Trial, ref: Optional[dict], *, user_key: str, project_id: str) -> bool:
    """Whether what the try's step made as the asker's own result, the
    first rows of the output *ref* names, or what a step that made none
    printed, may be shown to everyone in the dataflow, by the rule the
    report's card shows a check's rows by (``node_outputs.shown_to_everyone``),
    asked of the output by its name, and of a step that made none by no
    name, which no run of the asker's recorded."""
    from utk_curio.backend.app.projects import output_reads

    names = node_outputs.output_names(ref or {})
    found = node_outputs.ToRead(None, reader=trial.asker(), dataflow=project_id)
    read = output_reads.OutputRead(file_name=names[0] if names else "", session=trial.session, saved_path=None,
                                   own=True)
    return node_outputs.shown_to_everyone(found, read, user_key=user_key, project_id=project_id)


def _for_everyone(entries: list, keys: dict) -> None:
    """Take out of *entries*, a try's answer of the asker's own results,
    what not everyone in the dataflow may see: each output's first rows
    (:func:`_without_rows`), and of what a failed step printed all but the
    line that names its error (:func:`_error_line`), that line cut as a
    failure's words are (``job_registry.failure_text``), holding none of
    *keys*. That line is the error's own words, which can quote a value the
    step read, as ``ValueError: could not convert string to float: '31 Elm
    Street'`` quotes a cell of its input."""
    for entry in entries:
        _without_rows(entry.get("output"))
        if isinstance(entry.get("error"), str):
            entry["error"] = job_registry.failure_text(_error_line(entry["error"]), keys)


#: A line that names an error: the error's name, bare as ``TypeError`` or
#: dotted as ``_duckdb.BinderException``, then a colon, a space and its words.
_NAMES_AN_ERROR = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*: \S")
#: A line that only points at a place in the line above it: carets, tildes
#: and spaces, as Python, Node and DuckDB print under code or a query.
_POINTS_AT = re.compile(r"[\^~ ]+")
#: The line of a query a database's error quotes, as DuckDB's ``LINE 1:``.
_QUOTES_A_QUERY = re.compile(r"LINE \d+:")
#: The line Python's traceback starts with, under what the step's code
#: wrote to stderr before it raised.
_TRACEBACK = "Traceback (most recent call last):"


def _error_line(printed: str) -> str:
    """The line of *printed*, what a failed step printed, that names its
    error: the last line that holds an error's name and its words, as
    Python's ``ValueError: ...``, Node's ``TypeError: ...`` or DuckDB's
    ``_duckdb.BinderException: ...``, stripped. A frame of Node's stack (a
    line that starts ``at``), a line that only points at the line above it
    and the line of a query an error quotes are never kept: with no line
    that names an error, the last line of another kind is, else the last
    line. Of a text that holds Python's traceback only the lines under its
    last start are read, so a line the code wrote before it raised is never
    kept, as when its error has no words (``AssertionError``). Empty only
    when *printed* holds nothing but white space."""
    lines = [line.strip() for line in printed.splitlines() if line.strip()]
    starts = [number for number, line in enumerate(lines) if line == _TRACEBACK]
    if starts and starts[-1] < len(lines) - 1:
        lines = lines[starts[-1] + 1:]
    kept = [line for line in lines
            if not (line.startswith("at ") or _POINTS_AT.fullmatch(line) or _QUOTES_A_QUERY.match(line))]
    named = [line for line in kept if _NAMES_AN_ERROR.match(line)]
    return (named or kept or lines or [""])[-1]


def _without_rows(output) -> None:
    """Take the first rows out of *output*, a summary of an output or of its
    parts: its columns, their types, its row count and each column's empty
    values stay."""
    if not isinstance(output, dict):
        return
    output.pop("sampleRows", None)
    for part in output.get("parts") or []:
        _without_rows(part)


def _forget(trial: _Trial, exec_key: str, node_id: str) -> None:
    """Forget what the builders' check's try made (:meth:`_Trial.forget`),
    in the media folder of *exec_key* (:func:`_exec_key`). A failure to
    forget is logged, and the run the node made stays the check's."""
    try:
        trial.forget(exec_key)
    except Exception:  # noqa: BLE001 - a run that ended is kept, its leftovers logged
        log.warning("The builders' check could not forget its try of node %s", node_id, exc_info=True)


def _tried(user_key: str, project_id: str, loop_ctx: dict, named: list, values: dict, checks: dict) -> tuple:
    """The nodes *named* run with *values* laid over the dataflow's
    (:func:`_plan`), as a run of its own (:class:`_Trial`), within the node
    limit and a place among the asker's agent jobs, then answered node by
    node (:func:`_answer`) and forgotten (:class:`TryRun`). ``("ok", the
    answer, the dataflow as it is now)``, or the status and words of why
    nothing ran, or why nothing it made is kept when the turn's Stop or its
    clock came first, and None."""
    from utk_curio.backend.app.execution import runner
    from utk_curio.backend.app.execution.run_engine import PlanError

    asker = loop_ctx.get("asker") or agents_askers.person()
    if asker is None or getattr(asker, "id", None) is None:
        return (*_not_run(agent_text.message("dataflow-try.no-asker")), None)
    # The dataflow as it is now, its open doc's over the file, as a run on
    # the server and the agent's reads of it read it.
    spec = dataflow_docs.read(user_key, project_id)
    if spec is None:
        return "error", agent_text.message("mint.no-saved-spec"), None
    problems = _problems(spec, named, values)
    if problems:
        return (*_refused(agent_text.message("dataflow-try.values-refused", problems=" ".join(problems))), None)
    try:
        plan, reached = _plan(asker, user_key, project_id, spec, named, values)
    except PlanError as exc:
        return (*_refused(str(exc)), None)
    stray = sorted(node_id for node_id in values if node_id in reached and node_id not in plan.steps)
    if stray:
        return (*_refused(agent_text.message("dataflow-try.values-reach-none", nodes=", ".join(stray))), None)
    running = sum(1 for step in plan.steps.values() if step.role == "run")
    limit = runner.validation_node_limit()
    if running > limit:
        return (*_refused(agent_text.message("dataflow-try.too-many-nodes", count=running, limit=limit)), None)
    stopping = loop_ctx.get("stopping") or (lambda: False)
    # The try runs as the person who asked, so it counts for them: an
    # invited editor's try on the owner's dataflow takes a place of his own.
    person = agents_askers.keys_account(user_key, asker)
    # What the try answers holds none of the asker's saved keys, as
    # node.check's and dashboard.try's answers hold none. Raises when the
    # store cannot be listed: nothing runs then.
    saved = agents_askers.saved_key_values(person)
    trial = _Trial(asker.id, project_id, plan, saved)
    exec_key = _exec_key(asker)
    running = TryRun(trial, person, str(loop_ctx.get("attachment_id") or ""),
                     lambda ran: _answer(trial, named, values, checks, ran, user_key=user_key, spec=spec),
                     lambda: trial.forget(exec_key))
    if not running.start(stopping):
        exc = running.refused
        if exc.status == 429 and exc.group == agent_jobs.GUESTS:
            busy = agent_text.message("dataflow-try.guests-busy", count=agent_jobs.MAX_ACTIVE_GUEST_JOBS)
        elif exc.status == 429:
            busy = agent_text.message("dataflow-try.busy", count=agent_jobs.MAX_ACTIVE_JOBS_PER_USER)
        else:
            busy = agent_text.message("dataflow-try.not-now")
        return (*_not_run(busy), None)
    if not running.wait(stopping):
        # The turn stopped while the try ran: nothing it made is read or
        # kept, and the sandbox ends the steps it runs (TryRun.wait).
        return (*_not_run(agent_text.message("dataflow-try.stopped-while-running")), None)
    return "ok", running.outcome(), spec


def _exec_key(asker) -> str:
    """The key of the account the try's steps ran as, whose media folder
    holds the folders they derived in (``node_exec.exec_user_key``)."""
    from utk_curio.backend.app.execution.node_exec import exec_user_key

    return exec_user_key(asker)

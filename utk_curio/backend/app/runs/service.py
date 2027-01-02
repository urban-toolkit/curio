"""Dataflow runs on the server: start one, read them, follow one, cancel one.

A run executes the saved dataflow on a thread of its own (``runs/jobs.py``),
so it goes on whether or not any browser is open. Its record is the
``dataflow_run`` row and one ``dataflow_run_step`` row per node; the thread
writes them as ``run_engine.run_events`` yields. The sign-in token that
started the run tags its artifacts in the sandbox, as Play's does; it lives
on the thread only, never in a table, an event or a log line.

The dataflow's owner runs it, and so does an editor the owner invited
(``projects/access.agents_role``, as the dataflow's agents ask it). Either
way the dataflow is read from its owner's store. An editor's run is the
editor's: its record, the cap on the editor's runs at once, and its steps,
which run as the editor's Play does. Their outputs are the dataflow's results,
as the owner's are (``execution/node_exec._kept_run``): each one's run reuses
what the others' made. Only the owner's run records its
outputs in the dataflow. The owner sees every run of her dataflow, whoever
started it, and stops any of them; an editor sees and stops his own.

What a step printed reaches someone other than the run's starter only when
they can read every dataset the step read (step 5.11, ``execution/run_text.py``):
each step keeps what its run read (``dataflow_run_step.reads``), its own
datasets and collections with what the steps it read from had read, and the
record, the stream and its replay read through that rule. Otherwise they read
how the step went, and none of its text.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Iterator, Optional

from utk_curio.backend.extensions import commit_with_retry, db
from utk_curio.backend.app.common.job_registry import failure_text
from utk_curio.backend.app.runs import jobs
from utk_curio.backend.app.runs import repositories as runs_repo
from utk_curio.backend.app.runs.models import (
    ACTIVE_RUN_STATUSES,
    DataflowRun,
    DataflowRunStep,
)

log = logging.getLogger(__name__)


class RunError(Exception):
    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


def _at(timestamp: Optional[float]) -> Optional[datetime]:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(float(timestamp), tz=timezone.utc)


def _iso(moment: Optional[datetime]) -> Optional[str]:
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.isoformat()


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def current_code_hashes(project_id: str) -> dict:
    """``{nodeId: digest}`` of each node's code in the dataflow as saved now,
    in its owner's store, hashed as a step hashes the code it ran."""
    from utk_curio.backend.app.execution.runtime_journal import normalized_code_sha256
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key

    project = db.session.get(Project, project_id)
    if project is None:
        return {}
    spec = storage.read_spec(_owner_user_dir_key(project), project_id) or {}
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    return {
        node["id"]: normalized_code_sha256(node.get("content") or "")
        for node in nodes if isinstance(node, dict) and node.get("id")
    }


def _reads_of(step: DataflowRunStep):
    """What *step*'s run read, as its record keeps it, or None: not known."""
    try:
        reads = json.loads(step.reads) if step.reads else None
    except (TypeError, ValueError):
        return None
    return reads if isinstance(reads, dict) else None


def _readers_of(run: DataflowRun, reader=None):
    """``(how *reader* reads *run*'s text, the starter's storage key)``: the
    reader the caller names (:func:`_runs_as`), else the request's account
    (``run_text.RunText``)."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.backend.app.users.models import User

    project = db.session.get(Project, run.project_id)
    store_key = _owner_user_dir_key(project) if project is not None else ""
    reader = reader and _runs_as(reader, run.project_id)
    text = run_text.RunText(reader, store_key=store_key, dataflow_id=run.project_id)
    return text, run_text.key_of(db.session.get(User, run.user_id))


def _step_text(step: DataflowRunStep, text, ran_by) -> dict:
    """What *step* printed as the reader reads it (``run_text.RunText.shown``)."""
    return text.shown(
        {"stdoutTail": step.stdout_tail, "stderrTail": step.stderr_tail, "reads": _reads_of(step)},
        ran_by=ran_by or "",
    )


def step_payload(step: DataflowRunStep, current: Optional[dict] = None, *, text=None, ran_by=None) -> dict:
    """*current* (:func:`current_code_hashes`) adds ``codeCurrent``: whether the
    node still holds the code this step ran, so a canvas opened later can show
    the step's output as the node's own.

    A run's record stays longer than its outputs: the store keeps an output
    ``kept.KEPT_DAYS``, a node's last one longer (``kept.sweep_store``), so a
    step that finished before that names no ``outputPath``, and no canvas shows
    an output that is gone.

    *text*, how the reader reads the run (:func:`_readers_of`), with *ran_by*
    the run's starter, says whether the step's printed text is theirs to
    read: otherwise it is withheld (``textWithheld``)."""
    from utk_curio.backend.app.common import record_clock
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.runs.kept import KEPT_DAYS

    # Measured on the clock the run stamped the step's times with (run_engine).
    now = record_clock.utc_now().replace(tzinfo=None)
    kept = step.finished_at is None or step.finished_at >= now - timedelta(days=KEPT_DAYS)
    payload = {
        "nodeId": step.node_id,
        "label": step.label,
        "nodeType": step.node_type,
        "level": step.level,
        "role": step.role,
        "status": step.status,
        "startedAt": _iso(step.started_at),
        "finishedAt": _iso(step.finished_at),
        "durationMs": step.duration_ms,
        "outputPath": step.output_path if kept else None,
        "outputType": step.output_type,
        "installedDatasetId": step.installed_dataset_id,
        "codeSha256": step.code_sha256,
        "stdoutTail": step.stdout_tail,
        "stderrTail": step.stderr_tail,
        "skipReason": step.skip_reason,
        "missingModule": json.loads(step.missing_module) if step.missing_module else None,
        "installWarnings": json.loads(step.install_warnings) if step.install_warnings else [],
        # When the output the step reused was made, for a step that ran nothing.
        "reusedMadeAt": _iso(step.reused_made_at),
    }
    if text is not None and (step.stdout_tail or step.stderr_tail):
        shown = _step_text(step, text, ran_by)
        payload["stdoutTail"], payload["stderrTail"] = shown.get("stdoutTail"), shown.get("stderrTail")
        if shown.get(run_text.WITHHELD):
            payload[run_text.WITHHELD] = True
    if current is not None:
        payload["codeCurrent"] = bool(step.code_sha256) and current.get(step.node_id) == step.code_sha256
    return payload


def _started_by(run: DataflowRun) -> Optional[dict]:
    """Who started *run*: the account's username and name, as the room names
    people."""
    from utk_curio.backend.app.users.models import User

    user = db.session.get(User, run.user_id)
    if user is None:
        return None
    return {"username": user.username, "name": user.name}


def run_payload(run: DataflowRun, *, steps: bool = False, current: Optional[dict] = None, reader=None) -> dict:
    """*run* as *reader* reads it, else the request's account: each step's
    printed text only when theirs to read (:func:`step_payload`)."""
    payload = {
        "id": run.id,
        "projectId": run.project_id,
        "projectName": run.project.name if run.project is not None else None,
        "startedBy": _started_by(run),
        "trigger": run.trigger,
        "targetNodeId": run.target_node_id,
        "targetNodeIds": run.target_ids,
        "wholeDataflow": run.whole_dataflow,
        "rerunOf": run.rerun_of,
        "specRevision": run.spec_revision,
        "status": run.status,
        "createdAt": _iso(run.created_at),
        "startedAt": _iso(run.started_at),
        "finishedAt": _iso(run.finished_at),
        "counts": {
            "ok": run.ok_count, "failed": run.failed_count,
            "skipped": run.skipped_count, "waiting": run.waiting_count,
        },
        "error": run.error,
        "live": jobs.REGISTRY.is_live(run.id),
    }
    if steps:
        text, ran_by = _readers_of(run, reader)
        text.prepare([{"reads": _reads_of(step)} for step in run.steps], ran_by=ran_by or "")
        payload["steps"] = [step_payload(step, current, text=text, ran_by=ran_by) for step in run.steps]
    return payload


# ---------------------------------------------------------------------------
# Restarts
# ---------------------------------------------------------------------------

def interrupt_runs_of_other_processes() -> int:
    """A run left queued or running by another backend process was cut off by
    a restart: it, and its steps that had not finished, become ``interrupted``.
    Nothing runs again by itself. Returns how many runs changed."""

    def _apply() -> int:
        stale = DataflowRun.query.filter(
            DataflowRun.status.in_(ACTIVE_RUN_STATUSES),
            db.or_(DataflowRun.boot_id.is_(None), DataflowRun.boot_id != jobs.BOOT_ID),
        ).all()
        now = datetime.now(timezone.utc)
        for run in stale:
            run.status = "interrupted"
            run.finished_at = run.finished_at or now
            run.error = run.error or "The backend restarted while this run was going."
            for step in run.steps:
                if step.status in ("pending", "running"):
                    step.status = "interrupted"
        return len(stale)

    return commit_with_retry(_apply)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def _runs_as(user, project_id: str):
    """The account *user*'s runs of the dataflow *project_id* are: Curio's
    own, for the local user of a Curio started without ``--deploy``, on one of
    Curio's dataflows (``capabilities.runs_as_curio``), else theirs."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.users.capabilities import runs_as_curio

    project = db.session.get(Project, project_id)
    return project.owner if project is not None and runs_as_curio(user, project.owner) else user


def _owns_dataflow(user, project_id: str) -> bool:
    """Whether *user* owns the dataflow *project_id*."""
    from utk_curio.backend.app.projects.models import Project

    project = db.session.get(Project, project_id)
    return project is not None and project.user_id == getattr(user, "id", None)


def get_run(user, run_id: str) -> DataflowRun:
    """A run *user* may see, or 404: one they started, or any run of a
    dataflow they own, whoever started it, or run as its owner
    (:func:`_runs_as`)."""
    interrupt_runs_of_other_processes()
    run = runs_repo.get_run(run_id)
    if run is None or (
        run.user_id != user.id and not _owns_dataflow(_runs_as(user, run.project_id), run.project_id)
    ):
        raise RunError("Run not found.", 404)
    return run


def _own_run(user, run_id: str) -> DataflowRun:
    """A run *user* started, or 404: what only its starter's tab does to it."""
    run = get_run(user, run_id)
    if run.user_id != _runs_as(user, run.project_id).id:
        raise RunError("Run not found.", 404)
    return run


def _dataflow_for_runs(user, project_id: str):
    """``(project, role, owner's storage key)`` of the dataflow *project_id*
    names, for *user* to run it or list their runs of it: its owner, or an
    editor the owner invited (``access.agents_role``, the rule the dataflow's
    agents ask). Anyone else is told the dataflow is not found, or, for one of
    Curio's, to copy it (``access.watcher_refusal``). The dataflow,
    its templates and its labels are read under the owner's key."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key

    project = db.session.get(Project, project_id)
    role = access.agents_role(user, project) if project is not None else access.WATCHER
    if role not in access.EDIT_ROLES:
        raise RunError(access.watcher_refusal(project, "Dataflow not found."), 404)
    return project, role, _owner_user_dir_key(project)


def list_project_runs(user, project_id: str, *, whole_dataflow=None, limit=50, offset=0, mine=False) -> list:
    """The dataflow's runs, newest first: for its owner every account's, the
    runs of the editors she invited among them, and for an invited editor
    his own. *mine* keeps the owner's own, as her canvas asks for the last
    run it follows."""
    from utk_curio.backend.app.projects import access

    user = _runs_as(user, project_id)
    _project, role, _ukey = _dataflow_for_runs(user, project_id)
    interrupt_runs_of_other_processes()
    everyone = role == access.OWNER and not mine
    return runs_repo.list_project_runs(
        project_id, user_id=None if everyone else user.id,
        whole_dataflow=whole_dataflow, limit=limit, offset=offset,
    )


def list_user_runs(user, *, status=None, whole_dataflow=None, limit=50, offset=0) -> list:
    interrupt_runs_of_other_processes()
    try:
        return runs_repo.list_user_runs(
            user.id, status=status, whole_dataflow=whole_dataflow, limit=limit, offset=offset,
        )
    except ValueError as exc:
        raise RunError(str(exc), 400) from exc


def replay_from_steps(run: DataflowRun, *, reader=None) -> Iterator[tuple[str, dict]]:
    """The events of a run nobody holds any more, rebuilt from its record, as
    *reader* reads it, else the request's account (:func:`step_payload`)."""
    from utk_curio.backend.app.execution import run_text

    text, ran_by = _readers_of(run, reader)
    yield "run_started", {"nodeIds": [step.node_id for step in run.steps]}
    for step in run.steps:
        if step.status in ("pending", "running"):
            continue
        payload = {"nodeId": step.node_id, "status": step.status}
        shown = (
            _step_text(step, text, ran_by) if step.stdout_tail or step.stderr_tail
            else {"stdoutTail": step.stdout_tail, "stderrTail": step.stderr_tail}
        )
        for key, value in (
            ("output", {"path": step.output_path, "dataType": step.output_type}
             if step.output_path else None),
            ("stdoutTail", shown.get("stdoutTail")), ("stderrTail", shown.get("stderrTail")),
            ("skipReason", step.skip_reason), ("durationMs", step.duration_ms),
            ("installWarnings", json.loads(step.install_warnings) if step.install_warnings else None),
            ("reusedMadeAt", _iso(step.reused_made_at)),
            (run_text.WITHHELD, True if shown.get(run_text.WITHHELD) else None),
        ):
            if value is not None:
                payload[key] = value
        yield "step_finished", payload
    if run.status not in ACTIVE_RUN_STATUSES:
        yield "run_finished", {
            "status": run.status, "ok": run.ok_count, "failed": run.failed_count,
            "skipped": run.skipped_count, "waiting": run.waiting_count,
        }


def _event_for(kind: str, payload: dict, text, ran_by) -> dict:
    """A run's event as the reader of its stream reads it: a finished step's
    printed text, its tails and its reply's, only when theirs to read
    (``run_text.RunText``); what the step read, never."""
    from utk_curio.backend.app.execution import run_text

    if kind != "step_finished" or not isinstance(payload, dict):
        return payload
    reply = payload.get("reply") if isinstance(payload.get("reply"), dict) else None
    out = dict(payload)
    if reply is not None:
        out["reply"] = {key: value for key, value in reply.items() if key != "reads"}
    printed = any(payload.get(key) for key in run_text.TEXT_FIELDS) or (
        reply is not None and any(reply.get(key) for key in ("stdout", "stderr"))
    )
    if not printed or text.may_read({"reads": (reply or {}).get("reads")}, ran_by=ran_by or ""):
        return out
    for key in run_text.TEXT_FIELDS:
        if key in out:
            out[key] = ""
    if reply is not None:
        out["reply"] = {**out["reply"], "stdout": [], "stderr": ""}
    out[run_text.WITHHELD] = True
    return out


def follow(run: DataflowRun, *, reader=None) -> Iterator[tuple[str, dict]]:
    """The run's events: replayed and then tailed while this process holds it,
    rebuilt from its record once it does not; as *reader* reads them, else
    the request's account (:func:`_event_for`)."""
    job = jobs.REGISTRY.get_job(run.id)
    if job is not None:
        text, ran_by = _readers_of(run, reader)
        for kind, payload in jobs.REGISTRY.subscribe(job):
            yield kind, _event_for(kind, payload, text, ran_by)
    else:
        yield from replay_from_steps(run, reader=reader)


# ---------------------------------------------------------------------------
# Starting
# ---------------------------------------------------------------------------

def _still_there(reuse: Optional[dict], user, token: Optional[str], project) -> dict:
    """*reuse*, the outputs a page holds, without those that are gone: while
    the page was open, a later result of a node took the place of one, and a
    sweep dropped it (``kept.REPLACED_HOURS``). The run answers each node that
    held it with the node's last result, or runs it, as one with no output.
    The sandbox is asked only of an output the dataflow neither keeps nor
    saved, on a node it keeps another result of."""
    from utk_curio.backend.app.execution.node_exec import inline_raster_names, input_names, parse_input_ref
    from utk_curio.backend.app.execution.workflow_spec import with_every_tab
    from utk_curio.backend.app.projects.services import saved_output_of
    from utk_curio.backend.app.runs import kept

    def read_with(ref: dict) -> list:
        # As ``node_exec._input_access``: a raster a pool holds is read from its output.
        held = parse_input_ref(with_every_tab(ref))
        return [*input_names(held), *inline_raster_names(held)]

    names = {node_id: read_with(ref) for node_id, ref in (reuse or {}).items() if isinstance(ref, dict)}
    reader = kept.reader_of(user, project)
    kept_nodes = {entry.node_id for entry in kept.dataflow_outputs(project.id, reader)}
    unknown = {
        name for node_id in kept_nodes & names.keys() for name in names[node_id]
        if kept.dataflow_entry(project.id, name, reader) is None and saved_output_of(project.id, name) is None
    }
    gone = unknown - kept.readable_by(user.id, token, unknown)
    return {node_id: reuse[node_id] for node_id in names if gone.isdisjoint(names[node_id])}


def start_run(
    user,
    token: Optional[str],
    project_id: str,
    *,
    target_node_id: Optional[str] = None,
    target_node_ids: Optional[list] = None,
    reuse: Optional[dict] = None,
    fresh: bool = False,
    trigger: Optional[str] = None,
    rerun_of: Optional[str] = None,
    may_send: bool = False,
    send: bool = True,
) -> DataflowRun:
    """Run *project_id*'s dataflow as its doc holds it, one node of it, or
    several nodes (*target_node_ids*: an automatic run, #845), on a thread of
    its own, for its owner or an editor the owner invited
    (:func:`_dataflow_for_runs`), as the account :func:`_runs_as` names. A node
    nothing changed of uses its kept
    result; with *fresh*, those the run is asked for compute it again, every
    node when it names none. With *may_send*, as a person's own start says, its
    steps may have a server take new runs (``node_exec.sends_runs``), unless the
    page takes that away from a run that it starts by itself (*send* false).
    Refused for a guest, for anyone else, while *user* runs the dataflow
    already, and past *user*'s cap, and first of all in a process that does not
    own the dataflow
    (``collaboration/owner_guard.py``): nothing of the run is kept there."""
    from flask import current_app

    from utk_curio.backend.app.collaboration import dataflow_docs, owner_guard

    owner_guard.refuse(project_id, what="a run")
    from utk_curio.backend.app.execution import run_starter
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.run_engine import PlanError, plan_run
    from utk_curio.backend.app.packages.service import roster_templates
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.backend.app.users.capabilities import run_refusal

    refusal = run_refusal(user)
    if refusal:
        raise RunError(refusal, 403)
    user = _runs_as(user, project_id)
    project, role, ukey = _dataflow_for_runs(user, project_id)
    # The dataflow as it is now, its open doc's over the file: the run never
    # starts from a file a second behind the doc.
    spec = dataflow_docs.read(ukey, project_id)
    if spec is None:
        raise RunError("Dataflow not found.", 404)
    # The revision the run starts from, which its record keeps.
    current = storage.spec_revision(ukey, project_id)
    try:
        plan = plan_run(
            spec, target_node_id=target_node_id, target_node_ids=target_node_ids,
            reuse=_still_there(reuse, user, token, project),
            templates=roster_templates(ukey, project_id),
            labels=template_labels(ukey, project_id),
            packages=TemplateGrammars.for_account(ukey),
        )
    except PlanError as exc:
        raise RunError(str(exc), 422) from exc

    # The run is *user*'s: an editor's counts against the editor's cap, and
    # the busy check is theirs alone.
    user_key = str(user.id)
    try:
        jobs.REGISTRY.check_can_start(user_key, project_id)
    except jobs.JobRefused as exc:
        raise RunError(str(exc), exc.status, runId=exc.job_id) from exc

    run = runs_repo.create_run(
        project_id=project_id,
        user_id=user.id,
        trigger=trigger or ("node" if target_node_id else "auto" if plan.target_node_ids else "all"),
        target_node_id=target_node_id,
        target_node_ids=plan.target_node_ids,
        rerun_of=rerun_of,
        spec_revision=current,
        boot_id=jobs.BOOT_ID,
        steps=[
            {"node_id": s.node_id, "label": s.label, "node_type": s.node_type,
             "level": s.level, "role": s.role}
            for s in plan.steps.values()
        ],
    )
    run_id = run.id
    app = current_app._get_current_object()
    events = _run_thread(
        app, run_id, user.id, token, project_id, plan, spec, ukey,
        records_outputs=role == access.OWNER, started_by=run_starter.of(user), fresh=fresh, may_send=may_send,
        send=send,
    )
    # Made before the run's job starts, so a Stop right after the start finds
    # it: the run's thread takes this flag, and drops it as it ends.
    jobs.cancel_flag(run_id)
    try:
        jobs.REGISTRY.start(
            user_key=user_key, project_id=project_id, key=project_id,
            kind="run", job_id=run_id, events=events,
            app_context=app.app_context,
            # A failure's text never carries the token into an event or a log.
            redact_values=_token_taken_out(token),
        )
    except jobs.JobRefused as exc:
        # Lost a race with another start between the check and here.
        jobs.drop_cancel_flag(run_id)
        runs_repo.update_run(
            run_id, status="cancelled", error=failure_text(exc, _token_taken_out(token)),
            finished_at=datetime.now(timezone.utc),
        )
        raise RunError(str(exc), exc.status, runId=exc.job_id) from exc
    except Exception:
        # No thread of the run started, to drop its flag as it ends.
        jobs.drop_cancel_flag(run_id)
        raise
    return runs_repo.get_run(run_id)


def _token_taken_out(token: Optional[str]) -> Optional[dict]:
    """What a run's failure is kept without, its job's error event and its
    record's error alike (``job_registry.failure_text``): the sign-in token
    it runs with, which every reader of the run reads it without, the owner
    of the dataflow among them."""
    return {"session": token} if token else None


def _run_thread(
    app, run_id, user_id, token, project_id, plan, spec, user_key=None, *, records_outputs=True,
    started_by=None, fresh=False, may_send=False, send=True,
) -> Iterator[tuple[str, dict]]:
    """The run's thread: drive the engine, record each event, pass it on.
    Each step runs as *user_id*, with *token*, and is started by *started_by*,
    whom the request that started the run named (``run_starter.of``).
    *user_key* is the store key of the dataflow's owner, whose packages say
    what each node's template declares. With *records_outputs*, the owner's run, an output is recorded
    in the dataflow as ``save_policy`` says; an invited editor's run records
    none, as their Play does not. *fresh*, *may_send* and *send* are
    :func:`start_run`'s.

    The run counts once in the monitor's Usage tab (``monitor/usage.py``'s
    ``run``), from its start to its end: as it finishes, failed when it ends
    ``failed``, or as it stops on an error, failed.

    As it finishes, or stops on an error, its job lets go of the dataflow and
    of its place among its account's runs (``JobRegistry.let_go``) before its
    record says it ended: a start of the dataflow that reads that end is not
    refused for this run, while its thread still tells its followers the end."""
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec, run_servers, runtime_journal
    from utk_curio.backend.app.execution.run_engine import run_events
    from utk_curio.backend.app.monitor import usage as monitor_usage
    from utk_curio.backend.app.execution.save_policy import (
        records_output_on_save,
        saved_source_node_ids,
        should_save_output_on_run,
    )
    from utk_curio.backend.app.projects.schemas import OutputRef
    from utk_curio.backend.app.projects.services import _user_dir_key, record_node_outputs
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.users.models import User
    from utk_curio.common.autk_data_compiler import compile_data_spec

    default_save = bool(config.CURIO_DEFAULT_SAVE_NODE_OUTPUT)
    # The flag a Stop sets, which :func:`start_run` made as the run started.
    cancelled = jobs.cancel_flag(run_id)
    # Every step asks what a dashboard viewer's step asks
    # (``viewer._run_events``): whether a run of the dataflow, the owner's or
    # an editor's, kept an output of its node under its key. The nodes a run is
    # asked to compute again do not.
    maker = kept.MADE_BY_OWNER if records_outputs else kept.account_private(user_id)
    computes: set = set()
    if fresh:
        computes = ({plan.target_node_id, *plan.target_node_ids} - {None}) or set(plan.steps)
    reuse_packages: dict = {}
    # What each step's run read, by the output it made (step 5.11): a step
    # reads what the steps before it made, which an editor's run journals
    # nowhere, so the run hands it on (``NodeRun.input_reads``). A level's
    # steps start once the run's thread has recorded every step before them.
    reads_by_output: dict = {}

    def kept_answer(user, step, code, input_ref, node_run):
        """The step's answer from what the dataflow's runs kept under its key,
        built as a dashboard viewer's step builds it, or None when it runs."""
        if step.node_id in computes:
            return None
        try:
            # An input that holds a value of its own keys none of it.
            if kept.holds_inline(node_run.input):
                return None
            if "of" not in reuse_packages:
                runner = _user_dir_key(user)
                reuse_packages["of"] = (
                    kept.packages_fingerprint(user_key or runner), runner,
                    node_exec.owners_packages_for(user, project_id),
                )
            owners, *own = reuse_packages["of"]
            call = kept.step_call(plan, step, code, input_ref)
            packages = kept.packages_key(owners, kept.own_packages(f"{step.node_type} {call.code}", *own))
            key = kept.call_key(
                call, packages=packages, node_type=step.node_type,
                datasets=kept.datasets_read(call.code, project_id, user, runs=run_servers.seen(
                    call.code, call.input, call.slots, {},
                    sends=node_exec.sends_runs(user, node_run)[0], within=run_servers.OPEN_S,
                )),
            )
            reply = kept.kept_reply(project_id, key, maker, node_id=step.node_id)
            if reply is None:
                return None
            return node_exec.answer_from_kept(user, node_run, reply, language=call.engine)
        except Exception:  # noqa: BLE001 - the step then runs
            log.warning("run %s reused no kept output of %s", run_id, step.node_id, exc_info=True)
            return None

    def run_of(step, code, input_ref):
        """The step's run, as its node's own button runs it."""
        return node_exec.NodeRun(
            code=code,
            node_type=step.node_type,
            node_id=step.node_id,
            input=input_ref,
            dataflow_id=project_id,
            node_name=step.label,
            save_output_dataset=should_save_output_on_run(
                step.node, default_save, step.node_id in sources,
            ),
            # Which input_k each value of the input is, as Play sends it.
            input_slots=tuple(plan.spec.input_slots(step.node_id)) or None,
            input_reads=dict(reads_by_output),
            started_by=started_by,
            # A node no installed package provides runs nothing, so sends nothing.
            may_send=may_send and step.role != "missing",
            send=send,
            cancelled=cancelled,
        )

    def stored(step, code, input_ref):
        """The answer of a node no installed package provides, which nothing
        here can run: what the dataflow's runs kept of it, or None."""
        user = db.session.get(User, user_id)
        return kept_answer(user, step, code, input_ref, run_of(step, code, input_ref))

    def execute(step, code, input_ref):
        jobs.hold_point()
        # The request that started the run is gone: load the account here.
        user = db.session.get(User, user_id)
        if step.autk_data:
            # The JavaScript the node's run in the browser posts, from the
            # browser's own compiler, with no dataset of its own and no input,
            # or, when its data section reads tables of its input, that input
            # with no circles named (autkLayerMaterialize.ts runDataInBackend):
            # its output is saved as the canvas saves it, the layer list as it is.
            node_run = node_exec.NodeRun(
                code=compile_data_spec(code),
                node_type=step.node_type,
                node_id=step.node_id,
                input=input_ref if step.autk_input else None,
                dataflow_id=project_id,
                node_name=step.label,
                save_output_dataset=False,
                input_reads=dict(reads_by_output),
                started_by=started_by,
            )
            run_node = node_exec.execute_js_node
        else:
            node_run = run_of(step, code, input_ref)
            run_node = (
                node_exec.execute_js_node if step.engine == "javascript"
                else node_exec.execute_python_node
            )
        answer = kept_answer(user, step, code, input_ref, node_run)
        if answer is not None:
            return answer
        reply, _status = run_node(user, token, node_run)
        return reply

    def keys(step, code):
        # The keys a step's run is handed, as Play's run of a Python node
        # resolves them (``node_exec.resolve_secrets``): the end of what it
        # printed is kept without them. The run marks them used, not this.
        if step.autk_data or step.engine == "javascript":
            return None
        return node_exec.resolve_secrets(code, db.session.get(User, user_id), touch=False)

    def read(step, input_ref, slot):
        # The value on one of the step's circles, for a dataset widget it
        # picks, read as the step's own run reads that input.
        user = db.session.get(User, user_id)
        node_run = node_exec.NodeRun(
            code="", node_type=step.node_type, node_id=step.node_id, input=input_ref,
            dataflow_id=project_id, node_name=step.label,
            input_slots=tuple(plan.spec.input_slots(step.node_id)) or None, started_by=started_by,
        )
        return node_exec.input_value(user, token, node_run, slot)

    def wrap(fn):
        def in_context():
            with app.app_context():
                return fn()
        return in_context

    started = time.perf_counter()
    counted = False
    try:
        runs_repo.update_run(run_id, status="running", started_at=datetime.now(timezone.utc))
        # What a pinned tile reads and what a scenario's context and outcomes
        # produce, saved whatever each node's own toggle says. Read in the
        # run, so a run that cannot read them ends failed, saying why.
        packages = TemplateGrammars.for_account(user_key)
        sources = saved_source_node_ids(spec, packages)
        for kind, payload in run_events(
            plan, execute, cancelled=cancelled, wrap=wrap, read=read, keys=keys, stored=stored,
        ):
            if kind == "step_started":
                runs_repo.update_step(
                    run_id, payload["nodeId"], status="running", started_at=_at(payload["startedAt"]),
                )
            elif kind == "step_finished":
                _record_step(run_id, plan.steps[payload["nodeId"]], payload, runtime_journal)
                output = payload.get("output") or {}
                step = plan.steps[payload["nodeId"]]
                step_reads = (payload.get("reply") or {}).get("reads")
                if output.get("path") and isinstance(step_reads, dict):
                    reads_by_output[str(output["path"])] = step_reads
                if records_outputs and payload["status"] == "ok" and records_output_on_save(
                    step.node, default_save, sources, packages,
                ):
                    warnings: list = []
                    try:
                        record_node_outputs(db.session.get(User, user_id), project_id, [OutputRef(
                            node_id=step.node_id,
                            filename=output.get("dataset") or output.get("path"),
                            data_type=output.get("dataType"),
                            # The name its play installed the output under.
                            node_name=step.label,
                        )], warnings=warnings)
                    except Exception:  # noqa: BLE001 - the run goes on; the output is just not recorded
                        log.exception("run %s could not record the output of %s", run_id, step.node_id)
                    if warnings:
                        # The output that could not be installed, as a save
                        # reports it, so the canvas warns as after a save.
                        runs_repo.update_step(run_id, step.node_id, install_warnings=json.dumps(warnings))
                        payload = {**payload, "installWarnings": warnings}
            elif kind == "run_finished":
                counted = True
                monitor_usage.record("run", ms=(time.perf_counter() - started) * 1000.0,
                                     failed=payload["status"] == "failed")
                # Before the record says it ended: whoever reads that end, the
                # tab that played it among them, may start the dataflow's next
                # run at once, while this thread still hands the end on.
                jobs.REGISTRY.let_go(run_id)
                runs_repo.update_run(
                    run_id, status=payload["status"], finished_at=datetime.now(timezone.utc),
                    ok_count=payload["ok"], failed_count=payload["failed"],
                    skipped_count=payload["skipped"], waiting_count=payload["waiting"],
                )
            yield kind, payload
    except Exception as exc:
        if not counted:
            monitor_usage.record("run", ms=(time.perf_counter() - started) * 1000.0, failed=True)
        # As at its end above, before the record says it failed.
        jobs.REGISTRY.let_go(run_id)
        runs_repo.update_run(
            run_id, status="failed", finished_at=datetime.now(timezone.utc),
            error=f"The run stopped: {type(exc).__name__}: {failure_text(exc, _token_taken_out(token))}",
        )
        raise
    finally:
        jobs.drop_cancel_flag(run_id)


def _moment(text) -> Optional[datetime]:
    """An ISO time, as :func:`_iso` writes one, as the naive UTC time the
    run tables hold; None for anything else."""
    if not isinstance(text, str) or not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def _record_step(run_id, step, payload, runtime_journal) -> None:
    output = payload.get("output") or {}
    reply = payload.get("reply") or {}
    installed = reply.get("installedDataset") if isinstance(reply.get("installedDataset"), dict) else {}
    # A step that answered with what the dataflow's runs kept ran nothing.
    reused = reply.get("reused") if isinstance(reply.get("reused"), dict) else {}
    fields = {
        "status": payload["status"],
        "finished_at": _at(payload.get("finishedAt")) or datetime.now(timezone.utc),
        "skip_reason": payload.get("skipReason"),
    }
    if payload.get("startedAt") is not None:
        fields["started_at"] = _at(payload["startedAt"])
    if payload.get("durationMs") is not None:
        fields["duration_ms"] = payload["durationMs"]
    # A node no installed package provides ends "ok" only with a kept output.
    answered = step.role == "run" or (step.role == "missing" and payload["status"] == "ok")
    if answered and payload["status"] in ("ok", "error", "cancelled"):
        fields.update(
            output_path=output.get("path") or None,
            output_type=output.get("dataType") or None,
            installed_dataset_id=installed.get("id"),
            code_sha256=runtime_journal.normalized_code_sha256(step.content),
            stdout_tail=payload.get("stdoutTail"),
            stderr_tail=payload.get("stderrTail"),
            missing_module=json.dumps(reply["missingModule"]) if reply.get("missingModule") else None,
            reused_made_at=_moment(reused.get("madeAt")),
            # What its run read (``node_exec._what_it_read``), which decides
            # who but its starter reads what it printed; null when not known.
            reads=json.dumps(reply["reads"]) if isinstance(reply.get("reads"), dict) else None,
        )
    elif step.role == "missing":
        # What the run says of it: no installed package provides its type.
        fields["stderr_tail"] = payload.get("stderrTail")
    runs_repo.update_step(run_id, step.node_id, **fields)


# ---------------------------------------------------------------------------
# Cancel, run again, and what a tab reports
# ---------------------------------------------------------------------------

def cancel_run(user, run_id: str) -> DataflowRun:
    """Stop *run_id* before its next node starts: a run *user* started, or
    any run of a dataflow *user* owns. The node already running finishes, and
    its output is kept for the next run (``runs/kept.py``), but one that still
    gets the files of a server's runs ends (``NodeRun.cancelled``)."""
    run = get_run(user, run_id)
    flag = jobs.existing_cancel_flag(run_id)
    if run.status not in ACTIVE_RUN_STATUSES or flag is None:
        raise RunError("This run is not going.", 409)
    flag.set()
    return run


def stop_runs() -> list:
    """Stop every run this process holds that is still going, as the user's
    Stop does (:func:`cancel_run`), and return their jobs; for a test rig's
    reset (``testing/routes.py``), which then waits for them. A test can end
    with its run going: the node it runs would hold the sandbox into the next
    test, and its steps would be written after the reset. A run stops before
    its next node; the nodes already running finish."""
    live = jobs.REGISTRY.live_jobs()
    for job in live:
        # Its flag, made as its run started (:func:`start_run`), or anew for a
        # run whose thread dropped it as it ends, which the reset then drops.
        jobs.cancel_flag(job.job_id).set()
    return live


def rerun(user, token: Optional[str], run_id: str, *, may_send: bool = False) -> DataflowRun:
    """Run what *run_id* ran again: the whole dataflow, the same node, or the
    same nodes. *may_send* is :func:`start_run`'s."""
    run = get_run(user, run_id)
    return start_run(
        user, token, run.project_id,
        target_node_id=run.target_node_id, target_node_ids=run.target_ids,
        trigger="rerun", rerun_of=run.id, may_send=may_send,
    )


def _reported(user, run: DataflowRun, step: DataflowRunStep, message: str) -> str | None:
    """What a tab said of *step*'s node, which it ran, as the step keeps it:
    its first ``TAIL_CHARS`` characters, holding none of the keys a Play of
    the node is handed in a form the redactor reads, its escapes and whole
    pieces read no further than that start and the longest form of a short
    key past it (``redaction.redact_head``, step 5.37). A node only
    the browser runs is handed none; one that waited for it runs through
    Play, which hands it the keys its code names, the code the dataflow
    holds when the tab reports (``node_exec.resolve_secrets``, which marks
    none used). When that code cannot be read, the dataflow or the node in
    it, nothing the tab said is kept."""
    from utk_curio.common import redaction

    keys = None
    if step.role != "browser":
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.execution import node_exec
        from utk_curio.backend.app.projects.models import Project
        from utk_curio.backend.app.projects.services import _owner_user_dir_key

        try:
            project = db.session.get(Project, run.project_id)
            spec = dataflow_docs.read(_owner_user_dir_key(project), run.project_id) if project is not None else None
        except Exception:  # noqa: BLE001 - the step still settles, keeping no text
            log.warning("run %s: the dataflow could not be read for node %s's report", run.id, step.node_id,
                        exc_info=True)
            spec = None
        nodes = ((spec or {}).get("dataflow") or {}).get("nodes") or []
        code = next((
            str(node.get("content") or "") for node in nodes
            if isinstance(node, dict) and node.get("id") == step.node_id
        ), None)
        if code is None:
            return None
        keys = node_exec.resolve_secrets(code, user, touch=False)
    return redaction.redact_head(str(message or ""), keys, runs_repo.TAIL_CHARS)


def report_browser_step(user, run_id: str, node_id: str, *, status: str, message: str = "") -> DataflowRun:
    """A tab of the run's starter ran a node only the browser can, or one
    that waited for it, and says how it went. Once nothing waits any more, the
    run has its outcome."""
    if status not in ("ok", "error"):
        raise RunError("status must be ok or error", 400)
    run = _own_run(user, run_id)
    if run.status in ACTIVE_RUN_STATUSES:
        # The server's part ends first; its outcome would overwrite a report.
        raise RunError("The run is still going; report once it has finished.", 409)
    step = next((s for s in run.steps if s.node_id == node_id), None)
    if step is None:
        raise RunError("This run has no such node.", 404)
    if step.role != "browser" and step.status != "waiting":
        raise RunError("Only a node the browser runs can be reported.", 409)
    runs_repo.update_step(
        run_id, node_id, status=status, finished_at=datetime.now(timezone.utc),
        stderr_tail=_reported(user, run, step, message) if status == "error" else None, skip_reason=None,
    )
    run = runs_repo.get_run(run_id)
    if run.status == "needs_canvas":
        waiting = sum(1 for s in run.steps if s.status == "waiting")
        failed = sum(1 for s in run.steps if s.status == "error")
        ok = sum(1 for s in run.steps if s.status == "ok")
        fields = {"waiting_count": waiting, "failed_count": failed, "ok_count": ok}
        if not waiting:
            fields["status"] = "failed" if failed else "succeeded"
        runs_repo.update_run(run_id, **fields)
    return runs_repo.get_run(run_id)

"""What runs on a plan's nodes now, as the server says: one rule for a Build &
validate and for a plan row's Solve, which the agents' listing, every refusal
and every pick read.

A Build & validate and a row's Solve are streams their backend process drives.
Each one's record on the plan's agent says when it began and in which start
(``shared_budgets.BOOT_ID``, one for every backend process of a start): one
begun in an earlier start, or longer ago than its bound, runs no more, and
holds nothing. A tab never weighs its own clock against the server's: it reads
the listing's ``buildRunning`` and ``validating``.

While a build runs on a plan, no Solve of the whole plan, no row's Solve and
no Solve this node of one of its nodes starts; while a Solve of the whole plan
runs on it, which writes and runs its nodes, no build of it, no row's Solve
and no Solve this node of one of them starts; while a row's Solve runs on a
node, no Build & validate or Solve of its whole plan and no Solve this node of
that node starts; while Solve this node runs on a node, no row's Solve of it
and no Build & validate or Solve of the whole plan that holds it starts. Each
refusal is a 409 that says why.

Two starts on one plan at once never both run. Each of the four reads one
rule (:func:`held_back`) before it claims, and again once it claimed, under
the dataflow's spec lock (:func:`claimed`): a Solve of the whole plan and
Solve this node claim their job first, and take it back on a refusal; a
build and a row's Solve mark themselves on the plan under that lock.
"""

from __future__ import annotations

import logging
import time as _time
from typing import Any, Callable

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.solve import budgets as agents_budgets
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.common import shared_budgets
from utk_curio.backend.app.projects import storage as projects_storage

log = logging.getLogger(__name__)

#: Why a Solve of the whole plan, a row's Solve or Solve this node does not
#: start while a build runs on the plan.
BUILD_RUNNING = "the plan is being built: Stop the build to Solve"
#: Why Solve this node does not start while a Solve of the whole plan runs.
BATCH_RUNNING = "the plan is being solved: Stop its Solve to Solve this node"
#: Why a row's Solve does not start while a Solve of the whole plan runs.
BATCH_RUNNING_ROW = "the plan is being solved: Stop its Solve to Solve its nodes"
#: Why a Build & validate does not start while a Solve of the whole plan runs.
BATCH_RUNNING_BUILD = "the plan is being solved: Stop its Solve to build it"
#: Why a Build & validate or a Solve of the whole plan does not start while a
#: row's Solve or Solve this node runs on one of the plan's nodes.
ROW_SOLVING = "a node of this plan is being solved: wait for its Solve to end"
#: Why a second Solve of a node does not start while one runs on it.
NODE_SOLVING = "this node is being solved: wait for its Solve to end"
#: Why a row's Solve, or a build's own validation, does not start while a
#: validation runs on the plan: one runs on a plan at a time.
VALIDATING = "a validation is already running for this attachment"

#: What a row's Solve stamps as who runs a validation (``validatingBy``); a
#: build's own validations stamp its mode, ``auto`` or ``step``.
BY_ROW = "node"


def this_start() -> str:
    """The boot id of the start this process belongs to."""
    return shared_budgets.BOOT_ID


def build_running(session: object) -> str | None:
    """The mode of the Build & validate running on the plan of *session* (a
    plan agent's ``builderSession``), or None when none runs: one whose start
    is older than ``SIMULATE_STALE_SECONDS``, or that an earlier start began
    (its ``simulateBootId`` is not this start's, or it has none), is gone."""
    if not isinstance(session, dict):
        return None
    since = float(session.get("simulatingSince") or 0)
    if not since or _time.time() - since >= agents_budgets.SIMULATE_STALE_SECONDS:
        return None
    if session.get("simulateBootId") != this_start():
        return None
    return str(session.get("simulateMode") or "auto")


def validation_running(session: object) -> bool:
    """Whether a validation of a node of the plan of *session* runs: a row's
    Solve, or a build's own validation. One older than
    ``VALIDATE_STALE_SECONDS``, or that an earlier start began, is gone."""
    if not isinstance(session, dict):
        return False
    since = float(session.get("validatingSince") or 0)
    if not since or _time.time() - since >= agents_budgets.VALIDATE_STALE_SECONDS:
        return False
    return session.get("validatingBootId") == this_start()


def row_solve_running(session: object) -> dict | None:
    """The plan row's Solve running on the plan of *session*, as the listing
    names it (``validating``): ``{"ref", "nodeId"}``, or None. A build's own
    validation is no row's Solve: the build holds the plan already."""
    if not isinstance(session, dict) or not validation_running(session) or session.get("validatingBy") != BY_ROW:
        return None
    return {"ref": session.get("validatingRef"), "nodeId": session.get("validatingNodeId")}


def _plan_sessions(spec: dict | None):
    for record in attachments.list_attachments(spec or {}):
        session = record.get("builderSession")
        if isinstance(session, dict):
            yield record, session


def build_over(spec: dict | None, node_id: str) -> bool:
    """Whether a Build & validate runs on a plan that holds the node *node_id*."""
    return any(
        node_id in (session.get("nodeIds") or {}).values() and build_running(session)
        for _record, session in _plan_sessions(spec)
    )


def _batch_job(user_key: str, project_id: str, attachment_id: object):
    """The job of the Solve of the whole plan that runs on the plan of the
    agent *attachment_id* of the dataflow *project_id*: its live
    ``solve-batch`` job in this process, which runs the dataflow's Solves;
    None while none runs."""
    job = agent_jobs.live_job(user_key, project_id, str(attachment_id or ""))
    return job if job is not None and getattr(job, "kind", None) == "solve-batch" else None


def batch_running(user_key: str, project_id: str, attachment_id: object) -> bool:
    """Whether a Solve of the whole plan runs on the plan of the agent
    *attachment_id* of the dataflow *project_id* (:func:`_batch_job`)."""
    return _batch_job(user_key, project_id, attachment_id) is not None


def batch_job_over(user_key: str, project_id: str, spec: dict | None, node_id: str):
    """The job of a Solve of the whole plan that runs on a plan of the
    dataflow *project_id*, whose spec is *spec*, that holds the node
    *node_id* (:func:`_batch_job`), or None."""
    for record, session in _plan_sessions(spec):
        if node_id in (session.get("nodeIds") or {}).values():
            job = _batch_job(user_key, project_id, record.get("attachmentId"))
            if job is not None:
                return job
    return None


def batch_over(user_key: str, project_id: str, spec: dict | None, node_id: str) -> bool:
    """Whether a Solve of the whole plan runs on a plan of the dataflow
    *project_id* that holds the node *node_id* (:func:`batch_job_over`)."""
    return batch_job_over(user_key, project_id, spec, node_id) is not None


def row_solve_over(spec: dict | None, node_id: str) -> bool:
    """Whether a plan row's Solve runs on the node *node_id*."""
    return any(
        (row_solve_running(session) or {}).get("nodeId") == node_id
        for _record, session in _plan_sessions(spec)
    )


def solve_this_node_over_plan(user_key: str, project_id: str, spec: dict | None, session: object) -> bool:
    """Whether Solve this node runs on a node of the plan of *session* (a plan
    agent's ``builderSession``) in the dataflow *project_id*:
    :func:`solve_this_node_over` of any of its nodes."""
    node_ids = ((session if isinstance(session, dict) else {}).get("nodeIds") or {}).values()
    return any(solve_this_node_over(user_key, project_id, spec, node_id) for node_id in node_ids if node_id)


def solve_this_node_job(user_key: str, project_id: str, spec: dict | None, node_id: str):
    """The job of Solve this node on the node *node_id* of the dataflow
    *project_id*, whose spec is *spec*: a live ``solve-node`` job of an agent
    attached to it, in this process, which runs the dataflow's Solves; None
    while none runs."""
    for record in attachments.list_attachments(spec or {}):
        target = record.get("target") or {}
        if target.get("kind") != "node" or target.get("targetId") != node_id:
            continue
        job = agent_jobs.live_job(user_key, project_id, str(record.get("attachmentId") or ""))
        if job is not None and getattr(job, "kind", None) == "solve-node":
            return job
    return None


def solve_this_node_over(user_key: str, project_id: str, spec: dict | None, node_id: str) -> bool:
    """Whether Solve this node runs on the node *node_id* of the dataflow
    *project_id* (:func:`solve_this_node_job`)."""
    return solve_this_node_job(user_key, project_id, spec, node_id) is not None


#: The four starts on a plan's nodes (:func:`held_back`): a Solve of the whole
#: plan, a Build & validate, a plan row's Solve and Solve this node.
BATCH, BUILD, ROW, NODE = "batch", "build", "row", "node"


def held_back(work: str, user_key: str, project_id: str, spec: dict | None, attachment_id: str,
              node_id: str | None = None) -> str | None:
    """What holds the start *work* back on a plan of the dataflow
    *project_id*, whose spec is *spec*, now, as the words of its 409, or
    None: the one rule every start reads, before it claims and again once it
    claimed (:func:`claimed`). *work* is :data:`BATCH`, a Solve of the whole
    plan of the agent *attachment_id*; :data:`BUILD`, its Build & validate;
    :data:`ROW`, its row's Solve of the node *node_id*; or :data:`NODE`,
    Solve this node of *node_id* from the agent *attachment_id* on it. Each
    is held back by the other three running on the plan's nodes, and a row's
    Solve by any validation running on its plan too, one at a time (another
    row's Solve); a second start of its own kind is refused by its own record
    or job."""
    if work == NODE:
        if build_over(spec, node_id):
            return BUILD_RUNNING
        if batch_over(user_key, project_id, spec, node_id):
            return BATCH_RUNNING
        return NODE_SOLVING if row_solve_over(spec, node_id) else None
    session = (attachments.get_attachment(spec or {}, attachment_id) or {}).get("builderSession") or {}
    if work == ROW:
        if build_running(session):
            return BUILD_RUNNING
        if batch_over(user_key, project_id, spec, node_id):
            return BATCH_RUNNING_ROW
        if solve_this_node_over(user_key, project_id, spec, node_id):
            return NODE_SOLVING
        return VALIDATING if validation_running(session) else None
    if work == BATCH and build_running(session):
        return BUILD_RUNNING
    if row_solve_running(session) or solve_this_node_over_plan(user_key, project_id, spec, session):
        return ROW_SOLVING
    if work == BUILD and batch_running(user_key, project_id, attachment_id):
        return BATCH_RUNNING_BUILD
    return None


def _taken_back(job) -> None:
    """Take back *job*, claimed for a start that does not run. It is taken
    back even when its place cannot be given back, as a full disk fails it
    (``agent_jobs.release_job``), which is logged, so the start's own
    refusal or failure is what its caller hears."""
    try:
        agent_jobs.release_job(job)
    except Exception:  # taken back all the same; the start says why it did not run
        log.error("A refused start's job %s was taken back, and its place could not be given back",
                  getattr(job, "job_id", ""), exc_info=True)


def claimed(work: str, user_key: str, project_id: str, attachment_id: str, *, node_id: str | None = None,
            claim: Callable[[], Any] | None = None, mark: Callable[[dict], None] | None = None) -> Any:
    """Start *work* on a plan: claim it, then check every other hold on the
    plan (:func:`held_back`) against the dataflow as it is now, under its
    spec lock, and refuse it (409, in the hold's words) when one holds it.
    Every start goes through here, so of two starts at once one runs and the
    other is refused, whichever claimed first. *claim* registers a start's
    job before the lock (a Solve of the whole plan, Solve this node), and
    the job is taken back there on a refusal, once, as if it never was
    (:func:`_taken_back`); *mark* writes a start's record of itself on the
    plan under the lock, once nothing holds it (a build, a row's Solve, and
    the whole-plan Solve's phase), with the dataflow as it is now. Returns
    what *claim* returned."""
    job = claim() if claim is not None else None
    try:
        with projects_storage.spec_write_lock(user_key, project_id):
            spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
            held = held_back(work, user_key, project_id, spec, attachment_id, node_id)
            if held is not None:
                taken, job = job, None
                if taken is not None:
                    _taken_back(taken)
                raise AgentServiceError(held, 409)
            if mark is not None:
                mark(spec)
    except BaseException:
        if job is not None:
            _taken_back(job)
        raise
    return job

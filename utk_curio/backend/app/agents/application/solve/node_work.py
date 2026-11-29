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

Two starts on one plan at once never both run. A Solve of the whole plan
claims its job, then checks again, under the dataflow's spec lock, that no
build and no row's Solve marked itself in flight first, taking its job back
when one did; a build and a row's Solve mark themselves under that lock, and
refuse themselves there over a claimed job.
"""

from __future__ import annotations

import time as _time

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application.solve import budgets as agents_budgets
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.common import shared_budgets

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


def batch_running(user_key: str, attachment_id: object) -> bool:
    """Whether a Solve of the whole plan runs on the plan of the agent
    *attachment_id*: its live ``solve-batch`` job in this process, which runs
    the dataflow's Solves."""
    job = agent_jobs.live_job(user_key, str(attachment_id or ""))
    return job is not None and getattr(job, "kind", None) == "solve-batch"


def batch_over(user_key: str, spec: dict | None, node_id: str) -> bool:
    """Whether a Solve of the whole plan runs on a plan that holds the node
    *node_id* (:func:`batch_running`)."""
    return any(
        node_id in (session.get("nodeIds") or {}).values() and batch_running(user_key, record.get("attachmentId"))
        for record, session in _plan_sessions(spec)
    )


def row_solve_over(spec: dict | None, node_id: str) -> bool:
    """Whether a plan row's Solve runs on the node *node_id*."""
    return any(
        (row_solve_running(session) or {}).get("nodeId") == node_id
        for _record, session in _plan_sessions(spec)
    )


def solve_this_node_over_plan(user_key: str, spec: dict | None, session: object) -> bool:
    """Whether Solve this node runs on a node of the plan of *session* (a plan
    agent's ``builderSession``): :func:`solve_this_node_over` of any of its
    nodes."""
    node_ids = ((session if isinstance(session, dict) else {}).get("nodeIds") or {}).values()
    return any(solve_this_node_over(user_key, spec, node_id) for node_id in node_ids if node_id)


def solve_this_node_over(user_key: str, spec: dict | None, node_id: str) -> bool:
    """Whether Solve this node runs on the node *node_id*: a live ``solve-node``
    job of an agent attached to it, in this process, which runs the dataflow's
    Solves."""
    for record in attachments.list_attachments(spec or {}):
        target = record.get("target") or {}
        if target.get("kind") != "node" or target.get("targetId") != node_id:
            continue
        job = agent_jobs.live_job(user_key, str(record.get("attachmentId") or ""))
        if job is not None and getattr(job, "kind", None) == "solve-node":
            return True
    return False

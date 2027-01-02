"""Run one node from chat: the stream and its events.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextlib
import queue as _queue
import threading
import time as _time
import uuid

from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain.counts import count_label
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.solve import budgets as agents_budgets
from utk_curio.backend.app.agents.application.solve import validate as agents_validate
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.application.turns import roster as agents_roster
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.execution import node_names


def _validate_node_inline(
    user_key: str, project_id: str, attachment_id: str, config: ProviderConfig,
    ref: str, exec_fn, *, by: str = "auto", stopped=None,
):
    """The 67-7 validation loop, driven inline by the simulator: its ``done``
    payload is consumed (transformed into an ``action_result``), everything
    else re-yields verbatim. *by* is the build's mode, ``auto`` or ``step``:
    the build's own validation, which no build running on the plan holds
    back. *stopped*, the build's Stop, is asked between the node's rounds
    and after a last one that failed."""
    yield from agents_validate.validate_node_stream(
        user_key, project_id, attachment_id, config, ref=ref, exec_fn=exec_fn, by=by, stopped=stopped,
    )


def run_node_stream(
    user_key: str,
    project_id: str,
    attachment_id: str,
    *,
    ref: str | None = None,
    node_id: str | None = None,
    exec_fn=None,
):
    """Run the dataflow THROUGH one node (memo dev/71): the 67-7 runner
    WITHOUT a candidate — the SAVED content executes through its upstream
    chain, every execution journals as a REAL run (``validation: false``), and
    the outcome (outputs, schema metadata, logs, warnings, errors) lands in
    the runtime journal where the Node Builder, debug agent, and explainer
    read it (67-2 ``node.runtime.read``). The saved spec is never mutated.

    Streams ``run_started`` → ``node_executed`` per upstream execution, and
    ``node_download`` while what a node reads downloads on its first use →
    ``done {ok, nodes, blocker, error}``; a result card joins the transcript.
    """

    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    record = agents_spec_reads._record_or_404(spec, attachment_id)
    session = record.get("builderSession") or {}
    if ref and not node_id:
        node_id = (session.get("nodeIds") or {}).get(ref)
        if not node_id:
            raise AgentServiceError(f"ref {ref!r} has no created node yet", 409)
    if not node_id:
        raise AgentServiceError("a ref or nodeId is required", 422)
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None:
        raise AgentServiceError(f"node {node_id!r} not found in the saved spec", 404)
    now = _time.time()
    if session.get("runningSince") and now - float(session.get("runningSince") or 0) < agents_budgets.VALIDATE_STALE_SECONDS:
        raise AgentServiceError("a run is already in progress for this attachment", 409)
    session["runningSince"] = now
    record["builderSession"] = session
    dataflow_docs.write(user_key, project_id, spec, agents_spec_reads._agent_actor(user_key, spec, attachment_id, "run"))
    session_id = record.get("sessionId")
    return _run_node_events(
        user_key, project_id, attachment_id, spec, node, session_id, exec_fn
    )


def _slice_nodes(spec: dict, node_id: str) -> list[dict]:
    """The nodes a run through *node_id* runs: the node and every node it
    reads from (``run_plan.ancestors``, as the runner takes them). A node of
    another branch of the dataflow does not run, so nothing only it reads is
    looked up for the run."""
    from utk_curio.backend.app.execution.run_plan import ancestors

    dataflow = spec.get("dataflow") or {}
    wanted = ancestors(node_id, [e for e in dataflow.get("edges") or [] if isinstance(e, dict)])
    return [n for n in dataflow.get("nodes") or [] if isinstance(n, dict) and n.get("id") in wanted]


def _run_inputs(user_key: str, project_id: str, spec: dict, node_id: str) -> dict:
    """What a Run node hands the runner beside the node and its datasets, as
    keywords of ``runner.run_through_node``: resolved in the request context
    the stream carries, before the worker thread starts, for the slice the
    run goes through (:func:`_slice_nodes`)."""
    from utk_curio.backend.app.discovery.application.exec_collections import (
        resolve_spec_collections,
    )
    from utk_curio.backend.app.execution import run_starter, run_tiles
    from utk_curio.backend.app.execution.node_exec import exec_user_key

    # The models are looked up on the worker thread, so it gets the account
    # too, and the token its artifacts are tagged with. An untagged artifact
    # is readable by any signed-in session.
    acting_user = agents_spec_reads._acting_user()
    artifact_session = agents_spec_reads._acting_token()
    # Under the runner's key, as Play's: what the run derives goes to the
    # media folder of whoever asked, and the dataflow's collections are
    # read from the store that holds them. *user_key* is the dataflow's
    # store, which for an editor is the owner's.
    collections, media_dir = resolve_spec_collections(
        {"dataflow": {"nodes": _slice_nodes(spec, node_id)}}, exec_user_key(acting_user) or user_key,
        user=acting_user, dataflow_id=project_id,
    )
    return {
        "session_id": artifact_session,
        "acting_user": acting_user,
        "collections": collections,
        "media_dir": media_dir,
        # The photos whose map tiles a node's code asks for are looked up on
        # that thread too, and their downloads are of whoever asked.
        "photos": run_tiles.photos_for(acting_user, project_id, run_starter.of(acting_user)).carried(),
        # The dataflow's template roster, which Solve's runs classify its
        # nodes by: without it, a node of a package the dataflow's store
        # holds and the catalog does not read as one with no code to run.
        "templates": agents_roster._roster_templates(user_key, project_id),
    }


def _dataset_look_up(project_id: str, acting_user, nodes: list[dict]):
    """The lookup of the paths of the Data Catalog datasets the run reads,
    and of how ``curio_load_data`` reads a layer group, as Play and Solve's
    runs resolve them: over each node's code of *nodes* as the run writes
    it, so the id a Data widget holds counts (``node_run_code``), as
    *acting_user*, the account the request took. A dataset whose file
    failed to download fails the node that reads it with the download's
    reason, as Play's run does.

    It runs on the run's own thread, where a download of one says how far it
    has come to ``told(fields)``, then that it is over, in the fields a
    run's event says (``left_out_files.progress_fields``): the app's context
    and the visitor the request serves are taken here, for that thread. It
    gives ``run_through_node``'s ``dataset_paths``, ``dataset_formats`` and
    ``dataset_problems``."""
    from utk_curio.backend.app.common import job_registry
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.execution.code_references import node_run_code
    from utk_curio.backend.app.projects import visitor_copies

    codes = [node_run_code(n) for n in nodes]

    def look_up(told) -> dict:
        formats: dict = {}
        problems: dict = {}

        def report(progress) -> None:
            told(left_out_files.progress_fields(progress))

        with left_out_files.reporting(report), left_out_files.downloading():
            paths = agents_grounding._exec_dataset_paths(
                project_id, *codes, formats=formats, unavailable=problems, user=acting_user,
            )
        return {
            "dataset_paths": paths or None,
            "dataset_formats": formats or None,
            "dataset_problems": problems or None,
        }

    return job_registry.in_app_context(visitor_copies.carrying(look_up))


def _run_node_events(
    user_key: str,
    project_id: str,
    attachment_id: str,
    spec: dict,
    node: dict,
    session_id,
    exec_fn,
):
    """The run-node body: a threaded runner drains a queue so upstream
    executions stream live (the dev/63 pattern), and so does how far each
    download on first use of what the run reads has come (``node_download``,
    an empty message once that node's downloads are over), the datasets'
    looked up on the runner's thread, as a Solve's round looks them up; the
    finally clears the in-flight guard on every exit, disconnect included."""

    from utk_curio.backend.app.execution import runner

    node_id = node.get("id")
    execution_id = uuid.uuid4().hex
    try:
        yield "run_started", {"nodeId": node_id, "executionId": execution_id}
        progress_queue: _queue.Queue = _queue.Queue()
        inputs = _run_inputs(user_key, project_id, spec, node_id)
        look_up = _dataset_look_up(project_id, inputs["acting_user"], _slice_nodes(spec, node_id))

        def _run():
            try:
                datasets = look_up(lambda fields: progress_queue.put(("download", node_id, fields)))
                report = runner.run_through_node(
                    user_key, project_id, spec, node_id,
                    candidate_content=None,
                    exec_fn=exec_fn,
                    as_validation=False,  # a REAL run, journaled as one
                    progress=lambda nid, i, total: progress_queue.put(
                        ("progress", nid, i, total)
                    ),
                    # How far each download on first use of a model's weights
                    # a node of the slice loads has come.
                    downloads=lambda nid, fields: progress_queue.put(("download", nid, fields)),
                    **inputs,
                    **datasets,
                )
            except Exception as exc:  # the runner must never kill the stream
                said = kept_text.kept(exc, None, 300)
                report = {
                    "ok": False, "target": node_id, "order": [], "nodes": {},
                    "blocker": None, "infrastructure": said, "error": f"run failed: {said}",
                }
            except BaseException as exc:
                # What no Exception handler takes, such as the refusal of a
                # test's network guard, ended this thread with nothing handed
                # over, and the stream below waited for it for ever. It goes
                # to the stream, which raises it where it waits.
                progress_queue.put(("raised", exc))
                raise
            progress_queue.put(("done", report))

        thread = threading.Thread(target=sink_keys.carrying(_run))
        thread.start()
        report: dict = {}
        while True:
            item = progress_queue.get()
            if item[0] == "progress":
                _, nid, index, total = item
                yield "node_executed", {"nodeId": nid, "index": index, "total": total}
                continue
            if item[0] == "download":
                _, nid, fields = item
                yield "node_download", {"nodeId": nid, **fields}
                continue
            if item[0] == "raised":
                thread.join(timeout=5)
                raise item[1]
            report = item[1]
            break
        thread.join(timeout=5)
        target_record = (report.get("nodes") or {}).get(node_id) or {}
        label = labels.node_label(node, templates=node_names.template_labels(user_key, project_id)) or node_id
        if isinstance(session_id, str):
            if report.get("ok"):
                lines = [
                    f"{label} · ok",
                    f"output: {(target_record.get('output') or {}).get('dataType') or '?'}",
                    f"{count_label(len(report.get('order') or []), 'node')} in the chain",
                ]
                if target_record.get("stderrTail"):
                    lines.append("warnings captured: see node.runtime.read")
                text = f"Ran through {label!r}: ok."
            elif report.get("browserInput"):
                # Nothing ran, so nothing failed.
                lines = [f"{label} · not run", report["error"]]
                text = f"Did not run {label!r}: {report['error']}."
            else:
                blocker = report.get("blocker")
                failed_record = (report.get("nodes") or {}).get(blocker) or {}
                # Each line kept by the one rule for a kept text (``kept_text.kept``).
                lines = [
                    f"{label} · failed",
                    kept_text.kept(report.get("error"), None, 300),
                ]
                tail = failed_record.get("stderrTail") or ""
                if tail:
                    lines.append(kept_text.kept(tail, None, 300, end=True))
                text = f"Ran through {label!r}: FAILED ({report.get('error')})."
            sessions.append_turns(
                user_key, project_id, session_id, attachment_id,
                [sessions.make_turn(
                    "agent", text,
                    content=[{
                        "type": "card", "kind": "result",
                        "title": "Run through node", "lines": lines[:10],
                    }],
                )],
            )
        yield "done", {
            "nodeId": node_id,
            "executionId": execution_id,
            "ok": bool(report.get("ok")),
            "order": report.get("order") or [],
            "nodes": report.get("nodes") or {},
            "blocker": report.get("blocker"),
            "error": report.get("error"),
        }
    finally:
        # Disconnect-safe: the in-flight guard never wedges the attachment.
        with contextlib.suppress(Exception):
            cleanup_spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
            cleanup_record = agents_spec_reads._record_or_404(cleanup_spec, attachment_id)
            cleanup_session = cleanup_record.get("builderSession") or {}
            if cleanup_session.pop("runningSince", None) is not None:
                cleanup_record["builderSession"] = cleanup_session
                dataflow_docs.write(
                    user_key, project_id, cleanup_spec,
                    agents_spec_reads._agent_actor(user_key, cleanup_spec, attachment_id, "run"),
                )

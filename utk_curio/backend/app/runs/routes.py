"""Flask blueprint for dataflow runs on the server. Every route requires sign-in.
A dataflow's owner and the editors the owner invited each run it. The owner
lists, follows and cancels every run of her dataflow, each naming who started
it; an editor, the runs he started. Only a run's starter reports its browser
steps."""
from __future__ import annotations

import json

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from utk_curio.backend.app.collaboration import roles
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.runs import service
from utk_curio.backend.app.runs.service import RunError
from utk_curio.backend.app.users.dependencies import get_current_token, require_auth

runs_bp = Blueprint("runs_api", __name__)
# Every JSON answer without a saved key, a leaf at a time (``sink_keys``).
runs_bp.after_request(sink_keys.scrubbed_response)


def _error(exc: RunError):
    return jsonify({"error": str(exc), **exc.extra}), exc.status


def _kind(value):
    """``?kind=all`` is whole-dataflow runs, ``node`` runs of one or several nodes."""
    return {"all": True, "node": False}.get(value)


def _paging():
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 200))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError as exc:
        raise RunError("limit and offset must be whole numbers", 400) from exc
    return limit, offset


@runs_bp.route("/api/projects/<project_id>/runs", methods=["POST"])
@require_auth
def start_run(project_id: str):
    """Start a run. ``"send": false`` is a run that has no server take new runs,
    as the page says of one that it starts by itself after an agent's change."""
    from utk_curio.backend.app.execution.node_exec import keeps_sending

    body = request.get_json(silent=True) or {}
    target = body.get("target")
    targets = body.get("targets")
    reuse = body.get("reuse")
    if target is not None and not isinstance(target, str):
        return jsonify({"error": "'target' must be a node id"}), 400
    if targets is not None and (
        not isinstance(targets, list) or not targets
        or not all(isinstance(node_id, str) and node_id for node_id in targets)
    ):
        return jsonify({"error": "'targets' must list node ids"}), 400
    if target is not None and targets is not None:
        return jsonify({"error": "Send 'target' or 'targets', not both"}), 400
    if reuse is not None and not isinstance(reuse, dict):
        return jsonify({"error": "'reuse' must map node ids to outputs"}), 400
    try:
        run = service.start_run(
            g.user, get_current_token(), project_id,
            target_node_id=target or None, target_node_ids=targets, reuse=reuse,
            fresh=body.get("fresh") is True, may_send=True, send=keeps_sending(body),
        )
    except RunError as exc:
        return _error(exc)
    if not request.headers.get("Origin"):
        # A program started it: a page sends its address, and follows the run it
        # starts. The account's open canvases of the dataflow follow this one.
        roles.tell_editors(project_id, "run_started", {
            "projectId": project_id, "runId": run.id, "userId": g.user.id,
        })
    return jsonify(service.run_payload(run, steps=True)), 202


@runs_bp.route("/api/projects/<project_id>/runs", methods=["GET"])
@require_auth
def list_project_runs(project_id: str):
    """The dataflow's runs: every account's for its owner, an editor's own
    for him; ``?mine=1`` keeps the caller's own."""
    try:
        limit, offset = _paging()
        runs = service.list_project_runs(
            g.user, project_id, whole_dataflow=_kind(request.args.get("kind")),
            limit=limit, offset=offset, mine=request.args.get("mine") in ("1", "true"),
        )
    except RunError as exc:
        return _error(exc)
    return jsonify({"runs": [service.run_payload(run) for run in runs]})


@runs_bp.route("/api/runs", methods=["GET"])
@require_auth
def list_runs():
    try:
        limit, offset = _paging()
        runs = service.list_user_runs(
            g.user, status=request.args.get("status") or None,
            whole_dataflow=_kind(request.args.get("kind")), limit=limit, offset=offset,
        )
    except RunError as exc:
        return _error(exc)
    return jsonify({"runs": [service.run_payload(run) for run in runs]})


@runs_bp.route("/api/runs/<run_id>", methods=["GET"])
@require_auth
def get_run(run_id: str):
    try:
        run = service.get_run(g.user, run_id)
    except RunError as exc:
        return _error(exc)
    current = service.current_code_hashes(run.project_id)
    # What a step printed, for its starter, or for the owner when she may read
    # every dataset it read (``execution/run_text.py``).
    return jsonify(service.run_payload(run, steps=True, current=current, reader=g.user))


@runs_bp.route("/api/runs/<run_id>/stream", methods=["GET"])
@require_auth
def stream_run(run_id: str):
    """SSE: a ``run`` event with the run as it stands, then its events, replayed
    and then followed while it goes. Closing the stream only stops following.
    A step's printed text reaches the caller as the run's record does."""
    try:
        run = service.get_run(g.user, run_id)
    except RunError as exc:
        return _error(exc)
    head = service.run_payload(run, steps=True, reader=g.user)
    events = service.follow(run, reader=g.user)

    def _sse():
        yield f"event: run\ndata: {json.dumps(head)}\n\n"
        for kind, payload in events:
            yield f"event: {kind}\ndata: {json.dumps(payload, default=str)}\n\n"

    return Response(
        stream_with_context(_sse()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@runs_bp.route("/api/runs/<run_id>/cancel", methods=["POST"])
@require_auth
def cancel_run(run_id: str):
    try:
        run = service.cancel_run(g.user, run_id)
    except RunError as exc:
        return _error(exc)
    return jsonify(service.run_payload(run)), 202


@runs_bp.route("/api/runs/<run_id>/rerun", methods=["POST"])
@require_auth
def rerun(run_id: str):
    try:
        run = service.rerun(g.user, get_current_token(), run_id, may_send=True)
    except RunError as exc:
        return _error(exc)
    return jsonify(service.run_payload(run, steps=True)), 202


@runs_bp.route("/api/runs/<run_id>/steps/<node_id>", methods=["POST"])
@require_auth
def report_step(run_id: str, node_id: str):
    """A tab reports a node only the browser runs: ``{status, message?}``.
    The step keeps the message's start (``service.report_browser_step``)."""
    body = request.get_json(silent=True) or {}
    try:
        run = service.report_browser_step(
            g.user, run_id, node_id,
            status=body.get("status"), message=str(body.get("message") or ""),
        )
    except RunError as exc:
        return _error(exc)
    return jsonify(service.run_payload(run, steps=True))

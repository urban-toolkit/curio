"""An install an agent asked for, applied or dismissed (memo dev/41); an agent's change, undone.

Presentation layer of the agents package (memo dev/142, B4-1; re-derived on enh/agent-catalog): the handlers
of ``routes.py`` by resource, registered on the one ``agents_bp`` from ``routes/common.py``.

An install a proposal makes changes the account of the dataflow's owner, so
an editor the owner invited neither applies nor dismisses one: it waits for
the owner's review (``application/editors.py``). An agent's change to the
dataflow landed already; its Undo is the caller's own change.
"""

from __future__ import annotations

from flask import g
from flask import jsonify
from flask import request

from utk_curio.backend.app.agents import service as agents_services
from utk_curio.backend.app.agents.routes.common import Dataflow
from utk_curio.backend.app.agents.routes.common import _dataflow
from utk_curio.backend.app.agents.routes.common import _error
from utk_curio.backend.app.agents.routes.common import _svc_error
from utk_curio.backend.app.agents.routes.common import agents_bp
from utk_curio.backend.app.agents.service import AgentServiceError
from utk_curio.backend.app.projects import repositories as projects_repo
from utk_curio.backend.app.users.dependencies import require_auth


def _owners_install(flow: Dataflow, attachment_id: str, proposal_id: str) -> None:
    """Refuse an editor's review of an install, which is the owner's."""
    if not flow.editor:
        return
    refusal = agents_services.install_refusal(
        flow.key, flow.project_id, attachment_id, proposal_id, flow.owner_name,
    )
    if refusal:
        raise AgentServiceError(refusal, 403)


@agents_bp.route(
    "/projects/<project_id>/attachments/<attachment_id>/proposals/<proposal_id>/apply",
    methods=["POST"],
)
@require_auth
def apply_proposal(project_id: str, attachment_id: str, proposal_id: str):
    """Apply a pending install the person reviewed (memo dev/41): the only
    path that runs an install an agent asked for.

    Explicit, authenticated, revision-safe: a drifted install returns a 409
    and marks the proposal stale. Consumes no quota. An install waits for the
    dataflow owner's own Apply."""
    try:
        flow = _dataflow(project_id)
        _owners_install(flow, attachment_id, proposal_id)
        payload = agents_services.apply_proposal(
            flow.key, flow.project_id, attachment_id, proposal_id
        )
    except projects_repo.NotFoundError:
        return _error("project not found", 404)
    except AgentServiceError as exc:
        return _svc_error(exc)
    return jsonify(payload), 200


@agents_bp.route(
    "/projects/<project_id>/attachments/<attachment_id>/proposals/<proposal_id>",
    methods=["DELETE"],
)
@require_auth
def dismiss_proposal(project_id: str, attachment_id: str, proposal_id: str):
    """Dismiss a pending install without applying it. An install waits for
    the dataflow owner's own review."""
    try:
        flow = _dataflow(project_id)
        _owners_install(flow, attachment_id, proposal_id)
        payload = agents_services.dismiss_proposal(
            flow.key, flow.project_id, attachment_id, proposal_id
        )
    except projects_repo.NotFoundError:
        return _error("project not found", 404)
    except AgentServiceError as exc:
        return _svc_error(exc)
    return jsonify(payload), 200


@agents_bp.route(
    "/projects/<project_id>/attachments/<attachment_id>/changes/<change_id>/undo",
    methods=["POST"],
)
@require_auth
def undo_change(project_id: str, attachment_id: str, change_id: str):
    """Undo a change the attachment's agent made, as the caller's own change,
    by its kind (``proposals/changes.py``): a node's code gets its before
    back, a new node goes with its connections, settings get their old
    values back, a plan puts back the version before it. A 409 says who
    changed it after, when someone did: then nothing is undone. The answer
    carries the canvas mutations a canvas no doc binds takes. A plan whose
    nodes people typed into since it landed is not undone: the answer says
    who typed where (``typed``), the change still applied, until the body
    asks to undo it anyway (``{"anyway": true}``). The fixes of a network go
    one at a time, by their number (``{"fix": 3}``), or all of them."""
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    fix = body.get("fix")
    if "fix" in body and (not isinstance(fix, int) or isinstance(fix, bool)):
        return _error("fix is the number of one of the change's fixes", 400)
    try:
        flow = _dataflow(project_id)
        payload = agents_services.undo_change(
            flow.key, flow.project_id, attachment_id, change_id, g.user, anyway=body.get("anyway") is True, fix=fix
        )
    except projects_repo.NotFoundError:
        return _error("project not found", 404)
    except AgentServiceError as exc:
        return _svc_error(exc)
    return jsonify(payload), 200

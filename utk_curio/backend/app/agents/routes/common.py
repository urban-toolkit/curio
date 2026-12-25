"""What every agents route shares: the blueprint, the one error mapping, the shared helpers.

Presentation layer of the agents package (memo dev/142, B4-1; re-derived on enh/agent-catalog): the handlers
of ``routes.py`` by resource, bodies verbatim, registered on the one ``agents_bp`` from ``routes/common.py``.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from flask import Blueprint
from flask import g
from flask import jsonify

from utk_curio.backend.app.agents import service as agents_services
from utk_curio.backend.app.agents.infrastructure.provider_config import ProviderConfigError
from utk_curio.backend.app.agents.service import AgentServiceError
from utk_curio.backend.app.agents.infrastructure import provider_config as agents_provider_config
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.projects import access
from utk_curio.backend.app.projects import visitor_copies
from utk_curio.backend.app.projects.models import Project
from utk_curio.backend.app.projects.repositories import NotFoundError
from utk_curio.backend.app.projects.services import _owner_user_dir_key
from utk_curio.backend.extensions import db


agents_bp = Blueprint("agents_api", __name__, url_prefix="/api/agents")
# Every JSON answer without a saved key, a leaf at a time (``sink_keys``).
agents_bp.after_request(sink_keys.scrubbed_response)


def _error(message: str, status: int = 400):
    return jsonify({"error": message}), status


@dataclass(frozen=True)
class Dataflow:
    """The dataflow a request's agents work on, and who drives them."""

    #: The dataflow the agents work on: the one the route names, or a hosted
    #: guest's own copy of it (``projects/visitor_copies.py``).
    project_id: str
    #: Its owner's storage key: where the dataflow, its attachments and their
    #: chats are kept, and whose models, settings and skills its agents run on.
    key: str
    #: ``owner`` or ``editor`` (``access.agents_role``).
    role: str
    #: Its owner by name, as what waits for the owner says.
    owner_name: str
    #: Whether a guest drives them on their own, for the LLM configuration
    #: that answers.
    guest: bool
    #: Whether the agents' work may write :attr:`project_id`. Not while it is
    #: the dataflow a hosted guest's own copy will copy, before the copy is
    #: made: the guest's agents have not written it, and nothing the guest
    #: asks does. A route that only reads reads it as any backend process
    #: reads a dataflow it does not own (``dataflow_docs.read``), on the
    #: process the copy's own id names, where the guest's page sends it.
    writable: bool = True

    @property
    def editor(self) -> bool:
        """An editor the owner invited drives the agents."""
        return self.role == access.EDITOR


#: What a hosted guest is told whose agents have no copy of the dataflow to
#: work on, as when it cannot be written now.
NOT_COPIED = "Your own copy of this dataflow could not be made; try again in a moment."


def _dataflow(project_id: str, *, make: bool = True) -> Dataflow:
    """The dataflow *project_id* names, for the request's account to drive
    its agents: its owner, or an editor the owner invited
    (``access.agents_role``), and a hosted guest on a dataflow every guest
    opens, one of Curio's (``visitor_copies.every_guest_opens``).
    Anyone else is refused with a 403, a hosted guest on another account's
    dataflow among them, and a dataflow that does not exist is not found. A
    hosted guest's agents work on its own copy of the dataflow, the guests'
    account's, made when
    *make* and there is none: a route that writes makes it, and is refused
    where it cannot be made; one that only
    reads does not, and reads the dataflow itself, which it may not write
    (:attr:`Dataflow.writable`). A hosted guest's own new dataflow, which has
    no row, is its own (``visitor_copies.own_new``), and not found for anyone
    else."""
    project = db.session.get(Project, project_id)
    if project is None:
        project = visitor_copies.own_new(g.user, project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found")
        return _driven(project, access.OWNER, guest=True)
    if visitor_copies.copies_for(g.user) and visitor_copies.every_guest_opens(project):
        copy = visitor_copies.own_copy(g.user, project, make=make)
        if copy is None and make:
            raise AgentServiceError(NOT_COPIED, 409)
        return _driven(copy or project, access.OWNER, guest=True, writable=copy is not None)
    role = access.agents_role(g.user, project)
    if role not in access.EDIT_ROLES:
        raise AgentServiceError(access.watcher_refusal(project, access.AGENTS_WATCHER_REFUSAL), 403)
    return _driven(project, role, guest=bool(getattr(project.owner, "is_guest", False)))


def _driven(row, role: str, *, guest: bool, writable: bool = True) -> Dataflow:
    """*row*, a dataflow's or a hosted guest's copy read as one, as
    :func:`_dataflow` answers it."""
    owner = row.owner
    return Dataflow(
        project_id=row.id,
        key=_owner_user_dir_key(row),
        role=role,
        owner_name=(owner.name or owner.username) if owner is not None else "the owner",
        guest=guest,
        writable=writable,
    )


def _driven_dataflow(project_id: str | None) -> Dataflow | None:
    """The dataflow *project_id* names, when the request's account drives its
    agents: its owner's storage key, and the dataflow itself or a hosted
    guest's own copy of it, made or not (:func:`_dataflow`, which reads
    without making one). None when no dataflow is named, or for one the
    account does not drive. A listing that marks what is in a dataflow reads
    it there."""
    if not project_id:
        return None
    try:
        return _dataflow(project_id, make=False)
    except (NotFoundError, AgentServiceError):
        return None


def _listing_dataflow(project_id: str | None) -> tuple[str | None, str | None]:
    """The dataflow a listing marks what is in, and the storage key it is
    read under: the one the request's account drives (:func:`_driven_dataflow`),
    a hosted guest's own copy of it once made, else *project_id* under the
    account's own key. Another visitor's copy or new dataflow is none: every
    hosted guest's own key is the one key it is kept under."""
    flow = _driven_dataflow(project_id)
    if flow is not None:
        return flow.project_id, flow.key
    if visitor_copies.is_copy(project_id):
        return None, None
    return project_id, None


def _provider_error(exc: ProviderConfigError):
    """No LLM configuration answers: a 400 whose remedy opens API Settings."""
    return jsonify({"error": str(exc), "remedy": exc.remedy}), 400


def _llm_for_attachment(flow: Dataflow, attachment_id: str):
    """The LLM configuration a run of this attachment's agent answers with:
    the one the dataflow owner's API Settings give the agent, whoever drives
    it."""

    return agents_provider_config.resolve_llm(
        flow.key, agents_services.attachment_agent_id(flow.key, flow.project_id, attachment_id),
        guest=flow.guest,
    )


def _svc_error(exc: AgentServiceError):
    """One place decides what an AgentServiceError looks like on the wire.

    Kept as the explicit form the handlers already call so the mapping has a
    single definition without rewriting 32 call sites; :func:`_map_agent_errors`
    below reuses it for anything that escapes a handler.
    """
    return _error(str(exc), getattr(exc, "status", 400))


def _map_agent_errors(fn):
    """Catch the service-layer exceptions a handler does not catch itself.

    The Data Catalog's ``datasets/routes.py::_map_catalog_errors`` is the model:
    applied BELOW ``require_auth`` so auth failures are not swallowed, mapping
    a missing dataflow to 404 and an unconfigured provider to a 400 that names
    API Settings.

    Deliberately additive rather than a replacement for the per-handler
    ``try/except AgentServiceError``. Those 32 blocks work and are covered;
    collapsing them into this decorator is a mechanical dedent across handlers
    with differing shapes (several carry a second ``except``), which is churn
    this phase does not need. The decorator still gives one place to add a new
    mapping, and it widens the guard to a handler's prelude and tail, which the
    inner ``try`` never covered.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except AgentServiceError as exc:
            return _svc_error(exc)
        except ProviderConfigError as exc:
            # Curio ships no built-in provider; say where to configure one
            # rather than surfacing a bare 500 from deep in a provider SDK.
            return _provider_error(exc)
        except NotFoundError:
            return _error("Dataflow not found", 404)

    return wrapper

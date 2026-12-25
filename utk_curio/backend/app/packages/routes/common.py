"""What every packages route shares (memo dev/143, B4): the blueprint, the ONE
error mapping, the caller's user key, the project ownership check and who may
read the packages a dataflow uses. The
resource modules import from here and register their handlers on
``packages_bp``; ``routes/__init__.py`` imports them.

``CURIO_ALLOW_FACTORY_CATALOG_PUBLISH`` is read from THIS module at call time
(``routes_common.CURIO_ALLOW_FACTORY_CATALOG_PUBLISH``) so the tests that
patch the operator flag patch one place and every gate sees it.
"""

from __future__ import annotations

import functools

from flask import Blueprint, Response, g, jsonify

from utk_curio.backend.app.projects.repositories import NotFoundError
from utk_curio.backend.app.projects.services import _opened_as_own, _opened_by_link, _user_dir_key
from utk_curio.backend.config import CURIO_ALLOW_FACTORY_CATALOG_PUBLISH  # noqa: F401 — read through this module

from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.application.project_packages import OwnersPackages
from utk_curio.backend.app.packages.builder.factory import FactoryError
from utk_curio.backend.app.packages.domain.package_id import PackageIdError
from utk_curio.backend.app.packages.domain.versions import ResolverError
from utk_curio.backend.app.packages.infrastructure.backend_runtime import BackendRuntimeError
from utk_curio.backend.app.packages.infrastructure.pip_runner import PipInstallError, PipSpecError
from utk_curio.backend.app.packages.repositories.archive import InstallerError

packages_bp = Blueprint("packages_api", __name__, url_prefix="/api/packages")

CATALOG_PUBLISH_DISABLED_MESSAGE = (
    "Catalog fixture publish is disabled on this server. "
    "Unset CURIO_ALLOW_FACTORY_CATALOG_PUBLISH or set it to 1, "
    "true, yes, or on to enable; restart the backend after changes."
)


def _error(message: str, status: int = 400) -> tuple[Response, int]:
    return jsonify({"error": message}), status


def _packages_error(exc: PackageServiceError):
    return jsonify({"error": str(exc), **exc.extra}), exc.status


def _map_package_errors(fn):
    """The ONE mapping from the layer's exceptions to JSON statuses (memo §3.2 rule 3).

    Applied BELOW ``require_auth`` so auth failures are not swallowed. A
    PackageServiceError carries its own status (the parsers in
    ``schemas.requests`` raise 400s with the body's complaint, the use cases
    their 404/409/403s); a malformed id, an archive, factory or resolver refusal
    and a malformed pip requirement are 400s with their own text; a pip failure
    is a 502 naming pip; a sandbox refusal carries the memo dev/91 status
    matrix; a project the caller does not own is "project not found" 404. Since
    B4 every handler is under it and none carries a try/except of its own — the
    two handlers whose statuses differed from this table (the archive download
    and the file server) decide theirs in ``application`` instead.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except PackageServiceError as exc:
            return _packages_error(exc)
        except (PackageIdError, InstallerError, FactoryError, ResolverError, PipSpecError) as exc:
            return _error(str(exc))
        except PipInstallError as exc:
            return _error(f"pip install failed: {exc}", 502)
        except BackendRuntimeError as exc:
            return _error(str(exc), exc.status)
        except NotFoundError:
            return _error("project not found", 404)

    return wrapper


def user_key() -> str:
    return _user_dir_key(g.user)


def require_project(project_id: str) -> None:
    """Ownership: the project must exist and belong to the caller; otherwise
    ``{"error": "project not found"}`` 404, which is what the handlers said.
    A hosted guest opens a dataflow every guest opens, one of Curio's, as its
    own, whose changes go to its copy (``projects.services._opened_as_own``),
    and a hosted guest's own new dataflow, which has no row, is its own
    (``projects/visitor_copies.py``). Anyone else is told to copy one of
    Curio's first (``access.watcher_refusal``)."""
    from utk_curio.backend.app.projects import access, visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    try:
        _opened_as_own(g.user, project_id)
    except NotFoundError:
        if visitor_copies.own_new(g.user, project_id) is None:
            words = access.watcher_refusal(db.session.get(Project, project_id), "project not found")
            raise PackageServiceError(words, 404) from None


def opened_dataflow_packages(project_id: str):
    """The packages the dataflow *project_id* uses, as its owner's store holds
    them (``project_packages.OwnersPackages``), for anyone who may open the
    dataflow by its link (``projects.services._opened_by_link``, the rule of
    its shared read): its owner, an editor the owner invited, a watcher. A
    hosted guest reads those of its own copy, once it has one, from the
    guests' store (``visitor_copies.worked_on``). A dataflow that is gone is
    "project not found" (404)."""
    from utk_curio.backend.app.projects import visitor_copies

    project, _store_key = _opened_by_link(project_id)
    return OwnersPackages(*visitor_copies.worked_on(g.user, project))


def project_read(project_id: str) -> tuple[str, str]:
    """``(key, id)``: the dataflow a read of *project_id*'s lockfile reads,
    and the key of the store that holds it: itself, in its owner's, or a
    hosted guest's own copy of it, once it has one, in the guests'
    (``visitor_copies.worked_on``), and that guest's own new dataflow, which
    has no row, there too."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    return visitor_copies.worked_on(g.user, project) if project is not None else (user_key(), project_id)


#: Why a hosted guest's change to a dataflow's packages changes nothing.
COPY_NOT_MADE = "Your own copy of this dataflow could not be made, so its packages are as they were."


def project_write(project_id: str) -> str:
    """The dataflow a change to *project_id*'s lockfile writes: itself, or a
    hosted guest's own copy of it, made now when it has none
    (``projects/visitor_copies.py``). A hosted guest never writes a dataflow
    every guest opens: when its copy cannot be made, the change is refused."""
    from utk_curio.backend.app.projects import visitor_copies

    own = visitor_copies.for_request(g.user, project_id, make=True)
    if visitor_copies.copies_for(g.user) and not visitor_copies.is_copy(own):
        raise PackageServiceError(COPY_NOT_MADE, 409)
    return own


def refuse_a_hosted_guest(action: str) -> None:
    """Refuse *action*, such as "add packages to all projects", to a hosted
    guest with a 403 before anything is written
    (``capabilities.catalog_entry_refusal``): every guest shares one account,
    whose store every guest's nodes run from and whose defaults every guest's
    catalog reads as added, so one guest's change would be every guest's.
    Without ``--deploy`` the shared guest is the one local user, which may."""
    from utk_curio.backend.app.users.capabilities import catalog_entry_refusal

    refusal = catalog_entry_refusal(g.user, action)
    if refusal:
        raise PackageServiceError(refusal, 403)


def prunes_the_store() -> bool:
    """Whether a package's removal from a dataflow may prune the caller's
    store and its defaults: only for a caller who may install into it
    (``capabilities.package_install_refusal``). A hosted guest's store is
    every guest's, so its removals leave the store as it is."""
    from utk_curio.backend.app.users.capabilities import package_install_refusal

    return package_install_refusal(g.user) is None


def catalog_publish_disabled():
    """The 403 every developer-only catalog write answers when the operator flag is off."""
    return _error(CATALOG_PUBLISH_DISABLED_MESSAGE, 403)

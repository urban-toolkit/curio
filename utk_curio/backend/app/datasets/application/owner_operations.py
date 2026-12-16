"""The changes to a dataflow's datasets that a request made for an account
writes: each made by the backend process that owns the dataflow
(``collaboration/owner_calls.py``).

A dataset added to or removed from all projects, a dataset deleted from the
account, a dataset's id migrated, and publishing or unpublishing a dataset
from a page that names its dataflow in the request's body: the request names
no dataflow in its path, so it may reach any process, and it writes dataflows
any process may own. Each is an operation on one dataflow, made through the
dataset service as it is made for one dataflow's own request, for the account
whose id it is sent with.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any, Optional

from utk_curio.backend.app.collaboration import owner_calls
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

logger = logging.getLogger(__name__)

#: The status of a write of a dataflow's refs, made for another action of
#: the account, that cannot be made now (:func:`_refs_written_now`): what
#: reaches that action from the dataflow's owner, with the reason alone.
REFS_NOT_WRITTEN_NOW = 503


@contextlib.contextmanager
def _refs_written_now(dataflow_id: str, *, dated: bool):
    """A write of the dataflow's refs for another action of the account, its
    publish, unpublish or delete of a dataset: one that no room or an input
    or output error stops, on Curio's disk or in its database
    (``extensions.not_written_now``), raises :class:`DatasetCatalogError`
    with :data:`REFS_NOT_WRITTEN_NOW` and the reason alone, which the action
    words, in this process or in the one that asked. Where SQLite refused
    only the dataflow's row, its updated date, the refs written
    (``projects.services.RowNotWrittenNow``), the write is made unless
    *dated*, for a write whose next part the row's refusal stopped, and the
    refusal is logged."""
    from utk_curio.backend.app.projects.services import RowNotWrittenNow
    from utk_curio.backend.extensions import not_written_now

    try:
        yield
    except RowNotWrittenNow as exc:
        if dated:
            raise DatasetCatalogError(not_written_now(exc) or str(exc), REFS_NOT_WRITTEN_NOW) from exc
        logger.warning("dataflow %s: its refs are written, but its updated date could not be written now",
                       dataflow_id, exc_info=True)
    except Exception as exc:
        reason = not_written_now(exc)
        if reason is None:
            raise
        raise DatasetCatalogError(reason, REFS_NOT_WRITTEN_NOW) from exc

#: What is told of a dataset added to a dataflow by a request that starts no
#: run: Add to project (``routes.install_dataset``) and Add to all projects
#: (:func:`install`), each called with the key of the dataflow's owner's store
#: and the dataflow's id, which need no request. The agents register theirs
#: (``agents/routes/attachments.py``): a loader whose Dataset Finder found no
#: usable source waits for another search no more, a dataset of its dataflow
#: being tied to it.
_added_hooks: list = []


def when_added_to_a_dataflow(hook) -> None:
    """Call *hook* with ``(owner_key, dataflow_id)`` each time a dataset is
    added to a dataflow (:func:`tell_added_to_a_dataflow`), once however
    often it is registered."""
    if hook not in _added_hooks:
        _added_hooks.append(hook)


def tell_added_to_a_dataflow(owner_key: str, dataflow_id: str) -> None:
    """Tell :func:`when_added_to_a_dataflow`'s hooks that a dataset was added
    to the dataflow *dataflow_id* of the store *owner_key*. A hook that fails
    never fails the add, which stands: the next Solve or Resume finds what it
    would have found."""
    for hook in list(_added_hooks):
        try:
            hook(owner_key, dataflow_id)
        except Exception:  # noqa: BLE001 - the add stands whether or not it was told
            logger.exception("what was added to dataflow %s could not be told", dataflow_id)


def _service(user_id: Optional[int]):
    """The dataset service of the account *user_id*, as its own request has it."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.extensions import db

    user = db.session.get(User, user_id) if user_id is not None else None
    if user is None:
        raise DatasetCatalogError("Authorization required", 401)
    return DatasetCatalogService(user)


@owner_calls.operation("datasets.install", error=DatasetCatalogError)
def install(user_key: str, dataflow_id: str, *, user_id: int, dataset_id: str) -> Any:
    """Install *dataset_id* into the dataflow, for her Add to all projects:
    the item installed. It is an add of her own, as her Add to project is,
    so an editor's request for the dataset settles
    (``editor_requests.settle_listed``), and what waited for a dataset of
    the dataflow is told (:func:`tell_added_to_a_dataflow`)."""
    from utk_curio.backend.app.projects import editor_requests as projects_editor_requests

    service = _service(user_id)
    item = service.install_dataset(dataflow_id, dataset_id)
    projects_editor_requests.settle_listed(service.user, dataflow_id, "datasets", dataset_id)
    tell_added_to_a_dataflow(user_key, dataflow_id)
    return item


@owner_calls.operation("datasets.uninstall", error=DatasetCatalogError)
def uninstall(user_key: str, dataflow_id: str, *, user_id: int, dataset_id: str,
              delete_orphaned_import: bool) -> Any:
    """Take *dataset_id* out of the dataflow."""
    return _service(user_id).uninstall_dataset(
        dataflow_id, dataset_id, delete_orphaned_import=delete_orphaned_import,
    )


@owner_calls.operation("datasets.remove-references", error=DatasetCatalogError)
def remove_references(user_key: str, dataflow_id: str, *, user_id: int, dataset_id: str) -> bool:
    """Strip every reference to *dataset_id*, deleted from the account, from
    the dataflow: whether it held one. A strip that cannot be written now,
    its node bindings among it, raises :data:`REFS_NOT_WRITTEN_NOW`
    (:func:`_refs_written_now`), so the delete keeps the dataset."""
    with _refs_written_now(dataflow_id, dated=True):
        return _service(user_id).installed.remove_dataset_references(dataflow_id, dataset_id)


@owner_calls.operation("datasets.rewrite-ref", error=DatasetCatalogError)
def rewrite_ref(user_key: str, dataflow_id: str, *, old_id: str, new_id: str, new_dir_name: str) -> None:
    """Point the dataflow's ref of the computed dataset *old_id* at its
    migrated id (``migrations.migrate_computed_dataset_ids``)."""
    from utk_curio.backend.app.datasets.application import migrations

    migrations._rewrite_spec_ref(user_key, dataflow_id, old_id, new_id, new_dir_name)


@owner_calls.operation("datasets.stamp-published", error=DatasetCatalogError)
def stamp_published(user_key: str, dataflow_id: str, *, user_id: Optional[int], dataset_id: str, catalog_id: str,
                    dir_name: str, publish_is_computed: bool, prior_producer_node_id) -> None:
    """Stamp the dataflow's refs of *dataset_id* published as *catalog_id*
    (``mutations.stamping_published``). A stamp that cannot be written now
    raises :data:`REFS_NOT_WRITTEN_NOW` (:func:`_refs_written_now`)."""
    from utk_curio.backend.app.datasets.application.mutations import stamping_published

    with _refs_written_now(dataflow_id, dated=False):
        _service(user_id).installed.mutate_refs(dataflow_id, stamping_published(
            dataset_id, catalog_id, dir_name, publish_is_computed, prior_producer_node_id,
        ))


@owner_calls.operation("datasets.clear-published", error=DatasetCatalogError)
def clear_published(user_key: str, dataflow_id: str, *, user_id: Optional[int], dataset_id: str) -> None:
    """Clear the published flag of the dataflow's refs of *dataset_id*
    (``mutations.clearing_published``). A clear that cannot be written now
    raises :data:`REFS_NOT_WRITTEN_NOW` (:func:`_refs_written_now`)."""
    from utk_curio.backend.app.datasets.application.mutations import clearing_published

    with _refs_written_now(dataflow_id, dated=False):
        _service(user_id).installed.mutate_refs(dataflow_id, clearing_published(dataset_id))

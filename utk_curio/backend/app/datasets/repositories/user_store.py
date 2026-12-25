"""Account-level user dataset store repository.

The user store (``.curio/users/<user_key>/datasets/``) holds every dataset a
user has registered, independent of any project. This repository lists both
tiers as standalone, account-level catalog items so they stay visible in the
Data Catalog even when no project references them:

* **imported** (``imported.*``) — register-only uploads;
* **computed** (``computed.*``) — node outputs saved to the account catalog.

Computed node outputs are now account-level assets by default: generating one
saves it here (never auto-installed into a project, never auto-published). The
id is dataflow-namespaced (``computed.<dataflowId>.<nodeId>``) so the same node
id reused in two dataflows lists as two distinct datasets. Each carries its
producer/upstream lineage from the manifest, so it stays connected to the
workflow and source node without a project reference. A computed dataset that
IS installed in the open dataflow also appears via the installed repository and
the computed indexer; ``dedupe_items`` merges the rows by id (the richer
account/installed row wins, and installed-marking flips ``installed=True``).

Every hosted guest reads the guest account's store, so a node output one of
them added to their own copy of a dataflow (``projects/visitor_copies.py``)
lists for that guest alone, and goes with the copy (:func:`drop_dataflow_outputs`).
So does a file one of them imported or a dataset they downloaded, whose name
holds the guest (``imported.<visitor>.x<id>``), and it goes when the server
starts, with what Curio made from its files, at the first start whose drop
finds the shared guest account's folder its own (:func:`drop_uploads`).
"""

from __future__ import annotations

import logging
import shutil
from typing import Any, Iterable

from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.datasets.domain.catalog_item import item_from_manifest
from utk_curio.backend.app.datasets.repositories import index as index_repo

logger = logging.getLogger(__name__)


def _manifest_for(dataset_root: Any, row: Any) -> Any:
    """Manifest for a store dir — from its index row when available, else parsed.

    Store dirs are always enumerated from disk, so the listing is authoritative
    regardless of index state; the row only saves the JSON parse (the part that
    made every listing O(manifests)). Returns ``None`` for a dir whose manifest
    can't be read, which the callers skip exactly as before.
    """
    if row is not None:
        return index_repo.manifest_from_row(row)
    from utk_curio.backend.app.datasets.domain.manifest import (
        ManifestError,
        load_dataset_manifest,
    )

    try:
        return load_dataset_manifest(dataset_root)
    except (ManifestError, OSError, ValueError):
        # Best-effort: a malformed/partial dir must not fail the listing.
        logger.debug(
            "Skipping unreadable user-store dataset dir %s", dataset_root, exc_info=True
        )
        return None

# User-store dir prefixes. ``imported.x<hash>`` from ``install_imported_file``;
# ``computed.<dataflow>.<node>`` from the computed installers.
_IMPORTED_DIR_PREFIX = "imported."
_COMPUTED_DIR_PREFIX = "computed."


class UserDatasetRepository:
    """Lists account-level *imported* and *computed* datasets from the user store."""

    def __init__(self, user: Any | None, *, sign_in: str | None = None):
        """*sign_in*, for a store listed for a request: the caller's, else
        the request's or the run's, read once when a dataset needs it, which
        tells a hosted guest's own datasets from another's (:meth:`_lists`)."""
        self.user = user
        self.sign_in = sign_in
        self._sign_in_read = sign_in is not None

    def _lists(self, user_key: str, manifest: Any, name: str | None = None) -> bool:
        """Whether the dataset of the store of *user_key* that *manifest*
        describes, in the folder *name*, lists for this caller: in the guest
        account's store, one a hosted guest's copy of a dataflow made, and one
        a hosted guest uploaded or downloaded, lists for that guest alone
        (``visitor_copies.lists_for``)."""
        if user_key != GUEST_KEY:
            return True
        from utk_curio.backend.app.projects import visitor_copies

        if not visitor_copies.a_visitors(manifest.producer_dataflow_id, name):
            return True
        if not self._sign_in_read:
            self.sign_in, self._sign_in_read = visitor_copies.current_sign_in(), True
        return visitor_copies.lists_for(manifest.producer_dataflow_id, self.sign_in, name=name)

    def lists_row(self, user_key: str, row: Any) -> bool:
        """:meth:`_lists` for the dataset of the store of *user_key* whose
        index row is *row*."""
        if user_key != GUEST_KEY:
            return True
        return self._lists(user_key, index_repo.manifest_from_row(row), row.dir_name)

    def lists_folder(self, user_key: str, folder: Any) -> bool:
        """:meth:`_lists` for the dataset in *folder* of the store of
        *user_key*, by its manifest there; what that read raises is raised."""
        from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

        return user_key != GUEST_KEY or self._lists(user_key, load_dataset_manifest(folder), folder.name)

    def find_by_discovery_resource(
        self,
        source_id: str,
        resource_id: str,
        fmt: str | None = None,
        parameters_hash: str | None = None,
    ) -> dict[str, Any] | None:
        """A dataset this account already downloaded from that portal resource.

        What makes "do I already hold this?" answerable without a network call,
        and so what stops the same file arriving twice under two generated ids.
        Matched on the ``discoverySource`` block rather than on content, because the
        point is to answer BEFORE downloading anything.

        ``fmt`` narrows it: the same resource downloaded as CSV and as GeoJSON
        is two datasets, and holding one is not holding the other. So does
        ``parameters_hash``: the same resource for another area or other dates
        is another dataset, and a download with no parameters matches only one
        that had none. A layer of a GeoPackage or an OpenStreetMap extract
        whose import left layers out (``layersLeftOut``,
        ``mutations._as_imported``) is no copy of the file: a later add of it
        reads it again.
        """
        if self.user is None or not source_id or not resource_id:
            return None
        found = None
        for item in self.list_items():
            discovered = item.get("discoverySource") or {}
            if discovered.get("sourceId") != source_id or discovered.get("resourceId") != resource_id:
                continue
            # Part of a storage row, picked when it was added: not the row.
            if discovered.get("narrowed"):
                continue
            # A file of layers whose import left some out: not the file.
            if discovered.get("layersLeftOut"):
                continue
            if fmt and item.get("format") != fmt:
                continue
            if (discovered.get("parametersHash") or None) != (parameters_hash or None):
                continue
            # Added again after the source changed: the latest one is held.
            if found is None or _added_at(item) > _added_at(found):
                found = item
        return found

    def find_by_content(self, content_sha256: str) -> dict[str, Any] | None:
        """A dataset from a remote origin whose bytes are exactly these.

        The other half of "do I already hold this?": a file a person downloaded
        by hand and one the Discovery Catalog fetched are the same dataset when their
        bytes are, whichever arrived first.
        """
        if self.user is None or not content_sha256:
            return None
        for item in self.list_items():
            discovered = item.get("discoverySource") or {}
            # Part of a storage row, picked when it was added: not the row.
            if discovered.get("narrowed"):
                continue
            if discovered.get("contentSha256") == content_sha256:
                return item
        return None

    def discovery_resource_index(self) -> dict[tuple[str, str], str]:
        """Everything this account holds from a portal, keyed by what it came from.

        The batch form of :meth:`find_by_discovery_resource`, and the reason it
        exists: a page of search results asks "do I already hold this?" once
        per row, and answering each with its own call walks the whole store
        again - twenty passes to render twenty rows. This walks it once.

        Keyed on ``(sourceId, resourceId)`` and not on the format, because a
        search row has not chosen one yet: it offers every format the portal
        does. That is the same question :meth:`find_by_discovery_resource` answers
        with ``fmt=None``. The acquire path still asks with a format, where the
        distinction matters - the same resource as CSV and as GeoJSON is two
        datasets, and holding one is not holding the other.
        """
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        if self.user is None:
            return {}
        for item in self.list_items():
            discovered = item.get("discoverySource") or {}
            source_id, resource_id = discovered.get("sourceId"), discovered.get("resourceId")
            if not source_id or not resource_id or not _whole(discovered):
                continue
            held = latest.get((source_id, resource_id))
            if held is None or _added_at(item) > _added_at(held):
                latest[(source_id, resource_id)] = item
        return {key: item["id"] for key, item in latest.items()}

    def discovery_resource_formats(self) -> dict[tuple[str, str], dict[str, str]]:
        """The same walk, by format: ``(sourceId, resourceId) -> {format: datasetId}``.

        What a row needs to say "you hold the CSV" while still offering the
        GeoJSON: holding one format is not holding the other.
        """
        latest: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        if self.user is None:
            return {}
        for item in self.list_items():
            discovered = item.get("discoverySource") or {}
            source_id, resource_id = discovered.get("sourceId"), discovered.get("resourceId")
            fmt = item.get("format")
            if not source_id or not resource_id or not fmt or not _whole(discovered):
                continue
            by_format = latest.setdefault((source_id, resource_id), {})
            held = by_format.get(fmt)
            if held is None or _added_at(item) > _added_at(held):
                by_format[fmt] = item
        return {
            key: {fmt: item["id"] for fmt, item in by_format.items()}
            for key, by_format in latest.items()
        }

    def list_items(self) -> list[dict[str, Any]]:
        if self.user is None:
            return []
        from utk_curio.backend.app.datasets.infrastructure.storage import (
            list_user_datasets,
        )
        from utk_curio.backend.app.datasets.application.migrations import (
            ensure_computed_ids_migrated,
        )
        from utk_curio.backend.app.projects.services import _user_dir_key

        user_key = _user_dir_key(self.user)
        # Namespace any legacy computed dirs before surfacing them so the account
        # id matches the dataflow-scoped indexer/installed id (dedupe by id).
        # Runs BEFORE the index sync: it renames dirs on disk, and the index
        # mirrors dirs.
        ensure_computed_ids_migrated(user_key)
        rows = index_repo.safe_sync_rows_by_dir(user_key)

        items: list[dict[str, Any]] = []
        for dataset_root in list_user_datasets(user_key):
            name = dataset_root.name
            if name.startswith(_IMPORTED_DIR_PREFIX):
                origin = "imported"
            elif name.startswith(_COMPUTED_DIR_PREFIX):
                origin = "computed"
            else:
                continue
            manifest = _manifest_for(dataset_root, rows.get(name))
            if manifest is None or not self._lists(user_key, manifest, name):
                continue
            item = item_from_manifest(manifest, dataset_root, origin=origin)
            self._counted_once(manifest, dataset_root, item, origin)
            items.append(item)
        return items

    def _counted_once(self, manifest: Any, folder: Any, item: dict[str, Any], origin: str) -> None:
        """Where *manifest*, that of the dataset of *origin* in *folder*,
        holds no count of its rows, give its listed *item* the counts of its
        data file. An import's: those the sidecar beside the file keeps, as
        the listing of Workspace data gives them, else those the read
        ``dataset.count`` gives once, made for the account whose store this
        is (``exec_collections.read_account_for``), then kept beside the file
        and in its manifest under the folder's install lock, taken only where
        it is free, nothing written beside the file otherwise
        (``file_meta.count_and_keep``). A node's output (origin
        ``computed``) is counted so only where its sidecar says its count is
        owed (``file_meta.count_owed``), as an Install of it leaves it until
        the Install keeps its count, and so is an import's; a play's output
        is not counted. Counts that are
        not kept, as the folder changed since the count or another action
        holds its lock, are not given. A count whose read could not be made
        now keeps nothing, so the next listing counts the file again. A
        dataset of a format that read does not count
        (``file_meta.COUNTED_FORMATS``), or whose data file is not there, is
        left as it is."""
        from utk_curio.backend.app.datasets.infrastructure.file_meta import (
            COUNTED_FORMATS,
            count_and_keep,
            count_owed,
            meta_path,
            read_file_meta,
        )
        from utk_curio.backend.app.discovery.application.exec_collections import read_account_for

        if manifest.row_count is not None or manifest.feature_count is not None:
            return
        if manifest.format not in COUNTED_FORMATS or item.get("path") is None:
            return
        data_path = folder / manifest.data_file
        owed = count_owed(data_path)
        if not owed and origin != "imported":
            return
        if not owed and meta_path(data_path).exists():
            row_count, feature_count = read_file_meta(data_path)
        else:
            counts = count_and_keep(folder, manifest.data_file, manifest.format, account=read_account_for(self.user))
            if counts is None:
                return
            row_count, feature_count = counts
        if row_count is not None:
            item["rowCount"] = row_count
        if feature_count is not None:
            item["featureCount"] = feature_count

    def list_dataflow_computed_items(self, dataflow_id: str) -> list[dict[str, Any]]:
        """Account-store computed datasets produced by *dataflow_id*.

        The computed id is dataflow-namespaced (``computed.<dataflowId>.<node>``),
        so a dataflow's own outputs are matched by id prefix and surfaced in its
        scoped catalog with full store metadata + lineage — even with no project
        ref and before any save (e.g. immediately after node execution).
        """
        if self.user is None or not dataflow_id:
            return []
        from utk_curio.backend.app.datasets.infrastructure.storage import (
            list_user_datasets,
        )
        from utk_curio.backend.app.datasets.application.migrations import (
            ensure_computed_ids_migrated,
        )
        from utk_curio.backend.app.datasets.install.installer import (
            sanitize_node_id_segment,
        )
        from utk_curio.backend.app.projects.services import _user_dir_key

        user_key = _user_dir_key(self.user)
        ensure_computed_ids_migrated(user_key)
        rows = index_repo.safe_sync_rows_by_dir(user_key)
        prefix = f"{_COMPUTED_DIR_PREFIX}{sanitize_node_id_segment(dataflow_id)}."
        items: list[dict[str, Any]] = []
        for dataset_root in list_user_datasets(user_key):
            if not dataset_root.name.startswith(prefix):
                continue
            manifest = _manifest_for(dataset_root, rows.get(dataset_root.name))
            if manifest is None or not self._lists(user_key, manifest, dataset_root.name):
                continue
            items.append(item_from_manifest(manifest, dataset_root, origin="computed"))
        return items


def _removed_under_its_lock(dataset_root: Any) -> bool:
    """Remove the store folder *dataset_root* as a delete of a dataset
    removes its folders (``CatalogMutations.delete_dataset``): under its
    install lock (``installer.install_locks``), which an install of the
    dataset and the store's listing, as it keeps a count beside the data
    file and in the folder's manifest (``file_meta.keep_counts``), hold
    while they make, replace or write it, so none of them comes between,
    and once more where something stayed. Whether it is gone: not where its lock cannot be taken, its file
    finding no room, which ``install_locks`` logs."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.datasets.install.installer import install_locks

    try:
        with install_locks({dataset_root: dataset_root.name}):
            shutil.rmtree(dataset_root, ignore_errors=True)
            if dataset_root.exists():
                shutil.rmtree(dataset_root, ignore_errors=True)
            return not dataset_root.exists()
    except DatasetCatalogError:
        return False


def drop_dataflow_outputs(user_key: str, dataflow_ids: Iterable[str]) -> set[str]:
    """Delete the node outputs the dataflows *dataflow_ids* saved to the store
    of *user_key*, the folders their install names ``computed.<dataflow>.<node>``,
    each with its index row, each folder under its install lock
    (:func:`_removed_under_its_lock`). The dataflows one of whose folders could
    not be deleted, which the caller keeps until it tries again."""
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets
    from utk_curio.backend.app.datasets.install.installer import (
        dataflow_segment_from_computed_id,
        sanitize_node_id_segment,
    )

    by_segment = {sanitize_node_id_segment(dataflow_id): dataflow_id for dataflow_id in dataflow_ids if dataflow_id}
    staying: set[str] = set()
    if not by_segment:
        return staying
    for dataset_root in list_user_datasets(user_key):
        dataflow_id = by_segment.get(dataflow_segment_from_computed_id(dataset_root.name) or "")
        if dataflow_id is None:
            continue
        if not _removed_under_its_lock(dataset_root):
            staying.add(dataflow_id)
            continue
        index_repo.safe_forget(user_key, dataset_root.name)
    return staying


def drop_uploads(user_key: str) -> list[str]:
    """Delete every dataset a hosted guest uploaded or downloaded to the
    store of *user_key*, whose name holds the guest
    (``visitor_copies.added_by``), with its index row and what Curio made
    from its files; the folders that could not be deleted, and those kept
    whole. What Curio made from a dataset's files goes first
    (``media_dirs.forget_media``), then its folder, under its install lock
    (:func:`_removed_under_its_lock`), and its row. While the
    account's folder is not its own yet (``media_dirs.handed_over``), what
    Curio made from those files in its media folder cannot be removed, so
    each such dataset is kept whole, its folder, its row and those files,
    for a later start to delete together; so is one whose removal of those
    files raises, or leaves a file in place, with what of them stays, and a
    later start's removal takes what is gone already as removed
    (``media_dirs.forget_media``;
    ``test_a_collection_whose_files_a_drop_could_not_all_remove_stays_whole_for_the_next_drop``,
    ``test_a_collection_whose_frame_a_drop_leaves_in_place_stays_whole_for_the_next_drop``);
    so is each whose removal finds the media folder not handed over, the
    look before it having met an open that cannot be made now
    (``test_a_drop_whose_look_cannot_be_made_now_keeps_each_upload_of_a_folder_not_handed_over``)."""
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets
    from utk_curio.backend.app.discovery.infrastructure.media_dirs import forget_media, handed_over
    from utk_curio.backend.app.projects import visitor_copies

    left: list[str] = []
    ready = False
    for dataset_root in list_user_datasets(user_key):
        if visitor_copies.added_by(dataset_root.name) is None:
            continue
        ready = ready or handed_over(user_key)
        if not ready:
            left.append(dataset_root.name)  # its media cannot go yet: it goes with them at a later start
            continue
        try:
            forget_media(user_key, dataset_root.name.split("@", 1)[0])
        except Exception:  # noqa: BLE001 - kept whole, named in what is left: a later start removes the rest
            logger.warning("Could not remove media made from %s", dataset_root.name, exc_info=True)
            left.append(dataset_root.name)
            continue
        if not _removed_under_its_lock(dataset_root):
            left.append(dataset_root.name)
            continue
        index_repo.safe_forget(user_key, dataset_root.name)
    return left


def _whole(discovered: dict[str, Any]) -> bool:
    """Whether a download is the resource itself, rather than a pick from it:
    part of a storage row, the answers to a source's parameters, or the
    layers an import of a file kept when it left others out."""
    return (
        not discovered.get("narrowed") and not discovered.get("parametersHash")
        and not discovered.get("layersLeftOut")
    )


def _added_at(item: dict[str, Any]) -> str:
    """When a discovered dataset was added, as its ISO time, which sorts as text."""
    return str((item.get("discoverySource") or {}).get("fetchedAt") or "")

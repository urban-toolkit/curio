"""Project-installed dataset refs repository."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from utk_curio.backend.app.common.safe_paths import is_within
from utk_curio.backend.app.datasets.domain.catalog_item import (
    autark_layer_type,
    base_item,
    item_from_manifest,
    loader_snippet,
    origin_from_dataflow_ref,
)
from utk_curio.backend.app.datasets.infrastructure.catalog_utils import iso_from_timestamp, stable_id
from utk_curio.backend.app.datasets.infrastructure.data_size import data_size_bytes
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest


def listed_by_the_owner(owner_key: str, project_id: str, *, spec: dict | None = None) -> set[str]:
    """The ids of the datasets the dataflow *project_id*, which the store
    *owner_key* holds, lists by its owner's own record
    (``collaboration.owner_uses``): each folder of her store she put in its
    refs herself that its refs still name (:func:`_folders_named`, of *spec*
    when given), read as the id her store gives the folder, by its index or,
    for a copy of a dataset Curio ships, which the index leaves out
    (``index.origin_for_dir``), by the copy's manifest. Never the refs of the
    dataflow's doc alone, which an editor's tab writes too, nor the id a ref
    pairs a folder with: a folder counts only as a ref names it under the id
    her store gives it (:func:`folder_id`). An editor's Remove from project
    writes as him and leaves her record as it was, so a folder no ref names
    any more lists nothing."""
    from utk_curio.backend.app.collaboration import owner_uses
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    record = owner_uses.recorded(owner_key, project_id)
    folders = {item for kind, item in record.items if kind == owner_uses.DATASETS}
    named = _ids_naming(owner_key, project_id, spec) if folders else {}
    if not named:
        return set()
    rows = index_repo.safe_sync_rows_by_dir(owner_key)
    listed: set[str] = set()
    for folder in folders & set(named):
        dataset_id = folder_id(owner_key, folder, rows)
        if dataset_id and dataset_id in named[folder]:
            listed.add(dataset_id)
    return listed


def folder_id(store_key: str, folder: str, rows: dict) -> str | None:
    """The id the store *store_key* gives the dataset its folder *folder*
    holds: by its index (*rows*, by folder) or, for a copy of a dataset Curio
    ships, which the index leaves out, by the copy's manifest."""
    row = rows.get(folder)
    dataset_id = row.dataset_id if row is not None else _manifest_id(store_key, folder)
    return str(dataset_id) if dataset_id else None


def _ids_naming(owner_key: str, project_id: str, spec: dict | None) -> dict[str, set[str]]:
    """The ids the refs of the dataflow *project_id* name each folder by now,
    by folder: those of *spec*, else of its spec as the store *owner_key*
    holds it."""
    if spec is None:
        from utk_curio.backend.app.projects import storage

        try:
            spec = storage.read_spec(owner_key, project_id)
        except (OSError, ValueError):
            spec = None
    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    refs = dataflow.get("datasets") if isinstance(dataflow, dict) else None
    named: dict[str, set[str]] = {}
    for ref in refs if isinstance(refs, list) else ():
        folder = ref.get("dirName") if isinstance(ref, dict) else None
        if isinstance(folder, str) and folder:
            named.setdefault(folder, set()).add(str(ref.get("datasetId") or ref.get("id") or ""))
    return named


def _manifest_id(store_key: str, folder: str) -> str | None:
    """The id the manifest in the folder *folder* of the store *store_key*
    gives its dataset, read as a dataset's manifest is
    (``manifest._read_manifest_json``); None when the folder holds no
    dataset of the store, or its manifest.json is past
    ``manifest.MAX_DATASET_MANIFEST_BYTES``, which is not parsed."""
    from utk_curio.backend.app.datasets.domain.manifest import _read_manifest_json
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    try:
        manifest = _read_manifest_json(dataset_dir(store_key, folder))
    except Exception:  # noqa: BLE001 - a folder that holds no readable dataset of hers lists nothing
        return None
    dataset_id = manifest.get("id") if isinstance(manifest, dict) else None
    return str(dataset_id) if dataset_id else None


def _in_the_data_catalog(folder: str) -> DatasetManifest | None:
    """The manifest the Data Catalog has of the dataset its folder *folder*
    holds; None when it has none, or *folder* names no dataset's folder."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest
    from utk_curio.backend.app.datasets.infrastructure.storage import DatasetId, catalog_root

    try:
        DatasetId.parse_dir(folder)
        return load_dataset_manifest(catalog_root() / folder)
    except (ManifestError, OSError, ValueError):
        return None


def _format_said(known: str | None) -> dict[str, Any]:
    """An item's format: *known*, or the table a dataset nobody knows is listed
    as, marked as a guess, which nothing else repeats."""
    return {"format": known} if known else {"format": "csv", "formatGuessed": True}


class InstalledDatasetRepository:
    def __init__(self, user: Any | None):
        self.user = user
        #: The folders, in another account's store, of the datasets the
        #: dataflows read here list, each with the key of that store: an
        #: editor the dataflow's owner invited reads those of the owner's
        #: store, and no other (``PathResolver._allowed_read_roots``).
        self._listed: dict[Path, str] = {}
        #: Whether whoever opens a dataflow reads the datasets it lists, not
        #: its owner and its editors alone: only for a route that shows a
        #: collection's files (``DiscoveryService``'s *to_show*).
        self.for_anyone = False

    @property
    def listed_folders(self) -> list[Path]:
        """The folders of another account's store this reader reads: those of
        the datasets the dataflows read here list, once read."""
        return list(self._listed)

    def _dataflow_store(self, dataflow_id: str) -> tuple[Any, str]:
        """The dataflow *dataflow_id* and the key of the store that holds the
        datasets it lists: its owner's, for its owner and for an editor the
        owner invited. ``access.agents_role`` says which: it tells the owner
        by account first, as the agents' routes do. For a hosted guest, on a
        dataflow every guest opens as its own
        (``visitor_copies.every_guest_opens``), one of Curio's among them, it
        is the guests' store, where opening it puts them
        (``projects.services.load_project``) and where the guest's own copy of
        it lists them. That copy, which its agents' tools name by its id and
        which has no row, is read as its own
        (``visitor_copies.own_copy_source``), by the request's sign-in alone.
        Anyone else is told the dataflow is not found, but with
        :attr:`for_anyone`."""
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        from utk_curio.backend.app.projects import access, visitor_copies
        from utk_curio.backend.app.projects.models import Project
        from utk_curio.backend.app.projects.repositories import NotFoundError
        from utk_curio.backend.app.projects.services import _owner_user_dir_key, _user_dir_key
        from utk_curio.backend.extensions import db

        project = db.session.get(Project, dataflow_id)
        if project is None and visitor_copies.own_copy_source(self.user, dataflow_id) is not None:
            project = visitor_copies.as_row(dataflow_id)
        if not self.for_anyone and visitor_copies.copies_for(self.user) and visitor_copies.every_guest_opens(project):
            return project, _user_dir_key(self.user)
        if project is None or not (self.for_anyone or access.agents_role(self.user, project) in access.EDIT_ROLES):
            raise NotFoundError(f"Project {dataflow_id} not found")
        return project, _owner_user_dir_key(project)

    def _project_spec_and_manifest(self, dataflow_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        from utk_curio.backend.app.projects import storage
        from utk_curio.backend.app.projects.services import _owner_user_dir_key

        project, _store_key = self._dataflow_store(dataflow_id)
        owner_key = _owner_user_dir_key(project)
        spec = storage.read_spec(owner_key, project.id) or {}
        manifest = storage.read_manifest(owner_key, project.id) or {}
        return spec, manifest

    def _dataflow_refs(self, dataflow_id: str) -> tuple[str, list[dict[str, Any]]]:
        """The key of the store the dataflow's datasets are in, and the refs
        its spec lists. For an editor the owner invited, a ref to a folder of
        her store counts only when she put it in the dataflow herself
        (``collaboration.owner_uses``) and it names the folder by the id her
        store gives it (:func:`folder_id`): one an editor's change wrote, or
        one pairing her folder with another id, names nothing of hers. A ref
        with no folder is read only within the read roots
        (``CatalogListing._ref_paths_in_the_read_roots``). A hosted guest's
        are those of their own copy of the dataflow, once they have one
        (``visitor_copies.worked_on``), but with :attr:`for_anyone`, which
        reads the dataflow whoever opens it."""
        from utk_curio.backend.app.projects import storage, visitor_copies
        from utk_curio.backend.app.projects.services import _user_dir_key

        project, store_key = self._dataflow_store(dataflow_id)
        read_in = (store_key, project.id) if self.for_anyone else visitor_copies.worked_on(self.user, project)
        spec = storage.read_spec(*read_in) or {}
        dataflow = spec.get("dataflow") if isinstance(spec, dict) else {}
        refs = dataflow.get("datasets", []) if isinstance(dataflow, dict) else []
        refs = [r for r in refs if isinstance(r, dict)]
        if store_key != _user_dir_key(self.user):
            from utk_curio.backend.app.collaboration import owner_uses
            from utk_curio.backend.app.datasets.repositories import index as index_repo

            hers = owner_uses.recorded(store_key, project.id)
            rows = index_repo.safe_sync_rows_by_dir(store_key) if any(r.get("dirName") for r in refs) else {}
            refs = [r for r in refs if not r.get("dirName") or (
                hers.dataset(r.get("dirName"))
                and folder_id(store_key, str(r["dirName"]), rows) == str(r.get("datasetId") or r.get("id") or ""))]
        return store_key, refs

    def list_refs(self, dataflow_id: str | None) -> list[dict[str, Any]]:
        if not dataflow_id:
            return []
        return self._dataflow_refs(dataflow_id)[1]

    def in_listed_folder(self, path: str | Path) -> bool:
        """Whether *path* is in one of :attr:`listed_folders`: a dataset of a
        dataflow's owner, which an editor of the dataflow reads."""
        return self.listed_store(path) is not None

    def listed_store(self, path: str | Path) -> str | None:
        """The key of the store whose folder of :attr:`listed_folders` holds
        *path*: the dataflow owner's, for a dataset of hers the dataflow lists
        and an editor of it reads. None for any other path."""
        return next(
            (key for folder, key in self._listed.items() if is_within(Path(path), folder)),
            None,
        )

    def list_items(self, dataflow_id: str | None) -> list[dict[str, Any]]:
        if not dataflow_id:
            return []
        store_key, refs = self._dataflow_refs(dataflow_id)
        from utk_curio.backend.app.projects.services import _user_dir_key

        # The refs of a dataflow the reader does not own name folders of its
        # owner's store: the reader's catalog may read those, and only those.
        listed_for_an_editor = store_key != _user_dir_key(self.user)
        # One index read for the whole project's refs, so hydrating them costs a
        # single query instead of a manifest parse each. ``{}`` when the index is
        # unavailable, which falls back to parsing exactly as before.
        rows: dict[str, Any] = {}
        if refs:
            from utk_curio.backend.app.datasets.repositories import index as index_repo

            rows = index_repo.safe_sync_rows_by_dir(store_key)

        items: list[dict[str, Any]] = []
        for ref in refs:
            dir_name = ref.get("dirName")

            # Folder-based datasets (hub OR imported): all metadata lives in the
            # installed manifest.  Any ref that carries a dirName is handled here,
            # regardless of origin.
            if dir_name:
                from utk_curio.backend.app.datasets.install.installer import (
                    InstallerError,
                    resolve_installed_data_path,
                )
                from utk_curio.backend.app.datasets.domain.manifest import (
                    ManifestError,
                    load_dataset_manifest,
                )
                from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

                try:
                    installed_dir = dataset_dir(store_key, dir_name)
                    if listed_for_an_editor:
                        self._listed.setdefault(installed_dir, store_key)
                    row = rows.get(dir_name)
                    if row is not None:
                        from utk_curio.backend.app.datasets.repositories import (
                            index as index_repo,
                        )

                        manifest = index_repo.manifest_from_row(row)
                    else:
                        manifest = load_dataset_manifest(installed_dir)
                    data_path = resolve_installed_data_path(store_key, manifest)
                    item = item_from_manifest(
                        manifest, installed_dir, origin=origin_from_dataflow_ref(ref)
                    )
                    item["path"] = data_path.as_posix()
                    # Keep loaderSnippet in sync with the resolved path.
                    item["loaderSnippet"] = loader_snippet(
                        item["format"], data_path.as_posix(), dataset_id=item.get("id"),
                        layer_type=autark_layer_type(item),
                    )
                    # A data file gone since it resolved raises OSError here,
                    # so the placeholder below lists it.
                    data_path.stat()
                    item["sizeBytes"] = data_size_bytes(manifest.format, data_path)
                    item["installed"] = True
                    # Persisted install time from the project ref — distinct from
                    # the manifest's createdAt/import time (see catalog_item).
                    item["installedAt"] = ref.get("installedAt")
                    item["producerNodeId"] = ref.get("producerNodeId")
                    item["consumerNodeIds"] = ref.get("consumerNodeIds") or []
                    # Propagate publishedToHub flag so computed datasets can be
                    # shown as published without changing their origin.
                    if ref.get("publishedToHub"):
                        item["publishedToHub"] = True
                    items.append(item)
                except (InstallerError, ManifestError, OSError, ValueError):
                    # Dataset not on disk or manifest unreadable: show a
                    # placeholder so the user can see it's broken, with the
                    # title and the format the Data Catalog has for it.
                    known = _in_the_data_catalog(dir_name)
                    items.append(base_item(
                        id=ref.get("datasetId") or ref.get("id") or dir_name,
                        title=known.name if known else dir_name,
                        description="Dataset is not installed on this machine.",
                        origin=ref.get("origin") or "imported",
                        **_format_said(ref.get("format") or (known and known.format)),
                        uri=f"curio://datasets/{dir_name}",
                        dirName=dir_name,
                        producerNodeId=ref.get("producerNodeId"),
                        consumerNodeIds=ref.get("consumerNodeIds") or [],
                        installedAt=ref.get("installedAt"),
                        installed=True,
                    ))
                continue

            # Legacy fat refs (no dirName): reconstruct from the ref's stored fields.
            said = _format_said(ref.get("format"))
            items.append(base_item(
                id=ref.get("datasetId") or ref.get("id") or stable_id("installed", ref.get("uri", "")),
                title=ref.get("title") or "Installed dataset",
                description=ref.get("description") or "Dataset installed in this project.",
                origin=ref.get("origin") or "imported",
                **said,
                uri=ref.get("uri") or "",
                path=ref.get("path"),
                dirName=ref.get("dirName"),
                sizeBytes=ref.get("sizeBytes"),
                rowCount=ref.get("rowCount"),
                featureCount=ref.get("featureCount"),
                producerNodeId=ref.get("producerNodeId"),
                consumerNodeIds=ref.get("consumerNodeIds") or [],
                updatedAt=ref.get("updatedAt") or ref.get("installedAt") or iso_from_timestamp(),
                installedAt=ref.get("installedAt"),
                sourceLabel=ref.get("sourceLabel")
                or (
                    "Computed"
                    if ref.get("origin") == "computed" or ref.get("producerNodeId")
                    else "Imported"
                ),
                license=ref.get("license"),
                tags=ref.get("tags") or [said["format"]],
                installed=True,
            ))
        return items

    def remove_dataset_references(self, dataflow_id: str, dataset_id: str) -> bool:
        """Strip every reference to *dataset_id* from one dataflow's spec.

        Removes the matching ``dataflow.datasets`` ref AND the id from each
        node's ``metadata.datasetRefs`` binding - dropping the key when it
        empties - so a deleted dataset leaves no stale canvas pill behind
        (#176). Returns True when the spec changed.

        The two halves take different write paths on purpose. The refs list is
        backend-owned (dev/81 Fix 2), so it goes through :meth:`mutate_refs`;
        routing it through ``update_project`` would have the on-disk section
        carried forward over the edit and silently undo the removal. Node
        metadata is not backend-owned, so it still takes the whole-spec write.
        Refs first: the later ``update_project`` then carries forward a section
        that already has the ref gone.
        """
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        from utk_curio.backend.app.projects.schemas import ProjectUpdate
        from utk_curio.backend.app.projects import services as project_services

        changed = False

        # 1. The refs list, through the section writer: a cleanup of the
        # dataflow itself, as the bindings' below is.
        hit: list[bool] = []

        def _drop(refs: list[dict[str, Any]], _hit: list[bool] = hit):
            kept = [
                r for r in refs
                if not (isinstance(r, dict) and dataset_id in (r.get("datasetId"), r.get("id")))
            ]
            if len(kept) == len(refs):
                return None
            _hit.append(True)
            return kept

        self.mutate_refs(dataflow_id, _drop, cleanup=True)
        if hit:
            changed = True

        # 2. Node-level bindings, through the whole-spec write.
        spec, _manifest = self._project_spec_and_manifest(dataflow_id)
        dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
        if not isinstance(dataflow, dict):
            return changed

        nodes_changed = False
        for node in dataflow.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            metadata = node.get("metadata")
            if not isinstance(metadata, dict):
                continue
            bindings = metadata.get("datasetRefs")
            if not isinstance(bindings, list) or dataset_id not in bindings:
                continue
            next_bindings = [b for b in bindings if b != dataset_id]
            if next_bindings:
                metadata["datasetRefs"] = next_bindings
            else:
                metadata.pop("datasetRefs", None)
            nodes_changed = True

        if nodes_changed:
            # A cleanup for the dataset's removal, not a save: a hosted guest's
            # removal clears its bindings as it clears its refs above.
            project_services.update_project(
                self.user,
                dataflow_id,
                ProjectUpdate(spec=spec, outputs=None, name=None, description=None, thumbnail_accent=None),
                cleanup=True,
            )
            changed = True

        return changed

    def lands_on(self, dataflow_id: str) -> str:
        """The dataflow a change to *dataflow_id*'s datasets is written to, as
        :meth:`mutate_refs` writes it: *dataflow_id* itself, or a hosted
        guest's own copy of it, made now (``projects/visitor_copies.py``)."""
        from utk_curio.backend.app.projects import visitor_copies

        if not visitor_copies.copies_for(self.user):
            return dataflow_id
        project, _store_key = self._dataflow_store(dataflow_id)
        return visitor_copies.for_request(self.user, project.id, make=True)

    def mutate_refs(self, dataflow_id: str, mutate, *, cleanup: bool = False) -> dict[str, Any]:
        """Atomically read-modify-write this dataflow's refs (dev/82).

        *mutate* receives the current refs under the per-project spec lock and
        returns the list to persist, or ``None`` for "no change". Dedicated
        section writer (dev/81 Fix 2) - NOT an update_project round-trip: that
        path carries the on-disk datasets section forward on every client save
        (backend ownership) and would undo these refs. The callback must be a
        pure list transform (it runs while the spec lock is held). A hosted
        guest's change is their own copy's, but a *cleanup*'s
        (``projects.services.mutate_dataflow_datasets``)."""
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        from utk_curio.backend.app.projects import services as project_services

        spec = project_services.mutate_dataflow_datasets(self.user, dataflow_id, mutate, cleanup=cleanup)
        if spec is None:
            raise DatasetCatalogError("Dataflow not found", 404)
        return spec

    def replace_refs(self, dataflow_id: str, refs: list[dict[str, Any]]) -> dict[str, Any]:
        """Whole-list variant of :meth:`mutate_refs` — for seeding/carry-over
        writes where the caller does not depend on the prior list."""
        return self.mutate_refs(dataflow_id, lambda _current: refs)

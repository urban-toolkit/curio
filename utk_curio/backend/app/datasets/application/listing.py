"""Catalog list, get, and preview."""

from __future__ import annotations

import logging
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from utk_curio.backend.app.common.safe_paths import real_path_within
from utk_curio.backend.app.datasets.domain.dedup import (
    catalog_facets,
    dedupe_items,
)
from utk_curio.backend.app.datasets.domain.catalog_dates import catalog_time
from utk_curio.backend.app.datasets.domain.catalog_item import loader_snippet
from utk_curio.backend.app.datasets.infrastructure.catalog_utils import looks_like_generated_filename
from utk_curio.backend.app.datasets.application.paths import PathResolver
from utk_curio.backend.app.datasets.application.export import (
    DOWNLOAD_MIMETYPES,
    _dataset_consumer_nodes_in_spec,
    _dataset_producer_in_spec,
    _download_extension,
    _download_name,
    _serialize_parquet_for_export,
)
from utk_curio.backend.app.datasets.domain.code_refs import (
    dataset_ids_in_code,
    dataset_widget_ids,
    node_code,
)
from utk_curio.backend.app.datasets.domain.computed import ComputedDatasetIndexer
from utk_curio.backend.app.datasets.domain.constants import OWN_PUBLISHER, SUPPORTED_SUFFIXES, is_layer_group_id
from utk_curio.backend.app.datasets.domain.layer_group import (
    build_layer_group_item,
    collapse_layer_groups,
    group_of,
    in_the_shared_catalog,
    layer_group_execution_format,
    members_of,
)
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
from utk_curio.backend.app.datasets.domain.manifest import shown_format
from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
from utk_curio.backend.app.datasets.repositories.local import LocalDatasetRepository
from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository
from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
from utk_curio.backend.app.datasets.domain.provenance import catalog_item_is_computed_provenance
from utk_curio.backend.app.datasets.repositories.registry import DatasetRegistryRepository
from utk_curio.backend.app.datasets.install.installer import (
    dataflow_segment_from_computed_id,
    node_segment_from_computed_id,
    sanitize_node_id_segment,
)

logger = logging.getLogger(__name__)


def _legacy_installed_alias(
    item_id: str | None, dataflow_id: str | None, installed_ids: set[str]
) -> str | None:
    """Match a computed item namespaced to the OPEN dataflow against a spec ref
    that still carries the legacy un-namespaced ``computed.<node>`` id (written
    before namespacing and not yet migrated).

    Pre-namespacing installs were same-dataflow only, so the alias applies only
    when the item's dataflow segment is the open dataflow's - never across
    dataflows, and never on a bare producer-node match (#168).
    """
    if not item_id or not dataflow_id:
        return None
    df_seg = dataflow_segment_from_computed_id(item_id)
    if df_seg is None or df_seg != sanitize_node_id_segment(dataflow_id):
        return None
    node_seg = node_segment_from_computed_id(item_id)
    if not node_seg:
        return None
    legacy_id = f"computed.{node_seg}"
    return legacy_id if legacy_id in installed_ids else None


def _output_named(path: str) -> str:
    """The output *path* names: its file name before any extension. A live
    output is its store id, and its install the store's file of it,
    ``<id>.parquet`` or ``<id>.json``; a store id has no dot."""
    return Path(path).name.split(".", 1)[0] if path else ""


def _sort_catalog_items(items: list[dict[str, Any]], sort: str) -> None:
    """Order a listing for the catalog's sort menu, the same way every time.

    "name": title (case-insensitive), then id. Anything else ("recent"):
    ``updatedAt`` newest first, read as a time (:func:`catalog_time`), then
    title, then id. Equal keys never fall back to the order the sources listed
    the items in: the user store lists its folders by name, and a computed
    dataset's folder name holds the project and node ids, which are new on
    every run (#764).
    """
    # Two stable passes: the tie-break ascending, then the time descending.
    items.sort(key=lambda item: ((item.get("title") or "").casefold(), item.get("id") or ""))
    if sort != "name":
        items.sort(key=lambda item: catalog_time(item.get("updatedAt")), reverse=True)


class CatalogListing:
    """Read-side catalog operations: list, get, preview, download, usage.

    Collaborators (repositories, computed indexer, preview service, and the
    shared :class:`PathResolver`) are injected by :class:`DatasetCatalogService`.
    """

    def __init__(
        self,
        *,
        user: Any | None,
        registry: DatasetRegistryRepository,
        local: LocalDatasetRepository,
        installed: InstalledDatasetRepository,
        user_store: UserDatasetRepository,
        computed: ComputedDatasetIndexer,
        preview_service: DatasetPreviewService,
        paths: PathResolver,
        owner: Any,
    ):
        self.user = user
        self.registry = registry
        self.local = local
        self.installed = installed
        self.user_store = user_store
        self.computed = computed
        self.preview_service = preview_service
        self._paths = paths
        # Facade back-reference: internal cross-method reads (get_dataset,
        # list_catalog, resolve_dataset_producer) resolve through the public
        # facade so a caller/test override of ``service.get_dataset`` is honored
        # exactly as it was under the former mixin design.
        self._owner = owner

    def list_catalog(
        self,
        *,
        dataflow_id: str | None = None,
        q: str | None = None,
        fmt: str | None = None,
        origin: str | None = None,
        sort: str = "recent",
        include_hub: bool = True,
        live_outputs: list[dict[str, Any]] | None = None,
        group_osm: bool = False,
        consumer_counts: bool = True,
    ) -> dict[str, Any]:
        """The Data Catalog's items for *dataflow_id* and its facets.
        *consumer_counts*: whether each item's ``consumerNodeCount``, the
        "N nodes consume" of its card, is counted, which reads every dataflow
        of the account (:meth:`_consumer_counts`). A read that shows no count,
        such as an agent's or a node run's, asks for none."""
        items: list[dict[str, Any]] = []
        if include_hub:
            items.extend(self.registry.list_items())
            # Workspace data (``<launch>/data``) and bundled sample data are
            # global, browsable sources like the hub - surface them in the
            # browse view so a dataset imported without an open dataflow (and
            # the shipped samples) are visible, not silently dropped.
            items.extend(self.local.list_items())
            # Account-level datasets registered in the user store - imported
            # AND computed alike (``user_store.list_items()`` lists every
            # account-level computed dataset) - so a register-only import or a
            # freshly-saved node output stays visible even when no project
            # references it. A dataset that IS installed in the open project
            # also appears via ``installed`` below; ``dedupe_items`` merges the
            # two by id (the ref row wins ``installed=True``).
            items.extend(self.user_store.list_items())
        if dataflow_id:
            items.extend(self._ref_paths_in_the_read_roots(self.installed.list_items(dataflow_id)))
            items.extend(self.computed.list_items(
                manifest=self._paths._project_manifest(dataflow_id),
                live_outputs=live_outputs,
                dataflow_id=dataflow_id,
            ))
            # This dataflow's own computed outputs live in the account store
            # (saved on generation, no project ref). Surface them here so they
            # appear in the open project's catalog - as available, not installed
            # - with their store metadata + lineage, even right after execution.
            # When include_hub is on, ``user_store.list_items()`` above already
            # lists every account-level computed dataset (this dataflow's
            # included), so only add the scoped set when the hub sources are off.
            if not include_hub:
                items.extend(self.user_store.list_dataflow_computed_items(dataflow_id))
        elif live_outputs:
            # No project yet (unsaved new dataflow) but live outputs provided -
            # still show computed items so outputs are visible immediately.
            items.extend(self.computed.list_items(live_outputs=live_outputs))

        inst_items = self.installed.list_items(dataflow_id)
        installed_ids = {item["id"] for item in inst_items if item.get("id")}

        # Map installed dataset id → the output its install was made from, for
        # computed datasets. Keyed on the FULL (namespaced) id - never the bare
        # producerNodeId: node ids recur across dataflows (Duplicate Project,
        # trill re-import), and a bare-node match falsely marks another
        # dataflow's dataset as installed here (#168). Comparing outputs
        # detects that the node re-ran since the last install ("Reinstall").
        installed_computed_filenames: dict[str, str] = {}
        for inst_item in inst_items:
            iid = inst_item.get("id")
            if iid and inst_item.get("origin") == "computed":
                installed_computed_filenames[iid] = _output_named(inst_item.get("path") or "")

        for item in items:
            item_id = item.get("id")
            matched_id: str | None = None
            if item_id and item_id in installed_ids:
                item["installed"] = True
                matched_id = item_id
            elif item.get("origin") == "computed":
                matched_id = _legacy_installed_alias(item_id, dataflow_id, installed_ids)
                if matched_id is not None:
                    item["installed"] = True
            if matched_id is not None and item.get("origin") == "computed":
                # Only flag needsReinstall when the node produced a NEW output
                # file after the last install (filenames differ).  If the
                # filename is unchanged the node has not been re-executed and
                # the "Reinstall" button should not appear.
                current_filename = _output_named(item.get("path") or "")
                installed_filename = installed_computed_filenames.get(matched_id) or ""
                if current_filename and installed_filename and current_filename != installed_filename:
                    item["needsReinstall"] = True

        # NOTE: ``installed`` is derived ONLY from the dataflow's spec refs
        # (``installed_ids`` / the legacy alias match above). An earlier
        # ``_mark_user_store_computed_installs`` step also flagged rows whose
        # legacy ``computed.<node>@1`` store dir merely existed on disk - a
        # bridge from the auto-install era. Under the account-catalog model
        # every saved computed output has a store dir, so disk existence means
        # "available", never "installed"; the marker produced phantom installed
        # rows whose Uninstall then 404d (no ref to remove).

        # Whether the user put this dataset in "all projects". A property of the
        # ACCOUNT, so it is independent of `installed`, which is derived from
        # one dataflow's spec refs.
        #
        # This is what the palette and the drawer need when there is no dataflow
        # yet: a dataflow is created on its first save, so `installed` is false
        # for everything and both surfaces rendered empty - even for datasets
        # the user had just added to every project. They are in this one too,
        # the moment it exists.
        try:
            from utk_curio.backend.app.datasets import defaults as dataset_defaults

            in_all = (
                dataset_defaults.load_dataset_defaults(self._paths._user_key())
                if self.user is not None
                else set()
            )
        except Exception:  # noqa: BLE001 - a listing must not fail on this
            in_all = set()
        for item in items:
            item["inAllProjects"] = item.get("id") in in_all

        items = dedupe_items(items)
        self._name_their_dataflows(items)

        # A computed dataset published to the hub keeps the title captured at
        # publish time (often the raw generated filename). When browsing from a
        # dataflow other than the producer's, only that stale hub row is listed,
        # so adopt the friendly node title from the user's store copy (same dir,
        # keyed on the producing node) when the listed title looks generated.
        try:
            self._prefer_user_store_computed_title(items, self._paths._user_key())
        except DatasetCatalogError:
            logger.warning(
                "Could not resolve friendly computed titles from the user store; "
                "continuing with the listed titles.",
                exc_info=True,
            )

        # Enrich computed items: resolve their bare filename to an absolute path
        # so the loader snippet points to a real file.  This must happen after
        # deduplication so we don't do wasted work on duplicates.
        #
        # Also covers legacy "fat refs" stored in old project specs: those refs
        # carry a ``curio://outputs/`` URI but may have ``origin == "imported"``
        # (or no origin at all) because they predate the ``origin`` field.
        #
        # Which of the outputs they name the caller may read is asked once,
        # for all of them, before any is resolved.
        self._paths.readable_outputs(
            str(item.get("uri"))[len("curio://outputs/"):]
            for item in items
            if str(item.get("uri") or "").startswith("curio://outputs/")
        )
        for item in items:
            uri = item.get("uri") or ""
            is_outputs_uri = uri.startswith("curio://outputs/")
            if item.get("origin") == "computed" or is_outputs_uri:
                # Auto-installed copies already carry an absolute path into the
                # user's dataset store - keep it (don't replace it with the
                # ephemeral shared-data parquet used only for live discovery),
                # but ONLY when it resolves inside an allowed read root. The
                # path is not trustworthy: a malicious ``liveOutputs`` entry has
                # its ``filename`` copied verbatim into ``item["path"]`` by
                # ``ComputedDatasetIndexer``, so an entry like
                # ``{"filename": "/etc/passwd"}`` would otherwise be echoed back
                # here - disclosing an absolute path and acting as a
                # file-existence oracle in the listing/detail response, even
                # though preview/download are separately gated by
                # ``_resolve_item_path``. Confining it to the same roots is the
                # chokepoint that closes that leak (#143 follow-up).
                path_val = item.get("path") or ""
                contained = bool(path_val) and self._paths._contained_path(path_val) is not None
                if path_val and contained and Path(path_val).is_file():
                    item["loaderSnippet"] = loader_snippet(
                        item["format"], path_val, dataset_id=item.get("id")
                    )
                    continue
                resolved = self._paths._resolve_computed_output_path(item)
                if resolved:
                    # A live output's format is its stored file's, whatever
                    # data type the request named for it: a dict or list
                    # output is kept as ``<id>.json.zlib``, the JSON it holds.
                    if resolved.endswith(".json.zlib"):
                        item["format"] = "json"
                    elif Path(resolved).suffix.lower() in SUPPORTED_SUFFIXES:
                        item["format"] = SUPPORTED_SUFFIXES[Path(resolved).suffix.lower()]
                    item["path"] = resolved
                    item["loaderSnippet"] = loader_snippet(
                        item["format"], resolved, dataset_id=item.get("id")
                    )
                elif is_outputs_uri:
                    # The URI looks like an output but it didn't resolve to a
                    # real file in the shared dir. Drop a stale relative path,
                    # and drop an absolute path that escapes the allowed roots
                    # (the attacker case above) so the response never carries a
                    # leaked path. A *contained* absolute path is a legitimate
                    # installed dataset whose file is momentarily missing -
                    # leave it so the loader snippet still points at the right
                    # place once it reappears.
                    abs_uncontained = bool(path_val) and Path(path_val).is_absolute() and not contained
                    if not path_val or not Path(path_val).is_absolute() or not contained:
                        item["path"] = None
                        # Emit the id call even with no resolvable path: the id
                        # may still resolve at execution time (e.g. the file
                        # reappears or another tier can serve it).
                        item["loaderSnippet"] = loader_snippet(
                            item["format"], None, dataset_id=item.get("id")
                        )
                    if abs_uncontained:
                        # The same out-of-root absolute path is embedded verbatim
                        # in the ``curio://outputs/<filename>`` URI (the filename
                        # is attacker-controlled via ``liveOutputs``). Drop it so
                        # no out-of-root absolute path is reflected anywhere in
                        # the listing/detail response.
                        item["uri"] = None

        # NOTE: we deliberately do NOT collapse computed datasets by data-file
        # basename here. Distinct saved records (e.g. an Autark map output and its
        # baseline-compute / modified-compute siblings) live in their own
        # ``computed.<node>@1`` dirs with distinct ids, but often share a generated
        # filename - basename-collapsing silently hid all but the "richest" one
        # until the others were deleted. ``dedupe_items`` (by dataset id, above)
        # already merges the only legitimate duplicates: the same dataset's hub
        # registry row and its installed/live copy. Every distinct record must
        # stay visible - the list reflects the actual saved datasets.

        # Fold the per-layer OSM datasets of one import into a single
        # bundle-shaped group entry for grouped surfaces (the catalog drawer).
        # Other surfaces (e.g. the node palette) keep the individual layers so
        # each stays independently draggable/installable.
        if group_osm:
            items = collapse_layer_groups(items)

        # Surrounding whitespace is not part of the needle (#231). Settled here,
        # the single chokepoint, because the two callers disagreed: the HTTP route
        # passes ``request.args`` through raw while the agent tool (``agents/tools
        # .py::_param``) already strips. A whitespace-only query is therefore no
        # query at all, rather than one that matches nothing.
        needle = (q or "").strip().casefold()
        if needle:
            items = [
                item for item in items
                if needle in " ".join([
                    item.get("title") or "",
                    (item.get("fromDataflow") or {}).get("name") or "",
                    item.get("description") or "",
                    item.get("sourceLabel") or "",
                    item.get("path") or "",
                    " ".join(item.get("tags") or []),
                ]).casefold()
            ]

        # Facet counts should reflect the same universe as search (q), not the
        # narrowed list after format/origin filters - otherwise rails show zeros
        # or misleading counts while other filters are active.
        facets = catalog_facets(items)

        if fmt:
            items = [item for item in items if shown_format(item.get("format"), item.get("collection")) == fmt]
        if origin:
            if origin == "imported":
                items = [item for item in items if not catalog_item_is_computed_provenance(item)]
            elif origin == "computed":
                items = [item for item in items if catalog_item_is_computed_provenance(item)]
            else:
                items = [item for item in items if item.get("origin") == origin]

        # Real "N nodes consume" count for the browse cards. The persisted
        # ``consumerNodeIds`` ref is structurally empty, so derive the count from
        # the same cross-project graph resolver that powers ``dataset_usage``.
        # Best-effort: never fail the listing because usage couldn't be resolved.
        # It reads every dataflow of the account, so only a listing that shows
        # the count asks for it (*consumer_counts*); the others leave each item
        # as it was built.
        if consumer_counts:
            try:
                counts = self._consumer_counts(
                    {item["id"]: group_of(item) for item in items if item.get("id")}
                )
            except DatasetCatalogError:
                logger.warning(
                    "Could not resolve dataset consumer counts; browse cards will show 0.",
                    exc_info=True,
                )
                counts = {}
            for item in items:
                item["consumerNodeCount"] = counts.get(item.get("id"), 0)

        _sort_catalog_items(items, sort)

        return {"items": items, "facets": facets}

    def _ref_paths_in_the_read_roots(self, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A dataflow's dataset refs as listed (*refs*), each path that no
        read root holds dropped. A ref with no folder carries its file's path
        in the dataflow's spec, which a client may have written, so such a
        path is never listed, nor read or published from where it points: the
        rule the computed items below follow for a live output's path. A ref
        to a live output (``curio://outputs/``) is left to that check."""
        for item in refs:
            path_value = str(item.get("path") or "")
            if (
                not path_value
                or path_value.startswith("curio://")
                or str(item.get("uri") or "").startswith("curio://outputs/")
            ):
                continue
            if self._paths._contained_path(path_value) is None:
                item["path"] = None
        return refs

    def _name_their_dataflows(self, items: list[dict[str, Any]]) -> None:
        """Say of each output that a dataflow of the caller's own saved which
        one (``fromDataflow``), by the name it has now: the output's record
        holds the one it had as it was saved. An output outlives its dataflow,
        so one whose dataflow was deleted says so, by the name in its record. A
        dataset that another account published says nothing of its dataflow, nor
        does a copy of an output that another account's dataflow saved: the
        name in its record (``producerDataflowName``), which the details'
        Lineage tab shows, is left out."""
        made = [item for item in items if item.get("producerDataflowId")]
        if self.user is None or not made:
            return
        from utk_curio.backend.app.datasets.repositories import index as index_repo
        from utk_curio.backend.app.projects import repositories as projects_repo
        from utk_curio.backend.app.projects import visitor_copies

        names = projects_repo.names_for_user(self.user.id)
        # Those that are none of the caller's now: deleted, or another
        # account's, which copies made before ``editor_requests._copy`` left
        # it out still name.
        unknown = {item["producerDataflowId"] for item in made} - names.keys()
        others = projects_repo.existing(unknown) if unknown else set()
        rows = index_repo.safe_sync_rows_by_dir(self._paths._user_key()) if unknown else {}
        for item in made:
            dataflow_id = item["producerDataflowId"]
            name, deleted = names.get(dataflow_id), False
            if name is None:
                row = rows.get(item.get("dirName"))
                if dataflow_id in others or row is None or row.publisher != OWN_PUBLISHER:
                    item["producerDataflowName"] = None
                    continue
                # A hosted guest's copy of a dataflow is no row, deleted or not.
                name, deleted = item.get("producerDataflowName"), not visitor_copies.a_visitors(dataflow_id)
            item["fromDataflow"] = {"id": dataflow_id, "name": name, "deleted": deleted}

    def _prefer_user_store_computed_title(
        self, items: list[dict[str, Any]], user_key: str
    ) -> None:
        """For computed datasets whose listed ``title`` looks like a raw generated
        filename, adopt the friendlier name from the user's store copy (same
        ``dirName``, keyed on the producing node) so the producing-node title
        shows regardless of which dataflow is open. Best-effort per item: a
        missing/unreadable manifest, or one whose own name is also generated,
        leaves the item untouched (the UI then falls back to ``dirName``)."""
        from utk_curio.backend.app.datasets.domain.manifest import (
            ManifestError,
            load_dataset_manifest,
        )
        from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

        for item in items:
            if not catalog_item_is_computed_provenance(item):
                continue
            dir_name = item.get("dirName")
            title = item.get("title")
            if not dir_name or not looks_like_generated_filename(title):
                continue
            try:
                manifest = load_dataset_manifest(dataset_dir(user_key, dir_name))
            except (ManifestError, OSError, ValueError):
                continue
            friendly = (manifest.name or "").strip()
            if friendly and not looks_like_generated_filename(friendly):
                item["title"] = friendly

    def get_dataset(
        self,
        dataset_id: str,
        *,
        dataflow_id: str | None = None,
        live_outputs: list[dict[str, Any]] | None = None,
        resolve_producer: bool = False,
        consumer_counts: bool = True,
    ) -> dict[str, Any]:
        """The Data Catalog's item *dataset_id*, as :meth:`list_catalog` lists
        it for *dataflow_id*. *consumer_counts*, as for the listing: a lookup
        that shows no count, such as a node run's of a collection, asks for
        none."""
        # A synthetic OSM group id resolves to a bundle-shaped item built from
        # its member layers (which the un-collapsed listing still exposes).
        if is_layer_group_id(dataset_id):
            members = self._layer_group_members(dataset_id, dataflow_id=dataflow_id, live_outputs=live_outputs)
            if not members:
                raise DatasetCatalogError("Dataset not found", 404)
            return build_layer_group_item(dataset_id, members)

        # ``include_hub=True`` is a strict superset of ``include_hub=False`` (it
        # only *adds* the hub registry items), so a single pass finds any id -
        # no need for the historical two-pass scan.
        result = self._owner.list_catalog(
            dataflow_id=dataflow_id, include_hub=True, live_outputs=live_outputs, consumer_counts=consumer_counts,
        )
        for item in result["items"]:
            if item["id"] == dataset_id:
                if resolve_producer:
                    self._backfill_authoritative_producer(item)
                return item
        raise DatasetCatalogError("Dataset not found", 404)

    def _backfill_authoritative_producer(self, item: dict[str, Any]) -> None:
        """Augment a computed dataset item with its authoritative producer.

        A computed dataset opened from a dataflow that only *imported* it carries
        that dataflow's ref, whose ``producerNodeId`` is ``null`` - the producing
        node lives in another dataflow. Resolve the real producer (node + type +
        producing dataflow) across all the user's projects so the Dataset Details
        page shows the same generating node as the dataset's producing record,
        regardless of where it was opened from. Mutates *item* in place.
        """
        if not catalog_item_is_computed_provenance(item):
            return
        producer = self._owner.resolve_dataset_producer(item.get("id") or "")
        if producer is None:
            return
        # Don't clobber a producer id already resolved from the open (producing)
        # dataflow - it is identical to the authoritative one. Always surface the
        # node type and producing dataflow so the cross-dataflow case can render.
        if not item.get("producerNodeId"):
            item["producerNodeId"] = producer["nodeId"]
        item["producerNodeType"] = producer.get("nodeType")
        item["producerDataflowId"] = producer.get("dataflowId")
        item["producerDataflowName"] = producer.get("dataflowName")
        item["origin"] = "computed"

    def resolve_dataset_producer(self, dataset_id: str) -> dict[str, Any] | None:
        """Authoritative producer of a computed dataset, resolved across ALL of
        the user's projects (not just the open dataflow).

        Returns ``{nodeId, nodeType, dataflowId, dataflowName}`` for the first
        dataflow whose nodes actually produce *dataset_id*, or ``None`` (the
        dataset is not computed, or no producing node exists anywhere). Mirrors
        the cross-project scan in :meth:`dataset_usage`.
        """
        if not dataset_id.startswith("computed."):
            return None
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        from utk_curio.backend.app.projects import repositories as projects_repo
        from utk_curio.backend.app.projects import storage as project_storage

        user_key = self._paths._user_key()
        for project in projects_repo.list_for_user(self.user.id):
            spec = project_storage.read_spec(user_key, project.id) or {}
            producer = _dataset_producer_in_spec(spec, dataset_id, project.id)
            if producer is not None:
                return {
                    **producer,
                    "dataflowId": project.id,
                    "dataflowName": project.name,
                }
        return None

    def resolve_execution_paths(
        self,
        dataset_ids: list[str],
        *,
        dataflow_id: str | None = None,
        formats: dict[str, dict[str, str]] | None = None,
        unavailable: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Resolve dataset ids to absolute data-file paths for code execution.

        Powers the ``curio_load_data("<id>")`` and ``curio_data_path("<id>")``
        calls in generated loader nodes: ``/processPythonCode`` scans the code
        for id literals, resolves them here, and forwards the mapping to the
        sandbox. When *formats* is given it is filled, in the same pass, with
        how the sandbox reads each resolved id (``execution_format``). One catalog listing
        pass serves every id, and each path goes through the same
        containment-guarded ``_resolve_item_path`` used by preview/download, so
        the mapping can only ever contain paths the authenticated user may
        read. Ids that don't resolve are omitted - the sandbox raises a clear
        per-id error for those at call time. When *unavailable* is given, it
        is filled with why each id whose file Curio downloads on first use
        could not be had: the download's own message (``left_out_files``),
        which a run reports where the sandbox would only say the dataset is
        not available.

        Account-store ids resolve straight from the dataset index, so the common
        case (a loader node reading an imported or computed dataset) costs a
        keyed lookup instead of a full catalog listing on every node execution.
        Anything the index doesn't know - hub, workspace files, live outputs -
        falls back to the listing below. A listing that fails, logged, leaves
        those ids out and keeps the ones the index resolved.

        A layer group's id (an OSM extract, a GeoPackage of several layers)
        names no file: it resolves to its layers, each id to its own path,
        and *formats* gets the group's entry, which names its layers in the
        group card loader's order (``layer_group_execution_format``), so
        ``curio_load_data("<group id>")`` reads them all.

        For an editor the owner invited, a dataset the dataflow lists from the
        owner's store resolves there first, before the editor's own index: a
        dataset of the editor's the owner added to her dataflow is her copy of
        it, under its own id (``editor_requests.apply``), which his runs read
        as hers do. What the shared catalog holds resolves there for both, so
        one of them reuses what the other's run made of it.
        """
        if not dataset_ids:
            return {}
        from utk_curio.backend.app.datasets.domain.catalog_item import execution_format
        from utk_curio.backend.app.datasets.domain.errors import DatasetFileUnavailable

        resolved: dict[str, str] = {}

        def resolve(dataset_id: str, item: dict[str, Any]) -> None:
            try:
                path = self._paths._resolve_item_path(item)
            except DatasetFileUnavailable as exc:
                # A file Curio downloads on first use that could not be had.
                if unavailable is not None:
                    unavailable.setdefault(dataset_id, str(exc))
                logger.warning("Dataset %s could not be had: %s", dataset_id, exc)
                return
            except Exception:  # noqa: BLE001 - one bad item must not drop the rest
                logger.warning(
                    "Could not resolve execution path for dataset %s", dataset_id,
                    exc_info=True,
                )
                return
            if path and Path(path).is_file():
                resolved[dataset_id] = path
                if formats is not None:
                    formats[dataset_id] = execution_format(item)

        owners = {
            dataset_id: item for dataset_id, item in self._listed_from_the_owners_store(dataflow_id).items()
            if not in_the_shared_catalog(item)
        }
        for dataset_id in dataset_ids:
            if dataset_id in owners:
                resolve(dataset_id, owners[dataset_id])
        pending = self._resolve_execution_paths_from_index(
            [dataset_id for dataset_id in dataset_ids if dataset_id not in resolved], resolved, formats,
        )
        if not pending:
            return resolved

        try:
            result = self._owner.list_catalog(dataflow_id=dataflow_id, include_hub=True, consumer_counts=False)
        except Exception:  # noqa: BLE001 - what the index resolved still runs
            logger.warning(
                "Could not list the Data Catalog of dataflow %s to resolve datasets %s; "
                "the run gets the %d the dataset index resolved",
                dataflow_id, pending, len(resolved), exc_info=True,
            )
            return resolved
        items = [item for item in result["items"] if item.get("id")]
        by_id = {item["id"]: item for item in items}

        for dataset_id in pending:
            if is_layer_group_id(dataset_id):
                members = members_of(dataset_id, items)
                for member in members:
                    if member["id"] not in resolved:
                        # A layer the dataflow lists from the owner's store is hers.
                        resolve(member["id"], owners.get(member["id"], member))
                if members and formats is not None:
                    formats[dataset_id] = layer_group_execution_format(members)
                continue
            item = by_id.get(dataset_id)
            if item is not None:
                resolve(dataset_id, item)
        return resolved

    def _listed_from_the_owners_store(self, dataflow_id: str | None) -> dict[str, dict[str, Any]]:
        """For an editor the owner invited, the datasets *dataflow_id* lists
        from the owner's store, by id, each as the dataflow's listing gives
        it: the folders of hers the catalog then reads
        (``InstalledDatasetRepository.listed_folders``). Each one's path is
        the real path its check found in one of those folders, which a run
        and the records beside its file are read from. None for the owner,
        whose store is her own, and none for a dataflow the reader does not
        edit."""
        if not dataflow_id or self.user is None:
            return {}
        try:
            _project, store_key = self.installed._dataflow_store(dataflow_id)
            if store_key == self._paths._user_key():
                return {}
            refs = self.installed.list_items(dataflow_id)
        except Exception:  # noqa: BLE001 - a dataflow the reader does not edit lists nothing here
            return {}
        listed: dict[str, dict[str, Any]] = {}
        for item in refs:
            if not item.get("id") or not item.get("path"):
                continue
            real = real_path_within(str(item["path"]), self.installed.listed_folders)
            if real is not None:
                listed[str(item["id"])] = {**item, "path": real.as_posix()}
        return listed

    def _resolve_execution_paths_from_index(
        self,
        dataset_ids: list[str],
        resolved: dict[str, str],
        formats: dict[str, dict[str, str]] | None = None,
    ) -> list[str]:
        """Fill *resolved* from the dataset index; return the ids still pending.

        Same security property as the listing path: the file must exist AND sit
        inside an allowed read root. ``data_file`` comes from a manifest on disk
        and is not containment-checked when it is written, so the
        ``_contained_path`` guard is applied here too - never skipped just
        because the row came from the index. And as the listing does, a hosted
        guest's own dataset in the guest account's store resolves for that
        guest alone (``UserDatasetRepository._lists``).
        """
        from utk_curio.backend.app.datasets.repositories import index as index_repo

        if self.user is None:
            return list(dataset_ids)
        try:
            user_key = self._paths._user_key()
        except DatasetCatalogError:
            return list(dataset_ids)

        by_dir = index_repo.safe_sync_rows_by_dir(user_key)
        if not by_dir:
            return list(dataset_ids)
        rows = {row.dataset_id: row for row in by_dir.values()}

        from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

        pending: list[str] = []
        for dataset_id in dataset_ids:
            row = rows.get(dataset_id)
            if row is None or not self.user_store.lists_row(user_key, row):
                pending.append(dataset_id)
                continue
            try:
                candidate = (dataset_dir(user_key, row.dir_name) / row.data_file).resolve()
            except Exception:  # noqa: BLE001 - bad dir/data_file: try the listing
                pending.append(dataset_id)
                continue
            if not candidate.is_file():
                pending.append(dataset_id)
                continue
            contained = self._paths._contained_path(candidate.as_posix())
            # A bundle with a part outside the folders datasets are read from
            # is not available, as through the listing
            # (``PathResolver._reads_its_parts``).
            if contained and self._paths._reads_its_parts({"format": row.format}, contained):
                resolved[dataset_id] = contained
                if formats is not None:
                    from utk_curio.backend.app.datasets.domain.catalog_item import execution_format

                    formats[dataset_id] = execution_format({
                        "format": row.format,
                        "layerName": row.layer_name,
                        "discoverySource": bool(row.discovery_source_json),
                    })
            # A path outside the allowed roots is refused outright (logged by
            # _contained_path); it must not fall through to another resolver.
        return pending

    def preview(
        self,
        dataset_id: str,
        *,
        dataflow_id: str | None = None,
        live_outputs: list[dict[str, Any]] | None = None,
        row_limit: int = 50,
        offset: int = 0,
        part_index: int | None = None,
    ) -> dict[str, Any]:
        # An OSM group previews as a bundle: one tab (part) per member layer.
        if is_layer_group_id(dataset_id):
            return self._preview_layer_group(
                dataset_id,
                dataflow_id=dataflow_id,
                live_outputs=live_outputs,
                row_limit=row_limit,
                offset=offset,
                part_index=part_index,
            )
        item = deepcopy(self._owner.get_dataset(
            dataset_id,
            dataflow_id=dataflow_id,
            live_outputs=live_outputs,
        ))
        # Always replace ``path`` with the resolved, containment-checked path.
        # A ``None`` result means the stored path could not be safely resolved
        # (e.g. an attacker-supplied absolute path like ``/etc/passwd`` injected
        # via ``liveOutputs``); the preview service then reports the dataset as
        # unavailable instead of reading the raw path off disk.
        item["path"] = self._paths._resolve_item_path(item)
        # A collection's files are found by the id its rows are named by: the
        # item's, whose index this is.
        collection = (
            self._collection_files(item["id"], dataflow_id) if item.get("format") == "collection" else None
        )
        return self.preview_service.preview(
            item, row_limit=row_limit, offset=offset, part_index=part_index, collection=collection,
        )

    def _collection_files(self, dataset_id: str, dataflow_id: str | None) -> dict[str, Any]:
        """Where collection *dataset_id*'s files are for node code of this
        account in *dataflow_id*, found as a run finds them
        (``exec_collections.resolve_collections``), so its preview shows the
        ``path`` node code gets; ``{}`` when none is found."""
        from utk_curio.backend.app.discovery.application.exec_collections import resolve_collections

        try:
            found = resolve_collections(
                [dataset_id], self._paths._user_key(), user=self.user, dataflow_id=dataflow_id,
            )
        except Exception:  # noqa: BLE001 - the index previews whatever its files
            logger.warning("Could not find where collection %s's files are", dataset_id, exc_info=True)
            return {}
        return found.get(dataset_id) or {}

    def _layer_group_members(
        self,
        group_id: str,
        *,
        dataflow_id: str | None = None,
        live_outputs: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """The individual layer items of an OSM group, in canonical tab order.

        Uses the un-collapsed listing (``group_osm=False``) so the member
        datasets - each carrying ``groupId`` - are visible and enriched with
        installed state + resolved paths.
        """
        result = self._owner.list_catalog(
            dataflow_id=dataflow_id, include_hub=True, live_outputs=live_outputs
        )
        return members_of(group_id, result["items"])

    def _preview_member(
        self, member: dict[str, Any], *, row_limit: int, offset: int
    ) -> dict[str, Any]:
        item = deepcopy(member)
        item["path"] = self._paths._resolve_item_path(item)
        return self.preview_service.preview(item, row_limit=row_limit, offset=offset)

    def _preview_layer_group(
        self,
        group_id: str,
        *,
        dataflow_id: str | None,
        live_outputs: list[dict[str, Any]] | None,
        row_limit: int,
        offset: int,
        part_index: int | None,
    ) -> dict[str, Any]:
        members = self._layer_group_members(
            group_id, dataflow_id=dataflow_id, live_outputs=live_outputs
        )
        if not members:
            raise DatasetCatalogError("Dataset not found", 404)
        if part_index is not None:
            if part_index < 0 or part_index >= len(members):
                raise DatasetCatalogError("Invalid part index", 400)
            part_preview = self._preview_member(
                members[part_index], row_limit=row_limit, offset=offset
            )
            return {**part_preview, "bundle": True, "partIndex": part_index}
        # Overview: first page of every layer, one tab per layer.
        parts: list[dict[str, Any]] = []
        for member in members:
            preview = self._preview_member(member, row_limit=row_limit, offset=0)
            parts.append({
                "label": member.get("layerName") or member.get("title"),
                "format": member.get("format"),
                "kind": "geodataframe",
                **preview,
            })
        return {
            "schema": {
                "bundleParts": [
                    {"label": p["label"], "format": p["format"], "kind": p.get("kind")}
                    for p in parts
                ]
            },
            "rows": [],
            "rowLimit": row_limit,
            "offset": 0,
            "totalRows": len(members),
            "truncated": False,
            "bundle": True,
            "parts": parts,
        }

    def extent(self, dataset_id: str) -> dict[str, Any]:
        """The WGS84 box a dataset covers, or ``{"box": None}`` when it has none.

        What the Discovery Catalog's area field offers as "the extent of a
        dataset in your Data Catalog".
        """
        from utk_curio.backend.app.datasets.application.extent import dataset_extent

        item = self._owner.get_dataset(dataset_id)
        resolved = self._paths._resolve_item_path(item)
        box = dataset_extent(Path(resolved), str(item.get("format") or "")) if resolved else None
        return {"datasetId": dataset_id, "title": item.get("title") or dataset_id, "box": box}

    def download_target(
        self,
        dataset_id: str,
        *,
        dataflow_id: str | None = None,
        live_outputs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Resolve a dataset's data file for download/export.

        Returns the absolute filesystem path plus a suggested attachment name
        and mimetype. The serialized file is streamed as-is, so a parquet
        dataset exports the parquet binary, a CSV exports the CSV, etc.

        A dataset of several parts, a bundle, a live output of several parts
        or a layer group, exports as one zip of its parts
        (``bundle_export``), written to a folder of its own that the answer
        names as ``cleanup``, for the route to remove as soon as its response
        holds the zip open. A live output is read only if the caller may read
        it, as a single one is.

        A Parquet dataset's GeoJSON or CSV, or a zip, whose read cannot be
        made now (``reads.ReadRefused``, 503) is refused with that status, in
        the refusal's words, which the route answers.
        """
        from utk_curio.backend.app.datasets.application import bundle_export

        if is_layer_group_id(dataset_id):
            members = self._layer_group_members(
                dataset_id, dataflow_id=dataflow_id, live_outputs=live_outputs
            )
            if not members:
                raise DatasetCatalogError("Dataset not found", 404)
            title = build_layer_group_item(dataset_id, members).get("title") or dataset_id
            return bundle_export.layer_group_zip(title, members, self._paths._resolve_item_path)

        item = deepcopy(self._owner.get_dataset(
            dataset_id,
            dataflow_id=dataflow_id,
            live_outputs=live_outputs,
        ))
        live = self._live_output_of(item)
        if live is not None:
            zipped = bundle_export.live_bundle_zip(item.get("title") or dataset_id, live)
            if zipped is not None:
                return zipped
        if item.get("format") == "bundle":
            resolved = self._paths._resolve_item_path(item)
            if not resolved or not Path(resolved).is_file():
                raise DatasetCatalogError("Dataset file is not available for export.", 404)
            return bundle_export.saved_bundle_zip(item.get("title") or dataset_id, resolved)
        if item.get("format") == "collection":
            raise DatasetCatalogError(
                "A collection cannot be exported as a single file: its files stay in "
                "its Discovery Catalog source.",
                400,
            )
        resolved = self._paths._resolve_item_path(item)
        if not resolved or not Path(resolved).is_file():
            raise DatasetCatalogError("Dataset file is not available for export.", 404)

        path = Path(resolved)
        fmt = item.get("format")
        title = item.get("title") or dataset_id

        if fmt == "parquet":
            # Parquet is an internal storage format. Export the deserialized data
            # in the type it represents (GeoJSON for geospatial data, CSV for
            # plain tabular data) so it matches the table/map preview.
            from utk_curio.sandbox.reads import ReadRefused

            try:
                data, extension, mimetype = _serialize_parquet_for_export(path)
            except Exception as exc:  # noqa: BLE001
                # A read that cannot be made now keeps its refusal, which
                # the route answers 503 in its words; any other failure is 500.
                if isinstance(exc, ReadRefused) and exc.status == 503:
                    raise
                raise DatasetCatalogError(
                    f"Could not serialize parquet dataset for export: {exc}",
                    500,
                ) from exc
            return {
                "download_name": _download_name(title, extension),
                "mimetype": mimetype,
                "data": data,
            }

        if path.name.endswith(".json.zlib"):
            # A dict or list output is kept compressed: it exports as the
            # JSON it holds, up to the size ``json_zlib_bytes`` reads.
            import zlib

            from utk_curio.backend.app.datasets.infrastructure.file_meta import JsonTooLarge, json_zlib_bytes

            try:
                data = json_zlib_bytes(path)
            except JsonTooLarge as exc:
                raise DatasetCatalogError(
                    f"This dataset holds more than {exc.limit} of JSON, more than Export sends.", 400,
                ) from exc
            except zlib.error as exc:
                raise DatasetCatalogError(f"Could not decompress dataset for export: {exc}", 500) from exc
            return {
                "download_name": _download_name(title, ".json"),
                "mimetype": DOWNLOAD_MIMETYPES[".json"],
                "data": data,
            }

        # The file is read at the real path its check found; the download is
        # named, as before, by the path the dataset names when that leads to
        # the same file.
        named = str(item.get("path") or "")
        if not named or named.startswith("curio://") or Path(os.path.realpath(named)) != Path(resolved):
            named = resolved
        extension = _download_extension(Path(named), fmt)
        return {
            "download_name": _download_name(title, extension),
            "mimetype": DOWNLOAD_MIMETYPES.get(extension),
            "path": resolved,
        }

    def _live_output_of(self, item: dict[str, Any]) -> str | None:
        """The artifact id of the live output *item* is (``curio://outputs/``),
        or None for any other item. One the caller may not read is not found,
        as a single live file is (``PathResolver.readable_outputs``)."""
        from utk_curio.backend.app.datasets.install.bundle import _bare_artifact_id

        uri = str(item.get("uri") or "")
        if not uri.startswith("curio://outputs/"):
            return None
        art_id = _bare_artifact_id(uri[len("curio://outputs/"):])
        if art_id is None:
            return None
        if art_id not in self._paths.readable_outputs([art_id]):
            raise DatasetCatalogError("Dataset file is not available for export.", 404)
        return art_id

    def dataset_usage(
        self, dataset_id: str, *, include_code_refs: bool = True, dir_name: str | None = None
    ) -> list[dict[str, Any]]:
        """Dataflows across the user's projects that use *dataset_id*.

        Powers the standalone catalog detail page, which has no live canvas:
        a dataflow "uses" a dataset when its persisted spec references it via a
        ``dataflow.datasets`` ref, a node's ``metadata.datasetRefs`` binding, or
        the node that produced it (computed datasets are consumed by their
        downstream nodes through edges). Returns
        ``[{dataflowId, dataflowName, nodeCount, nodes: [{nodeId, nodeType}]}]``
        sorted by name.

        Scans every project the user has. This used to take an
        *include_archived* flag: the destructive gates - delete's ref strip and
        uninstall's orphan-dir check - had to widen the scan to archived
        projects or they destroyed data an archived project still used (#176).
        Archive was removed in #261 and its migration purged every archived
        row, so there is no longer a class of project this scan can miss. **If
        a soft-deleted or hidden project state is ever reintroduced, this scan
        must see it** - that is what #176 was about.

        *include_code_refs* is what the destructive gates turn off. Reporting a
        dataset as used because a node's source names it is right for the detail
        page, but applying a dataset writes ``curio_data_path("<id>")`` into
        that source, so counting it as usage made uninstall a no-op for the
        ordinary apply-then-uninstall flow: the folder stayed, the card stayed,
        and the promise that uninstalling removes every trace stopped being
        true. The gate asks about bindings and refs only; the UI warns about the
        code mentions first instead (see ``uninstall_dataset``).

        *dir_name*: only a ref naming that folder, or a legacy ref with none,
        uses the dataset (the folder uninstall's orphan gate would delete).

        Where code counts, a node whose code or dataset widget names the
        dataset's layer group by the group's own id uses each of its layers,
        as ``curio_load_data("<group id>")`` reads each of them
        (:meth:`_group_of`;
        ``test_a_node_whose_code_loads_a_layer_group_by_its_id_uses_each_of_its_layers``).
        """
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        # The scan the Model Catalog's usage read makes too (``projects.usage``).
        from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
        from utk_curio.backend.app.projects.usage import dataflow_usage

        packages = TemplateGrammars.for_account(self._paths._user_key())
        # The gates that count no code need no group.
        group_id = self._group_of(dataset_id) if include_code_refs else None

        def uses(spec: dict, project_id: str) -> tuple[list[dict[str, Any]], bool] | None:
            consumers = _dataset_consumer_nodes_in_spec(
                spec, dataset_id, project_id, include_code_refs=include_code_refs, packages=packages,
                dir_name=dir_name, group_id=group_id,
            )
            if consumers is None:
                return None
            # ``codeOnly`` is what tells a caller whether the destructive gate
            # will see this usage at all: the gate ignores code mentions, so a
            # dataflow that uses the dataset *only* through a node's source does
            # not keep the store folder alive. The uninstall confirmation needs
            # both halves - which dataflows block deletion, and which merely
            # have code that will dangle - and one request should answer both.
            code_only = False
            if include_code_refs:
                code_only = (
                    _dataset_consumer_nodes_in_spec(
                        spec, dataset_id, project_id, include_code_refs=False, packages=packages
                    )
                    is None
                )
            return consumers, code_only

        return dataflow_usage(self.user.id, self._paths._user_key(), uses)

    def _group_of(self, dataset_id: str) -> str | None:
        """The id of the layer group *dataset_id* is a layer of, read from the
        account's catalog as it lists the dataset (``layer_group.group_of``),
        else None: for a dataset of no group, one the catalog does not list,
        or a listing that fails, which the log names, so the usage read still
        answers for the dataset's own id."""
        try:
            listed = self._owner.list_catalog(dataflow_id=None, include_hub=True, consumer_counts=False)["items"]
        except Exception:  # noqa: BLE001 - the dataset's own id still answers
            logger.warning("Could not list the Data Catalog to find the layer group of %s", dataset_id, exc_info=True)
            return None
        return next((group_of(item) for item in listed if item.get("id") == dataset_id), None)

    def _consumer_counts(self, groups: dict[str, str | None]) -> dict[str, int]:
        """Total nodes consuming each id of *groups*, summed across all of
        the user's dataflows - the count rendered as "N nodes consume" on Data
        Hub browse cards. *groups* gives each id the id of the layer group it
        is a layer of (``layer_group.group_of``), or None, so a layer's count
        counts the nodes whose code names its group, as its usage does.

        Uses the same resolver as :meth:`dataset_usage`
        (``_dataset_consumer_nodes_in_spec``) so the browse count always agrees
        with the detail panel's ``/usage`` total, but reads each project spec
        once and resolves every requested dataset against it - the whole browse
        page costs one pass over the projects, not one per dataset.

        Best-effort: returns ``{}`` when there is no authenticated user (an
        unauth listing) and skips any spec that cannot be read, so the listing
        never fails because usage could not be resolved. Ids with no consumers
        are omitted; callers default missing ids to ``0``.
        """
        if not groups or self.user is None:
            return {}
        from utk_curio.backend.app.projects import repositories as projects_repo
        from utk_curio.backend.app.projects import storage as project_storage
        from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

        user_key = self._paths._user_key()
        packages = TemplateGrammars.for_account(user_key)
        counts: dict[str, int] = {}
        for project in projects_repo.list_for_user(self.user.id):
            spec = project_storage.read_spec(user_key, project.id) or {}
            # Scan each node's source once per spec rather than once per
            # (node, dataset). This loop is over the whole filtered catalog, so
            # the code scan inside the consumer helper used to be repeated for
            # every dataset id; on the shipped examples that was ~2.7x the work
            # of the pre-#250 body, and it grows with node code size.
            code_ids_by_node = {
                node.get("id") or "": set(dataset_ids_in_code(node_code(node))) | set(dataset_widget_ids(node))
                for node in (spec.get("dataflow") or {}).get("nodes") or []
                if isinstance(node, dict)
            }
            for dataset_id, group_id in groups.items():
                consumers = _dataset_consumer_nodes_in_spec(
                    spec, dataset_id, project.id, code_ids_by_node, packages=packages, group_id=group_id,
                )
                if consumers:
                    counts[dataset_id] = counts.get(dataset_id, 0) + len(consumers)
        return counts

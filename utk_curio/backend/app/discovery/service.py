"""Public facade for the Discovery Catalog.

The one stable import point for the rest of the app, mirroring
``datasets/service.py``. Everything outside this package imports from here, so
the internal layering can move without a sweep.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any, Callable

from flask import current_app

from utk_curio.backend.app.discovery.application.acquire import DiscoveryAcquire, _Cancelled
from utk_curio.backend.app.discovery.application import bucket_mount_check
from utk_curio.backend.app.discovery.application import bucket_mount_sources
from utk_curio.backend.app.discovery.application.browse import DiscoveryBrowse, interleave
from utk_curio.backend.app.discovery.application import scan as scanning
from utk_curio.backend.app.discovery.application.model_acquire import ModelAcquire
from utk_curio.backend.app.discovery.application.service_acquire import ServiceAcquire
from utk_curio.backend.app.discovery.application.storage_acquire import (
    Cancelled as StorageCancelled,
    StorageAcquire,
    add_refusal,
)
from utk_curio.backend.app.discovery.application import jobs as job_store
from utk_curio.backend.app.discovery.application import places
from utk_curio.backend.app.discovery.application import source_checks
from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import service_checks, sink_keys
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    CredentialRequired,
    DiscoveryError,
    ResourceNotFound,
    SourceNotFound,
)
from utk_curio.backend.app.discovery.domain import parameters as P
from utk_curio.backend.app.discovery.domain import text_match
from utk_curio.backend.app.discovery.domain.manifest import (
    AUTARK_OVERPASS_BASE,
    AuthSpec,
    DiscoverySourceManifest,
)
from utk_curio.backend.app.discovery.domain.resource import (
    DiscoveryField,
    DiscoveryResourceDetail,
    SearchPage,
    SearchQuery,
)
from utk_curio.backend.app.discovery.infrastructure import credentials, ratelimit
from utk_curio.backend.app.discovery.infrastructure import transport as transport_mod
from utk_curio.backend.app.discovery.providers.autark_osm import Cancelled as ServiceCancelled
from utk_curio.backend.app.discovery.schemas.payloads import (
    resource_detail_row,
    resource_row,
    search_payload,
)

logger = logging.getLogger(__name__)


#: Search asks each portal for at most this many rows.
class JobNotFound(SourceNotFound):
    """No such download job for this account - or it belongs to someone else,
    which is the same answer."""


MAX_SEARCH_LIMIT = 50
DEFAULT_SEARCH_LIMIT = 20


#: One page of a storage row's Files list.
FILES_PAGE = 100

#: The prefix a source id had before the Data Lake Catalog became the
#: Discovery Catalog (#555). Every ``lake.<x>@<major>`` became ``source.<x>@<major>``.
_PRE_RENAME_PREFIX = "lake."


def declared_keys() -> dict[str, str]:
    """Every key a source on this Curio sends, by the secret id its manifests
    name, with what API Settings calls it. An account saves keys only for these."""
    return credentials.declared_keys(DiscoveryCatalog().manifests())


def start_bucket_mount_check() -> bool:
    """The bucket mount service's self-test, once, on a thread of its own,
    when ``--bucket-mounts-dir`` and ``--bucket-mount-socket`` name a service
    (``application/bucket_mount_check.py``). False when they name none."""
    return bucket_mount_check.start()


def bucket_mounts_status() -> dict:
    """/monitor's Deployment line for the bucket mount service: ``state``
    (``none``, ``pending``, ``passed`` or ``unavailable``) and ``problem``, the
    words of why it is unavailable."""
    return bucket_mount_check.status()


def start_bucket_mount_proxy(host: str) -> bool:
    """The mount service's one way out, a CONNECT proxy on *host* (where the
    backend listens, the launcher's ``--backend-host``), when
    ``--bucket-mounts-dir`` and ``--bucket-mount-socket`` name a service
    (``infrastructure/mount_proxy.py``). Whether it listens."""
    return bucket_mount_sources.start_proxy(host)


def ensure_bucket_mount(manifest: DiscoverySourceManifest) -> bucket_mount_sources.SourceMount:
    """*manifest*'s bucket mounted through the mount service, or why not:
    ``state`` ``none`` (no service), ``not-mountable``, ``mounted`` (its file
    ``relpath`` is ``folder / (tail + relpath)``) or ``down``, with ``reason``
    (``application/bucket_mount_sources.py``)."""
    return bucket_mount_sources.ensure(manifest)


def overpass_base() -> str:
    """Where OpenStreetMap's loads ask Overpass: the base every OpenStreetMap
    source names (``AUTARK_OVERPASS_BASE``)."""
    return AUTARK_OVERPASS_BASE


def place_search_base() -> str:
    """Where the area field's place search asks: Nominatim
    (``application/places.py``)."""
    return places.NOMINATIM


def status_roster(core_hosts: dict[str, str]) -> source_checks.Roster:
    """The Discovery part of /monitor's status row, from the shipped
    manifests (``application/source_checks.py``): the sources on the host of
    each of Curio's own services (*core_hosts*, each service's host by its
    id), and the Discovery items."""
    return source_checks.roster(DiscoveryCatalog().manifests(), core_hosts)


def status_transport() -> source_checks.MonitorTransport:
    """The network as a status check asks it: Curio's user agent on every
    request, and no account's budget."""
    return source_checks.network_transport()


def check_status_item(item: source_checks.SourceItem, transport) -> service_checks.Outcome:
    """The outcome of one Discovery item's check, every source on its host
    asked through *transport*."""
    return source_checks.check_item(item, transport)


def check_place_search(transport) -> service_checks.Outcome:
    """The outcome of Nominatim's status check, asked through *transport* in
    the place search's one-per-second slot."""
    return source_checks.check_place_search(transport)


def check_overpass(transport) -> service_checks.Outcome:
    """The outcome of Overpass's status check: the status page of the
    instance OpenStreetMap's loads ask (:func:`overpass_base`), asked through
    *transport*."""
    return source_checks.check_overpass(transport, base=AUTARK_OVERPASS_BASE)


def _renamed_source_dir(source_dir: str) -> str:
    """*source_dir*, with a pre-rename ``lake.`` id mapped to its ``source.`` one.

    A collection added before the rename stores the old id, and its files are
    where they always were (#620)."""
    if source_dir.startswith(_PRE_RENAME_PREFIX):
        return "source." + source_dir[len(_PRE_RENAME_PREFIX):]
    return source_dir


class DiscoveryService:
    """Per-request entry point."""

    def __init__(
        self,
        user_key: str | None = None,
        *,
        user=None,
        icon_url_for=None,
        transport=None,
        budget=None,
        dataflow_id: str | None = None,
        store_reads=None,
    ) -> None:
        self.user_key = user_key or "-"
        # The ``User`` row, when there is one. Only ``credentials`` reads it,
        # and only to answer "does this account hold that slot" and to hand the
        # transport one header.
        self.user = user
        #: The lock a search's read of what the account holds is made under
        #: (:meth:`_held_formats`), when a caller gives one: an agents' Solve,
        #: whose threads take one lock around their reads of the account's
        #: store. Only that read: a portal's answer is waited for outside it.
        self._store_reads = store_reads
        #: The dataflow whose collections :meth:`collection` finds besides
        #: the account's own: a run's, when it names one.
        self.dataflow_id = dataflow_id
        self._dataset_catalog = None
        self._budget = budget
        # A caller may pass a transport (tests, and the agent runtime threading
        # its own call budget through). Otherwise one is built per request, so
        # the fixture/HTTP decision is re-made rather than cached at import.
        self._transport = transport
        self._catalog = DiscoveryCatalog(
            credential_present=self._credential_present,
            icon_url_for=icon_url_for,
        )
        self._browse = DiscoveryBrowse(
            user_key=self.user_key,
            transport_for=self._transport_for,
            credential_for=self._credential_for,
        )
        self._acquire = DiscoveryAcquire(
            user=user,
            user_key=self.user_key,
            transport_for=self._transport_for,
            download_target=self._browse.download_target,
            install_path=self._install_path,
            find_held=self._find_held,
            find_by_content=self._find_by_content,
        )
        self._storage_acquire = StorageAcquire(
            user=user,
            user_key=self.user_key,
            storage_for=self._storage_for,
            install_path=self._install_path,
            import_layers=self._import_layers,
            find_held=self._find_held,
        )
        self._service_acquire = ServiceAcquire(
            user=user,
            user_key=self.user_key,
            service_for=self._service_for,
            install_bytes=self._install_bytes,
            find_held=self._find_held,
            install_path=self._install_path,
        )
        self._model_acquire = ModelAcquire(
            user=self.user,
            user_key=self.user_key,
            provider_for=self._model_provider_for,
        )

    # ── collaborators ──────────────────────────────────────────────────────

    def _transport_for(self, manifest: DiscoverySourceManifest):
        inner = self._transport or transport_mod.build_transport(budget=self._budget)
        # Bound here rather than passed down, so providers never handle a
        # token and cannot put one in a URL they build or a message they log.
        # Only the source's own origin (scheme, host and port) receives it.
        return transport_mod.CredentialedTransport.for_source(
            inner, self._credential_for(manifest), manifest
        )

    def _storage_for(self, manifest: DiscoverySourceManifest):
        """The provider that reads *manifest*'s files: a bucket this
        deployment mounts is read in place, through its mount
        (``bucket_mount_sources.BucketReads``). Listings use
        :meth:`_storage_builder`, which reads every bucket over HTTP."""
        from utk_curio.backend.app.discovery.providers import build_storage

        return build_storage(manifest, self._transport_for(manifest),
                             reads=bucket_mount_sources.BucketReads(manifest))

    def _service_for(self, manifest: DiscoverySourceManifest):
        from utk_curio.backend.app.discovery.providers import build_service

        return build_service(manifest, self._transport_for(manifest))

    def _model_provider_for(self, manifest: DiscoverySourceManifest):
        from utk_curio.backend.app.discovery.providers import build_model_provider

        return build_model_provider(manifest, self._transport_for(manifest))

    def _model_search(self, manifest: DiscoverySourceManifest, query) -> dict[str, Any]:
        """One page of a model source's search, each row saying whether this
        account already holds it in the Model Catalog: a model package it
        downloaded from that row."""
        from utk_curio.backend.app.packages import service as packages

        ratelimit.limiter.check(self.user_key, manifest.dir_name, manifest.requests_per_minute)
        page = self._model_provider_for(manifest).search(query)
        held = packages.downloaded_model_ids(self.user_key, manifest.dir_name)
        return search_payload(
            [
                resource_row(r, source_name=manifest.name, already_held_model_id=held.get(r.resource_id))
                for r in page.resources
            ],
            sources=[{"sourceId": manifest.id, "status": "ok", "count": len(page.resources)}],
            next_cursor=page.next_cursor,
        )

    def _listing_scope(self, manifest: DiscoverySourceManifest) -> str:
        """Whose listing this is: every user's for a public source, this
        account's own for one that sends a token."""
        return f"user:{self.user_key}" if manifest.auth.uses_token else "shared"

    def _storage_builder(self, manifest: DiscoverySourceManifest):
        """A provider factory for a background scan.

        The transport, and any token it carries, is resolved here on the
        request thread; the scan thread only calls the factory.
        """
        from utk_curio.backend.app.discovery.providers import build_storage

        transport = self._transport_for(manifest)
        return lambda: build_storage(manifest, transport)

    def _storage_needs_token(self, manifest: DiscoverySourceManifest) -> dict[str, Any] | None:
        """The leg for a source that cannot be listed without a token this
        account does not hold, as a portal's search reports it."""
        if manifest.auth.needs_token and not self._credential_for(manifest):
            return {
                "sourceId": manifest.id,
                "status": "needs-token",
                "detail": f"add a {manifest.auth.secret_id} token to list this source",
            }
        return None

    def _listing(self, manifest: DiscoverySourceManifest, **kwargs):
        return scanning.listings.get(
            manifest, self._storage_builder(manifest), scope=self._listing_scope(manifest), **kwargs
        )

    def _credential_for(self, manifest: DiscoverySourceManifest) -> str | None:
        return credentials.credential_header(self.user, manifest)

    def search_places(self, q: str) -> dict[str, Any]:
        """Places for the area field: names in, boxes and OSM area names out."""
        transport = self._transport or transport_mod.build_transport(budget=self._budget)
        return {"places": places.search_places(transport, q)}

    def key_rows(self) -> list[dict[str, Any]]:
        """API Settings' Data source keys: one row per key a source declares,
        booleans only."""
        return credentials.key_rows(self.user, self._catalog.manifests())

    def _credential_present(self, auth: AuthSpec) -> bool:
        return credentials.has_key(self.user, auth)

    # ── roster (disk) ──────────────────────────────────────────────────────

    def list_catalog(self, **kwargs: Any) -> dict[str, Any]:
        return self._catalog.list_catalog(**kwargs)

    def get_source(self, dir_name: str) -> dict[str, Any]:
        return self._catalog.row(self._catalog.get_manifest(dir_name))

    def get_manifest(self, dir_name: str) -> DiscoverySourceManifest:
        return self._catalog.get_manifest(dir_name)

    # ── live ───────────────────────────────────────────────────────────────

    def search_source(
        self, dir_name: str, *, q: str = "", fmt: str | None = None,
        limit: int | None = None, cursor: str | None = None, rescan: bool = False,
    ) -> dict[str, Any]:
        manifest = self._catalog.get_manifest(dir_name)
        if manifest.is_storage:
            return self._storage_listing(manifest, q=q, rescan=rescan)
        if manifest.is_service:
            return self._service_listing(manifest, q=q)
        if manifest.is_model:
            return self._model_search(manifest, _query(q, None, limit, cursor))
        page = self._browse.search(manifest, _query(q, fmt, limit, cursor))
        held = self._held_formats()
        return search_payload(
            [self._resource_row(manifest, r, held) for r in page.resources],
            sources=[{"sourceId": manifest.id, "status": "ok", "count": len(page.resources)}],
            next_cursor=page.next_cursor,
            total_hint=page.total_hint,
            truncated=page.truncated,
        )

    def search_all(
        self, *, q: str = "", fmt: str | None = None, limit: int | None = None,
        provider: str | None = None, auth: str | None = None, source: str | None = None,
        include_storage: bool = True,
    ) -> dict[str, Any]:
        """The rows a search finds over every source, or in *source* alone (its
        id with its major), and how each source answered.

        The rows of a storage or a service source that only their source's
        words find (``text_match.matching``) come after the others and take no
        place of theirs: *limit* counts the others, and there are at most as
        many again.

        Without *include_storage* it finds what an agent is offered: the
        portals' rows, and those of a service's rows an agent may propose to
        add (``offered_to_agents``). The others are added from their source's
        own page, with its form."""
        manifests = self._catalog.manifests()
        if source:
            manifests = [m for m in manifests if m.dir_name == source]
        if provider:
            manifests = [m for m in manifests if m.provider.type == provider]
        # The access filter the roster takes, so every row has its source listed.
        if auth:
            manifests = [m for m in manifests if m.auth.mode == auth]
        # A model source holds models, not datasets: searched on its own page.
        manifests = [m for m in manifests if not m.is_model]
        if not include_storage:
            manifests = [
                m for m in manifests
                if (m.offered_to_agents() if m.is_service else not m.is_storage)
            ]
        portals = [m for m in manifests if not m.is_storage and not m.is_service]
        query = _query(q, fmt, limit, None)
        # Of the rows storage and service sources declare: those that say the
        # search's words themselves, and those only their source's words find.
        own_pages, source_pages = [], []
        storage_legs = []
        # Each storage row's files, by source and row, for what an add of it would refuse.
        storage_groups: dict[tuple[str, str], scanning.Group] = {}
        for manifest in (m for m in manifests if m.is_service):
            # A service searches what it declares, with no network.
            declared = self._service_for(manifest).rows()
            if not include_storage:
                declared = [r for r in declared if manifest.offered_to_agents(r.resource_id)]
            found = _matching(manifest, declared, query.text, query.fmt)
            pages = own_pages if _in_their_own_words(found, query.text) else source_pages
            pages.append(SearchPage(resources=tuple(found)))
            storage_legs.append({"sourceId": manifest.id, "status": "ok", "count": len(found)})
        for manifest in (m for m in manifests if m.is_storage):
            # A storage source searches what it declares, from the listing's
            # summary. It never waits here: a source being scanned for the
            # first time is a leg that says so, like a portal that did not
            # answer; one being rescanned answers from its last scan; one
            # with no scan to answer from, scanned again after a failure,
            # reads as that failure, with its words, and as rescanning while
            # the new scan runs, so the page asks again for its rows.
            blocked = self._storage_needs_token(manifest)
            if blocked is not None:
                storage_legs.append(blocked)
                continue
            state = self._listing(manifest, wait=0)
            view = state.view()
            if view is not None:
                found = _matching(manifest, view.resources, query.text, query.fmt)
                pages = own_pages if _in_their_own_words(found, query.text) else source_pages
                pages.append(SearchPage(resources=tuple(found)))
                storage_legs.append({"sourceId": manifest.id, "status": "ok", "count": len(found)})
                storage_groups.update(
                    ((manifest.id, r.resource_id), view.groups[r.resource_id])
                    for r in found
                    if r.resource_id in view.groups
                )
            else:
                status = state.status
                if status == "failed":
                    leg = {"sourceId": manifest.id, "status": "failed",
                           **({"detail": state.error} if state.error else {})}
                elif status == "scanning" and state.failed_before:
                    leg = {"sourceId": manifest.id, "status": "failed", "detail": state.failed_before,
                           "rescanning": True}
                else:
                    leg = {"sourceId": manifest.id, "status": "scanning"}
                storage_legs.append(leg)
        rows, legs = self._browse.search_all(portals, query, extra_pages=own_pages)
        rows = [*rows, *interleave(source_pages, query.limit)]
        legs = sorted(legs + storage_legs, key=lambda leg: leg["sourceId"])
        held = self._held_formats()
        by_id = {m.id: m for m in manifests}
        return search_payload(
            [
                self._resource_row(
                    by_id[r.source_id], r, held, group=storage_groups.get((r.source_id, r.resource_id))
                )
                for r in rows
                if r.source_id in by_id
            ],
            sources=legs,
            # A fan-out has no coherent cursor: five portals paginate
            # independently and interleaving them past page one would repeat
            # and drop rows. Narrow to one source to page through it.
            next_cursor=None,
        )

    def describe_resource(self, dir_name: str, resource_id: str) -> dict[str, Any]:
        manifest = self._catalog.get_manifest(dir_name)
        if manifest.is_model:
            ratelimit.limiter.check(self.user_key, manifest.dir_name, manifest.requests_per_minute)
            detail = self._model_provider_for(manifest).describe(resource_id)
            held = self._model_acquire.already_held(manifest, resource_id)
            return resource_detail_row(
                detail, source_name=manifest.name,
                already_held_model_id=held.get("id") if held else None,
            )
        refusal = None
        if manifest.is_storage:
            detail = self._storage_detail(manifest, resource_id)
            refusal = _refusal(
                manifest,
                scanning.listings.group(manifest, resource_id, scope=self._listing_scope(manifest)),
            )
        elif manifest.is_service:
            detail = self._service_detail(manifest, resource_id)
        else:
            detail = self._browse.describe(manifest, resource_id)
        formats = self._held_formats().get((manifest.dir_name, resource_id), {})
        return resource_detail_row(
            detail,
            source_name=manifest.name,
            already_held_dataset_id=next(iter(formats.values()), None),
            held_formats=formats,
            parameters=_parameters_for(manifest, detail.resource),
            # A source can describe what it has no download of, as ArcGIS Hub
            # describes an item that is no layer.
            unavailable_reason=refusal or detail.unavailable_reason,
        )

    # ── storage ────────────────────────────────────────────────────────────

    def _storage_listing(self, manifest: DiscoverySourceManifest, *, q: str, rescan: bool) -> dict[str, Any]:
        """A storage source's rows, from its declared resources and a scan.

        While a scan runs, the rows are the last finished scan's, and the leg
        says ``scanning`` with how many files it has walked so far.
        """
        blocked = self._storage_needs_token(manifest)
        if blocked is not None:
            return search_payload([], sources=[blocked])
        state = self._listing(manifest, rescan=rescan)
        view = state.view()
        held = self._held_formats()
        rows = [
            self._resource_row(manifest, r, held, group=view.groups.get(r.resource_id))
            for r in _matching(manifest, view.resources if view is not None else [], q)
        ]
        # "ok" like a portal leg; "scanning" and "failed" say why rows are missing.
        status = "ok" if state.status == "ready" else state.status
        leg = {"sourceId": manifest.id, "status": status, "count": len(rows)}
        if state.error:
            leg["detail"] = state.error
        if state.status == "scanning":
            leg["seen"] = state.seen
        payload = search_payload(rows, sources=[leg], truncated=view.truncated if view else False)
        payload["cutShort"] = scanning.cut_short_text(view.stopped_at) if view else None
        payload["unmatched"] = view.unmatched if view else 0
        payload["scannedAt"] = _iso(view.scanned_at) if view else None
        return payload

    def storage_files(
        self, dir_name: str, resource_id: str, *, offset: int = 0, limit: int = FILES_PAGE
    ) -> dict[str, Any]:
        """One page of a storage row's files, in the order its thumbnails number them."""
        manifest = self._catalog.get_manifest(dir_name)
        if not manifest.is_storage:
            raise CapabilityUnsupported(f"{manifest.name} lists datasets, not files")
        scanning.parse_resource_id(manifest, resource_id)
        group = scanning.listings.group(manifest, resource_id, scope=self._listing_scope(manifest))
        if group is None:
            raise ResourceNotFound(f"{resource_id!r} is not listed; list {manifest.name} again")
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), FILES_PAGE))
        page = group.files[offset:offset + limit]
        return {
            "files": [
                {
                    "index": offset + i,
                    "relpath": f.relpath,
                    "size": f.size,
                    "updatedAt": _iso(f.mtime),
                    "values": {k: scanning._value_text(v) for k, v in f.values.items()},
                }
                for i, f in enumerate(page)
            ],
            "total": len(group.files),
            "offset": offset,
            "previews": group.spec.has_previews,
        }

    def _storage_detail(self, manifest: DiscoverySourceManifest, resource_id: str) -> DiscoveryResourceDetail:
        state = self._listing(manifest)
        view = state.view()
        for resource in (view.resources if view is not None else []):
            if resource.resource_id == resource_id:
                spec = scanning.parse_resource_id(manifest, resource_id).spec
                return DiscoveryResourceDetail(
                    resource=resource,
                    fields=tuple(
                        DiscoveryField(name=c.name, type=c.type) for c in spec.template.captures
                    ),
                    license=manifest.license,
                    extra={"path": spec.path, "datasets": spec.datasets, "kind": spec.kind},
                )
        if view is None:
            raise SourceNotFound(f"{manifest.name} is still being scanned; try again shortly")
        raise SourceNotFound(f"{resource_id!r} is not a resource of {manifest.name}")

    # ── services ───────────────────────────────────────────────────────────

    def _service_listing(self, manifest: DiscoverySourceManifest, *, q: str) -> dict[str, Any]:
        """A service source's rows: what its manifest declares, with no network."""
        held = self._held_formats()
        rows = [
            self._resource_row(manifest, r, held)
            for r in _matching(manifest, self._service_for(manifest).rows(), q)
        ]
        return search_payload(rows, sources=[{"sourceId": manifest.id, "status": "ok", "count": len(rows)}])

    def _service_detail(self, manifest: DiscoverySourceManifest, resource_id: str) -> DiscoveryResourceDetail:
        spec = manifest.resource(resource_id)
        if spec is None:
            raise ResourceNotFound(f"{resource_id!r} is not a resource of {manifest.name}")
        return DiscoveryResourceDetail(
            resource=self._service_for(manifest).row(spec),
            license=manifest.license,
            extra={
                "kind": spec.kind,
                **{key: list(spec.options[key]) for key in ("layers", "tags") if key in spec.options},
            },
        )

    def _install_bytes(self, blob, filename, fmt, **kwargs):
        from utk_curio.backend.app.datasets.service import DatasetCatalogService

        return DatasetCatalogService(self.user)._mutations._install_imported_bytes(blob, filename, fmt, **kwargs)

    def _import_layers(self, fmt, blob, filename, **kwargs):
        from utk_curio.backend.app.datasets.service import DatasetCatalogService

        mutations = DatasetCatalogService(self.user)._mutations
        if fmt == "gpkg":
            return mutations._import_gpkg_layers(blob, filename, **kwargs)
        return mutations._import_osm_pbf_layers(blob, filename, **kwargs)



    # ── acquisition ────────────────────────────────────────────────────────

    def _install_path(self, path, filename, fmt, **kwargs):
        """The seam into the Data Catalog. Imported here so the roster, which
        needs none of it, does not drag the datasets domain in."""
        from utk_curio.backend.app.datasets.service import DatasetCatalogService

        service = DatasetCatalogService(self.user)
        return service._mutations._install_imported_path(path, filename, fmt, **kwargs)

    def _describe_collection(self, item: dict[str, Any], fields: dict[str, Any]) -> None:
        """The seam into the Data Catalog for what a cache read from one of
        this account's collections: *fields* of its block, in its manifest and
        its index entry. *item* is the collection as the cache wrote into it
        (``cache_collection.details_index``): its ``path`` is that index, in
        ``data/``, of the account's own collection or of its copy of one the
        Data Catalog ships, never of the catalog's."""
        from pathlib import Path

        from utk_curio.backend.app.datasets.install.installer import update_collection

        update_collection(self.user_key, Path(item["path"]).parents[1], fields)

    def _resource_row(
        self, manifest: DiscoverySourceManifest, resource, held, *, group: scanning.Group | None = None
    ) -> dict[str, Any]:
        """One row: what it is, which formats this account holds, what an add
        of it asks, and, for a storage row (*group*), why an add of it would be
        refused."""
        formats = held.get((manifest.dir_name, resource.resource_id), {})
        return resource_row(
            resource,
            source_name=manifest.name,
            already_held_dataset_id=next(iter(formats.values()), None),
            held_formats=formats,
            parameters=_parameters_for(manifest, resource),
            unavailable_reason=_refusal(manifest, group),
        )

    def _held_formats(self) -> dict[tuple[str, str], dict[str, str]]:
        """What this account holds from any source, by resource and format.

        One store walk per page of rows, not one per row, under the caller's
        lock on such reads when it gave one (``store_reads``).
        """
        from utk_curio.backend.app.datasets.repositories.user_store import (
            UserDatasetRepository,
        )

        with self._store_reads if self._store_reads is not None else contextlib.nullcontext():
            return UserDatasetRepository(self.user).discovery_resource_formats()

    def _find_held(self, source_id, resource_id, fmt, parameters_hash=None):
        from utk_curio.backend.app.datasets.repositories.user_store import (
            UserDatasetRepository,
        )

        return UserDatasetRepository(self.user).find_by_discovery_resource(
            source_id, resource_id, fmt, parameters_hash=parameters_hash
        )

    def _find_by_content(self, content_sha256):
        from utk_curio.backend.app.datasets.repositories.user_store import (
            UserDatasetRepository,
        )

        return UserDatasetRepository(self.user).find_by_content(content_sha256)

    def start_acquire(
        self, dir_name: str, resource_id: str, *, fmt=None, title=None, refresh=False,
        filters=None, files=None, parameters=None,
    ) -> dict[str, Any]:
        """Begin a download, or answer immediately if we already hold it.

        Returns either ``{dataset, alreadyPresent: True}`` - no job, no request
        - or ``{jobId, status}``. The caller distinguishes them by which keys
        are present, and the route turns that into a 200 or a 202.

        *parameters* are the answers to what the resource declares (an area, a
        date range). They are checked here, before a job exists, and they are
        part of what "already held" means: the same resource for another area
        is another dataset.
        """
        manifest = self._catalog.get_manifest(dir_name)
        if manifest.is_model:
            # A repo id is checked before a job exists; a model already held
            # is the answer, with no request.
            self._model_provider_for(manifest).validate_resource_id(resource_id)
            if filters or files is not None or parameters:
                raise CapabilityUnsupported(f"{manifest.name} adds a whole model, with no parameters")
            held_model = self._model_acquire.already_held(manifest, resource_id)
            if held_model is not None and not refresh:
                return {"model": held_model, "alreadyPresent": True, "unchanged": True}
        values = P.validate_values(
            manifest.declared_parameters(_base_resource_id(manifest, resource_id)), parameters
        ) if not manifest.is_model else {}
        values_hash = P.values_hash(values) if values else None
        narrowed = False
        if manifest.is_storage:
            # Refuses an id the manifest does not declare, or a narrowing it
            # cannot satisfy, before a job exists.
            narrowed = scanning.narrow(
                scanning.parse_resource_id(manifest, resource_id), filters=filters, files=files
            ).narrowed
            fmt = None
        elif filters or files is not None:
            raise CapabilityUnsupported(f"{manifest.name} is not narrowed by field or file")
        elif manifest.is_service:
            spec = manifest.resource(resource_id)
            if spec is None:
                raise ResourceNotFound(f"{resource_id!r} is not a resource of {manifest.name}")
            # What it lands as is the manifest's to say, not the caller's.
            fmt = spec.dataset_format
        held = None if narrowed or manifest.is_model else self._acquire.already_held(
            manifest, resource_id, fmt, parameters_hash=values_hash
        )
        if held is not None and not refresh:
            return {"dataset": held, "alreadyPresent": True, "unchanged": True}
        auth = manifest.auth
        if (manifest.is_service or manifest.is_model) and auth.needs_token and not self._credential_for(manifest):
            # Refused here, as a portal's search is, rather than as the
            # service's own 401 halfway through a job.
            raise CredentialRequired(
                f"{manifest.name} needs a {auth.secret_id} token before it can be used"
                + (f" - see {auth.help_url}" if auth.help_url else "")
            )

        # Bounded before the job exists, so a user cannot queue fifty downloads
        # and discover the limit fifty jobs later.
        ratelimit.download_slots.acquire(self.user_key)
        job = job_store.jobs.create(self.user_key, manifest.dir_name, resource_id)
        user_key = self.user_key
        # The worker reads the dataset index and writes through the datasets
        # service, both of which need an app context. Captured here, on the
        # request thread, because ``current_app`` is a proxy that resolves to
        # nothing on the thread we are about to start. Without it the work only
        # appeared to succeed: the index helpers are ``safe_*`` and degrade
        # quietly, so a missing context showed up as a dataset that could not
        # be found again rather than as an error.
        app = current_app._get_current_object()
        # The user's ID, never the ORM instance. A ``User`` row belongs to the
        # session that loaded it, and reading an attribute off it can emit a
        # query - so handing this object to another thread puts two threads on
        # one session and one connection. That surfaces as SQLAlchemy failing
        # to decode a row ("tuple index out of range") in whichever thread
        # loses the race, which is a plain 500 on an unrelated request, with a
        # traceback pointing at auth rather than at the download that caused
        # it. Intermittent by nature: it needs the poll and the worker to
        # overlap.
        user_id = getattr(self.user, "id", None)
        transport, budget = self._transport, self._budget

        def _run() -> None:
            with app.app_context():
                try:
                    # Re-loaded inside this context, so the worker's user
                    # belongs to the worker's own session. Everything
                    # downstream (the credential lookup, the install) hangs off
                    # it. Inside the try, so a failure here still ends the job
                    # and gives its slot back.
                    worker = DiscoveryService(
                        user_key,
                        user=_user_by_id(user_id),
                        transport=transport,
                        budget=budget,
                    )
                    job.status = "running"
                    # A photo of map tiles is added with nothing asked of its service.
                    job.stage_message = (
                        "Reading the files…" if manifest.is_storage
                        else "Adding to your Data Catalog…" if manifest.provider.type == "request"
                        else f"Contacting {manifest.name}…" if manifest.is_service or manifest.is_model
                        else "Contacting the portal…"
                    )

                    def _progress(written: int, total: int | None) -> None:
                        job.bytes_read = written
                        job.total_bytes = total
                        job.stage_message = "Copying…" if manifest.is_storage else "Downloading…"

                    def _items(done: int, total: int | None) -> None:
                        job.items_done = done
                        job.items_total = total

                    def _stage(message: str) -> None:
                        job.stage_message = message

                    if manifest.is_model:
                        result = worker._model_acquire.acquire(
                            manifest,
                            resource_id,
                            refresh=refresh,
                            progress=_progress,
                            stage=_stage,
                            cancelled=lambda: job.cancelled,
                        )
                        job_store.jobs.finish(
                            job,
                            "completed",
                            model=result["model"],
                            dependencies=result.get("dependencies"),
                            already_present=result["alreadyPresent"],
                            unchanged=result["unchanged"],
                            stage_message="Added to your Model Catalog",
                        )
                        return
                    if manifest.is_service:
                        result = worker._service_acquire.acquire(
                            manifest,
                            resource_id,
                            title=title,
                            refresh=refresh,
                            parameters=values,
                            stage=_stage,
                            cancelled=lambda: job.cancelled,
                        )
                    elif manifest.is_storage:
                        result = worker._storage_acquire.acquire(
                            manifest,
                            resource_id,
                            title=title,
                            refresh=refresh,
                            filters=filters,
                            files=files,
                            parameters=values,
                            progress=_progress,
                            items=_items,
                            stage=_stage,
                            cancelled=lambda: job.cancelled,
                        )
                    else:
                        result = worker._acquire.acquire(
                            manifest,
                            resource_id,
                            fmt=fmt,
                            title=title,
                            refresh=refresh,
                            parameters=values,
                            progress=_progress,
                            cancelled=lambda: job.cancelled,
                            stage=_stage,
                        )
                    dataset = result["dataset"]
                    note = result.get("note")
                    job_store.jobs.finish(
                        job,
                        "completed",
                        dataset=dataset,
                        dataset_id=dataset.get("id"),
                        already_present=result["alreadyPresent"],
                        unchanged=result["unchanged"],
                        note=note,
                        stage_message="Added to your Data Catalog" + (f"; {note}" if note else ""),
                    )
                except (_Cancelled, StorageCancelled, ServiceCancelled):
                    job_store.jobs.finish(job, "cancelled", stage_message="Cancelled")
                except DiscoveryError as exc:
                    # A typed failure is the user's answer, verbatim: "that file is
                    # too large", "this source cannot deliver CSV".
                    job_store.jobs.finish(
                        job, "failed", error=str(exc), stage_message="Failed"
                    )
                except egress.EgressRefused as exc:
                    job_store.jobs.finish(
                        job,
                        "refused",
                        error=f"refused by the egress policy: {exc}",
                        stage_message="Refused",
                    )
                except Exception as exc:  # noqa: BLE001 - a job must always end
                    job_store.jobs.finish(
                        job,
                        "failed",
                        error=_failure_words(_failure_text(exc), user_key),
                        stage_message="Failed",
                    )
                finally:
                    ratelimit.download_slots.release(user_key)

        return _start(job, _run, user_key)

    # ── collections ────────────────────────────────────────────────────────

    def _datasets(self):
        """The Data Catalog this service finds collections in, the account's."""
        if self._dataset_catalog is None:
            from utk_curio.backend.app.datasets.service import DatasetCatalogService

            self._dataset_catalog = DatasetCatalogService(self.user)
        return self._dataset_catalog

    def collection(self, dataset_id: str) -> tuple[dict[str, Any], DiscoverySourceManifest]:
        """This account's collection dataset (:meth:`dataset`) and the source
        its files are in (:meth:`source_of`)."""
        from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound

        item = self.dataset(dataset_id)
        if item.get("format") != "collection" or not (item.get("collection") or {}).get("sourceId"):
            raise ResourceNotFound(f"{dataset_id!r} is not a collection")
        return item, self.source_of(item)

    def dataset(self, dataset_id: str) -> dict[str, Any]:
        """A dataset as this account reads it, a collection or not;
        ``ResourceNotFound`` when it reads none by that id.

        One this account's Data Catalog does not hold may be one the dataflow
        this service is for (*dataflow_id*) lists: it is looked up in the Data
        Catalog's listing of that dataflow, as a run's datasets are
        (``DatasetCatalogService.get_dataset``), where its owner and an editor
        the owner invited find the collections it lists, read from the owner's
        store (:meth:`collection_store`). Anyone else finds none of them.

        The lookups count no dataset's usage (``consumer_counts``): only the
        dataset's own fields are read, and a node's run asks for each
        collection it loads, while counting reads every dataflow of the
        account.
        """
        from utk_curio.backend.app.datasets.service import DatasetCatalogError
        from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound

        catalog = self._datasets()
        item = self._the_owners_copy(dataset_id)
        if item is None:
            try:
                item = catalog.get_dataset(dataset_id, consumer_counts=False)
            except DatasetCatalogError as exc:
                item = self._listed_by_the_dataflow(dataset_id)
                if item is None:
                    raise ResourceNotFound(f"no dataset {dataset_id!r}") from exc
        return item

    def source_of(self, item: dict[str, Any]) -> DiscoverySourceManifest:
        """The source the files of the collection *item* are in, as the
        Discovery Catalog has it now; ``SourceNotFound`` when it has none."""
        return self._catalog.get_manifest(_renamed_source_dir(str(item["collection"]["sourceId"])))

    def _the_owners_copy(self, dataset_id: str) -> dict[str, Any] | None:
        """For an editor of :attr:`dataflow_id`, *dataset_id* as the dataflow
        lists it from its owner's store, before any copy of his own: a
        collection of his the owner added to her dataflow is her copy of it,
        under its own id (``editor_requests.apply``), which his runs read as
        hers do. None for the owner, for anyone else, and when the listing
        fails."""
        if not self.dataflow_id or self.user is None:
            return None
        try:
            return self._datasets().listed_from_the_owners_store(self.dataflow_id).get(dataset_id)
        except Exception:  # noqa: BLE001 - the account's own collections still answer
            logger.warning("Could not read what dataflow %s lists from its owner's store", self.dataflow_id,
                           exc_info=True)
            return None

    def _listed_by_the_dataflow(self, dataset_id: str) -> dict[str, Any] | None:
        """*dataset_id* as the Data Catalog's listing of :attr:`dataflow_id`
        holds it, or None: with no dataflow or no account, for an account
        that neither owns nor edits it (``InstalledDatasetRepository._dataflow_store``),
        and, logged, when that listing fails."""
        from utk_curio.backend.app.datasets.service import DatasetCatalogError
        from utk_curio.backend.app.projects.repositories import NotFoundError

        if not self.dataflow_id or self.user is None:
            return None
        try:
            return self._datasets().get_dataset(dataset_id, dataflow_id=self.dataflow_id, consumer_counts=False)
        except (DatasetCatalogError, NotFoundError):
            return None
        except Exception:  # noqa: BLE001 - the account's own collections still answer
            logger.warning(
                "Could not list the Data Catalog of dataflow %s to find collection %s",
                self.dataflow_id, dataset_id, exc_info=True,
            )
            return None

    def collection_store(self, item: dict[str, Any]) -> str:
        """The key of the store that holds *item*, a collection :meth:`collection`
        found, which keeps its cached files: the dataflow owner's for one the
        dataflow lists that an editor of it reads, else this account's."""
        index_path = str(item.get("path") or "")
        listed = self._datasets().installed.listed_store(index_path) if index_path else None
        return listed or self.user_key

    def keeps_tiles(self, item: dict[str, Any]) -> bool:
        """Whether the photo of map tiles *item*, as :meth:`dataset` found it,
        keeps the tiles of the runs this account starts: it is in the account's
        own store (:meth:`collection_store`), and a delete by the account would
        remove it (``DatasetCatalogService.may_delete``), so nobody fills an
        account with files they cannot take out again.

        Its id alone does not say: an editor whose photo the owner added to her
        dataflow reads her copy there, which has the id of his own
        (:meth:`_the_owners_copy`)."""
        return self.collection_store(item) == self.user_key and self._datasets().may_delete(item["id"])

    def collection_status(self, dataset_id: str, *, samples: int = 12) -> dict[str, Any]:
        """Where a collection's files are, and a few of them to show.

        A folder's files and a service's images are all on this machine; a
        bucket's are once cached, or read in place where this deployment
        mounts its bucket (``readInPlace``, with the bucket's ``bucketHost``),
        when they are all readable too. ``mountProblem`` says why such a
        bucket cannot be read now; its copies cached before are not read.

        A photo of map tiles is one file, and always here. Only a photo has
        ``mapAddress``, the one address a map asks its service at for any tile
        (``RequestService.map_address``), or None when its source has the
        photo no more, and ``tilesHere``, how many tiles this account's runs
        brought it and their bytes, or None where it keeps none
        (:meth:`keeps_tiles`).
        """
        import pandas as pd

        from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles
        from utk_curio.backend.app.discovery.application import cache_collection
        from utk_curio.sandbox.util.collections import DRAWN

        item, manifest = self.collection(dataset_id)
        block = item.get("collection") or {}
        total = int(block.get("fileCount") or 0)
        local = manifest.provider.type == "folder" or manifest.is_service
        mount = None if local else bucket_mount_sources.ensure(manifest)
        if mount is not None and mount.mounted:
            local = True
        if local:
            cached, cached_bytes = total, int(block.get("totalBytes") or 0)
        elif mount is not None and mount.in_place:
            cached, cached_bytes = 0, 0
        else:
            cached, cached_bytes = cache_collection.cached_count(self.collection_store(item), dataset_id)
        rows = pd.read_parquet(item["path"], columns=["file_id", "name", "kind"])
        # The files the strip draws: those with a preview, so a ``files``
        # resource's collection shows none.
        rows = rows[rows["kind"].isin(DRAWN)].head(samples)
        # This account's cache of it, while one runs: a page opened or
        # reloaded meanwhile follows that job rather than offering another.
        owner = cache_collection.running_cache(self.user_key, dataset_id)
        cache_job = job_store.jobs.get(self.user_key, owner) if owner else None
        status = {
            "datasetId": dataset_id,
            "provider": manifest.provider.type,
            "local": local,
            "fileCount": total,
            "totalBytes": int(block.get("totalBytes") or 0),
            "cachedFiles": min(cached, total),
            "cachedBytes": cached_bytes,
            "readInPlace": bool(mount is not None and mount.mounted),
            "bucketHost": _bucket_host(manifest) if mount is not None and mount.in_place else None,
            "mountProblem": mount.reason if mount is not None and mount.state == "down" else None,
            "samples": [
                {"fileId": r.file_id, "name": r.name, "kind": r.kind}
                for r in rows.itertuples(index=False)
            ],
            "cacheJob": (
                cache_job.to_row()
                if cache_job is not None and cache_job.status not in job_store.TERMINAL
                else None
            ),
        }
        if is_photo_of_tiles(block):
            photo = manifest.resource(block.get("resource"))
            offered = photo is not None and photo.request is not None
            status["mapAddress"] = self._service_for(manifest).map_address(photo) if offered else None
            status["tilesHere"] = None
            if self.keeps_tiles(item):
                count, size = cache_collection.cached_count(self.user_key, dataset_id)
                status["tilesHere"] = {"count": count, "bytes": size}
        return status

    def start_cache(self, dataset_id: str) -> dict[str, Any]:
        """Fetch a bucket collection's files to this machine, as a job.

        One cache of a collection runs at a time for an account: asked again
        while one runs, this starts nothing and answers with that one's job.
        """
        from utk_curio.backend.app.discovery.application import cache_collection
        from utk_curio.backend.app.discovery.domain.errors import CapabilityUnsupported

        item, manifest = self.collection(dataset_id)
        # A folder's files and a service's downloaded images are local already.
        if manifest.provider.type == "folder" or manifest.is_service:
            raise CapabilityUnsupported(f"{item['title']} is already on this machine")
        # A bucket this deployment mounts is read in place, even while down.
        refusal = bucket_mount_sources.cache_refusal(bucket_mount_sources.ensure(manifest))
        if refusal is not None:
            raise CapabilityUnsupported(f"{item['title']} is not cached: {refusal}")

        def _new_job() -> str:
            ratelimit.download_slots.acquire(self.user_key)
            return job_store.jobs.create(self.user_key, manifest.dir_name, f"cache:{dataset_id}").job_id

        owner, started = cache_collection.claim(self.user_key, dataset_id, _new_job)
        job = job_store.jobs.get(self.user_key, owner)
        if not started:
            if job is None:
                raise cache_collection.CacheRunning(f"{item['title']} is being cached already")
            return job.to_row()
        app = current_app._get_current_object()
        user_id = getattr(self.user, "id", None)
        user_key, transport, budget = self.user_key, self._transport, self._budget

        def _run() -> None:
            with app.app_context():
                try:
                    worker = DiscoveryService(
                        user_key, user=_user_by_id(user_id), transport=transport, budget=budget
                    )
                    job.status = "running"
                    job.stage_message = "Caching files…"

                    def _items(done: int, total: int | None) -> None:
                        job.items_done, job.items_total = done, total

                    def _progress(written: int, total: int | None) -> None:
                        job.bytes_read, job.total_bytes = written, total

                    result = cache_collection.cache(
                        user_key,
                        item,
                        worker._storage_for(manifest),
                        owner=owner,
                        items=_items,
                        progress=_progress,
                        cancelled=lambda: job.cancelled,
                        describe=worker._describe_collection,
                    )
                    job_store.jobs.finish(
                        job, "completed", dataset=item, dataset_id=dataset_id,
                        stage_message=f"{result['total']:,} files on this machine",
                    )
                except (_Cancelled, StorageCancelled):
                    job_store.jobs.finish(job, "cancelled", stage_message="Cancelled")
                except DiscoveryError as exc:
                    job_store.jobs.finish(job, "failed", error=str(exc), stage_message="Failed")
                except egress.EgressRefused as exc:
                    job_store.jobs.finish(
                        job, "refused", error=f"refused by the egress policy: {exc}",
                        stage_message="Refused",
                    )
                except Exception as exc:  # noqa: BLE001 - a job must always end
                    job_store.jobs.finish(
                        job, "failed", error=_failure_words(_failure_text(exc), user_key),
                        stage_message="Failed",
                    )
                finally:
                    ratelimit.download_slots.release(user_key)
                    cache_collection.release(user_key, dataset_id, owner)

        running = False
        try:
            row = _start(job, _run, user_key)
            running = True
            return row
        finally:
            if not running:
                # No worker, so the collection is free for the next cache.
                cache_collection.release(user_key, dataset_id, owner)

    def get_job(self, job_id: str) -> dict[str, Any]:
        job = job_store.jobs.get(self.user_key, job_id)
        if job is None:
            raise JobNotFound(f"no download job {job_id!r}")
        return job.to_row()

    def when_job_ends(self, job_id: str, told: Callable[[dict[str, Any]], None]) -> bool:
        """Tell *told* the row of this account's download job *job_id* once it
        ends, or at once when it ended already. False when this process holds
        no such job of this account (``jobs.JobStore.when_finished``)."""
        return job_store.jobs.when_finished(self.user_key, job_id, told)

    def cancel_job(self, job_id: str) -> None:
        if not job_store.jobs.cancel(self.user_key, job_id):
            raise JobNotFound(f"no download job {job_id!r} to cancel")



def _start(job, run, user_key: str) -> dict[str, Any]:
    """Start *job*'s worker, or end the job and give its slot back.

    Returns the job's row as it is before the worker runs, which is what the
    request that started it answers. Read after the start, it would be
    whatever the worker had reached by then: a fast one finishes first, and an
    unchanged refresh would answer as a dataset already held, with a 200.
    """
    from utk_curio.backend.app.projects import visitor_copies

    row = job.to_row()
    try:
        # For the visitor whose request starts it: a hosted guest's download
        # is named after them on the worker's thread, which holds no request.
        job_store.run_in_background(visitor_copies.carrying(run))
    except Exception as exc:  # noqa: BLE001 - no thread, so nothing else will
        ratelimit.download_slots.release(user_key)
        job_store.jobs.finish(job, "failed", error=_failure_words(f"{exc}", user_key), stage_message="Failed")
        raise
    return row


def _failure_words(text: str, user_key: str, limit: int = 300) -> str:
    """*text*, a failed job's words, with every key the account saved, and
    this Curio's own, taken out whole (``sink_keys``), then cut to *limit*."""
    return sink_keys.scrub(text, accounts=(user_key,))[:limit]


def _failure_text(exc: Exception) -> str:
    """What a failed add or Cache files job says of *exc*, an error no
    ``except`` before its last one took: the words of a read's refusal
    (``reads.ReadRefused``), of a read whose sandbox could not be asked or
    whose answer broke off or timed out
    (``sandbox_client.SandboxTransportError``) and of the Data Catalog's
    refusal of an import (``DatasetCatalogError``) as they are, which a
    page shows; else the error's class and its words
    (``test_storage_add_path.py``'s
    ``test_a_geopackage_add_that_fails_says_why_in_its_own_words``,
    ``test_cache_collection.py``'s
    ``test_a_cache_that_fails_says_why_in_the_words_of_what_refused_it``)."""
    from utk_curio.backend.app.datasets.service import DatasetCatalogError
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadRefused

    if isinstance(exc, (ReadRefused, SandboxTransportError, DatasetCatalogError)):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


def _bucket_host(manifest: DiscoverySourceManifest) -> str | None:
    """The host a mounted bucket's files are read from, as its details name
    it, or None for a source that does not mount."""
    from utk_curio.backend.app.discovery.domain.bucket_mount import NotMountable, bucket_mount

    try:
        return bucket_mount(manifest).host
    except NotMountable:
        return None


def _own_texts(resource) -> tuple:
    """What a row says itself: its name, its description and its files."""
    return (resource.name, resource.description, *(str(v) for row in resource.fields for v in row.get("values", [])))


def _in_their_own_words(found, text: str) -> bool:
    """Whether the rows of one source that a search finds (:func:`_matching`)
    say every word of *text* themselves. When one does, only such rows are
    found."""
    return all(text_match.matches(text, *_own_texts(r)) for r in found)


def _matching(manifest: DiscoverySourceManifest, resources, text: str, fmt: str | None = None) -> list:
    """Those of *resources*, rows of what *manifest* declares, that a search
    finds: by a row's name, description and files, and by its source's name,
    description and tags (``text_match.matching``). Of those that download as
    *fmt*, when it is given."""
    return text_match.matching(
        text,
        [r for r in resources if not fmt or fmt in r.formats],
        own=_own_texts,
        shared=(manifest.name, manifest.description, *manifest.tags),
    )


def _refusal(manifest: DiscoverySourceManifest, group: scanning.Group | None) -> str | None:
    """Why adding a storage row whole would be refused, from its last scan's
    files; None when it would not, or when the row is not a storage row.

    Asked on every request rather than kept with the scan, which every user
    shares, so it follows the limits as they are now. A row that takes an
    Area is not refused for its files' sizes: an Area reads only part of them."""
    if group is None:
        return None
    return add_refusal(manifest, group.spec, group.files, for_area=scanning.takes_area(manifest, group.spec))


def _parameters_for(manifest: DiscoverySourceManifest, resource) -> tuple:
    """The parameters an add of *resource* takes: what the manifest declares
    for it, narrowed to the ones the provider says apply to this row."""
    declared = manifest.declared_parameters(_base_resource_id(manifest, resource.resource_id))
    applies = getattr(resource, "parameter_ids", None)
    if applies is None:
        return declared
    return tuple(spec for spec in declared if spec.id in applies)


def _base_resource_id(manifest: DiscoverySourceManifest, resource_id: str) -> str | None:
    """The declared resource a row comes from: a storage row's id may carry a
    split value or a file after the resource's own id."""
    if not manifest.resources:
        return None
    base = resource_id.split("@", 1)[0].split("/", 1)[0]
    return base if manifest.resource(base) is not None else None


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    import time as _time

    return _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime(ts))


def _user_by_id(user_id: int | None):
    """The ``User`` row, loaded in whatever session is current here."""
    if user_id is None:
        return None
    from utk_curio.backend.app.users import repositories as user_repo

    return user_repo.user_by_id(user_id)


def _query(q: str, fmt: str | None, limit: int | None, cursor: str | None) -> SearchQuery:
    try:
        size = int(limit) if limit is not None else DEFAULT_SEARCH_LIMIT
    except (TypeError, ValueError):
        size = DEFAULT_SEARCH_LIMIT
    return SearchQuery(
        text=(q or "").strip(),
        fmt=(fmt or "").strip().lower() or None,
        limit=max(1, min(size, MAX_SEARCH_LIMIT)),
        cursor=cursor,
    )

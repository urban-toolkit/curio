"""Add a service source's resource to the Data Catalog.

A service is told where and what, and answers once. For OpenStreetMap,
autk-db's ``loadOsm``, run in Node by ``providers/autark_osm.py``, writes one
GeoJSON file per Autark layer, one feature per OpenStreetMap way or relation,
in autk-db's workspace CRS (EPSG:3395). Each layer is moved to WGS84, as
GeoJSON requires, with its features and properties as Autark built them, its
numeric tags written as numbers, by the read ``discovery.osm_layer``
(``sandbox/reads/osm_layers.py``, :func:`layer_geojson`), and installed: one
layer as an ordinary dataset, several as one ``osm.x`` layer group, the group
an uploaded ``.pbf`` forms. A service whose resource is GeoParquet (Overture)
writes its table itself, already in WGS84, and the file is moved in as it is.

A photo a ``request`` source's service gives as map tiles is added without
asking the service for anything: its dataset is one row that says which photo
it is and where it lies, and its tiles are downloaded for the runs that read
them.
"""

from __future__ import annotations

import functools
import shutil
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from utk_curio.backend.app import reads
from utk_curio.backend.app.common.user_storage import user_key_segment, users_base
from utk_curio.backend.app.discovery.domain import parameters as P
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, FolderBeingHandedOver, ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.infrastructure import ratelimit
from utk_curio.sandbox.reads import geo_open


#: A service's add is never part of a row, as a storage selection can be.
_WHOLE = SimpleNamespace(split=None, narrowed=False)


class _Folder:
    """Where a service's files are while they are indexed, as a provider
    reports a file it can read in place."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def local_path(self, relpath: str) -> Path:
        return self.root / relpath


def place_label(values: dict[str, Any]) -> str:
    """The area a download covers, for its title: "Golf (Illinois)", a box's
    place name, or the box as the area field shows it."""
    area = values.get("area") or {}
    names = area.get("names")
    if names:
        return f"{', '.join(names.get('areas') or [])} ({names.get('geocodeArea', '')})"
    if area.get("label"):
        return str(area["label"])
    box = area.get("box")
    if box:
        west, south, east, north = box
        return f"{west:.4f}, {south:.4f} to {east:.4f}, {north:.4f}"
    return "the area"


def layer_geojson(layer, *, in_wgs84: bool, what: str, account) -> bytes:
    """The GeoJSON a Discovery add keeps of *layer*, a file Autark's loader
    wrote (``autark_osm.LoadedLayer``): the read ``discovery.osm_layer``
    (``osm_layers.layer_geojson``) made for *account*, which its caller
    names (an add a Discovery job makes serves no request), from a copy of
    the file in the read inbox when isolation is on (``reads.in_the_inbox``),
    its positions moved to WGS84 unless *in_wgs84*, its numeric tags written
    as numbers. The read writes its file beside the layer's.

    A read refused 503, one that cannot be made now, its read inbox folder
    or copy among them, is raised as it is, since it says nothing of the
    layer; any other failure of the read raises :class:`DiscoveryError`,
    ``<what>: its <layer> layer could not be read (<the read's words>)``.
    The read inbox folder goes once the read is done; one that cannot be
    removed stays, and the log names it (``reads.removal_logged``)."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    path = Path(layer.path)
    target = path.with_name(f"{path.stem}.kept.geojson")
    folder = None
    try:
        folder, copies = reads.in_the_inbox([[path]])
        reads.read("discovery.osm_layer", copies, {"wgs84": in_wgs84}, into=target, account=account)
        with reads.made_file_opened_now():
            return target.read_bytes()
    except ReadRefused as exc:
        if exc.status == 503:
            raise
        raise DiscoveryError(f"{what}: its {layer.layer} layer could not be read ({exc})") from exc
    except (ReadFailed, SandboxTransportError) as exc:
        raise DiscoveryError(f"{what}: its {layer.layer} layer could not be read ({exc})") from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)


class ServiceAcquire:
    """Turns a service resource, and the answers to its parameters, into datasets."""

    def __init__(
        self,
        *,
        user_key: str,
        service_for: Callable[[DiscoverySourceManifest], Any],
        install_bytes: Callable[..., dict[str, Any]],
        find_held: Callable[..., dict[str, Any] | None],
        install_path: Callable[..., dict[str, Any]] | None = None,
        user=None,
    ) -> None:
        self.user_key = user_key
        #: The account an add is for, whose account each of its reads is
        #: made for (:meth:`_read_account`): an add runs on a job's thread,
        #: which serves no request.
        self.user = user
        self._service_for = service_for
        self._install_bytes = install_bytes
        self._find_held = find_held
        self._install_path = install_path

    def _read_account(self) -> str | None:
        """The account the reads of an add are made for: the one it adds
        for (``exec_collections.read_account_for``)."""
        from utk_curio.backend.app.discovery.application.exec_collections import read_account_for

        return read_account_for(self.user)

    def acquire(
        self,
        manifest: DiscoverySourceManifest,
        resource_id: str,
        *,
        title: str | None = None,
        refresh: bool = False,
        parameters: dict[str, Any] | None = None,
        stage: Callable[[str], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Ask the service and register. Returns ``{dataset, alreadyPresent, unchanged}``.

        *parameters* are answers already checked against the manifest
        (``service.start_acquire``). A collection's images move into the
        account's media folder: while that folder is not the account's own
        yet, the server's start not having handed it over
        (``media_dirs.handed_over``), the service is not asked and nothing
        is added, and it raises :class:`FolderBeingHandedOver`, in words
        that say so; and so, with ``FolderNotOpenedNow``, while the look
        that tells it cannot be made now (``cache_collection.reaching``).

        A photo of map tiles (``spec.request``) asks its service for nothing
        and moves no file (:meth:`_add_photo`), so its add takes none of the
        source's requests a minute and does not wait for the media folder.
        """
        from utk_curio.backend.app.discovery.application import cache_collection
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        spec = manifest.resource(resource_id)
        if spec is None:
            raise ResourceNotFound(f"{resource_id!r} is not a resource of {manifest.name}")
        values = dict(parameters or {})
        values_hash = P.values_hash(values) if values else None
        held = self._find_held(manifest.dir_name, resource_id, spec.dataset_format, values_hash)
        if held is not None and not refresh:
            return {"dataset": held, "alreadyPresent": True, "unchanged": True}
        if spec.request is not None:
            dataset = self._add_photo(manifest, spec, resource_id, title=title, stage=stage)
            return {"dataset": dataset, "alreadyPresent": False, "unchanged": False}
        if spec.is_collection:
            with cache_collection.reaching(self.user_key, f"{spec.name} cannot be added now"):
                ready = media_dirs.handed_over(self.user_key, strict=True)
            if not ready:
                raise FolderBeingHandedOver(f"{spec.name} cannot be added now: {media_dirs.HANDING_OVER}.")

        # One token per download: a service request is one ask, however many
        # requests the service makes to answer it.
        ratelimit.limiter.check(self.user_key, manifest.dir_name, manifest.requests_per_minute)
        service = self._service_for(manifest)
        if spec.is_collection:
            incoming = self._work_dir()
            try:
                answer = service.load(spec, values, incoming, stage=stage, cancelled=cancelled)
                # Said in the dataset's description and in the finished job's message.
                note = f"{answer.failed:,} could not be fetched" if answer.failed else None
                dataset = self._add_images(
                    manifest, spec, resource_id, answer, values, values_hash,
                    root=incoming, title=title, stage=stage, cancelled=cancelled,
                    attribution=getattr(service, "attribution", None), note=note,
                )
            finally:
                shutil.rmtree(incoming, ignore_errors=True)
            return {"dataset": dataset, "alreadyPresent": False, "unchanged": False, "note": note}
        work = self._work_dir()
        # Autark's layers are in its workspace CRS; a service that answers in
        # longitude and latitude says so.
        in_wgs84 = getattr(service, "crs", geo_open.AUTARK_WORKSPACE_CRS) == "EPSG:4326"
        # A service whose load makes reads (Overture's) is told the account
        # they are made for.
        whose = {"account": self._read_account()} if getattr(service, "reads_for_an_account", False) else {}
        try:
            layers = service.load(spec, values, work, stage=stage, cancelled=cancelled, **whose)
            filled = [layer for layer in layers if layer.features > 0]
            place = place_label(values)
            tags = spec.tag_entries(values)
            # Tags a person entered, rather than a resource's preset.
            entered = tags is not None and "tags" not in spec.options
            if not filled:
                if entered:
                    raise DiscoveryError(f"{manifest.name} has no features tagged {P.tags_label(tags)} in {place}")
                raise DiscoveryError(f"{manifest.name} has no {spec.name.lower()} in {place}")
            if stage is not None:
                stage("Adding to your Data Catalog…")
            provenance = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "parameters": values,
                "parametersHash": values_hash,
            }
            several = len(spec.options.get("layers") or ()) > 1
            if entered:
                default_prefix = f"Features tagged {P.tags_label(tags)}, {place}"
            elif several:
                default_prefix = f"{manifest.name}, {place}"
            else:
                default_prefix = f"{spec.name}, {place}"
            prefix = (title or "").strip() or default_prefix
            # One unique group per download, as a .pbf import has, so the same
            # area downloaded again forms its own group.
            group_id = f"osm.x{uuid.uuid4().hex[:8]}" if len(filled) > 1 else None
            # A tag resource's dataset names its geometry, even when it is the only one.
            suffixed = group_id is not None or tags is not None
            items = []
            for layer in filled:
                if spec.dataset_format == "parquet":
                    # A service that answers GeoParquet (Overture): the file is
                    # moved in as it is, never read into memory here.
                    if self._install_path is None:  # pragma: no cover - wired in service.py
                        raise DiscoveryError("this Curio cannot add a GeoParquet table from a service")
                    describe = getattr(service, "describe_download", None)
                    items.append(
                        self._install_path(
                            layer.path,
                            f"{service.type}_{layer.layer}.parquet",
                            "parquet",
                            title=f"{prefix} ({layer.layer})" if suffixed else prefix,
                            discovery_source=provenance,
                            description=describe(spec, place) if describe else None,
                            row_count=layer.features,
                            feature_count=layer.features,
                            group_id=group_id,
                            layer_name=layer.layer,
                        )
                    )
                    continue
                blob = layer_geojson(layer, in_wgs84=in_wgs84, what=manifest.name, account=self._read_account())
                items.append(
                    self._install_bytes(
                        blob,
                        f"osm_{layer.layer}.geojson",
                        "geojson",
                        title=f"{prefix} ({layer.layer})" if suffixed else prefix,
                        feature_count_override=layer.features,
                        group_id=group_id,
                        layer_name=layer.layer,
                        discovery_source=provenance,
                    )
                )
        finally:
            shutil.rmtree(work, ignore_errors=True)

        primary = items[0]
        if len(items) > 1:
            primary["importedDatasetCount"] = len(items)
        return {"dataset": primary, "alreadyPresent": False, "unchanged": False}

    def _add_images(
        self, manifest, spec, resource_id, answer, values, values_hash, *, root: Path,
        title, stage, cancelled, attribution: str | None = None, note: str | None = None,
    ) -> dict[str, Any]:
        """A service's images as one collection, its files where a node reads
        a downloaded collection's: ``objects/<datasetId>/<file_id>.<ext>``."""
        from utk_curio.backend.app.discovery.application import cache_collection, index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        place = place_label(values)
        if not answer.images:
            if answer.found and answer.skipped:
                raise DiscoveryError(
                    f"{manifest.name} found {answer.found:,} in {place} and kept no "
                    f"{spec.name.lower()}: {answer.skip_reason or 'none could be downloaded'}"
                )
            raise DiscoveryError(f"{manifest.name} has no {spec.name.lower()} in {place} that match")
        if self._install_path is None:  # pragma: no cover - wired in service.py
            raise DiscoveryError("this Curio cannot add a collection from a service")
        # The images move into the account's media cache, under its cap, and
        # hold their room there from this check until each has moved in: a
        # cache or add started meanwhile, in any backend process, counts them.
        with cache_collection.room_for(self.user_key, sum(image.size for image in answer.images)) as room:
            if stage is not None:
                stage(f"Indexing {len(answer.images):,} images…")
            now = time.time()
            files = [
                MatchedFile(relpath=image.relpath, size=image.size, mtime=now, values={}, etag=image.image_id)
                for image in answer.images
            ]
            rows = index_collection.build_rows(
                manifest, _Folder(root), spec, files, cancelled=cancelled, account=self._read_account(),
            )
            for row, image in zip(rows, answer.images):
                # What the service says about an image is more than its pixels say:
                # the photographer, the capture time and the corrected position.
                row.update({key: value for key, value in image.columns.items() if value is not None})
            frame, columns = index_collection.to_frame(spec, rows)
            dest = root / "index.parquet"
            has_gps = index_collection.write_index(spec, frame, columns, dest)
            block = index_collection.collection_block(
                manifest, spec, resource_id, _WHOLE, files, frame, has_gps=has_gps
            )
            provenance = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                "fileCount": len(files),
                "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "fingerprint": block["fingerprint"],
                "parameters": values,
                "parametersHash": values_hash,
            }
            if stage is not None:
                stage("Adding to your Data Catalog…")
            label = (title or "").strip() or f"{spec.name}, {place}"
            description = f"{len(files):,} {spec.name.lower()} from {manifest.name} for {place}"
            if note:
                description += f"; {note}"
            if attribution:
                description += f". {attribution}"
            dataset = self._install_path(
                dest, "index.parquet", "collection",
                title=label, discovery_source=provenance, row_count=len(rows),
                collection=block, description=description + ".",
            )
            # Each image moves from the folder it was fetched into, the
            # server's own, into the collection's folder, by descriptor: the
            # node's before it is in place.
            with media_dirs.media_folder(self.user_key, "objects", dataset["id"], create=True) as target:
                for row, image in zip(rows, answer.images):
                    name = cache_collection.cached_name(row["file_id"], row["ext"])
                    cache_collection.land(functools.partial(target.move_in, image.path, name), self.user_key,
                                          room, image.size)
        return dataset

    def _add_photo(self, manifest, spec, resource_id, *, title, stage) -> dict[str, Any]:
        """A photo of map tiles as a collection of one row
        (``index_collection.photo_row``), written from the manifest alone, so
        it is added while the service is down too. The collection's
        fingerprint is of the request the manifest makes for a tile
        (``request_form.request_digest``) and of the time of the add."""
        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile
        from utk_curio.backend.app.discovery.domain.request_form import request_digest

        if self._install_path is None:  # pragma: no cover - wired in service.py
            raise DiscoveryError("this Curio cannot add a collection from a service")
        if stage is not None:
            stage("Adding to your Data Catalog…")
        now = time.time()
        said = MatchedFile(
            relpath=spec.id, size=0, mtime=now, values={},
            etag=request_digest(manifest.provider.base_url, spec.request),
        )
        frame, columns = index_collection.to_frame(spec, [index_collection.photo_row(spec, now)])
        work = self._work_dir()
        try:
            dest = work / "index.parquet"
            has_gps = index_collection.write_index(spec, frame, columns, dest)
            block = index_collection.collection_block(
                manifest, spec, resource_id, _WHOLE, [said], frame, has_gps=has_gps
            )
            provenance = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                "fileCount": 1,
                "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "fingerprint": block["fingerprint"],
            }
            description = f"{spec.name} from {manifest.name}, as map tiles"
            attribution = getattr(self._service_for(manifest), "attribution", None)
            if attribution:
                description += f". {attribution}"
            return self._install_path(
                dest, "index.parquet", "collection",
                title=(title or "").strip() or spec.name, discovery_source=provenance, row_count=1,
                collection=block, description=description + ".", tags=[*manifest.tags, "endpoint"],
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _work_dir(self) -> Path:
        """A fresh folder under the user's own tree, removed when the add
        ends: a service's files arrive there, beside the folder a node reads
        them from on the same disk, so they move in by rename."""
        path = (
            users_base() / user_key_segment(self.user_key) / "discovery" / "tmp"
            / f"svc{uuid.uuid4().hex[:16]}"
        )
        path.mkdir(parents=True, exist_ok=True)
        return path

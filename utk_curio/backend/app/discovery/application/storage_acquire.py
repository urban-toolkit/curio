"""Add a storage resource to the Data Catalog.

The storage half of :mod:`application.acquire`. The manifest names the
resource; a fresh scan of that one resource finds its files as they are now;
and what is added depends on the kind:

- a **table** is copied, as every source copies data. One file lands as itself
  (a shapefile, a GeoPackage and a PBF are converted on the way in, as an
  upload of one is); several files combine into one Parquet table;
- every other kind is a **collection**: an index with one row per file,
  referenced where the files are.

A bucket this deployment mounts is read in place, through its mount
(``bucket_mount_sources``): its add fails while the mount is down, and first
has rclone list its files' folders again, so the index reads a video's
details from the file as it reads a folder's. Nothing here writes to the
source.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from utk_curio.backend.app.common.safe_paths import validate_component
from utk_curio.backend.app.common.user_storage import user_key_segment, users_base
from utk_curio.backend.app.datasets.install.shapefile import ShapefileError, shapefile_to_parquet
from utk_curio.backend.app.discovery.application import bucket_mount_sources
from utk_curio.backend.app.discovery.application import combine_tables
from utk_curio.backend.app.discovery.application import index_collection
from utk_curio.backend.app.discovery.application import json_lines
from utk_curio.backend.app.discovery.application import scan as scanning
from utk_curio.backend.app.discovery.domain import parameters as P
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    DiscoveryError,
    DownloadTooLarge,
    ResourceNotFound,
    StorageUnavailable,
    UnsupportedFormatError,
)
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.infrastructure.transport import MAX_DISCOVERY_DOWNLOAD_BYTES
from utk_curio.backend.app.discovery.providers.storage_base import SHAPEFILE_PARTS

#: A file read from a folder on this machine costs no network, so its bound is
#: the disk's rather than the Discovery Catalog's download ceiling.
MAX_LOCAL_FILE_BYTES = 4 * 1024 * 1024 * 1024

#: GeoPackage and PBF conversion reads the whole file.
MAX_CONVERTED_FILE_BYTES = 512 * 1024 * 1024

#: Formats converted on the way in, bounded by ``MAX_CONVERTED_FILE_BYTES``.
CONVERTED_FORMATS = ("gpkg", "pbf")

#: A shapefile is not read without these parts beside it.
REQUIRED_SHAPEFILE_PARTS = (".dbf", ".shx")

CHUNK_BYTES = 1024 * 1024

#: Table formats installed as they are, without conversion.
DIRECT_FORMATS = ("csv", "json", "geojson", "parquet")

#: The manifest options that change how a CSV is read. A CSV declared with
#: any of them is read by them and lands as Parquet, the way many files do.
CSV_READ_OPTIONS = ("delimiter", "header")


class Cancelled(Exception):
    """The user asked for this to stop."""


def _iso_now() -> str:
    """Now, to the millisecond: a row added twice in one second is held by
    whichever add came last."""
    now = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + f".{int(now * 1000) % 1000:03d}Z"


def _narrowing(selection) -> dict[str, Any]:
    """Marks a dataset made from part of a row, so it never stands in for the row."""
    return {"narrowed": True} if selection.narrowed else {}


def _held_fingerprint(held: dict[str, Any]) -> str | None:
    """What the held dataset's files were when it was added."""
    return (held.get("collection") or {}).get("fingerprint") or (
        held.get("discoverySource") or {}
    ).get("fingerprint")


def _read_with_options(spec) -> bool:
    """Whether a table's files are read by what its manifest says, and land as
    Parquet: a CSV declared with options, and every JSON Lines table."""
    if spec.format == "jsonl":
        return True
    return spec.format == "csv" and any(key in spec.options for key in CSV_READ_OPTIONS)


def _combined(spec, files) -> bool:
    """Whether a table's *files* are added as one combined table."""
    return len(files) > 1 or _read_with_options(spec)


def _file_bound(manifest: DiscoverySourceManifest) -> int:
    """The most bytes one file of *manifest* is copied up to."""
    if manifest.provider.type == "folder":
        return MAX_LOCAL_FILE_BYTES
    return min(manifest.capabilities.max_download_bytes, MAX_DISCOVERY_DOWNLOAD_BYTES)


def _one_file_bound(manifest: DiscoverySourceManifest, fmt: str | None) -> int:
    """The bound on a table added as one file, lower for one converted on the way in."""
    bound = _file_bound(manifest)
    return min(bound, MAX_CONVERTED_FILE_BYTES) if fmt in CONVERTED_FORMATS else bound


def check_addable(manifest: DiscoverySourceManifest, spec, files, *, for_area: bool = False) -> None:
    """Refuse an add of *files* of *spec* that what the scan knows of them
    already refuses: a file or a shapefile part over its limit, a shapefile
    without its parts, more files or bytes than one table combines, or files
    that cannot be combined.

    The add checks this before it reads a byte, and a listing checks each row
    it shows, so a row that cannot be added says why in the words its add
    fails with. An add for an Area (*for_area*) is not refused for the files'
    sizes: it reads only part of each, and that part is checked once their
    footers are read.
    """
    if spec.is_collection or not files:
        return
    if not _combined(spec, files):
        if not for_area:
            _check_copy(files[0], spec.format, _one_file_bound(manifest, spec.format))
        return
    local = manifest.provider.type == "folder"
    if for_area:
        combine_tables.check_count(files)
    else:
        combine_tables.check_bounds(files, local=local)
    if not local and not for_area:
        # A bucket's files are copied here one at a time to be combined.
        bound = _file_bound(manifest)
        for found in files:
            _check_copy(found, spec.format, bound)
    combine_tables.check_format(spec)


def add_refusal(manifest: DiscoverySourceManifest, spec, files, *, for_area: bool = False) -> str | None:
    """Why an add of *files* of *spec* would be refused, or None when it would not."""
    try:
        check_addable(manifest, spec, files, for_area=for_area)
    except DiscoveryError as exc:
        return str(exc)
    return None


def _stopped_short(manifest: DiscoverySourceManifest, spec, stopped_at: dict[str, Any]) -> str:
    """Why an add of *spec* is refused when its scan stopped short of the
    source: each bound it met (``ScanResult.stopped_at``). Part of the row
    holds fewer files, lies in fewer folders, or leaves out the folders too
    deep to read; no part of it lists a long folder in fewer pages, or reads
    a next page that is not at the source's address."""
    said = []
    if scanning.ROW_FILES in stopped_at:
        said.append(
            f"{spec.name} has more than {stopped_at[scanning.ROW_FILES]:,} files, the most "
            f"{manifest.name} adds at once"
        )
    if scanning.LISTING_FILES in stopped_at:
        files = scanning._counted(stopped_at[scanning.LISTING_FILES], "file", "files")
        said.append(f"{spec.name} is past the {files} one listing of {manifest.name} holds")
    if scanning.FOLDERS in stopped_at:
        folders = scanning._counted(stopped_at[scanning.FOLDERS], "folder", "folders")
        said.append(f"{spec.name} is in more than {folders}, the most {manifest.name} reads at once")
    if scanning.PAGES in stopped_at:
        pages = scanning._counted(stopped_at[scanning.PAGES], "page", "pages")
        said.append(
            f"{spec.name} has a folder whose listing runs past {pages}, the most {manifest.name} reads of one folder"
        )
    if scanning.ELSEWHERE in stopped_at:
        pages = scanning._counted(stopped_at[scanning.ELSEWHERE], "page", "pages")
        said.append(
            f"{spec.name} has a listing that stops after {pages}, because its next page is not at the source's address"
        )
    if scanning.DEPTH in stopped_at:
        skipped = stopped_at[scanning.DEPTH]
        levels = scanning._counted(skipped.levels, "level", "levels")
        said.append(
            f"{spec.name} has {scanning.skipped_text(skipped)}, below the {levels} of folders {manifest.name} reads"
        )
    if any(bound in stopped_at for bound in (scanning.ROW_FILES, scanning.FOLDERS, scanning.DEPTH)):
        said.append("add part of it")
    return "; ".join(said)


def _check_copy(found, fmt: str | None, bound: int) -> None:
    """Refuse a file whose copy, or whose shapefile parts' copies, *bound* stops."""
    if found.size > bound:
        raise DownloadTooLarge(f"{found.relpath} is {found.size:,} bytes; the limit here is {bound:,}")
    if fmt != "shp":
        return
    parts = {part.relpath[-4:].lower(): part for part in found.parts}
    for suffix in SHAPEFILE_PARTS:
        part = parts.get(suffix)
        if part is None:
            if suffix in REQUIRED_SHAPEFILE_PARTS:
                raise ResourceNotFound(f"{found.relpath} needs its {suffix} beside it")
        elif part.size > bound:
            raise DownloadTooLarge(f"{part.relpath} is {part.size:,} bytes; the limit here is {bound:,}")


class StorageAcquire:
    """Turns one storage resource row into Data Catalog datasets."""

    def __init__(
        self,
        *,
        user_key: str,
        storage_for: Callable[[DiscoverySourceManifest], Any],
        install_path: Callable[..., dict[str, Any]],
        import_layers: Callable[..., dict[str, Any]],
        find_held: Callable[[str, str, str | None], dict[str, Any] | None],
        user=None,
    ) -> None:
        self.user_key = user_key
        #: The account an add is for, whose account each of its reads is
        #: made for (:meth:`_read_account`): an add runs on a job's thread,
        #: which serves no request.
        self.user = user
        self._storage_for = storage_for
        self._install_path = install_path
        self._import_layers = import_layers
        self._find_held = find_held

    def acquire(
        self,
        manifest: DiscoverySourceManifest,
        resource_id: str,
        *,
        title: str | None = None,
        refresh: bool = False,
        filters: dict[str, Any] | None = None,
        files: list[str] | None = None,
        parameters: dict[str, Any] | None = None,
        progress: Callable[[int, int | None], None] | None = None,
        items: Callable[[int, int | None], None] | None = None,
        stage: Callable[[str], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Add the row *resource_id*. Returns ``{dataset, alreadyPresent, unchanged}``.

        *filters* and *files* narrow the row to some of its files. A narrowed
        add is always a new dataset: it is not the row, so holding one says
        nothing about holding the other.

        *parameters* are the answers already checked against the manifest: an
        Area, for a row of GeoParquet files, reads each file only where it
        meets the area. The same row for another area is another dataset.

        *refresh* adds a held row again. When its files are as they were, the
        held dataset is the answer; when they changed, a new dataset is added.
        """
        values = dict(parameters or {})
        values_hash = P.values_hash(values) if values else None
        area = (values.get("area") or {}).get("box")
        selection = scanning.narrow(
            scanning.parse_resource_id(manifest, resource_id), filters=filters, files=files
        )
        spec = selection.spec
        if area is not None and not scanning.takes_area(manifest, spec):
            raise P.ParameterError(
                f"an Area narrows a table of GeoParquet files, and {spec.name} is not one; "
                "add it without an Area"
            )
        held = None if selection.narrowed else self._find_held(
            manifest.dir_name, resource_id, None, values_hash
        )
        if held is not None and not refresh:
            return {"dataset": held, "alreadyPresent": True, "unchanged": True}

        # A bucket this deployment mounts is read in place, so its add needs
        # the mount: down, it fails with why, rather than index its videos
        # with nothing read from them.
        mount = bucket_mount_sources.ensure(manifest)
        if mount.state == "down":
            raise StorageUnavailable(f"{manifest.name} cannot be read now: {mount.reason}")
        provider = self._storage_for(manifest)
        if stage:
            stage("Finding the files…")
        result = scanning.scan(manifest, provider, selection=selection, cancelled=cancelled)
        if cancelled is not None and cancelled():
            raise Cancelled()
        if result.truncated:
            raise DownloadTooLarge(_stopped_short(manifest, spec, result.stopped_at))
        files = [f for group in result.groups for f in group.files]
        if not files:
            raise ResourceNotFound(f"no files of {manifest.name} match {resource_id}")
        name = scanning.group_name(result.groups[0]) if result.groups else spec.name
        fingerprint = index_collection.fingerprint(files)
        if held is not None and _held_fingerprint(held) == fingerprint:
            return {"dataset": held, "alreadyPresent": True, "unchanged": True}

        check_addable(manifest, spec, files, for_area=area is not None)
        if mount.mounted and area is None:
            # Read through the mount: a file uploaded since rclone last listed
            # its folder shows once that folder is listed again.
            bucket_mount_sources.refresh(manifest, bucket_mount_sources.folders_of(
                mount, [entry.relpath for found in files for entry in (found, *found.parts)],
            ))
        if area is not None:
            dataset = self._add_area(
                manifest, provider, spec, selection, files, area=area, values=values,
                values_hash=values_hash, resource_id=resource_id, name=name, title=title,
                held=held, fingerprint=fingerprint, items=items, stage=stage, cancelled=cancelled,
            )
            if dataset.get("alreadyPresent"):
                return dataset
            return {"dataset": dataset, "alreadyPresent": False, "unchanged": False}
        if spec.is_collection:
            dataset = self._add_collection(
                manifest, provider, spec, selection, files, resource_id=resource_id,
                title=title or name, items=items, stage=stage, cancelled=cancelled,
            )
            return {"dataset": dataset, "alreadyPresent": False, "unchanged": False}
        if _combined(spec, files):
            dataset, note = self._add_combined(
                manifest, provider, spec, selection, files, resource_id=resource_id,
                title=title or name, items=items, stage=stage, cancelled=cancelled,
                fingerprint=fingerprint,
            )
            return {
                "dataset": dataset, "alreadyPresent": False, "unchanged": False,
                **({"note": note} if note else {}),
            }

        only = files[0]
        discovery_source = {
            "sourceId": manifest.dir_name,
            "sourceName": manifest.name,
            "resourceId": resource_id,
            "sourcePath": only.relpath,
            "fileCount": 1,
            "fetchedAt": _iso_now(),
            "fingerprint": fingerprint,
            **_narrowing(selection),
        }
        dataset = self._add_file(
            manifest,
            provider,
            spec.format,
            only,
            title=title or name,
            discovery_source=discovery_source,
            held=held,
            progress=progress,
            cancelled=cancelled,
        )
        if dataset.get("alreadyPresent"):
            return dataset
        # A GeoPackage or PBF whose import left out layers says which.
        return {
            "dataset": dataset, "alreadyPresent": False, "unchanged": False,
            **({"note": dataset["note"]} if dataset.get("note") else {}),
        }

    # ── GeoParquet files in an area ────────────────────────────────────────

    def _add_area(
        self, manifest, provider, spec, selection, files, *, area, values, values_hash, resource_id,
        name, title, held, fingerprint, items, stage, cancelled,
    ) -> dict[str, Any]:
        """The rows of a row's GeoParquet *files* in an area: each file's
        footer, then only its row groups that meet the area, by reads made
        for the account it adds for (``infrastructure/parquet_area.py``).
        One file lands as its part; several are combined from their parts as
        a whole row's files are, into GeoParquet with the metadata the parts
        share."""
        from utk_curio.backend.app.discovery.application.service_acquire import place_label
        from utk_curio.backend.app.discovery.infrastructure import parquet_area
        from utk_curio.backend.app.discovery.infrastructure.remote_parquet import (
            MAX_FOOTER_BYTES,
            RemoteParquet,
        )

        place = place_label(values)
        if stage:
            stage(f"Reading the index of {len(files):,} {'file' if len(files) == 1 else 'files'}…")
        remotes = [
            RemoteParquet(provider.transport, provider.file_url(found.relpath), found.size,
                          max_footer_bytes=MAX_FOOTER_BYTES, cancelled=cancelled)
            for found in files
        ]
        found_by = {id(remote): found for remote, found in zip(remotes, files)}
        parts = parquet_area.plan(
            remotes, area, bound=_file_bound(manifest), what=spec.name, account=self._read_account(),
        )
        with tempfile.TemporaryDirectory(dir=self._tmp_dir()) as tmp:
            work = Path(tmp)
            staged: dict[str, Path] = {}
            rows: dict[str, int] = {}
            geos: dict[str, dict[str, Any]] = {}
            digest = hashlib.sha256()
            for index, part in enumerate(parts, start=1):
                found = found_by[id(part.remote)]
                path = work / f"area-{index:06d}.parquet"
                wrote = parquet_area.write([part], path, stage=stage, account=self._read_account())
                if wrote.rows:
                    staged[found.relpath] = path
                    rows[found.relpath] = wrote.rows
                    geos[found.relpath] = wrote.geo
                    digest.update(f"{found.relpath} {_sha256_of(path)}\n".encode())
                if items is not None:
                    items(index, len(parts))
            kept = [found for found in files if found.relpath in staged]
            if not kept:
                raise DiscoveryError(f"{spec.name} has nothing in {place}")
            sha = digest.hexdigest()
            if held is not None and (held.get("discoverySource") or {}).get("contentSha256") == sha:
                return {"dataset": held, "alreadyPresent": True, "unchanged": True}
            discovery_source = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                "fileCount": len(files),
                "fetchedAt": _iso_now(),
                "fingerprint": fingerprint,
                "contentSha256": sha,
                "parameters": values,
                "parametersHash": values_hash,
                **_narrowing(selection),
            }
            title = title or f"{name}, {place}"
            if not _combined(spec, files):
                only = files[0]
                discovery_source["sourcePath"] = only.relpath
                return self._install_path(
                    staged[only.relpath], _filename(only.relpath), "parquet", title=title,
                    discovery_source=discovery_source, description=f"The rows of {only.relpath} in {place}.",
                    row_count=rows[only.relpath], feature_count=rows[only.relpath],
                )
            geo, extent = parquet_area.combined_geo([geos[found.relpath] for found in kept], what=spec.name)
            # The combined table, as GeoParquet whatever the combining wrote.
            dest = work / "dataset" / f"{spec.id}.parquet"
            dest.parent.mkdir()
            combined = combine_tables.combine(
                spec, kept, stage=lambda found, _into, _index: staged[found.relpath],
                tmp=work, dest=dest, cancelled=cancelled, account=self._read_account(), geo=(geo, extent),
            )
            discovery_source["fields"] = ",".join(spec.template.names)
            return self._install_path(
                dest, dest.name, "parquet", title=title, discovery_source=discovery_source,
                row_count=combined.rows, feature_count=combined.rows,
                description=f"The rows of {len(kept):,} {spec.format} files of {manifest.name} in {place}.",
            )

    # ── a collection ───────────────────────────────────────────────────────

    def _add_collection(
        self, manifest, provider, spec, selection, files, *, resource_id, title, items, stage, cancelled
    ) -> dict[str, Any]:
        if stage:
            stage(f"Indexing {len(files):,} files…")
        rows = index_collection.build_rows(
            manifest, provider, spec, files, items=items, cancelled=cancelled, account=self._read_account(),
        )
        frame, columns = index_collection.to_frame(spec, rows)
        with tempfile.TemporaryDirectory(dir=self._tmp_dir()) as tmp:
            dest = Path(tmp) / "index.parquet"
            joined = index_collection.join_metadata(
                manifest, provider, spec, frame, columns, dest, account=self._read_account(),
            )
            if joined is None:
                has_gps = index_collection.write_index(spec, frame, columns, dest)
                block = index_collection.collection_block(
                    manifest, spec, resource_id, selection, files, frame, has_gps=has_gps
                )
            else:
                has_gps, summary = joined
                block = index_collection.collection_block_of(
                    manifest, spec, resource_id, selection, files, summary, has_gps=has_gps
                )
            discovery_source = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                "fileCount": len(files),
                "fields": ",".join(spec.template.names),
                "fetchedAt": _iso_now(),
                "fingerprint": block["fingerprint"],
                **_narrowing(selection),
            }
            label = scanning.KIND_LABEL.get(spec.kind, "Files").lower()
            return self._install_path(
                dest,
                "index.parquet",
                "collection",
                title=title,
                discovery_source=discovery_source,
                row_count=len(rows),
                collection=block,
                description=(
                    f"{len(files):,} {label} from {manifest.name}, indexed where they are."
                ),
            )

    # ── many table files ───────────────────────────────────────────────────

    def _add_combined(
        self, manifest, provider, spec, selection, files, *, resource_id, title, items, stage,
        cancelled, fingerprint,
    ) -> tuple[dict[str, Any], str | None]:
        """The table *files* combine into, and what the add says of the lines
        a JSON Lines table skipped, or None."""
        lines = json_lines.Reading.of(spec) if spec.format == "jsonl" else None
        if stage:
            stage(f"{'Reading' if lines else 'Combining'} {len(files):,} {'file' if len(files) == 1 else 'files'}…")
        with tempfile.TemporaryDirectory(dir=self._tmp_dir()) as tmp:
            tmp_dir = Path(tmp)
            dest = tmp_dir / f"{spec.id}.parquet"
            try:
                combined = combine_tables.combine(
                    spec,
                    files,
                    stage=lambda found, into, index: self._stage_for_combine(
                        manifest, provider, spec, found, into, index, cancelled, lines=lines, stage=stage,
                    ),
                    tmp=tmp_dir,
                    dest=dest,
                    items=items,
                    cancelled=cancelled,
                    account=self._read_account(),
                )
            except combine_tables.NoRows as exc:
                skipped = lines.skipped.note() if lines is not None else None
                if skipped is None:
                    raise
                raise combine_tables.NoRows(f"{exc}; {skipped}") from None
            note = lines.skipped.note() if lines is not None else None
            discovery_source = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                "fileCount": len(files),
                "fields": ",".join(spec.template.names),
                "fetchedAt": _iso_now(),
                "fingerprint": fingerprint,
                **_narrowing(selection),
            }
            if len(files) == 1:
                discovery_source["sourcePath"] = files[0].relpath
                description = f"Read from {files[0].relpath} of {manifest.name}"
            else:
                description = f"Combined from {len(files):,} {spec.format} files of {manifest.name}"
            dataset = self._install_path(
                combined.path,
                dest.name,
                "parquet",
                title=title,
                discovery_source=discovery_source,
                row_count=combined.rows,
                description=description + (f"; {note}." if note else "."),
            )
            return dataset, note

    def _stage_for_combine(
        self, manifest, provider, spec, found, into: Path, index: int, cancelled, *, lines=None, stage=None,
    ) -> Path | list[Path]:
        """A local path to read *found* from, UTF-8 when it is text; for a
        JSON Lines file, read by *lines*, the Parquet parts of its rows."""
        from utk_curio.backend.app.datasets.infrastructure.text_encoding import (
            TextDecodeError,
            _first_invalid_utf8,
            transcode_file_to_utf8,
        )

        local = provider.local_path(found.relpath)
        copied = local is None
        if local is None:
            if spec.format == "shp":
                folder = into / f"part-{index:06d}"
                folder.mkdir()
                local, _sha = self._stage_shapefile(
                    provider, found, folder, _file_bound(manifest), None, cancelled
                )
            else:
                local = into / f"part-{index:06d}{Path(found.relpath).suffix.lower()}"
                self._copy(provider, found.relpath, local, _file_bound(manifest), found.size, None, cancelled)
        if lines is not None:
            parts = lines.read(
                Path(local), found.relpath, into, f"part-{index:06d}", account=self._read_account(), stage=stage,
                cancelled=cancelled,
            )
            if copied:
                # Its rows are in the parts; the next file's copy takes its room.
                Path(local).unlink()
            return parts
        if spec.format in ("csv", "json", "geojson") and _first_invalid_utf8(local) is not None:
            target = into / f"part-{index:06d}-utf8{Path(found.relpath).suffix.lower()}"
            try:
                transcode_file_to_utf8(local, target, what=found.relpath)
            except TextDecodeError as exc:
                raise combine_tables.CombineError(str(exc)) from exc
            return target
        return Path(local)

    # ── one table file ─────────────────────────────────────────────────────

    def _add_file(
        self,
        manifest,
        provider,
        fmt: str,
        found,
        *,
        title: str,
        discovery_source: dict[str, Any],
        held,
        progress,
        cancelled,
    ) -> dict[str, Any]:
        # check_addable has refused a file already over this; the copy still
        # stops at it, for a file that grew since the scan.
        bound = _one_file_bound(manifest, fmt)
        filename = _filename(found.relpath)
        with tempfile.TemporaryDirectory(dir=self._tmp_dir()) as tmp:
            work = Path(tmp)
            if fmt == "shp":
                # Its sha covers every part, so a changed .dbf is a change.
                staged, sha = self._stage_shapefile(provider, found, work, bound, progress, cancelled)
            else:
                staged = work / filename
                sha = self._copy(provider, found.relpath, staged, bound, found.size, progress, cancelled)
            if held is not None and (held.get("discoverySource") or {}).get("contentSha256") == sha:
                return {"dataset": held, "alreadyPresent": True, "unchanged": True}
            discovery_source = {**discovery_source, "contentSha256": sha}
            if fmt in DIRECT_FORMATS:
                return self._install_path(staged, filename, fmt, title=title, discovery_source=discovery_source)
            if fmt == "shp":
                parquet = work / (Path(filename).stem + ".parquet")
                try:
                    shapefile_to_parquet(staged, parquet, account=self._read_account())
                except ShapefileError as exc:
                    raise UnsupportedFormatError(f"the shapefile {filename!r} could not be read ({exc})") from exc
                return self._install_path(
                    parquet, parquet.name, "parquet", title=title, discovery_source=discovery_source
                )
            if fmt in ("gpkg", "pbf"):
                return self._import_layers(
                    fmt, staged.read_bytes(), filename, title=title, discovery_source=discovery_source
                )
        raise CapabilityUnsupported(f"{fmt} cannot be added from {manifest.name}")

    def _read_account(self) -> str | None:
        """The account the reads of an add are made for: the one it adds
        for (``exec_collections.read_account_for``)."""
        from utk_curio.backend.app.discovery.application.exec_collections import read_account_for

        return read_account_for(self.user)

    def _stage_shapefile(self, provider, found, work: Path, bound, progress, cancelled) -> tuple[Path, str]:
        """The shapefile and its parts, staged under one name, and one sha of them all.

        The parts are the ones the scan found beside it, in whatever case the
        source names them (``roads.DBF`` beside ``roads.SHP``), and are staged
        in lower case beside ``data.shp``, where the reader looks for them.
        A shapefile without the parts it needs was refused by check_addable.
        """
        folder = work / "shapefile"
        folder.mkdir()
        shp = folder / "data.shp"
        digest = hashlib.sha256()
        sha = self._copy(provider, found.relpath, shp, bound, found.size, progress, cancelled)
        digest.update(f".shp {sha}\n".encode())
        parts = {part.relpath[-4:].lower(): part for part in found.parts}
        for suffix in SHAPEFILE_PARTS:
            part = parts.get(suffix)
            if part is None:
                continue
            part_sha = self._copy(provider, part.relpath, folder / f"data{suffix}", bound, part.size, None, cancelled)
            digest.update(f"{suffix} {part_sha}\n".encode())
        return shp, digest.hexdigest()

    def _copy(self, provider, relpath, dest: Path, bound, total, progress, cancelled) -> str:
        """Stream one file of the source into *dest*, capped and hashed.

        A file on this machine is read from where it is; a remote one is
        written to *dest* as it arrives, never held in memory whole.
        """
        if provider.local_path(relpath) is None:
            return self._copy_remote(provider, relpath, dest, bound, total, progress, cancelled)
        digest = hashlib.sha256()
        written = 0
        with provider.open(relpath) as source, dest.open("wb") as out:
            while True:
                if cancelled is not None and cancelled():
                    raise Cancelled()
                chunk = source.read(CHUNK_BYTES)
                if not chunk:
                    break
                written += len(chunk)
                if written > bound:
                    raise DownloadTooLarge(f"{relpath} is larger than the {bound:,}-byte limit")
                digest.update(chunk)
                out.write(chunk)
                if progress is not None:
                    progress(written, total)
        return digest.hexdigest()

    def _copy_remote(self, provider, relpath, dest: Path, bound, total, progress, cancelled) -> str:
        """A remote file streamed through the transport into *dest*, capped by
        the transport at *bound* and hashed on the way."""
        digest = hashlib.sha256()
        state = {"written": 0, "stopped": False}

        def sink(chunk: bytes) -> None:
            if cancelled is not None and cancelled():
                state["stopped"] = True
                raise Cancelled()
            state["written"] += len(chunk)
            digest.update(chunk)
            out.write(chunk)
            if progress is not None:
                progress(state["written"], total)

        with dest.open("wb") as out:
            try:
                provider.stream(relpath, sink, max_bytes=bound, ceiling=bound)
            except Cancelled:
                raise
            except Exception:
                # The transport reports an error raised by the sink as a failed
                # download; a stop the user asked for is a cancel all the same.
                if state["stopped"]:
                    raise Cancelled() from None
                raise
        return digest.hexdigest()

    def _tmp_dir(self) -> Path:
        path = users_base() / user_key_segment(self.user_key) / "discovery" / "tmp"
        path.mkdir(parents=True, exist_ok=True)
        return path


_SUFFIX_RE = re.compile(r"\.[a-z0-9]{1,16}")


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _filename(relpath: str) -> str:
    """A store-safe filename for *relpath*'s last part, keeping its extension."""
    from werkzeug.utils import secure_filename

    last = relpath.rsplit("/", 1)[-1]
    suffix = Path(last).suffix.lower()
    if not _SUFFIX_RE.fullmatch(suffix):
        suffix = ""
    stem = secure_filename(last[: len(last) - len(suffix)]) or "data"
    return validate_component(stem[: 120 - len(suffix)] + suffix, field="file name")


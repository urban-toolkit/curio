"""Index a collection resource: one row per file, the files left where they are.

A folder of tiles, frames, photos or recordings is one dataset. What lands in
the Data Catalog is its index, a Parquet table with one row per file:

- who the file is: ``file_id`` (stable across re-indexing), ``relpath``,
  ``name``, ``ext``, ``kind``, ``bytes``, ``mtime``;
- every capture of the resource's template, typed (a ``year``, a ``sensor``);
- what the file says about itself, by kind: size and EXIF time and GPS for an
  image, duration and codec for video and audio, CRS, bands and a footprint
  for a raster, and nothing for a ``files`` resource's file, of any type;
- for frames, ``sequence``, ``frame`` and ``t_s``;
- the columns of a declared metadata table, joined on ``file_name``, ``frame``
  or a capture.

Rasters are indexed as GeoParquet with each tile's footprint, and so are
photos and frames that carry a position. Nothing is written to the source.

A photo a ``request`` source's service gives as map tiles is one row, which
says which photo it is, where it lies and at which zoom a node reads it
(:func:`photo_row`). None of its tiles is listed, and none is asked for.

What each file says of itself is read by the read ``collection.probe``
(``reads.read``), a batch of files at a time, in a process of its own while
isolation is on, from the files the read takes open (:func:`described`). Its
answer is taken as data, each detail checked for its type; this process
decodes no file and builds no coordinate system from what a file names.

A declared metadata table is read and joined onto the index by the read
``discovery.metadata`` (``sandbox/reads/collection_index.py``), which writes
the index (:func:`join_metadata`); this process reads none of the table.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from utk_curio.backend.app import reads
from utk_curio.backend.app.discovery.application import probe as probing
from utk_curio.backend.app.discovery.application.scan import MatchedFile, Noted, bounds_said, may_hold
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest, ResourceSpec
from utk_curio.backend.app.discovery.domain.request_form import picture_tile
from utk_curio.backend.app.discovery.domain.templates import compile_template
from utk_curio.sandbox.reads import collection_index
from utk_curio.sandbox.reads.collection_index import BLOCK_ONLY_COLUMNS
from utk_curio.sandbox.util.collections import TILES_EXT

PROBE_WORKERS = 4

#: The most files one read describes: a batch of a collection's files, each
#: opened once and handed to the read (``reads.MAX_HELD_FILES``).
PROBE_BATCH = 64

#: Enough of a remote file for Pillow to read an image's size and EXIF, and
#: for GDAL to read a Cloud-Optimized GeoTIFF's georeferencing.
PROBE_BYTES = 64 * 1024

#: A metadata table is read whole to be joined, so one is bounded.
MAX_METADATA_BYTES = 256 * 1024 * 1024

#: How much of a metadata table fetched from a bucket is written at a time.
TABLE_CHUNK_BYTES = 1024 * 1024

#: Names the index uses, in the order its columns appear.
LEADING_COLUMNS = ("file_id", "relpath", "name", "ext", "kind")
TRAILING_COLUMNS = ("bytes", "mtime", "probe_error")


class IndexError_(DiscoveryError):
    """A collection that cannot be indexed."""


def file_id(relpath: str) -> str:
    """Stable for a relpath, so re-indexing keeps every row's id."""
    return hashlib.sha1(relpath.encode("utf-8")).hexdigest()[:16]


def fingerprint(files: list[MatchedFile]) -> str:
    """What the files were when read: a re-add with the same fingerprint found
    nothing changed. A bucket's object tag counts too, since a Hugging Face
    listing gives no times, and so do a shapefile's other parts."""
    digest = hashlib.sha256()
    for f in sorted(files, key=lambda f: f.relpath):
        for entry in (f, *f.parts):
            line = f"{entry.relpath}\0{entry.size}\0{entry.mtime:.3f}"
            if entry.etag:
                line += f"\0{entry.etag}"
            digest.update((line + "\n").encode("utf-8"))
    return digest.hexdigest()


def _utc(ts: float) -> datetime | None:
    """*ts* as a naive UTC time; None when the source gave no time (0)."""
    if not ts or ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)


def build_rows(
    manifest: DiscoverySourceManifest,
    provider,
    spec: ResourceSpec,
    files: list[MatchedFile],
    *,
    items: Callable[[int, int | None], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    account,
) -> list[dict[str, Any]]:
    """One dict per file, in relpath order, with what each says of itself,
    read a batch of up to :data:`PROBE_BATCH` files at a time on a small
    pool (:func:`_probed`), by reads made for *account* (``reads.read``),
    which its caller names: an add names the account it adds for, and the
    pool's threads serve no request."""
    kinds = [probing.file_kind(spec.kind, f.relpath) for f in files]
    batches = [range(start, min(start + PROBE_BATCH, len(files))) for start in range(0, len(files), PROBE_BATCH)]

    def work(batch):
        if cancelled is not None and cancelled():
            return [{} for _ in batch]
        return _probed(
            provider, [files[index] for index in batch], [kinds[index] for index in batch], account=account,
        )

    rows: list[dict[str, Any]] = []
    done = 0
    with ThreadPoolExecutor(max_workers=PROBE_WORKERS) as pool:
        for batch, probed in zip(batches, pool.map(work, batches)):
            if cancelled is not None and cancelled():
                from utk_curio.backend.app.discovery.application.storage_acquire import Cancelled

                raise Cancelled()
            for index, details in zip(batch, probed):
                found = files[index]
                name = found.relpath.rsplit("/", 1)[-1]
                row: dict[str, Any] = {
                    "file_id": file_id(found.relpath),
                    "relpath": found.relpath,
                    "name": name,
                    "ext": name.rsplit(".", 1)[-1].lower() if "." in name else "",
                    "kind": kinds[index],
                }
                row.update(found.values)
                row.update(details)
                row["bytes"] = found.size
                row["mtime"] = _utc(found.mtime)
                rows.append(row)
                done += 1
                if items is not None and (done % 50 == 0 or done == len(files)):
                    items(done, len(files))
    _fill_time(spec, rows)
    if spec.kind == "frames":
        _number_frames(spec, rows)
    return rows


def _probed(provider, files: list[MatchedFile], kinds: list[str], *, account) -> list[dict[str, Any]]:
    """What each of *files* says of itself, as the kind *kinds* gives it at
    its place: nothing for a ``files`` resource's file, of any type, nor for
    a video or a recording that is not on this machine, whose details can be
    anywhere in it; for every other file, what one read of them all, made
    for *account*, found (:func:`described`): a source's file in place,
    below its own folder, or the first :data:`PROBE_BYTES` of one that is
    not on this machine, fetched first into a read inbox folder, which goes
    once the read is made. A file that cannot be read says why in its
    ``probe_error``. A read that could not be made now
    (``reads.not_made_now``), such as one the sandbox could not start or
    confine, says nothing of the files, so the add fails with it, and adding
    again reads them. The add fails so too, 503 ``runner-unavailable``, when
    this process's own fetch of a file's first bytes meets an open that
    cannot be made now: out of open files or memory, or a bucket's mount
    gone (``reads.cannot_open_now``); and when the read inbox folder, or the
    copy of those bytes it writes there, cannot be made or written, an
    ``OSError`` whatever its number (:func:`_not_copied`)."""
    from utk_curio.sandbox.reads import ReadRefused, not_opened_now

    out: list[dict[str, Any]] = [{} for _ in files]
    held, places, read_kinds, cut = [], [], [], set()
    inbox = None
    try:
        for index, (found, kind) in enumerate(zip(files, kinds)):
            if kind == "file":
                # A ``files`` resource's file is of any type: nothing is read from it.
                continue
            try:
                local = provider.local_path(found.relpath)
                if local is None and kind not in ("image", "frame", "raster"):
                    # A video's or a recording's details can be anywhere in the
                    # file, so one in a bucket is indexed from its listing alone.
                    continue
                if local is not None:
                    entry = reads.held_file(local, Path(local).parent)
                else:
                    with provider.open(found.relpath, byte_range=(0, PROBE_BYTES)) as handle:
                        head = handle.read()
                    try:
                        inbox = inbox or reads.inbox_folder()
                        entry = reads.held_file(_written(inbox, head), inbox)
                    except OSError as exc:
                        raise _not_copied(found.relpath, exc) from exc
                    if len(head) >= PROBE_BYTES:
                        cut.add(index)
            except ReadRefused:
                raise  # the folder or the copy this process makes: it says nothing of the file
            except Exception as exc:  # noqa: BLE001 - one file must not stop the rest
                unopened = reads.cannot_open_now(exc)
                if unopened is not None:
                    # It says nothing of the file: adding again reads it.
                    raise not_opened_now(found.relpath, unopened) from exc
                out[index] = {"probe_error": f"{exc}"[:200] or type(exc).__name__}
                continue
            held.append(entry)
            places.append(index)
            read_kinds.append(kind)
        for index, details in zip(places, described(held, read_kinds, account=account)):
            if isinstance(details, ReadRefused) and reads.not_made_now(details):
                raise details
            if isinstance(details, Exception):
                details = {"probe_error": f"its details could not be read: {details}"[:200]}
            details = details or {}
            if index in cut and details.get("probe_error"):
                details["probe_error"] = (
                    f"its details are past the first {PROBE_BYTES // 1024} KiB read from the source"
                )
            out[index] = details
    finally:
        if inbox is not None:
            shutil.rmtree(inbox, onexc=reads.removal_logged)
    return out


def _written(folder: Path, head: bytes) -> Path:
    """*head*, the first bytes of a file that is not on this machine,
    written in a file of its own in the folder *folder*."""
    with tempfile.NamedTemporaryFile(dir=folder, prefix="head-", delete=False) as handle:
        handle.write(head)
    return Path(handle.name)


def _not_copied(relpath: str, error: OSError):
    """The refusal of a read whose read inbox folder, or the copy of the
    first bytes of its file *relpath* written there (:func:`_written`),
    this process could not make or write, meeting *error*, an ``OSError``:
    both are this process's own, so it says nothing of the file, 503
    ``runner-unavailable``, as a read whose folder the sandbox cannot make
    is refused. An open that cannot be made now says so
    (``reads.not_opened_now``)."""
    from utk_curio.sandbox.reads import ReadRefused, not_opened_now

    unopened = reads.cannot_open_now(error)
    if unopened is not None:
        return not_opened_now(relpath, unopened)
    return ReadRefused(
        503, "runner-unavailable", f"Could not make a copy of {relpath} for this read: {error.strerror or error}",
    )


#: The statuses of a read's refusal that one of its files can cause: a read
#: of several files refused so is made again a file at a time.
FILE_REFUSALS = frozenset({403, 404, 415, 422})


def described(files: list, kinds: list[str], *, sizes: list[int] | None = None, account) -> list:
    """What each of *files*, a collection's files the read takes open
    (``reads.held_file``), says of itself, read as the kind *kinds* gives it at
    its place by one read ``collection.probe`` (``reads.read``), in a
    process of its own while isolation is on, made for *account*: an add's,
    the account it adds for, and a cache's, the account whose media folder
    caches the files. For each file, in their
    order: its details as :func:`_details_of` takes them; None for a file
    whose size is not the one *sizes* gives it, which is not whole yet; or
    the ``reads.ReadRefused`` or ``reads.ReadFailed`` that says why no read
    could be made of it. A read of several files refused for one of them
    (:data:`FILE_REFUSALS`), or stopped or failed without a result
    (``read-stopped``, ``read-failed``: ``reads.ended_without_a_result``,
    with isolation on as with it off), is made again a file at a time; any
    other refusal is every file's, a read that could not be made now
    (``reads.not_made_now``) among them (``test_media_reads.py``'s
    ``test_a_batch_whose_read_ends_without_a_result_is_read_a_file_at_a_time``).
    A sandbox that could not be asked raises
    ``sandbox_client.SandboxTransportError``."""
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    if not files:
        return []
    options: dict[str, Any] = {"kinds": list(kinds)}
    if sizes is not None:
        options["sizes"] = [int(size) for size in sizes]
    try:
        answer = reads.read("collection.probe", list(files), options, account=account)
        found = answer.get("details") if isinstance(answer, dict) else None
        if not isinstance(found, list) or len(found) != len(files):
            raise ReadFailed("The read did not describe each of its files.")
    except (ReadRefused, ReadFailed) as failed:
        for_one_file = isinstance(failed, ReadRefused) and failed.status in FILE_REFUSALS
        if len(files) == 1 or not (for_one_file or reads.ended_without_a_result(failed)):
            return [failed] * len(files)
        return [
            one
            for index in range(len(files))
            for one in described(
                files[index:index + 1], kinds[index:index + 1], sizes=None if sizes is None else sizes[index:index + 1],
                account=account,
            )
        ]
    return [None if details is None else _details_of(details) for details in found]


#: Each detail of a file the index keeps, as the read ``collection.probe``
#: answers it (``media.as_json``), and what it must be: a whole number, a
#: finite number, a raster's no-data value, a time, a raster's transform,
#: its footprint, or text of at most so many characters.
_DETAILS = {
    "width": "whole", "height": "whole", "bands": "whole", "sample_rate": "whole", "channels": "whole",
    "duration_s": "number", "fps": "number", "res": "number", "gps_lat": "latitude", "gps_lon": "longitude",
    "nodata": "nodata", "taken_at": "time", "recorded_at": "time", "transform": "transform",
    "geometry": "footprint",
    "codec": 80, "crs": 500, "crs_label": 80, "dtype": 40, "probe_error": 200,
}

#: A detail :func:`_detail` leaves out.
_LEFT_OUT = object()


def _details_of(found) -> dict[str, Any]:
    """*found*, one file's details as a read's answer holds them, taken as
    data: each detail of :data:`_DETAILS` of the type it must have, its
    times as times and its footprint as a box; anything else is left out.
    No file is read and no coordinate system is built here."""
    if not isinstance(found, dict):
        return {"probe_error": "its details could not be read"}
    out: dict[str, Any] = {}
    for key, value in found.items():
        taken = _detail(_DETAILS.get(key), value)
        if taken is not _LEFT_OUT:
            out[key] = taken
    return out


def _detail(must_be, value):
    """*value* as the index keeps a detail that *must_be* (:data:`_DETAILS`),
    or :data:`_LEFT_OUT` for a detail the index keeps none of, or a value
    that is not what it must be."""
    if must_be is None:
        return _LEFT_OUT
    if value is None:
        return None
    if isinstance(must_be, int):
        return value[:must_be] if isinstance(value, str) else _LEFT_OUT
    if isinstance(value, bool):
        return _LEFT_OUT
    if must_be == "whole":
        return value if isinstance(value, int) else _LEFT_OUT
    if must_be == "nodata" and isinstance(value, str):
        return float(value) if value in ("nan", "inf", "-inf") else _LEFT_OUT
    if must_be == "time":
        try:
            return datetime.fromisoformat(value).replace(tzinfo=None) if isinstance(value, str) else _LEFT_OUT
        except ValueError:
            return _LEFT_OUT
    if must_be == "transform":
        return value if isinstance(value, list) and len(value) <= 9 and all(map(_finite, value)) else _LEFT_OUT
    if must_be == "footprint":
        if not (isinstance(value, list) and len(value) == 4 and all(map(_finite, value))):
            return _LEFT_OUT
        from shapely.geometry import box

        return box(*value)
    if not _finite(value):
        return _LEFT_OUT
    if must_be == "latitude" and not -90 <= value <= 90:
        return _LEFT_OUT
    if must_be == "longitude" and not -180 <= value <= 180:
        return _LEFT_OUT
    return value


def _finite(value) -> bool:
    """Whether *value* is a finite number, and no true or false."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


#: Nanoseconds in one of each unit a number's ``time`` can be in.
_NANOSECONDS = {"s": 1_000_000_000, "ms": 1_000_000, "ns": 1}


def _fill_time(spec: ResourceSpec, rows: list[dict[str, Any]]) -> None:
    """A declared ``time`` capture is the file's timestamp.

    A date or strftime capture is the time as written or, with a time zone,
    that local time in UTC. An int capture with a unit is an epoch time in
    UTC. The capture's own column keeps what the path says.
    """
    if not spec.time:
        return
    column = "recorded_at" if spec.kind == "audio" else "taken_at"
    zone = ZoneInfo(spec.time_zone) if spec.time_zone else None
    for row in rows:
        value = row.get(spec.time)
        if spec.time_unit:
            moment = _epoch_time(value, spec.time_unit)
        elif isinstance(value, datetime):
            moment = value
        elif isinstance(value, date):
            moment = datetime(value.year, value.month, value.day)
        else:
            moment = None
        if moment is None:
            continue
        if zone is not None:
            # A local time the clocks show twice, in the hour a change back
            # repeats, is its first pass; one they skip reads with the offset
            # before the change (Python's fold 0).
            moment = moment.replace(tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)
        row[column] = moment


def _epoch_time(value: Any, unit: str):
    """*value* in *unit* since 1970 as a UTC time, to the nanosecond; None for
    a number no timestamp holds (past 2262)."""
    import pandas as pd

    if not isinstance(value, int) or isinstance(value, bool):
        return None
    nanoseconds = value * _NANOSECONDS[unit]
    if not -(2**63) < nanoseconds < 2**63:
        return None
    return pd.Timestamp(nanoseconds, unit="ns")


def _number_frames(spec: ResourceSpec, rows: list[dict[str, Any]]) -> None:
    """Every frame gets a sequence, a number and, with a frame rate, a time.

    ``t_s`` is the frame's number over the frame rate, so a frame has the same
    time in every dataset it is added to. The rows are put in sequence and
    frame order, which a name's sort order is not once numbers lose padding.
    """
    for row in rows:
        if row.get("sequence") is None:
            parts = row["relpath"].split("/")
            row["sequence"] = parts[-2] if len(parts) > 1 else ""
    # Keyed by the value itself: every row's sequence comes from the same
    # capture, or every row's from its folder, so they sort as one type.
    by_sequence: dict[Any, list[dict[str, Any]]] = {}
    for row in rows:
        by_sequence.setdefault(row["sequence"], []).append(row)
    ordered: list[dict[str, Any]] = []
    for name in sorted(by_sequence):
        members = by_sequence[name]
        members.sort(key=lambda r: (r.get("frame") is None, r.get("frame") or 0, r["relpath"]))
        for index, row in enumerate(members):
            if row.get("frame") is None:
                row["frame"] = index
            row["t_s"] = round(row["frame"] / spec.fps, 6) if spec.fps else None
        ordered.extend(members)
    rows[:] = ordered


def join_metadata(
    manifest: DiscoverySourceManifest, provider, spec: ResourceSpec, frame, columns, dest: Path, *, account,
) -> tuple[bool, dict[str, Any]] | None:
    """Write the index *frame*, its *columns* in their order
    (:func:`to_frame`), at *dest* with the resource's declared metadata
    table joined on, by the read ``discovery.metadata`` made for *account*
    (``reads.read``), which its caller names (:func:`_joined`). Returns
    whether the index carries positions and what the collection's block says
    of its rows (``collection_index.summary``); None, with nothing written,
    for a resource that declares no table or whose table's listing finds no
    file.

    The table's files are listed first, after the add's own scan. A listing
    the provider read short of the source (``scan.Noted``) would join the
    table in part: the add is refused, and says which limit the listing met,
    as it does when its scan stops there. Each file is read from where it is
    on this machine, or fetched from the bucket into a folder beside *dest*
    (:func:`_table_file`)."""
    if not spec.metadata:
        return None
    template = compile_template(spec.metadata["path"], reserved=frozenset())
    on = spec.metadata.get("on") or "file_name"
    noted = Noted(provider)
    found = [
        (entry, values)
        for entry in provider.scan(template.literal_prefix)
        if (values := template.match(entry.relpath)) is not None
    ]
    met = noted.stops(lambda folder: may_hold(template, folder))
    if met:
        raise IndexError_(
            f"{spec.name}: the listing of its metadata table was cut short ({'; '.join(bounds_said(met))})"
        )
    if not found:
        return None
    folder = dest.parent / "metadata"
    folder.mkdir()
    tables = [_table_file(spec, provider, entry, folder, index) for index, (entry, _values) in enumerate(found)]
    unjoined = folder / "unjoined.parquet"
    _write_unjoined(frame, unjoined)
    return _joined(spec, template, on, found, [unjoined, *tables], columns, dest, account=account)


def _table_file(spec: ResourceSpec, provider, entry, folder: Path, index: int) -> Path:
    """The metadata table *entry*, refused past :data:`MAX_METADATA_BYTES`
    as listed: the file where it is on this machine, which the read refuses
    again when it holds more than that size where it reads it
    (:func:`_joined`), else fetched from the bucket into *folder*, up to
    that size, and refused in words that name it when the fetch fails."""
    if entry.size > MAX_METADATA_BYTES:
        raise IndexError_(
            f"{spec.name}: the metadata table {entry.relpath} is {entry.size:,} bytes; "
            f"one is joined only up to {MAX_METADATA_BYTES:,}"
        )
    local = provider.local_path(entry.relpath)
    if local is not None:
        return Path(local)
    target = folder / f"table-{index:06d}{Path(entry.relpath).suffix.lower()}"
    try:
        with provider.open(
            entry.relpath, max_bytes=MAX_METADATA_BYTES, ceiling=MAX_METADATA_BYTES,
        ) as handle, target.open("wb") as out:
            while chunk := handle.read(TABLE_CHUNK_BYTES):
                out.write(chunk)
    except DiscoveryError as exc:
        raise IndexError_(f"{spec.name}: the metadata table {entry.relpath} could not be read ({exc})") from exc
    return target


def _write_unjoined(frame, path: Path) -> None:
    """*frame*, an index before its join, written at *path* as Parquet for
    the read ``discovery.metadata``: each footprint as WKB, a row with none
    as null."""
    import shapely
    from shapely.geometry.base import BaseGeometry

    if "geometry" in frame.columns:
        frame = frame.assign(geometry=[
            shapely.to_wkb(shape) if isinstance(shape, BaseGeometry) else None for shape in frame["geometry"]
        ])
    frame.to_parquet(path, index=False)


def _joined(spec: ResourceSpec, template, on: str, found, paths, columns, dest: Path, *, account):
    """The read ``discovery.metadata`` of *paths*, the index before its join
    and the tables *found* lists, made for *account* from a copy of each in
    the read inbox when isolation is on (``reads.in_the_inbox``), which
    writes the index at *dest*, reading each table up to
    :data:`MAX_METADATA_BYTES`. A table's copy holds that many bytes and one
    more at most, so a table that grew past it is not copied whole, and the
    read still tells it. A table that holds more where the read reads
    it, one that does not read, or tables with no column to join on, raise
    :class:`IndexError_` in the read's words; a
    read refused 503, one that cannot be made now, its read inbox folder or
    copies among them, is raised as it is, since it says nothing of the
    tables; any other failure of the read raises :class:`IndexError_`,
    ``<resource>: its metadata table could not be joined (<the read's
    words>)``. The read inbox folder goes once the read is done; one that
    cannot be removed stays, and the log names it
    (``reads.removal_logged``)."""
    import shutil

    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused
    from utk_curio.sandbox.reads.combine import capture_text

    folder = None
    try:
        folder, copies = reads.in_the_inbox(
            [[path] for path in paths], most={Path(table): MAX_METADATA_BYTES for table in paths[1:]},
        )
        answer = reads.read("discovery.metadata", copies, {
            "name": spec.name,
            "on": on,
            "captures": [{"name": capture.name, "type": capture.type} for capture in template.captures],
            "tables": [
                {"relpath": entry.relpath, "values": {name: capture_text(value) for name, value in values.items()}}
                for entry, values in found
            ],
            "columns": list(columns),
            "kind": spec.kind,
            "maxTableBytes": MAX_METADATA_BYTES,
        }, into=dest, account=account)
    except ReadRefused as exc:
        if exc.status == 503:
            raise
        if exc.code in ("too-large", "unreadable-table", "no-join-column"):
            raise IndexError_(str(exc)) from exc
        raise IndexError_(f"{spec.name}: its metadata table could not be joined ({exc})") from exc
    except (ReadFailed, SandboxTransportError) as exc:
        raise IndexError_(f"{spec.name}: its metadata table could not be joined ({exc})") from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    return bool(answer["gps"]), dict(answer["summary"])


def photo_row(spec: ResourceSpec, added: float) -> dict[str, Any]:
    """The one row of *spec*, a photo its service gives as map tiles
    (``spec.request``), added at the time *added*. Its ``file_id`` is that of
    the tile shown as its picture (``request_form.picture_tile``), its ``ext``
    says that it is no file (``TILES_EXT``), its ``zoom`` is the one a node
    reads the photo at, and its footprint is where the photo lies."""
    from shapely.geometry import box

    tile = spec.request.tile
    return {
        "file_id": picture_tile(tile).file_id,
        "relpath": spec.id,
        "name": spec.name,
        "ext": TILES_EXT,
        "kind": "raster",
        "zoom": tile.zoom,
        "bytes": 0,
        "mtime": _utc(added),
        "geometry": box(*tile.bounds),
    }


def to_frame(spec: ResourceSpec, rows: list[dict[str, Any]]):
    """The index as a DataFrame, or a GeoDataFrame when rows have a place."""
    import pandas as pd

    frame = pd.DataFrame(rows)
    if "transform" in frame.columns:
        frame["transform"] = frame["transform"].map(
            lambda t: json.dumps(t) if isinstance(t, list) else None
        )
    # A service's images have no path template; what it says about each is
    # in the row already.
    captures = [c.name for c in spec.template.captures] if spec.template else []
    middle = [
        c for c in frame.columns if c not in LEADING_COLUMNS + TRAILING_COLUMNS + BLOCK_ONLY_COLUMNS + ("geometry",)
    ]
    ordered_middle = [c for c in captures if c in middle] + [c for c in middle if c not in captures]
    columns = [c for c in LEADING_COLUMNS if c in frame.columns] + ordered_middle
    columns += [c for c in TRAILING_COLUMNS if c in frame.columns]
    if "probe_error" not in frame.columns:
        frame["probe_error"] = None
        columns.append("probe_error")
    return frame, columns


def write_index(spec: ResourceSpec, frame, columns, dest: Path) -> bool:
    """Write the index; returns whether it carries positions
    (``collection_index.write_index``)."""
    return collection_index.write_index(frame, columns, dest)


def collection_block(
    manifest: DiscoverySourceManifest,
    spec: ResourceSpec,
    resource_id: str,
    selection,
    files: list[MatchedFile],
    frame,
    *,
    has_gps: bool,
) -> dict[str, Any]:
    """The collection's block, with what its index's rows *frame* say
    (``collection_index.summary``, :func:`collection_block_of`)."""
    return collection_block_of(
        manifest, spec, resource_id, selection, files, collection_index.summary(frame, spec.kind), has_gps=has_gps,
    )


def collection_block_of(
    manifest: DiscoverySourceManifest,
    spec: ResourceSpec,
    resource_id: str,
    selection,
    files: list[MatchedFile],
    summary: dict[str, Any],
    *,
    has_gps: bool,
) -> dict[str, Any]:
    """The collection's block, with *summary*, what its index's rows say
    (``collection_index.summary``)."""
    from utk_curio.backend.app.discovery.application.scan import field_summary

    block: dict[str, Any] = {
        "kind": spec.kind,
        "sourceId": manifest.dir_name,
        "sourceName": manifest.name,
        "provider": manifest.provider.type,
        "resourceId": resource_id,
        "resource": spec.id,
        "resourceName": spec.name,
        "path": spec.path,
        "fields": list(spec.template.names) if spec.template else [],
        "fieldValues": field_summary(spec, files),
        "counts": summary["counts"],
        "fileCount": len(files),
        "totalBytes": sum(f.size for f in files),
        "hasGps": has_gps,
        "probeErrors": summary["probeErrors"],
        "indexedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fingerprint": fingerprint(files),
    }
    if selection.split:
        block["split"] = dict(selection.split)
    if selection.narrowed:
        block["narrowedBy"] = selection.describe()
        if selection.files is not None:
            block["chosenFiles"] = len(selection.files)
    if spec.fps:
        block["fps"] = spec.fps
    for key in ("sequences", "totalSeconds", "crs", "bounds"):
        if key in summary:
            block[key] = summary[key]
    if spec.request is not None:
        # What marks the dataset as a photo of map tiles
        # (``datasets/domain/manifest.py``'s ``is_photo_of_tiles``), with what
        # a page says of them. Its tiles are asked for by the source's own
        # manifest, never by these.
        tile = spec.request.tile
        block["crs"] = ["EPSG:3857"]
        block["tiles"] = {"size": tile.size, "zoom": tile.zoom, "minZoom": tile.min_zoom, "maxZoom": tile.max_zoom}
    return block

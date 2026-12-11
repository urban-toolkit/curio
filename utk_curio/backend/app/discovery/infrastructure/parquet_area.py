"""The part of remote GeoParquet files that an area needs.

Overture's files, a Direct URL link and a bucket row are read the same way:

1. each file's footer, fetched and read by the read
   ``discovery.parquet_footer`` (:func:`read_footer`), and the row groups
   whose box statistics meet the area;
2. a refusal, before any row group is fetched, when the footers and those row
   groups take more bytes than one download reads;
3. those row groups, one range request each, and the rows of them whose
   bounding box meets the area, kept by the read ``discovery.parquet_rows``
   (:func:`write`): from the file's box columns, or from each geometry's own
   bounds when it has none;
4. one GeoParquet file of the rows kept, whose ``geo`` metadata is the file's
   own with the box of the rows kept.

The reads are made through ``backend/app/reads.py``: by the sandbox, in a
process of its own, when isolation is on, else in this process
(``sandbox/reads/remote_parquet.py``), from the bytes fetched, which this
process writes into a read inbox folder (``reads.inbox_folder``). Of those
bytes, the code here reads a file's last 8 alone, its footer's length and
Parquet's magic (``RemoteParquet.fetch_footer``).

The area is a box in longitude and latitude. A file in another coordinate
system is read with the box moved into it, and keeps its own.
"""

from __future__ import annotations

import json
import os
import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from utk_curio.backend.app.discovery.domain.errors import (
    DownloadTooLarge,
    ProviderError,
    UnsupportedFormatError,
)
from utk_curio.backend.app.discovery.infrastructure.remote_parquet import RemoteParquet
from utk_curio.common import json_text

Box = tuple[float, float, float, float]

#: The codes the read ``discovery.parquet_rows`` refuses with in words that
#: say what went wrong, which a failed area says as they are.
ROWS_REFUSALS = frozenset({"not-fetched", "columns-differ"})


@dataclass(frozen=True)
class Part:
    """What one file gives an area: the row groups to read, and the area in
    the file's own coordinates."""

    remote: RemoteParquet
    groups: tuple[int, ...]
    box: Box


@dataclass(frozen=True)
class Area:
    """What :func:`write` kept: its ``rows``, and the ``geo`` metadata of the
    file it wrote, None when it kept none."""

    rows: int
    geo: dict[str, Any] | None


def name_of(remote: RemoteParquet) -> str:
    """The file's name, the last segment of its address."""
    return unquote(posixpath.basename(urlsplit(remote.url).path)) or remote.url


def plan(remotes, area, *, bound: int, what: str, account) -> list[Part]:
    """The row groups of each of *remotes* that meet *area*, read from their
    footers, each read for *account* (:func:`read_footer`). Refused before
    any row group is read when the footers and those row groups take more
    than *bound* bytes; *what* names the data in the refusal. Files with no
    row group in the area are left out."""
    parts = []
    planned = 0
    placed: dict[str, Box] = {}
    for remote in remotes:
        if remote.footer is None:
            read_footer(remote, account=account)
        box = area_in(remote, area, placed=placed)
        groups = tuple(remote.row_groups_meeting(box))
        planned += sum(len(span) for span in remote.requests) + remote.planned_bytes(groups)
        parts.append(Part(remote=remote, groups=groups, box=box))
    if planned > bound:
        raise DownloadTooLarge(
            f"this area needs {_size(planned)} of {what}, more than one download reads "
            f"({_size(bound)}); draw a smaller area"
        )
    return [part for part in parts if part.groups]


def read_footer(remote: RemoteParquet, *, account) -> None:
    """What *remote*'s footer says, kept as its ``footer``: the bytes of it
    fetched (``RemoteParquet.fetch_footer``), written into a read inbox
    folder, read by the read ``discovery.parquet_footer`` made for *account*
    (``reads.read``). A read refused 503, one that cannot be made now, its
    inbox folder or the bytes written there among them, is raised as it is,
    since it says nothing of the file; one the Parquet reader asked bytes
    not fetched of raises ``ProviderError`` in the read's words, and any
    other failure ``ProviderError``, ``<file>: its footer could not be read
    (<the read's words>)``. The folder goes once the read is done; one that
    cannot be removed stays, and the log names it
    (``reads.removal_logged``)."""
    import shutil

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    remote.fetch_footer()
    folder = None
    try:
        with reads._made_here("Could not make a folder for this read"):
            folder = reads.inbox_folder()
        answer = reads.read(
            "discovery.parquet_footer", [_written(folder, 0, remote.tail)],
            {"size": remote.size, "start": remote.tail_start}, account=account,
        )
    except ReadRefused as exc:
        if exc.status == 503:
            raise
        if exc.code == "not-fetched":
            raise ProviderError(str(exc)) from exc
        raise ProviderError(f"{name_of(remote)}: its footer could not be read ({exc})") from exc
    except (ReadFailed, SandboxTransportError) as exc:
        raise ProviderError(f"{name_of(remote)}: its footer could not be read ({exc})") from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    remote.footer = answer


def area_in(remote: RemoteParquet, area, *, placed: dict | None = None) -> Box:
    """*area*, a box in longitude and latitude, in the file's coordinates.

    A GeoParquet column with no ``crs`` is in longitude and latitude; one
    whose ``crs`` is null says nothing, and cannot be placed. Any other is
    placed by the read ``discovery.area`` (``geo_open.area_box``, through
    ``backend/app/reads.py``): by the sandbox, in a process of its own, when
    isolation is on. *placed* keeps each box made, by the coordinate system
    it was made in, for the other files of one plan.
    """
    column = _geometry_column(remote)
    box = tuple(float(v) for v in area)
    if "crs" not in column:
        return box
    crs = column["crs"]
    if crs is None:
        raise UnsupportedFormatError(
            f"{name_of(remote)} does not say which coordinates its geometries use, "
            "so an area cannot be placed on it; download it without an Area"
        )
    from utk_curio.backend.app import reads
    from utk_curio.sandbox.reads import ReadRefused

    key = json.dumps([crs, box], sort_keys=True)
    if placed is not None and key in placed:
        return placed[key]
    try:
        # No account's on purpose: the read opens no file, only builds the
        # box in the coordinate system the remote file's footer names.
        answer = reads.read("discovery.area", [], {"crs": crs, "area": list(box)}, account=None)
    except ReadRefused as exc:
        if exc.code != "unreadable-crs":
            raise
        raise UnsupportedFormatError(
            f"{name_of(remote)} names a coordinate system Curio cannot read ({exc})"
        ) from exc
    moved = tuple(float(v) for v in answer["box"])
    if placed is not None:
        placed[key] = moved
    return moved


def write(
    parts: list[Part],
    path: Path,
    *,
    subtype: str | None = None,
    stage: Callable[[str], None] | None = None,
    account,
) -> Area:
    """The rows of *parts* whose box meets each part's area (and, when
    *subtype* is given, whose ``subtype`` column holds it), written to *path*
    as GeoParquet by the read ``discovery.parquet_rows`` made for *account*
    (``reads.read``), from each part's footer and row groups, fetched one
    range request each into a read inbox folder. Returns the rows kept and
    the ``geo`` metadata written; with none, *path* is not written.

    A file that has no box column and keeps its geometries otherwise than as
    WKB is refused before its row groups are fetched. A read refused 503,
    one that cannot be made now, its inbox folder or the bytes written there
    among them, is raised as it is, since it says nothing of the files; one
    refused with a code of :data:`ROWS_REFUSALS` raises ``ProviderError`` in
    the read's words, and any other failure ``ProviderError``, ``the rows in
    this area could not be read (<the read's words>)``. The folder goes once
    the read is done; one that cannot be removed stays, and the log names it
    (``reads.removal_logged``)."""
    import shutil

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused
    from utk_curio.sandbox.reads.remote_parquet import written_geo

    parts = [part for part in parts if part.groups]
    if not parts:
        return Area(rows=0, geo=None)
    total_groups = sum(len(part.groups) for part in parts)
    folder = None
    try:
        with reads._made_here("Could not make a folder for this read"):
            folder = reads.inbox_folder()
        files: list[Path] = []
        sent = []
        done = 0
        for part in parts:
            _check_boxes(part.remote)
            footer = len(files)
            files.append(_written(folder, footer, part.remote.tail))
            groups = []
            for g in part.groups:
                done += 1
                if stage is not None:
                    stage(f"Downloading part {done:,} of {total_groups:,}…")
                span = part.remote.row_group_span(g)
                groups.append([g, len(files), span.start])
                files.append(_written(folder, len(files), part.remote.fetch(span)))
            sent.append({
                "size": part.remote.size, "start": part.remote.tail_start, "footer": footer,
                "groups": groups, "box": list(part.box),
            })
        answer = reads.read(
            "discovery.parquet_rows", files, {"parts": sent, "subtype": subtype}, into=path, account=account,
        )
    except ReadRefused as exc:
        if exc.status == 503:
            raise
        if exc.code in ROWS_REFUSALS:
            raise ProviderError(str(exc)) from exc
        raise ProviderError(f"the rows in this area could not be read ({exc})") from exc
    except (ReadFailed, SandboxTransportError) as exc:
        raise ProviderError(f"the rows in this area could not be read ({exc})") from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    rows = int(answer["rows"])
    if not rows:
        return Area(rows=0, geo=None)
    return Area(rows=rows, geo=written_geo(parts[int(answer["part"])].remote.geo(), answer["extent"]))


def combined_geo(geos: list[dict[str, Any]], *, what: str) -> tuple[dict[str, Any], list[float]]:
    """The ``geo`` metadata for one table of the GeoParquet files :func:`write`
    wrote, whose metadata *geos* holds (``Area.geo``), and the box of all
    their rows.

    Files in different coordinate systems, or with different geometry
    columns, are refused. The combined table names no box columns: a file
    without them leaves them empty in its rows.
    """
    geo: dict[str, Any] | None = None
    extent = [float("inf"), float("inf"), float("-inf"), float("-inf")]
    for own in geos:
        own = json_text.loads(json.dumps(own))
        column = own["columns"][own["primary_column"]]
        if geo is None:
            geo = own
        else:
            first = geo["columns"][geo["primary_column"]]
            if own["primary_column"] != geo["primary_column"] or column.get("crs") != first.get("crs"):
                raise UnsupportedFormatError(
                    f"{what}: its files differ in their geometry column or coordinate system; "
                    "declare the resource with datasets: per-file"
                )
        box = column["bbox"]
        extent = [min(extent[0], box[0]), min(extent[1], box[1]), max(extent[2], box[2]), max(extent[3], box[3])]
    if geo is None:
        raise UnsupportedFormatError(f"{what}: no file to combine")
    geo["columns"][geo["primary_column"]].pop("covering", None)
    return geo, extent


def _geometry_column(remote: RemoteParquet) -> dict[str, Any]:
    """The ``geo`` metadata of the file's primary geometry column."""
    geo = remote.geo()
    column = (geo.get("columns") or {}).get(geo.get("primary_column") or "")
    if not isinstance(column, dict):
        raise UnsupportedFormatError(
            f"{name_of(remote)} is not a GeoParquet file: it has no geometry to place an area on; "
            "download it without an Area"
        )
    return column


def _check_boxes(remote: RemoteParquet) -> None:
    """Refuse a file whose rows' boxes cannot be read: one with no box
    column whose geometries are not WKB."""
    if remote.covering() is not None:
        return
    column = _geometry_column(remote)
    encoding = str(column.get("encoding") or "WKB")
    if encoding.upper() != "WKB":
        raise UnsupportedFormatError(
            f"{name_of(remote)} keeps its geometries as {encoding} and has no box column; "
            "Curio reads an area from a box column or from WKB geometries"
        )


def _written(folder: Path, index: int, data: bytes) -> Path:
    """*data*, bytes of a remote file, written in the read inbox folder
    *folder* as its file *index*, which a read's process may read
    (``0644``). The file is this process's own: one it cannot write, an
    ``OSError``, is refused as a read that cannot be made now is, 503
    (``reads._made_here``)."""
    from utk_curio.backend.app import reads

    path = folder / f"{index:06d}.bin"
    with reads._made_here("Could not write the bytes fetched for this read"):
        path.write_bytes(data)
        os.chmod(path, 0o644)
    return path


def _size(n: int) -> str:
    if n < 1024 * 1024:
        return f"{n / 1024:,.0f} KB"
    if n < 10 * 1024 * 1024:
        return f"{n / 2**20:,.1f} MB"
    return f"{n / 2**20:,.0f} MB"


__all__ = ["Area", "Part", "plan", "read_footer", "write", "combined_geo", "area_in", "name_of"]

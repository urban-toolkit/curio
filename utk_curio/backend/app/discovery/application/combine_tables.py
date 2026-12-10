"""Combine a table resource's files into one Parquet table.

A folder of daily readings split by sensor is one table the user means, so a
``table`` resource whose template matches many files becomes a single
dataset. Columns are matched by name across the files, and a column a file
lacks is null in its rows. Each capture of the template becomes a column (a
``sensor`` from ``{sensor}``, a ``day`` from ``{day:date}``), and
``source_file`` says which file each row came from.

Text files are read as UTF-8, transcoded on the way when they are not, the
same rule every import follows (#280). The files are read and combined by
the read ``discovery.combine`` (``sandbox/reads/combine.py``, through
``backend/app/reads.py``): by the sandbox, in a process of its own, when
isolation is on, from a copy of each file in the read inbox. DuckDB reads
csv, json and parquet, and the Parquet parts a JSON Lines file is read into
(``application/json_lines.py``); geojson files and shapefiles combine into
GeoParquet when their CRS agree.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from utk_curio.backend.app import reads
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    DiscoveryError,
    DownloadTooLarge,
)
from utk_curio.backend.app.discovery.domain.manifest import ResourceSpec
from utk_curio.sandbox.reads.combine import DUCKDB_READERS

MAX_COMBINED_FILES = 10_000
MAX_COMBINED_LOCAL_BYTES = 16 * 1024 * 1024 * 1024
MAX_COMBINED_REMOTE_BYTES = 2 * 1024 * 1024 * 1024

#: The codes a read of the combine refuses with in words that name the
#: resource, which a failed combine says as they are.
COMBINE_REFUSALS = frozenset({"crs-mismatch", "not-read", "column-clash", "not-combined"})


class CombineError(DiscoveryError):
    """The files cannot be combined into one table."""


class NoRows(CombineError):
    """No file gave a row."""


@dataclass(frozen=True)
class Combined:
    path: Path
    rows: int
    columns: tuple[str, ...]


def check_count(files) -> None:
    """Refuse more files than one table combines."""
    if len(files) > MAX_COMBINED_FILES:
        raise DownloadTooLarge(
            f"{len(files):,} files is more than one table combines ({MAX_COMBINED_FILES:,}); "
            "split the resource with datasets: per:<field>"
        )


def check_bounds(files, *, local: bool) -> None:
    """Refuse more files, or more bytes, than one table combines."""
    check_count(files)
    bound = MAX_COMBINED_LOCAL_BYTES if local else MAX_COMBINED_REMOTE_BYTES
    total = sum(f.size for f in files)
    if total > bound:
        raise DownloadTooLarge(
            f"these files total {total:,} bytes; one combined table is limited to {bound:,}"
        )


def check_format(spec: ResourceSpec) -> None:
    """Refuse a format whose files cannot be combined into one table."""
    if spec.format not in DUCKDB_READERS and spec.format not in ("geojson", "shp"):
        raise CapabilityUnsupported(
            f"{spec.name}: {spec.format} files hold layers of their own and are added one at a time; "
            "declare the resource with datasets: per-file"
        )


def combine(
    spec: ResourceSpec,
    files,
    *,
    stage: Callable[[Any, Path, int], Path],
    tmp: Path,
    dest: Path,
    items: Callable[[int, int | None], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    account,
    geo: tuple[dict[str, Any], list[float]] | None = None,
) -> Combined:
    """Write *files* of *spec* as one table at *dest*.

    ``stage(found, into_dir, index)`` returns a local path to read one file
    from: the file itself for a folder whose bytes are already UTF-8, or a
    staged copy. For a JSON Lines file it returns the Parquet parts its rows
    were written to, in line order, which may be none. The files are
    combined by a read made for *account* (``reads.read``), which its caller
    names: an add a Discovery job makes serves no request. Table files
    given *geo*, ``(metadata, box)``, the parts of remote GeoParquet files
    an area kept, are written as GeoParquet with that ``geo`` metadata, its
    geometry column's box made *box* (``parquet_area.combined_geo``).
    """
    check_format(spec)
    staged: list[tuple[Path, Any]] = []
    for index, found in enumerate(files, start=1):
        if cancelled is not None and cancelled():
            from utk_curio.backend.app.discovery.application.storage_acquire import Cancelled

            raise Cancelled()
        local = stage(found, tmp, index)
        staged.extend((path, found) for path in (local if isinstance(local, list) else [local]))
        if items is not None:
            items(index, len(files))
    if not staged:
        raise NoRows(f"{spec.name}: no line of {'its file' if len(files) == 1 else 'its files'} gave a row")
    return _combine(spec, staged, dest=dest, account=account, geo=geo)


def _combine(spec: ResourceSpec, staged, *, dest: Path, account, geo=None) -> Combined:
    """The files *staged* combined into one table at *dest*, by the read
    ``discovery.combine`` made for *account*, from a copy of each in the
    read inbox when isolation is on (``reads.in_the_inbox``), a shapefile
    with the files read beside it: table files by DuckDB
    (``combine.combine_tables``), a CSV as the resource's ``delimiter`` and
    ``header`` say, as GeoParquet with the metadata and box *geo* gives
    when it gives them, and geo files into GeoParquet
    (``combine.combine_geo``).
    Files the read cannot read or combine raise :class:`CombineError` in the
    read's words (:data:`COMBINE_REFUSALS`); a read refused 503, one that
    cannot be made now, its read inbox folder or copies among them, is
    raised as it is, since it says nothing of the files; any other failure
    of the read raises :class:`CombineError`, ``<source>: the files could
    not be combined (<the read's words>)``. The read inbox folder goes once
    the read is done; one that cannot be removed stays, and the log names it
    (``reads.removal_logged``)."""
    import shutil

    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused
    from utk_curio.sandbox.reads.combine import capture_text
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside

    captures = spec.template.captures
    options: dict[str, Any] = {
        "name": spec.name,
        "captures": [{"name": capture.name, "type": capture.type} for capture in captures],
        "files": [
            {"relpath": found.relpath, "values": {c.name: capture_text(found.values[c.name]) for c in captures}}
            for _path, found in staged
        ],
    }
    if spec.format in DUCKDB_READERS:
        options["format"] = spec.format
        if spec.format == "csv":
            options["csv"] = {"delimiter": spec.options.get("delimiter"), "header": spec.options.get("header", True)}
        if geo is not None:
            options["geo"], options["extent"] = geo
    folder = None
    try:
        folder, copies = reads.in_the_inbox(
            [[path, *(files_read_beside(path) if spec.format == "shp" else [])] for path, _found in staged]
        )
        answer = reads.read("discovery.combine", copies, options, into=dest, account=account)
    except ReadRefused as exc:
        if exc.status == 503:
            raise
        if exc.code in COMBINE_REFUSALS:
            raise CombineError(str(exc)) from exc
        raise CombineError(f"{spec.name}: the files could not be combined ({exc})") from exc
    except (ReadFailed, SandboxTransportError) as exc:
        raise CombineError(f"{spec.name}: the files could not be combined ({exc})") from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    return Combined(path=dest, rows=int(answer["rows"]), columns=tuple(answer["columns"]))

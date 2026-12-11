"""A GTFS feed as Data Catalog layers.

Each table of the feed becomes one Parquet file, named after the table, made
by the read ``discovery.gtfs`` (``sandbox/reads/gtfs.py``, through
``backend/app/reads.py``), a read per table: by the sandbox, in a process of
its own, when isolation is on, from a copy of the table in the read inbox.

- ``stops`` is points, from ``stop_lon`` and ``stop_lat``, in EPSG:4326. A stop
  GTFS lets go without coordinates (a generic node, a boarding area) keeps its
  row, with no geometry;
- ``shapes`` is lines, one per ``shape_id``, through its points in
  ``shape_pt_sequence`` order. A shape of one point is not a line and is left
  out;
- every other table is a table.

Every column is read as text, so an id keeps its leading zeros (``0042``), and
only the coordinate and sequence columns are cast to numbers. Text is stored
as UTF-8 (#280): a table that is not is transcoded here before its read
(:func:`_as_utf8`).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from utk_curio.backend.app import reads
from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

#: The tables the GTFS reference defines. Another ``.txt`` beside them is a
#: table too when it reads as CSV, and is left out when it does not.
GTFS_TABLES = frozenset({
    "agency", "stops", "routes", "trips", "stop_times", "calendar", "calendar_dates",
    "fare_attributes", "fare_rules", "timeframes", "fare_media", "fare_products",
    "fare_leg_rules", "fare_leg_join_rules", "fare_transfer_rules", "areas",
    "stop_areas", "networks", "route_networks", "shapes", "frequencies", "transfers",
    "pathways", "levels", "location_groups", "location_group_stops", "booking_rules",
    "translations", "feed_info", "attributions",
})


@dataclass(frozen=True)
class GtfsLayer:
    """One table of a feed, written as Parquet."""

    name: str
    path: Path
    rows: int
    #: Points or lines, rather than a plain table.
    geometry: bool


def convert(
    tables: dict[str, Path],
    work: Path,
    *,
    check: Callable[[], None] | None = None,
    account,
) -> list[GtfsLayer]:
    """Write each of *tables* (name to ``.txt``) as Parquet under *work*,
    each by a read made for *account* (:func:`_read_table`), which its
    caller names: an add a Discovery job makes serves no request. *check*
    is asked before each table's read.

    Stops first, then shapes, then the rest by name.
    """
    out = work / "layers"
    out.mkdir(parents=True, exist_ok=True)
    layers: list[GtfsLayer] = []
    for name in sorted(tables, key=lambda t: (t != "stops", t != "shapes", t)):
        if check is not None:
            check()
        source = _as_utf8(tables[name], name)
        if source.stat().st_size == 0:
            continue
        layer = _read_table(name, source, out, account=account)
        if layer is not None:
            layers.append(layer)
    if not any(layer.name == "stops" for layer in layers):
        raise UnsupportedFormatError("the GTFS feed's stops.txt holds no table")
    return layers


def _read_table(name: str, source: Path, out: Path, *, account) -> GtfsLayer | None:
    """The table *name* of a feed, the UTF-8 file *source*, written as
    ``<name>.parquet`` in *out* by the read ``discovery.gtfs``
    (``gtfs.table``) made for *account*, from a copy in the read inbox when
    isolation is on (``reads.in_the_inbox``); None for a table that makes
    no layer: a ``shapes.txt`` with no line of two points, and a table the
    GTFS reference does not define that does not read as CSV.

    A read refused 503, one that cannot be made now, its read inbox folder
    or copy among them, is raised as it is, since it says nothing of the
    table. A table is left out only when the read refuses it as one DuckDB
    cannot read as CSV (``not-csv``); the read's refusal of such a table of
    the reference's, of a table whose columns DuckDB does not describe for
    another error, out of memory among them (``not-read``), or of one whose
    rows do not convert, raises :class:`UnsupportedFormatError` in its
    words; any other failure of the read raises it as ``the GTFS feed's
    <name>.txt could not be converted (<the read's words>)``. The read inbox
    folder goes once the read is done; one that cannot be removed stays, and
    the log names it (``reads.removal_logged``)."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    dest = out / f"{name}.parquet"
    folder = None
    try:
        folder, copies = reads.in_the_inbox([[source]])
        answer = reads.read("discovery.gtfs", copies, {"name": name}, into=dest, account=account)
    except ReadRefused as exc:
        if exc.status == 503:
            raise
        if exc.code == "not-csv" and name not in GTFS_TABLES:
            return None
        if exc.code in ("not-csv", "not-read", "not-converted"):
            raise UnsupportedFormatError(str(exc)) from exc
        raise UnsupportedFormatError(f"the GTFS feed's {name}.txt could not be converted ({exc})") from exc
    except (ReadFailed, SandboxTransportError) as exc:
        raise UnsupportedFormatError(f"the GTFS feed's {name}.txt could not be converted ({exc})") from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    if not answer.get("layer"):
        return None
    return GtfsLayer(name=name, path=dest, rows=int(answer["rows"]), geometry=bool(answer["geometry"]))


def _as_utf8(path: Path, name: str) -> Path:
    """*path*, or a UTF-8 copy of it: text is stored as UTF-8 (#280)."""
    from utk_curio.backend.app.datasets.infrastructure.text_encoding import (
        TextDecodeError,
        _first_invalid_utf8,
        transcode_file_to_utf8,
    )

    if _first_invalid_utf8(path) is None:
        return path
    target = path.with_name(f"{path.stem}.utf8.txt")
    try:
        transcode_file_to_utf8(path, target, what=f"{name}.txt")
    except TextDecodeError as exc:
        raise UnsupportedFormatError(str(exc)) from exc
    return target

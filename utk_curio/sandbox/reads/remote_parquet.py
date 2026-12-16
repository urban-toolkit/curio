"""The footer and the row groups of a remote GeoParquet file, read from the
bytes of it the backend fetched: the reads ``discovery.parquet_footer`` and
``discovery.parquet_rows`` (``reads/kinds.py``), which the backend asks for as
it reads the part of the file an area needs
(``backend/app/discovery/infrastructure/parquet_area.py``).

The backend fetches each range of the file it reads, the end that holds the
footer and each row group it keeps, one request each, at the spans the
footer gives. A read holds those bytes in a file of the remote file's size
(:class:`SparseFile`), so pyarrow reads from the bytes fetched alone, and a
read outside them is refused rather than another request.
"""
from __future__ import annotations

import io
import json
import os
from typing import Any, Callable

#: The columns of a GeoParquet ``bbox`` covering, as the footer names them,
#: when the file's ``geo`` metadata names none.
BBOX_COLUMNS = ("bbox.xmin", "bbox.ymin", "bbox.xmax", "bbox.ymax")


class SparseFile(io.RawIOBase):
    """A file of *size* bytes of which only some ranges are held.

    What pyarrow reads from: a read inside a held range answers from it, and a
    read anywhere else is refused (``reads.ReadRefused``, 422,
    ``not-fetched``), so a reading pattern that would need bytes not fetched
    fails loudly instead of quietly asking the network again.
    """

    def __init__(self, size: int) -> None:
        super().__init__()
        self.size = size
        self.position = 0
        self.held: list[tuple[int, bytes]] = []

    def hold(self, start: int, data: bytes) -> None:
        self.held.append((start, data))

    def drop(self, start: int) -> None:
        self.held = [(s, d) for s, d in self.held if s != start]

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.position

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self.position = offset
        elif whence == io.SEEK_CUR:
            self.position += offset
        elif whence == io.SEEK_END:
            self.position = self.size + offset
        return self.position

    def readinto(self, buffer) -> int:
        from utk_curio.sandbox.reads import ReadRefused

        want = min(len(buffer), self.size - self.position)
        if want <= 0:
            return 0
        for start, data in self.held:
            if start <= self.position and self.position + want <= start + len(data):
                offset = self.position - start
                buffer[:want] = data[offset:offset + want]
                self.position += want
                return want
        raise ReadRefused(
            422, "not-fetched",
            f"the Parquet reader asked for bytes {self.position}-{self.position + want - 1}, "
            "which were not fetched",
        )


def held(path, size: int, start: int) -> SparseFile:
    """A :class:`SparseFile` of *size* bytes that holds, from byte *start*,
    the bytes of the file at *path*."""
    sparse = SparseFile(size)
    with open(path, "rb") as source:
        sparse.hold(start, source.read())
    return sparse


def footer(path, *, size: int, start: int) -> dict[str, Any]:
    """What the footer of a remote Parquet file of *size* bytes says, read
    from the bytes of its end that the file at *path* holds, the remote
    file's own from byte *start* on: its GeoParquet ``geo`` metadata
    (:func:`geo_of`), the columns of its rows' box (``covering``,
    :func:`covering`), and each row group's ``span``, ``[start, stop]``
    (:func:`row_group_span`), with its ``box`` from those columns'
    statistics, None where the file has no such columns or a statistic is
    missing."""
    import pyarrow.parquet as pq

    metadata = pq.ParquetFile(held(path, size, start)).metadata
    geo = geo_of(metadata)
    names = covering(metadata, geo)
    paths = [metadata.schema.column(c).path for c in range(metadata.num_columns)]
    return {
        "geo": geo,
        "covering": None if names is None else list(names),
        "groups": [
            {"span": list(row_group_span(metadata, g)), "box": _group_box(metadata.row_group(g), paths, names)}
            for g in range(metadata.num_row_groups)
        ],
    }


def geo_of(metadata) -> dict[str, Any]:
    """The file's GeoParquet ``geo`` metadata, or ``{}`` when it has none,
    one that is no JSON object or is nested too deep to read, one whose
    parts Curio reads have other shapes than GeoParquet gives them
    (:func:`geoparquet_shaped`), or one whose ``primary_column`` names a
    column the file does not hold (:func:`holds_its_primary_column`). A
    file whose metadata is ``{}`` has no geometry an area is placed on, and
    the backend refuses an area on it in words that name it
    (``parquet_area._geometry_column``)."""
    raw = (metadata.metadata or {}).get(b"geo")
    try:
        geo = json.loads(raw) if raw else {}
    except (ValueError, RecursionError):
        return {}
    if not isinstance(geo, dict) or not geoparquet_shaped(geo):
        return {}
    return geo if holds_its_primary_column(metadata, geo) else {}


def geoparquet_shaped(geo: dict[str, Any]) -> bool:
    """Whether the parts of the ``geo`` metadata *geo* that Curio reads have
    the shapes GeoParquet gives them: ``primary_column`` a string and
    ``columns`` an object, where given, and the primary column's entry
    there, ``geometry``'s when none is named, and that entry's ``covering``
    objects, where given."""
    primary = geo.get("primary_column", "")
    columns = geo.get("columns", {})
    if not isinstance(primary, str) or not isinstance(columns, dict):
        return False
    column = columns.get(primary or "geometry") or {}
    return isinstance(column, dict) and isinstance(column.get("covering") or {}, dict)


def holds_its_primary_column(metadata, geo: dict[str, Any]) -> bool:
    """Whether the file *metadata* describes holds, among its top-level
    columns, the column the ``geo`` metadata *geo* names its
    ``primary_column``, where it names one. The rows of an area on a file
    with no box columns are kept by that column's geometries
    (:func:`_row_boxes`)."""
    primary = geo.get("primary_column")
    return not primary or primary in metadata.schema.to_arrow_schema().names


def row_group_span(metadata, index: int) -> tuple[int, int]:
    """Where row group *index* lies, ``(start, stop)``: from its first
    column chunk's first page to the end of its last."""
    group = metadata.row_group(index)
    starts, stops = [], []
    for c in range(group.num_columns):
        column = group.column(c)
        first = column.data_page_offset
        if column.dictionary_page_offset is not None and 0 < column.dictionary_page_offset < first:
            first = column.dictionary_page_offset
        starts.append(first)
        stops.append(first + column.total_compressed_size)
    return min(starts), max(stops)


def covering(metadata, geo: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """The columns holding each row's box, as the footer names them
    (``bbox.xmin`` and so on), or None when the file has none.

    GeoParquet 1.1 names them in the primary geometry column's
    ``covering``; a file that names none may still have Overture's.
    """
    paths = [metadata.schema.column(c).path for c in range(metadata.num_columns)]
    column = (geo.get("columns") or {}).get(geo.get("primary_column") or "geometry") or {}
    named = ((column.get("covering") or {}).get("bbox")) or {}
    try:
        declared = tuple(".".join(named[key]) for key in ("xmin", "ymin", "xmax", "ymax"))
    except (KeyError, TypeError):
        declared = BBOX_COLUMNS
    return declared if all(name in paths for name in declared) else None


def _group_box(group, paths, names) -> list[float] | None:
    """The box row group *group*'s statistics of the box columns *names*
    give, or None when there are no such columns or a statistic is
    missing."""
    if names is None:
        return None
    stats = {name: group.column(paths.index(name)).statistics for name in names}
    if any(s is None or not s.has_min_max for s in stats.values()):
        return None
    xmin, ymin, xmax, ymax = names
    return [float(stats[xmin].min), float(stats[ymin].min), float(stats[xmax].max), float(stats[ymax].max)]


def area_rows(paths, options, dest) -> dict[str, Any]:
    """The rows of the remote GeoParquet files *options*' ``parts`` name
    that meet each part's area, written at *dest* as GeoParquet
    (:func:`with_geo`). A part gives its file's ``size``; the bytes of its
    footer, which the file at *paths*' index ``footer`` holds from the
    remote file's byte ``start`` on; each row group to read, ``[its index,
    the index in paths of the file that holds its bytes, the byte its span
    starts at]`` (``groups``); and its area, a ``box`` in the file's
    coordinates. A row is kept when its box meets the area, from the file's
    box columns or else from the bounds of its WKB geometry, and, when
    *options* names a ``subtype``, when its ``subtype`` column holds it.
    Answered with the rows kept (``rows``), the index of the part whose
    ``geo`` metadata the file written carries (``part``) and the box of the
    rows kept (``extent``); with none kept, *dest* is not written and
    ``part`` and ``extent`` are None. Files whose columns disagree are
    refused (422, ``columns-differ``). The files are the read's own
    (``reads.written_now``)."""
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    from utk_curio.sandbox.reads import ReadRefused, written_now

    subtype = options.get("subtype")
    # The rows are written here first: the box of the rows kept, which the
    # final file's metadata carries, is known only once they all are.
    staged = f"{dest}.part"
    writer = None
    schema = None
    geo: dict[str, Any] = {}
    first = None
    extent = [float("inf"), float("inf"), float("-inf"), float("-inf")]
    rows = 0
    try:
        for number, part in enumerate(options["parts"]):
            sparse = held(paths[int(part["footer"])], int(part["size"]), int(part["start"]))
            metadata = pq.ParquetFile(sparse).metadata
            own = geo_of(metadata)
            boxes = _row_boxes(metadata, own)
            west, south, east, north = (float(v) for v in part["box"])
            for index, at, start in part["groups"]:
                with open(paths[int(at)], "rb") as source:
                    sparse.hold(int(start), source.read())
                try:
                    table = pq.ParquetFile(sparse, metadata=metadata, pre_buffer=False).read_row_group(int(index))
                finally:
                    sparse.drop(int(start))
                xmin, ymin, xmax, ymax = boxes(table)
                kept = (xmin <= east) & (xmax >= west) & (ymin <= north) & (ymax >= south)
                if subtype is not None:
                    kept &= _mask(pc.equal(table.column("subtype"), subtype))
                if not kept.any():
                    continue
                table = table.filter(pa.array(kept))
                extent = [
                    min(extent[0], float(np.min(xmin[kept]))), min(extent[1], float(np.min(ymin[kept]))),
                    max(extent[2], float(np.max(xmax[kept]))), max(extent[3], float(np.max(ymax[kept]))),
                ]
                if writer is None:
                    geo, first = own, number
                    schema = table.schema.remove_metadata()
                    with written_now():
                        writer = pq.ParquetWriter(staged, schema)
                try:
                    table = table.replace_schema_metadata(None).cast(schema)
                except (ValueError, TypeError) as exc:
                    raise ReadRefused(
                        422, "columns-differ", "the files read for this area disagree on their columns",
                    ) from exc
                with written_now():
                    writer.write_table(table)
                rows += table.num_rows
        if writer is None:
            return {"rows": 0, "part": None, "extent": None}
        with written_now():
            writer.close()
        writer = None
        with_geo(staged, dest, geo, extent)
    finally:
        if writer is not None:
            writer.close()
        if os.path.exists(staged):
            os.unlink(staged)
    return {"rows": rows, "part": first, "extent": extent}


def _row_boxes(metadata, geo: dict[str, Any]) -> Callable[[Any], tuple]:
    """How to read each row's box from a row group of the file *metadata*
    describes: its box columns, or the bounds of its WKB geometries when it
    has none."""
    import numpy as np
    import pyarrow.compute as pc

    names = covering(metadata, geo)
    if names is not None:
        def from_columns(table):
            out = []
            for dotted in names:
                head, *fields = dotted.split(".")
                array = table.column(head).combine_chunks()
                for field in fields:
                    array = pc.struct_field(array, field)
                out.append(np.asarray(array.to_numpy(zero_copy_only=False), dtype="float64"))
            return tuple(out)

        return from_columns

    primary = geo["primary_column"]

    def from_geometries(table):
        import shapely

        geometries = shapely.from_wkb(table.column(primary).to_numpy(zero_copy_only=False))
        bounds = shapely.bounds(geometries)
        return bounds[:, 0], bounds[:, 1], bounds[:, 2], bounds[:, 3]

    return from_geometries


def _mask(values):
    """A keep answer as a numpy mask: null is not kept."""
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc

    if isinstance(values, (pa.Array, pa.ChunkedArray)):
        values = pc.fill_null(values, False).to_numpy(zero_copy_only=False)
    return np.asarray(values, dtype=bool)


def written_geo(geo: dict[str, Any], extent) -> dict[str, Any]:
    """The GeoParquet ``geo`` metadata :func:`with_geo` writes: a copy of
    *geo*, a file's own, with its geometry column's box made *extent*, the
    version and the geometry column GeoParquet's defaults give where *geo*
    names none. It reads no file: the backend makes it too, from what a
    file's footer read answered (``parquet_area.write``)."""
    geo = json.loads(json.dumps(geo)) if geo else {}
    primary = geo.get("primary_column") or "geometry"
    geo.setdefault("version", "1.1.0")
    geo["primary_column"] = primary
    column = geo.setdefault("columns", {}).setdefault(primary, {"encoding": "WKB", "geometry_types": []})
    column["bbox"] = [float(v) for v in extent]
    return geo


def with_geo(part, path, geo: dict[str, Any], extent) -> None:
    """*part*'s rows, copied a row group at a time to *path* with GeoParquet
    ``geo`` metadata (:func:`written_geo`): *geo*, the source file's, its
    geometry column's box made *extent*, the box of the rows kept. *path*
    is the read's own (``reads.written_now``)."""
    import pyarrow.parquet as pq

    from utk_curio.sandbox.reads import written_now

    geo = written_geo(geo, extent)
    source = pq.ParquetFile(part)
    schema = source.schema_arrow.with_metadata({b"geo": json.dumps(geo).encode("utf-8")})
    with written_now(), pq.ParquetWriter(path, schema) as writer:
        for g in range(source.num_row_groups):
            writer.write_table(source.read_row_group(g).replace_schema_metadata(schema.metadata))

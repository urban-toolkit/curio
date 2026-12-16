"""A Discovery collection's index as the Data Catalog keeps it, and the join
of the metadata tables its resource declares onto it: the read
``discovery.metadata`` (``reads/kinds.py``), which the backend asks for
(``backend/app/discovery/application/index_collection.py``).

The backend writes the index before the join as Parquet, each footprint as
WKB. The read reads each table (:func:`read_table`), joins them onto the
index (:func:`joined`), writes it (:func:`write_index`) and answers what the
collection's block says of its rows (:func:`summary`). The backend writes
and sums up an index with no table to join with the same two functions.
"""
from __future__ import annotations

import io

#: What a row holds for the collection's block alone, which the index does
#: not keep: the coordinate system of a raster as a person reads it.
BLOCK_ONLY_COLUMNS = ("crs_label",)

#: The most characters of the words a table that does not read is refused
#: in (:func:`read_table`).
MAX_REASON_CHARACTERS = 400

#: The most coordinate systems a collection's block names.
MAX_CRS_LABELS = 8

#: The most characters of each coordinate system a collection's block names,
#: as many as the index keeps of a raster's ``crs`` text: a label past them
#: is cut there. The block's summary is what the read answers beside the
#: index it writes, in one line of the answer's headers.
MAX_CRS_LABEL_CHARACTERS = 500


def read_table(path, relpath: str, name: str, max_bytes: int):
    """The metadata table at *path*, which the resource *name*'s source
    holds at *relpath*: Parquet, JSON, or CSV (UTF-8, else Windows-1252),
    by the extension of *relpath*, read whole up to *max_bytes*. One that
    holds more, as one that grew after its listing gave its size, is
    refused (422, ``too-large``) before any of it is parsed, in words that
    name it and the bound. One that does not read is refused (422,
    ``unreadable-table``) in words that name it and say why, at most
    :data:`MAX_REASON_CHARACTERS` characters."""
    import pandas as pd

    from utk_curio.sandbox.reads import ReadRefused

    with open(path, "rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ReadRefused(
            422, "too-large",
            f"{name}: the metadata table {relpath} holds more than {max_bytes:,} bytes; "
            f"one is joined only up to {max_bytes:,}",
        )
    ext = relpath.rsplit(".", 1)[-1].lower() if "." in relpath else ""
    try:
        if ext == "parquet":
            return pd.read_parquet(io.BytesIO(data))
        if ext == "json":
            return pd.read_json(io.BytesIO(data))
        try:
            return pd.read_csv(io.BytesIO(data), encoding="utf-8-sig")
        except UnicodeDecodeError:
            return pd.read_csv(io.BytesIO(data), encoding="cp1252")
    except Exception as exc:  # noqa: BLE001 - the reason is the answer
        raise ReadRefused(
            422, "unreadable-table",
            f"{name}: the metadata table {relpath} could not be read ({exc})"[:MAX_REASON_CHARACTERS],
        ) from exc


def joined(frame, tables, *, name: str, on: str, captures):
    """*frame*, a collection's index, with the rows of *tables* joined on:
    by *on*, a column of the tables (``file_name``, which is the index's
    ``name``, a frame number or a capture), and by each capture of the
    tables' template, *captures* by name, that the index holds too. A
    table's column whose name the index gives another column keeps its
    values as ``<name>_meta``. A table that says where each file was
    (``lat`` and ``lon``, or ``latitude`` and ``longitude``) gives a row with
    no position its position (``gps_lat``, ``gps_lon``). Tables with no *on*
    column are refused (422, ``no-join-column``) in words that name the
    resource *name*."""
    import pandas as pd

    from utk_curio.sandbox.reads import ReadRefused

    meta = pd.concat(tables, ignore_index=True)
    left_key = "name" if on == "file_name" else on
    if on not in meta.columns:
        raise ReadRefused(422, "no-join-column", f"{name}: the metadata table has no {on!r} column to join on")
    shared = [capture for capture in captures if capture in frame.columns and capture != left_key]
    meta = meta.rename(columns={on: left_key})
    clash = {c: f"{c}_meta" for c in meta.columns if c in frame.columns and c not in shared + [left_key]}
    meta = meta.rename(columns=clash)
    for column in shared + [left_key]:
        if column in meta.columns and column in frame.columns:
            try:
                meta[column] = meta[column].astype(frame[column].dtype)
            except (TypeError, ValueError):
                meta[column] = meta[column].astype(str)
                frame[column] = frame[column].astype(str)
    result = frame.merge(meta.drop_duplicates(subset=shared + [left_key]), how="left", on=shared + [left_key])
    # A telemetry table that says where each file was is where it was.
    for lat, lon in (("lat", "lon"), ("latitude", "longitude")):
        if lat in result.columns and lon in result.columns:
            result["gps_lat"] = result.get("gps_lat", pd.Series(index=result.index, dtype=float))
            result["gps_lon"] = result.get("gps_lon", pd.Series(index=result.index, dtype=float))
            result["gps_lat"] = result["gps_lat"].fillna(result[lat])
            result["gps_lon"] = result["gps_lon"].fillna(result[lon])
            break
    return result


def joined_index(paths, options, dest) -> dict:
    """The read ``discovery.metadata``: the index at the first of *paths*,
    which the backend wrote before the join (each footprint as WKB), with
    the metadata tables at the rest of *paths* joined on (:func:`joined`),
    written at *dest* (:func:`write_index`). *options* name the resource
    (``name``), each table's ``relpath`` and the ``values`` of its
    template's captures (``tables``, in the order of *paths*), the
    captures' types (``captures``), the column to join on (``on``), the
    index's columns in their order (``columns``), the resource's kind
    (``kind``) and the most bytes of a table it reads (``maxTableBytes``,
    :func:`read_table`; a read that names none is refused, 400
    ``bad-read``). Answers whether the index carries positions (``gps``) and
    what the collection's block says of its rows (``summary``,
    :func:`summary`). The index at *dest* is the read's own: an error of its
    write that carries its number refuses the read 503
    (``reads.written_now``)."""
    import pandas as pd
    import shapely

    from utk_curio.sandbox.reads import ReadRefused, written_now
    from utk_curio.sandbox.reads.combine import capture_value

    name = str(options.get("name") or "")
    entries = options.get("tables") or []
    if len(entries) != len(paths) - 1:
        raise ValueError(f"{len(paths) - 1} metadata tables, and {len(entries)} entries naming them")
    most = options.get("maxTableBytes")
    if not isinstance(most, int) or isinstance(most, bool) or most < 0:
        raise ReadRefused(400, "bad-read", "a join of metadata tables names the most bytes it reads of each")
    types = {capture["name"]: capture["type"] for capture in options.get("captures") or []}
    frame = pd.read_parquet(paths[0])
    if "geometry" in frame.columns:
        frame["geometry"] = list(shapely.from_wkb(frame["geometry"].to_numpy()))
    tables = []
    for path, entry in zip(paths[1:], entries):
        table = read_table(path, entry["relpath"], name, most)
        for capture, text in entry["values"].items():
            table[capture] = capture_value(text, types.get(capture, "str"))
        tables.append(table)
    frame = joined(frame, tables, name=name, on=str(options.get("on") or "file_name"), captures=list(types))
    columns = list(options.get("columns") or [])
    columns = columns[:-3] + [
        c for c in frame.columns if c not in columns and c != "geometry" and c not in BLOCK_ONLY_COLUMNS
    ] + columns[-3:]
    with written_now():
        gps = write_index(frame, columns, dest)
    return {"gps": gps, "summary": summary(frame, str(options.get("kind") or ""))}


def write_index(frame, columns, dest) -> bool:
    """Write the index at *dest*: *frame*'s *columns*, as GeoParquet in
    longitude and latitude when its rows have a footprint (``geometry``) or
    a position (``gps_lat`` and ``gps_lon``). Returns whether it carries
    positions. A row whose latitude or longitude is missing, None or NaN,
    a numpy NaN among them, has no position."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    if "geometry" in frame.columns:
        gdf = gpd.GeoDataFrame(frame[columns], geometry=frame["geometry"], crs=4326)
        gdf.to_parquet(dest)
        return bool(gdf.geometry.notna().any())
    if {"gps_lat", "gps_lon"} <= set(frame.columns) and frame["gps_lat"].notna().any():
        points = [
            Point(lon, lat) if pd.notna(lat) and pd.notna(lon) else None
            for lat, lon in zip(frame["gps_lat"], frame["gps_lon"])
        ]
        gdf = gpd.GeoDataFrame(frame[columns], geometry=points, crs=4326)
        gdf.to_parquet(dest)
        return True
    frame[columns].to_parquet(dest, index=False)
    return False


def summary(frame, kind: str) -> dict:
    """What a collection's block says of its index's rows, *frame*, of a
    resource of *kind*: how many files of each kind (``counts``), how many
    whose details could not be read (``probeErrors``), for frames how many
    sequences (``sequences``), for audio its seconds in all
    (``totalSeconds``), the coordinate systems of its rasters (``crs``, at
    most :data:`MAX_CRS_LABELS`, each cut at
    :data:`MAX_CRS_LABEL_CHARACTERS`, :func:`crs_labels`) and the box of its
    footprints or positions (``bounds``, :func:`bounds`), each of the last
    four when its rows give it."""
    counts: dict[str, int] = {}
    for value in frame["kind"]:
        counts[value] = counts.get(value, 0) + 1
    said: dict = {
        "counts": counts,
        "probeErrors": int(frame["probe_error"].notna().sum()) if "probe_error" in frame.columns else 0,
    }
    if kind == "frames" and "sequence" in frame.columns:
        said["sequences"] = int(frame["sequence"].nunique())
    if kind == "audio" and "duration_s" in frame.columns and frame["duration_s"].notna().any():
        said["totalSeconds"] = round(float(frame["duration_s"].fillna(0).sum()), 3)
    labels = list(dict.fromkeys(label[:MAX_CRS_LABEL_CHARACTERS] for label in crs_labels(frame)))
    if labels:
        said["crs"] = labels[:MAX_CRS_LABELS]
    box = bounds(frame)
    if box is not None:
        said["bounds"] = box
    return said


def crs_labels(frame) -> list[str]:
    """The coordinate systems of the frame's rasters as a person reads them,
    sorted: the label the read of each gave (``crs_label``), or for a row
    with none, the text its ``crs`` holds, as it is. No coordinate system is
    built here."""
    if "crs" not in frame.columns:
        return []
    given = frame["crs_label"] if "crs_label" in frame.columns else [None] * len(frame)
    labels = set()
    for crs, label in zip(frame["crs"], given):
        if isinstance(label, str) and label:
            labels.add(label)
        elif isinstance(crs, str) and crs:
            labels.add(crs)
    return sorted(labels)


def bounds(frame) -> list[float] | None:
    """West, south, east and north of every footprint or position, in EPSG:4326."""
    boxes: list[tuple[float, float, float, float]] = []
    if "geometry" in frame.columns:
        boxes = [g.bounds for g in frame["geometry"] if hasattr(g, "bounds") and not g.is_empty]
    elif {"gps_lat", "gps_lon"} <= set(frame.columns):
        points = frame[["gps_lon", "gps_lat"]].dropna()
        boxes = [(x, y, x, y) for x, y in points.itertuples(index=False)]
    if not boxes:
        return None
    return [
        round(min(b[0] for b in boxes), 6),
        round(min(b[1] for b in boxes), 6),
        round(max(b[2] for b in boxes), 6),
        round(max(b[3] for b in boxes), 6),
    ]

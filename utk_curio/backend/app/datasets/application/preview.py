"""Tabular and bundle preview for catalog datasets."""

from __future__ import annotations

import csv
import json
import logging
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from utk_curio.backend.app.datasets.infrastructure.text_encoding import open_text
from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES

logger = logging.getLogger(__name__)

#: The most JSON a page of a JSON dataset's preview holds, which the read
#: ``json.preview`` writes and :func:`_json_page` parses: as much as the
#: server parses of a read's own JSON (``protocol.MAX_MANIFEST_BYTES``).
MAX_PAGE_BYTES = MAX_MANIFEST_BYTES

#: Formats stored as the file itself that hold no table, and what each is.
_NO_ROWS = {"onnx": "An ONNX model", "netcdf": "A NetCDF file"}

#: A duration column's pandas dtype, ``timedelta64[us]``: its cells reach a
#: preview as counts of the unit in brackets.
_DURATION_DTYPE = re.compile(r"timedelta64\[(s|ms|us|ns)\]")


def _duration_field_type(dtype: Any) -> str | None:
    """The type a field of pandas *dtype* is named when it holds durations,
    ``duration[<unit>]``; None for any other dtype."""
    match = _DURATION_DTYPE.fullmatch(dtype) if isinstance(dtype, str) else None
    return f"duration[{match.group(1)}]" if match else None


@lru_cache(maxsize=2)
def _load_json_cached(path_str: str, mtime_ns: int, size: int) -> Any:
    """Parse a JSON file, memoized by (path, mtime, size).

    ``_preview_geojson`` only needs a single page, but JSON has no row index: the
    whole array must be parsed to slice it and to count total rows. Paging a large
    list part (e.g. a multi-hundred-MB matrix) would otherwise re-parse the entire
    file on every page request. Keying on mtime+size means an edited/regenerated
    file misses the cache and reloads, so stale data is impossible.

    Callers MUST treat the result as read-only (slice, never mutate) — the same
    object is shared across requests. ``maxsize=2`` bounds resident memory to at
    most two parsed files; a third distinct file evicts the least-recently-used.
    """
    with open(path_str, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _load_json_file(path: Path) -> Any:
    stat = path.stat()
    return _load_json_cached(str(path), stat.st_mtime_ns, stat.st_size)


def _json_page(
    path: Path, row_limit: int, offset: int, part_index: int | None, *, account, owners=(),
) -> dict[str, Any]:
    """The page of the JSON file at *path*, a dataset saved from a node's
    list or dict, compressed as the store keeps one (``.json.zlib``) or
    plain, that the preview shows, as ``tabular_preview.json_page`` gives
    it, made by the read ``json.preview`` (``backend/app/reads.py``) for
    *account* and *owners*, as ``reads.read`` takes them: by the sandbox,
    in a process of its own, when isolation is on. It reads up to
    ``file_meta.MAX_PARSED_COUNT_BYTES`` of the file's JSON, and refuses a
    file that holds more, and a page that holds more than
    :data:`MAX_PAGE_BYTES` of JSON (``reads.ReadRefused``, ``too-large``).
    The folder the page is written to is this process's own: one it cannot
    make, for any reason, is refused as a read that cannot be made now, 503
    ``runner-unavailable`` (``reads._made_here``), and so is the page when
    it cannot be opened now to be read back
    (``reads.made_file_opened_now``)."""
    import shutil
    import tempfile

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure import file_meta
    from utk_curio.sandbox.reads import ReadRefused, kinds

    with reads._made_here("Could not make a folder for this read"):
        folder = Path(tempfile.mkdtemp(prefix="curio-preview-"))
    try:
        target = folder / "preview.json"
        reads.read(
            "json.preview", [path], {
                "rowLimit": row_limit, "offset": offset, "partIndex": part_index,
                "maxJsonBytes": file_meta.MAX_PARSED_COUNT_BYTES, "maxPageBytes": MAX_PAGE_BYTES,
            },
            into=target, account=account, owners=owners,
        )
        with reads.made_file_opened_now():
            if target.stat().st_size > MAX_PAGE_BYTES:
                raise ReadRefused(400, "too-large", kinds.page_past_the_limit(MAX_PAGE_BYTES))
            with open(target, encoding="utf-8") as handle:
                return json.load(handle)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _json_safe(value: Any) -> Any:
    """Recursively replace JSON-invalid floats (NaN, +Inf, -Inf) with ``None``.

    Python's ``json``/Flask's ``jsonify`` emit ``NaN``/``Infinity`` literals by
    default, which are *not* valid JSON: the browser's strict ``Response.json()``
    rejects them with ``Unexpected token 'N' ... is not valid JSON`` and the whole
    preview response fails to parse. Preview rows can carry non-finite floats from
    a raw ``json.load`` source (``_preview_geojson``) and from
    list/dict artifacts that were serialized with ``allow_nan=True`` — so sanitize
    the entire payload at the service boundary before it leaves for the frontend.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _json_safe(sub) for key, sub in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(sub) for sub in value]
    return value


def _is_null_cell(value: Any) -> bool:
    """A missing value in a preview row: ``None``, NaN, or an empty CSV cell."""
    if value is None:
        return True
    if isinstance(value, float):
        return math.isnan(value)
    return isinstance(value, str) and value == ""


def _missing_as_none(value: Any) -> Any:
    """*value*, or None when it is a missing value: None, NaN, or pandas'
    own ``NA`` and ``NaT``."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    try:
        import pandas as pd

        if value is pd.NA or value is pd.NaT:
            return None
    except ImportError:  # no pandas, no pandas missing values
        return value
    return value


def _first_csv_rows(path: Path, limit: int) -> list[dict[str, Any]]:
    """The first *limit* rows of a CSV file, as pandas reads them, which reads
    an empty cell, ``NA`` and its other spellings of a missing value as one."""
    import pandas as pd

    with open_text(path, newline="") as handle:
        return pd.read_csv(handle, nrows=limit).to_dict("records")


def _geo_page(
    path: Path, row_limit: int, offset: int, collection: dict[str, Any] | None, *, account, owners=(),
) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
    """``(rows, total, parsed)`` of a page of the Parquet file at *path*,
    GeoParquet or not, as ``tabular_preview.preview_parquet_file`` gives
    them, *parsed* with its ``schema`` and the file's ``nullCounts``
    (``tabular_preview.parquet_null_counts``), made by the read
    ``geo.preview`` (``backend/app/reads.py``) for *account* and *owners*,
    as ``reads.read`` takes them: by the sandbox, in a process of its own,
    when isolation is on. The folder the page is written to is this
    process's own: one it cannot make, for any reason, is refused as a read
    that cannot be made now, 503 ``runner-unavailable``
    (``reads._made_here``), and so is the page when it cannot be opened now
    to be read back (``reads.made_file_opened_now``)."""
    import shutil
    import tempfile

    from utk_curio.backend.app import reads

    with reads._made_here("Could not make a folder for this read"):
        folder = Path(tempfile.mkdtemp(prefix="curio-preview-"))
    try:
        target = folder / "preview.json"
        reads.read(
            "geo.preview", [path], {"rowLimit": row_limit, "offset": offset, "collection": collection},
            into=target, account=account, owners=owners,
        )
        with reads.made_file_opened_now(), open(target, encoding="utf-8") as handle:
            page = json.load(handle)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return page["rows"], page["totalRows"], {"schema": page["schema"], "nullCounts": page.get("nullCounts")}


def _first_rows_page(path: Path, limit: int, *, account, owners=()) -> list[dict[str, Any]]:
    """The first *limit* rows of the Parquet file at *path*, as
    ``tabular_preview.first_parquet_rows`` gives them, written as JSON by
    the read ``parquet.first_rows`` (``backend/app/reads.py``) for *account*
    and *owners*, as ``reads.read`` takes them: by the sandbox, in a process
    of its own, when isolation is on. The folder they are written to is
    this process's own: one it cannot make, for any reason, is refused as a
    read that cannot be made now, 503 ``runner-unavailable``
    (``reads._made_here``), and so are the rows when their file cannot be
    opened now to be read back (``reads.made_file_opened_now``)."""
    import shutil
    import tempfile

    from utk_curio.backend.app import reads

    with reads._made_here("Could not make a folder for this read"):
        folder = Path(tempfile.mkdtemp(prefix="curio-preview-"))
    try:
        target = folder / "first_rows.json"
        reads.read("parquet.first_rows", [path], {"limit": limit}, into=target, account=account, owners=owners)
        with reads.made_file_opened_now(), open(target, encoding="utf-8") as handle:
            return json.load(handle)["rows"]
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class DatasetPreviewService:
    def preview(
        self,
        item: dict[str, Any],
        *,
        row_limit: int = 50,
        offset: int = 0,
        part_index: int | None = None,
        collection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """*collection*, for a collection, is where its files are for node
        code, found for ``item["id"]``, the id its rows are named by
        (``exec_collections.resolve_collections``): its index's rows show as
        ``curio_load_collection`` gives them.

        The Data Catalog's preview, which only a request asks for: its reads
        are made for the account signed in to that request
        (``reads.FOR_THE_REQUEST``). A read on a thread that serves no
        request names its account (:meth:`first_rows`)."""
        from utk_curio.backend.app import reads

        # Paginated payloads are small (<= row_limit rows per part), so sanitizing
        # the whole result is cheap and guarantees no non-finite float escapes to
        # the strict browser JSON parser, regardless of which format handler ran.
        return _json_safe(self._dispatch(
            item, row_limit=row_limit, offset=offset, part_index=part_index, collection=collection,
            account=reads.FOR_THE_REQUEST,
        ))

    def first_rows(
        self, path: str | Path, fmt: str | None = None, *, limit: int, account, owners=(),
    ) -> list[dict[str, Any]] | None:
        """The first *limit* rows of the dataset file at *path*, each a dict
        of its columns with a missing value as None: what the data itself
        holds there, as a loader that reads the file gets it. A Parquet file's
        are read by Arrow and a CSV file's by pandas, neither past those rows,
        but for one scan of the column of each index level a Parquet file
        keeps as JSON text (``tabular_preview.first_parquet_rows``); a
        GeoJSON or JSON file's as its preview shows them. A Parquet file's
        rows are made by the read ``parquet.first_rows``
        (:func:`_first_rows_page`), and a JSON file's page by ``json.preview``,
        each made for *account* and *owners*, as ``reads.read`` takes them,
        which a caller on a thread that serves no request names. A Parquet
        file's rows reach this process as JSON: a value JSON does not hold,
        such as a date, as its text (``kinds._value_as_json``). *fmt* is how
        the dataset is read (``parquet``, ``csv``, ``geojson`` or ``json``),
        else the file's suffix says. None for any other format, for a file
        that is not there, and for a CSV or GeoJSON file that cannot be read.
        A Parquet or JSON file whose read is refused raises the refusal
        (``reads.ReadRefused``), with its status and words, 503 for a read
        that cannot be made now: never rows the file holds none of."""
        from utk_curio.sandbox.reads import ReadRefused

        path = Path(path)
        fmt = str(fmt or path.suffix.lstrip(".")).lower()
        try:
            if fmt == "parquet":
                if not path.is_file():
                    return None
                rows = _first_rows_page(path, limit, account=account, owners=owners)
            elif fmt == "csv":
                rows = _first_csv_rows(path, limit)
            elif fmt in ("geojson", "json"):
                page = self._dispatch(
                    {"path": str(path), "format": fmt}, row_limit=limit, account=account, owners=owners,
                    raising=True,
                )
                if page.get("unsupported"):
                    return None
                rows = _json_safe(page).get("rows")
            else:
                return None
        except ReadRefused:
            raise
        except Exception:  # noqa: BLE001 - a file that cannot be read says nothing of its rows
            logger.warning("Could not read the first rows of %s", path, exc_info=True)
            return None
        return [
            {str(name): _missing_as_none(value) for name, value in row.items()}
            for row in (rows or [])[:limit] if isinstance(row, dict)
        ]

    def _dispatch(
        self,
        item: dict[str, Any],
        *,
        row_limit: int = 50,
        offset: int = 0,
        part_index: int | None = None,
        collection: dict[str, Any] | None = None,
        account,
        owners=(),
        raising=False,
    ) -> dict[str, Any]:
        """The preview of *item*, by its format, each read of it made for
        *account* and *owners*, as ``reads.read`` takes them. With
        *raising*, a JSON file's page that cannot be read raises why
        (:meth:`_preview_json`)."""
        path_value = item.get("path")
        if not path_value or str(path_value).startswith("curio://"):
            return {
                "schema": item.get("schema") or {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": item.get("featureCount") or item.get("rowCount") or 0,
                "truncated": False,
                "unsupported": True,
                "message": "Preview is available after the dataset is installed or computed locally.",
            }

        path = Path(path_value)
        if not path.exists() or not path.is_file():
            return {
                "schema": item.get("schema") or {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": item.get("featureCount") or item.get("rowCount") or 0,
                "truncated": False,
                "unsupported": True,
                "message": "Dataset file is not available on disk.",
            }

        fmt = item.get("format")
        if fmt == "bundle":
            # A ``part_index`` request paginates a single part (its own offset),
            # returning that part's table preview so each tab can page through all
            # of its rows. Without it, return every part's first page for the tabs.
            if part_index is not None:
                return self._preview_bundle_part(
                    path, part_index, row_limit, offset, item, account=account, owners=owners,
                )
            return self._preview_bundle(path, row_limit, offset, item, account=account, owners=owners)
        if fmt == "csv":
            return self._preview_csv(path, row_limit, offset, item)
        if fmt == "json":
            return self._preview_json(
                path, row_limit, offset, item, part_index=part_index, account=account, owners=owners,
                raising=raising,
            )
        if fmt == "geojson":
            return self._preview_geojson(path, row_limit, offset, item)
        if fmt == "parquet":
            return self._preview_parquet(path, row_limit, offset, item, account=account, owners=owners)
        if fmt == "collection":
            # A collection's data file is its Parquet index, whose rows show
            # as node code gets them.
            return self._preview_parquet(
                path, row_limit, offset, item, collection={"id": item.get("id"), "entry": collection or {}},
                account=account, owners=owners,
            )
        if fmt == "geotiff":
            return {
                "schema": item.get("schema") or {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": 0,
                "truncated": False,
                "unsupported": True,
                "message": "Raster preview is not available in the catalog yet. Use the map canvas.",
            }
        if fmt in _NO_ROWS:
            return {
                "schema": item.get("schema") or {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": 0,
                "truncated": False,
                "unsupported": True,
                "message": f"{_NO_ROWS[fmt]} has no rows to preview. A node reads it with curio_load_data.",
            }
        return {
            "schema": {"fields": []},
            "rows": [],
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": item.get("featureCount") or item.get("rowCount") or 0,
            "truncated": False,
            "unsupported": True,
            "message": f"Preview is not supported for {fmt} datasets yet.",
        }

    def _total_rows(self, item: dict[str, Any], computed: int | None) -> int:
        if computed is not None:
            return computed
        return int(item.get("featureCount") or item.get("rowCount") or 0)

    def _count_csv_rows(self, path: Path) -> int:
        with open_text(path, newline="") as handle:
            reader = csv.reader(handle)
            next(reader, None)
            return sum(1 for _ in reader)

    def _infer_fields(
        self,
        rows: list[dict[str, Any]],
        null_counts: dict[str, int] | None = None,
        dtypes: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Fields of a schema-less dataset, read from a sample of its rows.

        ``nullable`` is set only when it is known (#444): from the file's own
        null counts when the format records them (``null_counts``), else
        ``True`` when the sample holds a null. A column the sample shows no
        gap in has no ``nullable`` key, because a sample cannot prove that.

        *dtypes*, each column's pandas dtype when the rows were read as a
        frame, names a duration column ``duration[<unit>]``: its sample is a
        count of that unit, which alone reads as a number.
        """
        if not rows:
            return []
        names: list[str] = []
        for row in rows:
            for key in row.keys():
                if key not in names:
                    names.append(key)
        fields = []
        for name in names:
            sample = next((row.get(name) for row in rows if row.get(name) not in (None, "")), None)
            field_type = "string"
            duration = _duration_field_type((dtypes or {}).get(name))
            if duration is not None:
                field_type = duration
            elif isinstance(sample, bool):
                field_type = "boolean"
            elif isinstance(sample, int):
                field_type = "integer"
            elif isinstance(sample, float):
                field_type = "number"
            field: dict[str, Any] = {"name": name, "type": field_type, "sample": sample}
            if null_counts is not None and name in null_counts:
                field["nullable"] = null_counts[name] > 0
            elif any(_is_null_cell(row.get(name)) for row in rows):
                field["nullable"] = True
            fields.append(field)
        return fields

    def _preview_bundle(
        self, bundle_path: Path, row_limit: int, offset: int, item: dict[str, Any], *, account, owners=(),
    ) -> dict[str, Any]:
        """Every part's first page, each read for *account* and *owners*
        (:meth:`_preview_one_part`)."""
        try:
            spec = json.loads(bundle_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {
                "schema": item.get("schema") or {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": 0,
                "truncated": False,
                "bundle": True,
                "parts": [],
                "unsupported": True,
                "message": f"Could not read bundle manifest: {exc}",
            }

        # ``part['file']`` is stored relative to the dataset dir (e.g.
        # ``data/parts/00_x.parquet``), and ``bundle_path`` is
        # ``<id>@1/data/bundle.json`` — so resolve against the dataset dir
        # (two levels up), matching the loader snippet's dirname(dirname(path)).
        dataset_folder = bundle_path.parent.parent.resolve()
        parts_payload: list[dict[str, Any]] = []
        for part in spec.get("parts") or []:
            if not isinstance(part, dict):
                continue
            # First page only (offset 0) — the tab bar just needs each part's
            # label, format and totalRows; deeper pages are fetched per part.
            parts_payload.append(
                self._preview_one_part(part, dataset_folder, row_limit, 0, item, account=account, owners=owners)
            )

        part_count = len(parts_payload)
        schema = item.get("schema") or {
            "fields": [{"name": "parts", "type": "integer", "nullable": False, "sample": part_count}],
            "bundleParts": [
                {"label": p.get("label"), "format": p.get("format")}
                for p in parts_payload
            ],
        }
        return {
            "schema": schema,
            "rows": [],
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": part_count,
            "truncated": False,
            "bundle": True,
            "parts": parts_payload,
        }

    def _preview_one_part(
        self, part: dict[str, Any], dataset_folder: Path, row_limit: int, offset: int, item: dict[str, Any],
        *, account, owners=(),
    ) -> dict[str, Any]:
        """Preview a single bundle part at ``offset``, tagged with its label/format/kind.

        Shared by the bundle overview (offset 0 for every part) and per-part
        pagination (a single part at an arbitrary offset). *dataset_folder*
        is the dataset's folder, resolved. The part is read only when its file is a
        regular file inside that folder, not a link, the rule staging and
        ``curio_load_data`` find parts by (``catalog_helpers.bundle_part_file``);
        any other shows as not available. A read of it is made for *account*
        and *owners*, as ``reads.read`` takes them.
        """
        from utk_curio.sandbox.util.catalog_helpers import bundle_part_file

        label = str(part.get("label") or f"Part {part.get('index', 0)}")
        fmt = str(part.get("format") or "json")
        part_path = bundle_part_file(dataset_folder, part.get("file"))
        sub_item = {**item, "format": fmt}
        if part_path is not None:
            if fmt == "csv":
                part_preview = self._preview_csv(part_path, row_limit, offset, sub_item)
            elif fmt == "parquet":
                part_preview = self._preview_parquet(
                    part_path, row_limit, offset, sub_item, account=account, owners=owners,
                )
            elif fmt == "geojson":
                part_preview = self._preview_geojson(part_path, row_limit, offset, sub_item)
            elif fmt == "geotiff":
                part_preview = {
                    "schema": {"fields": []},
                    "rows": [],
                    "rowLimit": row_limit,
                    "offset": offset,
                    "totalRows": 0,
                    "truncated": False,
                    "unsupported": True,
                    "message": "Raster preview is not available in the catalog yet.",
                }
            else:
                part_preview = self._preview_json(
                    part_path, row_limit, offset, sub_item, account=account, owners=owners,
                )
        else:
            part_preview = {
                "schema": {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": 0,
                "truncated": False,
                "unsupported": True,
                "message": "Part file is not available on disk.",
            }
        return {
            "label": label,
            "format": fmt,
            "kind": part.get("kind"),
            **part_preview,
        }

    def _preview_bundle_part(
        self, bundle_path: Path, part_index: int, row_limit: int, offset: int, item: dict[str, Any],
        *, account, owners=(),
    ) -> dict[str, Any]:
        """Paginate one part of a bundle. Returns that part's table preview (the
        same shape as a single-file preview) so a bundle tab can page through all
        of its rows, with ``partIndex``/``bundle`` echoed so the client can route it.
        The part is read for *account* and *owners* (:meth:`_preview_one_part`)."""
        not_found = {
            "schema": {"fields": []},
            "rows": [],
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": 0,
            "truncated": False,
            "bundle": True,
            "partIndex": part_index,
            "unsupported": True,
            "message": "No such bundle part.",
        }
        try:
            spec = json.loads(bundle_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {**not_found, "message": f"Could not read bundle manifest: {exc}"}

        parts = spec.get("parts") or []
        if not isinstance(parts, list) or part_index < 0 or part_index >= len(parts):
            return not_found
        part = parts[part_index]
        if not isinstance(part, dict):
            return not_found

        dataset_folder = bundle_path.parent.parent.resolve()
        preview = self._preview_one_part(
            part, dataset_folder, row_limit, offset, item, account=account, owners=owners,
        )
        return {**preview, "bundle": True, "partIndex": part_index}

    def _preview_csv(self, path: Path, row_limit: int, offset: int, item: dict[str, Any]) -> dict[str, Any]:
        total_rows = self._count_csv_rows(path)
        rows: list[dict[str, Any]] = []
        with open_text(path, newline="") as handle:
            reader = csv.DictReader(handle)
            for index, row in enumerate(reader):
                if index < offset:
                    continue
                if len(rows) >= row_limit:
                    break
                rows.append(dict(row))
        end = offset + len(rows)
        return {
            "schema": {"fields": self._infer_fields(rows) if rows else (item.get("schema") or {}).get("fields", [])},
            "rows": rows,
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": self._total_rows(item, total_rows),
            "truncated": end < self._total_rows(item, total_rows),
        }

    def _preview_layer_table(
        self, layer: dict[str, Any], row_limit: int, offset: int
    ) -> dict[str, Any]:
        """Table preview for one pool layer's page at *offset*, its ``rows``
        and ``totalRows``, read exactly like the Data Pool reads the layer
        (``tabular_preview.json_page``, by the shared ``rows_from_parse_output``)."""
        page = layer.get("rows") or []
        total_rows = int(layer.get("totalRows") or 0)
        end = offset + len(page)
        return {
            "schema": {"fields": self._infer_fields(page) if page else []},
            "rows": page,
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": total_rows,
            "truncated": end < total_rows,
        }

    def _preview_pool_envelope(
        self,
        layers: list[dict[str, Any]],
        row_limit: int,
        offset: int,
        item: dict[str, Any],
        part_index: int | None,
    ) -> dict[str, Any]:
        """Preview an autk-grammar pool output the way the Data Pool renders it:
        a single layer becomes a flat table; multiple layers become a bundle with
        one tab per layer (so the existing bundle UI and per-part paging apply).
        *layers* are the read's (``tabular_preview.json_page``): each one's
        label and kind, and the page of each one shown."""
        # One layer → flat table, matching a single-tab Data Pool (part_index N/A).
        if len(layers) == 1:
            return self._preview_layer_table(layers[0], row_limit, offset)

        def part_meta(layer: dict[str, Any]) -> dict[str, Any]:
            return {
                "label": str(layer.get("label") or "Layer"),
                "format": "geojson" if layer.get("dataType") == "geodataframe" else "json",
                "kind": layer.get("dataType"),
            }

        # Paginate a single tab (its own offset) — mirrors _preview_bundle_part.
        if part_index is not None:
            if part_index < 0 or part_index >= len(layers):
                return {
                    "schema": {"fields": []},
                    "rows": [],
                    "rowLimit": row_limit,
                    "offset": offset,
                    "totalRows": 0,
                    "truncated": False,
                    "bundle": True,
                    "partIndex": part_index,
                    "unsupported": True,
                    "message": "No such bundle part.",
                }
            layer = layers[part_index]
            preview = {**part_meta(layer), **self._preview_layer_table(layer, row_limit, offset)}
            return {**preview, "bundle": True, "partIndex": part_index}

        # Overview: every tab's first page (offset 0) plus its own totalRows.
        parts_payload = [
            {**part_meta(layer), **self._preview_layer_table(layer, row_limit, 0)}
            for layer in layers
        ]
        return {
            "schema": item.get("schema") or {
                "fields": [
                    {"name": "parts", "type": "integer", "nullable": False, "sample": len(parts_payload)}
                ],
                "bundleParts": [
                    {"label": p["label"], "format": p["format"]} for p in parts_payload
                ],
            },
            "rows": [],
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": len(parts_payload),
            "truncated": False,
            "bundle": True,
            "parts": parts_payload,
        }

    def _preview_json(
        self,
        path: Path,
        row_limit: int,
        offset: int,
        item: dict[str, Any],
        part_index: int | None = None,
        *,
        account,
        owners=(),
        raising=False,
    ) -> dict[str, Any]:
        """A page of the JSON file at *path*, as the read ``json.preview``
        makes it for *account* and *owners* (:func:`_json_page`): computed
        dict/list outputs (``.json.zlib``) decompress transparently, up to
        the size ``file_meta.MAX_PARSED_COUNT_BYTES`` names. A page that
        cannot be read shows why, or with *raising* raises it."""
        from utk_curio.sandbox.reads import ReadRefused

        try:
            page = _json_page(path, row_limit, offset, part_index, account=account, owners=owners)
        except Exception as exc:  # noqa: BLE001
            if raising:
                raise
            return {
                "schema": item.get("schema") or {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": item.get("featureCount") or item.get("rowCount") or 0,
                "truncated": False,
                "unsupported": True,
                "message": (
                    str(exc) if isinstance(exc, ReadRefused) and exc.code == "too-large"
                    else f"Could not read JSON preview: {exc}"
                ),
            }

        # autk-grammar pool wrappers (single geodataframe, multi-layer `outputs`
        # envelope, or a raw layer array) preview as per-layer tables, parsed the
        # same way the Data Pool parses them.
        layers = page.get("layers")
        if layers:
            return self._preview_pool_envelope(layers, row_limit, offset, item, part_index)

        display_rows = page.get("rows") or []
        total_rows = int(page.get("totalRows") or 0)
        end = offset + len(display_rows)
        return {
            "schema": {"fields": self._infer_fields(display_rows) if display_rows else (item.get("schema") or {}).get("fields", [])},
            "rows": display_rows,
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": self._total_rows(item, total_rows),
            "truncated": end < self._total_rows(item, total_rows),
        }

    def _preview_parquet(
        self, path: Path, row_limit: int, offset: int, item: dict[str, Any], *,
        collection: dict[str, Any] | None = None, account, owners=(),
    ) -> dict[str, Any]:
        """*collection*, for a collection's index, is its ``id`` and its
        ``entry``, where its files are: the page shows its rows as node code
        gets them. The page of a Parquet file, GeoParquet or not, and the
        null counts its fields name, are read by the read ``geo.preview``
        (``backend/app/reads.py``), made for *account* and *owners*
        (:func:`_geo_page`)."""
        try:
            rows, total_rows, parsed = _geo_page(
                path, row_limit, offset, collection, account=account, owners=owners,
            )
        except Exception as exc:  # noqa: BLE001
            return {
                "schema": item.get("schema") or {"fields": []},
                "rows": [],
                "rowLimit": row_limit,
                "offset": offset,
                "totalRows": item.get("featureCount") or item.get("rowCount") or 0,
                "truncated": False,
                "unsupported": True,
                "message": f"Could not read parquet preview: {exc}",
            }

        end = offset + len(rows)
        schema_fields = (item.get("schema") or {}).get("fields", [])
        # Each column's pandas dtype, as a node's envelope names it in its
        # ``schema``: the catalog's table reads a duration column in words.
        dtypes = parsed.get("schema") or {}
        return {
            "schema": {
                "fields": schema_fields
                if schema_fields
                else self._infer_fields(rows, parsed.get("nullCounts"), dtypes),
            },
            "dtypes": dtypes,
            "rows": rows,
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": self._total_rows(item, total_rows),
            "truncated": end < self._total_rows(item, total_rows),
        }

    def _preview_geojson(self, path: Path, row_limit: int, offset: int, item: dict[str, Any]) -> dict[str, Any]:
        data = _load_json_file(path)  # cached: page navigation never re-parses the file
        features = data.get("features", []) if isinstance(data, dict) else []
        total_rows = len(features)
        rows = []
        geometry_type = None
        for feature in features[offset : offset + row_limit]:
            props = feature.get("properties") or {}
            geom = feature.get("geometry") or {}
            geometry_type = geometry_type or geom.get("type")
            rows.append({**props, "geometry": geom.get("type")})
        end = offset + len(rows)
        schema_fields = self._infer_fields(rows) if rows else (item.get("schema") or {}).get("fields", [])
        return {
            "schema": {
                "fields": schema_fields,
                "geometryType": geometry_type or (item.get("schema") or {}).get("geometryType"),
                # ``crs`` is optional and may be present-but-null in RFC-7946
                # GeoJSON; ``or {}`` at each hop avoids ``None.get`` (500).
                "crs": ((data.get("crs") or {}).get("properties") or {}).get("name")
                if isinstance(data, dict)
                else None,
            },
            "rows": rows,
            "rowLimit": row_limit,
            "offset": offset,
            "totalRows": self._total_rows(item, total_rows),
            "truncated": end < self._total_rows(item, total_rows),
        }

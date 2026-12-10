"""Sidecar metadata and row/feature counting for dataset files."""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path
from typing import Any

from utk_curio.common import json_zlib
from utk_curio.common.json_bytes import json_items

logger = logging.getLogger(__name__)

#: GeoJSON is counted by parsing the whole document, and JSON by reading its
#: bytes whole (:func:`json_items`), so a file above this size is left
#: uncounted rather than loaded into memory. CSV streams and has no such
#: bound. A dict or list output's ``.json.zlib`` is read as at most this much
#: JSON (:func:`json_zlib_bytes`). The size is the one every read of such a
#: file in a server reads with (``json_zlib.MAX_JSON_BYTES``).
MAX_PARSED_COUNT_BYTES = json_zlib.MAX_JSON_BYTES

#: A ``.json.zlib`` file holds more JSON than :data:`MAX_PARSED_COUNT_BYTES`
#: (``common/json_zlib.py``). ``limit`` names that size in words.
JsonTooLarge = json_zlib.JsonTooLarge


def json_zlib_bytes(path: Path) -> bytes:
    """The JSON the ``.json.zlib`` file at *path* holds, as a dict or list
    output is kept: decompressed a part at a time, up to
    :data:`MAX_PARSED_COUNT_BYTES` of it, read when it is called
    (``json_zlib.decompressed``). A file that holds more raises
    :class:`JsonTooLarge` once that much is decompressed, and one whose
    compressed data is cut short or is not zlib's raises ``zlib.error``. A
    dataset's row count, and a dict or list output's publish, install and
    Export, read such a file through this; its preview, and the zip of an
    output's parts and of a layer group's JSON layers, read them with the
    same limit (``preview._json_page``, ``bundle_export``)."""
    return json_zlib.decompressed(path, MAX_PARSED_COUNT_BYTES)


def _json_rows(path: Path) -> int | None:
    """How many rows the JSON file at *path* holds (:func:`json_items`). A
    dict or list output is kept compressed, as ``<id>.json.zlib``: up to
    :data:`MAX_PARSED_COUNT_BYTES` of it is read decompressed
    (:func:`json_zlib_bytes`); any other file is read as it is, up to that
    much too. A larger one is not counted."""
    if path.name.endswith(".json.zlib"):
        return json_items(json_zlib_bytes(path))
    with path.open("rb") as fh:
        text = fh.read(MAX_PARSED_COUNT_BYTES + 1)
    return None if len(text) > MAX_PARSED_COUNT_BYTES else json_items(text)


def count_file(path: Path, fmt: str) -> tuple[int | None, int | None]:
    """Return (row_count, feature_count) for a local dataset file.

    Both values may be None if the format is unsupported or the file cannot
    be read.  For CSV the header row is excluded from the count.  For GeoJSON
    only the feature array length is returned as feature_count.
    """
    try:
        if fmt in ("json", "geojson") and path.stat().st_size > MAX_PARSED_COUNT_BYTES:
            return None, None
        if fmt == "csv":
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.reader(fh)
                next(reader, None)
                count = sum(1 for _ in reader)
            return count, None
        if fmt == "json":
            rows = _json_rows(path)
            if rows is None:
                logger.warning("Could not count rows for %s (format=json): it holds no JSON it can count", path)
            return rows, None
        if fmt == "geojson":
            with path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            features = data.get("features", []) if isinstance(data, dict) else []
            return None, len(features)
    except UnicodeDecodeError as exc:
        # Imports are transcoded to UTF-8 on the way in (#280), so this is now
        # a file that arrived some other way. Warn rather than debug: a dataset
        # with no row count and no stated reason is what sent #280's reporter
        # looking at the wrong thing.
        logger.warning(
            "Could not count rows/features for %s (format=%s): it is not UTF-8 "
            "(%s). Re-import it so it is normalised on the way in.",
            path,
            fmt,
            exc,
        )
        return None, None
    except Exception:
        logger.warning(
            "Could not count rows/features for %s (format=%s); returning None",
            path,
            fmt,
            exc_info=True,
        )
        return None, None
    return None, None


# Suffix for the row/feature counts sidecar written next to a dataset file.
# The catalog directory-scan skip-guard (``datasets.constants.SIDECAR_SUFFIXES``)
# derives from this, so changing it here keeps the scan in lockstep and can't
# silently reopen the unbounded ``.meta.json.meta.json…`` regrowth #145 fixed.
META_SIDECAR_SUFFIX = ".meta.json"


def meta_path(data_path: Path) -> Path:
    """Return the sidecar metadata path for a dataset file."""
    return data_path.parent / (data_path.name + META_SIDECAR_SUFFIX)


def read_file_meta(data_path: Path) -> tuple[int | None, int | None]:
    """Read (row_count, feature_count) from the sidecar, or (None, None) if absent."""
    meta = meta_path(data_path)
    try:
        raw = json.loads(meta.read_text(encoding="utf-8"))
        return raw.get("rowCount"), raw.get("featureCount")
    except Exception:
        return None, None


def write_file_meta(data_path: Path, row_count: int | None, feature_count: int | None) -> None:
    """Persist counts to the sidecar file next to the dataset."""
    meta = meta_path(data_path)
    try:
        payload: dict[str, Any] = {}
        if row_count is not None:
            payload["rowCount"] = row_count
        if feature_count is not None:
            payload["featureCount"] = feature_count
        meta.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception:
        # Sidecar writes are best-effort; never fail the caller on cache I/O errors.
        logger.debug(
            "Could not write sidecar metadata for %s",
            data_path,
            exc_info=True,
        )


def patch_manifest_file(
    manifest_path: Path,
    row_count: int | None,
    feature_count: int | None,
) -> None:
    """Write rowCount/featureCount into an existing manifest.json on disk, a
    dataset folder's, read as a dataset's manifest is
    (``manifest._read_manifest_json``) and written as
    ``manifest.manifest_json`` writes one: a manifest past
    ``manifest.MAX_DATASET_MANIFEST_BYTES``, or that the counts would take
    past it, is left as it was, unparsed when it is past it already."""
    from utk_curio.backend.app.datasets.domain.manifest import _read_manifest_json, manifest_json

    try:
        raw: dict[str, Any] = _read_manifest_json(manifest_path.parent)
        changed = False
        if row_count is not None and raw.get("rowCount") is None:
            raw["rowCount"] = row_count
            changed = True
        if feature_count is not None and raw.get("featureCount") is None:
            raw["featureCount"] = feature_count
            changed = True
        if changed:
            manifest_path.write_text(manifest_json(raw), encoding="utf-8")
    except Exception:
        logger.debug(
            "Skipping optional manifest patch for %s",
            manifest_path,
            exc_info=True,
        )

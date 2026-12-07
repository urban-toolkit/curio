"""Sidecar metadata and row/feature counting for dataset files."""

from __future__ import annotations

import csv
import json
import logging
import zlib
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: JSON and GeoJSON are counted by parsing the whole document, so a file above
#: this size is left uncounted rather than loaded into memory. CSV streams and
#: has no such bound.
MAX_PARSED_COUNT_BYTES = 256 * 1024 * 1024


def _json_value(path: Path) -> Any:
    """The JSON value the file at *path* holds. A dict or list output is kept
    compressed, as ``<id>.json.zlib``: up to :data:`MAX_PARSED_COUNT_BYTES`
    of it is read decompressed, and a larger one is not counted."""
    if not path.name.endswith(".json.zlib"):
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    inflate = zlib.decompressobj()
    with path.open("rb") as fh:
        text = inflate.decompress(fh.read(), MAX_PARSED_COUNT_BYTES)
    if inflate.unconsumed_tail:
        raise ValueError(f"{path.name} holds more than {MAX_PARSED_COUNT_BYTES} bytes of JSON")
    return json.loads(text.decode("utf-8"))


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
            data = _json_value(path)
            if isinstance(data, list):
                return len(data), None
            return 1, None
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
    """Write rowCount/featureCount into an existing manifest.json on disk."""
    try:
        raw: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
        changed = False
        if row_count is not None and raw.get("rowCount") is None:
            raw["rowCount"] = row_count
            changed = True
        if feature_count is not None and raw.get("featureCount") is None:
            raw["featureCount"] = feature_count
            changed = True
        if changed:
            manifest_path.write_text(
                json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8"
            )
    except Exception:
        logger.debug(
            "Skipping optional manifest patch for %s",
            manifest_path,
            exc_info=True,
        )

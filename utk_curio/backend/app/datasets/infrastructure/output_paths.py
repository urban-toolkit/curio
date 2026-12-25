"""Resolve node output names, which are artifact ids, to the files that hold
them: an account's own, in the folder of its result, or the store's."""

from __future__ import annotations

import os
from pathlib import Path

from utk_curio.backend.app.common.safe_paths import is_within

# Kinds whose ``artifacts.value_str`` genuinely holds a path (shared with
# ``install/bundle.py``'s reader so the two can never disagree).
PATH_BEARING_KINDS = frozenset({"dataframe", "geodataframe", "dict", "list", "raster"})


def _shared_data_dir() -> Path:
    from utk_curio.backend.app.projects.storage import _shared_data_dir as _sd

    return _sd()


def _launch_dir() -> Path:
    return Path(os.environ.get("CURIO_LAUNCH_CWD", os.getcwd())).resolve()


def _resolve_duckdb_artifact_path(art_id: str, session_id: str | None) -> Path | None:
    """Map a bare artifact id to a readable file (parquet path or raster
    source), as the row *session_id* names says (``sandbox_artifacts.artifact_row``)."""
    # Through the sandbox, not by opening the DuckDB file: it has a single
    # writer, and this read used to lose to a node execution and report the
    # artifact as missing.
    from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts

    row = sandbox_artifacts.artifact_row(art_id, session_id)
    if not row:
        return None

    kind, value_str = row[0], row[3]
    shared = _shared_data_dir()
    candidates: list[Path] = []
    # Only the kinds that STORE a path in ``value_str`` may contribute one. A
    # ``str`` artifact holds the user's own return value there, so a node doing
    # ``return "cities.csv"`` used to resolve to a real shared-data file and get
    # it hard-linked in as that node's computed dataset (#180). Skipping it here
    # lets the installer fall through to the DuckDB-row branch, which stores
    # ``{"value": "cities.csv"}`` - the value the node actually returned.
    if value_str and kind in PATH_BEARING_KINDS:
        candidates.extend([
            Path(value_str),
            shared / value_str,
            _launch_dir() / value_str,
        ])
    if kind in ("dataframe", "geodataframe"):
        candidates.append(shared / "artifacts" / f"{art_id}.parquet")
    elif kind in ("dict", "list"):
        # Mirror ``bundle._resolve_artifact_source``: a JSON-native artifact lives
        # at ``artifacts/<id>.json[.zlib]`` even when value_str is absent.
        candidates.append(shared / "artifacts" / f"{art_id}.json.zlib")
        candidates.append(shared / "artifacts" / f"{art_id}.json")

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved

    return None


def resolve_shared_output_path(
    filename: str,
    session_id: str | None,
    *,
    data_type: str | None = None,
) -> Path | None:
    """Return a readable file for a node output ref filename, or None.

    A node-output ref filename is a single flat segment. Reject any path
    separator / traversal so an untrusted ``liveOutputs`` entry (e.g.
    ``../../../../etc/passwd``) can't be resolved to a file outside the shared
    output dir and streamed back to the client. Containment is also asserted on
    the resolved path as a second line of defence.

    Only an artifact id names an output: the file in the result *session_id*
    names (``runs/kept.session_of``), the store's file, or the file its row
    names. Nothing at the top of the shared data directory is one. A run
    writes no file there, and a saved output is the output's file linked into
    the Data Catalog.
    """
    if not filename or not str(filename).strip():
        return None

    name = str(filename).strip()
    if "/" in name or "\\" in name or "\x00" in name or name in (".", ".."):
        return None

    # The store's database shares this directory, and its rows name every
    # session that ran a node: no output is ever called that.
    from utk_curio.common.kept_sessions import account_of, results_folder
    from utk_curio.sandbox.util.db import is_store_file

    if is_store_file(name) or "." in name:
        return None

    folders = [_shared_data_dir(), _launch_dir()]
    if account_of(session_id) is not None:
        folders.append(results_folder(session_id))  # outside both under ``--state-dir``
    else:
        artifact_parquet = folders[0] / "artifacts" / f"{name}.parquet"
        if artifact_parquet.is_file() and is_within(artifact_parquet, folders[0]):
            return artifact_parquet

    duckdb_path = _resolve_duckdb_artifact_path(name, session_id)
    if duckdb_path is not None and any(is_within(duckdb_path, folder) for folder in folders):
        return duckdb_path

    return None

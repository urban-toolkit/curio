"""The folders and files of Curio's own, found where Curio keeps them,
whatever their names: ``/file/`` never serves them (``api/routes.py``), and a
dataset's path into the workspace's ``data/`` folder never reads them
(``datasets/application/paths.py``)."""

from __future__ import annotations

import os
from pathlib import Path

from utk_curio.backend.app.common.safe_paths import within_any


def _database_files() -> list[Path]:
    """The SQLite database file and its journal files, when SQLite is used."""
    from utk_curio.backend.extensions import db

    try:
        url = db.engine.url
    except Exception:
        # No app, or no engine yet: no database file to name.
        return []
    if not str(url.drivername).startswith("sqlite") or not url.database:
        return []
    base = Path(url.database)
    return [base.with_name(base.name + suffix) for suffix in ("", "-wal", "-shm", "-journal")]


def _never_served() -> list[Path]:
    """Curio's own folders and files, as Curio names them: the instance
    folder, the state folder (``.curio``, or ``CURIO_STATE_DIR``), the Data
    Catalog, the shared data folder, read from the launch folder as the
    servers read it, with the two folders beside it that node code writes and
    reads its libraries from, the monitor's folder (``--monitor-dir``), the
    file of this Curio's LLM endpoints (``--llm-endpoint-file``), that of the
    servers it asks for runs (``--run-servers-file``), the folders of the
    Discovery Catalog, the packages, the models' weights
    (``--model-weights-dir``) and the bucket mounts (``--bucket-mounts-dir``),
    and the SQLite database's files."""
    from flask import current_app, has_app_context

    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root
    from utk_curio.backend.app.discovery.infrastructure import bucket_mounts
    from utk_curio.backend.app.discovery.infrastructure.storage import discovery_root
    from utk_curio.backend.app.monitor import history
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.backend.app.packages.repositories import catalog_dir
    from utk_curio.common.llm_endpoint import ENDPOINT_FILE_VARIABLE
    from utk_curio.common.run_servers import SERVERS_FILE_VARIABLE
    from utk_curio.sandbox.isolation import exec_folders

    shared = backend_runtime.shared_data_dir()
    places = [
        curio_root(), catalog_root(),
        shared, Path(exec_folders.scratch_base(shared)), backend_runtime.node_overlays_dir(),
        history._folder(), discovery_root(), catalog_dir.catalog_root(),
        *_database_files(),
    ]
    if has_app_context():
        places.append(Path(current_app.instance_path))
    mounts = bucket_mounts.configured()
    for named in (catalog_dir.model_weights_dir(), mounts[0] if mounts else None):
        if named is not None:
            places.append(named)
    for variable in ("CURIO_STATE_DIR", ENDPOINT_FILE_VARIABLE, SERVERS_FILE_VARIABLE):
        value = os.environ.get(variable)
        if value:
            places.append(Path(value))
    return places


def holds(real: Path) -> bool:
    """Whether the real path *real*, every link on it followed already, is
    one of Curio's own folders or files, or inside one, each found at its own
    real path (:func:`_never_served`). *real* is not resolved again, so the
    path checked is the path its caller reads."""
    return within_any(real, _never_served())

"""The folders of data files Curio lists and reads beside its catalogs."""

from __future__ import annotations

import os
from pathlib import Path


def data_root_dirs() -> list[Path]:
    """The folders of browsable data files: Curio's sample data
    (``utk_curio/data``) and Workspace data (``data/`` in the folder the
    servers were started from).

    The one list the backend's catalog listing (``LocalDatasetRepository``),
    its path check (``datasets/application/paths.py``) and the sandbox's
    reads (``reads.read_folders``) share, so that they agree on which
    folders hold data files a read may take.
    """
    launch_dir = Path(os.environ.get("CURIO_LAUNCH_CWD", os.getcwd()))
    # data_roots.py -> common/ -> utk_curio/data/
    package_data = Path(__file__).resolve().parents[1] / "data"
    return [package_data, launch_dir / "data"]

"""Where the backend finds the sandbox's shared data folder: through
``backend_runtime.shared_data_dir`` alone, which reads ``CURIO_SHARED_DATA``
from the launch folder (``CURIO_LAUNCH_CWD``), as the sandbox does, so a
relative one names the same folder whatever the backend's working folder."""

from __future__ import annotations

import ast
import os
from pathlib import Path

#: The backend's code, its tests left out.
BACKEND = Path(__file__).resolve().parents[1]

#: The modules that may name the variable: the one reader, and the file
#: server's list of the folders it never serves, which names it apart.
READERS = {"app/packages/infrastructure/backend_runtime.py", "app/api/routes.py"}


def test_only_the_runtime_reads_the_shared_data_folders_variable():
    """No module of the backend but :data:`READERS` names
    ``CURIO_SHARED_DATA``: every other reads the shared data folder through
    ``backend_runtime.shared_data_dir``."""
    found = []
    for path in sorted(BACKEND.rglob("*.py")):
        relative = path.relative_to(BACKEND).as_posix()
        if relative.startswith("tests/") or relative in READERS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found += [
            f"{relative}:{node.lineno}" for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and node.value == "CURIO_SHARED_DATA"
        ]

    assert found == [], f"modules that read CURIO_SHARED_DATA themselves: {found}"


def test_a_relative_shared_data_folder_puts_the_media_folders_beside_it_in_the_launch_folder(tmp_path, monkeypatch):
    """With node code isolated, an account's media folder is in
    ``exec-scratch`` beside the shared data folder: a relative
    ``CURIO_SHARED_DATA`` names a folder of the launch folder, whatever the
    backend's working folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    launch = tmp_path / "launch"
    (launch / "shared" / "data").mkdir(parents=True)
    working = tmp_path / "working"
    (working / "shared" / "data").mkdir(parents=True)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(launch))
    monkeypatch.setenv("CURIO_SHARED_DATA", os.path.join("shared", "data"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.chdir(working)

    media = media_dirs.media_work_root("7")

    assert media == launch.resolve() / "shared" / "exec-scratch" / "users" / "7" / "media"

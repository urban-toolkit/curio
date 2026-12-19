"""Install the ZIP in a temporary folder and execute the starter with a saved input."""

import hashlib
import io
import json
import textwrap
import zipfile
from pathlib import Path

from utk_curio.backend.app.packages.repositories.archive import (
    load_package_manifest_from_dir,
    zip_package_tree,
)
from utk_curio.sandbox.app.worker import _worker_init, execute_code
from utk_curio.sandbox.util.db import init_db, release_connection
from utk_curio.sandbox.util.parsers import load_from_duckdb


def test_curio_round_trip(tmp_path, monkeypatch):
    base = Path(__file__).parent.resolve()
    folder = tmp_path / "stage"
    with zipfile.ZipFile(
        io.BytesIO(zip_package_tree(base / "example.sidewalk-calibration@1"))
    ) as archive:
        expected = json.loads(
            (base / "example.sidewalk-calibration@1" / "integrity.json").read_text()
        )["sha256"]
        assert set(archive.namelist()) == set(expected)
        for name, sha in expected.items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == sha
        archive.extractall(folder)
    package = load_package_manifest_from_dir(folder)
    assert package.package_id == "example.sidewalk-calibration"
    sources = folder / "sources"
    code = (sources / "calibrate.py").read_text()
    packet = json.loads((base / "demo.json").read_text())
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    release_connection()
    init_db()
    try:
        _worker_init()
        loaded = execute_code(
            "    return " + repr(packet) + "\n",
            "",
            "curio.builtin/python-computation",
            "",
            save_dataset=False,
        )["output"]
        result = execute_code(
            textwrap.indent(code, "    "),
            loaded["path"],
            "example.sidewalk-calibration/calibrate",
            loaded["dataType"],
            save_dataset=False,
            package_modules={"root": str(sources), "names": ["sidewalk_calibration"]},
        )
        assert not result["stderr"], result["stderr"]
        table = load_from_duckdb(result["output"]["path"])
        assert list(table["check"]) == [True, True, False]
    finally:
        release_connection()

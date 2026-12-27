"""``packages/SHIPPED.md`` lists the packages that ship with Curio, and a package an agent names is found by it.

The shipped ``packages/`` also takes what people publish on a Curio, so a
package's tool or skill that an agent's manifest names is read from the package
the list names (``packages/repositories/shipped_packages.py``), whatever else
the folder holds. ``scripts/shipped_packages.py`` writes the list.
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

from utk_curio.backend.app.packages.repositories import shipped_packages
from utk_curio.backend.tests._support import tools_test_package as line_tools

REPO_ROOT = Path(__file__).resolve().parents[4]


def _script():
    spec = importlib.util.spec_from_file_location("shipped_packages", REPO_ROOT / "scripts" / "shipped_packages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_list_names_each_package_of_the_repository_and_no_other():
    script = _script()
    folders = sorted(manifest.parent.name for manifest in (REPO_ROOT / "packages").glob("*/manifest.json"))
    assert folders and list(shipped_packages.listed()) == folders, (
        "packages/SHIPPED.md is stale: run python scripts/shipped_packages.py"
    )
    assert script.LIST == REPO_ROOT / "packages" / shipped_packages.LIST_FILE
    assert script.LIST.read_text(encoding="utf-8") == script.text(folders)


def test_a_package_is_found_at_its_highest_major_that_ships(tmp_path, monkeypatch):
    names = [line_tools.LINE_TOOLS, f"{line_tools.LINE_TOOLS_ID}@2", "test.gone@1"]
    root = line_tools.shipped_with(tmp_path / "packages", monkeypatch, names)
    for major in (1, 2, 3):
        line_tools.copied(root, major=major)
    line_tools.copied(root, package_id="test.other-tools")
    assert shipped_packages.listed() == tuple(names)
    assert shipped_packages.folder_of(line_tools.LINE_TOOLS_ID) == root / f"{line_tools.LINE_TOOLS_ID}@2"
    # In the folder and not on the list, with no publisher's record either.
    assert shipped_packages.folder_of("test.other-tools") is None
    # On the list and not in the folder.
    assert shipped_packages.folder_of("test.gone") is None


def test_with_no_list_no_package_is_found_and_the_log_says_so(tmp_path, monkeypatch, caplog):
    root = line_tools.shipped_with(tmp_path / "packages", monkeypatch)
    line_tools.copied(root)
    (root / shipped_packages.LIST_FILE).unlink()
    with caplog.at_level(logging.ERROR, logger=shipped_packages.__name__):
        assert shipped_packages.folder_of(line_tools.LINE_TOOLS_ID) is None
    assert any("cannot be read" in record.getMessage() for record in caplog.records)


def test_the_shipped_folder_is_curios_own_wherever_the_catalog_is(tmp_path, monkeypatch):
    from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root

    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(tmp_path))
    assert catalog_root() == tmp_path.resolve() and shipped_packages.folder() == REPO_ROOT / "packages"

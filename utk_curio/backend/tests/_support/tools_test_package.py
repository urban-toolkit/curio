"""``test.line-tools@1``: the test package that defines tools for Curio's agents.

Its reads count the rows a node gave (``count``, on an output) and find the
short lines of a layer a map draws (``short-lines``, on lines, which lists
rows). Its changes take those lines out (``drop-short``, edits of their Map
Editor, which it also saves), set a widget of a node to its count
(``set-to-count``, settings, on an output) and select the lines
(``pick-short``). Beside them it has one node and one skill, ``short-lines``.
It declares no library and no other package.

A browser test plants it in the catalog its backend reads
(``catalog_test_package``, ``test_frontend/utils/offline_install.py``), and a
backend test copies it into a store (:func:`in_store`), into a catalog of its
own (:func:`copied`), or among the packages that ship with a Curio of its own
(:func:`shipped_with`).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterable
from pathlib import Path

#: The package's folder, ``<id>@<major>``, its id and its name for people.
LINE_TOOLS = "test.line-tools@1"
LINE_TOOLS_ID = "test.line-tools"
LINE_TOOLS_NAME = "Line Tools"
#: Its tools, by the ids an agent calls them by.
COUNT = f"{LINE_TOOLS_ID}/count"
SHORT_LINES = f"{LINE_TOOLS_ID}/short-lines"
DROP_SHORT = f"{LINE_TOOLS_ID}/drop-short"
SET_TO_COUNT = f"{LINE_TOOLS_ID}/set-to-count"
PICK_SHORT = f"{LINE_TOOLS_ID}/pick-short"
READS, CHANGES = [COUNT, SHORT_LINES], [DROP_SHORT, SET_TO_COUNT, PICK_SHORT]
#: Its skill, by its name and as an agent's manifest names it.
SKILL = "short-lines"
SKILL_REF = f"{LINE_TOOLS_ID}/{SKILL}"
#: Its one node: ``<package id>/<template id>``.
ROW_COUNT = f"{LINE_TOOLS_ID}/row-count"

#: The package as the repository holds it.
LINE_TOOLS_DIR = Path(__file__).resolve().parents[1] / "test_frontend" / "packages" / LINE_TOOLS


def manifest() -> dict:
    """The package's manifest, a fresh copy."""
    return json.loads((LINE_TOOLS_DIR / "manifest.json").read_text(encoding="utf-8"))


def copied(into: Path, *, package_id: str = LINE_TOOLS_ID, major: int = 1,
           change: Callable[[dict], None] | None = None) -> Path:
    """The package copied into the folder *into*, as ``<package_id>@<major>``,
    its manifest changed in place by *change*. Returns the copy's folder."""
    target = Path(into) / f"{package_id}@{major}"
    shutil.copytree(LINE_TOOLS_DIR, target)
    raw = manifest()
    raw.update(id=package_id, version=f"{major}.0.0", compatibility={**raw["compatibility"], "major": major})
    if change is not None:
        change(raw)
    (target / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
    return target


def in_store(user_key: str, **kwargs) -> Path:
    """The package in the store of the account *user_key*, as an install
    leaves it (:func:`copied`)."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    return copied(user_packages_dir(user_key), **kwargs)


def shipped_with(root: Path, monkeypatch, names: Iterable[str] = (LINE_TOOLS,)) -> Path:
    """A folder of shipped packages, *root*, for a Curio that ships the
    packages *names*: its list names them. Returns the folder."""
    from utk_curio.backend.app.packages.repositories import shipped_packages

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / shipped_packages.LIST_FILE).write_text(
        "# Packages\n\n" + "".join(f"- {name}\n" for name in names), encoding="utf-8",
    )
    monkeypatch.setattr(shipped_packages, "folder", lambda: root)
    return root

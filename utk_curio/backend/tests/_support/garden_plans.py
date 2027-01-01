"""``test.garden-plans@1``: the test package that brings grammars of its own.

Its node Garden Plan holds the plan of a garden, a document that the package's
function ``garden_plan.plan`` takes as the node runs, and gives a table of the
beds. Its node Sowing Days holds a document of a second grammar, and no
widgets. ``plan`` refuses beans beside onions in words of its own
(``DoesNotGrow``), which no rule of the grammar can say.

A browser test plants it in the catalog its backend reads
(``catalog_test_package``, ``test_frontend/utils/offline_install.py``), and a
backend test copies it into a store (:func:`in_store`) or into a folder of its
own (:func:`copied`).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

__all__ = [
    "GARDEN_PLANS", "GARDEN_PLANS_DIR", "GARDEN_PLANS_ID", "GARDEN_PLANS_NAME", "MODULE_FILE", "PLAN", "RULES_FILE", "SOWING",
    "TAKES_A_PLAN", "TAKES_SOWING", "copied", "in_store", "manifest", "module", "rules", "starter",
]

#: The package's folder, ``<id>@<major>``, its id and its name for people.
GARDEN_PLANS = "test.garden-plans@1"
GARDEN_PLANS_ID = "test.garden-plans"
GARDEN_PLANS_NAME = "Garden Plans"
#: Its nodes, ``<package id>/<template id>``, and the functions that take their documents.
PLAN, SOWING = f"{GARDEN_PLANS_ID}/garden-plan", f"{GARDEN_PLANS_ID}/sowing-days"
TAKES_A_PLAN, TAKES_SOWING = "garden_plan:plan", "garden_plan:sowing_days"
#: The package as the repository holds it.
GARDEN_PLANS_DIR = Path(__file__).resolve().parents[1] / "test_frontend" / "packages" / GARDEN_PLANS
#: The file of the rules of a garden's plan, in the package.
RULES_FILE = "grammars/garden-plan.schema.json"
MODULE_FILE = "sources/garden_plan.py"


def manifest() -> dict:
    """The package's manifest, a fresh copy."""
    return json.loads((GARDEN_PLANS_DIR / "manifest.json").read_text(encoding="utf-8"))


def rules() -> dict:
    """The rules of a garden's plan, a fresh copy."""
    return json.loads((GARDEN_PLANS_DIR / RULES_FILE).read_text(encoding="utf-8"))


def starter() -> str:
    """The document a new Garden Plan node holds."""
    return (GARDEN_PLANS_DIR / "sources" / "garden-plan.json").read_text(encoding="utf-8")


def copied(into: Path, *, change: Callable[[dict], None] | None = None,
           change_rules: Callable[[dict], None] | None = None, files: dict[str, str | None] | None = None) -> Path:
    """The package copied into the folder *into*: its manifest changed in
    place by *change*, the rules of a garden's plan by *change_rules*, and
    *files* written over its own, or taken out when None. Returns the copy's
    folder."""
    target = Path(into) / GARDEN_PLANS
    shutil.copytree(GARDEN_PLANS_DIR, target)
    for read, name, changes in ((manifest, "manifest.json", change), (rules, RULES_FILE, change_rules)):
        if changes is not None:
            raw = read()
            changes(raw)
            (target / name).write_text(json.dumps(raw), encoding="utf-8")
    for name, body in (files or {}).items():
        if body is None:
            (target / name).unlink()
        else:
            (target / name).parent.mkdir(exist_ok=True)
            (target / name).write_text(body, encoding="utf-8")
    return target


def module(old: str, new: str) -> dict[str, str]:
    """The package's module with *old* as *new*, as :func:`copied` takes files."""
    text = (GARDEN_PLANS_DIR / MODULE_FILE).read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    return {MODULE_FILE: text.replace(old, new)}


def in_store(user_key: str, **kwargs) -> Path:
    """The package in the store of the account *user_key*, as an install
    leaves it (:func:`copied`)."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    return copied(user_packages_dir(user_key), **kwargs)

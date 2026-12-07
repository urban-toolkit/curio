"""Every copy of a dataset's files goes through carry, which says why one
fails.

A copy that fails partway must fail its action in words that give the reason
and name no path, and keep nothing of itself. ``shutil.copytree`` gathers the
failures of the files it copies into a ``shutil.Error`` with no reason, and a
copy in a function of its own can fail where no one turns its error into
those words. So the copies of a dataset's files are made by carry's functions
(``datasets/install/carry.py``): its one copy of a folder (``copy_folder``),
of a file (``copy_file``) and of an open file into a folder reached by
descriptor (``copy_open_file``), and its own copies of what a dataset's rows
need. Each raises ``carry.FilesNotCopied``, whose words say why.

The scan reads every module of the code that moves a dataset's files
(:data:`SCOPES`): the Data Catalog's, the dataflows' (Save a copy, Duplicate)
and the Scenario Catalog's (a drop of a scenario's outputs). It finds each
call of, or reference to, what copies a file or gives it a second name:
``shutil``'s ``copy``, ``copy2``, ``copyfile``, ``copyfileobj``, ``copytree``
and ``move``, ``os.link``, a folder's ``copy_in``, ``link_in``, ``move_in``,
``copy_tree_in`` and ``link_tree_in`` (``exec_folders.Folder``), and the
Data Catalog's ``write_manifest``. A reference counts through a module's name,
an alias of it, an import of the function by its name or another, a relative
one among them, and a value passed on without a call
(:func:`test_the_scan_finds_each_form`). Each sits in a function the scan
lists, with the references it holds:

- :data:`CARRY`: carry's own copies;
- :data:`ALLOWED`: every other, with why it stays where it is.

A reference in a function neither lists fails the scan, and so does a listed
function that holds other references than it lists. A new copy of a
dataset's files that fails the scan goes through carry, or, when it copies
nothing into another store, into :data:`ALLOWED` with its reason.
"""
from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import pytest

#: The backend's features.
APP = Path(__file__).resolve().parents[2] / "app"

#: The folders of :data:`APP` the scan reads, every module in them.
SCOPES = ("datasets", "projects", "scenario_catalog")

#: The module of carry's copies.
CARRY_MODULE = "datasets/install/carry.py"

#: What copies a file or gives it a second name, by its full name, with the
#: name the scan counts it by.
COPIES = {
    "shutil.copy": "shutil.copy",
    "shutil.copy2": "shutil.copy2",
    "shutil.copyfile": "shutil.copyfile",
    "shutil.copyfileobj": "shutil.copyfileobj",
    "shutil.copytree": "shutil.copytree",
    "shutil.move": "shutil.move",
    "os.link": "os.link",
    "utk_curio.backend.app.datasets.domain.manifest.write_manifest": "write_manifest",
}

#: The methods of a folder reached by descriptor that copy a file into it or
#: give one a second name there (``exec_folders.Folder``), by any name.
FOLDER_METHODS = frozenset({"copy_in", "link_in", "move_in", "copy_tree_in", "link_tree_in"})


class Site(NamedTuple):
    """A function that copies files: the references it holds, and what it
    copies, or why it stays outside carry."""

    holds: dict[str, int]
    why: str


#: Carry's own copies.
CARRY = {
    (CARRY_MODULE, "copy_folder"): Site(
        {"shutil.copytree": 1, "shutil.copy2": 1, "write_manifest": 1},
        "the one copy of a dataset's folder, whole or not at all, its manifest written anew when one is given",
    ),
    (CARRY_MODULE, "copy_file"): Site(
        {"shutil.copyfile": 1}, "the one copy of a file by its path, whole or not at all",
    ),
    (CARRY_MODULE, "copy_open_file"): Site(
        {"shutil.copyfileobj": 1},
        "the one copy of an open file into a new file of a folder reached by descriptor, whole or not at all",
    ),
    (CARRY_MODULE, "_bring_folder"): Site(
        {".copy_tree_in": 1, ".link_tree_in": 1}, "a run's folder the rows of a copy name, into its account",
    ),
    (CARRY_MODULE, "_second_name"): Site(
        {"os.link": 1}, "a second name of a collection's index, kept while a copy replaces it",
    ),
    (CARRY_MODULE, "_fix_file"): Site(
        {".copy_in": 1}, "a file publishing kept, made a fixed copy at a start",
    ),
    (CARRY_MODULE, "_point_at"): Site(
        {".link_in": 1}, "an account's name of a file publishing kept, pointed at its fixed copy at a start",
    ),
}

#: Every other function that copies files, and why it stays outside carry.
ALLOWED = {
    ("datasets/application/mutations.py", "_publish_data"): Site(
        {"shutil.copy2": 2},
        "a publish's data file and a bundle's parts, in publish_dataset's one try, which puts the entry back and "
        "answers in carry.files_not_copied's words",
    ),
    ("datasets/application/mutations.py", "_set_aside"): Site(
        {"os.link": 1}, "a second name of a published entry's manifest, kept while a publish writes, in the same try",
    ),
    ("datasets/install/installer.py", "_link_or_copy"): Site(
        {"os.link": 1, "shutil.copy2": 1},
        "a node's output or a bundle's part in its own account's store, and, through copy._link_written_once, the "
        "copy of a file carry.copy_folder runs for a saved output's copy",
    ),
    ("datasets/install/installer.py", "copy_decode_sidecar"): Site(
        {"shutil.copy2": 1},
        "a decode sidecar beside its data file: a node's output in its own account's store, and a publish's in "
        "publish_dataset's one try",
    ),
    ("datasets/install/installer.py", "install_computed_file"): Site(
        {"write_manifest": 1}, "the manifest of a node's output, in its own account's store",
    ),
    ("datasets/install/installer.py", "install_imported_path._place"): Site(
        {"shutil.copyfile": 1}, "an import's file, into the importing account's own store",
    ),
    ("datasets/install/installer.py", "_install_imported"): Site(
        {"write_manifest": 1}, "the manifest of an import, in the importing account's own store",
    ),
    ("datasets/install/copy.py", "_link_written_once"): Site(
        {"shutil.copy2": 1},
        "the copy of a file carry.copy_folder runs for a saved output's copy, whose failure copy_folder says",
    ),
    ("datasets/install/bundle_zip.py", "install.place"): Site(
        {"shutil.move": 1}, "a bundle's parts, from the folder its zip is read into, into a node's output",
    ),
    ("datasets/infrastructure/left_out_files.py", "_copy_folder"): Site(
        {"shutil.copyfile": 1},
        "a shipped dataset's file the pip package leaves out, into the catalog's folder once fetched, which an add "
        "then copies through carry",
    ),
    ("datasets/infrastructure/text_encoding.py", "transcode_file_to_utf8"): Site(
        {"shutil.copyfile": 1}, "an uploaded text file, as UTF-8, for its import",
    ),
    ("projects/services.py", "reconcile_guest_projects"): Site(
        {"shutil.move": 1}, "a guest's dataflow, from where an older Curio kept it, at a start",
    ),
}

#: Each form of a reference the scan finds, in a function ``f`` of a module
#: of ``datasets/install/``.
FORMS = {
    "module-name": "import shutil\n\ndef f(a, b):\n    shutil.copytree(a, b)\n",
    "alias": "import shutil as files\n\ndef f(a, b):\n    files.copy2(a, b)\n",
    "from-import": "from shutil import copyfile\n\ndef f(a, b):\n    copyfile(a, b)\n",
    "from-import-as": "from os import link as second_name\n\ndef f(a, b):\n    second_name(a, b)\n",
    "lazy-import": "def f(a, b):\n    import shutil\n\n    shutil.move(a, b)\n",
    "copyfileobj": "import shutil\n\ndef f(a, b):\n    shutil.copyfileobj(a, b)\n",
    "copy": "import shutil\n\ndef f(a, b):\n    shutil.copy(a, b)\n",
    "value-passed-on": "import shutil\n\ndef f(a, b, copy):\n    copy(a, b, copy_function=shutil.copy2)\n",
    "default-value": "import shutil\n\ndef f(a, b, *, copy=shutil.copy2):\n    copy(a, b)\n",
    "folder-copy-in": "def f(folder, handle):\n    folder.copy_in(handle, 'name')\n",
    "folder-link-in": "def f(folder, source):\n    folder.link_in(source, 'name', 'name')\n",
    "folder-move-in": "def f(folder, path):\n    folder.move_in(path, 'name')\n",
    "folder-copy-tree-in": "def f(folder, source):\n    folder.copy_tree_in(source, 'name')\n",
    "folder-link-tree-in": "def f(folder, source):\n    folder.link_tree_in(source, 'name')\n",
    "folder-method-passed-on": "import functools\n\ndef f(folder, handle):\n    return functools.partial(folder.copy_in, handle)\n",
    "folder-class-method": (
        "from utk_curio.sandbox.isolation import exec_folders\n\ndef f(folder, handle):\n"
        "    exec_folders.Folder.copy_in(folder, handle, 'name')\n"
    ),
    "manifest-from-import": (
        "from utk_curio.backend.app.datasets.domain.manifest import write_manifest\n\n"
        "def f(manifest, folder):\n    write_manifest(manifest, folder)\n"
    ),
    "manifest-module": (
        "from utk_curio.backend.app.datasets.domain import manifest\n\n"
        "def f(dataset, folder):\n    manifest.write_manifest(dataset, folder)\n"
    ),
    "manifest-relative-as": (
        "from ..domain.manifest import write_manifest as write\n\ndef f(manifest, folder):\n    write(manifest, folder)\n"
    ),
}

#: What copies no file, which the scan leaves out, in a function ``f``.
NOT_COPIES = {
    "dataflow-manifest": (
        "from utk_curio.backend.app.projects import storage\n\n"
        "def f(key, project_id):\n    storage.write_manifest(key, project_id, 1, [])\n"
    ),
    "rmtree": "import shutil\n\ndef f(path):\n    shutil.rmtree(path)\n",
    "os-replace": "import os\n\ndef f(a, b):\n    os.replace(a, b)\n",
    "copy-module": "import copy\n\ndef f(value):\n    return copy.copy(value)\n",
    "dict-copy": "def f(value):\n    return value.copy()\n",
    "carry": (
        "from utk_curio.backend.app.datasets.install import carry\n\n"
        "def f(a, b):\n    carry.copy_folder(a, b, 'name')\n"
    ),
}


def _package(module: str) -> str:
    """The dotted name of the package that holds *module*, a path in :data:`APP`."""
    return ".".join(["utk_curio", "backend", "app", *Path(module).parent.parts])


def _bound(tree: ast.AST, package: str) -> dict[str, set[str]]:
    """What each name an import in *tree*, a module of *package*, binds
    stands for, by its full name."""
    bound: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                bound.setdefault(name, set()).add(alias.name if alias.asname else name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")
                base = ".".join([*parts[: len(parts) - node.level + 1], *([base] if base else [])])
            for alias in node.names:
                bound.setdefault(alias.asname or alias.name, set()).add(f"{base}.{alias.name}")
    return bound


def _qualified(node: ast.AST, bound: dict[str, set[str]]) -> set[str]:
    """The full names *node*, a name or an attribute, stands for."""
    if isinstance(node, ast.Name):
        return bound.get(node.id, set()) | ({node.id} if node.id in ("os", "shutil") else set())
    if isinstance(node, ast.Attribute):
        return {f"{name}.{node.attr}" for name in _qualified(node.value, bound)}
    return set()


def _copies(node: ast.AST, bound: dict[str, set[str]]) -> list[str]:
    """What copies files that *node* refers to, by the names the scan counts."""
    if not isinstance(node, (ast.Name, ast.Attribute)) or not isinstance(node.ctx, ast.Load):
        return []
    names = sorted(COPIES[name] for name in _qualified(node, bound) if name in COPIES)
    if isinstance(node, ast.Attribute) and node.attr in FOLDER_METHODS:
        names.append(f".{node.attr}")
    return names


def _scan(source: str, package: str) -> dict[str, Counter]:
    """The references that copy files in each function of *source*, a module
    of *package*, by the function's name with those it is nested in,
    ``<module>`` outside any."""
    tree = ast.parse(source)
    bound = _bound(tree, package)
    found: dict[str, Counter] = {}

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
        for name in _copies(node, bound):
            found.setdefault(".".join(scope) or "<module>", Counter())[name] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, ())
    return found


def _modules() -> list[str]:
    """Each module of :data:`SCOPES`, by its path in :data:`APP`."""
    return sorted(path.relative_to(APP).as_posix() for scope in SCOPES for path in (APP / scope).rglob("*.py"))


def _found() -> dict[tuple[str, str], dict[str, int]]:
    """:func:`_scan` of each module of :data:`SCOPES`, by module and function."""
    return {
        (module, function): dict(holds)
        for module in _modules()
        for function, holds in _scan((APP / module).read_text(encoding="utf-8"), _package(module)).items()
    }


@pytest.mark.parametrize("form", list(FORMS))
def test_the_scan_finds_each_form(form):
    found = _scan(FORMS[form], "utk_curio.backend.app.datasets.install")

    assert {function: sum(holds.values()) for function, holds in found.items()} == {"f": 1}


@pytest.mark.parametrize("form", list(NOT_COPIES))
def test_the_scan_leaves_out_what_copies_no_file(form):
    assert _scan(NOT_COPIES[form], "utk_curio.backend.app.datasets.install") == {}


def test_the_scan_reads_the_modules_of_each_folder_it_names():
    modules = _modules()

    assert [scope for scope in SCOPES if not any(module.startswith(f"{scope}/") for module in modules)] == []
    assert CARRY_MODULE in modules


def test_each_copy_of_a_datasets_files_sits_in_a_listed_function():
    found = _found()
    listed = {where: site.holds for where, site in [*CARRY.items(), *ALLOWED.items()]}

    unlisted = sorted(f"{module}::{function} {holds}" for (module, function), holds in found.items()
                      if (module, function) not in listed)
    assert unlisted == [], f"copies outside carry that no entry lists: {unlisted}"
    differ = sorted(
        (f"{module}::{function}", found.get((module, function), {}), holds)
        for (module, function), holds in listed.items()
        if found.get((module, function), {}) != holds
    )
    assert differ == [], f"(function, references found, references listed): {differ}"

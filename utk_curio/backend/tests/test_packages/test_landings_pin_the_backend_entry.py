"""Where the packages' code puts files in place, and that each place where a
package's files land in an account's store pins the package's backend entry.

A call of a handler checks the package's backend entry against the pin its
account holds for it (``backend_runtime.record_entry_pin``). So every way a
package's files land in a store pins the entry they hold, as its last step:
an install of an archive, whatever path brought it, and a seed pass that puts
the catalog's copy of a package in place of the store's.

The scan reads the modules that install, seed, promote, copy or download a
package into an account's store (:data:`SCOPE`), and finds each call that
puts a tree or a file in place: ``shutil``'s ``copytree``, ``move``, ``copy``,
``copy2`` and ``copyfile``; ``os``'s ``replace``, ``rename`` and ``renames``;
an archive's ``extractall`` and ``extract``; a path's ``rename`` and
``replace``; and ``_extract_into``, which writes an archive's files into a
folder. A call of ``os`` or ``shutil`` counts through the module's name, an
alias of it, or an import of the function by its name or another, and so does
one passed on without a call (:func:`test_the_scan_finds_each_form`). Each
sits in a function the scan lists, with the calls it holds:

- :data:`LANDINGS`: it puts a package's files in an account's store, and the
  function of its module that pins the entry, itself or the one that calls it,
  calls ``record_entry_pin`` after it;
- :data:`OTHER_WRITES`: it puts something else in place, which it names.

A call in a function neither lists fails the scan, as does a listed function
that holds other calls than it lists. The package's other modules that put
files in place (the shared catalog's publish, a draft's staging, a metadata
edit of a copy's manifest, the records an account keeps) are left out.
"""
from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import pytest

#: The packages' code.
PACKAGES = Path(__file__).resolve().parents[2] / "app" / "packages"

#: The modules the scan reads, by their path in :data:`PACKAGES`.
SCOPE = (
    "application/editor_requests.py",
    "application/factory_install.py",
    "application/guest_packages.py",
    "application/model_downloads.py",
    "application/seeding.py",
    "application/store_install.py",
    "builder/promotion.py",
    "routes/store.py",
)

#: The functions of ``os`` and ``shutil`` that put a tree or a file in place.
PLACING = frozenset({
    "os.rename", "os.renames", "os.replace",
    "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree", "shutil.move",
})

#: An archive's methods that put its files in place.
ARCHIVE_METHODS = frozenset({"extract", "extractall"})

#: A path's methods that put it in place, taken when a call passes what they
#: take: the target alone.
PATH_METHODS = frozenset({"rename", "replace"})

#: The package's own functions that put an archive's files in place.
OWN = frozenset({"_extract_into"})


class Landing(NamedTuple):
    """A function that puts a package's files in an account's store: the
    calls it holds, the function of its module that pins the entry after it,
    and what it does."""

    calls: dict[str, int]
    pinned_by: str
    does: str


class OtherWrite(NamedTuple):
    """A function that puts something else in place: the calls it holds, and
    what it writes."""

    calls: dict[str, int]
    does: str


#: Each function that puts a package's files in an account's store.
LANDINGS = {
    ("application/seeding.py", "_swap_in_package"): Landing(
        {"os.replace": 3, "shutil.copytree": 1}, "_seed_locked",
        "puts the catalog's copy of a package in the store, in place of the copy there, for a seed pass",
    ),
    ("application/store_install.py", "install_package_from_archive"): Landing(
        {".replace": 1, "_extract_into": 1}, "install_package_from_archive",
        "installs a package's archive in the store, for every install, Apply's and its rollback's among them",
    ),
}

#: Each function that puts something other than a package's files in a store
#: in place.
OTHER_WRITES = {
    ("application/model_downloads.py", "_write"): OtherWrite(
        {"os.replace": 1},
        "rewrites the manifest of a model the store downloaded, and writes its node's code where no file was",
    ),
    ("application/model_downloads.py", "install_downloaded_model"): OtherWrite(
        {"shutil.move": 1},
        "moves a downloaded model's files into the staging folder its archive is made from, which an install lands",
    ),
    ("builder/promotion.py", "_save_journal"): OtherWrite({"os.replace": 1}, "writes an Apply's journal"),
}

#: Each form of a call that puts files in place the scan finds, in a function ``f``.
FORMS = {
    "copytree": "import shutil\n\ndef f(a, b):\n    shutil.copytree(a, b)\n",
    "move": "import shutil\n\ndef f(a, b):\n    shutil.move(a, b)\n",
    "copy2": "import shutil\n\ndef f(a, b):\n    shutil.copy2(a, b)\n",
    "os-replace": "import os\n\ndef f(a, b):\n    os.replace(a, b)\n",
    "os-rename": "import os\n\ndef f(a, b):\n    os.rename(a, b)\n",
    "import-as": "import shutil as files\n\ndef f(a, b):\n    files.copytree(a, b)\n",
    "from-import": "from os import rename\n\ndef f(a, b):\n    rename(a, b)\n",
    "from-import-as": "from os import replace as swap\n\ndef f(a, b):\n    swap(a, b)\n",
    "lazy-import": "def f(a, b):\n    import shutil\n\n    shutil.move(a, b)\n",
    "passed-not-called": "import functools\nimport os\n\ndef f(a):\n    return functools.partial(os.replace, a)\n",
    "extractall": (
        "import zipfile\n\ndef f(data, folder):\n"
        "    with zipfile.ZipFile(data) as archive:\n        archive.extractall(folder)\n"
    ),
    "extract": "def f(archive, name, folder):\n    archive.extract(name, folder)\n",
    "path-rename": "def f(path, target):\n    path.rename(target)\n",
    "path-replace": "def f(path, target):\n    path.replace(target)\n",
    "path-replace-by-keyword": "def f(path, target):\n    path.replace(target=target)\n",
    "extract-into": "from .archive import _extract_into\n\ndef f(archive, folder):\n    _extract_into(archive, folder)\n",
}

#: Calls that put nothing in place, which the scan leaves out, in a function ``f``.
NOT_PLACING = {
    "text-replace": "def f(text):\n    return text.replace('a', 'b')\n",
    "text-replace-with-a-count": "def f(text):\n    return text.replace('a', 'b', count=1)\n",
    "moment-replace": "def f(moment):\n    return moment.replace(tzinfo=None)\n",
    "os-path": "import os\n\ndef f(path):\n    return os.path.exists(path)\n",
    "rmtree": "import shutil\n\ndef f(path):\n    shutil.rmtree(path)\n",
}


def _bound(tree: ast.AST) -> dict[str, set[str]]:
    """What each name an import in *tree* binds stands for, by its full name."""
    bound: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                bound.setdefault(name, set()).add(alias.name if alias.asname else name)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                bound.setdefault(alias.asname or alias.name, set()).add(f"{node.module}.{alias.name}")
    return bound


def _qualified(node: ast.AST, bound: dict[str, set[str]]) -> set[str]:
    """The full names *node*, a name or an attribute, stands for."""
    if isinstance(node, ast.Name):
        return bound.get(node.id, set()) | ({node.id} if node.id in ("os", "shutil") else set())
    if isinstance(node, ast.Attribute):
        return {f"{name}.{node.attr}" for name in _qualified(node.value, bound)}
    return set()


def _passes_a_target(call: ast.Call) -> bool:
    """Whether *call* passes what a path's ``rename`` and ``replace`` take."""
    if call.keywords:
        return not call.args and [keyword.arg for keyword in call.keywords] == ["target"]
    return len(call.args) == 1


def _placing(node: ast.AST, bound: dict[str, set[str]]) -> list[str]:
    """The calls that put files in place that *node* is, by name."""
    names: list[str] = []
    if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
        names += sorted(_qualified(node, bound) & PLACING)
        own = node.id if isinstance(node, ast.Name) else node.attr
        if own in OWN:
            names.append(own)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and not _qualified(node.func, bound) & PLACING):
        method = node.func.attr
        if method in ARCHIVE_METHODS or (method in PATH_METHODS and _passes_a_target(node)):
            names.append(f".{method}")
    return names


def _scan(source: str) -> dict[str, Counter]:
    """The calls that put files in place in each function of *source*, by the
    function's name with those it is nested in, ``<module>`` outside any."""
    tree = ast.parse(source)
    bound = _bound(tree)
    found: dict[str, Counter] = {}

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
        for name in _placing(node, bound):
            found.setdefault(".".join(scope) or "<module>", Counter())[name] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, ())
    return found


def _found() -> dict[tuple[str, str], dict[str, int]]:
    """:func:`_scan` of each module of :data:`SCOPE`, by module and function."""
    return {
        (module, function): dict(calls)
        for module in SCOPE
        for function, calls in _scan((PACKAGES / module).read_text(encoding="utf-8")).items()
    }


def _function(tree: ast.Module, name: str) -> ast.FunctionDef | None:
    """The function *name* at the top level of the module *tree*."""
    return next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name), None)


def _lines_of_calls(function: ast.AST, name: str) -> list[int]:
    """The line of each call of *name* in *function*, by its name or as an attribute."""
    return [
        node.lineno for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and (getattr(node.func, "id", None) == name or getattr(node.func, "attr", None) == name)
    ]


@pytest.mark.parametrize("form", list(FORMS))
def test_the_scan_finds_each_form(form):
    found = _scan(FORMS[form])

    assert {function: sum(calls.values()) for function, calls in found.items()} == {"f": 1}


@pytest.mark.parametrize("form", list(NOT_PLACING))
def test_the_scan_leaves_out_calls_that_put_nothing_in_place(form):
    assert _scan(NOT_PLACING[form]) == {}


def test_the_scan_reads_each_module_it_names():
    assert [module for module in SCOPE if not (PACKAGES / module).is_file()] == []


def test_each_call_that_puts_files_in_place_sits_in_a_listed_function():
    found = _found()
    listed = {where: entry.calls for where, entry in [*LANDINGS.items(), *OTHER_WRITES.items()]}

    differ = sorted(
        (f"{module}::{function}", found.get((module, function), {}), listed.get((module, function), {}))
        for module, function in set(found) | set(listed)
        if found.get((module, function), {}) != listed.get((module, function), {})
    )

    assert differ == [], f"(function, calls found, calls listed): {differ}"


def test_each_landing_in_a_store_pins_the_backend_entry_after_it():
    wrong = []
    for (module, function), landing in sorted(LANDINGS.items()):
        tree = ast.parse((PACKAGES / module).read_text(encoding="utf-8"))
        pinner = _function(tree, landing.pinned_by)
        if pinner is None:
            wrong.append(f"{module} has no function {landing.pinned_by}")
            continue
        if landing.pinned_by == function:
            bound = _bound(tree)
            lands = [node.lineno for node in ast.walk(pinner) if _placing(node, bound)]
        else:
            lands = _lines_of_calls(pinner, function)
        pins = _lines_of_calls(pinner, "record_entry_pin")
        if not lands:
            wrong.append(f"{module}::{landing.pinned_by} does not call {function}")
        elif not pins or max(pins) < max(lands):
            wrong.append(f"{module}::{landing.pinned_by} pins no backend entry after {function} lands a package")

    assert wrong == []

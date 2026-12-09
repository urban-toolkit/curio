"""No module of the backend keeps the function that names the Data Catalog's
folder from the time it was imported: each asks the datasets storage module
for it as it reads the catalog.

Tests move the Data Catalog by replacing that function on the storage module
(``monkeypatch.setattr(storage, ...)``). A module that bound it as it was
imported keeps the function it found then, and reads another folder than the
one the test publishes to and reads. So the scan reads every module of the
backend (:data:`APP`) and fails on each import of the function from the
storage module, and each read of it from that module, that runs as its module
is imported: in its body, an ``if`` or a ``try`` among it, a class's body, a
decorator or a default value, but not a function's body or a lambda's. It
names the module and the line, and reads relative imports and the module's
own name for the function as well (:func:`test_the_scan_finds_each_form`).
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

#: The backend's features, every module of which the scan reads.
APP = Path(__file__).resolve().parents[2] / "app"

#: The dotted name of :data:`APP`'s package.
PACKAGE = "utk_curio.backend.app"

#: The datasets storage module, by its dotted name.
STORAGE = "utk_curio.backend.app.datasets.infrastructure.storage"

#: The function that names the Data Catalog's folder, by its full name.
FOLDER_FUNCTION = f"{STORAGE}.catalog_root"

#: The module a form below is read as, but where it says otherwise.
A_MODULE = "datasets/install/installer.py"

#: Each way a module binds the function as it is imported, as a module of
#: :data:`APP` and its source, with the line the scan must name.
FORMS = {
    "imported": (A_MODULE, "from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root\n", 1),
    "imported-under-another-name": (
        A_MODULE, "from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root as folder\n", 1,
    ),
    "imported-with-the-rest": (A_MODULE, "from utk_curio.backend.app.datasets.infrastructure.storage import *\n", 1),
    "imported-from-a-folder-up": (A_MODULE, "from ..infrastructure.storage import catalog_root\n", 1),
    "imported-beside-it": ("datasets/infrastructure/file_meta.py", "from .storage import catalog_root\n", 1),
    "imported-in-a-try": (
        A_MODULE,
        "try:\n    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root\n"
        "except ImportError:\n    catalog_root = None\n",
        2,
    ),
    "read-from-the-module": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\nFOLDER = storage.catalog_root\n",
        3,
    ),
    "called-from-the-module": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\nFOLDER = storage.catalog_root()\n",
        3,
    ),
    "read-by-the-full-name": (
        A_MODULE,
        "import utk_curio.backend.app.datasets.infrastructure.storage\n\n"
        "FOLDER = utk_curio.backend.app.datasets.infrastructure.storage.catalog_root\n",
        3,
    ),
    "read-from-the-module-under-another-name": (
        A_MODULE,
        "import utk_curio.backend.app.datasets.infrastructure.storage as datasets_storage\n\n"
        "FOLDER = datasets_storage.catalog_root\n",
        3,
    ),
    "read-as-a-default": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\n"
        "def f(folder=storage.catalog_root):\n    return folder()\n",
        3,
    ),
    "read-in-a-class": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\n"
        "class Catalog:\n    folder = storage.catalog_root\n",
        4,
    ),
    "read-by-a-decorator": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\n"
        "@storage.catalog_root\ndef f():\n    return None\n",
        3,
    ),
    "the-storage-modules-own": (
        "datasets/infrastructure/storage.py",
        "def catalog_root():\n    return None\n\n\nFOLDER = catalog_root\n",
        5,
    ),
}

#: What asks for the function as it reads, or is another function, which the
#: scan leaves out.
NOT_BINDINGS = {
    "imported-when-called": (
        A_MODULE,
        "def f():\n    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root\n\n"
        "    return catalog_root()\n",
    ),
    "read-when-called": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\n"
        "def f():\n    return storage.catalog_root()\n",
    ),
    "read-in-a-lambda": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\n"
        "FOLDER = lambda: storage.catalog_root()\n",
    ),
    "read-in-a-method": (
        A_MODULE,
        "from utk_curio.backend.app.datasets.infrastructure import storage\n\n"
        "class Catalog:\n    def folder(self):\n        return storage.catalog_root()\n",
    ),
    "the-package-catalogs": (
        A_MODULE, "from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root\n",
    ),
    "a-name-of-its-own": (A_MODULE, "def catalog_root():\n    return None\n\n\nFOLDER = catalog_root\n"),
    "the-storage-modules-own-when-called": (
        "datasets/infrastructure/storage.py",
        "def catalog_root():\n    return None\n\n\ndef dataset_folder(name):\n    return catalog_root() / name\n",
    ),
}


def _dotted(module: str) -> str:
    """The dotted name of *module*, a path in :data:`APP`."""
    parts = list(Path(module).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join([PACKAGE, *parts])


def _package(module: str) -> str:
    """The dotted name of the package that holds *module*, a path in :data:`APP`."""
    return ".".join([PACKAGE, *Path(module).parent.parts])


def _as_it_loads(nodes):
    """Each node among *nodes*, and under them, that runs as its module is
    imported: all but a function's body and a lambda's, whose decorators and
    default values run then."""
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield from _as_it_loads([*node.decorator_list, *node.args.defaults,
                                     *(value for value in node.args.kw_defaults if value is not None)])
        elif isinstance(node, ast.Lambda):
            yield from _as_it_loads([*node.args.defaults,
                                     *(value for value in node.args.kw_defaults if value is not None)])
        else:
            yield node
            yield from _as_it_loads(ast.iter_child_nodes(node))


def _imported(node: ast.Import | ast.ImportFrom, package: str) -> dict[str, str]:
    """What each name the import *node*, in a module of *package*, binds
    stands for, by its full name: ``*`` for every name of its module."""
    if isinstance(node, ast.Import):
        return {alias.asname or alias.name.split(".")[0]: alias.name if alias.asname else alias.name.split(".")[0]
                for alias in node.names}
    base = node.module or ""
    if node.level:
        parts = package.split(".")
        base = ".".join([*parts[: len(parts) - node.level + 1], *([base] if base else [])])
    return {alias.asname or alias.name: f"{base}.{alias.name}" for alias in node.names}


def _full_name(node: ast.AST, bound: dict[str, str], own: dict[str, str]) -> str | None:
    """The full name *node*, a name or an attribute, stands for, by the names
    its module's imports bind (*bound*) and those it defines (*own*)."""
    if isinstance(node, ast.Name):
        return bound.get(node.id) or own.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _full_name(node.value, bound, own)
        return f"{base}.{node.attr}" if base else None
    return None


def _scan(source: str, module: str) -> list[int]:
    """The lines of *source*, read as the module *module* (a path in
    :data:`APP`), that bind :data:`FOLDER_FUNCTION` as the module is imported."""
    tree = ast.parse(source)
    loading = list(_as_it_loads(tree.body))
    bound: dict[str, str] = {}
    lines: list[int] = []
    for node in loading:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for name, full in _imported(node, _package(module)).items():
            if full in (FOLDER_FUNCTION, f"{STORAGE}.*"):
                lines.append(node.lineno)
            bound[name] = full
    own = {node.name: f"{_dotted(module)}.{node.name}" for node in tree.body
           if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    for node in loading:
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            if _full_name(node, bound, own) == FOLDER_FUNCTION:
                lines.append(node.lineno)
    return sorted(lines)


def _modules() -> list[str]:
    """Each module of :data:`APP`, by its path in it."""
    return sorted(path.relative_to(APP).as_posix() for path in APP.rglob("*.py"))


@pytest.mark.parametrize("form", list(FORMS))
def test_the_scan_finds_each_form(form):
    module, source, line = FORMS[form]

    assert _scan(source, module) == [line], form


@pytest.mark.parametrize("form", list(NOT_BINDINGS))
def test_the_scan_leaves_out_what_asks_for_the_function_as_it_reads(form):
    module, source = NOT_BINDINGS[form]

    assert _scan(source, module) == [], form


def test_the_scan_reads_every_module_of_the_backend():
    modules = _modules()

    assert {"datasets/infrastructure/storage.py", "datasets/install/installer.py", "__init__.py"} <= set(modules)
    assert len(modules) > 400, len(modules)


def test_no_module_binds_the_data_catalogs_folder_function_as_it_is_imported():
    """Each module asks the storage module for the function as it reads the
    Data Catalog, so a test that replaced it reads the folder the test
    named."""
    found = [f"{module}:{line}" for module in _modules()
             for line in _scan((APP / module).read_text(encoding="utf-8"), module)]

    assert found == [], (
        "these bind the function that names the Data Catalog's folder as their module is imported; "
        f"import the storage module and call it there when the catalog is read: {found}"
    )

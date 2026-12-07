"""Every copy of a dataset's files goes through carry, which says why one
fails, and each has a case that fills the disk under it.

A copy that fails partway must fail its action in words that give the reason
and name no path, and keep nothing of itself. ``shutil.copytree`` gathers the
failures of the files it copies into a ``shutil.Error`` with no reason, and a
copy in a function of its own can fail where no one turns its error into
those words. So the copies of a dataset's files are made by carry's functions
(``datasets/install/carry.py``): its one copy of a folder (``copy_folder``),
of a file (``copy_file``) and of an open file into a folder reached by
descriptor (``copy_open_file``), and its copies of what a dataset's rows need
(``into_account``, ``publish``, ``from_catalog``). Each raises
``carry.FilesNotCopied``, whose words say why.

The scan reads every module of the backend (:data:`APP`). It finds each call
of, or reference to, what copies a file or gives it a second name:
``shutil``'s ``copy``, ``copy2``, ``copyfile``, ``copyfileobj``, ``copytree``
and ``move``, ``os.link`` and a path's ``hardlink_to``, a folder's
``copy_in``, ``link_in``, ``move_in``, ``copy_tree_in`` and ``link_tree_in``
(``exec_folders.Folder``), the Data Catalog's ``write_manifest`` and
``replace_manifest``, carry's copies (:data:`FAMILY`), and the functions
outside carry that copy a dataset's files for others (:data:`HELPERS`). A
reference counts through a module's name, an alias of it, an import of the
function by its name or another, a relative one among them, an import of it
from a module that imports it, the module's own name of a function it
defines, and a value passed on without a call
(:func:`test_the_scan_finds_each_form`). Each sits in a function the scan
lists, with the references it holds:

- :data:`CARRY`: carry's own copies;
- :data:`CALLERS`: the functions that copy a dataset's files through carry or
  :data:`HELPERS` alone;
- :data:`ALLOWED`: every other copy of a dataset's files, with why it stays
  where it is;
- :data:`ELSEWHERE`: the copies of what is not a dataset's files.

A reference in a function no list names fails the scan, and so does a listed
function that holds other references than it lists. A new copy of a
dataset's files that fails the scan goes through carry, or, when it copies
nothing into another store, into :data:`ALLOWED` with its reason.

Each listed function also names the full-disk cases that fail its write, by
their ids, or says why none does. The cases are those of the test of each
action that copies a dataset's files where the store that receives them has
no room (``ACTIONS`` in ``test_published_derived_files.py``) and of a
scenario drop's (``FULL_STORE_DROPS`` in ``test_copy_under_spec_lock.py``),
and each checks that its fault was met. An id that is no case fails here, and
so does a case no function names: a new caller of a copy comes with the case
that fills the disk under it, or with its reason.
"""
from __future__ import annotations

import ast
import functools
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import pytest

#: The backend's features, every module of which the scan reads.
APP = Path(__file__).resolve().parents[2] / "app"

#: The dotted name of :data:`APP`'s package.
PACKAGE = "utk_curio.backend.app"

#: The module of carry's copies.
CARRY_MODULE = "datasets/install/carry.py"

#: Carry's copies of a dataset's files, which a function outside it calls.
FAMILY = ("copy_folder", "copy_file", "copy_open_file", "into_account", "publish", "from_catalog")

#: The functions outside carry that copy a dataset's files for the functions
#: that call them, by their full names, with the names the scan counts them by.
HELPERS = {
    "utk_curio.backend.app.datasets.install.installer._link_or_copy": "installer._link_or_copy",
    "utk_curio.backend.app.datasets.install.installer.copy_decode_sidecar": "installer.copy_decode_sidecar",
    "utk_curio.backend.app.datasets.install.copy._link_written_once": "copy._link_written_once",
    "utk_curio.backend.app.datasets.infrastructure.text_encoding.transcode_file_to_utf8": (
        "text_encoding.transcode_file_to_utf8"
    ),
}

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
    "utk_curio.backend.app.datasets.domain.manifest.replace_manifest": "replace_manifest",
    **{f"utk_curio.backend.app.datasets.install.carry.{name}": f"carry.{name}" for name in FAMILY},
    **HELPERS,
}

#: The methods that copy a file into a folder reached by descriptor or give
#: one a second name there (``exec_folders.Folder``), and a path's that gives
#: a file a second name (``Path.hardlink_to``), by any name.
METHODS = frozenset({"copy_in", "link_in", "move_in", "copy_tree_in", "link_tree_in", "hardlink_to"})


class Site(NamedTuple):
    """A function that copies files: the references it holds; what it
    copies, or why it stays outside carry; and the ids of the full-disk cases
    that fail its write, or why none does."""

    holds: dict[str, int]
    why: str
    cases: tuple[str, ...] | str


#: Why no full-disk case fails a function's write.
SECOND_NAME = "a second name, which writes none of the file's bytes"
AT_A_START = "a start's, before any request: no action of an account"
NODE_OUTPUT = "a node's output, in its own account's store: a save, no copy of a dataset's files"
IMPORT = "an import of an account's own file, into its own store: no copy of a dataset's files"
NOT_A_DATASET = "not a dataset's files"

#: The cases where an action's copy of a dataset's folder, or of its files
#: by a copy of each, finds no room.
FOLDER_CASES = ("add", "apply-folder", "save-a-copy-own-account", "save-a-copy-another-account", "duplicate",
                "unpublish", "scenario-drop")
#: The cases where a saved output's copy finds no room.
SAVED_OUTPUT_CASES = ("save-a-copy-own-account", "save-a-copy-another-account", "duplicate", "scenario-drop")
#: The cases where the runs' folders a dataset's rows name find no room.
RUNS_FOLDERS_CASES = ("publish-runs-folders", "apply-folder-runs-folders", "save-a-copy-another-account-runs-folders")

#: Carry's own copies.
CARRY = {
    (CARRY_MODULE, "copy_folder"): Site(
        {"shutil.copytree": 1, "shutil.copy2": 1, "write_manifest": 1},
        "the one copy of a dataset's folder, whole or not at all, its manifest written anew when one is given",
        FOLDER_CASES,
    ),
    (CARRY_MODULE, "copy_file"): Site(
        {"shutil.copyfile": 1}, "the one copy of a file by its path, whole or not at all",
        "an add's data file fetched on first use, of a shipped dataset the pip package leaves out, which no "
        "test's Data Catalog leaves out; test_carry_published_copy.py fills the disk under it alone",
    ),
    (CARRY_MODULE, "copy_open_file"): Site(
        {"shutil.copyfileobj": 1},
        "the one copy of an open file into a new file of a folder reached by descriptor, whole or not at all",
        ("apply-collection",),
    ),
    (CARRY_MODULE, "_bring_folder"): Site(
        {".copy_tree_in": 1, ".link_tree_in": 1}, "a run's folder the rows of a copy name, into its account",
        RUNS_FOLDERS_CASES,
    ),
    (CARRY_MODULE, "_second_name"): Site(
        {"os.link": 1}, "a second name of a collection's index, kept while a copy replaces it", SECOND_NAME,
    ),
    (CARRY_MODULE, "_fix_file"): Site(
        {".copy_in": 1}, "a file publishing kept, made a fixed copy at a start", AT_A_START,
    ),
    (CARRY_MODULE, "_point_at"): Site(
        {".link_in": 1}, "an account's name of a file publishing kept, pointed at its fixed copy at a start",
        AT_A_START,
    ),
    (CARRY_MODULE, "from_catalog"): Site(
        {"carry.into_account": 1}, "what an add's rows need, from what publishing kept for the entry",
        "second names of what publishing kept, its fixed copies, which write none of their bytes; into_account's "
        "copies from an account are the runs' folders' cases",
    ),
}

#: The functions that copy a dataset's files through carry, or through
#: :data:`HELPERS`, alone.
CALLERS = {
    ("datasets/application/editor_requests.py", "_copy"): Site(
        {"carry.copy_folder": 1, "carry.into_account": 1},
        "an owner's Apply of a folder: the asker's dataset, and what its rows need, into her account",
        ("apply-folder", "apply-folder-runs-folders"),
    ),
    ("datasets/application/editor_requests.py", "_copy_file"): Site(
        {"carry.copy_open_file": 1}, "an owner's Apply of a collection: a file of the asker's media cache",
        ("apply-collection",),
    ),
    ("datasets/application/mutations.py", "CatalogMutations._install_imported_path"): Site(
        {"text_encoding.transcode_file_to_utf8": 1}, "an uploaded text file, as UTF-8, for its import", IMPORT,
    ),
    ("datasets/install/copy.py", "stage_computed_copy"): Site(
        {"carry.copy_folder": 1, "copy._link_written_once": 1},
        "a saved output's copy, for Save a copy, a Duplicate and a scenario drop", SAVED_OUTPUT_CASES,
    ),
    ("datasets/install/installer.py", "install_dataset_from_catalog"): Site(
        {"carry.copy_folder": 1, "carry.copy_file": 1, "carry.from_catalog": 1},
        "an entry of the shared catalog, into an account: an add, and the publisher's own copy an unpublish keeps",
        ("add", "unpublish"),
    ),
    ("projects/services.py", "_copy_saved_outputs"): Site(
        {"carry.into_account": 1}, "what the rows of a copy's saved outputs need, into the copy's account",
        ("save-a-copy-another-account-runs-folders",),
    ),
}

#: Every other function that copies a dataset's files, and why it stays
#: outside carry.
ALLOWED = {
    ("datasets/application/mutations.py", "CatalogMutations.publish_dataset"): Site(
        {"replace_manifest": 1, "carry.publish": 1},
        "a publish's manifest and what its rows need, in its one try, which puts the entry back and says why",
        ("publish-runs-folders",),
    ),
    ("datasets/application/mutations.py", "_publish_data"): Site(
        {"shutil.copy2": 2, "installer.copy_decode_sidecar": 1},
        "a publish's data file and a bundle's parts, in publish_dataset's one try, which puts the entry back and "
        "answers in carry.files_not_copied's words",
        ("publish", "publish-again"),
    ),
    ("datasets/application/mutations.py", "_set_aside"): Site(
        {"os.link": 1}, "a second name of a published entry's manifest, kept while a publish writes, in the same try",
        SECOND_NAME,
    ),
    ("datasets/install/installer.py", "_link_or_copy"): Site(
        {"os.link": 1, "shutil.copy2": 1},
        "a node's output or a bundle's part in its own account's store, and, through copy._link_written_once, the "
        "copy of a file carry.copy_folder runs for a saved output's copy",
        "a second name where the store's filesystem holds the file, as every test's does, which writes none of "
        "its bytes; a copy only where it does not",
    ),
    ("datasets/install/installer.py", "copy_decode_sidecar"): Site(
        {"shutil.copy2": 1},
        "a decode sidecar beside its data file: a node's output in its own account's store, and a publish's in "
        "publish_dataset's one try",
        "copied after its data file, whose copy a full disk fails first (publish, publish-again)",
    ),
    ("datasets/install/installer.py", "install_computed_file"): Site(
        {"write_manifest": 1}, "the manifest of a node's output, in its own account's store", NODE_OUTPUT,
    ),
    ("datasets/install/installer.py", "install_computed_file_for_node"): Site(
        {"installer._link_or_copy": 1, "replace_manifest": 1},
        "a node's output and its manifest, in its own account's store", NODE_OUTPUT,
    ),
    ("datasets/install/installer.py", "keep_installed_output"): Site(
        {"replace_manifest": 1}, "the manifest of a node's output kept, in its own account's store", NODE_OUTPUT,
    ),
    ("datasets/install/installer.py", "update_collection"): Site(
        {"replace_manifest": 1}, "the manifest of a collection, in its own account's store", NODE_OUTPUT,
    ),
    ("datasets/install/installer.py", "install_imported_path._place"): Site(
        {"shutil.copyfile": 1}, "an import's file, into the importing account's own store", IMPORT,
    ),
    ("datasets/install/installer.py", "_install_imported"): Site(
        {"write_manifest": 1}, "the manifest of an import, in the importing account's own store", IMPORT,
    ),
    ("datasets/install/copy.py", "_link_written_once"): Site(
        {"shutil.copy2": 1, "installer._link_or_copy": 1},
        "the copy of a file carry.copy_folder runs for a saved output's copy, whose failure copy_folder says",
        SAVED_OUTPUT_CASES,
    ),
    ("datasets/install/bundle.py", "install_computed_bundle_for_node"): Site(
        {"installer._link_or_copy": 1, "replace_manifest": 1},
        "a bundle's parts and its manifest, a node's output in its own account's store", NODE_OUTPUT,
    ),
    ("datasets/install/bundle_zip.py", "install.place"): Site(
        {"shutil.move": 1}, "a bundle's parts, from the folder its zip is read into, into a node's output",
        NODE_OUTPUT,
    ),
    ("datasets/infrastructure/left_out_files.py", "_copy_folder"): Site(
        {"shutil.copyfile": 1},
        "a shipped dataset's file the pip package leaves out, into the catalog's folder once fetched, which an add "
        "then copies through carry",
        "a fetch on first use, which no test's Data Catalog needs: it says why itself (LeftOutFileUnavailable)",
    ),
    ("datasets/infrastructure/text_encoding.py", "transcode_file_to_utf8"): Site(
        {"shutil.copyfile": 1}, "an uploaded text file, as UTF-8, for its import", IMPORT,
    ),
    ("projects/services.py", "reconcile_guest_projects"): Site(
        {"shutil.move": 1}, "a guest's dataflow, from where an older Curio kept it, at a start", AT_A_START,
    ),
}

#: The copies of what is not a dataset's files.
ELSEWHERE = {
    ("agents/repositories/publications.py", "SharedCatalog.publish_from_dir"): Site(
        {"shutil.copytree": 1}, "an agent or a skill, into the shared catalog it is published to", NOT_A_DATASET,
    ),
    ("collaboration/history.py", "copy_history"): Site(
        {"shutil.copytree": 1}, "a dataflow's history, into its copy", NOT_A_DATASET,
    ),
    ("discovery/application/gtfs.py", "_as_utf8"): Site(
        {"text_encoding.transcode_file_to_utf8": 1}, "a GTFS feed's text file, as UTF-8, read for its add",
        NOT_A_DATASET,
    ),
    ("discovery/application/media.py", "_link_secret"): Site(
        {"os.link": 1}, "the key media links are signed with, made whole beside its place and linked into it",
        NOT_A_DATASET,
    ),
    ("discovery/application/service_acquire.py", "ServiceAcquire._add_images"): Site(
        {".move_in": 1}, "a service's images, downloaded and moved into the account's media cache", NOT_A_DATASET,
    ),
    ("discovery/application/storage_acquire.py", "StorageAcquire._stage_for_combine"): Site(
        {"text_encoding.transcode_file_to_utf8": 1}, "a source's text file, as UTF-8, read for its add",
        NOT_A_DATASET,
    ),
    ("packages/application/model_downloads.py", "install_downloaded_model"): Site(
        {"shutil.move": 1}, "a model downloaded from the Discovery Catalog, into its package", NOT_A_DATASET,
    ),
    ("packages/application/seeding.py", "_swap_in_package"): Site(
        {"shutil.copytree": 1}, "a shipped package, into the Node Catalog", NOT_A_DATASET,
    ),
    ("packages/builder/factory.py", "_add_file_entry"): Site(
        {"shutil.copyfileobj": 1}, "a package's file, into the zip the builder writes", NOT_A_DATASET,
    ),
    ("packages/domain/model_fetch.py", "link_into_place"): Site(
        {"os.link": 1}, "a model's file once fetched, into its place", NOT_A_DATASET,
    ),
    ("packages/repositories/archive.py", "load_package_manifest_from_dir"): Site(
        {"shutil.copyfile": 1}, "a package's manifest, into a folder of its own to be read", NOT_A_DATASET,
    ),
    ("packages/repositories/catalog_dir.py", "publish_package_archive_to_catalog_dir"): Site(
        {"shutil.move": 1}, "a package's archive, into the Node Catalog", NOT_A_DATASET,
    ),
    ("packages/repositories/staging.py", "stage_artifact"): Site(
        {"shutil.copyfile": 1}, "an uploaded package's file, into its staging", NOT_A_DATASET,
    ),
    ("reads.py", "_read_here"): Site(
        {"shutil.copyfileobj": 1}, "the file a read made, into the file its caller asked for", NOT_A_DATASET,
    ),
}

#: Each form of a reference the scan finds, in a function ``f`` of carry's
#: module (:data:`CARRY_MODULE`).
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
    "path-hardlink-to": "def f(path, target):\n    path.hardlink_to(target)\n",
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
    "manifest-replaced": (
        "from utk_curio.backend.app.datasets.domain.manifest import replace_manifest\n\n"
        "def f(manifest, folder):\n    replace_manifest(manifest, folder)\n"
    ),
    "imported-from-a-module-that-imports-it": (
        "from utk_curio.backend.app.datasets.install.installer import write_manifest as write\n\n"
        "def f(manifest, folder):\n    write(manifest, folder)\n"
    ),
    "carry": (
        "from utk_curio.backend.app.datasets.install import carry\n\n"
        "def f(a, b):\n    carry.copy_folder(a, b, 'name')\n"
    ),
    "carry-from-import": (
        "from utk_curio.backend.app.datasets.install.carry import into_account\n\n"
        "def f(source, key, folders):\n    into_account(source, key, folders)\n"
    ),
    "own-name": "def publish(key, entry):\n    pass\n\ndef f(key, entry):\n    publish(key, entry)\n",
    "helper": (
        "from utk_curio.backend.app.datasets.infrastructure.text_encoding import transcode_file_to_utf8\n\n"
        "def f(a, b):\n    transcode_file_to_utf8(a, b)\n"
    ),
    "helper-passed-on": (
        "from utk_curio.backend.app.datasets.install import copy\n\n"
        "def f(a, b, copier):\n    copier(a, b, copy_function=copy._link_written_once)\n"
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
    "carry-words": (
        "from utk_curio.backend.app.datasets.install import carry\n\n"
        "def f(name):\n    return carry.files_not_copied(name)\n"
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


def _imports(nodes, package: str) -> dict[str, set[str]]:
    """What each name the imports among *nodes*, in a module of *package*,
    bind stands for, by its full name."""
    bound: dict[str, set[str]] = {}
    for node in nodes:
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


def _imported_as_it_loads(tree: ast.Module) -> list[ast.AST]:
    """The imports *tree*'s module makes as it is imported: in its body, an
    ``if`` or a ``try`` among it, not in a function or a class."""
    found: list[ast.AST] = []
    todo: list[ast.AST] = list(tree.body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found.append(node)
        elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            todo.extend(ast.iter_child_nodes(node))
    return found


def _modules() -> list[str]:
    """Each module of :data:`APP`, by its path in it."""
    return sorted(path.relative_to(APP).as_posix() for path in APP.rglob("*.py"))


@functools.lru_cache(maxsize=None)
def _trees() -> dict[str, ast.Module]:
    """Each module of :data:`APP`, parsed, by its path in it."""
    return {module: ast.parse((APP / module).read_text(encoding="utf-8")) for module in _modules()}


@functools.lru_cache(maxsize=None)
def _exports() -> dict[str, dict[str, set[str]]]:
    """What each name a module of :data:`APP` imports as it loads stands for,
    by the module's dotted name: what another module imports from it by that
    name."""
    return {_dotted(module): _imports(_imported_as_it_loads(tree), _package(module))
            for module, tree in _trees().items()}


def _followed(name: str, seen: frozenset = frozenset()) -> set[str]:
    """The full names *name* stands for once the import that gives its module
    that name is followed: ``...install.installer.write_manifest`` is
    ``...domain.manifest.write_manifest``, which the installer imports."""
    module, _, attr = name.rpartition(".")
    targets = _exports().get(module, {}).get(attr)
    if not targets or name in seen:
        return {name}
    return set().union(*(_followed(target, seen | {name}) for target in targets))


def _qualified(node: ast.AST, bound: dict[str, set[str]], own: dict[str, str]) -> set[str]:
    """The full names *node*, a name or an attribute, stands for, by the
    imports of its module (*bound*) and the functions and classes it defines
    (*own*)."""
    if isinstance(node, ast.Name):
        names = set(bound.get(node.id, set()))
        if node.id in own and node.id not in bound:
            names.add(own[node.id])
        if node.id in ("os", "shutil"):
            names.add(node.id)
        return set().union(*(_followed(name) for name in names))
    if isinstance(node, ast.Attribute):
        return set().union(*(_followed(f"{name}.{node.attr}") for name in _qualified(node.value, bound, own)))
    return set()


def _copies(node: ast.AST, bound: dict[str, set[str]], own: dict[str, str]) -> list[str]:
    """What copies files that *node* refers to, by the names the scan counts."""
    if not isinstance(node, (ast.Name, ast.Attribute)) or not isinstance(node.ctx, ast.Load):
        return []
    names = sorted(COPIES[name] for name in _qualified(node, bound, own) if name in COPIES)
    if isinstance(node, ast.Attribute) and node.attr in METHODS:
        names.append(f".{node.attr}")
    return names


def _scan_tree(tree: ast.Module, module: str) -> dict[str, Counter]:
    """The references that copy files in each function of *tree*, the module
    *module* (a path in :data:`APP`), by the function's name with those it is
    nested in, ``<module>`` outside any."""
    bound = _imports(ast.walk(tree), _package(module))
    own = {node.name: f"{_dotted(module)}.{node.name}" for node in tree.body
           if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    found: dict[str, Counter] = {}

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
        for name in _copies(node, bound, own):
            found.setdefault(".".join(scope) or "<module>", Counter())[name] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, ())
    return found


def _scan(source: str, module: str) -> dict[str, Counter]:
    """:func:`_scan_tree` of *source*, read as the module *module*."""
    return _scan_tree(ast.parse(source), module)


def _found() -> dict[tuple[str, str], dict[str, int]]:
    """:func:`_scan_tree` of each module of :data:`APP`, by module and function."""
    return {
        (module, function): dict(holds)
        for module, tree in _trees().items()
        for function, holds in _scan_tree(tree, module).items()
    }


def _sites() -> dict[tuple[str, str], Site]:
    """Every function the lists name."""
    return {**CARRY, **CALLERS, **ALLOWED, **ELSEWHERE}


def _cases() -> set[str]:
    """The ids of the full-disk cases: of each action that copies a dataset's
    files, and of a scenario drop."""
    from utk_curio.backend.tests.test_datasets.test_published_derived_files import ACTIONS
    from utk_curio.backend.tests.test_scenario_catalog.test_copy_under_spec_lock import FULL_STORE_DROPS

    return {*ACTIONS, *FULL_STORE_DROPS}


@pytest.mark.parametrize("form", list(FORMS))
def test_the_scan_finds_each_form(form):
    found = _scan(FORMS[form], CARRY_MODULE)

    assert {function: sum(holds.values()) for function, holds in found.items()} == {"f": 1}


@pytest.mark.parametrize("form", list(NOT_COPIES))
def test_the_scan_leaves_out_what_copies_no_file(form):
    assert _scan(NOT_COPIES[form], CARRY_MODULE) == {}


def test_the_scan_reads_the_modules_of_each_folder_it_names():
    modules = _modules()
    folders = ("datasets", "projects", "scenario_catalog", "agents", "collaboration", "discovery", "packages")

    assert [folder for folder in folders if not any(module.startswith(f"{folder}/") for module in modules)] == []
    assert CARRY_MODULE in modules and "reads.py" in modules
    assert sorted(_trees()) == modules


def test_each_copy_of_a_datasets_files_sits_in_a_listed_function():
    found = _found()
    tables = (CARRY, CALLERS, ALLOWED, ELSEWHERE)
    listed = {where: site.holds for where, site in _sites().items()}

    assert len(listed) == sum(len(table) for table in tables), "a function two lists name"
    unlisted = sorted(f"{module}::{function} {holds}" for (module, function), holds in found.items()
                      if (module, function) not in listed)
    assert unlisted == [], f"copies outside carry that no entry lists: {unlisted}"
    differ = sorted(
        (f"{module}::{function}", found.get((module, function), {}), holds)
        for (module, function), holds in listed.items()
        if found.get((module, function), {}) != holds
    )
    assert differ == [], f"(function, references found, references listed): {differ}"


def test_each_listed_function_names_the_full_disk_cases_that_fail_its_write_or_why_none_does():
    cases = _cases()
    sites = _sites()

    unsaid = sorted(f"{module}::{function}" for (module, function), site in sites.items() if not site.cases)
    assert unsaid == [], f"functions that name no full-disk case and give no reason: {unsaid}"
    named = {case for site in sites.values() if isinstance(site.cases, tuple) for case in site.cases}
    assert sorted(named - cases) == [], f"ids no full-disk case has: {sorted(named - cases)}"
    assert sorted(cases - named) == [], f"full-disk cases no listed function names: {sorted(cases - named)}"

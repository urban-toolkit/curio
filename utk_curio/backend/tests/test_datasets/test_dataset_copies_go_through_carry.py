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

A listed function says why its copy fails, but its callers decide what the
account is told. So the lever (:func:`_lever`) follows the callers of each
function of :data:`CALLERS` and :data:`ALLOWED`, its starts, through every
module of :data:`APP` to a fixpoint, up to a route, a socket's handler or a
request's hook, whose callers are Flask's. It counts a call, a method's call
and a function passed on as a value. A function it reaches catches the
copy's error where a handler around the call names one of :data:`CATCHES`,
or nothing, and its last statement raises nothing, or a ``suppress`` names
one; it loops where the call is in a loop's body or a comprehension. Each
that catches or loops is listed in :data:`REACHED`, with the starts whose
error it meets there, what it does with the error, and the full-disk cases
that prove what the account is told, or why none does: a new one fails the
lever, and so does a listed one that no longer catches or loops.

The lever reads the code and runs none of it. A method's call is followed
to the classes its value may be of: ``self`` and ``cls``, a class's name, a
constructor's call, a call of a module's function whose annotation or
``return`` names a class, a parameter's annotation, a name a function or a
module binds to one of those, imported from that module or named on it, and
an attribute of ``self`` a class annotates or sets from one of those, or of
any of those values; a value ``threading`` makes has no method of the
backend's. A function a constructor's keyword hands a class that keeps it as
an attribute of ``self`` is called where the class calls that attribute; any
other function passed on is called where it is passed. Any other value is
one whose class the lever cannot tell, but a literal and a name of a module,
a class or a function of :data:`APP`, or of what is outside it: a value a
method returns, an attribute of a subscript or of a call's result among
them. A method named on such a value is followed nowhere: each such name of
a method that passes the copy's error on is listed in :data:`UNRESOLVED`,
with why that value's is none of them, and a new one fails the lever. A call
by a name held in a string (``getattr``, or a module ``importlib`` loads) is
not followed, nor a name a star import binds, nor a handler that names an
error by another name than those of :data:`CATCHES`; a decorator, or a
context manager but ``suppress``, is read as passing the error on, and a
function a name binds outside a ``try`` is called where it is bound; and no
module refers, as it loads, to a function that passes the copy's error on.

So the lever follows calls by name, methods and values passed on, through
the modules of :data:`APP`, up to the routes, sockets' handlers and
requests' hooks, and up to the functions no module there calls, such as
those the server calls as it starts; and not ``getattr``, ``importlib`` or
star imports.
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
        "an entry of the shared catalog, into an account: an add (an owner's Apply of a shared dataset, a layer "
        "group's, an Add to all projects), the datasets an open's or a create's dataflow names, and the publisher's "
        "own copy an unpublish keeps",
        ("add", "apply-shared", "add-layer-group", "add-to-all-projects", "open-a-dataflow", "create-with-defaults",
         "unpublish"),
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


class Reached(NamedTuple):
    """A function the copy's error reaches (:func:`_lever`) that catches it
    and goes on, or runs the copy once per item: what the lever finds it
    does, the starts whose error it meets there (:func:`_short`), what it
    does with the error, and the ids of the full-disk cases that prove what
    the account is told, or why none does."""

    finds: str
    meets: tuple[str, ...]
    why: str
    cases: tuple[str, ...] | str


#: Why no full-disk case fails what a function the lever reaches does.
DOWNLOAD = "a source's download, into the account's own store: no copy of a dataset's files"
FETCH = ("a fetch on first use of a shipped file the pip package leaves out, which no test's catalog leaves out: it "
         "says why itself (LeftOutFileUnavailable)")

#: The starts an add of a dataset meets: an entry of the shared catalog's
#: copy, or a node's output's.
ADDS = ("bundle.install_computed_bundle_for_node", "installer.install_computed_file",
        "installer.install_computed_file_for_node", "installer.install_dataset_from_catalog")
#: The starts an import meets.
IMPORTS = ("installer._install_imported", "mutations.CatalogMutations._install_imported_path")
#: The start a fetch on first use meets.
FETCHES = ("left_out_files._copy_folder",)

#: Each function the copy's error reaches that catches it and goes on, or
#: runs the copy once per item.
REACHED = {
    ("agents/application/proposals/acquire.py", "_add_to_the_dataflow"): Reached(
        "catches, loops", ADDS,
        "an agent's pick: each picked dataset added to the dataflow on its own, each refused one returned with its "
        "error",
        "an add (case add), each refused one said in its error's words by the pick: test_finder_follow_ups.py's "
        "test_a_download_that_landed_but_could_not_join_the_dataflow_says_so",
    ),
    ("datasets/application/auto_install.py", "auto_install_node_output"): Reached(
        "catches", ("bundle.install_computed_bundle_for_node", "installer.install_computed_file_for_node"),
        "a node's output kept as its play ends", NODE_OUTPUT,
    ),
    ("datasets/application/editor_requests.py", "_copy_cached_files"): Reached(
        "loops", ("editor_requests._copy_file",),
        "an owner's Apply of a collection: each file of the asker's media cache, all taken back when one fails",
        ("apply-collection",),
    ),
    ("datasets/application/editor_requests.py", "apply"): Reached(
        "loops", ("editor_requests._copy",),
        "an owner's Apply: each folder of the asker's dataset, all taken back when one fails",
        ("apply-folder", "apply-folder-runs-folders"),
    ),
    ("datasets/application/listing.py", "CatalogListing._preview_layer_group"): Reached(
        "loops", FETCHES, "a layer group's preview, a member at a time", FETCH,
    ),
    ("datasets/application/listing.py", "CatalogListing.resolve_execution_paths.resolve"): Reached(
        "catches", FETCHES, "the path a run reads each dataset at, one it cannot have left out and said", FETCH,
    ),
    ("datasets/application/mutations.py", "CatalogMutations._import_gpkg_layers"): Reached(
        "loops", ("installer._install_imported",), "an import of a GeoPackage, a dataset per layer", IMPORT,
    ),
    ("datasets/application/mutations.py", "CatalogMutations._import_osm_pbf_layers"): Reached(
        "loops", ("installer._install_imported",), "an import of an OpenStreetMap extract, a dataset per layer", IMPORT,
    ),
    ("datasets/application/mutations.py", "CatalogMutations._install_layer_group"): Reached(
        "loops", ADDS,
        "an add of a layer group, a member at a time: when one fails, the refs the add added and the folders its "
        "copies made where the store held none taken back",
        ("add-layer-group",),
    ),
    ("datasets/application/mutations.py", "CatalogMutations._list_collections_named"): Reached(
        "catches, loops", ADDS, "the collections a dataset's rows name, listed with it in the dataflow",
        "the collections her store holds and the shared catalog does not (carry.held, carry.collections_named), "
        "which an add lists in the dataflow and copies nothing of",
    ),
    ("datasets/application/mutations.py", "CatalogMutations.delete_dataset"): Reached(
        "catches", ("installer.install_dataset_from_catalog",),
        "a delete: an unpublish that could not keep the publisher's copy, which the delete removes next, "
        "unpublishes again with none",
        "a delete keeps no copy: test_delete_ownership.py's "
        "test_a_delete_whose_unpublish_cannot_copy_removes_the_entry_and_her_folder",
    ),
    ("datasets/application/mutations.py", "CatalogMutations.install_dataset_to_defaults"): Reached(
        "catches, loops", ADDS,
        "an Add to all projects: the dataset added to each of the account's dataflows, the answer naming each one "
        "it could not be added to, with why",
        ("add-to-all-projects",),
    ),
    ("datasets/application/mutations.py", "CatalogMutations.publish_dataset"): Reached(
        "catches", ("installer.install_dataset_from_catalog",),
        "a publish under a new id: the publisher's copy of the entry under it, once the entry is published, its "
        "failure dropped unsaid",
        "the publish is done by then, and an unpublish later makes her copy whole first or refuses (case unpublish)",
    ),
    ("datasets/install/bundle.py", "install_computed_bundle_for_node"): Reached(
        "loops", ("installer._link_or_copy",), "a bundle's parts, a node's output in its own account's store",
        NODE_OUTPUT,
    ),
    ("datasets/seed.py", "_install_missing"): Reached(
        "catches, loops", ("installer.install_dataset_from_catalog",),
        "each dataset an open's dataflow names, and at a start each the examples name, copied into the account: one "
        "not copied is left out, and its words kept for the open's answer",
        ("open-a-dataflow",),
    ),
    ("discovery/application/acquire.py", "DiscoveryAcquire._add_feed"): Reached(
        "loops", ("mutations.CatalogMutations._install_imported_path",), "a GTFS feed's download, a dataset per table",
        DOWNLOAD,
    ),
    ("discovery/application/gtfs.py", "convert"): Reached(
        "loops", ("text_encoding.transcode_file_to_utf8",), "a GTFS feed's tables, each read as UTF-8", DOWNLOAD,
    ),
    ("discovery/application/service_acquire.py", "ServiceAcquire.acquire"): Reached(
        "loops", IMPORTS, "a service's download, a dataset per answer", DOWNLOAD,
    ),
    ("discovery/service.py", "DiscoveryService.start_acquire._run"): Reached(
        "catches", (*IMPORTS, "text_encoding.transcode_file_to_utf8"),
        "a download's job, which ends failed in its error's words", DOWNLOAD,
    ),
    ("discovery/service.py", "DiscoveryService.start_cache._run"): Reached(
        "catches", ("installer.update_collection",), "a Cache files job, which ends failed in its error's words",
        DOWNLOAD,
    ),
    ("packages/application/factory_install.py", "model_source_for_draft"): Reached(
        "loops", FETCHES, "the model a new package's node loads", FETCH,
    ),
    ("packages/application/model_packages.py", "_fetched"): Reached(
        "loops", FETCHES, "the weights of a model the pip package leaves out", FETCH,
    ),
    ("packages/application/model_packages.py", "_resolve_models"): Reached(
        "catches, loops", FETCHES, "the models a node's code names", FETCH,
    ),
    ("projects/services.py", "_auto_install_computed_outputs"): Reached(
        "catches, loops",
        ("bundle.install_computed_bundle_for_node", "installer.install_computed_file_for_node",
         "installer.keep_installed_output"),
        "a save's outputs, each kept in its own account's store", NODE_OUTPUT,
    ),
    ("projects/services.py", "_copy_saved_outputs"): Reached(
        "catches, loops", ("copy.stage_computed_copy",),
        "a copy's saved outputs, each staged, then placed: one whose source cannot be read is left out and logged; "
        "those placed are taken back when one cannot be copied",
        ("save-a-copy-own-account", "save-a-copy-another-account", "duplicate"),
    ),
    ("projects/services.py", "_seed_dataset_defaults"): Reached(
        "catches, loops", ADDS,
        "a create's datasets the account adds to all its dataflows, each added on its own: one not copied is left "
        "out, and its words kept for the create's answer",
        ("create-with-defaults",),
    ),
    ("projects/services.py", "duplicate_project"): Reached(
        "catches", ("services._copy_saved_outputs",),
        "a Duplicate, made without its outputs when their files cannot be copied, its answer saying why",
        ("duplicate",),
    ),
    ("projects/services.py", "save_project"): Reached(
        "catches", ("services._copy_saved_outputs",),
        "Save a copy, made without its outputs when their files cannot be copied, its answer saying why",
        ("save-a-copy-own-account", "save-a-copy-another-account"),
    ),
    ("scenario_catalog/infrastructure/projects.py", "copy_outputs"): Reached(
        "loops", ("copy.stage_computed_copy",),
        "a scenario drop: each saved output staged, then placed, those placed taken back when one cannot be",
        ("scenario-drop",),
    ),
}


class Unresolved(NamedTuple):
    """The methods that pass the copy's error on that a function names on a
    value whose class the lever cannot tell, and why that value's is none
    of theirs."""

    names: tuple[str, ...]
    why: str


#: Each function that names a method that passes the copy's error on, on a
#: value whose class the lever cannot tell.
UNRESOLVED = {
    ("agents/application/proposals/cards.py", "_draft_card_payload"): Unresolved(
        ("preview",), "result.preview, a field of a package build's result read as a value, which calls nothing",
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


def _exports_of(trees: dict[str, ast.Module]) -> dict[str, dict[str, set[str]]]:
    """What each name a module of *trees*, modules by their paths in
    :data:`APP`, imports as it loads stands for, by the module's dotted name:
    what another module imports from it by that name."""
    return {_dotted(module): _imports(_imported_as_it_loads(tree), _package(module))
            for module, tree in trees.items()}


@functools.lru_cache(maxsize=None)
def _exports() -> dict[str, dict[str, set[str]]]:
    """:func:`_exports_of` each module of :data:`APP`."""
    return _exports_of(_trees())


def _followed(name: str, seen: frozenset = frozenset(), exports=None) -> set[str]:
    """The full names *name* stands for once the import that gives its module
    that name is followed: ``...install.installer.write_manifest`` is
    ``...domain.manifest.write_manifest``, which the installer imports. The
    imports are those of :data:`APP` (:func:`_exports`), or *exports*."""
    exports = _exports() if exports is None else exports
    module, _, attr = name.rpartition(".")
    targets = exports.get(module, {}).get(attr)
    if not targets or name in seen:
        return {name}
    return set().union(*(_followed(target, seen | {name}, exports) for target in targets))


def _qualified(node: ast.AST, bound: dict[str, set[str]], own: dict[str, str], exports=None) -> set[str]:
    """The full names *node*, a name or an attribute, stands for, by the
    imports of its module (*bound*) and the functions and classes it defines
    (*own*), each import followed through the modules of :data:`APP`, or
    those *exports* gives (:func:`_followed`)."""
    if isinstance(node, ast.Name):
        names = set(bound.get(node.id, set()))
        if node.id in own and node.id not in bound:
            names.add(own[node.id])
        if node.id in ("os", "shutil"):
            names.add(node.id)
        return set().union(*(_followed(name, exports=exports) for name in names))
    if isinstance(node, ast.Attribute):
        return set().union(*(_followed(f"{name}.{node.attr}", exports=exports)
                             for name in _qualified(node.value, bound, own, exports)))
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


def _case_problems(tables, cases: set[str]) -> list[str]:
    """What is wrong with the full-disk cases *tables*, each a dict of
    entries with ``cases``, name, of the ids *cases*: an entry that names no
    case and gives no reason, an id no case has, and a case no entry names."""
    entries = [(where, entry) for table in tables for where, entry in table.items()]
    problems = [f"names no full-disk case and gives no reason: {module}::{function}"
                for (module, function), entry in entries if not entry.cases]
    named = {case for _where, entry in entries if isinstance(entry.cases, tuple) for case in entry.cases}
    problems += [f"an id no full-disk case has: {case}" for case in sorted(named - cases)]
    problems += [f"a full-disk case no entry names: {case}" for case in sorted(cases - named)]
    return problems


# -- The lever: the callers the copy's error reaches -------------------------------
#
# A listed function says why its copy fails, but its callers decide what the
# account is told. So the scan follows the callers of each function of
# CALLERS and ALLOWED, the starts, to a fixpoint over APP, and stops at a
# route, a socket's handler or a request's hook, whose callers are Flask's.
# Each function reached that catches the copy's error, or runs the copy once
# per item, is listed in REACHED with what it does with the error, and the
# full-disk cases that prove it or why none does.

#: The errors whose handler catches the copy's error, by their names: what
#: carry, the installer, the catalog and a scenario drop raise, their bases,
#: and ``shutil.Error``. A bare ``except`` catches too.
CATCHES = frozenset({"BaseException", "Exception", "OSError", "IOError", "EnvironmentError", "Error",
                     "DatasetCatalogError", "FilesNotCopied", "InstallerError", "CopyFailed"})

#: The decorators that make a function an entry, whose callers are Flask's:
#: a route, a socket's handler, a request's hook.
ENTRY_DECORATORS = frozenset({"route", "get", "post", "put", "delete", "patch", "on", "on_event", "before_request",
                              "after_request", "teardown_request", "before_app_request", "errorhandler"})

#: The methods Python calls itself, which a reference to their class reaches.
DUNDERS = frozenset({"__init__", "__post_init__", "__new__", "__enter__", "__exit__", "__call__"})

#: The modules a call of which makes a value whose methods are not the
#: backend's: ``threading``'s locks, semaphores and threads.
OUTSIDE_MODULES = frozenset({"threading"})

#: The class of a value :data:`OUTSIDE_MODULES` make, among the classes the
#: lever tells.
OUTSIDE = "<outside>"


def _scopes(tree: ast.Module) -> dict[tuple[str, ...], ast.AST]:
    """Each function and class *tree* defines, by its name with those it is
    nested in."""
    found: dict[tuple[str, ...], ast.AST] = {}

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found[(*scope, child.name)] = child
                visit(child, (*scope, child.name))
            else:
                visit(child, scope)

    visit(tree, ())
    return found


def _is_entry(node: ast.AST) -> bool:
    """Whether the function *node* is a route, a socket's handler or a
    request's hook (:data:`ENTRY_DECORATORS`)."""
    for decorator in getattr(node, "decorator_list", []):
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute) and target.attr in ENTRY_DECORATORS:
            return True
    return False


def _error_names(nodes) -> set[str]:
    """The names *nodes*, errors as a handler or ``suppress`` names them, give."""
    return {node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "") for node in nodes}


def _catches(handler: ast.ExceptHandler) -> bool:
    """Whether *handler* catches the copy's error and goes on: it names one
    of :data:`CATCHES`, or nothing, and its last statement raises nothing."""
    if handler.type is not None:
        named = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        if not _error_names(named) & CATCHES:
            return False
    return not (handler.body and isinstance(handler.body[-1], ast.Raise))


def _suppresses(item: ast.withitem) -> bool:
    """Whether the ``with`` item *item* is a ``suppress`` of one of
    :data:`CATCHES`."""
    call = item.context_expr
    if not isinstance(call, ast.Call):
        return False
    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
    return name == "suppress" and bool(_error_names(call.args) & CATCHES)


def _own_nodes(function: ast.AST):
    """The nodes of *function*, but those of the functions and classes it
    defines."""
    todo = list(ast.iter_child_nodes(function))
    while todo:
        node = todo.pop()
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node
            todo.extend(ast.iter_child_nodes(node))


class _Program:
    """What the lever reads of *trees*, modules by their paths in
    :data:`APP`: each module's functions and classes, the names its imports
    bind, each class's bases, and the classes of the values it can tell: a
    function's annotated parameter, a name a function or a module binds to a
    constructor's call or to the call of a function that returns a class's
    value, by its annotation or a ``return`` of a constructor's call, such a
    name of a module imported from it or named on it, an attribute of
    ``self`` a class annotates or sets from such a call or from such a name of
    its method, and an attribute of any of those."""

    def __init__(self, trees: dict[str, ast.Module]):
        # What the program's own modules import as they load, which its
        # names are followed through, and each module by its dotted name.
        self.exports = _exports_of(trees)
        self.modules = {_dotted(module): module for module in trees}
        self.defs = {module: _scopes(tree) for module, tree in trees.items()}
        self.names = {
            module: (_imports(ast.walk(tree), _package(module)),
                     {node.name: f"{_dotted(module)}.{node.name}" for node in tree.body
                      if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))})
            for module, tree in trees.items()
        }
        self.classes = {f"{_dotted(module)}.{'.'.join(scope)}": (module, scope)
                        for module, found in self.defs.items()
                        for scope, node in found.items() if isinstance(node, ast.ClassDef)}
        self.bases: dict[str, set[str]] = {name: set() for name in self.classes}
        self.subs: dict[str, set[str]] = {name: set() for name in self.classes}
        for name, (module, scope) in self.classes.items():
            bound, own = self.names[module]
            for base in self.defs[module][scope].bases:
                for found in self._qualified(base, bound, own) & set(self.classes):
                    self.bases[name].add(found)
                    self.subs[found].add(name)
        # Each function by its full name: a module's own, and a class's
        # method by its class's; a class's name reaches its Python methods.
        self.functions: dict[str, set[tuple[str, str]]] = {}
        self.nested: dict[tuple[str, tuple[str, ...]], dict[str, tuple[str, str]]] = {}
        self.method_names: set[str] = set()
        for module, found in self.defs.items():
            for scope, node in found.items():
                if isinstance(node, ast.ClassDef):
                    continue
                where = (module, ".".join(scope))
                owner = found.get(scope[:-1])
                if len(scope) == 1 or isinstance(owner, ast.ClassDef):
                    self.functions.setdefault(f"{_dotted(module)}.{'.'.join(scope)}", set()).add(where)
                    if isinstance(owner, ast.ClassDef):
                        self.method_names.add(scope[-1])
                else:
                    self.nested.setdefault((module, scope[:-1]), {})[scope[-1]] = where
        for name in self.classes:
            for dunder in DUNDERS:
                self.functions.setdefault(name, set()).update(self.methods_named(self.ancestors(name), dunder))
        self.returns: dict[str, set[str]] = {}
        for module, found in self.defs.items():
            bound, own = self.names[module]
            for scope, node in found.items():
                if len(scope) == 1 and not isinstance(node, ast.ClassDef):
                    made = self._classes_in(node.returns, bound, own)
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Call):
                            made |= self._classes_in(sub.value, bound, own)
                    self.returns[f"{_dotted(module)}.{scope[0]}"] = made
        # A function's names first, which a class's ``self.x = name`` reads.
        self.local_types: dict[tuple[str, tuple[str, ...]], dict[str, set[str]]] = {}
        self.local_values: dict[tuple[str, tuple[str, ...]], dict[str, list[ast.AST]]] = {}
        self.module_types: dict[str, dict[str, set[str]]] = {module: {} for module in trees}
        for module, found in self.defs.items():
            bound, own = self.names[module]
            for scope, node in found.items():
                if not isinstance(node, ast.ClassDef):
                    self._read_function(node, self.local_types.setdefault((module, scope), {}),
                                        self.local_values.setdefault((module, scope), {}), bound, own)
            self._read_names(trees[module].body, self.module_types[module], bound, own)
        self.attr_types: dict[str, dict[str, set[str]]] = {name: {} for name in self.classes}
        for module, found in self.defs.items():
            bound, own = self.names[module]
            for scope, node in found.items():
                if isinstance(node, ast.ClassDef):
                    self._read_class(module, scope, node, self.attr_types[f"{_dotted(module)}.{'.'.join(scope)}"],
                                     bound, own)
        # The functions a class keeps to call later: each keyword of its
        # ``__init__`` it keeps as an attribute of ``self``, by the keyword,
        # and the functions each construction in a function hands it.
        self.callbacks: dict[str, dict[str, str]] = {name: {} for name in self.classes}
        for name, (module, scope) in self.classes.items():
            init = self.defs[module].get((*scope, "__init__"))
            if isinstance(init, (ast.FunctionDef, ast.AsyncFunctionDef)):
                arguments = init.args
                keywords = {argument.arg for argument in [*arguments.args, *arguments.kwonlyargs]}
                for sub in ast.walk(init):
                    if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Name) and sub.value.id in keywords:
                        for target in sub.targets:
                            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
                                    and target.value.id == "self":
                                self.callbacks[name][sub.value.id] = target.attr
        self.bindings: dict[tuple[str, str], set[tuple[str, str]]] = {}
        handed = [(keyword.value, module, scope, holders)
                  for module, found in self.defs.items() for scope, node in found.items()
                  if not isinstance(node, ast.ClassDef)
                  for call in _own_nodes(node) for keyword, holders in self.kept(call, module)]
        grew = True
        while grew:
            grew = False
            for value, module, scope, holders in handed:
                functions = self.targets(value, module, scope)[0]
                for holder in holders:
                    if functions - self.bindings.get(holder, set()):
                        self.bindings.setdefault(holder, set()).update(functions)
                        grew = True

    def kept(self, call: ast.AST, module: str) -> list[tuple[ast.keyword, set[tuple[str, str]]]]:
        """The keywords of *call*, a construction of a class of :data:`APP`
        in *module*, whose values the class keeps to call later, a name or
        an attribute: each with the classes that keep it and their
        attributes."""
        if not isinstance(call, ast.Call):
            return []
        bound, own = self.names[module]
        classes = self._qualified(call.func, bound, own) & set(self.classes)
        found = []
        for keyword in call.keywords:
            holders = {(holder, self.callbacks[holder][keyword.arg])
                       for name in classes for holder in self.ancestors(name)
                       if keyword.arg in self.callbacks[holder]}
            if holders and isinstance(keyword.value, (ast.Name, ast.Attribute)):
                found.append((keyword, holders))
        return found

    def _qualified(self, node: ast.AST, bound, own) -> set[str]:
        return _qualified(node, bound, own, self.exports) if isinstance(node, (ast.Name, ast.Attribute)) else set()

    def _classes_in(self, node: ast.AST | None, bound, own) -> set[str]:
        """The classes of :data:`APP` an annotation or a constructor's call
        names, and :data:`OUTSIDE` for a name of :data:`OUTSIDE_MODULES`."""
        if isinstance(node, ast.Call):
            return self._classes_in(node.func, bound, own)
        if isinstance(node, (ast.Name, ast.Attribute)):
            names = self._qualified(node, bound, own)
            outside = bool(names) and all(name.split(".")[0] in OUTSIDE_MODULES for name in names)
            return (names & set(self.classes)) | ({OUTSIDE} if outside else set())
        if isinstance(node, ast.Subscript):
            parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            return set().union(*(self._classes_in(part, bound, own) for part in parts))
        if isinstance(node, ast.BinOp):
            return self._classes_in(node.left, bound, own) | self._classes_in(node.right, bound, own)
        return set()

    def _made_by(self, call: ast.AST, bound, own) -> set[str]:
        """The classes whose value *call* makes: a class's call, a call of a
        function that returns one, or of :data:`OUTSIDE_MODULES`."""
        if not isinstance(call, ast.Call):
            return set()
        names = self._qualified(call.func, bound, own)
        return self._classes_in(call, bound, own) | set().union(*(self.returns.get(name, set()) for name in names))

    def _read_names(self, body, types: dict[str, set[str]], bound, own) -> None:
        """The classes of the names *body*, a module's, binds itself."""
        for item in body:
            if isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        types.setdefault(target.id, set()).update(self._made_by(item.value, bound, own))
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                types.setdefault(item.target.id, set()).update(self._classes_in(item.annotation, bound, own))

    def _read_class(self, module: str, scope: tuple[str, ...], node: ast.ClassDef, types: dict[str, set[str]],
                    bound, own) -> None:
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                types.setdefault(item.target.id, set()).update(self._classes_in(item.annotation, bound, own))
        for method in node.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            names = self.local_types.get((module, (*scope, method.name)), {})
            for sub in ast.walk(method):
                if isinstance(sub, ast.Assign):
                    kinds = self._made_by(sub.value, bound, own)
                    if isinstance(sub.value, ast.Name):
                        kinds |= names.get(sub.value.id, set())
                    for target in sub.targets:
                        if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
                                and target.value.id == "self":
                            types.setdefault(target.attr, set()).update(kinds)
                elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Attribute) \
                        and isinstance(sub.target.value, ast.Name) and sub.target.value.id == "self":
                    types.setdefault(sub.target.attr, set()).update(self._classes_in(sub.annotation, bound, own))

    def _read_function(self, node: ast.AST, types: dict[str, set[str]], values: dict[str, list[ast.AST]],
                       bound, own) -> None:
        arguments = node.args
        for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]:
            types.setdefault(argument.arg, set()).update(self._classes_in(argument.annotation, bound, own))
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assign):
                for target in sub.targets:
                    if isinstance(target, ast.Name):
                        types.setdefault(target.id, set()).update(self._made_by(sub.value, bound, own))
                        if isinstance(sub.value, (ast.Name, ast.Attribute)):
                            values.setdefault(target.id, []).append(sub.value)
            elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
                types.setdefault(sub.target.id, set()).update(self._classes_in(sub.annotation, bound, own))
            elif isinstance(sub, ast.withitem) and isinstance(sub.optional_vars, ast.Name):
                types.setdefault(sub.optional_vars.id, set()).update(self._made_by(sub.context_expr, bound, own))

    def ancestors(self, name: str) -> set[str]:
        """The class *name* and every class it comes from."""
        return self._closure(name, self.bases)

    def family(self, name: str) -> set[str]:
        """The class *name*, every class it comes from and every class that
        comes from it: what a value of it may be, and where its methods are."""
        return self._closure(name, self.bases) | self._closure(name, self.subs)

    @staticmethod
    def _closure(name: str, way: dict[str, set[str]]) -> set[str]:
        seen, todo = set(), [name]
        while todo:
            found = todo.pop()
            if found not in seen:
                seen.add(found)
                todo.extend(way.get(found, ()))
        return seen

    def methods_named(self, classes, name: str) -> set[tuple[str, str]]:
        """The methods called *name* the classes *classes* define."""
        found = set()
        for class_name in set(classes) - {OUTSIDE}:
            module, scope = self.classes[class_name]
            node = self.defs[module].get((*scope, name))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.add((module, ".".join((*scope, name))))
        return found

    def own_class(self, module: str, scope: tuple[str, ...]) -> str | None:
        """The class whose method *scope* is in, or holds it."""
        for depth in range(len(scope), 0, -1):
            if isinstance(self.defs[module].get(scope[:depth]), ast.ClassDef):
                return f"{_dotted(module)}.{'.'.join(scope[:depth])}"
        return None

    def targets(self, node: ast.AST, module: str, scope: tuple[str, ...]) -> tuple[set, bool]:
        """The functions of *trees* that *node*, a name or an attribute read
        in *scope* of *module*, refers to, and whether it is a method's name
        on a value whose class the lever cannot tell."""
        if not (isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load)):
            return set(), False
        bound, own = self.names[module]
        found = set().union(*(self.functions.get(name, set()) for name in self._qualified(node, bound, own)))
        if isinstance(node, ast.Name):
            for depth in range(len(scope), -1, -1):
                nested = self.nested.get((module, scope[:depth]), {})
                if node.id in nested:
                    found.add(nested[node.id])
                    break
            return found, False
        receiver = node.value
        home = self.own_class(module, scope)
        if isinstance(receiver, ast.Name) and receiver.id == "self" and home:
            for holder in self.family(home):
                if node.attr in self.callbacks[holder].values():
                    found |= self.bindings.get((holder, node.attr), set())
        if node.attr not in self.method_names:
            return found, False
        if isinstance(receiver, ast.Call) and getattr(receiver.func, "id", None) == "super" and home:
            return found | self.methods_named(self.ancestors(home) - {home}, node.attr), False
        named = self._qualified(receiver, bound, own)
        if named & set(self.classes):
            classes = set().union(*(self.ancestors(name) for name in named & set(self.classes)))
            return found | self.methods_named(classes, node.attr), False
        classes = self.value_classes(receiver, module, scope)
        if classes:
            return found | self.methods_named(classes, node.attr), False
        # A literal, or a value whose every full name says what it is: any
        # other is one the lever cannot tell.
        literal = (ast.Constant, ast.JoinedStr, ast.Dict, ast.List, ast.Set, ast.Tuple)
        said = bool(named) and all(self._says_what_it_is(name) for name in named)
        return found, not (said or isinstance(receiver, literal))

    def _says_what_it_is(self, name: str) -> bool:
        """Whether the full name *name* says what its value is: a module, a
        class or a function of the program, or a name from outside
        :data:`APP`, whose values have no method of the backend's."""
        return (name in self.modules or name in self.classes or name in self.functions
                or not name.startswith(f"{PACKAGE}."))

    def _bound_elsewhere(self, node: ast.AST, bound, own) -> set[str]:
        """The classes of the value another module of the program binds by
        the name *node*, a name or an attribute, stands for: its own name of
        a constructor's call or of what :class:`_Program` reads as one."""
        found = set()
        for name in self._qualified(node, bound, own):
            home, _, attr = name.rpartition(".")
            if home in self.modules:
                found |= self.module_types[self.modules[home]].get(attr, set())
        return found

    def value_classes(self, node: ast.AST, module: str, scope: tuple[str, ...],
                      seen: frozenset = frozenset()) -> set[str]:
        """The classes the value *node*, read in *scope* of *module*, may be
        of, those that come from them among them, as far as the lever tells
        (:class:`_Program`); none when it cannot tell."""
        bound, own = self.names[module]
        home = self.own_class(module, scope)
        if isinstance(node, ast.Name):
            if node.id in ("self", "cls") and home:
                return self.family(home)
            for depth in range(len(scope), 0, -1):
                where = (module, scope[:depth])
                kinds = set(self.local_types.get(where, {}).get(node.id, set()))
                if (where, node.id) not in seen:
                    for value in self.local_values.get(where, {}).get(node.id, ()):
                        kinds |= self.value_classes(value, module, scope[:depth], seen | {(where, node.id)})
                if kinds:
                    return self._families(kinds)
            kinds = self.module_types[module].get(node.id, set())
            return self._families(kinds or self._bound_elsewhere(node, bound, own))
        if isinstance(node, ast.Call):
            return self._families(self._made_by(node, bound, own))
        if isinstance(node, ast.Attribute):
            kinds = self._bound_elsewhere(node, bound, own)
            if kinds:
                return self._families(kinds)
            owners = self.value_classes(node.value, module, scope, seen)
            kinds = set().union(*(self.attr_types.get(name, {}).get(node.attr, set())
                                  for owner in owners for name in self.ancestors(owner)))
            return self._families(kinds)
        return set()

    def _families(self, kinds) -> set[str]:
        return set().union(*(self.family(kind) for kind in kinds))


class _Graph(NamedTuple):
    """The references between the functions of a program: each function's,
    with whether a handler around it catches the copy's error and whether a
    loop runs it once per item; the references made as a module is imported
    or a class is made, outside any function; the methods each function
    names on a value whose class the lever cannot tell; the entries; and the
    methods, by their names."""

    edges: dict[tuple[str, str], set[tuple[tuple[str, str], bool, bool]]]
    at_import: dict[tuple[str, str], set[tuple[str, str]]]
    untold: dict[tuple[str, str], set[str]]
    entries: set[tuple[str, str]]
    methods: dict[tuple[str, str], str]


def _graph(trees: dict[str, ast.Module]) -> _Graph:
    """The :class:`_Graph` of *trees*, modules by their paths in :data:`APP`."""
    program = _Program(trees)
    graph = _Graph({}, {}, {}, set(), {
        (module, ".".join(scope)): scope[-1]
        for module, found in program.defs.items() for scope, node in found.items()
        if not isinstance(node, ast.ClassDef) and isinstance(found.get(scope[:-1]), ast.ClassDef)
    })
    # A function a construction hands its class to call later is called
    # where the class calls it (_Program.callbacks), not where it is handed.
    handed: set[int] = set()
    for module, tree in trees.items():

        def visit(node: ast.AST, scope: tuple[str, ...], catching: bool, looping: bool) -> None:
            if id(node) in handed:
                return
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                scope = (*scope, node.name)
                catching = looping = False
                if not isinstance(node, ast.ClassDef) and _is_entry(node):
                    graph.entries.add((module, ".".join(scope)))
            found, untold = program.targets(node, module, scope)
            in_function = bool(scope) and not isinstance(program.defs[module][scope], ast.ClassDef)
            if in_function:
                handed.update(id(keyword.value) for keyword, _holders in program.kept(node, module))
            where = (module, ".".join(scope) or "<module>")
            if found and in_function:
                graph.edges.setdefault(where, set()).update(
                    (target, catching, looping) for target in found if target != where)
            elif found:
                graph.at_import.setdefault(where, set()).update(found)
            if untold and in_function:
                graph.untold.setdefault(where, set()).add(node.attr)
            if isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))):
                caught = any(_catches(handler) for handler in node.handlers)
                for child in node.body:
                    visit(child, scope, catching or caught, looping)
                for child in [*node.handlers, *node.orelse, *node.finalbody]:
                    visit(child, scope, catching, looping)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                caught = any(_suppresses(item) for item in node.items)
                for item in node.items:
                    visit(item, scope, catching, looping)
                for child in node.body:
                    visit(child, scope, catching or caught, looping)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                for child in ast.iter_child_nodes(node):
                    visit(child, scope, catching, looping or any(child is item for item in node.body))
            elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                for child in ast.iter_child_nodes(node):
                    visit(child, scope, catching, True)
            else:
                for child in ast.iter_child_nodes(node):
                    visit(child, scope, catching, looping)

        visit(tree, (), False, False)
    return graph


@functools.lru_cache(maxsize=None)
def _app_graph() -> _Graph:
    """The :class:`_Graph` of every module of :data:`APP`."""
    return _graph(_trees())


class _Lever(NamedTuple):
    """What the lever finds from its starts: each function reached, by what
    it does with the copy's error (``catches``, ``loops``, both, ``passes it
    on``, or ``reached`` for one that never meets it); the functions that
    pass it on; the methods that pass it on that a function names on a
    value whose class the lever cannot tell, by the function; and the starts
    whose error each function that catches it or loops meets there."""

    found: dict[tuple[str, str], str]
    passing: set[tuple[str, str]]
    untold: dict[tuple[str, str], set[str]]
    meets: dict[tuple[str, str], set[tuple[str, str]]]


def _lever(graph: _Graph, starts) -> _Lever:
    """Follow the callers of *starts* in *graph* to a fixpoint, up to an
    entry, and say what each function reached does with the copy's error."""
    callers: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for where, hits in graph.edges.items():
        for target, _catching, _looping in hits:
            callers.setdefault(target, set()).add(where)
    reached, todo = set(starts), list(starts)
    while todo:
        where = todo.pop()
        if where in graph.entries:
            continue
        for caller in callers.get(where, ()):
            if caller not in reached:
                reached.add(caller)
                todo.append(caller)
    passing = set(starts)
    grew = True
    while grew:
        grew = False
        for where in sorted(reached - passing):
            if any(target in passing and not catching for target, catching, _ in graph.edges.get(where, ())):
                passing.add(where)
                grew = True
    # The starts whose error each function that passes it on passes on.
    carries = {where: {where} for where in starts}
    grew = True
    while grew:
        grew = False
        for where in sorted(passing - set(starts)):
            mine = carries.setdefault(where, set())
            for target, catching, _looping in graph.edges.get(where, ()):
                if target in passing and not catching and not carries.get(target, set()) <= mine:
                    mine |= carries[target]
                    grew = True
    found, meets = {}, {}
    for where in reached:
        hits = [(target, catching, looping) for target, catching, looping in graph.edges.get(where, ())
                if target in passing]
        does = [word for word, there in (("catches", any(hit[1] for hit in hits)),
                                         ("loops", any(hit[2] for hit in hits))) if there]
        found[where] = ", ".join(does) or ("passes it on" if where in passing else "reached")
        if does:
            meets[where] = set().union(*(carries.get(target, set()) for target, catching, looping in hits
                                         if catching or looping))
    passing_methods = {graph.methods[where] for where in passing if where in graph.methods}
    untold = {where: names & passing_methods for where, names in graph.untold.items() if names & passing_methods}
    return _Lever(found, passing, untold, meets)


def _short(where: tuple[str, str]) -> str:
    """The name a table gives the function *where*: its module's own name,
    then its name in it."""
    module, function = where
    return f"{Path(module).stem}.{function}"


def _reached_problems(lever: _Lever, table) -> list[str]:
    """What differs between *table* and what *lever* finds of each function
    it reaches that catches the copy's error or loops: one the table does
    not list, one it lists doing something else or meeting other starts,
    and one it lists that does neither."""
    flagged = {where: does for where, does in lever.found.items() if does not in ("passes it on", "reached")}
    problems = []
    for where, does in sorted(flagged.items()):
        meets = tuple(sorted(_short(start) for start in lever.meets[where]))
        entry = table.get(where)
        if entry is None:
            problems.append(f"{does}, listed nowhere: {where[0]}::{where[1]}, meeting {meets}")
        elif (entry.finds, tuple(sorted(entry.meets))) != (does, meets):
            problems.append(f"{does}, meeting {meets}: {where[0]}::{where[1]}, listed as {entry.finds}, "
                            f"meeting {tuple(sorted(entry.meets))}")
    problems += [f"listed, but neither catches the copy's error nor loops: {module}::{function}"
                 for module, function in sorted(set(table) - set(flagged))]
    return problems


def _untold_problems(lever: _Lever, table) -> list[str]:
    """What differs between *table* and the methods that pass the copy's
    error on that each function names on a value whose class *lever* cannot
    tell."""
    problems = []
    for (module, function), names in sorted(lever.untold.items()):
        entry = table.get((module, function))
        if entry is None or set(entry.names) != names:
            problems.append(f"names {sorted(names)} on a value the lever cannot tell: {module}::{function}, "
                            f"listed with {sorted(entry.names) if entry else 'none'}")
    problems += [f"listed, but names no such method on such a value: {module}::{function}"
                 for module, function in sorted(set(table) - set(lever.untold))]
    return problems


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
    assert _case_problems([CARRY, CALLERS, ALLOWED, ELSEWHERE, REACHED], _cases()) == []


def test_the_case_check_fails_for_an_entry_with_no_case_or_reason_for_an_unknown_id_and_for_a_case_no_entry_names():
    tables = [
        {("a.py", "named"): Site({}, "", ("known", "unknown")), ("a.py", "neither"): Site({}, "", ())},
        {("b.py", "reason"): Reached("loops", (), "", "why none does")},
    ]

    assert _case_problems(tables, {"known", "unnamed"}) == [
        "names no full-disk case and gives no reason: a.py::neither",
        "an id no full-disk case has: unknown",
        "a full-disk case no entry names: unnamed",
    ]
    assert _case_problems([{("a.py", "named"): Site({}, "", ("known",))}], {"known"}) == []


def _starts() -> set[tuple[str, str]]:
    """The lever's starts: each function of :data:`CALLERS` and :data:`ALLOWED`."""
    return set(CALLERS) | set(ALLOWED)


def test_each_function_the_copys_error_reaches_that_catches_it_or_loops_is_listed():
    assert _reached_problems(_lever(_app_graph(), _starts()), REACHED) == []


def test_each_method_named_on_a_value_the_lever_cannot_tell_is_listed():
    assert _untold_problems(_lever(_app_graph(), _starts()), UNRESOLVED) == []


def _at_import_problems(graph: _Graph, lever: _Lever) -> list[str]:
    """Each reference *graph* holds that a module makes as it loads, outside
    any function, to a function that passes the copy's error on (*lever*)."""
    return sorted(f"{module}::{function} -> {_short(target)}" for (module, function), targets in graph.at_import.items()
                  for target in targets if target in lever.passing)


def test_no_module_refers_to_what_passes_the_copys_error_on_as_it_loads():
    graph = _app_graph()

    assert _at_import_problems(graph, _lever(graph, _starts())) == []


#: The module of the copy each form of a caller below calls.
FORM_INSTALLER = "datasets/install/installer.py"
#: Each form of a caller of the copy the lever tells, in a module of its own,
#: with what it finds each of its functions does.
CALLER_FORMS = {
    "log-and-go-on": (
        "def f(key, name):\n    try:\n        install_dataset_from_catalog(key, name)\n"
        "    except Exception:\n        logger.warning('not copied')\n",
        {"f": "catches"},
    ),
    "bare-except": (
        "def f(key, name):\n    try:\n        install_dataset_from_catalog(key, name)\n    except:\n        pass\n",
        {"f": "catches"},
    ),
    "suppress": (
        "import contextlib\n\ndef f(key, name):\n    with contextlib.suppress(OSError):\n"
        "        install_dataset_from_catalog(key, name)\n",
        {"f": "catches"},
    ),
    "re-raise": (
        "def f(key, name):\n    try:\n        install_dataset_from_catalog(key, name)\n"
        "    except Exception:\n        logger.warning('not copied')\n        raise\n",
        {"f": "passes it on"},
    ),
    "another-error": (
        "def f(key, name):\n    try:\n        install_dataset_from_catalog(key, name)\n"
        "    except KeyError:\n        pass\n",
        {"f": "passes it on"},
    ),
    "loop": (
        "def f(key, names):\n    for name in names:\n        install_dataset_from_catalog(key, name)\n",
        {"f": "loops"},
    ),
    "comprehension": (
        "def f(key, names):\n    return [install_dataset_from_catalog(key, name) for name in names]\n",
        {"f": "loops"},
    ),
    "value-passed-on": (
        "def f(key, names, pool):\n    try:\n        pool.map(install_dataset_from_catalog, names)\n"
        "    except Exception:\n        pass\n",
        {"f": "catches"},
    ),
    "through-a-function": (
        "def g(key, name):\n    return install_dataset_from_catalog(key, name)\n\n"
        "def f(key, name):\n    try:\n        g(key, name)\n    except Exception:\n        pass\n",
        {"g": "passes it on", "f": "catches"},
    ),
    "method-of-a-value-made-here": (
        "class C:\n    def g(self, key, name):\n        install_dataset_from_catalog(key, name)\n\n"
        "def f(key, name):\n    made = C()\n    try:\n        made.g(key, name)\n    except Exception:\n        pass\n",
        {"C.g": "passes it on", "f": "catches"},
    ),
    "method-of-self": (
        "class C:\n    def g(self, key, name):\n        install_dataset_from_catalog(key, name)\n\n"
        "    def f(self, key, names):\n        for name in names:\n            self.g(key, name)\n",
        {"C.g": "passes it on", "C.f": "loops"},
    ),
    "kept-to-call-later": (
        "class C:\n    def __init__(self, *, install):\n        self._install = install\n\n"
        "    def run(self, key, name):\n        self._install(key, name)\n\n"
        "def f(key, name):\n    made = C(install=install_dataset_from_catalog)\n    try:\n        made.run(key, name)\n"
        "    except Exception:\n        pass\n",
        {"C.run": "passes it on", "f": "catches"},
    ),
    "stops-at-a-route": (
        "@blueprint.route('/copy')\ndef r(key, name):\n    install_dataset_from_catalog(key, name)\n\n"
        "def f(key, name):\n    try:\n        r(key, name)\n    except Exception:\n        pass\n",
        {"r": "passes it on"},
    ),
    "annotated-parameter": (
        "class C:\n    def g(self, key, name):\n        install_dataset_from_catalog(key, name)\n\n"
        "def f(made: C, key, name):\n    try:\n        made.g(key, name)\n    except Exception:\n        pass\n",
        {"C.g": "passes it on", "f": "catches"},
    ),
    "attribute-of-self-a-constructor-sets": (
        "class C:\n    def g(self, key, name):\n        install_dataset_from_catalog(key, name)\n\n"
        "class User:\n    def __init__(self):\n        self.held = C()\n\n"
        "    def f(self, key, name):\n        try:\n            self.held.g(key, name)\n        except Exception:\n"
        "            pass\n",
        {"C.g": "passes it on", "User.f": "catches"},
    ),
    "name-the-module-binds": (
        "class C:\n    def g(self, key, name):\n        install_dataset_from_catalog(key, name)\n\n"
        "HELD = C()\n\n"
        "def f(key, name):\n    try:\n        HELD.g(key, name)\n    except Exception:\n        pass\n",
        {"C.g": "passes it on", "f": "catches"},
    ),
    "nested-function": (
        "def f(key, names):\n    def one(name):\n        install_dataset_from_catalog(key, name)\n\n"
        "    for name in names:\n        try:\n            one(name)\n        except Exception:\n            pass\n",
        {"f.one": "passes it on", "f": "catches, loops"},
    ),
    "two-hops": (
        "def h(key, name):\n    return install_dataset_from_catalog(key, name)\n\n"
        "def g(key, name):\n    return h(key, name)\n\n"
        "def f(key, name):\n    try:\n        g(key, name)\n    except Exception:\n        pass\n",
        {"h": "passes it on", "g": "passes it on", "f": "catches"},
    ),
    "re-export": (
        "from utk_curio.backend.app.datasets.install import install_dataset_from_catalog as add\n\n"
        "def f(key, name):\n    try:\n        add(key, name)\n    except Exception:\n        pass\n",
        {"f": "catches"},
    ),
    "imported-instance": (
        "from utk_curio.backend.app.datasets.application.holder import HOLDER\n\n"
        "def f(key, name):\n    try:\n        HOLDER.g(key, name)\n    except Exception:\n"
        "        logger.warning('not copied')\n",
        {"f": "catches"},
    ),
    "module-dot-instance": (
        "from utk_curio.backend.app.datasets.application import holder\n\n"
        "def f(key, name):\n    try:\n        holder.HOLDER.g(key, name)\n    except Exception:\n"
        "        logger.warning('not copied')\n",
        {"f": "catches"},
    ),
}

#: A module of the program of a form that binds a value of a class whose
#: method ``g`` makes the copy (``HOLDER``), and one a function makes whose
#: class the lever cannot tell (``MADE``).
FORM_HOLDER = "datasets/application/holder.py"
HOLDER_SOURCE = (
    "from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog\n\n"
    "class C:\n    def g(self, key, name):\n        install_dataset_from_catalog(key, name)\n\n"
    "def make(kind):\n    return kind()\n\n"
    "HOLDER = C()\nMADE = make(C)\n"
)

#: The modules a form of a caller imports from beside the installer's, by
#: the form.
FORM_MODULES = {
    "re-export": {"datasets/install/__init__.py": "from .installer import install_dataset_from_catalog\n"},
    "imported-instance": {FORM_HOLDER: HOLDER_SOURCE},
    "module-dot-instance": {FORM_HOLDER: HOLDER_SOURCE},
}

#: The copy each form of a caller meets: the installer's.
FORM_START = (FORM_INSTALLER, "install_dataset_from_catalog")


def _form_graph(source: str, modules: dict[str, str] | None = None) -> _Graph:
    """:func:`_graph` of a program of the installer's copy, *source*, a
    module that imports it, and *modules*, by their paths in :data:`APP`."""
    trees = {
        FORM_INSTALLER: ast.parse("def install_dataset_from_catalog(key, name):\n    pass\n"),
        "datasets/application/form.py": ast.parse(
            "import logging\n\nfrom utk_curio.backend.app.datasets.install.installer import "
            f"install_dataset_from_catalog\n\nlogger = logging.getLogger(__name__)\n\n{source}"
        ),
        **{module: ast.parse(text) for module, text in (modules or {}).items()},
    }
    return _graph(trees)


def _form_lever(source: str, modules: dict[str, str] | None = None) -> _Lever:
    """:func:`_lever` of :func:`_form_graph`'s program, from the installer's
    copy."""
    return _lever(_form_graph(source, modules), {FORM_START})


@pytest.mark.parametrize("form", list(CALLER_FORMS))
def test_the_lever_tells_what_each_form_of_a_caller_does_with_the_copys_error(form):
    source, does = CALLER_FORMS[form]

    found = {function: what for (module, function), what in _form_lever(source, FORM_MODULES.get(form)).found.items()
             if module == "datasets/application/form.py"}

    assert found == does


def test_a_caller_that_logs_the_copys_error_and_goes_on_fails_the_lever_until_it_is_listed():
    lever = _form_lever(CALLER_FORMS["log-and-go-on"][0])
    listed = {("datasets/application/form.py", "f"): Reached(
        "catches", ("installer.install_dataset_from_catalog",), "a form", "a form")}

    assert _reached_problems(lever, {}) == [
        "catches, listed nowhere: datasets/application/form.py::f, meeting ('installer.install_dataset_from_catalog',)",
    ]
    assert _reached_problems(lever, listed) == []
    assert _reached_problems(_form_lever(CALLER_FORMS["re-raise"][0]), listed) == [
        "listed, but neither catches the copy's error nor loops: datasets/application/form.py::f",
    ]


def test_a_method_named_on_a_value_the_lever_cannot_tell_fails_it_until_it_is_listed():
    lever = _form_lever(
        "class C:\n    def g(self, key, name):\n        install_dataset_from_catalog(key, name)\n\n"
        "def f(value, key, name):\n    value.g(key, name)\n"
    )

    assert lever.untold == {("datasets/application/form.py", "f"): {"g"}}
    assert _untold_problems(lever, {}) == [
        "names ['g'] on a value the lever cannot tell: datasets/application/form.py::f, listed with none",
    ]
    assert _untold_problems(lever, {("datasets/application/form.py", "f"): Unresolved(("g",), "a form")}) == []


#: Receivers of a kind the lever does not resolve, each in a function ``f``
#: that names on it the method ``g`` of :data:`FORM_HOLDER`'s class, which
#: makes the copy: a name another module binds to what a function makes,
#: which the lever cannot read, an attribute of a subscript, and one of a
#: call's result.
UNTOLD_RECEIVERS = {
    "made-in-another-module": (
        "from utk_curio.backend.app.datasets.application.holder import MADE\n\n"
        "def f(key, name):\n    MADE.g(key, name)\n"
    ),
    "attribute-of-a-subscript": "def f(held, key, name):\n    held[0].value.g(key, name)\n",
    "attribute-of-a-calls-result": "def f(make, key, name):\n    make().value.g(key, name)\n",
}


@pytest.mark.parametrize("receiver", list(UNTOLD_RECEIVERS))
def test_a_method_named_on_a_receiver_of_a_kind_the_lever_does_not_resolve_is_untold(receiver):
    lever = _form_lever(UNTOLD_RECEIVERS[receiver], {FORM_HOLDER: HOLDER_SOURCE})

    assert lever.untold == {("datasets/application/form.py", "f"): {"g"}}


def test_the_reached_check_fails_for_an_entry_that_lists_another_doing_or_other_starts():
    lever = _form_lever(CALLER_FORMS["log-and-go-on"][0])
    where = ("datasets/application/form.py", "f")

    assert _reached_problems(lever, {where: Reached("loops", ("installer.install_dataset_from_catalog",), "", "")}) == [
        "catches, meeting ('installer.install_dataset_from_catalog',): datasets/application/form.py::f, "
        "listed as loops, meeting ('installer.install_dataset_from_catalog',)",
    ]
    assert _reached_problems(lever, {where: Reached("catches", ("installer.another_copy",), "", "")}) == [
        "catches, meeting ('installer.install_dataset_from_catalog',): datasets/application/form.py::f, "
        "listed as catches, meeting ('installer.another_copy',)",
    ]


def test_the_untold_check_fails_for_an_entry_whose_function_names_no_such_method():
    lever = _form_lever(CALLER_FORMS["log-and-go-on"][0])

    assert lever.untold == {}
    assert _untold_problems(lever, {("datasets/application/form.py", "f"): Unresolved(("g",), "a form")}) == [
        "listed, but names no such method on such a value: datasets/application/form.py::f",
    ]


def test_the_check_at_import_fails_for_a_module_that_names_what_passes_the_copys_error_on_as_it_loads():
    graph = _form_graph("copy = install_dataset_from_catalog\n")

    assert _at_import_problems(graph, _lever(graph, {FORM_START})) == [
        "datasets/application/form.py::<module> -> installer.install_dataset_from_catalog",
    ]

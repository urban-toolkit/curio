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
(``into_account``, ``bring``, ``publish``, ``from_catalog``). Each raises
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
scenario drop's (``FULL_STORE_DROPS`` in ``test_copy_under_spec_lock.py``,
and, of one of Curio's scenarios, ``FULL_MEDIA_DROPS`` in
``test_curios_scenarios.py``), and each checks that its fault was met. An id
that is no case fails here, and so does a case no function names: a new caller
of a copy comes with the case that fills the disk under it, or with its reason.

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
to the classes its value may be of, which the lever reads from each
statement that binds the value, where Python binds it: a name a function
reads is bound in the function if any of its statements binds it, else in
a function around it that does, else in its module; a name a function or a
class declares ``global`` or ``nonlocal`` is bound where it lives; and a
module's name is also bound by each store to it through the module or
through a value the lever cannot tell. It tells a value only where each of
those statements gives one of these: a method's first parameter, ``self``
or ``cls``, but a static method's; a module or a class of :data:`APP`, or
a function of it under no decorator but :data:`PLAIN_DECORATORS`; a call of
such a class, where neither it nor a class it comes from defines
``__new__``; a call of such a function that is no method, by what its
annotation names, or else by what each of its ``return`` statements gives,
and nothing of the program for a coroutine's or a generator's maker; a
parameter's or an assignment's annotation that names only classes of the
program, none of them a ``Protocol``, or ``None``; a name a module binds to
one of these, imported from that module or named on it; an attribute of a
value of a class of the program, where no class of its family has
``__getattr__``, by what a class-level annotation of it there names, which
holds alone, or else by each statement there that binds it and each store
to it through a value that may be of that family or that the lever cannot
tell, a property by what it returns; a literal, ``*args`` and ``**kwargs``,
which have no method of the program; and a name exactly as an import binds
it from outside :data:`APP`, on which a method is followed nowhere, but is
untold where a class of the program that comes from one of that package's
classes has it. A function a constructor's keyword hands a class that keeps
it as an attribute of ``self`` is called where the class calls that
attribute; any other function passed on is called where it is passed. Any
other value is one whose class the lever cannot tell: what a method or a
name from outside :data:`APP` returns, a subscript, an attribute of a name
from outside :data:`APP` or of another value it cannot tell, a parameter
with no such annotation, an unpacking's, a loop's, a ``with``'s, an
``except``'s, a ``match``'s or a comprehension's target, and a value one of
whose statements gives none of these, among them. A method named on such a
value is followed to what the statements the lever tells give, and each
such name of a method that passes the copy's error on, in a function or as
a module or a class loads, is listed in :data:`UNRESOLVED`, with why that
value's is none of them: a new one fails the lever. A call by a name held
in a string (``getattr``, or a module ``importlib`` loads) is not followed,
nor a name a star import binds, nor a handler that names an error by
another name than those of :data:`CATCHES`, and a store ``setattr``, a
``__dict__`` or ``globals()`` makes to a name no literal string gives is
not read, nor a store through ``vars()``, or through a method of a
``__dict__`` or of ``globals()``, such as ``update`` or ``setdefault``; a
class is read as its class whatever decorates it; a decorator, or a context
manager but ``suppress``, is read as passing the error on, and a function a
name binds outside a ``try`` is called where it is bound; and no module
refers, as it loads, outside a decorator or a default, to a function that
passes the copy's error on: a call in a decorator or a default is read as
its function's own.

So the lever follows calls by name, methods and values passed on, through
the modules of :data:`APP`, up to the routes, sockets' handlers and
requests' hooks, and up to the functions no module there calls, such as
those the server calls as it starts; and not ``getattr``, ``importlib`` or
star imports.
"""
from __future__ import annotations

import ast
import functools
import re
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
FAMILY = ("copy_folder", "copy_file", "copy_open_file", "into_account", "bring", "publish", "from_catalog")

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
FOLDER_CASES = ("add", "apply-folder", "save-a-copy-own-account", "save-a-copy-another-account",
                "save-a-copy-listed-dataset", "duplicate", "unpublish", "scenario-drop")
#: The cases where a saved output's copy finds no room.
SAVED_OUTPUT_CASES = ("save-a-copy-own-account", "save-a-copy-another-account", "duplicate", "scenario-drop")
#: The cases where the runs' folders a dataset's rows name find no room.
RUNS_FOLDERS_CASES = ("publish-runs-folders", "apply-folder-runs-folders", "save-a-copy-another-account-runs-folders",
                      "save-a-copy-listed-dataset-runs-folders", "save-a-copy-result-runs-folders",
                      "save-an-editors-result-runs-folders", "scenario-drop-runs-folders")
#: Those of them whose copy tries again where the collections it brings
#: changed before their locks were taken (``carry.bring``).
BROUGHT_CASES = ("save-a-copy-another-account-runs-folders", "save-a-copy-result-runs-folders",
                 "save-an-editors-result-runs-folders", "scenario-drop-runs-folders")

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
        ("apply-collection", "save-a-copy-listed-collection"),
    ),
    (CARRY_MODULE, "_bring_folder"): Site(
        {".copy_tree_in": 1, ".link_tree_in": 1}, "a run's folder the rows of a copy name, into its account",
        RUNS_FOLDERS_CASES,
    ),
    (CARRY_MODULE, "point_paths_at"): Site(
        {"shutil.copyfileobj": 1},
        "a copy's table with its paths pointed at its account, as the read carry.paths wrote it, put in place of "
        "the copy's data file as a new file renamed over it, whole or not at all",
        "no full-disk case reaches its write: the copy of the folder it writes in, or of the runs' folders its rows "
        "name, comes first and finds no room first; into_account takes back what it put and says why",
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
    (CARRY_MODULE, "bring"): Site(
        {"carry.into_account": 1},
        "what the rows of saved outputs, or of a copy's results, need, from each account whose runs made it, under the "
        "install locks of the outputs' folders and of the collections it brings",
        BROUGHT_CASES,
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
        "an owner's Apply of a folder, or a copy of a dataflow that lists it: the dataset, and what its rows need, "
        "into the other account, the collections among them under the install locks _copy_dataset holds",
        ("apply-folder", "apply-folder-runs-folders", "save-a-copy-listed-dataset",
         "save-a-copy-listed-dataset-runs-folders"),
    ),
    ("datasets/application/editor_requests.py", "_copy_dataset"): Site(
        {"carry.into_account": 1},
        "the rows that a part of a collection the other account holds already lacks of the whole one",
        "the collection's index written whole beside it and renamed over it: into_account puts it back and says why, as "
        "for the runs' folders the cases fill the disk under",
    ),
    ("datasets/application/editor_requests.py", "_copy_file"): Site(
        {"carry.copy_open_file": 1},
        "an owner's Apply of a collection, or a copy of a dataflow that lists it: a file of the media cache of the "
        "account it comes from",
        ("apply-collection", "save-a-copy-listed-collection"),
    ),
    ("datasets/application/mutations.py", "CatalogMutations._install_imported_path"): Site(
        {"text_encoding.transcode_file_to_utf8": 1}, "an uploaded text file, as UTF-8, for its import", IMPORT,
    ),
    ("datasets/install/copy.py", "stage_computed_copy"): Site(
        {"carry.copy_folder": 1, "copy._link_written_once": 1},
        "a saved output's copy, for Save a copy, a Duplicate and a scenario drop", SAVED_OUTPUT_CASES,
    ),
    ("datasets/install/installer.py", "_install_from_catalog"): Site(
        {"carry.copy_folder": 1, "carry.copy_file": 1, "carry.from_catalog": 1},
        "an entry of the shared catalog, into an account, under the install locks of its folder there and of the "
        "collections its rows name that the copy brings there: an add (an owner's Apply of a shared dataset, an Add "
        "to all projects), the datasets an open's or a create's dataflow names, through install_dataset_from_catalog, "
        "which takes them; and a layer group's members and the publisher's own copy an unpublish keeps, through "
        "install_from_catalog_under_the_lock, whose callers hold them",
        ("add", "apply-shared", "add-layer-group", "add-to-all-projects", "open-a-dataflow", "create-with-defaults",
         "unpublish"),
    ),
    ("datasets/install/bundle.py", "install_node_output"): Site(
        {"carry.bring": 1},
        "what the rows of a node's output need that another account's run made, into the account that installs it: a "
        "save of an invited editor's result, and a Save a copy of a result that was not saved",
        ("save-an-editors-result-runs-folders",),
    ),
    ("projects/services.py", "_copy_saved_outputs"): Site(
        {"carry.bring": 1}, "what the rows of a copy's saved outputs need, into the copy's account",
        ("save-a-copy-another-account-runs-folders",),
    ),
    ("projects/services.py", "_bring_results.bring"): Site(
        {"carry.bring": 1}, "the runs' folders the rows of a copy's results name, into the copy's account",
        ("save-a-copy-result-runs-folders",),
    ),
    ("execution/node_exec.py", "_bring_files"): Site(
        {"carry.bring": 1},
        "the runs' folders the rows of an editor's result name, into the dataflow's owner's account, and those of a "
        "result someone who has only the link runs a node on, into theirs",
        ("save-an-editors-result-runs-folders",),
    ),
    ("scenario_catalog/infrastructure/projects.py", "copy_outputs"): Site(
        {"carry.bring": 1},
        "what the rows of the saved outputs a drop of a scenario of Curio's copies need, into the account that drops it",
        ("scenario-drop-runs-folders",),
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
        {"replace_manifest": 1}, "the manifest of a node's output, in its own account's store", NODE_OUTPUT,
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
    ("datasets/install/take_back.py", "Written.set_aside"): Site(
        {"os.link": 1, "shutil.copy2": 1},
        "the old file of a name a node's output replaces in its own account's store, and its manifest, kept beside "
        "it until the install is whole and put back when a move into place fails",
        "a second name where the store's filesystem makes one, as every test's does, which writes none of the "
        "file's bytes; a copy only where it does not",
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
    ("common/signed_links.py", "link_secret"): Site(
        {"os.link": 1}, "the key signed links are signed with, made whole beside its place and linked into it",
        NOT_A_DATASET,
    ),
    ("discovery/application/gtfs.py", "_as_utf8"): Site(
        {"text_encoding.transcode_file_to_utf8": 1}, "a GTFS feed's text file, as UTF-8, read for its add",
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
    ("reads.py", "_copy_unfollowed"): Site(
        {"shutil.copyfileobj": 1}, "a file a read takes, opened without following a link, into the read inbox, "
        "which goes once the read is made", NOT_A_DATASET,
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
ADDS = ("bundle.install_node_output", "installer._install_from_catalog", "installer.install_computed_file")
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
        "catches", ("bundle.install_node_output",), "a node's output kept as its play ends", NODE_OUTPUT,
    ),
    ("datasets/application/editor_requests.py", "_copy_cached_files"): Reached(
        "loops", ("editor_requests._copy_file",),
        "an owner's Apply of a collection, or a copy of a dataflow that lists it: each file of the media cache of the "
        "account it comes from, all taken back when one fails",
        ("apply-collection", "save-a-copy-listed-collection"),
    ),
    ("datasets/application/editor_requests.py", "_copy_dataset"): Reached(
        "loops", ("editor_requests._copy", "editor_requests._copy_file"),
        "an owner's Apply, or a copy of a dataflow that lists the dataset: each folder of it, then a collection's "
        "cached files, under the install locks of its folders in the store it goes into and of the collections their "
        "rows name, all taken back when one fails before they are let go; tried again, installer.TRIES times in all, "
        "where those collections changed before the locks were taken (carry.NotHeld), then refused (carry.TryAgain); "
        "once all are whole, an Apply keeps them unlisted where only the add to her dataflow fails",
        ("apply-folder", "apply-folder-runs-folders", "apply-collection", "save-a-copy-listed-dataset",
         "save-a-copy-listed-dataset-runs-folders", "save-a-copy-listed-collection"),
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
        "an add of a layer group: its members of the shared catalog copied by _members_copied, then each member "
        "with no folder in the store made, a member at a time, as an add of it alone makes it, all listed in one "
        "write, then the collections their rows name; an error goes on to the add's answer, but where the collections "
        "changed before the locks were taken (carry.NotHeld), which it tries again, installer.TRIES times in all, "
        "then refuses (carry.TryAgain)",
        ("add-layer-group",),
    ),
    ("datasets/application/mutations.py", "CatalogMutations._keep_the_publishers_copy"): Reached(
        "loops", ("installer._install_from_catalog",),
        "an unpublish: the publisher's copy of the entry, under the install locks of her folder and of the "
        "collections its rows name; a copy that fails puts her folder back and refuses the unpublish in its words, "
        "but where those collections changed before the locks were taken (carry.NotHeld), which it tries again, "
        "installer.TRIES times in all, then refuses (carry.TryAgain)",
        ("unpublish",),
    ),
    ("datasets/application/mutations.py", "CatalogMutations._list_collections_named"): Reached(
        "catches, loops", ADDS, "the collections a dataset's rows name, listed with it in the dataflow",
        "the collections her store holds and the shared catalog does not (carry.held, carry.collections_named), "
        "which an add lists in the dataflow and copies nothing of",
    ),
    ("datasets/application/mutations.py", "CatalogMutations._members_copied"): Reached(
        "loops", ("installer._install_from_catalog",),
        "a layer group's copies of its members of the shared catalog, a member at a time, under the install locks of "
        "every member's folder and of the collections their rows name: when one fails, the folders this add made go "
        "with their index rows before it lets go of the locks, and the error refuses the add, or, where those "
        "collections changed before the locks were taken (carry.NotHeld), goes to the add to try again",
        ("add-layer-group",),
    ),
    ("datasets/application/mutations.py", "CatalogMutations.delete_dataset"): Reached(
        "catches", ("installer._install_from_catalog",),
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
        "catches", ("installer._install_from_catalog",),
        "a publish under a new id: the publisher's copy of the entry under it, once the entry is published, its "
        "failure dropped unsaid",
        "the publish is done by then, and an unpublish later makes her copy whole first or refuses (case unpublish)",
    ),
    ("datasets/install/bundle.py", "install_computed_bundle_for_node"): Reached(
        "loops", ("installer._link_or_copy",), "a bundle's parts, a node's output in its own account's store",
        NODE_OUTPUT,
    ),
    ("datasets/install/take_back.py", "Written.put_in_place"): Reached(
        "loops", ("take_back.Written.set_aside",),
        "a node's output's moves into place, each old file it replaces kept beside it first: one that cannot be kept "
        "fails the install, which puts back each file it replaced and takes back what it wrote",
        NODE_OUTPUT,
    ),
    ("datasets/install/installer.py", "install_dataset_from_catalog"): Reached(
        "loops", ("installer._install_from_catalog",),
        "an add's copy of an entry of the shared catalog, under the install locks of its folder and of the "
        "collections its rows name; a copy that fails refuses in its words, but where those collections changed "
        "before the locks were taken (carry.NotHeld), which it tries again, TRIES times in all, then refuses "
        "(carry.TryAgain)",
        ("add", "apply-shared", "add-to-all-projects", "open-a-dataflow", "create-with-defaults"),
    ),
    ("datasets/seed.py", "_install_missing"): Reached(
        "catches, loops", ("installer._install_from_catalog",),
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
    ("discovery/application/source_tiles.py", "fetch_shipped"): Reached(
        "catches", FETCHES,
        "the map tiles of a photo that come with Curio, before a run that reads the photo: a zip that cannot be had is "
        "logged, and the photo's service is asked for its tiles",
        FETCH,
    ),
    ("discovery/service.py", "DiscoveryService.start_acquire._run"): Reached(
        "catches", (*IMPORTS, "text_encoding.transcode_file_to_utf8"),
        "a download's job, which ends failed in its error's words", DOWNLOAD,
    ),
    ("discovery/service.py", "DiscoveryService.start_cache._run"): Reached(
        "catches", ("installer.update_collection",), "a Cache files job, which ends failed in its error's words",
        DOWNLOAD,
    ),
    ("execution/node_exec.py", "_bring_what_it_reads"): Reached(
        "catches", ("node_exec._bring_files",),
        "the files a result names, before a run on it by someone who has only the dataflow's link or by a hosted "
        "guest on their copy: where they cannot come, the run goes on, and says which it could not open",
        "a run's own words for a file its code cannot open, and no answer of a copy: test_derived_files_per_run.py's "
        "test_a_run_by_the_link_opens_the_files_of_the_owners_result_in_its_own_account and "
        "test_an_agents_try_on_a_guests_copy_opens_the_files_of_curios_result have them come",
    ),
    ("execution/node_exec.py", "_keep_run_output"): Reached(
        "catches", ("node_exec._bring_files",),
        "the files an editor's result names, as his run ends: where they cannot come into the owner's account, the "
        "result is kept all the same, and her runs on it are given his",
        ("save-an-editors-result-runs-folders",),
    ),
    ("packages/application/example_downloads.py", "_download_files"): Reached(
        "catches, loops", FETCHES,
        "a start's downloads of the files a pip install left out, each on its own: what cannot be had is said in the "
        "start's output, and left to its first use",
        FETCH,
    ),
    ("packages/application/example_downloads.py", "download_for_examples"): Reached(
        "catches, loops", FETCHES,
        "a start's downloads of the examples' models, each on its own: one that cannot be had is said in the start's "
        "output, and left to its first use",
        FETCH,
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
        "catches, loops", ("bundle.install_node_output", "installer.keep_installed_output"),
        "a save's outputs, each kept in its own account's store, with the files another account's run made for it: "
        "where those cannot be copied the output is kept without them, and the save's answer says why",
        ("save-an-editors-result-runs-folders",),
    ),
    ("projects/services.py", "_bring_results"): Reached(
        "catches", ("services._bring_results.bring",),
        "a copy's results, each recorded once the files its rows name came: one whose files cannot be copied is left "
        "out, and its words kept for the copy's answer; whatever else stops them is logged, and the copy computes them",
        ("save-a-copy-result-runs-folders",),
    ),
    ("projects/services.py", "_bring_what_it_lists"): Reached(
        "catches, loops", ("editor_requests._copy_dataset",),
        "the datasets a copy of another account's dataflow lists, each copied on its own: one not copied is left out, "
        "and its words kept for the copy's answer",
        ("save-a-copy-listed-dataset", "save-a-copy-listed-dataset-runs-folders", "save-a-copy-listed-collection"),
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
    """The methods that pass the copy's error on that a function, or a
    module or a class as it loads, names on a value whose class the lever
    cannot tell, and why that value's is none of theirs."""

    names: tuple[str, ...]
    why: str


#: Each function that names a method that passes the copy's error on, on a
#: value whose class the lever cannot tell, and each module (``<module>``)
#: or class that names one as it loads.
UNRESOLVED = {
    ("agents/application/proposals/cards.py", "_draft_card_payload"): Unresolved(
        ("preview",), "result.preview, a field of a package build's result read as a value, which calls nothing",
    ),
    ("collaboration/dataflow_docs.py", "_DocLock.__enter__"): Unresolved(
        ("acquire",), "self._lock, the lock threading.RLock() makes in its __init__, whose acquire is threading's",
    ),
    ("common/file_locks.py", "exclusive_lock"): Unresolved(
        ("acquire",), "thread_lock, the threading.Lock keyed_thread_lock returns, whose acquire is threading's",
    ),
    ("common/file_locks.py", "exclusive_lock_if_free"): Unresolved(
        ("acquire",), "thread_lock, the threading.Lock keyed_thread_lock returns, whose acquire is threading's",
    ),
    ("common/shared_budgets.py", "Semaphore.acquire"): Unresolved(
        ("acquire",),
        "self._alone, the semaphore threading.BoundedSemaphore() makes in its __init__, whose acquire is threading's",
    ),
    ("discovery/infrastructure/mount_proxy.py", "MountProxy._handle"): Unresolved(
        ("acquire",),
        "self._tunnels, the semaphore threading.BoundedSemaphore() makes in its __init__, whose acquire is threading's",
    ),
    ("discovery/infrastructure/mount_proxy.py", "MountProxy._serve"): Unresolved(
        ("acquire",),
        "self._connections, the semaphore threading.BoundedSemaphore() makes in its __init__, whose acquire is "
        "threading's",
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
    files, and of a scenario drop, one of Curio's scenarios among them."""
    from utk_curio.backend.tests.test_datasets.test_published_derived_files import ACTIONS
    from utk_curio.backend.tests.test_scenario_catalog.test_copy_under_spec_lock import FULL_STORE_DROPS
    from utk_curio.backend.tests.test_scenario_catalog.test_curios_scenarios import FULL_MEDIA_DROPS

    return {*ACTIONS, *FULL_STORE_DROPS, *FULL_MEDIA_DROPS}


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

#: What the lever tells a value is: an instance of a class of :data:`APP`,
#: the class itself, a module, a function or a method of :data:`APP`, or a
#: name an import binds from outside :data:`APP`.
INSTANCE, CLASS, MODULE, FUNCTION, METHOD, OUTSIDE = "instance", "class", "module", "function", "method", "outside"

#: The decorators that leave a function, and what it returns, as they are.
PLAIN_DECORATORS = frozenset({"abstractmethod", "cache", "classmethod", "lru_cache", "staticmethod", "wraps"})

#: The decorators that make a method a property, read as what it returns.
PROPERTIES = frozenset({"property", "cached_property"})

#: The decorators of a property's other parts, which bind no other value.
PROPERTY_PARTS = frozenset({"setter", "deleter", "getter"})

#: The expressions whose value is a literal's.
LITERALS = (ast.Constant, ast.JoinedStr, ast.Dict, ast.List, ast.Set, ast.Tuple)

#: The comprehensions, whose targets are their own.
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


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


class _Told(NamedTuple):
    """What the lever tells of a value: the kinds it may be, each with its
    name, and whether it may be nothing else."""

    kinds: frozenset
    whole: bool


#: A value of no kind the lever tells, and nothing else: a literal's.
_NOTHING = _Told(frozenset(), True)
#: A value the lever cannot tell.
_UNTOLD = _Told(frozenset(), False)


def _one(kind: str, name) -> _Told:
    """A value of the kind *kind* by the name *name*, and nothing else."""
    return _Told(frozenset({(kind, name)}), True)


def _join(parts) -> _Told:
    """A value that may be what any of *parts* tells."""
    parts = list(parts)
    return _Told(frozenset().union(*(part.kinds for part in parts)), all(part.whole for part in parts))


def _last(node: ast.AST) -> str:
    """The last part of the name or the attribute *node*."""
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _decorated(node: ast.AST) -> set[str]:
    """The last part of the name of each decorator of *node*."""
    return {_last(item.func if isinstance(item, ast.Call) else item) for item in getattr(node, "decorator_list", [])}


def _read_where_it_is(node: ast.AST) -> list[ast.AST]:
    """What *node*, a function's, a class's or a lambda's definition, reads
    where it is as it runs: its decorators, its bases and keywords, and its
    defaults; nothing for any other node."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return []
    arguments = getattr(node, "args", None)
    parts = [*getattr(node, "decorator_list", ()), *getattr(node, "bases", ()),
             *(keyword.value for keyword in getattr(node, "keywords", ())),
             *getattr(arguments, "defaults", ()), *getattr(arguments, "kw_defaults", ())]
    return [part for part in parts if part is not None]


class _Binding(NamedTuple):
    """A statement that binds a name or an attribute: how it binds it, what
    it reads, and the module and the scope it reads that in."""

    how: str
    what: tuple
    module: str
    scope: tuple[str, ...]


class _Scope:
    """A module, a class or a function: its nodes, what it binds by each
    name, and the names it declares ``global`` or ``nonlocal``."""

    def __init__(self, kind: str):
        self.kind = kind
        self.nodes: list[ast.AST] = []
        self.binds: dict[str, list[_Binding]] = {}
        self.globals: set[str] = set()
        self.nonlocals: set[str] = set()


class _Program:
    """What the lever reads of *trees*, modules by their paths in
    :data:`APP`: each module's functions and classes, the names its imports
    bind, each class's bases, and what each name and each attribute is bound
    to, where Python binds it, which tells what a value may be
    (:meth:`tell`)."""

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
                    self._derives(name, found)
        # A class an abstract base registers comes from it.
        for module, tree in trees.items():
            bound, own = self.names[module]
            for node in ast.walk(tree):
                pairs = []
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                        and node.func.attr == "register" and len(node.args) == 1:
                    pairs.append((node.func.value, node.args[0]))
                elif isinstance(node, ast.ClassDef):
                    pairs += [(item.value, ast.Name(id=node.name, ctx=ast.Load())) for item in node.decorator_list
                              if isinstance(item, ast.Attribute) and item.attr == "register"]
                for parent, child in pairs:
                    for above in self._qualified(parent, bound, own) & set(self.classes):
                        for below in self._qualified(child, bound, own) & set(self.classes):
                            self._derives(below, above)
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
        # The classes that are a Protocol, and the names of the methods a
        # value of a class from outside APP may have of the program's: each
        # method of a class of the program that comes from such a class.
        self.protocols = {name for name, (module, scope) in self.classes.items()
                          if any(_last(base.value if isinstance(base, ast.Subscript) else base) == "Protocol"
                                 for base in self.defs[module][scope].bases)}
        self.outside_methods: dict[str, set[str]] = {}
        for name, (module, scope) in self.classes.items():
            bound, own = self.names[module]
            for base in self.defs[module][scope].bases:
                found = self._qualified(base, bound, own)
                if found and not found & set(self.classes):
                    methods = {method for heir in self._closure(name, self.subs) for above in self.ancestors(heir)
                               for method in self._own_methods(above)}
                    for package in {full.split(".")[0] for full in found}:
                        self.outside_methods.setdefault(package, set()).update(methods)
        # What each scope binds, each attribute's stores by its name, and
        # the names a comprehension's target or a lambda's parameter binds.
        self.scopes: dict[str, dict[tuple[str, ...], _Scope]] = {}
        self.stores: dict[str, list[tuple[ast.AST, _Binding]]] = {}
        self.inner: set[int] = set()
        for module, tree in trees.items():
            self._read_scopes(module, tree)
        self._told: dict[tuple, _Told] = {}
        self._open: dict[tuple, int] = {}
        self._low = 0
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

    def _derives(self, name: str, base: str) -> None:
        """Record that the class *name* comes from the class *base*."""
        self.bases[name].add(base)
        self.subs[base].add(name)

    def _own_methods(self, name: str) -> set[str]:
        """The names of the methods the class *name* defines itself."""
        module, scope = self.classes[name]
        return {node.name for node in self.defs[module][scope].body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def _read_scopes(self, module: str, tree: ast.Module) -> None:
        """Each scope of *tree*, the module *module*, with what each of its
        statements binds, where Python binds it: a definition's decorators,
        bases and defaults are read where it is defined, and a name a
        function or a class declares ``global`` or ``nonlocal`` is bound
        where it lives."""
        scopes = self.scopes[module] = {}
        package = _package(module)

        def visit(node: ast.AST, path: tuple[str, ...], kind: str) -> None:
            here = scopes.setdefault(path, _Scope(kind))
            here.nodes.append(node)

            def bind(name: str, how: str, *what) -> None:
                here.binds.setdefault(name, []).append(_Binding(how, what, module, path))

            def store(target: ast.AST, how: str, *what) -> None:
                binding = _Binding(how, what, module, path)
                if isinstance(target, ast.Name):
                    bind(target.id, how, *what)
                elif isinstance(target, ast.Attribute):
                    self.stores.setdefault(target.attr, []).append((target.value, binding))
                elif isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) \
                        and isinstance(target.slice.value, str):
                    # A name a ``__dict__`` or ``globals()`` holds by its string.
                    if isinstance(target.value, ast.Attribute) and target.value.attr == "__dict__":
                        self.stores.setdefault(target.slice.value, []).append((target.value.value, binding))
                    elif isinstance(target.value, ast.Call) and _last(target.value.func) == "globals":
                        scopes[()].binds.setdefault(target.slice.value, []).append(binding)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    for item in target.elts:
                        store(item, "unpacked")
                elif isinstance(target, ast.Starred):
                    store(target.value, "unpacked")

            if kind == "function":
                owner = scopes.get(path[:-1])
                method_of = None
                if owner is not None and owner.kind == "class" and "staticmethod" not in _decorated(node):
                    method_of = f"{_dotted(module)}.{'.'.join(path[:-1])}"
                arguments = node.args
                positional = [*arguments.posonlyargs, *arguments.args]
                for index, argument in enumerate([*positional, *arguments.kwonlyargs]):
                    bind(argument.arg, "parameter", argument, method_of if index == 0 and positional else None)
                for argument in (arguments.vararg, arguments.kwarg):
                    if argument is not None:
                        bind(argument.arg, "packed")

            def walk(item: ast.AST) -> None:
                for part in _read_where_it_is(item):
                    walk(part)
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    inside = (*path, item.name)
                    if isinstance(item, ast.ClassDef):
                        bind(item.name, "class", inside)
                    else:
                        bind(item.name, "defined", item, inside)
                    visit(item, inside, "class" if isinstance(item, ast.ClassDef) else "function")
                    return
                if isinstance(item, ast.Lambda):
                    # Its body binds names of its own; a setattr in it
                    # stores an attribute.
                    for sub in ast.walk(item.body):
                        if isinstance(sub, ast.Call):
                            self._read_setattr(sub, module, path)
                    return
                if isinstance(item, ast.Assign):
                    for target in item.targets:
                        store(target, "assigned", item.value)
                elif isinstance(item, ast.AnnAssign):
                    store(item.target, "annotated", item.annotation, item.value)
                elif isinstance(item, ast.AugAssign):
                    store(item.target, "augmented")
                elif isinstance(item, (ast.For, ast.AsyncFor)):
                    store(item.target, "looped")
                elif isinstance(item, ast.withitem) and item.optional_vars is not None:
                    store(item.optional_vars, "entered")
                elif isinstance(item, ast.ExceptHandler) and item.name:
                    bind(item.name, "caught")
                elif isinstance(item, ast.NamedExpr):
                    bind(item.target.id, "assigned", item.value)
                elif isinstance(item, (ast.Import, ast.ImportFrom)):
                    for name, full in _imports([item], package).items():
                        for each in full:
                            if name != "*":
                                bind(name, "imported", each)
                elif isinstance(item, ast.Global):
                    here.globals.update(item.names)
                elif isinstance(item, ast.Nonlocal):
                    here.nonlocals.update(item.names)
                elif isinstance(item, (ast.MatchAs, ast.MatchStar)) and item.name:
                    bind(item.name, "matched")
                elif isinstance(item, ast.MatchMapping) and item.rest:
                    bind(item.rest, "matched")
                elif isinstance(item, ast.Call):
                    self._read_setattr(item, module, path)
                for child in ast.iter_child_nodes(item):
                    walk(child)

            for statement in node.body:
                walk(statement)

        visit(tree, (), "module")
        # A name a function or a class declares global or nonlocal is bound
        # where it lives.
        for path, here in scopes.items():
            if not path:
                continue
            for name in here.globals:
                scopes[()].binds.setdefault(name, []).extend(here.binds.pop(name, []))
            for name in here.nonlocals:
                moved, outer = here.binds.pop(name, []), path[:-1]
                while outer and not (scopes[outer].kind == "function" and name in scopes[outer].binds):
                    outer = outer[:-1]
                if outer:
                    scopes[outer].binds[name].extend(moved)
        # A comprehension's targets and a lambda's parameters are their own.
        for node in ast.walk(tree):
            if isinstance(node, COMPREHENSIONS):
                names = {sub.id for part in node.generators for sub in ast.walk(part.target)
                         if isinstance(sub, ast.Name)}
            elif isinstance(node, ast.Lambda):
                names = {argument.arg for argument in ast.walk(node.args) if isinstance(argument, ast.arg)}
            else:
                continue
            self.inner.update(id(sub) for sub in ast.walk(node)
                              if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load) and sub.id in names)

    def _read_setattr(self, call: ast.Call, module: str, path: tuple[str, ...]) -> None:
        """The store a call of ``setattr`` or ``__setattr__`` makes of an
        attribute named by a string."""
        arguments = list(call.args)
        if _last(call.func) == "__setattr__" and isinstance(call.func, ast.Attribute) and len(arguments) == 2:
            arguments.insert(0, call.func.value)
        if _last(call.func) not in ("setattr", "__setattr__") or len(arguments) != 3:
            return
        holder, attr, value = arguments
        if isinstance(attr, ast.Constant) and isinstance(attr.value, str):
            self.stores.setdefault(attr.value, []).append((holder, _Binding("assigned", (value,), module, path)))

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
        for class_name in classes:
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
        on a value the lever cannot tell is only of the kinds it follows."""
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
        told = self.tell(receiver, module, scope)
        whole = told.whole
        for kind, name in told.kinds:
            if kind == INSTANCE:
                found |= self.methods_named(self.family(name), node.attr)
            elif kind == CLASS:
                found |= self.methods_named(self.ancestors(name), node.attr)
            elif kind == MODULE:
                found |= set().union(*(self.functions.get(full, set())
                                       for full in _followed(f"{name}.{node.attr}", exports=self.exports)))
            elif kind == OUTSIDE and node.attr in self.outside_methods.get(name.split(".")[0], ()):
                whole = False
        return found, not whole

    def tell(self, node: ast.AST, module: str, scope: tuple[str, ...]) -> _Told:
        """What the value *node*, read in *scope* of *module*, may be: a
        name by every statement that binds it where Python looks it up, an
        attribute by its owner's, a call by what it makes or returns, and a
        literal; any other value is untold."""
        if isinstance(node, ast.Name):
            if id(node) in self.inner:
                return _UNTOLD
            return self._global_or_local(node.id, module, self._home(node.id, module, scope))
        if isinstance(node, ast.Attribute):
            return self._attribute_of(node, module, scope)
        if isinstance(node, ast.Call):
            return self._called(node, module, scope)
        if isinstance(node, LITERALS):
            return _NOTHING
        return _UNTOLD

    def _once(self, key: tuple, read) -> _Told:
        """What *read* tells, kept by *key*. A key read again while it is
        being read is a cycle, which adds nothing; what was read through a
        cycle to a key read before it is not kept."""
        if key in self._told:
            return self._told[key]
        if key in self._open:
            self._low = min(self._low, self._open[key])
            return _NOTHING
        depth = len(self._open)
        self._open[key] = depth
        outer, self._low = self._low, depth
        try:
            told = read()
        finally:
            del self._open[key]
        if self._low >= depth:
            self._told[key] = told
        self._low = min(outer, self._low)
        return told

    def _home(self, name: str, module: str, scope: tuple[str, ...]) -> tuple[str, ...]:
        """The scope that binds *name* as *scope* of *module* reads it: its
        own, an enclosing function's or the module's."""
        scopes = self.scopes[module]
        here = scopes.get(scope)
        if here is not None and name in here.globals:
            return ()
        if here is not None and here.kind != "module" and name in here.binds:
            return scope
        outer = scope[:-1]
        while outer:
            above = scopes.get(outer)
            if above is not None and above.kind == "function" and name in above.binds:
                return outer
            outer = outer[:-1]
        return ()

    def _global_or_local(self, name: str, module: str, home: tuple[str, ...]) -> _Told:
        return self._once(("name", module, home, name), lambda: self._name(name, module, home))

    def _name(self, name: str, module: str, home: tuple[str, ...]) -> _Told:
        """What the name *name* that *home* of *module* binds may be: what
        each of its statements binds it to, and for a module's name, what
        each store to it through the module or through a value the lever
        cannot tell binds it to; else, for a module's name, its module of
        that name."""
        binds = list(self.scopes[module][home].binds.get(name, ()))
        if not home:
            binds += [binding for receiver, binding in self.stores.get(name, ())
                      for told in [self.tell(receiver, binding.module, binding.scope)]
                      if not told.whole or (MODULE, _dotted(module)) in told.kinds]
        if binds:
            return _join(self._bound(binding) for binding in binds)
        inside = f"{_dotted(module)}.{name}"
        return _one(MODULE, inside) if not home and inside in self.modules else _UNTOLD

    def _named(self, name: str) -> _Told:
        """What an import that binds the full name *name* gives: what it says
        it is, or what its module binds by that name."""
        said = self._says_what_it_is(name)
        if said is not None:
            return said
        home, _, attr = name.rpartition(".")
        return self._global_or_local(attr, self.modules[home], ()) if home in self.modules else _UNTOLD

    def _says_what_it_is(self, name: str) -> _Told | None:
        """What the full name *name* an import binds says its value is: a
        module of the program, or a name from outside :data:`APP`, as the
        import binds it. None for any other name of :data:`APP`, a class or
        a function among them, which its module's binding of it tells."""
        if name in self.modules:
            return _one(MODULE, name)
        if not name.startswith(f"{PACKAGE}."):
            return _one(OUTSIDE, name)
        return None

    def _bound(self, binding: _Binding) -> _Told:
        """What the statement *binding* binds its name or attribute to."""
        how, what, module, scope = binding
        if how == "assigned":
            return self.tell(what[0], module, scope)
        if how == "annotated":
            told = self._annotation(what[0], module, scope)
            return told if told.whole or what[1] is None else self.tell(what[1], module, scope)
        if how == "parameter":
            argument, owner = what
            if owner:
                return _one(INSTANCE, owner)
            told = self._annotation(argument.annotation, module, scope[:-1])
            return told if told.whole else _UNTOLD
        if how == "packed":
            return _NOTHING
        if how == "imported":
            return self._named(what[0])
        if how == "class":
            return _one(CLASS, f"{_dotted(module)}.{'.'.join(what[0])}")
        if how == "defined":
            node, path = what
            decorators = _decorated(node)
            if self.scopes[module][scope].kind == "class":
                if decorators & PROPERTY_PARTS:
                    return _NOTHING
                if decorators & PROPERTIES:
                    return self._returned(module, path)
                return _one(METHOD, (module, path)) if decorators <= PLAIN_DECORATORS else _UNTOLD
            return _one(FUNCTION, (module, path)) if decorators <= PLAIN_DECORATORS else _UNTOLD
        # An augmented assignment, an unpacking's, a loop's, a ``with``'s,
        # an ``except``'s or a ``match``'s target: untold.
        return _UNTOLD

    def _returned(self, module: str, path: tuple[str, ...]) -> _Told:
        return self._once(("returned", module, path), lambda: self._returns(module, path))

    def _returns(self, module: str, path: tuple[str, ...]) -> _Told:
        """What a call of the function *path* of *module* gives: what its
        annotation names, or else what each of its ``return`` statements
        gives; nothing of the program for a coroutine's or a generator's
        maker, and untold under a decorator but those of
        :data:`PLAIN_DECORATORS` and :data:`PROPERTIES`."""
        parts = []
        for node in self.scopes[module][path].nodes:
            decorators = _decorated(node)
            if decorators & PROPERTY_PARTS:
                continue
            own = list(_own_nodes(node))
            if isinstance(node, ast.AsyncFunctionDef) \
                    or any(isinstance(sub, (ast.Yield, ast.YieldFrom)) for sub in own):
                parts.append(_NOTHING)
                continue
            if not decorators <= PLAIN_DECORATORS | PROPERTIES:
                return _UNTOLD
            told = self._annotation(node.returns, module, path[:-1])
            if told.whole:
                parts.append(told)
                continue
            parts += [self.tell(sub.value, module, path) if sub.value is not None else _NOTHING
                      for sub in own if isinstance(sub, ast.Return)]
        return _join(parts)

    def _annotation(self, node: ast.AST | None, module: str, scope: tuple[str, ...]) -> _Told:
        """The instances an annotation names, read in *scope* of *module*:
        whole only when every part names a class of the program that is no
        ``Protocol``, ``None``, or a class itself (``type[X]``)."""
        if isinstance(node, ast.Constant) and node.value is None:
            return _NOTHING
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                return self._annotation(ast.parse(node.value, mode="eval").body, module, scope)
            except SyntaxError:
                return _UNTOLD
        if isinstance(node, (ast.Name, ast.Attribute)):
            told = self.tell(node, module, scope)
            if told.whole and told.kinds and all(kind == CLASS and name not in self.protocols
                                                 for kind, name in told.kinds):
                return _Told(frozenset((INSTANCE, name) for _kind, name in told.kinds), True)
            return _UNTOLD
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return _join([self._annotation(node.left, module, scope), self._annotation(node.right, module, scope)])
        if not isinstance(node, ast.Subscript):
            return _UNTOLD
        parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        generic = self._annotation(node.value, module, scope)
        if generic.whole:
            return generic
        wrapper = _last(node.value)
        if wrapper in ("type", "Type"):
            told = self._annotation(parts[0], module, scope)
            return _Told(frozenset((CLASS, name) for _kind, name in told.kinds), told.whole)
        if wrapper == "Annotated":
            return self._annotation(parts[0], module, scope)
        if wrapper in ("Optional", "Union"):
            return _join(self._annotation(part, module, scope) for part in parts)
        return _UNTOLD

    def _attribute_of(self, node: ast.Attribute, module: str, scope: tuple[str, ...]) -> _Told:
        """What the attribute *node* may be: a module's name, or a class's
        attribute, by what its owner may be; untold on any other owner."""
        owner = self.tell(node.value, module, scope)
        parts = [] if owner.whole else [_UNTOLD]
        for kind, name in owner.kinds:
            if kind == MODULE:
                parts.append(self._global_or_local(node.attr, self.modules[name], ()))
            elif kind in (INSTANCE, CLASS):
                parts.append(self._once(("attribute", name, node.attr),
                                        lambda name=name: self._attribute(name, node.attr)))
            else:
                parts.append(_UNTOLD)
        return _join(parts)

    def _attribute(self, owner: str, attr: str) -> _Told:
        """What the attribute *attr* of a value of the class *owner* may be:
        what a class-level annotation of a class of its family names, which
        holds alone; else what every class-level statement of those classes
        binds it to, and every store to it through a value of them or
        through a value the lever cannot tell. Untold where one of them has
        ``__getattr__``."""
        region = set().union(*(self.ancestors(name) for name in self.family(owner)))
        if any(self._own_methods(name) & {"__getattr__", "__getattribute__"} for name in region):
            return _UNTOLD
        binds = []
        for name in region:
            module, scope = self.classes[name]
            binds += self.scopes[module][scope].binds.get(attr, [])
        fixed = [told for told in (self._annotation(binding.what[0], binding.module, binding.scope)
                                   for binding in binds if binding.how == "annotated") if told.whole]
        if fixed:
            return _join(fixed)
        for receiver, binding in self.stores.get(attr, ()):
            told = self.tell(receiver, binding.module, binding.scope)
            if not told.whole or any(kind in (INSTANCE, CLASS) and name in region for kind, name in told.kinds):
                binds.append(binding)
        return _join(self._bound(binding) for binding in binds) if binds else _UNTOLD

    def _called(self, node: ast.Call, module: str, scope: tuple[str, ...]) -> _Told:
        """What the call *node* gives: an instance of a class it makes, and
        what a function it calls returns; untold for any other call."""
        callee = node.func.value if isinstance(node.func, ast.Subscript) else node.func
        told = self.tell(callee, module, scope)
        if not told.kinds:
            return _UNTOLD
        parts = [] if told.whole else [_UNTOLD]
        for kind, name in told.kinds:
            if kind == CLASS and not self.methods_named(self.ancestors(name), "__new__"):
                parts.append(_one(INSTANCE, name))
            elif kind == FUNCTION:
                parts.append(self._returned(*name))
            else:
                parts.append(_UNTOLD)
        return _join(parts)


class _Graph(NamedTuple):
    """The references between the functions of a program: each function's,
    with whether a handler around it catches the copy's error and whether a
    loop runs it once per item; the references made as a module is imported
    or a class is made, outside any function; the methods each function, or
    a module or a class as it loads, names on a value whose class the lever
    cannot tell; the entries; and the methods, by their names."""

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
            if untold:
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
    pass it on; the methods that pass it on that a function, or a module or
    a class as it loads, names on a value whose class the lever cannot tell,
    by where it names them; and the starts whose error each function that
    catches it or loops meets there."""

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
    error on that each function, or a module or a class as it loads, names
    on a value whose class *lever* cannot tell."""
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


def test_a_call_of_a_method_other_than_register_with_a_class_makes_it_come_from_none():
    """A class's call of a method of its own other than ``register``, with a
    class of the program as its one argument, is no registration: a method
    named on a value the first class annotates is followed to that class
    alone, which has no such method, so ``f`` neither meets the copy nor
    names a method on a value the lever cannot tell."""
    lever = _form_lever(
        "from utk_curio.backend.app.datasets.application.holder import C\n\n"
        "class Shelf:\n    @classmethod\n    def hold(cls, kind):\n        return kind\n\n"
        "Shelf.hold(C)\n\n"
        "def f(store: Shelf, key, name):\n    try:\n        store.g(key, name)\n    except Exception:\n"
        "        logger.warning('not copied')\n",
        {FORM_HOLDER: HOLDER_SOURCE},
    )

    found = {function: what for (module, function), what in lever.found.items()
             if module == "datasets/application/form.py"}
    assert (found, lever.untold) == ({}, {})


#: Receivers of a kind the lever does not resolve, each in a function ``f``
#: that names on it the method ``g`` of :data:`FORM_HOLDER`'s class, which
#: makes the copy: a name another module binds to what a function makes,
#: which the lever cannot read, an attribute of a subscript, and one of a
#: call's result; an attribute of a name an import binds from outside
#: :data:`APP` (flask's ``g`` and ``current_app``); a name the function binds
#: to a value the lever tells and to one it cannot; a local bound to a value
#: the lever cannot tell, or a loop's target, with the name of a name of its
#: module; an attribute a class sets from a value the lever tells and from
#: one it cannot; and a parameter a ``Protocol`` annotates.
UNTOLD_RECEIVERS = {
    "made-in-another-module": (
        "from utk_curio.backend.app.datasets.application.holder import MADE\n\n"
        "def f(key, name):\n    MADE.g(key, name)\n"
    ),
    "attribute-of-a-subscript": "def f(held, key, name):\n    held[0].value.g(key, name)\n",
    "attribute-of-a-calls-result": "def f(make, key, name):\n    make().value.g(key, name)\n",
    "attribute-of-flasks-g": "from flask import g\n\ndef f(key, name):\n    g.catalog.g(key, name)\n",
    "attribute-of-flasks-current-app": (
        "from flask import current_app\n\ndef f(key, name):\n    current_app.catalog.g(key, name)\n"
    ),
    "name-bound-to-a-value-it-tells-and-to-one-it-cannot": (
        "from utk_curio.backend.app.datasets.application.holder import C, make\n\n"
        "class Shelf:\n    def count(self):\n        return 0\n\n"
        "def f(key, name, fresh):\n    store = Shelf()\n    if fresh:\n        store = make(C)\n"
        "    store.g(key, name)\n"
    ),
    "untold-local-with-the-name-of-a-name-of-its-module": (
        "from utk_curio.backend.app.datasets.application.holder import C, make\n\n"
        "class Shelf:\n    def count(self):\n        return 0\n\n"
        "store = Shelf()\n\ndef f(key, name):\n    store = make(C)\n    store.g(key, name)\n"
    ),
    "loop-target-with-the-name-of-a-name-of-its-module": (
        "class Shelf:\n    def count(self):\n        return 0\n\n"
        "store = Shelf()\n\ndef f(key, name, stores):\n    for store in stores:\n        store.g(key, name)\n"
    ),
    "attribute-a-class-sets-from-a-value-it-tells-and-from-one-it-cannot": (
        "class Shelf:\n    def count(self):\n        return 0\n\n"
        "class Desk:\n    def __init__(self):\n        self.store = Shelf()\n\n"
        "    def swap(self, store):\n        self.store = store\n\n"
        "def f(desk: Desk, key, name):\n    desk.store.g(key, name)\n"
    ),
    "parameter-annotated-with-a-protocol": (
        "from typing import Protocol\n\nclass Adds(Protocol):\n    def g(self, key, name) -> None:\n        ...\n\n"
        "def f(store: Adds, key, name):\n    store.g(key, name)\n"
    ),
}


@pytest.mark.parametrize("receiver", list(UNTOLD_RECEIVERS))
def test_a_method_named_on_a_receiver_of_a_kind_the_lever_does_not_resolve_is_untold(receiver):
    lever = _form_lever(UNTOLD_RECEIVERS[receiver], {FORM_HOLDER: HOLDER_SOURCE})

    assert lever.untold == {("datasets/application/form.py", "f"): {"g"}}


#: Receivers whose value the lever tells, each in a function ``f`` that names
#: ``g`` on it: a module of :data:`APP` with no function ``g``, a function of
#: :data:`APP`, and a name exactly as an import binds it from outside
#: :data:`APP`.
TOLD_RECEIVERS = {
    "module-of-the-program": (
        "from utk_curio.backend.app.datasets.application import holder\n\n"
        "def f(key, name):\n    holder.g(key, name)\n"
    ),
    "function-of-the-program": (
        "from utk_curio.backend.app.datasets.application.holder import make\n\n"
        "def f(key, name):\n    make.g(key, name)\n"
    ),
    "name-from-outside-as-its-import-binds-it": (
        "from flask import g as store\n\ndef f(key, name):\n    store.g(key, name)\n"
    ),
}


@pytest.mark.parametrize("receiver", list(TOLD_RECEIVERS))
def test_a_method_named_on_a_receiver_the_lever_tells_is_not_untold(receiver):
    lever = _form_lever(TOLD_RECEIVERS[receiver], {FORM_HOLDER: HOLDER_SOURCE})

    assert lever.untold == {}


def test_a_method_named_on_a_value_the_lever_cannot_tell_as_a_module_or_a_class_loads_is_untold():
    lever = _form_lever(
        "from flask import g\n\ng.catalog.g('key', 'name')\n\n"
        "class Shelf:\n    kept = g.catalog.g('key', 'name')\n",
        {FORM_HOLDER: HOLDER_SOURCE},
    )

    assert lever.untold == {("datasets/application/form.py", "<module>"): {"g"},
                            ("datasets/application/form.py", "Shelf"): {"g"}}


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


# -- The generated sweep -----------------------------------------------------------
#
# Forms of a receiver of a method, generated from their parts, never picked.
# Each is a program of the installer's copy, modules of the sweep's library,
# whose class C's method g makes the copy and whose class Plain has no g, and
# a module whose function names g on the receiver, inside a try that catches
# the copy's error and goes on. Its parts: what the receiver's name is bound
# to (SWEEP_VALUES); how the name is bound (SWEEP_CONSTRUCTS), and where: in
# the function, an enclosing function, the module, a function or a class of
# the module later (SWEEP_SETTERS), another module (SWEEP_ACCESSES), or as an
# attribute of a class or of its instance (SWEEP_ATTRS, reached as
# SWEEP_OWNERS say); the receiver's expression over it (SWEEP_EXPRS); and a
# second binding of the name or of the attribute (SWEEP_DECOYS,
# SWEEP_SCOPE_DECOYS, SWEEP_INITIALS, SWEEP_ATTR_DECOYS). The lever answers
# whether a function of the form catches the copy's error, as it does once
# the lever follows the receiver to a method g that makes the copy, and
# whether it names g on a value the lever cannot tell: followed, untold, both
# or neither. Each form's expected answer comes from its parts alone: the
# value's answer, as the construct keeps it, makes it followed by an
# annotation that names the value's class, makes it neither for a tuple or a
# dict, or makes it untold; untold for any receiver's expression but the
# name; and with an untold part beside it where a second binding the lever
# reads is untold, or binds the name to ``Plain()`` and the receiver is an
# attribute or a call of the name.

#: The package of the sweep's modules, and the module :func:`_form_graph`
#: puts each form in.
SWEEP_PACKAGE = "utk_curio.backend.app.datasets.application"
SWEEP_FORM = "datasets/application/form.py"
#: The sweep's library, each module by its name in :data:`SWEEP_PACKAGE`:
#: ``core``'s class ``C`` has the method ``g``, which makes the copy, and its
#: class ``Plain`` has none. A form's program holds ``core``, each module of
#: the library its modules import, each module those import, and the modules
#: its value needs.
SWEEP_LIBRARY = {
    "core": '''\
from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog


class C:
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False


class Plain:
    pass


def make(kind):
    return kind()


def put(holders, key, value):
    holders[key] = value
    holders["inner"] = value
    setattr(holders, key, value)
    return getattr(holders, "inner", make(Plain))
''',
    "sub": '''\
from utk_curio.backend.app.datasets.application.core import C


class Sub(C):
    pass
''',
    "failing": '''\
from utk_curio.backend.app.datasets.application.core import make
from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog


class Failing(Exception):
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)


def make_failing() -> Failing:
    return make(Failing)
''',
    "protocols": '''\
from typing import Protocol, TypeVar

from utk_curio.backend.app.datasets.application.core import C, make

T = TypeVar("T")


class Store(Protocol):
    def g(self, key=None, name=None):
        ...


class Keeper(Protocol[T]):
    def g(self, key=None, name=None):
        ...


def make_store() -> Store:
    return make(C)


def make_keeper() -> Keeper[C]:
    return make(C)
''',
    "abstracts": '''\
import abc

from utk_curio.backend.app.datasets.application.core import make
from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog


class Abstract(abc.ABC):
    @abc.abstractmethod
    def g(self, key=None, name=None):
        ...


class Concrete(Abstract):
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)


def make_abstract() -> Abstract:
    return make(Concrete)
''',
    "registered": '''\
import abc

from utk_curio.backend.app.datasets.application.core import make
from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog


class Registered(abc.ABC):
    @abc.abstractmethod
    def g(self, key=None, name=None):
        ...


class Virtual:
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)


Registered.register(Virtual)


def make_virtual() -> Registered:
    return make(Virtual)


class Recorded(abc.ABC):
    @abc.abstractmethod
    def g(self, key=None, name=None):
        ...


@Recorded.register
class Record:
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)


def make_record() -> Recorded:
    return make(Record)
''',
    "generic": '''\
from typing import Generic, TypeVar

from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog

T = TypeVar("T")


class Gen(Generic[T]):
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)
''',
    "factories": '''\
import functools

from utk_curio.backend.app.datasets.application.core import C, Plain, make


def make_c() -> C:
    return make(C)


def new_c():
    return C()


def pick(flag):
    if flag:
        return make(C)
    return Plain()


def again(flag):
    if flag:
        return C()
    return again(True)


def maybe_c(flag):
    if flag:
        return C()
    return


@functools.lru_cache(maxsize=None)
def cached_c():
    return C()
''',
    "fresh": '''\
from utk_curio.backend.app.datasets.application.core import C


class Fresh(C):
    def __new__(cls):
        return super().__new__(cls)
''',
    "decorators": '''\
def logged(function):
    return function
''',
    "elsewhere": '''\
from utk_curio.backend.app.datasets.application.core import C, Plain, make

HOLDER = C()
MADE = make(C)
PLAIN = Plain()
MIXED = Plain()
MIXED = make(C)
EITHER = C()
EITHER = make(C)
SWAPPED = Plain()
HOLDERS = [C()]
REGISTRY = {"a": C()}


def swap():
    global SWAPPED
    SWAPPED = make(C)
''',
    "holders": '''\
class Box:
    def __init__(self, inner):
        self.inner = inner


class Box2:
    def __init__(self, inner):
        self.a = Box(inner)


class Giver:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def give(value):
    return value
''',
    "managers": '''\
import contextlib


class Entering:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self.value

    def __exit__(self, *error):
        return False


class Adder:
    def __add__(self, other):
        return other


@contextlib.contextmanager
def entering(value):
    yield value
''',
    "coroutines": '''\
async def aw(value):
    return value


async def agen(value):
    yield value


def gen(value):
    yield value
    return value
''',
    "functions": '''\
from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog


def g(key=None, name=None):
    install_dataset_from_catalog(key, name)
''',
    "webapp": '''\
from flask import Flask

from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog


class App(Flask):
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)
''',
    "worker": '''\
import threading

from utk_curio.backend.app.datasets.install.installer import install_dataset_from_catalog


class Worker(threading.Thread):
    def g(self, key=None, name=None):
        install_dataset_from_catalog(key, name)
''',
}
#: The names a form imports from each module of the library.
SWEEP_NAMES = {
    "core": "C Plain make",
    "sub": "Sub",
    "failing": "Failing make_failing",
    "protocols": "Store Keeper make_store make_keeper",
    "abstracts": "Abstract Concrete make_abstract",
    "registered": "Registered Virtual make_virtual Recorded Record make_record",
    "generic": "Gen",
    "factories": "make_c new_c pick again maybe_c cached_c",
    "fresh": "Fresh",
    "decorators": "logged",
    "elsewhere": "HOLDER MADE PLAIN MIXED EITHER SWAPPED HOLDERS REGISTRY",
    "holders": "Box Box2 Giver give",
    "managers": "Entering Adder entering",
    "coroutines": "aw agen gen",
}
#: The module another module binds a form's name in (``THING``, ``held``),
#: and one that imports that name from it.
SWEEP_OTHER = "datasets/application/other.py"
SWEEP_THIRD = "datasets/application/third.py"

#: The import of each name a form may use, put at the top of its module.
SWEEP_IMPORTS = {
    **{name: f"from {SWEEP_PACKAGE}.{module} import {name}"
       for module, names in SWEEP_NAMES.items() for name in names.split()},
    **{module: f"from {SWEEP_PACKAGE} import {module}" for module in ("elsewhere", "functions")},
    "store": "from flask import g as store",
    "current_app": "from flask import current_app",
    "common": "from utk_curio import common",
    "cast": "from typing import cast",
    "Optional": "from typing import Optional",
    "Union": "from typing import Union",
    "Any": "from typing import Any",
    "Annotated": "from typing import Annotated",
    "NamedTuple": "from typing import NamedTuple",
    "dataclass": "from dataclasses import dataclass",
    "functools": "import functools",
    "contextlib": "import contextlib",
    "threading": "import threading",
}


#: What the lever answers of a form, by whether a function of it catches
#: the copy's error and whether one names ``g`` on a value it cannot tell.
SWEEP_ANSWERS = {(True, False): "followed", (False, True): "untold", (True, True): "both", (False, False): "neither"}


class _Value(NamedTuple):
    """What a form binds its name to: its expression and what the lever
    answers of ``g`` named on it; the class an annotation of it names, the
    abstract class it comes from and whether the ``Protocol`` ``Store`` fits
    it; a value of it to raise; whether it reads the parameter ``value``; and
    the modules it needs beside the library."""

    expr: str
    answer: str
    cls: str | None = None
    abstract: str | None = None
    proto: bool = False
    raises: str | None = None
    param: bool = False
    modules: tuple[str, ...] = ()


SWEEP_VALUES = {
    "ctor": _Value("C()", "followed", "C", proto=True, raises="Failing()"),
    "subclass": _Value("Sub()", "followed", "Sub", proto=True),
    "factory-annotated": _Value("make_c()", "followed", "C", proto=True, raises="make_failing()"),
    "factory-returns-ctor": _Value("new_c()", "followed", "C", proto=True),
    "factory-opaque": _Value("make(C)", "untold", "C", proto=True, raises="make(Failing)"),
    "factory-mixed-returns": _Value("pick(True)", "untold", "C", proto=True),
    "factory-annotated-protocol": _Value("make_store()", "untold", "C", proto=True),
    "abc-inherited": _Value("make_abstract()", "followed", "Concrete", "Abstract", proto=True),
    "abc-registered": _Value("make_virtual()", "followed", "Virtual", "Registered", proto=True),
    "generic-ctor": _Value("Gen[Plain]()", "followed", "Gen[Plain]", proto=True),
    "class-itself": _Value("C", "followed", "type[C]"),
    "program-module": _Value("functions", "followed"),
    "program-function": _Value("make", "neither"),
    "literal": _Value("'text'", "neither", "str"),
    "outside-exact": _Value("store", "neither"),
    "outside-own-subclass": _Value("current_app", "untold", modules=("webapp",)),
    "outside-attr-g": _Value("store.holder", "untold", "C", proto=True),
    "outside-attr-app": _Value("current_app.holder", "untold", "C", proto=True),
    "outside-extension": _Value('current_app.extensions["holder"]', "untold", "C", proto=True),
    "unknown-parameter": _Value("value", "untold", "C", proto=True, param=True),
    "cast": _Value("cast(C, value)", "untold", "C", proto=True, param=True),
    "elsewhere-ctor": _Value("HOLDER", "followed", "C", proto=True),
    "elsewhere-opaque": _Value("MADE", "untold", "C", proto=True),
    "elsewhere-mixed": _Value("MIXED", "untold", "C", proto=True),
    "elsewhere-told-and-untold": _Value("EITHER", "both", "C", proto=True),
    "elsewhere-global": _Value("SWAPPED", "untold", "C", proto=True),
    "module-dot-ctor": _Value("elsewhere.HOLDER", "followed", "C", proto=True),
    "module-dot-opaque": _Value("elsewhere.MADE", "untold", "C", proto=True),
    "module-dot-global": _Value("elsewhere.SWAPPED", "untold", "C", proto=True),
    "partial": _Value("functools.partial(C)()", "untold", "C", proto=True),
    "list-item": _Value("HOLDERS[0]", "untold", "C", proto=True),
    "list-iterated": _Value("next(iter(HOLDERS))", "untold", "C", proto=True),
    "dict-item": _Value('REGISTRY["a"]', "untold", "C", proto=True),
    "thread-made": _Value("threading.Lock()", "untold"),
    "thread-current": _Value("threading.current_thread()", "untold", modules=("worker",)),
    "factory-recursive": _Value("again(False)", "followed", "C", proto=True),
    "factory-bare-return": _Value("maybe_c(True)", "followed", "C", proto=True),
    "coroutine-made": _Value("aw(C())", "neither"),
    "generator-made": _Value("gen(C())", "neither"),
    "ctor-with-new": _Value("Fresh()", "untold", "Fresh", proto=True),
    "program-decorated-function": _Value("entering", "untold"),
    "factory-under-a-plain-decorator-call": _Value("cached_c()", "followed", "C", proto=True),
    "factory-annotated-generic-protocol": _Value("make_keeper()", "untold", "C", proto=True),
    "abc-registered-by-a-decorator": _Value("make_record()", "followed", "Record", "Recorded", proto=True),
    "outside-name-of-curios-own-package": _Value("common", "neither", modules=("sub",)),
}
#: The values whose answer turns on what a function or a class of the
#: program is: a call of a factory that calls itself, of one with a bare
#: ``return``, of one under a plain decorator's call, of one a generic
#: ``Protocol`` annotates, of one an abstract class annotates that registers
#: a class by a decorator, of a coroutine's and of a generator's maker, and
#: of a class with ``__new__``; a function under a decorator; and a name
#: from outside :data:`APP` in Curio's own package, where a class of the
#: program comes from another. Each is crossed with every construct, with
#: no second binding.
SWEEP_CALLED_VALUES = ("factory-recursive", "factory-bare-return", "coroutine-made", "generator-made", "ctor-with-new",
                       "program-decorated-function", "factory-under-a-plain-decorator-call",
                       "factory-annotated-generic-protocol", "abc-registered-by-a-decorator",
                       "outside-name-of-curios-own-package")
#: The values a scope that only binds, and an attribute, are crossed with.
SWEEP_FEW_VALUES = ("ctor", "factory-opaque", "factory-mixed-returns", "class-itself", "program-function", "literal",
                    "elsewhere-ctor", "outside-exact", "outside-attr-g", "generic-ctor", "abc-registered")


class _Bound(NamedTuple):
    """What a construct writes to bind the name: the statements before the
    use, the block headers the use sits in, the declarations, the
    function's parameters, the expression over the name that reads the value back, a template of
    the whole call, the other module's statements, where the value is
    written (``scope``, a ``parameter``, the ``module``, the ``other``
    module), whether the function is a coroutine, and the name."""

    pre: tuple[str, ...] = ()
    opens: tuple[tuple[str, ...], ...] = ()
    decls: tuple[str, ...] = ()
    sig: str | None = None
    base: str = "{n}"
    call: str | None = None
    other: tuple[str, ...] = ()
    site: str = "scope"
    is_async: bool = False
    name: str = "held"


def _annotated(template: str, needs: str = "cls"):
    def bind(value: _Value, embedded: str) -> _Bound | None:
        wanted = {"cls": value.cls, "abstract": value.abstract, "proto": "Store" if value.proto else None}[needs]
        return _Bound(pre=(template.format(cls=wanted, v=embedded),)) if wanted else None
    return bind


def _parameter(annotation: str | None = None, *, needs: str = "cls", sig: str = "{p}, key, name", base: str = "{n}"):
    def bind(value: _Value, _embedded: str) -> _Bound | None:
        wanted = {"cls": value.cls, "abstract": value.abstract, "proto": "Store" if value.proto else None,
                  "none": "-"}[needs]
        if not wanted:
            return None
        parameter = "held" if annotation is None else f"held: {annotation.format(cls=wanted)}"
        return _Bound(sig=sig.format(p=parameter), base=base, site="parameter")
    return bind


def _raised(handler: str):
    def bind(value: _Value, embedded: str) -> _Bound | None:
        if not value.raises or embedded != value.expr:
            return None
        return _Bound(opens=(("try:", f"    raise {value.raises}", f"except {handler} as held:"),))
    return bind


def _imported(statement: str, base: str = "{n}", name: str = "held"):
    def bind(_value: _Value, embedded: str) -> _Bound:
        return _Bound(pre=(statement,), base=base, other=(f"THING = {embedded}",), site="other", name=name)
    return bind


def _opened(*header: str, call: str | None = None, is_async: bool = False):
    def bind(_value: _Value, embedded: str) -> _Bound:
        if call is not None:
            return _Bound(call=call.format(v=embedded))
        return _Bound(opens=(tuple(line.format(v=embedded) for line in header),), is_async=is_async)
    return bind


def _statements(*lines: str, decls: tuple[str, ...] = (), base: str = "{n}"):
    def bind(_value: _Value, embedded: str) -> _Bound:
        return _Bound(pre=tuple(line.format(v=embedded) for line in lines), decls=decls, base=base)
    return bind


#: Each construct that binds the name: what it writes for a value, or None
#: where Python cannot bind it that way; whether a scope that only binds can
#: hold it; and what it makes of the value's answer: ``keep`` it, ``derived``
#: (kept, the receiver an expression over the name), ``annotated``
#: (followed where the annotation names the value's class, else kept),
#: ``parameter`` (followed where the annotation names it, else untold),
#: ``nothing`` (a tuple or a dict, which has no ``g``: neither), or
#: ``untold``.
SWEEP_CONSTRUCTS = {
    "direct": (lambda _value, embedded: _Bound(base=embedded), False, "keep"),
    "assign": (_statements("held = {v}"), True, "keep"),
    "assign-annotated-class": (_annotated("held: {cls} = {v}"), True, "annotated"),
    "assign-annotated-string": (_annotated('held: "{cls}" = {v}'), True, "annotated"),
    "assign-annotated-optional": (_annotated("held: Optional[{cls}] = {v}"), True, "annotated"),
    "assign-annotated-or-none": (_annotated("held: {cls} | None = {v}"), True, "annotated"),
    "assign-annotated-union-string-part": (_annotated('held: Union[Plain, "{cls}"] = {v}'), True, "annotated"),
    "assign-annotated-annotated": (_annotated('held: Annotated[{cls}, "x"] = {v}'), True, "annotated"),
    "assign-annotated-abstract": (_annotated("held: {cls} = {v}", "abstract"), True, "annotated"),
    "assign-annotated-protocol": (_annotated("held: {cls} = {v}", "proto"), True, "keep"),
    "assign-annotated-any": (_statements("held: Any = {v}"), True, "keep"),
    "assign-augmented": (_statements("held = Adder()", "held += {v}"), True, "untold"),
    "assign-chained": (_statements("held = spare = {v}"), True, "keep"),
    "assign-tuple": (_statements("held, spare = {v}, None"), True, "untold"),
    "assign-starred": (_statements("held, *spare = {v}, None"), True, "untold"),
    "assign-starred-itself": (_statements("spare, *held = None, {v}"), True, "untold"),
    "walrus": (_statements("(held := {v})"), True, "keep"),
    "walrus-in-a-comprehension": (_statements("[(held := {v}) for _ in [0]]"), True, "keep"),
    "walrus-in-a-default": (_statements("def maker(given=(held := {v})):", "    return given"), True, "keep"),
    "for": (_opened("for held in [{v}]:"), True, "untold"),
    "for-tuple": (_opened("for held, spare in [({v}, None)]:"), True, "untold"),
    "async-for": (_opened("async for held in agen({v}):", is_async=True), False, "untold"),
    "with-itself": (_opened("with {v} as held:"), True, "untold"),
    "with-outside-manager": (_opened("with contextlib.nullcontext({v}) as held:"), True, "untold"),
    "with-program-function": (_opened("with entering({v}) as held:"), True, "untold"),
    "with-program-class": (_opened("with Entering({v}) as held:"), True, "untold"),
    "async-with-itself": (_opened("async with {v} as held:", is_async=True), False, "untold"),
    "async-with-program-class": (_opened("async with Entering({v}) as held:", is_async=True), False, "untold"),
    "except-its-class": (_raised("Failing"), False, "untold"),
    "except-broad": (_raised("Exception"), False, "untold"),
    "comprehension-target": (_opened(call="[{{call}} for held in [{v}]]"), False, "untold"),
    "generator-target": (_opened(call="list({{call}} for held in [{v}])"), False, "untold"),
    "lambda-parameter": (_opened(call="(lambda held: {{call}})({v})"), False, "untold"),
    "match-capture": (_opened("match {v}:", "    case held:"), True, "untold"),
    "match-class-as": (_opened("match {v}:", "    case object() as held:"), True, "untold"),
    "match-sequence": (_opened("match [{v}]:", "    case [held]:"), True, "untold"),
    "match-mapping-rest": (_opened('match {{"a": {v}}}:', "    case {{**held}}:"), True, "untold"),
    "parameter-bare": (_parameter(needs="none"), False, "untold"),
    "parameter-annotated-class": (_parameter("{cls}"), False, "parameter"),
    "parameter-annotated-string": (_parameter('"{cls}"'), False, "parameter"),
    "parameter-annotated-optional": (_parameter("Optional[{cls}]"), False, "parameter"),
    "parameter-annotated-or-none": (_parameter("{cls} | None"), False, "parameter"),
    "parameter-annotated-protocol": (_parameter("{cls}", needs="proto"), False, "untold"),
    "parameter-annotated-abstract": (_parameter("{cls}", needs="abstract"), False, "parameter"),
    "parameter-annotated-union-string-part": (_parameter('Union[Plain, "{cls}"]'), False, "parameter"),
    "parameter-annotated-annotated": (_parameter('Annotated[{cls}, "x"]'), False, "parameter"),
    "parameter-annotated-any": (_parameter("Any", needs="none"), False, "untold"),
    "parameter-annotated-union-with-an-outside-name": (_parameter("{cls} | str"), False, "untold"),
    "parameter-default-none": (_parameter(needs="none", sig="key, name, {p}=None"), False, "untold"),
    "parameter-default-is-the-value": (
        lambda _value, embedded: _Bound(sig=f"key, name, held={embedded}", site="module"), False, "untold"),
    "parameter-varargs": (_parameter(needs="none", sig="key, name, *held", base="{n}[0]"), False, "untold"),
    "parameter-kwargs": (_parameter(needs="none", sig="key, name, **held", base='{n}["x"]'), False, "untold"),
    "parameter-varargs-itself": (_parameter(needs="none", sig="key, name, *held"), False, "nothing"),
    "parameter-kwargs-itself": (_parameter(needs="none", sig="key, name, **held"), False, "nothing"),
    "parameter-keyword-only": (_parameter(needs="none", sig="key, name, *, {p}"), False, "untold"),
    "parameter-positional-only": (_parameter(needs="none", sig="{p}, /, key, name"), False, "untold"),
    "import-from": (_imported(f"from {SWEEP_PACKAGE}.other import THING as held"), True, "keep"),
    "import-from-relative": (_imported("from .other import THING as held"), True, "keep"),
    "import-module-from": (_imported(f"from {SWEEP_PACKAGE} import other as held", "{n}.THING"), True, "derived"),
    "import-module-as": (_imported(f"import {SWEEP_PACKAGE}.other as held", "{n}.THING"), True, "derived"),
    "import-dotted": (
        _imported(f"import {SWEEP_PACKAGE}.other", f"{SWEEP_PACKAGE}.other.THING", "utk_curio"), True, "untold"),
    "import-from-a-module-not-read": (_statements(f"from {SWEEP_PACKAGE}.unread import THING as held"), True, "untold"),
    "nested-def": (_statements("def held():", "    return {v}", base="{n}()"), True, "derived"),
    "nested-class": (_statements("class held:", "    thing = {v}", base="{n}.thing"), True, "derived"),
    "global-declared": (_statements("held = {v}", decls=("global held",)), False, "keep"),
}


class _Decoy(NamedTuple):
    """A second binding of the name: where it sits in the function (before
    the binding, in a branch, after the use), in an enclosing function, or
    in the module; and whether it tells nothing the lever follows (it binds
    ``Plain``, or a name from elsewhere) or is untold."""

    pre: tuple[str, ...] = ()
    open: str | None = None
    orelse: tuple[str, ...] = ()
    post: tuple[str, ...] = ()
    outer: tuple[str, ...] = ()
    module: tuple[str, ...] = ()
    after: tuple[str, ...] = ()
    untold: bool = False


SWEEP_DECOYS = {
    "none": _Decoy(),
    "same-function-before": _Decoy(pre=("{n} = Plain()",)),
    "same-function-other-branch": _Decoy(open="if key:", orelse=("else:", "    {n} = Plain()")),
    "same-function-branch-not-taken": _Decoy(pre=("if not key:", "    {n} = Plain()")),
    "same-function-after-the-use": _Decoy(post=("{n} = Plain()",)),
    "same-function-deleted-before": _Decoy(pre=("{n} = Plain()", "del {n}")),
    "same-function-untold": _Decoy(pre=("{n} = make(Plain)",), untold=True),
    "enclosing-function": _Decoy(outer=("{n} = Plain()",)),
    "enclosing-function-untold": _Decoy(outer=("{n} = make(Plain)",), untold=True),
    "sibling-function": _Decoy(outer=("def sibling():", "    {n} = Plain()", "    return {n}")),
    "module-assign": _Decoy(module=("{n} = Plain()",)),
    "module-assign-untold": _Decoy(module=("{n} = make(Plain)",), untold=True),
    "module-import-outside": _Decoy(module=("from flask import g as {n}",)),
    "module-function": _Decoy(module=("def {n}():", "    return Plain()")),
    "module-class": _Decoy(module=("class {n}(Plain):", "    pass")),
    "module-import-told": _Decoy(module=(f"from {SWEEP_PACKAGE}.elsewhere import PLAIN as {{n}}",)),
    "module-import-program-module": _Decoy(module=(f"from {SWEEP_PACKAGE} import elsewhere as {{n}}",)),
    "import-in-another-function": _Decoy(after=("def another():", "    from flask import g as {n}", "    return {n}")),
}
#: The second binding of the name in a scope that only binds it, before it,
#: in its other branch or after it, which tells ``Plain`` or is untold; or
#: one a function or a class it holds makes, declaring the name ``global``
#: in a module and ``nonlocal`` in a function (``{decl}``), which is untold.
SWEEP_SCOPE_DECOYS = {
    "none": ((), ()),
    "same-scope-before": (("{n} = Plain()",), ()),
    "same-scope-other-branch": (("if not {flag}:", "    {n} = Plain()", "else:"), ()),
    "same-scope-after": ((), ("if not {flag}:", "    {n} = Plain()")),
    "same-scope-untold": (("{n} = make(Plain)",), ()),
    "nested-function-untold": ((), ("def fill():", "    {decl} {n}", "    {n} = make(Plain)")),
    "nested-class-untold": ((), ("class Fill:", "    {decl} {n}", "    {n} = make(Plain)")),
}
#: The second bindings crossed with the assignment alone.
SWEEP_NESTED_DECOYS = ("nested-function-untold", "nested-class-untold")


class _Expr(NamedTuple):
    """A receiver's expression: how the value is wrapped where it is bound
    (``{v}``), the receiver over what reads it back (``{r}``), a statement
    before the use, a template of the whole call, and whether the function
    is a coroutine."""

    embed: str = "{v}"
    recv: str = "{r}"
    pre: tuple[str, ...] = ()
    call: str | None = None
    is_async: bool = False


def _expr_and_attribute(name: str, recv: str, embed: str = "{v}", **more) -> dict[str, _Expr]:
    """The expression *name*, and an attribute of it."""
    return {name: _Expr(embed, recv, **more),
            f"attribute-of-{name}": _Expr(embed.format(v="Box({v})"), f"{recv}.inner", **more)}


SWEEP_EXPRS = {
    "name": _Expr(),
    "attribute-one-level": _Expr("Box({v})", "{r}.inner"),
    "attribute-two-levels": _Expr("Box2({v})", "{r}.a.inner"),
    **_expr_and_attribute("subscript", "{r}[0]", "[{v}]"),
    **_expr_and_attribute("call-result", "{r}()", "(lambda: {v})"),
    **_expr_and_attribute("method-result", "{r}.get()", "Giver({v})"),
    **_expr_and_attribute("conditional", "({r} if key else None)"),
    **_expr_and_attribute("boolean-or", "({r} or None)"),
    **_expr_and_attribute("walrus", "(taken := {r})"),
    **_expr_and_attribute("await", "(await {r})", "aw({v})", is_async=True),
    **_expr_and_attribute("lambda-result", "(lambda: {r})()"),
    **_expr_and_attribute("dict-literal-read", '{{"a": {r}}}["a"]'),
    **_expr_and_attribute("list-literal-read", "[{r}][0]"),
    "unpacked": _Expr(pre=("first, second = {r}, None",), recv="first"),
    "attribute-of-unpacked": _Expr("Box({v})", "first.inner", pre=("first, second = {r}, None",)),
    "comprehension-element": _Expr(call="[each.g(key, name) for each in [{r}]]"),
    "attribute-of-comprehension-element": _Expr("Box({v})", call="[each.inner.g(key, name) for each in [{r}]]"),
    "return-value-through-a-local": _Expr(pre=("local = give({r})",), recv="local"),
    "attribute-of-return-value-through-a-local": _Expr("Box({v})", "local.inner", pre=("local = give({r})",)),
}


def _indent(lines, level: int) -> list[str]:
    return [("    " * level + line) if line else line for line in lines]


#: The use of the receiver: a call of ``g`` whose error is caught.
SWEEP_TRY = ("try:", "    {call}", "except Exception:", "    logger.warning('not copied')")


def _with_imports(body: str) -> str:
    """*body*, a module's text, under the imports of the names it reads."""
    lines = sorted({SWEEP_IMPORTS[name] for name in re.findall(r"[A-Za-z_]\w*", body) if name in SWEEP_IMPORTS})
    return ("\n".join(lines) + "\n\n" if lines else "") + body


class _Form(NamedTuple):
    """A generated form: its parts, its module's text, the other modules
    of its program, and the answer its parts say the lever gives."""

    parts: tuple[str, ...]
    source: str
    modules: dict[str, str]
    expected: str


def _form(parts: tuple[str, ...], lines: list[str], value: _Value | None, expected: str,
          others: dict[str, str] | None = None) -> _Form:
    """The form *parts* name, whose module is *lines* and whose program
    holds the modules *others*, each module under the imports of the names
    it reads, and the library's modules they import or *value* needs."""
    source = _with_imports("\n".join(lines) + "\n")
    modules = {path: _with_imports(text) for path, text in (others or {}).items()}
    names = {"core", *(value.modules if value else ())}
    todo = [source, *modules.values(), *(SWEEP_LIBRARY[name] for name in names)]
    imports = SWEEP_PACKAGE.replace(".", r"\.") + r"(?:\.(\w+) import | import (\w+))"
    while todo:
        for inside, whole in re.findall(imports, todo.pop()):
            name = inside or whole
            if name in SWEEP_LIBRARY and name not in names:
                names.add(name)
                todo.append(SWEEP_LIBRARY[name])
    modules.update({f"datasets/application/{name}.py": SWEEP_LIBRARY[name] for name in sorted(names)})
    return _Form(parts, source, modules, expected)


def _other(bound: _Bound) -> dict[str, str]:
    """The other module a construct binds the name in, if any."""
    return {SWEEP_OTHER: "\n".join(bound.other) + "\n"} if bound.other else {}


def _bound_answer(construct_kind: str, value: _Value, tells: bool) -> str:
    """What a construct of *construct_kind* makes of *value*'s answer, where
    *tells* says whether its annotation names the value's class."""
    if construct_kind in ("annotated", "parameter") and tells:
        return "followed"
    if construct_kind == "parameter":
        return "untold"
    if construct_kind == "nothing":
        return "neither"
    return "untold" if construct_kind == "untold" else value.answer


def _with_untold(answer: str) -> str:
    """*answer*, with a binding the lever cannot tell beside it."""
    return "both" if answer in ("followed", "both") else "untold"


def _tells(construct: str, value: _Value) -> bool:
    """Whether the annotation *construct* writes for *value* names a class
    of the program: an abstract class or the value's own, but ``str``."""
    return construct.endswith("abstract") or bool(value.cls) and value.cls != "str"


def _function_form(construct: str, value_id: str, decoy_id: str, expr_id: str) -> _Form | None:
    """The form whose function binds the name itself, with a second binding
    *decoy_id*, the receiver *expr_id* over it; None where Python cannot
    write it."""
    value, decoy, expr = SWEEP_VALUES[value_id], SWEEP_DECOYS[decoy_id], SWEEP_EXPRS[expr_id]
    bind, _in_scope, kind = SWEEP_CONSTRUCTS[construct]
    embedded = expr.embed.format(v=value.expr)
    bound = bind(value, embedded)
    if bound is None or (value.param and bound.site in ("module", "other")) \
            or (construct == "direct" and decoy != _Decoy()):
        return None
    if bound.call is not None and (expr.pre or (expr.is_async and bound.call.startswith("(lambda"))):
        return None
    if kind == "nothing" and expr_id != "name":
        # The tuple or the dict holds no value to wrap.
        return None
    n = bound.name
    base = bound.base.format(n=n)
    call = f"{expr.recv.format(r=base)}.g(key, name)" if expr.call is None else expr.call.format(r=base)
    if bound.call is not None:
        call = bound.call.format(call=call)
    sig = bound.sig or "key, name"
    if value.param and bound.site == "scope":
        sig = f"{sig}, value"
    body = [*bound.decls, *(line.format(n=n) for line in decoy.pre)]
    depth = 0
    if decoy.open:
        body.append(decoy.open)
        depth = 1
    body += _indent(bound.pre, depth)
    for header in bound.opens:
        body += _indent(header, depth)
        depth += 1 + (len(header[-1]) - len(header[-1].lstrip())) // 4
    body += _indent([line.format(r=base) for line in expr.pre], depth)
    body += _indent([line.format(call=call) for line in SWEEP_TRY], depth)
    body += [line.format(n=n) for line in (*decoy.orelse, *decoy.post)]
    lines = [line.format(n=n) for line in decoy.module] + ([""] if decoy.module else [])
    level = 1 if decoy.outer else 0
    if decoy.outer:
        lines += ["def outer():", *_indent([line.format(n=n) for line in decoy.outer], 1)]
    lines += _indent([f"{'async ' if bound.is_async or expr.is_async else ''}def f({sig}):", *_indent(body, 1)], level)
    if decoy.outer:
        lines.append("    return f")
    if decoy.after:
        lines += ["", *(line.format(n=n) for line in decoy.after)]
    answer = _bound_answer(kind, value, _tells(construct, value))
    if expr_id != "name":
        answer = "untold"
    # A second binding the lever reads beside the construct's: one in the
    # function, or one of the module for a name the function declares global.
    read = bool(decoy.pre or decoy.orelse or decoy.post) if construct != "global-declared" else bool(
        decoy.module or decoy.pre or decoy.orelse or decoy.post)
    if read and (decoy.untold or kind == "derived"):
        answer = _with_untold(answer)
    return _form((construct, value_id, decoy_id, expr_id), lines, value, answer, _other(bound))


def _scoped(bound: _Bound, decoy: str, level: int, flag: str, decl: str = "global") -> list[str]:
    """A construct's statements in a scope that only binds the name, each
    block it opens holding ``pass``, with the scope's second binding."""
    before, after = SWEEP_SCOPE_DECOYS[decoy]
    lines = [line.format(n=bound.name, flag=flag) for line in before]
    inner = list(bound.pre)
    depth = 0
    for header in bound.opens:
        inner += _indent(header, depth)
        depth += 1 + (len(header[-1]) - len(header[-1].lstrip())) // 4
    if bound.opens:
        inner += _indent(["pass"], depth)
    lines += _indent(inner, 1 if before and before[-1] == "else:" else 0)
    lines += [line.format(n=bound.name, flag=flag, decl=decl) for line in after]
    return _indent(lines, level)


def _use(receiver: str, decls: tuple[str, ...], level: int, name: str) -> list[str]:
    return _indent([*(line.format(n=name) for line in decls),
                    *(line.format(call=f"{receiver}.g(key, name)") for line in SWEEP_TRY)], level)


def _scope_answer(construct: str, value: _Value, decoy: str) -> str:
    """What the lever answers of a name a scope that only binds it binds by
    *construct* to *value*, with the second binding *decoy*."""
    kind = SWEEP_CONSTRUCTS[construct][2]
    answer = _bound_answer(kind, value, _tells(construct, value))
    if decoy != "none" and (decoy.endswith("untold") or kind == "derived"):
        answer = _with_untold(answer)
    return answer


def _statement_bound(construct: str, value: _Value) -> _Bound | None:
    """What *construct* writes in a scope that only binds the name, or None
    where it cannot."""
    bind, in_scope, _kind = SWEEP_CONSTRUCTS[construct]
    bound = bind(value, value.expr) if in_scope else None
    return None if bound is None or bound.call is not None or value.param else bound


#: How the function reads a name an enclosing function binds, or its module.
SWEEP_ENCLOSING_READS = {"closure": (), "nonlocal-declared": ("nonlocal {n}",)}
SWEEP_MODULE_READS = {"global": (), "global-declared": ("global {n}",)}


def _enclosing_form(construct: str, value_id: str, read: str, decoy: str) -> _Form | None:
    """The form whose enclosing function binds the name."""
    value = SWEEP_VALUES[value_id]
    bound = _statement_bound(construct, value)
    if bound is None or (read == "nonlocal-declared" and bound.name != "held"):
        return None
    lines = ["def outer(flag=True):", *_scoped(bound, decoy, 1, "flag", "nonlocal"), "    def f(key, name):",
             *_use(bound.base.format(n=bound.name), SWEEP_ENCLOSING_READS[read], 2, bound.name), "    return f"]
    return _form((construct, value_id, read, decoy), lines, value, _scope_answer(construct, value, decoy),
                 _other(bound))


def _module_form(construct: str, value_id: str, read: str, decoy: str) -> _Form | None:
    """The form whose module binds the name, as it loads."""
    value = SWEEP_VALUES[value_id]
    bound = _statement_bound(construct, value)
    if bound is None:
        return None
    lines = ["FLAG = True", *_scoped(bound, decoy, 0, "FLAG"), "", "def f(key, name):",
             *_use(bound.base.format(n=bound.name), SWEEP_MODULE_READS[read], 1, bound.name)]
    return _form((construct, value_id, read, decoy), lines, value, _scope_answer(construct, value, decoy),
                 _other(bound))


#: How a function or a class of the module binds the module's name after it
#: loads, or stores to an attribute of that name of another value, or to an
#: item of that name of a dict a call returns, and whether the lever reads
#: it as a binding of the module's name: a store through a value it cannot
#: tell may be one through the module. And what the module binds the name
#: to first, with what the lever answers of that alone.
SWEEP_SETTERS = {
    "global-statement": (("def fill():", "    global held", "    held = {v}"), True),
    "class-body-global": (("class Fill:", "    global held", "    held = {v}"), True),
    "module-attribute": (("def fill():", f"    from {SWEEP_PACKAGE} import form as this", "    this.held = {v}"), True),
    "attribute-of-a-value-it-cannot-tell": (("def fill(other):", "    other.held = {v}"), True),
    "attribute-of-another-told-value": (("def fill():", "    Plain().held = {v}"), False),
    "globals-dict": (("def fill():", "    globals()['held'] = {v}"), True),
    "item-of-a-dict-a-call-returns": (("def fill(options):", "    options.setdefault('extra', {{}})['held'] = {v}"),
                                      False),
}
SWEEP_INITIALS = {"none": ((), "untold"), "to-none": (("held = None",), "neither"),
                  "to-plain": (("held = Plain()",), "neither"),
                  "annotated-plain-or-none": (("held: Plain | None = None",), "neither")}


def _setter_form(setter: str, value_id: str, initial: str) -> _Form | None:
    """The form whose module's name a function or a class of the module
    binds later, or that stores to an attribute of that name of another
    value."""
    value = SWEEP_VALUES[value_id]
    if value.param:
        return None
    statements, binds = SWEEP_SETTERS[setter]
    first, alone = SWEEP_INITIALS[initial]
    lines = [*first, "", *(line.format(v=value.expr) for line in statements), "", "def f(key, name):",
             *_use("held", (), 1, "held")]
    return _form((setter, value_id, initial), lines, value, value.answer if binds else alone)


#: How the form reaches a name another module binds: the import, and the
#: receiver; and whether the lever tells it. A package's module is named
#: on the package, whose ``__init__`` binds no name of it.
SWEEP_ACCESSES = {
    "from-import": (f"from {SWEEP_PACKAGE}.other import held", "held", True),
    "from-import-as": (f"from {SWEEP_PACKAGE}.other import held as theirs", "theirs", True),
    "from-import-relative": ("from .other import held", "held", True),
    "module-from": (f"from {SWEEP_PACKAGE} import other", "other.held", True),
    "module-from-relative": ("from . import other", "other.held", True),
    "module-as": (f"import {SWEEP_PACKAGE}.other as theirs", "theirs.held", True),
    "module-dotted": (f"import {SWEEP_PACKAGE}.other", f"{SWEEP_PACKAGE}.other.held", False),
    "through-a-third-module": (f"from {SWEEP_PACKAGE}.third import held", "held", True),
    "package-attribute": ("from utk_curio.backend.app.datasets import application", "application.other.held", True),
}
#: The package of the sweep's modules, as the access through it holds it.
SWEEP_PACKAGE_INIT = "datasets/application/__init__.py"


def _other_module_form(construct: str, value_id: str, access: str, inside: bool, decoy: str) -> _Form | None:
    """The form whose name another module binds, as it loads, read by
    *access*, imported in the module or in the function (*inside*)."""
    value = SWEEP_VALUES[value_id]
    bound = _statement_bound(construct, value)
    if bound is None or bound.other or bound.name != "held" or bound.base != "{n}":
        return None
    statement, receiver, told = SWEEP_ACCESSES[access]
    lines = ([] if inside else [statement, ""]) + ["def f(key, name):"]
    lines += _indent([statement], 1) if inside else []
    lines += _use(receiver, (), 1, "held")
    others = {SWEEP_OTHER: "\n".join(["FLAG = True", *_scoped(bound, decoy, 0, "FLAG")]) + "\n"}
    if access == "through-a-third-module":
        others[SWEEP_THIRD] = f"from {SWEEP_PACKAGE}.other import held\n"
    if access == "package-attribute":
        others[SWEEP_PACKAGE_INIT] = "\n"
    answer = _scope_answer(construct, value, decoy) if told else "untold"
    return _form((construct, value_id, access, "in-the-function" if inside else "in-the-module", decoy), lines,
                 value, answer, others)


class _Attr(NamedTuple):
    """How a class binds its attribute ``inner``: its own statements, its
    ``__init__``'s parameters and statements, its other methods, a function
    outside it, what a construction passes, its decorator and its bases."""

    body: tuple[str, ...] = ()
    init_sig: str = "self"
    init: tuple[str, ...] = ()
    methods: tuple[str, ...] = ()
    outside: tuple[str, ...] = ()
    ctor: str = ""
    decorator: str = ""
    bases: str = ""


def _attr(needs: str = "none", **fields):
    def bind(value: _Value) -> _Attr | None:
        wanted = {"cls": value.cls, "proto": "Store" if value.proto else None, "none": "-"}[needs]
        if not wanted:
            return None
        fill = {"v": value.expr, "cls": wanted}
        return _Attr(**{key: tuple(line.format(**fill) for line in item) if isinstance(item, tuple)
                        else item.format(**fill) for key, item in fields.items()})
    return bind


#: Each binding of the attribute: what it writes for a value, or None where
#: it cannot, and what it makes of the value's answer, as
#: :data:`SWEEP_CONSTRUCTS` says, ``class`` for an annotation of the class's
#: own, which holds alone where it names the value's class, else what its
#: last item says.
SWEEP_ATTRS = {
    "init-assign": (_attr(init=("self.inner = {v}",)), "keep"),
    "init-assign-annotated": (_attr("cls", init=("self.inner: {cls} = {v}",)), "annotated"),
    "init-from-bare-parameter": (_attr(init_sig="self, inner", init=("self.inner = inner",), ctor="{v}"), "untold"),
    "init-from-annotated-parameter": (
        _attr("cls", init_sig="self, inner: {cls}", init=("self.inner = inner",), ctor="{v}"), "parameter"),
    "init-from-protocol-parameter": (
        _attr("proto", init_sig="self, inner: {cls}", init=("self.inner = inner",), ctor="{v}"), "untold"),
    "class-annotation-and-bare-parameter": (
        _attr("cls", body=("inner: {cls}",), init_sig="self, inner", init=("self.inner = inner",), ctor="{v}"),
        "class", "untold"),
    "class-annotation-string-and-bare-parameter": (
        _attr("cls", body=('inner: "{cls}"',), init_sig="self, inner", init=("self.inner = inner",), ctor="{v}"),
        "class", "untold"),
    "class-annotation-protocol-and-bare-parameter": (
        _attr("proto", body=("inner: {cls}",), init_sig="self, inner", init=("self.inner = inner",), ctor="{v}"),
        "untold"),
    "class-annotation-optional-set-later": (
        _attr("cls", body=("inner: Optional[{cls}] = None",), methods=("def fill(self):", "    self.inner = {v}")),
        "class", "keep"),
    "class-assign": (_attr(body=("inner = {v}",)), "keep"),
    "class-assign-annotated": (_attr("cls", body=("inner: {cls} = {v}",)), "class", "keep"),
    "class-assign-annotated-any": (_attr(body=("inner: Any = {v}",)), "keep"),
    "class-assign-tuple": (_attr(body=("inner, spare = {v}, None",)), "untold"),
    "class-for-target": (_attr(body=("for inner in [{v}]:", "    pass")), "untold"),
    "other-method-assign": (_attr(methods=("def fill(self):", "    self.inner = {v}")), "keep"),
    "init-assign-tuple": (_attr(init=("self.inner, self.spare = {v}, None",)), "untold"),
    "init-assign-chained": (_attr(init=("self.inner = self.spare = {v}",)), "keep"),
    "init-assign-augmented": (_attr(init=("self.inner = Adder()", "self.inner += {v}")), "untold"),
    "init-for-target": (_attr(init=("for self.inner in [{v}]:", "    pass")), "untold"),
    "init-with-target": (_attr(init=("with contextlib.nullcontext({v}) as self.inner:", "    pass")), "untold"),
    "init-nested-function-assign": (_attr(init=("def fill():", "    self.inner = {v}", "fill()")), "keep"),
    "init-through-another-name": (_attr(init=("me = self", "me.inner = {v}")), "keep"),
    "init-setattr": (_attr(init=("setattr(self, 'inner', {v})",)), "keep"),
    "init-dunder-setattr": (_attr(init=("self.__setattr__('inner', {v})",)), "keep"),
    "init-object-setattr": (_attr(init=("object.__setattr__(self, 'inner', {v})",)), "keep"),
    "init-lambda-setattr": (_attr(init=("(lambda: setattr(self, 'inner', {v}))()",)), "keep"),
    "init-instance-dict": (_attr(init=("self.__dict__['inner'] = {v}",)), "keep"),
    "set-from-outside": (_attr(outside=("def fill(owner):", "    owner.inner = {v}")), "keep"),
    "property": (_attr(methods=("@property", "def inner(self):", "    return {v}")), "keep"),
    "property-with-setter": (_attr(methods=("@property", "def inner(self):", "    return {v}", "@inner.setter",
                                            "def inner(self, given):", "    pass")), "keep"),
    "property-under-another-decorator": (
        _attr(methods=("@property", "@logged", "def inner(self):", "    return {v}")), "untold"),
    "cached-property": (_attr(methods=("@functools.cached_property", "def inner(self):", "    return {v}")), "keep"),
    "method": (_attr(methods=("def inner(self):", "    return {v}")), "nothing"),
    "method-under-a-decorator": (
        _attr(methods=("@contextlib.contextmanager", "def inner(self):", "    yield {v}")), "untold"),
    "getattr-hook": (_attr(methods=("def __getattr__(self, name):", "    return {v}")), "untold"),
    "dataclass-field": (_attr("cls", body=("inner: {cls}",), decorator="@dataclass", ctor="{v}"), "class", "untold"),
    "dataclass-field-any": (_attr(body=("inner: Any",), decorator="@dataclass", ctor="{v}"), "untold"),
    "namedtuple-field": (_attr("cls", body=("inner: {cls}",), bases="NamedTuple", ctor="{v}"), "class", "untold"),
}
#: The bindings of the attribute the class itself holds, which a read
#: through the class reaches.
SWEEP_CLASS_LEVEL = ("class-assign", "class-assign-annotated", "class-assign-annotated-any", "class-assign-tuple",
                     "class-for-target")

#: A second binding of the attribute, which tells ``Plain`` or is untold,
#: or a store to an attribute of that name of another class, or to an item
#: of that name of a dict another attribute holds, which binds none of the
#: class's.
SWEEP_ATTR_DECOYS = {
    "none": {},
    "another-method-tells": {"methods": ("def reset(self):", "    self.inner = Plain()")},
    "base-class-tells": {"base": ("class Base:", "    def reset(self):", "        self.inner = Plain()")},
    "class-default-tells": {"body": ("inner = Plain()",)},
    "class-default-names-a-class": {"body": ("inner = Plain",)},
    "set-from-outside-tells": {"outside": ("def reset(owner):", "    owner.inner = Plain()")},
    "another-class-sets-its-own": {"outside": ("class Other:", "    def __init__(self):",
                                               "        self.inner = make(Plain)")},
    "another-method-untold": {"methods": ("def reset(self):", "    self.inner = make(Plain)")},
    "dict-item-of-another-attribute": {"methods": ("def reset(self):", "    self.extra = {}",
                                                   "    self.extra['inner'] = make(Plain)")},
}


class _Owner(NamedTuple):
    """How the function reaches the owner of the attribute: where it sits
    (a method of the owner, of a class that comes from it or that it comes
    from, of a class that holds it, or a function of the module), the
    receiver, its header and the statements before the use, what the
    module binds first, whether the use is in a function nested in it,
    whether it reads the class's own attribute alone, and whether the lever
    tells the owner."""

    where: str
    recv: str
    header: str = "def f(self, key, name):"
    pre: tuple[str, ...] = ()
    module: tuple[str, ...] = ()
    nested: bool = False
    class_only: bool = False
    told: bool = True


SWEEP_OWNERS = {
    "self": _Owner("owner", "self.inner"),
    "self-in-a-subclass": _Owner("sub", "self.inner"),
    "self-in-the-base": _Owner("base", "self.inner"),
    "self-in-a-nested-function": _Owner("owner", "self.inner", nested=True),
    "cls": _Owner("owner", "cls.inner", header="@classmethod\ndef f(cls, key, name):", class_only=True),
    "class-name": _Owner("module", "Owner.inner", header="def f(key, name):", class_only=True),
    "self-class": _Owner("owner", "self.__class__.inner", class_only=True, told=False),
    "local-made-here": _Owner("module", "owner.inner", header="def f(owner_args, key, name):",
                             pre=("owner = Owner(*owner_args)",)),
    "parameter-annotated-owner": _Owner("module", "owner.inner", header="def f(owner: Owner, key, name):"),
    "parameter-bare": _Owner("module", "owner.inner", header="def f(owner, key, name):", told=False),
    "module-instance": _Owner("module", "OWNER.inner", header="def f(key, name):", module=("OWNER = Owner({ctor})",)),
    "call-result": _Owner("module", "Owner(*owner_args).inner", header="def f(owner_args, key, name):"),
    "attribute-of-self": _Owner("host", "self.owner.inner"),
}


def _attribute_form(way_id: str, attr_id: str, value_id: str, decoy_id: str) -> _Form | None:
    """The form whose receiver is an attribute of an instance or of a class."""
    value, way, decoy = SWEEP_VALUES[value_id], SWEEP_OWNERS[way_id], SWEEP_ATTR_DECOYS[decoy_id]
    bind, kind, *fallback = SWEEP_ATTRS[attr_id]
    attr = bind(value)
    if attr is None or value.param or (way.class_only and attr_id not in SWEEP_CLASS_LEVEL):
        return None
    bases = [name for name, wanted in (("Above", way.where == "base"), ("Base", "base" in decoy),
                                       (attr.bases, bool(attr.bases))) if wanted]
    if attr.bases and len(bases) > 1:
        return None
    tried = [line.format(call=f"{way.recv}.g(key, name)") for line in SWEEP_TRY]
    if way.nested:
        tried = ["def run():", *_indent(tried, 1), "return run()"]
    use = [*way.header.split("\n"), *_indent([*way.pre, *tried], 1)]
    owner = [attr.decorator] if attr.decorator else []
    owner.append(f"class Owner({', '.join(bases)}):" if bases else "class Owner:")
    body = [*decoy.get("body", ()), *attr.body]
    if attr.init or attr.init_sig != "self":
        body += [f"def __init__({attr.init_sig}):", *_indent(attr.init or ("pass",), 1)]
    body += [*attr.methods, *decoy.get("methods", ())]
    if way.where == "owner":
        body += use
    owner += _indent(body or ["pass"], 1)
    lines: list[str] = []
    if way.where == "base":
        lines += ["class Above:", *_indent(use, 1), ""]
    if "base" in decoy:
        lines += [*decoy["base"], ""]
    lines += owner
    if way.where == "sub":
        lines += ["", "class Heir(Owner):", *_indent(use, 1)]
    if way.where == "host":
        lines += ["", "class Host:", "    def __init__(self, *owner_args):", "        self.owner = Owner(*owner_args)",
                  *_indent(use, 1)]
    for extra in (attr.outside, decoy.get("outside", ())):
        if extra:
            lines += ["", *extra]
    if way.where == "module":
        lines += ["", *(line.format(ctor=attr.ctor) for line in way.module), *use]
    tells = _tells(attr_id, value)
    if not way.told:
        answer = "untold"
    elif kind == "class":
        answer = "followed" if tells else _bound_answer(fallback[0], value, False)
    else:
        answer = _bound_answer(kind, value, tells)
    if decoy_id.endswith("untold") and not (kind == "class" and tells):
        answer = _with_untold(answer)
    return _form((way_id, attr_id, value_id, decoy_id), lines, value, answer)


#: ``self`` and ``cls`` bound otherwise than as a method's first parameter,
#: and as it, a made value in a method of a class that comes from ``C``,
#: which is no ``super()``, a name a method's class binds, which the method
#: reads from its module, a module's name a comprehension reads, and one a
#: walrus in a lambda binds, in the lambda: each with what the lever
#: answers.
SWEEP_SELF_FORMS = {
    "second-parameter-named-cls": (
        "class User:\n    def f(self, cls, key, name):\n        try:\n            cls.g(key, name)\n"
        "        except Exception:\n            logger.warning('not copied')\n", "untold"),
    "static-method-parameter-named-self": (
        "class User:\n    @staticmethod\n    def f(self, key, name):\n        try:\n            self.g(key, name)\n"
        "        except Exception:\n            logger.warning('not copied')\n", "untold"),
    "nested-function-parameter-named-self": (
        "class User:\n    def run(self, held, key, name):\n        def f(self, key, name):\n            try:\n"
        "                self.g(key, name)\n            except Exception:\n"
        "                logger.warning('not copied')\n        return f(held, key, name)\n", "untold"),
    "self-assigned": (
        "class User:\n    def f(self, held, key, name):\n        self = held\n        try:\n"
        "            self.g(key, name)\n        except Exception:\n"
        "            logger.warning('not copied')\n", "untold"),
    "cls-assigned-in-a-class-method": (
        "class User:\n    @classmethod\n    def f(cls, held, key, name):\n        cls = held\n        try:\n"
        "            cls.g(key, name)\n        except Exception:\n"
        "            logger.warning('not copied')\n", "untold"),
    "loop-target-named-self": (
        "class User:\n    def f(self, held, key, name):\n        for self in [held]:\n            try:\n"
        "                self.g(key, name)\n            except Exception:\n"
        "                logger.warning('not copied')\n", "untold"),
    "lambda-parameter-named-self": (
        "class User:\n    def f(self, held, key, name):\n        try:\n"
        "            (lambda self: self.g(key, name))(held)\n        except Exception:\n"
        "            logger.warning('not copied')\n", "untold"),
    "module-function-parameter-named-self": (
        "def f(self, key, name):\n    try:\n        self.g(key, name)\n    except Exception:\n"
        "        logger.warning('not copied')\n", "untold"),
    "method-of-self": (
        "class User(C):\n    def f(self, key, name):\n        try:\n            self.g(key, name)\n"
        "        except Exception:\n            logger.warning('not copied')\n", "followed"),
    "method-of-cls": (
        "class User(C):\n    @classmethod\n    def f(cls, key, name):\n        try:\n"
        "            cls.g(cls(), key, name)\n        except Exception:\n"
        "            logger.warning('not copied')\n", "followed"),
    "method-of-super": (
        "class User(C):\n    def g(self, key=None, name=None):\n        try:\n            super().g(key, name)\n"
        "        except Exception:\n            logger.warning('not copied')\n", "followed"),
    "method-of-a-made-value-in-a-subclass": (
        "class User(C):\n    def f(self, key, name):\n        try:\n            Plain().g(key, name)\n"
        "        except Exception:\n            logger.warning('not copied')\n", "neither"),
    "name-its-class-binds-read-by-a-method": (
        "held = Plain()\n\nclass User:\n    held = make(C)\n\n    def f(self, key, name):\n        try:\n"
        "            held.g(key, name)\n        except Exception:\n            logger.warning('not copied')\n",
        "neither"),
    "module-name-read-in-a-comprehension": (
        "held = C()\n\ndef f(key, name):\n    try:\n        [held.g(key, name) for _ in [0]]\n"
        "    except Exception:\n        logger.warning('not copied')\n", "followed"),
    "module-name-a-lambda-binds-by-a-walrus": (
        "held = C()\n\ndef f(key, name):\n    (lambda: (held := make(Plain)))()\n    try:\n"
        "        held.g(key, name)\n    except Exception:\n        logger.warning('not copied')\n", "followed"),
}

#: The values a name another module binds by each construct, and an
#: attribute each way the function reaches its owner, are crossed with.
SWEEP_TWO_VALUES = ("ctor", "factory-opaque")
#: The second bindings each receiver's expression is crossed with.
SWEEP_EXPR_DECOYS = ("none", "same-function-before", "module-assign", "module-import-outside", "module-class",
                     "module-import-program-module")


def _sweep_blocks() -> dict[str, list]:
    """Each block of the sweep: the forms of each product of parts it
    crosses, as :data:`SWEEP_BLOCKS` says, None where Python cannot write
    one."""
    statements = [name for name, (_bind, in_scope, _kind) in SWEEP_CONSTRUCTS.items() if in_scope]
    values = [value for value in SWEEP_VALUES if value not in SWEEP_CALLED_VALUES]
    others = [(construct, value) for construct in statements for value in SWEEP_TWO_VALUES]
    others += [("assign", value) for value in values if value not in SWEEP_TWO_VALUES]
    exprs = [expr for expr in SWEEP_EXPRS if expr != "name"]
    return {
        "function": [_function_form(construct, value, decoy, "name") for construct in SWEEP_CONSTRUCTS
                     for value in values for decoy in SWEEP_DECOYS],
        "called": [_function_form(construct, value, "none", "name") for construct in SWEEP_CONSTRUCTS
                   for value in SWEEP_CALLED_VALUES],
        "enclosing": [_enclosing_form(construct, value, read, decoy) for construct in statements
                      for value in SWEEP_FEW_VALUES for read in SWEEP_ENCLOSING_READS for decoy in SWEEP_SCOPE_DECOYS
                      if construct == "assign" or decoy not in SWEEP_NESTED_DECOYS],
        "module": [_module_form(construct, value, read, decoy) for construct in statements for value in values
                   for read in SWEEP_MODULE_READS if read == "global" or value in SWEEP_FEW_VALUES
                   for decoy in SWEEP_SCOPE_DECOYS if construct == "assign" or decoy not in SWEEP_NESTED_DECOYS],
        "setter": [_setter_form(setter, value, initial) for setter in SWEEP_SETTERS for value in values
                   for initial in SWEEP_INITIALS],
        "other-module": [_other_module_form(construct, value, access, inside, decoy) for access in SWEEP_ACCESSES
                         for inside in (False, True) for decoy in ("none", "same-scope-before")
                         for construct, value in others],
        "expression": [_function_form(construct, "factory-opaque", decoy, expr) for expr in exprs
                       for decoy in SWEEP_EXPR_DECOYS for construct in SWEEP_CONSTRUCTS]
                      + [_function_form("assign", value, decoy, expr) for expr in exprs for decoy in SWEEP_EXPR_DECOYS
                         for value in values if value != "factory-opaque"],
        "attribute": [_attribute_form("self", attr, value, decoy) for attr in SWEEP_ATTRS
                      for decoy in SWEEP_ATTR_DECOYS for value in values],
        "attribute-owner": [_attribute_form(way, attr, value, decoy) for way in SWEEP_OWNERS if way != "self"
                            for attr in SWEEP_ATTRS for decoy in SWEEP_ATTR_DECOYS for value in SWEEP_TWO_VALUES],
        "self": [_form((name,), [source], None, answer) for name, (source, answer) in SWEEP_SELF_FORMS.items()],
    }


#: What each block of the sweep crosses.
SWEEP_BLOCKS = {
    "function": "the name, bound in the function: every construct, every value and every second binding",
    "called": "the name, bound in the function with no second binding: every construct, for each value whose "
              "answer turns on what a function or a class of the program is",
    "enclosing": "the name, bound in an enclosing function: every construct a scope that only binds can hold, a few "
                 "values, each way to read it and each second binding",
    "module": "the name, bound by its module: every construct a scope that only binds can hold and every value, read "
              "as a global, and a few values for a function that declares it global, with each second binding",
    "setter": "the module's name, bound later by a function or a class of the module, or a store to an attribute "
              "or a dict's item of that name of another value: every way, every value and every first binding",
    "other-module": "the name, bound by another module: each way to reach it, imported in the module or in the "
                    "function, with and without a second binding, for every construct and two values, and for "
                    "every value by an assignment",
    "expression": "each receiver's expression over the name, with a few second bindings: every construct for a "
                  "factory's value, and every value by an assignment",
    "attribute": "an attribute of self: every way to bind it, every value and every second binding",
    "attribute-owner": "an attribute, by each other way the function reaches its owner: every way to bind it, every "
                       "second binding and two values",
    "self": "self and cls, bound as a method's first parameter or otherwise, a made value in a method, a name a "
            "method's class binds, a module's name a comprehension reads, and one a lambda binds by a walrus",
}


@functools.lru_cache(maxsize=None)
def _sweep() -> dict[str, tuple[_Form, ...]]:
    """The forms of each block of the sweep, each form once."""
    found = {}
    for block, forms in _sweep_blocks().items():
        unique: dict[tuple, _Form] = {}
        for form in forms:
            if form is None:
                continue
            first = unique.setdefault((form.source, tuple(sorted(form.modules.items()))), form)
            if first.expected != form.expected:
                raise ValueError(f"one form, two answers: {first.parts} and {form.parts}")
        found[block] = tuple(unique.values())
    return found


def _sweep_answer(form: _Form) -> str:
    """What the lever answers of *form*: whether a function of its module
    catches the copy's error, and whether one names ``g`` on a value the
    lever cannot tell."""
    lever = _form_lever(form.source, form.modules)
    follows = any("catches" in what for (module, _function), what in lever.found.items() if module == SWEEP_FORM)
    untold = any("g" in names for (module, _function), names in lever.untold.items() if module == SWEEP_FORM)
    return SWEEP_ANSWERS[(follows, untold)]


def test_the_sweep_generates_each_part():
    used = {part for forms in _sweep().values() for form in forms for part in form.parts}
    parts = {*SWEEP_VALUES, *SWEEP_CONSTRUCTS, *SWEEP_DECOYS, *SWEEP_SCOPE_DECOYS, *SWEEP_EXPRS, *SWEEP_SETTERS,
             *SWEEP_INITIALS, *SWEEP_ACCESSES, *SWEEP_ATTRS, *SWEEP_ATTR_DECOYS, *SWEEP_OWNERS, *SWEEP_SELF_FORMS,
             *SWEEP_ENCLOSING_READS, *SWEEP_MODULE_READS}

    assert sorted(parts - used) == []
    assert sorted(_sweep()) == sorted(SWEEP_BLOCKS)


@pytest.mark.parametrize("block", list(SWEEP_BLOCKS))
def test_the_lever_answers_each_generated_receiver_as_its_parts_say(block):
    wrong = [f"{'/'.join(form.parts)}: {answer}, its parts say {form.expected}"
             for form in _sweep()[block] for answer in [_sweep_answer(form)] if answer != form.expected]

    assert wrong == []

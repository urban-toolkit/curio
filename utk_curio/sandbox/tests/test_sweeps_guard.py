"""The sweeps and the walks of the folders node code writes go through one
choke point, ``exec_folders.Sweep`` (``isolation/exec_folders.py``): it
opens, lists, reads the status of, reads, changes and removes what a pass
goes through, by descriptor, answers what it read, gone or not read, counts
what it could not read or remove, and lets the pass go on past it.

:data:`REACH` lists the functions of the reach, by module and name, with
what each does: the sweep of old runs' folders, the removal of the runs'
folders no output names any more, the thumbnails of both, the reads of the
saved outputs' records that keep folders, that name the folders a kept
output keeps, that say which folders a delete removes and that find the
folder an invited editor's read goes to, the walks that size or date a
run's folder, the count and the size of an account's cached files, a
cache's look at its collection's folder, the opening of the runs' folders
saved outputs record to the editors each account invited, by a save and by
the look that lists the accounts' stores, looks whether each account's
folder is its own and reads those records, the take-back of what an install
of a node's output that failed wrote in its dataset's folder and the removal
there of the second names the old output's files kept, the start's removal
of what past runs left and its listing of the accounts' folders, its
removal with isolation off of the folders node code's DuckDB spilled in that
processes which ended left, the storage tab's walk, and the module's own
walk and listing of statuses. The scan reads each and checks four rules:

1. **No filesystem call of its own**: no call of ``os``, ``shutil``,
   ``glob`` or ``tempfile`` that reaches a file or a folder, no pathlib
   method that does, and no ``open``, found as ``test_exec_folders_guard``
   finds them.
2. **No folder's own reads**: no call of a folder's methods that open,
   list, read the status of or remove what it holds (:data:`FOLDER_READS`),
   on a folder or through its class (``exec_folders.Folder.scan(folder)``);
   a call of one of those names on ``os``, ``shutil``, ``glob`` or pathlib
   is rule 1's (:data:`FILESYSTEM_MODULES`).
3. **Openers through the sweep**: a function that opens one of those
   folders, or a file in one, by its path or its name (:data:`OPENERS`) is
   referred to only as the first argument of a sweep's ``opened``, but
   where a request opens the folder its walk starts from and answers for
   that open itself, which :data:`STARTS` lists with the number of such
   references. No function of the module that walks or lists through a
   sweep of its own (:data:`OWN_SWEEPS`), whose count its caller does not
   see, is referred to.
4. **A sweep in hand**: each takes a sweep, a parameter named ``sweep``, or
   makes one (``Sweep(...)``).

Each other function of the reach's modules (:data:`MODULES`) that refers to
an opener or to one of :data:`OWN_SWEEPS`, calls a method of
:data:`FOLDER_READS`, or lists a folder by ``os``, ``shutil``, ``glob`` or
pathlib (:data:`LISTINGS`) is one :data:`OUTSIDE` lists, with why it is not
in the reach: one in neither list fails the scan, as does a listed one that
is gone or no longer does one of those. ``exec_folders``, the choke point,
is read for its entries of :data:`REACH` alone.

:func:`test_the_scan_finds_each_way_around_the_sweep` checks that the scan
finds each form the rules refuse, and
:func:`test_the_scan_finds_nothing_through_a_sweep` that it finds none of
those through a sweep.

The scan follows the names of ``os``, ``shutil``, ``glob`` and the module's
functions as ``test_raster_and_crs_readers`` binds them, and a folder's
method and an opener by their own names, whatever they are reached through,
a folder's class among it. It does not follow a function reached through
``getattr`` or under another name.
"""
from __future__ import annotations

import ast
import functools
from collections import Counter
from pathlib import Path

import pytest

from .test_exec_folders_guard import _filesystem_calls
from .test_raster_and_crs_readers import _bindings, _qualified

PACKAGE = Path(__file__).resolve().parents[2]

MEDIA_DIRS = "backend/app/discovery/infrastructure/media_dirs.py"
CACHE = "backend/app/discovery/application/cache_collection.py"
STORAGE = "backend/app/monitor/storage.py"
KEPT = "backend/app/runs/kept.py"
RECORDS = "backend/app/datasets/install/media_records.py"
GRANTS = "backend/app/datasets/install/media_grants.py"
TAKE_BACK = "backend/app/datasets/install/take_back.py"
ACCOUNTS = "sandbox/isolation/account_folders.py"

#: The choke point's module, by path in the package, and its dotted name.
CHOKE = "sandbox/isolation/exec_folders.py"
EXEC = "utk_curio.sandbox.isolation.exec_folders"

#: The modules the scan reads whole.
MODULES = (MEDIA_DIRS, CACHE, STORAGE, KEPT, RECORDS, GRANTS, TAKE_BACK, ACCOUNTS)

#: The functions of the reach, by module and name, with what each does.
REACH = {
    (KEPT, "sweep_kept_media"): "the sweep of old runs' folders, then of the thumbnails of gone runs",
    (KEPT, "forget_kept_media"): "the removal of the runs' folders that the kept outputs that went named",
    (KEPT, "forget_unnamed_media"): "the removal of the runs' folders a deleted saved output recorded",
    (KEPT, "_saved_folders"): (
        "the read of an account's saved outputs' records for those removals, which keeps every folder of the "
        "account while a link is where a dataset's folder or a record belongs"
    ),
    (MEDIA_DIRS, "forget_kept"): "the removal of the runs' folders no output names any more, and their thumbnails",
    (RECORDS, "account_folders"): "the read of an account's saved outputs' records, which the removals of runs' folders keep folders by",
    (RECORDS, "dataflow_folders"): "the read of a dataflow's saved outputs' records, for an invited editor's read",
    (RECORDS, "_store_folders"): "the records of the datasets of an account's store, or of those of one dataflow",
    (RECORDS, "recorded_folders"): "the records of one dataset's folder, read before a delete removes it",
    (RECORDS, "folders_of_data_file"): (
        "the record of a saved output's data file, for the folders a kept output that read it keeps, and for an "
        "invited editor's read"
    ),
    (RECORDS, "_records_under"): "the records in one dataset's folder, opened by its path",
    (RECORDS, "_records_in"): "the records in one dataset's folder, every level down",
    (GRANTS, "_look"): (
        "the listing of the accounts' stores by the look that opens their saved outputs' runs' folders to the "
        "editors each invited, with its read of those records"
    ),
    (TAKE_BACK, "Written._removed"): (
        "the take-back of what an install of a node's output that failed wrote in its dataset's folder, and the "
        "removal there of the second names the old output's files kept"
    ),
    (ACCOUNTS, "open_run_folders"): (
        "the opening of the runs' folders a saved output records to the editors the account invited, by a save "
        "and by the look"
    ),
    (ACCOUNTS, "_open_below"): "the opening of what one run's folder holds, every level down",
    (ACCOUNTS, "_open_file"): "the opening of one file of a run's folder",
    (ACCOUNTS, "handed_over"): (
        "whether an account's folder is its own yet, read for the look that opens its runs' folders"
    ),
    (ACCOUNTS, "_remove_leftovers"): (
        "the start's removal of what past runs left in exec-scratch and at the top of the system's temporary folders"
    ),
    (ACCOUNTS, "_remove_entries_of"): "the removal of what past runs left in one of those folders",
    (ACCOUNTS, "remove_spill_leftovers"): (
        "the start's removal, with isolation off, of the folders node code's DuckDB spilled in that processes which "
        "ended left in exec-scratch"
    ),
    (ACCOUNTS, "_spill_leftovers_removed"): "the removal of each of those folders",
    (ACCOUNTS, "_accounts_to_hand_over"): "the start's listing of the accounts' folders, for its hand-over",
    (MEDIA_DIRS, "_accounts"): "the accounts whose media folders the sweep lists",
    (MEDIA_DIRS, "_homes"): "the folders of a media folder that hold runs' folders, the hosted guests' among them",
    (MEDIA_DIRS, "run_folders"): "each run's folder of each account's media folder",
    (MEDIA_DIRS, "last_written"): "the walk that dates a run's folder",
    (MEDIA_DIRS, "forget_run_folder"): "the removal of a run's folder the sweep found old",
    (MEDIA_DIRS, "forget_gone_runs_thumbnails"): "the sweep of the thumbnails of gone runs",
    (MEDIA_DIRS, "_forget_gone_in"): "one account's thumbnails of gone runs",
    (MEDIA_DIRS, "_runs_there"): "the look-up of the runs' folders an account's thumbnails name",
    (MEDIA_DIRS, "kept_bytes"): "the walk that sizes a run's folder",
    (CACHE, "cached_count"): "the count of a collection's cached files",
    (CACHE, "used_bytes"): "the size of an account's cached files",
    (CACHE, "_cache"): "a cache's look at its collection's folder",
    (CACHE, "_drop_parts"): "the removal of what an earlier cache left half fetched",
    (CACHE, "_read_cached_details"): "the look-up of the cached files whose details a cache reads",
    (CACHE, "_whole"): "whether a cached file is whole",
    (STORAGE, "_walk_everything"): "the storage tab's walk",
    (STORAGE, "_measure"): "one area of the storage tab",
    (STORAGE, "_measure_folder"): "the walk of one folder of the storage tab",
    (STORAGE, "_user_store_sizes"): "each account's store on the storage tab",
    (CHOKE, "walk"): "a walk through a sweep of its own",
    (CHOKE, "statuses"): "a listing of statuses through a sweep of its own",
}

#: The functions of the reach that open the folder their walk starts from
#: themselves, with the number of references to an opener that do so, and
#: who answers for that open.
STARTS = {
    (CACHE, "cached_count"): (
        1, "the count: a folder not handed over yet raises 503, and an open it cannot make counts no files",
    ),
    (CACHE, "used_bytes"): (
        1, "reaching, which answers an open that cannot be made now with 503, as the room's check asks",
    ),
    (CACHE, "_cache"): (
        1, "reaching, as the cache makes the collection's folder it writes in",
    ),
}

#: The functions that open one of those folders, or a file in one, by its
#: path or its name, or list one by its path: the choke point's module's and
#: the media folders' own, and the folder of a collection's cached files.
OPENERS = frozenset({
    "open_base", "folders_in", "users_folder", "account_folder", "account_own_folder",
    "media_folder", "media_file_status", "open_media_file", "_open_media", "_folder_of", "_open_homes",
    "_removed_in", "objects_dir",
})

#: The functions of the choke point's module that walk or list a folder
#: through a sweep of their own.
OWN_SWEEPS = frozenset({"walk", "statuses"})

#: A folder's methods (``exec_folders.Folder``) that open, list, read the
#: status of or remove what it holds.
FOLDER_READS = frozenset({
    "child", "reach", "scan", "folders", "entries", "stat_entry", "remove", "open_fd", "open_file", "take",
})

#: The modules whose functions rule 1 finds as filesystem calls: a call of
#: one of :data:`FOLDER_READS`' names on a value of theirs (``os.remove``)
#: is rule 1's, and rule 2 leaves it alone.
FILESYSTEM_MODULES = frozenset({"os", "shutil", "glob", "pathlib"})

#: The filesystem calls that list a folder or go through a tree, as
#: ``test_exec_folders_guard._filesystem_calls`` names them.
LISTINGS = frozenset({
    "os.scandir", "os.listdir", "os.walk", "os.fwalk", "shutil.rmtree", "shutil.copytree", "glob.glob",
    "glob.iglob", ".iterdir", ".glob", ".rglob", ".walk",
})

#: Why the functions of the start's hand-over of the accounts' folders
#: (``account_folders.hand_over_at_start``) are not in the reach.
HAND_OVER = (
    "the start's hand-over of the accounts' folders, once as the sandbox starts and before any run, which keeps its "
    "own record of what it left: an account it cannot finish is named in its log while the others go on, a failure "
    "that stops it is logged and the start goes on, and the next start tries again what is left"
)

#: The other functions of the reach's modules that reach those folders, or
#: list a folder, by module and name, with why each is not in the reach.
OUTSIDE = {
    **{(ACCOUNTS, name): HAND_OVER for name in (
        "hand_over_at_start", "_the_pass", "_why_it_stays", "_move_into_work",
        "_work_being_made", "_remove_visitors", "_hand_over_tree", "_parent_of",
    )},
    (CACHE, "cached_file"): "names the path of one cached file for a node's run, looked up by its name",
    (CACHE, "cached_names"): "looks up one cached file by its name for a request",
    (CACHE, "objects_dir"): "makes the folder of a collection's cached files and names its path for a node's run",
    (MEDIA_DIRS, "_folder_of"): "reaches one folder by its names for a deleted dataset's removal",
    (MEDIA_DIRS, "_open_homes"): "the folders that hold runs' folders, for a deleted dataset's removal",
    (MEDIA_DIRS, "_open_media"): "opens an account's media folder for the start's removal of the guests' folders",
    (MEDIA_DIRS, "_removed_in"): "removes a deleted dataset's files from one folder",
    (MEDIA_DIRS, "_remove_objects"): (
        "removes the one folder of a deleted dataset's cached files, held while it goes, so no run links a map tile "
        "into it meanwhile: a failure there is the answer of the delete, or of the start's drop, that asked for it"
    ),
    (MEDIA_DIRS, "forget_media"): (
        "removes what a delete, or the start's drop of the hosted guests' uploads, names: one dataset's cached "
        "files and what runs derived of it. A failure there is that caller's answer: a delete answers 503 and "
        "keeps the dataset, and the start's drop keeps the upload for its next start"
    ),
    (MEDIA_DIRS, "forget_visitors"): (
        "removes the one folder the server's start names, the hosted guests': a failure there is the start's, "
        "which logs it and removes the folder at its next start"
    ),
    (MEDIA_DIRS, "handed_over"): "looks whether an account's folder is its own yet, for a request",
    (MEDIA_DIRS, "media_file_status"): "looks up one file by its names for a request",
    (MEDIA_DIRS, "media_folder"): "opens an account's media folder, or a folder in it, by its names: an opener",
    (MEDIA_DIRS, "open_media_file"): "opens one file by its names for a request",
    (ACCOUNTS, "_spill_leftovers_removed_by_path"): (
        "the start's removal, with isolation off, of the folders node code's DuckDB spilled in that processes which "
        "ended left, where the platform has no descriptor-relative calls (Windows): by path, each a real folder by "
        "its own status, following no link and no junction, counted in the start's sweep"
    ),
    (ACCOUNTS, "_empty_by_path"): (
        "the removal by path of what one of those folders holds, every level down, following no link and no "
        "junction, where the platform has no descriptor-relative calls"
    ),
    (KEPT, "_file_identity"): "reads a dataset's files to tell whether they changed: none of them a folder node code writes",
    (KEPT, "packages_fingerprint"): "lists an account's package store to tell whether its packages changed",
}

#: The module of the forms the scan is checked on.
FORM = "form.py"

#: A module of one function of the reach, which returns *form*.
FORM_SOURCE = (
    "import os\n"
    "from pathlib import Path\n"
    "from utk_curio.sandbox.isolation import exec_folders\n"
    "from utk_curio.sandbox.isolation.exec_folders import statuses\n"
    "from utk_curio.backend.app.discovery.infrastructure.media_dirs import media_folder\n\n"
    "def f(sweep, folder, key, name, path):\n"
    "    return {form}\n"
)

#: Each form the rules refuse, with what the scan finds of it.
FORMS = {
    "os.scandir(path)": "call os.scandir",
    "Path(path).iterdir()": "call .iterdir",
    "folder.scan()": "method scan",
    "folder.child(name)": "method child",
    "folder.reach([name])": "method reach",
    "folder.stat_entry(name)": "method stat_entry",
    "folder.remove(name)": "method remove",
    "exec_folders.Folder.scan(folder)": "method scan",
    "exec_folders.walk(folder)": "own sweep walk",
    "statuses(folder)": "own sweep statuses",
    "media_folder(key)": "opener media_folder",
    "exec_folders.open_base(path)": "opener open_base",
    "sweep.opened(exec_folders.open_base, media_folder(key))": "opener media_folder",
}

#: The forms through a sweep, in which the scan finds nothing.
THROUGH = (
    "sweep.opened(media_folder, key)",
    "sweep.opened(exec_folders.open_base, path)",
    "sweep.reached(folder, [name])",
    "sweep.status(folder, name)",
    "sweep.listed(folder)",
    "sweep.folder_names(folder)",
    "sweep.statuses(folder)",
    "sweep.walked(folder)",
    "sweep.read(folder, name)",
    "sweep.held(folder, name)",
    "sweep.grouped(key, name, path)",
    "sweep.removed(folder, name)",
)


def _named(node):
    """The name *node*, a name or an attribute, is reached by; None for
    anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _of_a_filesystem_module(node, bound) -> bool:
    """Whether *node*, the value a method is called on, stands only for
    values of :data:`FILESYSTEM_MODULES`, as the module's imports bind
    them: ``os`` and ``os.path`` do, while a folder, which stands for
    nothing an import binds, and its class, ``exec_folders.Folder``, do
    not."""
    qualified = _qualified(node, bound)
    return bool(qualified) and all(name.split(".")[0] in FILESYSTEM_MODULES for name in qualified)


def _functions(tree):
    """Each function at the top level of *tree*, and each method of a class
    there, as ``(name, node)``, a method named ``Class.method``."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for inner in node.body:
                if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield f"{node.name}.{inner.name}", inner


def _what_it_does(function, bound):
    """What the function *function*, of a module whose imports bind
    *bound*, does to the folders node code writes, functions nested in it
    among it, as a :class:`Counter` by kind: ``call <name>`` for a
    filesystem call, ``method <name>`` for a call of a folder's method of
    :data:`FOLDER_READS`, ``opener <name>`` for a reference to an opener but
    as the first argument of a sweep's ``opened``, ``through opened <name>``
    for one there, ``own sweep <name>`` for a reference to one of
    :data:`OWN_SWEEPS`, and ``sweep`` for a sweep it takes or makes."""
    done = Counter()
    passed = {
        id(node.args[0]) for node in ast.walk(function)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "opened"
        and node.args
    }
    arguments = function.args
    if any(argument.arg == "sweep" for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]):
        done["sweep"] += 1
    own_sweeps = {f"{EXEC}.{name}" for name in OWN_SWEEPS}
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            for name in _filesystem_calls(node, bound):
                done[f"call {name}"] += 1
            func = node.func
            if (
                isinstance(func, ast.Attribute) and func.attr in FOLDER_READS
                and not _of_a_filesystem_module(func.value, bound)
            ):
                done[f"method {func.attr}"] += 1
            if _named(func) == "Sweep":
                done["sweep"] += 1
        if isinstance(getattr(node, "ctx", None), ast.Load):
            name = _named(node)
            if name in OPENERS:
                done[f"{'through opened' if id(node) in passed else 'opener'} {name}"] += 1
            elif own_sweeps & _qualified(node, bound):
                done[f"own sweep {name}"] += 1
    return done


def _done(source, module, functions=None):
    """:func:`_what_it_does` of each function of *source*, the module
    *module*, by ``(module, function)``; of those *functions* names alone,
    when given."""
    tree = ast.parse(source)
    bound = _bindings(tree)
    return {
        (module, name): _what_it_does(function, bound)
        for name, function in _functions(tree)
        if functions is None or (module, name) in functions
    }


def _refused(done):
    """What rules 1, 2 and 4 and the second half of rule 3 refuse of what a
    function does (:func:`_what_it_does`), by kind: ``no sweep`` when it
    neither takes nor makes one."""
    refused = Counter({kind: count for kind, count in done.items() if kind.startswith(("call ", "method ", "own sweep "))})
    if not done["sweep"]:
        refused["no sweep"] += 1
    return refused


def _openers(done):
    """How many references to an opener a function holds but as the first
    argument of a sweep's ``opened`` (:func:`_what_it_does`)."""
    return sum(count for kind, count in done.items() if kind.startswith("opener "))


def _reaches(done):
    """Whether a function that does *done* (:func:`_what_it_does`) reaches
    the folders node code writes: it refers to an opener or to one of
    :data:`OWN_SWEEPS`, calls a method of :data:`FOLDER_READS`, or lists a
    folder (:data:`LISTINGS`)."""
    return any(
        kind.startswith(("opener ", "through opened ", "method ", "own sweep "))
        or (kind.startswith("call ") and kind[len("call "):] in LISTINGS)
        for kind in done
    )


def _source(module):
    return (PACKAGE / module).read_text(encoding="utf-8")


@functools.lru_cache(maxsize=None)
def _found():
    """:func:`_done` of each function of the reach's modules, and of the
    choke point's entries of :data:`REACH`."""
    found = {}
    for module in MODULES:
        found.update(_done(_source(module), module))
    found.update(_done(_source(CHOKE), CHOKE, set(REACH)))
    return found


def _form(source):
    """What the function ``f`` of the module *source* does
    (:func:`_what_it_does`), as a function of the reach."""
    return _done(source, FORM, {(FORM, "f")})[(FORM, "f")]


def test_each_listed_function_is_one_of_its_module():
    found = _found()

    missing = sorted(where for where in [*REACH, *STARTS, *OUTSIDE] if where not in found)

    assert missing == [], f"listed functions their modules do not define: {missing}"
    assert set(STARTS) <= set(REACH), sorted(set(STARTS) - set(REACH))
    assert not set(REACH) & set(OUTSIDE), sorted(set(REACH) & set(OUTSIDE))


def test_the_reach_reaches_the_folders_only_through_a_sweep():
    found = _found()

    refused = {where: dict(_refused(found[where])) for where in REACH if where in found and _refused(found[where])}

    assert refused == {}, f"what the rules refuse, by function: {refused}"


def test_the_reach_opens_a_folder_itself_only_where_a_request_starts_its_walk():
    found = _found()

    opened = {where: _openers(found[where]) for where in REACH if where in found and _openers(found[where])}
    listed = {where: count for where, (count, _who) in STARTS.items()}

    assert opened == listed, f"references to an opener outside a sweep's open, found and listed: {opened}, {listed}"


def test_each_other_function_that_reaches_the_folders_is_listed_outside_the_reach():
    found = {where for where, done in _found().items() if where[0] in MODULES and _reaches(done)} - set(REACH)

    assert found == set(OUTSIDE), (
        f"in neither list: {sorted(found - set(OUTSIDE))}; listed but not found: {sorted(set(OUTSIDE) - found)}"
    )


@pytest.mark.parametrize("form", list(FORMS))
def test_the_scan_finds_each_way_around_the_sweep(form):
    done = _form(FORM_SOURCE.format(form=form))

    found = {**_refused(done), **{kind: count for kind, count in done.items() if kind.startswith("opener ")}}

    assert found == {FORMS[form]: 1}, found
    assert _reaches(done)


@pytest.mark.parametrize("form", THROUGH)
def test_the_scan_finds_nothing_through_a_sweep(form):
    done = _form(FORM_SOURCE.format(form=form))

    assert (dict(_refused(done)), _openers(done)) == ({}, 0), done


def test_the_scan_finds_a_function_of_the_reach_that_has_no_sweep():
    done = _form("def f(folder, name):\n    return folder, name\n")

    assert dict(_refused(done)) == {"no sweep": 1}

"""Where the server builds a path into the folders node code writes, where it
hands something there to an account, and how the module that reaches those
folders by descriptor (``isolation/exec_folders.py``) calls the filesystem.

The scan reads every module of ``utk_curio/backend/app``, ``utk_curio/sandbox``
and ``utk_curio/common`` but their tests, and checks three rules:

1. **Paths are built in listed functions only.** A reference, called or not,
   to a function or a name that builds a path into an account's work or
   media folder, a run's scratch folder or Node's home (:data:`BUILDERS`),
   or to a function that walks a folder by path (:data:`WALKERS`), whatever
   folder it is given, is made outside the module only in the functions
   :data:`ALLOWED` lists, each with the number of references it holds and
   what it does. A function :data:`ALLOWED` lists makes no filesystem call
   of its own: no call of ``os``, ``shutil``, ``glob`` or ``tempfile`` that
   reaches a file or a folder (:data:`PURE` lists those that do not), no
   pathlib method that does (:data:`PATHLIB`), no ``open``, no
   ``send_file``, and no reader of a raster or a dataset as
   ``test_raster_and_crs_readers`` finds them. It names a path for a run's
   request, or for the module to walk, or for a check that refuses it.
2. **Hand-overs.** ``os.chown``, ``os.fchown``, ``os.lchown`` and
   ``shutil.chown`` are referred to only in the module and in the functions
   :data:`HAND_OVERS` lists.
3. **The module's own calls.** Each of its functions makes the filesystem
   calls :data:`MODULE_CALLS` lists, as many as listed. Each ``os.open``
   passes ``O_NOFOLLOW``; each ``stat``, ``chown``, ``chmod`` and ``utime``
   passes ``follow_symlinks=False`` or works on a descriptor; each ``mkdir``,
   ``unlink``, ``rmdir``, ``rename``, ``replace``, ``link``, ``symlink``,
   ``readlink`` and ``scandir`` is relative to a descriptor; ``os.link`` is
   called only in ``Folder.link_in``, before a check of what it linked; and
   there is no ``shutil``, no ``pathlib``, no ``open`` and no pathlib method
   but with ``follow_symlinks=False``. The branches for a folder with no
   descriptor (``if folder.fd is None``, ``if not BY_DESCRIPTOR``), which run
   only where Python has no descriptor-relative calls, are left out of these
   checks; :data:`MODULE_EXCEPTIONS` lists the other calls that differ, each
   with what it does.

A function :data:`ALLOWED` or :data:`HAND_OVERS` lists that is gone, or
holds another count, fails the scan, as does one that refers to a builder or
hands something over and is not listed. So does a builder no module of the
scan defines, and a walker its module does not define.

A reference to a builder counts through its module's name, an alias of that
module, an import of the builder by its name or another, relative imports
among them, and the builder's own module. A reference to a walker counts by
its name, whatever it is reached through: its module, another module that
imports it again, a star import, or an attribute of any name. So does a name
any module of the package gives a walker, by an import with ``as`` or an
assignment at its top level, followed from module to module. Only a
reference that is certainly another function of a walker's name is left
out: one :data:`NAMESAKES` lists, through its module's name or an import
from its module, and a module's own function of that name. A reference to
``os`` or ``shutil`` counts through the same forms
``test_raster_and_crs_readers`` follows.
:func:`test_the_guard_finds_every_alias_form` checks each form, that module's
reader forms among them.

It does not follow a function reached through ``importlib``,
``__import__``, ``sys.modules`` or ``getattr``, nor code that ``eval`` or
``exec`` runs, nor a name that an import binds to a module :data:`NAMESAKES`
names and an assignment then binds to another module.
"""
from __future__ import annotations

import ast
import functools
import os
from collections import Counter
from pathlib import Path

import pytest

from .test_raster_and_crs_readers import FORMS, _bindings, _qualified, _references

PACKAGE = Path(__file__).resolve().parents[2]

#: The folders of the package the scan reads, tests left out.
SCOPES = ("backend/app", "sandbox", "common")

#: The module that reaches the folders node code writes.
MODULE = "sandbox/isolation/exec_folders.py"

#: The functions, and the names, that build a path into those folders.
BUILDERS = frozenset({
    "scratch_root", "scratch_base", "SCRATCH_SUBDIR",
    "user_work_dir", "make_scratch_dir", "prepare_user_work_dir", "prepare_account_work_dir",
    "prepare_visitors_work_dir",
    "media_work_root", "derived_root", "run_folder_beside",
    "objects_dir", "cached_file", "media_dir_for", "path_for_child", "media_file_beneath",
})

#: The functions that walk a folder by path, by name, with the module that
#: defines each: the storage tab's, which open the folder they are given,
#: an area's or the stores', by its path (``exec_folders.open_base``), then
#: walk it by descriptor. Every other size and list of the folders node
#: code writes walks by descriptor from the account's own folder.
WALKERS = {
    "_measure": "backend/app/monitor/storage.py",
    "_user_store_sizes": "backend/app/monitor/storage.py",
}

#: The functions of other modules that have a walker's name, by module and
#: name, with what each does: a reference that is certainly one of them is
#: not a reference to a walker. No module but a walker's own defines a
#: function of a walker's name now; the tests of the scan name one of their
#: own (:data:`FORM_NAMESAKES`).
NAMESAKES = {}

#: The calls that hand a file or a folder to an account.
HAND_OVER_CALLS = frozenset({"os.chown", "os.fchown", "os.lchown", "shutil.chown"})

#: The names of ``os`` that reach no file or folder: path strings, ids,
#: descriptors already open, and constants (a name in capitals is one too).
PURE = frozenset({
    "os.path.join", "os.path.dirname", "os.path.basename", "os.path.split", "os.path.splitext",
    "os.path.abspath", "os.path.normpath", "os.path.isabs", "os.fspath", "os.getuid", "os.geteuid",
    "os.getgid", "os.getegid", "os.getgrouplist", "os.getpid", "os.getenv", "os.environ", "os.environ.get",
    "os.strerror", "os.close", "os.dup", "os.cpu_count", "os.sep", "os.altsep", "os.pathsep", "os.curdir",
    "os.pardir", "os.extsep", "os.linesep", "os.devnull", "os.name", "os.path.sep",
})

#: The pathlib methods that reach a file or a folder, known by name. The
#: module's folders name theirs otherwise (``open_fd``, ``stat_entry``,
#: ``rename_entry``).
PATHLIB = frozenset({
    "exists", "is_dir", "is_file", "is_symlink", "is_mount", "is_socket", "is_fifo", "is_block_device",
    "is_char_device", "iterdir", "glob", "rglob", "walk", "mkdir", "touch", "unlink", "rmdir", "replace",
    "resolve", "samefile", "readlink", "symlink_to", "hardlink_to", "chmod", "lchmod", "lstat", "owner",
    "group", "read_text", "read_bytes", "write_text", "write_bytes", "open", "stat", "rename",
})

#: In the module: the calls that pass ``follow_symlinks=False``, unless they
#: work on a descriptor (``os.fstat``) or never follow (``os.lstat``).
NOT_FOLLOWING = frozenset({"os.stat", "os.chown", "os.chmod", "os.utime"})

#: In the module: the calls that are relative to a descriptor.
RELATIVE = frozenset({
    "os.mkdir", "os.makedirs", "os.unlink", "os.remove", "os.rmdir", "os.removedirs", "os.rename",
    "os.renames", "os.replace", "os.link", "os.symlink", "os.readlink", "os.scandir", "os.listdir",
    "os.walk",
})

#: Each function outside the module that refers to a builder, by its module
#: and its name in it, with the number of references it holds and what it does.
ALLOWED = {
    ("backend/app/agents/application/turns/grounding.py", "_session_collections"): (
        1, "names the media folder of an agent's run in the run's request",
    ),
    ("backend/app/common/own_folders.py", "_never_served"): (
        1, "names exec-scratch, beside the shared data folder, through the module, among the folders /file/ never serves",
    ),
    ("backend/app/datasets/install/carry.py", "_kept_folder"): (
        1, "names the folder of the runs' folders in an account's media folder, for the read that points the "
           "rows of that account's copy at its files",
    ),
    ("backend/app/discovery/application/cache_collection.py", "_held_cached"): (
        1, "names a cached file, and the folder below which a read takes it open",
    ),
    ("backend/app/discovery/application/cache_collection.py", "cached_file"): (
        1, "names a cached file the module found, as a node's run names it",
    ),
    ("backend/app/discovery/application/cache_collection.py", "objects_dir"): (
        1, "names a collection's cached files as a node's run names them, the folder made first by the module",
    ),
    ("backend/app/discovery/application/exec_collections.py", "media_dir_for"): (
        1, "names a run's media folder for the run's request",
    ),
    ("backend/app/discovery/application/exec_collections.py", "resolve_collections"): (
        1, "names a collection's cached files in a run's request",
    ),
    ("backend/app/discovery/application/exec_collections.py", "resolve_exec_collections"): (
        1, "names a run's media folder in its request",
    ),
    ("backend/app/discovery/application/media.py", "_held_in_media"): (
        1, "names a file of an account's media folder as the read that draws it takes it open",
    ),
    ("backend/app/discovery/infrastructure/media_dirs.py", "_accounts"): (
        1, "names the folder of the accounts' work folders in exec-scratch, which the module lists",
    ),
    ("backend/app/discovery/infrastructure/media_dirs.py", "derived_root"): (
        1, "names a run's own folder in an account's media folder",
    ),
    ("backend/app/discovery/infrastructure/media_dirs.py", "media_file_beneath"): (
        1, "names a file of an account's media folder, and the folder below which a read takes it open",
    ),
    ("backend/app/discovery/infrastructure/media_dirs.py", "media_work_root"): (
        1, "names an account's media folder, in its work folder",
    ),
    ("backend/app/execution/runner.py", "run_through_node"): (
        1, "names a fresh run's folder for the next node of a slice",
    ),
    ("backend/app/monitor/storage.py", "_roots"): (
        1, "names exec-scratch among the areas the storage tab sizes, which the module walks",
    ),
    ("backend/app/monitor/storage.py", "_walk_everything"): (
        2, "sizes each area and each store from its base, the way to exec-scratch checked for the execution account",
    ),
    ("sandbox/app/worker.py", "_node_duckdb_base"): (
        1, "names exec-scratch, beside the shared data folder, through the module, which makes it when it is not "
           "there, for the run: each DuckDB database a run's code opens with isolation off spills in a folder of "
           "its own in it, named for the database",
    ),
    ("sandbox/app/worker.py", "_node_home"): (
        1, "has Node's home made in exec-scratch and filled by the module, and names it for Node",
    ),
    ("sandbox/app/worker.py", "_stage_package_modules"): (
        1, "has a folder for a run's package modules made by the module, and names it for the run",
    ),
    ("sandbox/app/worker.py", "_stage_files"): (
        1, "has a folder for a run's map tiles and its servers' runs made by the module, and names it for the run",
    ),
    ("sandbox/isolation/account_folders.py", "hand_over_at_start"): (
        1, "names exec-scratch, beside the shared data folder, through the module, for the start's hand-over of "
           "each account's folders, which the module opens",
    ),
    ("sandbox/isolation/account_folders.py", "handed_over"): (
        1, "names exec-scratch through the module, which opens it, to read whether the start handed an "
           "account's folder over",
    ),
    ("sandbox/isolation/account_folders.py", "remove_spill_leftovers"): (
        1, "names exec-scratch, beside the shared data folder, through the module, which opens it, for the start's "
           "removal with isolation off of the folders node code's DuckDB spilled in that processes which ended left; "
           "where the platform has no descriptor-relative calls, for that removal by path",
    ),
    ("sandbox/isolation/runner.py", "_ready_for"): (
        5, "has the scratch folder of a run, or of a call of a package's tool, made and its work folder readied by "
           "the module, and names both for it",
    ),
    ("sandbox/isolation/supervisor.py", "make_scratch_dir"): (
        1, "has a run's scratch folder made in exec-scratch by the module, and names it for the run",
    ),
    ("sandbox/isolation/supervisor.py", "scratch_root"): (
        1, "names exec-scratch, beside the shared data folder, through the module",
    ),
    ("sandbox/isolation/supervisor.py", "user_work_dir"): (
        1, "names an account's work folder in exec-scratch",
    ),
    ("sandbox/reads/__init__.py", "_read_in_a_child"): (
        1, "has a read's folder made, and names it for the read",
    ),
    ("sandbox/reads/__init__.py", "folder_here"): (
        1, "has the folder of a read, or of a call of a package's tool, that the server's process makes made, and "
           "names it for it",
    ),
    ("sandbox/util/results.py", "_curios_folders"): (
        1, "names exec-scratch, beside the shared data folder, through the module, among the folders of Curio's whose "
           "rasters a result keeps under a name of its own",
    ),
    ("sandbox/util/saved_rows.py", "path_in"): (
        1, "names a run's file in an account's media folder for its node, in the rows of that account's copy",
    ),
}

#: Each function outside the module that hands something to an account, with
#: the number of hand-overs it holds and what it does.
HAND_OVERS = {
    ("sandbox/isolation/account_folders.py", "_copy_over"): (
        1, "makes the copy it wrote, on the descriptor it made, the account's whose name of a shared file it replaces",
    ),
    ("sandbox/isolation/account_folders.py", "_hand_over_file"): (
        1, "makes a file of an account's folder its account's at the sandbox's start, on the descriptor it opened "
           "without following",
    ),
    ("sandbox/isolation/account_folders.py", "_hand_over_folder"): (
        1, "makes a folder of an account's folder its account's at the sandbox's start, on its descriptor",
    ),
    ("sandbox/isolation/account_folders.py", "_hand_over_tree"): (
        1, "makes a link of an account's folder its account's at the sandbox's start, relative to its folder's "
           "descriptor, without following it",
    ),
    ("sandbox/util/staging.py", "_take_from_child"): (
        1, "makes a file a run left the server's own, on the descriptor it opened without following",
    ),
}

#: Each function of the module, with the filesystem calls it makes.
MODULE_CALLS = {
    "Folder._hand_over": {"os.fchown": 1},
    "Folder._open_folder": {"os.fstat": 1, "os.open": 1},
    "Folder._unlink": {"os.unlink": 2},
    "Folder.child": {"os.makedirs": 1, "os.mkdir": 1, "os.path.isdir": 1},
    "Folder.copy_in": {"os.fdopen": 1},
    "Folder.create": {"os.fchmod": 2, "os.open": 2},
    "Folder.entries": {"os.scandir": 1},
    "Folder.folders": {".is_dir": 1},
    "Folder.link_in": {"os.fdopen": 1, "os.fstat": 1, "os.link": 2, "os.lstat": 1, "os.stat": 1},
    "Folder.move_in": {"os.fstat": 1},
    "Folder.open_fd": {"os.fstat": 1, "os.open": 1},
    "Folder.open_file": {"os.fdopen": 1},
    "Folder.remove": {"os.rmdir": 2},
    "Folder.rename_entry": {"os.replace": 2},
    "Folder.scan": {"os.scandir": 1},
    "Folder.stat_entry": {"os.lstat": 1, "os.stat": 1},
    "Folder.take": {"os.fchmod": 2, "os.fchown": 2, "os.fstat": 2},
    "Sweep._walk_below": {".is_dir": 1, ".is_file": 1, ".stat": 2},
    "Sweep.folder_names": {".is_dir": 1},
    "Sweep.grouped": {"os.fchmod": 1, "os.fchown": 1, "os.fstat": 1},
    "Sweep.statuses": {".stat": 1},
    "Sweep.walked": {"os.fstat": 1, "os.stat": 1},
    "_copy_entries": {".is_dir": 1, ".is_file": 1},
    "_empty": {".is_dir": 1},
    "_left_to_the_pass": {"os.fstat": 2},
    "_link_docs": {"os.readlink": 2, "os.remove": 1, "os.replace": 1, "os.symlink": 4, "os.unlink": 1},
    "_link_entries": {".is_dir": 1, ".is_file": 1},
    "_link_fixed_copy": {"os.fstat": 1},
    "_make_base": {"os.makedirs": 1},
    "_opened_base": {"os.fstat": 3, "os.open": 3, "os.path.isdir": 1, "os.path.realpath": 1},
    "_set_mode": {"os.fchmod": 1},
    "_settle": {"os.fchown": 1},
    "make_link": {"os.symlink": 2},
    "new_folder": {"os.mkdir": 2},
    "open_regular_file": {"open": 1},
    "open_regular_file.regular_only": {"os.fstat": 1, "os.open": 1},
    "pip_folder": {"tempfile.gettempdir": 1},
    "prepare_account": {"os.fchown": 1, "os.fstat": 1},
    "prepare_holders": {"os.makedirs": 1},
    "regular_file": {"os.lstat": 1},
    "settle_account_folder": {"os.fchmod": 1, "os.fchown": 1, "os.fstat": 1},
    "users_folder": {"os.fstat": 1},
}

#: The module's calls that differ from rule 3, by function and call, with how
#: many there are and what they do.
MODULE_EXCEPTIONS = {
    ("_opened_base", "os.open"): (1, "opens the base as it is named where no execution account is set"),
    ("open_regular_file", "open"): (
        1, "opens a file a run left through an opener that follows no link and refuses anything but a regular file",
    ),
}

#: Each form of a reference to a builder the scan finds, in a function ``f``.
BUILDER_FORMS = {
    "module-name": (
        "from utk_curio.sandbox.isolation import supervisor\n\ndef f(data):\n"
        "    return supervisor.user_work_dir(data, 'key')\n"
    ),
    "import-as": (
        "from utk_curio.sandbox.isolation import supervisor as work\n\ndef f(data):\n"
        "    return work.user_work_dir(data, 'key')\n"
    ),
    "from-import-as": (
        "from utk_curio.sandbox.isolation.supervisor import user_work_dir as work\n\ndef f(data):\n"
        "    return work(data, 'key')\n"
    ),
    "relative-import": "from .media_dirs import derived_root\n\ndef f(key):\n    return derived_root(key, kept='k')\n",
    "lazy-import": "def f(key):\n    from .media_dirs import media_work_root\n\n    return media_work_root(key)\n",
    "not-called": "from .cache_collection import objects_dir\n\ndef f():\n    return objects_dir\n",
    "own-module": "def media_work_root():\n    return []\n\n\ndef f():\n    return media_work_root()\n",
}

#: Each form of a hand-over the scan finds, in a function ``f``.
HAND_OVER_FORMS = {
    "module-name": "import os\n\ndef f(path):\n    os.chown(path, 0, 0)\n",
    "import-as": "import os as system\n\ndef f(fd):\n    system.fchown(fd, 0, 0)\n",
    "from-import-as": "from os import lchown as give\n\ndef f(path):\n    give(path, 0, 0)\n",
    "not-called": "import os\n\ndef f():\n    return os.fchown\n",
    "shutil": "import shutil\n\ndef f(path):\n    shutil.chown(path, 'nobody')\n",
}

#: Each form of a filesystem call the scan finds, in a function ``f``.
CALL_FORMS = {
    "module-name": "import os\n\ndef f(path):\n    return os.listdir(path)\n",
    "submodule": "import os.path\n\ndef f(path):\n    return os.path.isdir(path)\n",
    "from-import-as": "from os import scandir as entries\n\ndef f(path):\n    return entries(path)\n",
    "shutil-import-as": "import shutil as files\n\ndef f(path):\n    files.rmtree(path)\n",
    "passed-not-called": (
        "import functools\nimport os\n\ndef f(path):\n    return functools.partial(os.replace, path)\n"
    ),
    "pathlib-method": "def f(folder):\n    return list(folder.iterdir())\n",
    "open": "def f(path):\n    return open(path, 'rb')\n",
    "send-file": "from flask import send_file\n\ndef f(path):\n    return send_file(path)\n",
    "glob": "import glob\n\ndef f(pattern):\n    return glob.glob(pattern)\n",
}

#: Each form by what the scan finds it as: a builder, a hand-over or a call.
ALIAS_FORMS = {
    "builder": BUILDER_FORMS,
    "hand_over": HAND_OVER_FORMS,
    "call": {**CALL_FORMS, **{f"reader-{name}": source for name, source in FORMS.items()}},
}

#: The walkers the forms below name, as :data:`WALKERS` lists a walker: by
#: name, with the module that defines each. Each reads by descriptor now;
#: the forms need only its name and its module.
FORM_WALKERS = {
    "kept_bytes": "backend/app/discovery/infrastructure/media_dirs.py",
    "last_written": "backend/app/discovery/infrastructure/media_dirs.py",
    "_measure": "backend/app/monitor/storage.py",
}

#: The function of another module with a form walker's name that the forms
#: below name, as :data:`NAMESAKES` lists one. No module defines it; the
#: forms need only its name and its module.
FORM_NAMESAKES = {
    ("sandbox/util/output_files.py", "kept_bytes"): "a function of the store with a walker's name",
}

#: Each form of a reference to a walker the scan finds, in a function ``f``,
#: with the module it is scanned as.
WALKER_FORMS = {
    "module-name": ("backend/app/runs/form.py", (
        "from utk_curio.backend.app.discovery.infrastructure import media_dirs\n\ndef f(folder):\n"
        "    return media_dirs.kept_bytes(folder)\n"
    )),
    "import-as": ("backend/app/runs/form.py", (
        "import utk_curio.backend.app.discovery.infrastructure.media_dirs as dirs\n\ndef f(folder):\n"
        "    return dirs.last_written(folder)\n"
    )),
    "dotted": ("backend/app/runs/form.py", (
        "import utk_curio.backend.app.discovery.infrastructure.media_dirs\n\ndef f(folder):\n"
        "    return utk_curio.backend.app.discovery.infrastructure.media_dirs.kept_bytes(folder)\n"
    )),
    "from-import-as": ("backend/app/runs/form.py", (
        "from utk_curio.backend.app.discovery.infrastructure.media_dirs import kept_bytes as size\n\n"
        "def f(folder):\n    return size(folder)\n"
    )),
    "relative-import": ("backend/app/runs/form.py", (
        "from ..discovery.infrastructure import media_dirs\n\ndef f(folder):\n"
        "    return media_dirs.last_written(folder)\n"
    )),
    "relative-from-import": ("backend/app/runs/form.py", (
        "from ..monitor.storage import _measure\n\ndef f(path):\n    return _measure(path, [1])\n"
    )),
    "not-called": ("backend/app/runs/form.py", (
        "from ..discovery.infrastructure.media_dirs import last_written\n\ndef f():\n    return last_written\n"
    )),
    "own-module": ("backend/app/monitor/storage.py", (
        "def _measure(path, budget):\n    return 0\n\n\ndef f(path):\n    return _measure(path, [1])\n"
    )),
    "star-import": ("backend/app/runs/form.py", (
        "from ..discovery.infrastructure.media_dirs import *\n\ndef f(folder):\n    return last_written(folder)\n"
    )),
    "an-unlisted-function-of-its-name": ("backend/app/runs/form.py", (
        "from .elsewhere import kept_bytes\n\ndef f(folder):\n    return kept_bytes(folder)\n"
    )),
}

#: Each form of a walker reached through other modules of the package that
#: import it again, in a function ``f`` of ``backend/app/runs/form.py``, with
#: those modules, by path, and their source.
RE_EXPORT_FORMS = {
    "by-its-name": (
        "from .relay import kept_bytes\n\ndef f(folder):\n    return kept_bytes(folder)\n",
        {"backend/app/runs/relay.py": "from ..discovery.infrastructure.media_dirs import kept_bytes\n"},
    ),
    "renamed-there": (
        "from .relay import size\n\ndef f(folder):\n    return size(folder)\n",
        {"backend/app/runs/relay.py": "from ..discovery.infrastructure.media_dirs import kept_bytes as size\n"},
    ),
    "assigned-there": (
        "from .relay import size\n\ndef f(folder):\n    return size(folder)\n",
        {"backend/app/runs/relay.py": (
            "from ..discovery.infrastructure import media_dirs\n\nsize = media_dirs.kept_bytes\n"
        )},
    ),
    "its-module-imported-there": (
        "from .relay import media_dirs\n\ndef f(folder):\n    return media_dirs.last_written(folder)\n",
        {"backend/app/runs/relay.py": "from ..discovery.infrastructure import media_dirs\n"},
    ),
    "an-attribute-of-that-module": (
        "from . import relay\n\ndef f(folder):\n    return relay.last_written(folder)\n",
        {"backend/app/runs/relay.py": "from ..discovery.infrastructure.media_dirs import last_written\n"},
    ),
    "a-star-import-of-that-module": (
        "from .relay import *\n\ndef f(path):\n    return measure(path, [1])\n",
        {"backend/app/runs/relay.py": "from ..monitor.storage import _measure as measure\n"},
    ),
    "through-two-modules": (
        "from .outer import size\n\ndef f(folder):\n    return size(folder)\n",
        {
            "backend/app/runs/inner.py": "from ..discovery.infrastructure.media_dirs import kept_bytes as length\n",
            "backend/app/runs/outer.py": "from .inner import length as size\n",
        },
    ),
}

#: Functions that have a walker's name and are certainly not one, which the
#: scan leaves out, in a function ``f`` of ``backend/app/runs/form.py``: one
#: :data:`FORM_NAMESAKES` lists, and the module's own.
NOT_WALKER_FORMS = {
    "module-name": (
        "from utk_curio.sandbox.util import output_files\n\ndef f(art_id):\n"
        "    return output_files.kept_bytes(art_id)\n"
    ),
    "by-its-name": (
        "from utk_curio.sandbox.util.output_files import kept_bytes\n\ndef f(art_id):\n"
        "    return kept_bytes(art_id)\n"
    ),
    "own-function": "def _measure(path):\n    return 0\n\n\ndef f(path):\n    return _measure(path)\n",
    "import-as": (
        "import utk_curio.sandbox.util.output_files as stored\n\ndef f(art_id):\n"
        "    return stored.kept_bytes(art_id)\n"
    ),
    "dotted": (
        "import utk_curio.sandbox.util.output_files\n\ndef f(art_id):\n"
        "    return utk_curio.sandbox.util.output_files.kept_bytes(art_id)\n"
    ),
}


def _builders_bound(tree):
    """The names in *tree* that stand for a builder: a builder its module
    defines or assigns, and what an import of one binds, a relative import
    among them."""
    bound = {
        node.name: node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in BUILDERS
    }
    bound.update({
        target.id: target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name) and target.id in BUILDERS
    })
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            bound.update({alias.asname or alias.name: alias.name for alias in node.names if alias.name in BUILDERS})
    return bound


def _dotted(module):
    """The dotted name of the module *module*, a path in the package."""
    return "utk_curio." + module[: -len(".py")].replace("/", ".")


def _imported_from(node, module):
    """The dotted name of the module that the ``from`` import *node* of the
    module *module* imports from, a relative one resolved."""
    if not node.level:
        return node.module or ""
    package = _dotted(module).split(".")[:-1]
    package = package[: len(package) - (node.level - 1)]
    return ".".join([*package, *([node.module] if node.module else [])])


def _namesake(module, name, namesakes):
    """Whether *name* of the module *module*, a dotted name, is a function
    *namesakes* lists, as :data:`NAMESAKES` does."""
    return any(_dotted(path) == module and listed == name for path, listed in namesakes)


def _alias_bindings(tree, module):
    """The names *tree*, the module *module*, gives a function under another
    name: each import with ``as``, as (the dotted name of the module it
    imports from, the name it imports, the name it binds), and each
    assignment of a name or an attribute at the module's top level, as
    (None, the name assigned, the name it binds)."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = _imported_from(node, module)
            found.update((source, alias.name, alias.asname) for alias in node.names
                         if alias.asname and alias.asname != alias.name)
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Name, ast.Attribute)):
            held = node.value.id if isinstance(node.value, ast.Name) else node.value.attr
            found.update((None, held, target.id) for target in node.targets if isinstance(target, ast.Name))
    return found


def _package_paths():
    """Every module of the package but its tests, by its path in it."""
    found = []
    for root, folders, files in os.walk(PACKAGE):
        folders[:] = sorted(
            folder for folder in folders
            if folder not in {"tests", "node_modules", "frontend", "__pycache__"} and not folder.startswith(".")
        )
        found += [(Path(root) / name).relative_to(PACKAGE).as_posix() for name in sorted(files) if name.endswith(".py")]
    return found


@functools.lru_cache(maxsize=None)
def _package_bindings():
    """:func:`_alias_bindings` of every module of the package but its tests."""
    found = set()
    for path in _package_paths():
        found |= _alias_bindings(ast.parse((PACKAGE / path).read_text(encoding="utf-8")), path)
    return frozenset(found)


@functools.lru_cache(maxsize=None)
def _walker_names(extra, walkers, namesakes):
    """The names that stand for a walker *walkers* names, as (name, module)
    pairs: each walker's own, and each name a module of the package, or
    *extra*, gives one of them (:func:`_alias_bindings`), followed from name
    to name until no new one comes; a function *namesakes* lists, imported
    from its module, gives none."""
    bindings = _package_bindings() | extra
    names = {name for name, _module in walkers}
    while True:
        found = {
            bound for source, held, bound in bindings
            if held in names and not (source is not None and _namesake(source, held, namesakes))
        }
        if found <= names:
            return frozenset(names)
        names |= found


def _namesakes_bound(tree, module, names, walkers, namesakes):
    """What in *tree*, the module *module*, is certainly not a walker though
    it has a walker's name (*names*): the names an import binds to a
    function *namesakes* lists, and the module's own functions of a walker's
    name where it is not that walker's module (*walkers*), unless another
    import there binds the name too; and the names that stand for the module
    of a function *namesakes* lists in every import that binds them, with
    its dotted name."""
    homes = {_dotted(path) for path, _name in namesakes}
    left_out = {
        node.name for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in names and walkers.get(node.name) != module
    }
    others, targets = set(), {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                targets.setdefault(bound, set()).add(alias.name if alias.asname else bound)
        elif isinstance(node, ast.ImportFrom):
            source = _imported_from(node, module)
            for alias in node.names:
                if alias.name == "*":
                    others |= names  # it may bind any of them
                    continue
                bound = alias.asname or alias.name
                targets.setdefault(bound, set()).add(f"{source}.{alias.name}")
                if bound in names:
                    (left_out if _namesake(source, alias.name, namesakes) else others).add(bound)
    modules = {bound: next(iter(held)) for bound, held in targets.items() if len(held) == 1 and held <= homes}
    return left_out - others, modules


def _written(node):
    """The dotted name *node*, a name or an attribute of one, is written as;
    None for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _written(node.value)
        return None if inner is None else f"{inner}.{node.attr}"
    return None


def _walks(node, names, homes, namesakes):
    """Whether the attribute *node* is a reference to a walker: by its name
    (*names*), unless what it is an attribute of is certainly the module of
    a function *namesakes* lists of that name, by a name *homes* binds to
    that module or by the module's dotted name."""
    if node.attr not in names:
        return False
    written = _written(node.value)
    return written is None or not _namesake(homes.get(written, written), node.attr, namesakes)


def _reaches_files(name):
    if name.startswith("os."):
        return name not in PURE and not name.rsplit(".", 1)[1].isupper()
    return name.startswith(("shutil.", "glob.", "tempfile.")) or name in {"io.open", "codecs.open"}


def _filesystem_calls(call, bound):
    """The filesystem calls the call *call* makes, by name; a function of
    ``os`` or ``shutil`` passed to it as an argument counts as one."""
    func = call.func
    qualified = _qualified(func, bound)
    names = [name for name in qualified if _reaches_files(name)]
    if isinstance(func, ast.Name) and func.id == "open" and "open" not in bound:
        names.append("open")
    if getattr(func, "id", None) == "send_file" or getattr(func, "attr", None) == "send_file":
        names.append("send_file")
    if isinstance(func, ast.Attribute) and func.attr in PATHLIB and not qualified:
        names.append(f".{func.attr}")
    for argument in [*call.args, *(keyword.value for keyword in call.keywords)]:
        if isinstance(argument, (ast.Name, ast.Attribute)):
            names += [name for name in _qualified(argument, bound) if _reaches_files(name)]
    return names


def _scan(source, module, others=None, walkers=None, namesakes=None):
    """What each function of *source* holds, by kind and by ``(module,
    function)``, the function named with those it is nested in and
    ``<module>`` outside any: ``builder``, its references to a builder or a
    walker, the walkers *walkers* names (:data:`WALKERS` unless given) and
    the functions of their names *namesakes* lists (:data:`NAMESAKES` unless
    given) left out; ``hand_over``, its hand-overs; ``call``, its filesystem
    calls, a reader among them. Each is a :class:`Counter` by name. *source*
    and *others*, modules of the package by path with their source, give
    names to walkers as the package's own modules do (:func:`_walker_names`)."""
    walkers = WALKERS if walkers is None else walkers
    namesakes = NAMESAKES if namesakes is None else namesakes
    tree = ast.parse(source)
    bound = _bindings(tree)
    builders = _builders_bound(tree)
    given = _alias_bindings(tree, module)
    for path, text in (others or {}).items():
        given |= _alias_bindings(ast.parse(text), path)
    names = _walker_names(frozenset(given - _package_bindings()), frozenset(walkers.items()), frozenset(namesakes))
    left_out, homes = _namesakes_bound(tree, module, names, walkers, namesakes)
    found = {"builder": {}, "hand_over": {}, "call": {}}

    def count(kind, scope, name):
        found[kind].setdefault((module, ".".join(scope) or "<module>"), Counter())[name] += 1

    def visit(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = [*scope, node.name]
        elif isinstance(node, ast.Attribute) and (node.attr in BUILDERS or _walks(node, names, homes, namesakes)):
            count("builder", scope, node.attr)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in builders:
            count("builder", scope, builders[node.id])
        elif (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names
              and node.id not in left_out):
            count("builder", scope, node.id)
        if isinstance(node, (ast.Name, ast.Attribute)):
            for name in _qualified(node, bound) & HAND_OVER_CALLS:
                count("hand_over", scope, name)
        if isinstance(node, ast.Call):
            for name in _filesystem_calls(node, bound):
                count("call", scope, name)
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, [])
    for where, held in _references(source, module).items():
        found["call"].setdefault(where, Counter())["a reader"] += held
    return found


def _modules():
    return sorted(
        path
        for scope in SCOPES
        for path in (PACKAGE / scope).rglob("*.py")
        if "tests" not in path.relative_to(PACKAGE).parts
    )


@functools.lru_cache(maxsize=None)
def _found():
    """:func:`_scan` of every module the scan reads."""
    found = {"builder": {}, "hand_over": {}, "call": {}}
    for path in _modules():
        for kind, held in _scan(path.read_text(encoding="utf-8"), path.relative_to(PACKAGE).as_posix()).items():
            found[kind].update(held)
    return found


def _by_path(test):
    """Whether *test* chooses the branch for a folder with no descriptor."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return isinstance(test.operand, ast.Name) and test.operand.id == "BY_DESCRIPTOR"
    return any(
        isinstance(node, ast.Compare)
        and isinstance(node.left, ast.Attribute)
        and node.left.attr == "fd"
        and [type(op) for op in node.ops] == [ast.Is]
        and isinstance(node.comparators[0], ast.Constant)
        and node.comparators[0].value is None
        for node in ast.walk(test)
    )


def _on_a_descriptor(node):
    """Whether *node* is a folder's descriptor, or one where it has one."""
    if isinstance(node, ast.Attribute):
        return node.attr == "fd"
    return isinstance(node, ast.IfExp) and _by_path(node.test) and _on_a_descriptor(node.orelse)


def _carries_nofollow(node, constants, seen=frozenset()):
    """Whether the flags *node* hold ``O_NOFOLLOW``, through the module's
    constants *constants* too."""
    for part in ast.walk(node):
        if isinstance(part, ast.Attribute) and part.attr == "O_NOFOLLOW":
            return True
        if isinstance(part, ast.Constant) and part.value == "O_NOFOLLOW":
            return True
        if isinstance(part, ast.Name) and part.id in constants and part.id not in seen:
            if _carries_nofollow(constants[part.id], constants, seen | {part.id}):
                return True
    return False


def _relative(name, call, keywords):
    if name in {"os.rename", "os.replace", "os.link"}:
        return "src_dir_fd" in keywords and "dst_dir_fd" in keywords
    if name in {"os.scandir", "os.listdir"}:
        return bool(call.args) and _on_a_descriptor(call.args[0])
    return name not in {"os.makedirs", "os.removedirs", "os.renames", "os.walk"} and "dir_fd" in keywords


def _broken_rules(source):
    """The calls of the module's *source* that differ from rule 3, by
    ``(function, call)``, the branches for a folder with no descriptor left
    out."""
    tree = ast.parse(source)
    bound = _bindings(tree)
    constants = {
        target.id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    broken = Counter()
    lines = {}

    def check(call, function):
        keywords = {keyword.arg: keyword.value for keyword in call.keywords}
        follows = keywords.get("follow_symlinks")
        not_following = isinstance(follows, ast.Constant) and follows.value is False
        qualified = _qualified(call.func, bound)
        for name in qualified:
            lines.setdefault((function, name), []).append(call.lineno)
            if name.startswith(("shutil.", "pathlib.")):
                broken[function, name] += 1
            elif name == "os.open":
                flags = call.args[1] if len(call.args) > 1 else keywords.get("flags")
                broken[function, name] += flags is None or not _carries_nofollow(flags, constants)
            elif name in NOT_FOLLOWING:
                broken[function, name] += not not_following
            elif name in RELATIVE:
                broken[function, name] += not _relative(name, call, keywords)
        if isinstance(call.func, ast.Name) and call.func.id == "open" and "open" not in bound:
            broken[function, "open"] += 1
        if isinstance(call.func, ast.Attribute) and call.func.attr in PATHLIB and not qualified:
            broken[function, f".{call.func.attr}"] += not not_following

    def visit(node, scope, by_path):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope, by_path = [*scope, node.name], False
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                module = getattr(node, "module", None) or alias.name
                if module.split(".")[0] in {"shutil", "pathlib"}:
                    broken[".".join(scope) or "<module>", f"import {module}"] += 1
        elif isinstance(node, ast.Call) and not by_path:
            check(node, ".".join(scope) or "<module>")
        if isinstance(node, ast.If) and _by_path(node.test):
            visit(node.test, scope, by_path)
            for statement in node.body:
                visit(statement, scope, True)
            for statement in node.orelse:
                visit(statement, scope, by_path)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, scope, by_path)

    visit(tree, [], False)
    for (function, name), at in lines.items():
        if name == "os.link":
            checked = [line for line in lines.get((function, "os.stat"), []) if line > max(at)]
            broken[function, name] += (function != "Folder.link_in") + (not checked)
    return +broken


def _differ(found, listed):
    return sorted(
        (where, found.get(where, 0), listed.get(where, 0))
        for where in set(found) | set(listed)
        if found.get(where, 0) != listed.get(where, 0)
    )


@pytest.mark.parametrize(("kind", "form"), [(kind, form) for kind, forms in ALIAS_FORMS.items() for form in forms])
def test_the_guard_finds_every_alias_form(kind, form):
    found = _scan(ALIAS_FORMS[kind][form], "form.py")[kind]

    assert {where: sum(names.values()) for where, names in found.items()} == {("form.py", "f"): 1}


@pytest.mark.parametrize("form", list(WALKER_FORMS))
def test_the_guard_finds_every_reference_to_a_walker(form):
    module, source = WALKER_FORMS[form]

    found = _scan(source, module, walkers=FORM_WALKERS, namesakes=FORM_NAMESAKES)["builder"]

    assert {where: sum(names.values()) for where, names in found.items()} == {(module, "f"): 1}


@pytest.mark.parametrize("form", list(RE_EXPORT_FORMS))
def test_the_guard_finds_a_walker_through_other_modules(form):
    source, others = RE_EXPORT_FORMS[form]

    found = _scan(source, "backend/app/runs/form.py", others, walkers=FORM_WALKERS, namesakes=FORM_NAMESAKES)
    found = found["builder"]

    assert {where: sum(names.values()) for where, names in found.items()} == {("backend/app/runs/form.py", "f"): 1}


@pytest.mark.parametrize("form", list(NOT_WALKER_FORMS))
def test_a_listed_namesake_or_a_modules_own_function_is_not_a_walker(form):
    found = _scan(NOT_WALKER_FORMS[form], "backend/app/runs/form.py", walkers=FORM_WALKERS, namesakes=FORM_NAMESAKES)

    assert found["builder"] == {}


def test_each_walker_is_a_function_of_its_module():
    for name, module in [*WALKERS.items(), *FORM_WALKERS.items()]:
        tree = ast.parse((PACKAGE / module).read_text(encoding="utf-8"))

        assert name in {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}, (
            f"{module} defines no function {name}"
        )


def test_each_namesake_is_a_function_of_its_module():
    for module, name in sorted(NAMESAKES):
        tree = ast.parse((PACKAGE / module).read_text(encoding="utf-8"))

        assert name in {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}, (
            f"{module} defines no function {name}"
        )


def test_each_builder_is_a_function_or_a_name_of_the_package():
    """A builder is a function of a module the scan reads, or a name one of
    them assigns at its top level: a name none defines guards nothing."""
    defined = set()
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        defined.update(
            node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        )
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            else:
                continue
            defined.update(target.id for target in targets if isinstance(target, ast.Name))

    for name in sorted(BUILDERS):
        assert name in defined, f"no module the scan reads defines {name}"


def test_the_guard_counts_each_reference():
    source = (
        "import os\n"
        "from .media_dirs import derived_root, media_work_root\n\n"
        "def f(key, path):\n"
        "    first = derived_root(key, kept='k')\n"
        "    os.chown(path, 0, 0)\n"
        "    return first, media_work_root(key), os.listdir(path)\n"
    )

    found = _scan(source, "form.py")

    assert found["builder"] == {("form.py", "f"): Counter({"derived_root": 1, "media_work_root": 1})}
    assert found["hand_over"] == {("form.py", "f"): Counter({"os.chown": 1})}
    assert found["call"] == {("form.py", "f"): Counter({"os.chown": 1, "os.listdir": 1})}


def test_the_module_checks_find_each_call_that_follows_a_link():
    source = (
        "import os\n\n"
        "def f(folder, name, path):\n"
        "    os.open(name, os.O_RDONLY, dir_fd=folder.fd)\n"
        "    os.stat(name, dir_fd=folder.fd)\n"
        "    os.mkdir(path)\n"
        "    os.link(name, name, src_dir_fd=folder.fd, dst_dir_fd=folder.fd, follow_symlinks=False)\n"
        "    if folder.fd is None:\n"
        "        os.mkdir(path)\n"
    )

    assert _broken_rules(source) == {
        ("f", "os.open"): 1, ("f", "os.stat"): 1, ("f", "os.mkdir"): 1, ("f", "os.link"): 2,
    }


def test_paths_into_the_folders_node_code_writes_are_built_only_in_listed_functions():
    scanned = {path.relative_to(PACKAGE).as_posix() for path in _modules()}
    for module in {MODULE, *(module for module, _function in [*ALLOWED, *HAND_OVERS])}:
        assert module in scanned, f"the scan must reach {module}"

    found = {where: sum(names.values()) for where, names in _found()["builder"].items() if where[0] != MODULE}
    listed = {where: count for where, (count, _does) in ALLOWED.items()}

    assert found == listed, f"(function, references found, references listed): {_differ(found, listed)}"


def test_the_listed_functions_make_no_filesystem_call():
    calls = _found()["call"]

    made = {where: dict(calls[where]) for where in ALLOWED if calls.get(where)}

    assert made == {}, f"filesystem calls in functions ALLOWED lists: {made}"


def test_hand_overs_are_made_only_in_the_module_and_listed_functions():
    found = {where: sum(names.values()) for where, names in _found()["hand_over"].items() if where[0] != MODULE}
    listed = {where: count for where, (count, _does) in HAND_OVERS.items()}

    assert found == listed, f"(function, hand-overs found, hand-overs listed): {_differ(found, listed)}"


def test_the_module_makes_only_its_listed_calls():
    found = {function: dict(names) for (module, function), names in _found()["call"].items() if module == MODULE}

    assert found == MODULE_CALLS


def test_the_module_follows_no_link_where_it_has_a_descriptor():
    broken = _broken_rules((PACKAGE / MODULE).read_text(encoding="utf-8"))
    listed = {where: count for where, (count, _does) in MODULE_EXCEPTIONS.items()}

    assert dict(broken) == listed, f"(call, found, listed): {_differ(dict(broken), listed)}"

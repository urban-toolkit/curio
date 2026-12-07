"""Where code in ``utk_curio`` decompresses.

Each call of a name of ``zlib``, ``gzip``, ``bz2`` or ``lzma`` in a module of
the package, its tests left out, but the few that do not decompress
(:data:`NOT_DECOMPRESSING`), is made in a function :data:`ALLOWED` lists, as
many times as it lists, with why it may:

- ``common/json_zlib.py``'s ``decompressed``, the one read of a dict or list
  output's compressed JSON, a part at a time up to the limit it is given:
  every read of one in the backend's process or the sandbox server's goes
  through it;
- ``backend/app/common/safe_archive.py``, whose reads of an archive stop at
  its caps;
- each function that runs only for node code's own reads, which read whole
  wherever node code runs, as before.

A function :data:`ALLOWED` lists that is gone, or holds another count, fails
the scan, as does a call in a function it does not list. A call counts called
or only named, through one of the modules, an alias of it, and an import of
the name by itself, by another or by a star, in a function or at the top of
its module. Code held in a string is no call. It does not follow a function
reached through ``importlib``, ``__import__``, ``sys.modules`` or
``getattr``, nor code that ``eval`` or ``exec`` runs.
"""
from __future__ import annotations

import ast
import functools
import importlib
import os
from collections import Counter
from pathlib import Path

import pytest

from .test_raster_and_crs_readers import _bindings

PACKAGE = Path(__file__).resolve().parents[2]

#: The modules whose names decompress, which a name of theirs stands for
#: even where no import binds it.
MODULES = frozenset({"zlib", "gzip", "bz2", "lzma"})

#: The names of those modules that do not decompress: what compresses, the
#: checksums, the errors and the window size. The constants that start with
#: ``Z_`` or ``DEF_`` do not either.
NOT_DECOMPRESSING = frozenset({
    "compress", "compressobj", "crc32", "adler32", "error", "MAX_WBITS", "BadGzipFile", "LZMAError",
})


def _decompresses(qualified):
    """Whether *qualified*, a name of one of :data:`MODULES` after the
    module's, as ``gzip.GzipFile``, may decompress: any but those that do
    not."""
    module, _, name = qualified.partition(".")
    return (
        module in MODULES and bool(name) and "." not in name
        and name not in NOT_DECOMPRESSING and not name.startswith(("Z_", "DEF_"))
    )


@functools.lru_cache(maxsize=None)
def _exported(module):
    """The names a star import of *module* binds: its ``__all__``, else each
    of its names that does not start with an underscore."""
    imported = importlib.import_module(module)
    return tuple(getattr(imported, "__all__", None) or [name for name in dir(imported) if not name.startswith("_")])

#: Each function that decompresses, by its module and its name in it, with
#: the number of calls it makes and why it may.
ALLOWED = {
    ("common/json_zlib.py", "decompressed"): (
        1, "the one read of a dict or list output's compressed JSON: a part at a time, up to the limit it is given",
    ),
    ("backend/app/common/safe_archive.py", "gunzip"): (
        2, "decompresses a gzip file a piece at a time, under the caps of an archive's read",
    ),
    ("sandbox/util/catalog_helpers.py", "_read_json"): (
        1, "node code's read of a JSON dataset (curio_load_data), whole wherever node code runs, as before",
    ),
}

#: Each form of a call the scan finds, in a function ``f``.
FORMS = {
    "module-name": "import zlib\n\ndef f(data):\n    return zlib.decompress(data)\n",
    "import-as": "import zlib as packed\n\ndef f():\n    return packed.decompressobj()\n",
    "from-import-as": "from zlib import decompress as inflate\n\ndef f(data):\n    return inflate(data)\n",
    "lazy-import": "def f(data):\n    import gzip\n\n    return gzip.decompress(data)\n",
    "gzip-open": "import gzip\n\ndef f(path):\n    return gzip.open(path)\n",
    "from-gzip-import-as": "from gzip import open as opened\n\ndef f(path):\n    return opened(path)\n",
    "star-import": "from zlib import *\n\ndef f(data):\n    return decompress(data)\n",
    "not-called": "import functools\nimport zlib\n\ndef f(data):\n    return functools.partial(zlib.decompress, data)\n",
    "unbound-module-name": "def f(zlib, data):\n    return zlib.decompressobj().decompress(data)\n",
    "gzip-file": "import gzip\n\ndef f(handle):\n    return gzip.GzipFile(fileobj=handle).read()\n",
    "lzma-open": "import lzma\n\ndef f(path):\n    return lzma.open(path).read()\n",
}


def _bound(tree):
    """What each name in *tree* may stand for, by every import that binds it
    (``test_raster_and_crs_readers._bindings``), a star import of one of
    :data:`MODULES` binding each name it exports."""
    bound = _bindings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in MODULES and any(a.name == "*" for a in node.names):
            for name in _exported(node.module):
                bound.setdefault(name, set()).add(f"{node.module}.{name}")
    return bound


def _names(node, bound):
    """The qualified names *node*, a name or an attribute of one, may stand for."""
    if isinstance(node, ast.Name):
        return bound.get(node.id, set()) | ({node.id} & MODULES)
    if isinstance(node, ast.Attribute):
        return {f"{name}.{node.attr}" for name in _names(node.value, bound)}
    return set()


def _calls(source, module):
    """The calls of a name that may decompress (:func:`_decompresses`)
    *source*, the module *module*, makes, by ``(module, function)``: the
    function named with those it is nested in, ``<module>`` outside any."""
    tree = ast.parse(source)
    bound = _bound(tree)
    found = Counter()

    def visit(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = [*scope, node.name]
        elif isinstance(node, (ast.Name, ast.Attribute)) and any(map(_decompresses, _names(node, bound))):
            found[module, ".".join(scope) or "<module>"] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, [])
    return found


def _modules():
    """Every module of the package but its tests, by its path in it."""
    found = []
    for root, folders, files in os.walk(PACKAGE):
        folders[:] = sorted(
            folder for folder in folders
            if folder not in {"tests", "node_modules", "__pycache__"} and not folder.startswith(".")
        )
        found += [(Path(root) / name).relative_to(PACKAGE).as_posix() for name in sorted(files) if name.endswith(".py")]
    return found


@functools.lru_cache(maxsize=None)
def _found():
    """:func:`_calls` of every module of the package but its tests."""
    found = Counter()
    for module in _modules():
        found.update(_calls((PACKAGE / module).read_text(encoding="utf-8"), module))
    return found


def _differ(found, listed):
    """``(function, calls found, calls listed)`` for each function where they differ."""
    return sorted(
        (where, found.get(where, 0), listed.get(where, 0))
        for where in set(found) | set(listed)
        if found.get(where, 0) != listed.get(where, 0)
    )


def test_decompressing_is_done_only_in_listed_functions():
    listed = {where: entry[0] for where, entry in ALLOWED.items()}

    assert _differ(_found(), listed) == [], "(function, calls found, calls listed)"


@pytest.mark.parametrize("form", list(FORMS))
def test_the_guard_finds_every_form_of_a_call(form):
    assert _calls(FORMS[form], "form.py") == Counter({("form.py", "f"): 1})


def test_an_unlisted_call_fails_the_scan_and_a_listed_one_passes():
    source = (
        "import zlib\n\n"
        "def bounded(data, most):\n    return zlib.decompressobj().decompress(data, most)\n\n"
        "def whole(data):\n    return zlib.decompress(data)\n"
    )

    found = _calls(source, "common/form.py")

    assert _differ(found, {("common/form.py", "bounded"): 1}) == [(("common/form.py", "whole"), 1, 0)]


def test_code_held_in_a_string_and_other_names_of_zlib_are_no_call():
    source = (
        "import zlib\n\n"
        "LOADER = 'import zlib\\n_raw = zlib.decompress(_raw)\\n'\n\n"
        "def f(inflate, data):\n"
        "    try:\n"
        "        return inflate.decompress(data)\n"
        "    except zlib.error:\n"
        "        return zlib.compress(data)\n"
    )

    assert _calls(source, "form.py") == Counter()


def test_the_names_of_the_four_modules_that_do_not_decompress_are_no_call():
    source = (
        "import bz2\nimport gzip\nimport lzma\nimport zlib\n\n"
        "def f(data):\n"
        "    try:\n"
        "        packer = zlib.compressobj(zlib.Z_BEST_SPEED, wbits=zlib.MAX_WBITS, memLevel=zlib.DEF_MEM_LEVEL)\n"
        "        packed = (packer.compress(data), gzip.compress(data), bz2.compress(data), lzma.compress(data))\n"
        "        return packed, zlib.crc32(data), zlib.adler32(data)\n"
        "    except (zlib.error, gzip.BadGzipFile, lzma.LZMAError):\n"
        "        return None\n"
    )

    assert _calls(source, "form.py") == Counter()


def test_the_loader_a_json_dataset_gives_node_code_is_no_call():
    module = "backend/app/datasets/domain/catalog_item.py"
    source = (PACKAGE / module).read_text(encoding="utf-8")

    assert ("zlib.decompress(" in source, _calls(source, module)) == (True, Counter())


def test_the_scan_reads_the_package_but_its_tests():
    scanned = set(_modules())

    assert ("sandbox/util/parsers.py" in scanned, any("tests" in Path(module).parts for module in scanned)) == (
        True, False,
    )

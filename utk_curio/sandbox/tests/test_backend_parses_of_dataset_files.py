"""Where the backend's process parses a file's contents, and what bounds each
parse: :data:`ALLOWED` lists each function the scan finds referring to a
reader of a file, with the number of references it holds, whose bytes they
read and the constants of the caps it names for them.

The scan starts from every function, class body and module body of
``utk_curio/backend/app`` and ``utk_curio/common``, their tests left out
(:data:`FOLDERS`). It follows each call of a module-level function of another
``utk_curio`` module, its tests left out, that the caller names through an
import (``from m import f``, or ``import m`` then ``m.f``, relative imports
among them), and each call of a function of its own module by its name. A
function it reaches brings the functions nested in it, and its module's body
and class bodies, which its import ran. It stops at
``utk_curio/sandbox/reads/`` (:data:`READS`), whose kinds run in a read's own
process when the backend asks for one (``backend/app/reads.py``). It does not
follow a method, a function passed as a value, one reached through
``importlib``, ``__import__``, ``sys.modules`` or ``getattr``, nor code that
``eval`` or ``exec`` runs. So it reaches the sandbox's helpers the backend
calls in its own process, such as ``sandbox/util/catalog_helpers.py``.

In each function it reaches, it counts each reference, called or not, to:

- pandas' ``read_`` functions;
- pyarrow's readers of a Parquet, CSV or JSON file and of a dataset
  (:data:`PYARROW_READERS`);
- ``csv.reader`` and ``csv.DictReader``;
- shapely's ``from_wkb``, ``from_wkt`` and ``from_geojson``;
- ``zipfile.ZipFile``, but in a call whose mode is ``"w"`` or ``"x"``;
- a string whose text names DuckDB's ``read_csv``, ``read_json``,
  ``read_parquet`` or ``parquet_scan``, a docstring left out;
- and, in the functions of ``backend/app/datasets`` and
  ``backend/app/discovery`` and those they reach outside the backend's other
  features (:data:`JSON_FOLDERS`), each parse of a file's text with ``json``:
  ``json.load``, and ``json.loads`` of what a ``read_text``, ``read_bytes`` or
  ``read`` call gives, decoded or not, in the same call or through a name
  assigned from one in the same function. A JSON text from a request or
  from memory is not a file's.

A reference counts through a module's own name, an alias of it or of the
reader, and an import of the reader by itself (:data:`FORMS`); a type
annotation holds none (:data:`NOT_COUNTED`). It counts where it sits: a
helper's parse is listed under the helper, and a failure names a way to it
from a function the scan starts from.

The scan fails on a function that refers to a reader and is not listed, on a
listed function that holds another number of references, none among them,
and on a listed cap whose constant its function does not name, nor a
function it is nested in, or, for a file Curio writes, one of the functions
that write it (``Parse.checked_in``) does not name. A parse of a file
another person, a node's code or an outside site chose names a cap, or is
marked to go (``Parse.to_go``), which :func:`test_no_parse_is_marked_to_go`
refuses. An entry for Curio's own file, a file that is no dataset's, or a
function that runs only in a process that writes the sandbox's store may
name none.
"""
from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import pytest

from .test_raster_and_crs_readers import _bindings, _qualified

#: The ``utk_curio`` package: each module is named by its path in it.
PACKAGE = Path(__file__).resolve().parents[2]

#: The folders whose every function the scan starts from.
FOLDERS = ("backend/app/", "common/")

#: Where the scan stops: the sandbox's reads, made in a read's own process.
READS = "sandbox/reads/"

#: The folders whose functions, and those they reach outside the backend's
#: other features, have their parses of a file's text with ``json`` counted.
JSON_FOLDERS = ("backend/app/datasets/", "backend/app/discovery/")

#: The folders under ``backend/app/`` that are no feature of their own.
SHARED = ("backend/app/common/",)

#: pyarrow's readers of a Parquet, CSV or JSON file and of a dataset, by the
#: name each is imported from.
PYARROW_READERS = frozenset({
    "pyarrow.parquet.ParquetFile",
    "pyarrow.parquet.ParquetDataset",
    "pyarrow.parquet.read_table",
    "pyarrow.parquet.read_pandas",
    "pyarrow.parquet.read_metadata",
    "pyarrow.parquet.read_schema",
    "pyarrow.csv.read_csv",
    "pyarrow.csv.open_csv",
    "pyarrow.json.read_json",
    "pyarrow.json.open_json",
    "pyarrow.dataset.dataset",
    "pyarrow.dataset.parquet_dataset",
})

#: The other readers, by the name each is imported from.
READERS = PYARROW_READERS | {
    "csv.reader",
    "csv.DictReader",
    "shapely.from_wkb",
    "shapely.from_wkt",
    "shapely.from_geojson",
    "shapely.io.from_wkb",
    "shapely.io.from_wkt",
    "shapely.io.from_geojson",
    "zipfile.ZipFile",
}

#: DuckDB's readers of a file, named in a query's text.
SQL_READERS = re.compile(r"(?i)(?<![\w.])(read_csv|read_json|read_parquet|parquet_scan)")

#: The calls whose result is a file's text or bytes for ``json.loads``.
READ_CALLS = frozenset({"read_text", "read_bytes", "read"})

#: The modes in which ``zipfile.ZipFile`` writes a zip and reads none.
WRITING_MODES = frozenset({"w", "x"})

#: Whose bytes a parse reads.
PERSON = "a person's"
NODE = "a node's"
OUTSIDE = "an outside site's"
CURIO = "Curio's own"
NO_DATASET = "no dataset's"
STORE_WRITER = "the sandbox store writer's"

#: The owners of bytes a parse needs a cap for.
CHOSEN_BY_OTHERS = frozenset({PERSON, NODE, OUTSIDE})


class Parse(NamedTuple):
    """The parses of one function: how many references to a reader it holds,
    whose bytes they read (:data:`PERSON` and the others) and what file, the
    constants of the caps that bound them, the functions that name those
    constants where the file is written (``(module, function)``), and, for a
    parse a change moves into a read or bounds anew, what that change does."""

    count: int
    whose: tuple[str, ...]
    what: str
    caps: tuple[str, ...] = ()
    checked_in: tuple[tuple[str, str], ...] = ()
    to_go: str = ""


#: Where the backend writes a bundle's ``bundle.json``: from a node's output
#: and from an imported zip, each refusing one past 16 MiB.
BUNDLE_WRITERS = (
    ("backend/app/datasets/install/bundle.py", "_refuse_a_large_bundle_json"),
    ("backend/app/datasets/install/bundle_zip.py", "unpack"),
)

#: Where a collection's index gets its row cap: the source's manifest, whose
#: ``maxFiles`` Curio lowers to its own ceiling.
INDEX_ROWS = (("backend/app/discovery/domain/manifest.py", "_parse_manifest"),)

_BUNDLE_JSON = "a bundle's bundle.json, which Curio writes"
_INDEX = "a collection's index, which Curio's Discovery code writes"
_MANIFEST = "a dataset's manifest.json, which Curio writes"

#: Each function that refers to a reader of a file, by its module and its
#: name in it (nested in another, or a method, after a dot).
ALLOWED = {
    ("backend/app/agents/application/skill_lifecycle.py", "_zip_members"): Parse(
        1, (NO_DATASET,), "a skill's zip a person imports",
    ),
    ("backend/app/common/safe_archive.py", "open_zip"): Parse(
        1, (PERSON, OUTSIDE), "a dataset's zip a person imports or the Discovery Catalog downloads",
        caps=("MAX_ZIP_DIRECTORY_BYTES",),
    ),
    ("backend/app/common/sink_keys.py", "_read"): Parse(1, (CURIO,), "an account's file of saved keys"),
    ("backend/app/datasets/application/preview.py", "DatasetPreviewService._preview_bundle"): Parse(
        1, (CURIO,), _BUNDLE_JSON, caps=("MAX_MANIFEST_BYTES",), checked_in=BUNDLE_WRITERS,
    ),
    ("backend/app/datasets/application/preview.py", "DatasetPreviewService._preview_bundle_part"): Parse(
        1, (CURIO,), _BUNDLE_JSON, caps=("MAX_MANIFEST_BYTES",), checked_in=BUNDLE_WRITERS,
    ),
    ("backend/app/datasets/application/preview.py", "_csv_page.page"): Parse(
        1, (PERSON, NODE), "a CSV dataset's file, a page of its rows", caps=("MAX_CSV_PAGE_BYTES",),
    ),
    ("backend/app/datasets/application/preview.py", "_first_csv_rows"): Parse(
        1, (PERSON, NODE), "a CSV dataset's file, a Solve's first rows of it", caps=("MAX_CSV_FIRST_ROWS_BYTES",),
    ),
    ("backend/app/datasets/application/preview.py", "_first_rows_page"): Parse(
        1, (PERSON, NODE), "the first rows a read wrote of a Parquet dataset's file", caps=("MAX_PAGE_BYTES",),
    ),
    ("backend/app/datasets/application/preview.py", "_geo_page"): Parse(
        1, (PERSON, NODE), "the page a read wrote of a Parquet dataset's file", caps=("MAX_PAGE_BYTES",),
    ),
    ("backend/app/datasets/application/preview.py", "_json_page"): Parse(
        1, (PERSON, NODE), "the page a read wrote of a JSON or GeoJSON dataset's file", caps=("MAX_PAGE_BYTES",),
    ),
    ("backend/app/datasets/defaults.py", "load_dataset_defaults"): Parse(
        1, (CURIO,), "an account's list of its default datasets",
    ),
    ("backend/app/datasets/domain/manifest.py", "_read_manifest_json"): Parse(1, (CURIO,), _MANIFEST),
    ("backend/app/datasets/infrastructure/file_meta.py", "count_file"): Parse(
        2, (PERSON, NODE, OUTSIDE), "a dataset's file, its rows counted at import, publish, install and copy",
        to_go="B: moves into a read (dataset.count)",
    ),
    ("backend/app/datasets/infrastructure/file_meta.py", "patch_manifest_file"): Parse(1, (CURIO,), _MANIFEST),
    ("backend/app/datasets/infrastructure/file_meta.py", "read_file_meta"): Parse(
        1, (CURIO,), "a dataset file's counts, which Curio writes beside it",
    ),
    ("backend/app/datasets/infrastructure/left_out_files.py", "_parse_record"): Parse(
        1, (CURIO,), "the record of the files the pip package leaves out",
    ),
    ("backend/app/datasets/install/bundle.py", "_bundle_parent"): Parse(
        1, (CURIO,), _BUNDLE_JSON, caps=("MAX_MANIFEST_BYTES",), checked_in=BUNDLE_WRITERS,
    ),
    ("backend/app/datasets/install/bundle_zip.py", "unpack"): Parse(
        1, (PERSON,), "an imported bundle zip's bundle.json", caps=("MAX_MANIFEST_BYTES",),
    ),
    ("backend/app/datasets/install/carry.py", "_carry_collection"): Parse(
        1, (CURIO,), _INDEX, caps=("DEFAULT_MAX_FILES",), checked_in=INDEX_ROWS,
    ),
    ("backend/app/datasets/install/carry.py", "_rows_of"): Parse(
        1, (CURIO,), _INDEX, caps=("DEFAULT_MAX_FILES",), checked_in=INDEX_ROWS,
    ),
    ("backend/app/datasets/install/carry.py", "_write_carried_manifest"): Parse(1, (CURIO,), _MANIFEST),
    ("backend/app/datasets/install/carry.py", "point_paths_at"): Parse(
        1, (PERSON, NODE), "a carried dataset's Parquet file",
        to_go="B: its schema read in place within a 16 MiB footer, and a table whose rows name paths "
              "rewritten in a read (carry.paths)",
    ),
    ("backend/app/datasets/install/installer.py", "_holds_whole_output"): Parse(
        1, (CURIO,), _BUNDLE_JSON, caps=("MAX_MANIFEST_BYTES",), checked_in=BUNDLE_WRITERS,
    ),
    ("backend/app/datasets/install/media_grants.py", "_accounts_done"): Parse(
        1, (CURIO,), "the record of the accounts whose grants are made",
    ),
    ("backend/app/datasets/install/media_records.py", "_encoded_columns"): Parse(
        1, (CURIO,), "a Parquet file's decode sidecar, which Curio writes beside it",
    ),
    ("backend/app/datasets/install/media_records.py", "_read_record"): Parse(
        1, (CURIO,), "a saved output's media record, which Curio writes beside it",
    ),
    ("backend/app/datasets/install/media_records.py", "_refs_in_parquet"): Parse(
        1, (PERSON, NODE), "a saved output's or a carried dataset's Parquet file",
        to_go="B: in place within the caps its footer gives (16 MiB of footer, 64 MiB of text a row "
              "group), and past them in a read",
    ),
    ("backend/app/datasets/install/media_records.py", "refs_in_file"): Parse(
        1, (PERSON, NODE), "a saved output's or a carried dataset's JSON",
        to_go="B: parsed only when its bytes can hold a media URL, and then in a read (media.refs)",
    ),
    ("backend/app/datasets/repositories/installed.py", "_manifest_id"): Parse(1, (CURIO,), _MANIFEST),
    ("backend/app/datasets/seed.py", "example_dep_dataset_dirs"): Parse(
        1, (CURIO,), "a shipped example's dataflow",
    ),
    ("backend/app/discovery/application/cache_collection.py", "_index_columns"): Parse(
        2, (CURIO,), _INDEX, caps=("DEFAULT_MAX_FILES",), checked_in=INDEX_ROWS,
    ),
    ("backend/app/discovery/application/cache_collection.py", "_read_room"): Parse(
        1, (CURIO,), "an account's record of the room its cached files take",
    ),
    ("backend/app/discovery/application/cache_collection.py", "record_details"): Parse(
        2, (CURIO,), _INDEX, caps=("DEFAULT_MAX_FILES",), checked_in=INDEX_ROWS,
    ),
    ("backend/app/discovery/application/combine_tables.py", "<module>"): Parse(
        4, (OUTSIDE, PERSON), "the readers a combine names for its files",
        to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/application/combine_tables.py", "_combine_with_duckdb"): Parse(
        2, (OUTSIDE, PERSON), "the files a combine joins", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/application/gtfs.py", "_columns"): Parse(
        1, (OUTSIDE,), "a GTFS feed's tables", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/application/gtfs.py", "_shapes"): Parse(
        1, (OUTSIDE,), "a GTFS feed's tables", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/application/gtfs.py", "_stops"): Parse(
        2, (OUTSIDE,), "a GTFS feed's tables", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/application/gtfs.py", "_table"): Parse(
        2, (OUTSIDE,), "a GTFS feed's tables", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/application/index_collection.py", "_read_metadata_table"): Parse(
        4, (OUTSIDE,), "a collection's metadata table", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/application/media.py", "_IndexCache.rows"): Parse(
        1, (CURIO,), _INDEX, caps=("DEFAULT_MAX_FILES",), checked_in=INDEX_ROWS,
    ),
    ("backend/app/discovery/application/model_acquire.py", "ModelAcquire._package_manifest.read"): Parse(
        1, (OUTSIDE,), "a model's config.json from Hugging Face", to_go="C: stays in place under a 16 MiB cap",
    ),
    ("backend/app/discovery/application/service_acquire.py", "ServiceAcquire.acquire"): Parse(
        1, (OUTSIDE,), "an OpenStreetMap layer's GeoJSON", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/domain/manifest.py", "load_source_manifest_from_dir"): Parse(
        1, (CURIO,), "a Discovery source's manifest.json, which Curio ships",
    ),
    ("backend/app/discovery/infrastructure/parquet_area.py", "_row_boxes.from_geometries"): Parse(
        1, (OUTSIDE,), "a remote GeoParquet file's geometries",
        to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/infrastructure/parquet_area.py", "combined_geo"): Parse(
        1, (OUTSIDE,), "a remote GeoParquet file's footer", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/infrastructure/parquet_area.py", "with_geo"): Parse(
        1, (OUTSIDE,), "a remote GeoParquet file", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/infrastructure/remote_parquet.py", "RemoteParquet.metadata"): Parse(
        1, (OUTSIDE,), "a remote Parquet file's footer", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/infrastructure/remote_parquet.py", "RemoteParquet.read_row_group"): Parse(
        1, (OUTSIDE,), "a remote Parquet file's row group", to_go="C: moves into a read with a node run's budget",
    ),
    ("backend/app/discovery/infrastructure/transport.py", "FixtureDiscoveryTransport.__init__"): Parse(
        1, (CURIO,), "the recorded answers a test rig's Discovery Catalog reads",
    ),
    ("backend/app/discovery/service.py", "DiscoveryService.collection_status"): Parse(
        1, (CURIO,), _INDEX, caps=("DEFAULT_MAX_FILES",), checked_in=INDEX_ROWS,
    ),
    ("backend/app/packages/application/store_install.py", "_open_archive"): Parse(
        1, (NO_DATASET,), "a node package's archive a person installs",
    ),
    ("backend/app/packages/builder/packager.py", "validate_archive"): Parse(
        1, (NO_DATASET,), "a node package's archive",
    ),
    ("backend/app/packages/infrastructure/pip_runner.py", "_remove_one_distribution"): Parse(
        1, (NO_DATASET,), "pip's record of the files of a library it installed",
    ),
    ("backend/app/packages/repositories/catalog_dir.py", "publish_package_archive_to_catalog_dir"): Parse(
        1, (NO_DATASET,), "a node package's archive a person publishes",
    ),
    ("sandbox/util/catalog_helpers.py", "listed_bundle_parts"): Parse(
        1, (CURIO,), _BUNDLE_JSON, caps=("MAX_MANIFEST_BYTES",), checked_in=BUNDLE_WRITERS,
    ),
    ("sandbox/util/node_runtime.py", "is_curio_package_json"): Parse(
        1, (CURIO,), "the package.json of Curio's Node runtime",
    ),
    ("sandbox/util/node_runtime.py", "resolve_pkg_entry_url"): Parse(
        1, (CURIO,), "the package.json of a library Curio's Node runtime installed",
    ),
    ("sandbox/util/parsers.py", "parquet_is_geo"): Parse(
        1, (STORE_WRITER,),
        "a saved output's Parquet file, read in the backend's process only where it writes the sandbox's "
        "store (db._writer_process): elsewhere sandbox_artifacts.wrapped_names asks the sandbox",
    ),
    ("shipped.py", "_named_in"): Parse(1, (CURIO,), "a shipped dataset's or model's manifest.json"),
}

#: Each form of a reference the scan counts, in a function ``f`` of a module
#: of ``backend/app/datasets``.
FORMS = {
    "pandas": "import pandas as pd\n\ndef f(path):\n    return pd.read_csv(path)\n",
    "pandas-from-import-as": "from pandas import read_json as load\n\ndef f(path):\n    return load(path)\n",
    "pyarrow-parquet": "import pyarrow.parquet as pq\n\ndef f(path):\n    return pq.ParquetFile(path)\n",
    "pyarrow-module-name": "import pyarrow.parquet\n\ndef f(path):\n    return pyarrow.parquet.read_table(path)\n",
    "pyarrow-csv": "from pyarrow import csv\n\ndef f(path):\n    return csv.read_csv(path)\n",
    "pyarrow-dataset": "import pyarrow.dataset as ds\n\ndef f(path):\n    return ds.dataset(path)\n",
    "csv-reader": "import csv\n\ndef f(handle):\n    return list(csv.reader(handle))\n",
    "not-called": "import csv\n\ndef f():\n    return csv.DictReader\n",
    "shapely": "import shapely\n\ndef f(blob):\n    return shapely.from_wkb(blob)\n",
    "zip": "import zipfile\n\ndef f(path):\n    return zipfile.ZipFile(path)\n",
    "zip-appended-to": "from zipfile import ZipFile\n\ndef f(path):\n    return ZipFile(path, 'a')\n",
    "duckdb-text": "def f(db, path):\n    return db.sql(f\"SELECT * FROM read_parquet('{path}')\")\n",
    "json-load": "import json\n\ndef f(path):\n    with open(path) as handle:\n        return json.load(handle)\n",
    "json-loads-of-read-text": "import json\n\ndef f(path):\n    return json.loads(path.read_text())\n",
    "json-loads-of-decoded-bytes": "import json\n\ndef f(handle):\n    return json.loads(handle.read().decode())\n",
    "json-loads-of-a-name": "import json\n\ndef f(path):\n    raw = path.read_bytes()\n    return json.loads(raw)\n",
}

#: Each form the scan does not count, in a function ``f`` of a module of
#: ``backend/app/datasets``.
NOT_COUNTED = {
    "zip-written": "import zipfile\n\ndef f(path):\n    return zipfile.ZipFile(path, 'w')\n",
    "zip-written-by-keyword": "import zipfile\n\ndef f(path):\n    return zipfile.ZipFile(path, mode='x')\n",
    "duckdb-text-in-a-docstring": 'def f():\n    """Reads it as read_parquet would."""\n    return 1\n',
    "annotation": "import pyarrow.parquet as pq\n\ndef f(handle: pq.ParquetFile) -> pq.ParquetFile:\n    return handle\n",
    "json-of-a-request": "import json\n\ndef f(request):\n    return json.loads(request.data)\n",
    "json-of-text-in-memory": "import json\n\ndef f(text):\n    return json.loads(text)\n",
}


class _Module(NamedTuple):
    """One module: its path in the package, what each name its imports bind
    stands for, its module-level functions, each unit's own nodes (a
    function, a method or a class body by its dotted name, ``<module>`` for
    its body), the units that are no function's, and the nodes of its type
    annotations and docstrings."""

    path: str
    bound: dict
    functions: frozenset
    units: dict
    bodies: frozenset
    annotations: frozenset
    docstrings: frozenset


def _dotted(path: str) -> str:
    """The dotted name of the module at *path* in the package."""
    parts = path[: -len(".py")].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(["utk_curio", *parts])


def _with_relative_imports(tree, name: str, is_package: bool) -> dict:
    """What each name in *tree*, the module *name*, may stand for, its
    relative imports among them (``_bindings`` reads the others)."""
    bound = _bindings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            parts = name.split(".") if is_package else name.split(".")[:-1]
            parts = parts[: len(parts) - (node.level - 1)]
            base = ".".join(parts + ([node.module] if node.module else []))
            for alias in node.names:
                bound.setdefault(alias.asname or alias.name, set()).add(f"{base}.{alias.name}")
    return bound


def _parse(path: str, source: str) -> _Module:
    tree = ast.parse(source)
    units, bodies = {}, set()

    def visit(node, scope, own):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = ".".join([*scope, child.name])
                units[name] = []
                if isinstance(child, ast.ClassDef):
                    bodies.add(name)
                visit(child, [*scope, child.name], units[name])
                continue
            own.append(child)
            visit(child, scope, own)

    units["<module>"] = []
    bodies.add("<module>")
    visit(tree, [], units["<module>"])
    annotations, docstrings = set(), set()
    for node in ast.walk(tree):
        found = []
        if isinstance(node, ast.arg) and node.annotation is not None:
            found.append(node.annotation)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            found.append(node.returns)
        if isinstance(node, ast.AnnAssign):
            found.append(node.annotation)
        for top in found:
            annotations.update(id(sub) for sub in ast.walk(top))
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    return _Module(
        path=path,
        bound=_with_relative_imports(tree, _dotted(path), path.endswith("__init__.py")),
        functions=frozenset(
            node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ),
        units=units,
        bodies=frozenset(bodies),
        annotations=frozenset(annotations),
        docstrings=frozenset(docstrings),
    )


class _Package:
    """The modules of *sources*, ``{path in the package: its text}``, parsed
    as the scan asks for them."""

    def __init__(self, sources: dict[str, str]) -> None:
        self._sources = {_dotted(path): (path, text) for path, text in sources.items()}
        self._parsed: dict[str, _Module] = {}

    def module(self, name: str) -> _Module | None:
        if name not in self._parsed:
            if name not in self._sources:
                return None
            self._parsed[name] = _parse(*self._sources[name])
        return self._parsed[name]

    def paths(self) -> list[str]:
        return sorted(path for path, _text in self._sources.values())

    def by_path(self, path: str) -> _Module | None:
        return self.module(_dotted(path))


def _package_sources() -> dict[str, str]:
    """Each module of ``utk_curio`` but its tests, by its path in the package."""
    return {
        path.relative_to(PACKAGE).as_posix(): path.read_text(encoding="utf-8")
        for path in PACKAGE.rglob("*.py")
        if not {"tests", "node_modules"} & set(path.relative_to(PACKAGE).parts)
    }


def _called(package: _Package, module: _Module, func) -> tuple[str, str] | None:
    """The module-level function ``(module, name)`` a call of *func* in
    *module* names, or None: one an import binds, or one of its own module
    by its name."""
    if isinstance(func, ast.Name):
        names = module.bound.get(func.id)
        if not names:
            return (_dotted(module.path), func.id) if func.id in module.functions else None
    elif isinstance(func, ast.Attribute):
        names = _qualified(func, module.bound)
    else:
        return None
    for name in sorted(names):
        owner, _, function = name.rpartition(".")
        found = package.module(owner)
        if found is not None and function in found.functions:
            return owner, function
    return None


def _reached(package: _Package, starts, *, into=lambda path: True) -> dict:
    """Each unit the scan reaches from *starts*, ``(module path, unit)``, with
    the unit it was reached from (None for a start). A call is followed into
    a module whose path *into* takes, never into :data:`READS`."""
    way = {start: None for start in starts}
    stack = list(starts)
    while stack:
        path, unit = stack.pop()
        module = package.by_path(path)
        for node in module.units[unit]:
            if not isinstance(node, ast.Call):
                continue
            called = _called(package, module, node.func)
            if called is None:
                continue
            target = package.module(called[0])
            if target.path.startswith(READS) or not into(target.path):
                continue
            prefix = called[1] + "."
            for name in target.units:
                if name == called[1] or name.startswith(prefix) or name in target.bodies:
                    if (target.path, name) not in way:
                        way[(target.path, name)] = (path, unit)
                        stack.append((target.path, name))
    return way


def _is_read(node, assigned=frozenset()) -> bool:
    """Whether *node* is a file's text or bytes: a ``read_text``,
    ``read_bytes`` or ``read`` call, decoded or not, or a name in
    *assigned*."""
    if isinstance(node, ast.Name):
        return node.id in assigned
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    if node.func.attr == "decode":
        return _is_read(node.func.value)
    return node.func.attr in READ_CALLS


def _parses(module: _Module, unit: str, *, with_json: bool) -> list[tuple[str, int]]:
    """Each parse of a file the unit *unit* of *module* refers to, as
    ``(reader, line)``."""
    nodes = module.units[unit]
    written = set()
    for node in nodes:
        if isinstance(node, ast.Call) and "zipfile.ZipFile" in _qualified(node.func, module.bound):
            mode = node.args[1] if len(node.args) > 1 else next(
                (keyword.value for keyword in node.keywords if keyword.arg == "mode"), None,
            )
            if isinstance(mode, ast.Constant) and mode.value in WRITING_MODES:
                written.add(id(node.func))
    assigned = {
        target.id
        for node in nodes
        if isinstance(node, ast.Assign) and _is_read(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    found = []
    for node in nodes:
        if id(node) in module.annotations or id(node) in written:
            continue
        if isinstance(node, (ast.Name, ast.Attribute)):
            names = _qualified(node, module.bound)
            hit = sorted(name for name in names if name in READERS or name.startswith("pandas.read_"))
            if hit:
                found.append((hit[0], node.lineno))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in module.docstrings:
            named = SQL_READERS.search(node.value)
            if named:
                found.append((f"duckdb {named.group(1).lower()}", node.lineno))
        elif with_json and isinstance(node, ast.Call):
            called = _qualified(node.func, module.bound)
            if "json.load" in called:
                found.append(("json.load", node.lineno))
            elif "json.loads" in called and node.args and _is_read(node.args[0], assigned):
                found.append(("json.loads", node.lineno))
    return found


def _another_feature(path: str) -> bool:
    """Whether *path* is a module of a feature of the backend other than
    those of :data:`JSON_FOLDERS`."""
    if not path.startswith("backend/app/") or path.startswith(JSON_FOLDERS + SHARED):
        return False
    return "/" in path[len("backend/app/"):]


def _scan(sources: dict[str, str]):
    """Each unit that refers to a reader of a file, with the number of its
    references, and the way to each unit the scan reaches."""
    package = _Package(sources)

    def units_under(folders):
        return [
            (path, unit)
            for path in package.paths()
            if path.startswith(folders)
            for unit in package.by_path(path).units
        ]

    way = _reached(package, units_under(FOLDERS))
    with_json = set(_reached(package, units_under(JSON_FOLDERS), into=lambda path: not _another_feature(path)))
    found = Counter()
    for path, unit in way:
        parses = _parses(package.by_path(path), unit, with_json=(path, unit) in with_json)
        if parses:
            found[path, unit] += len(parses)
    return dict(found), way


def _way_to(way, unit) -> str:
    """The calls to *unit* from a function the scan starts from."""
    steps = []
    while unit is not None:
        steps.append(f"{unit[0]}:{unit[1]}")
        unit = way[unit]
    return " <- ".join(steps)


def _names_in(module: _Module, unit: str) -> set[str]:
    """The names and attributes *unit* of *module*, and the units it is
    nested in, refer to."""
    named = set()
    parts = unit.split(".")
    for depth in range(len(parts), 0, -1):
        for node in module.units.get(".".join(parts[:depth]), []):
            if isinstance(node, ast.Name):
                named.add(node.id)
            elif isinstance(node, ast.Attribute):
                named.add(node.attr)
    return named


@pytest.mark.parametrize("form", list(FORMS))
def test_the_scan_counts_every_form(form):
    found, _way = _scan({"backend/app/datasets/form.py": FORMS[form]})
    assert found == {("backend/app/datasets/form.py", "f"): 1}


@pytest.mark.parametrize("form", list(NOT_COUNTED))
def test_the_scan_leaves_out_what_parses_no_file(form):
    found, _way = _scan({"backend/app/datasets/form.py": NOT_COUNTED[form]})
    assert found == {}


def test_the_scan_follows_a_helpers_calls_and_stops_at_the_reads():
    """A call of a helper is followed, through an import and a relative one,
    into the functions nested in the helper; a method and the sandbox's
    reads are not."""
    sources = {
        "backend/app/datasets/views.py": (
            "from utk_curio.sandbox.reads import kinds\n"
            "from utk_curio.sandbox.util import tables\n"
            "from utk_curio.sandbox.util.held import Held\n\n"
            "def page(path):\n    return tables.rows(path), Held().rows(path), kinds.page(path)\n"
        ),
        "sandbox/util/tables.py": "from .lines import read\n\ndef rows(path):\n    return read(path)\n",
        "sandbox/util/lines.py": (
            "import csv\n\ndef read(path):\n    def parsed(handle):\n        return list(csv.reader(handle))\n\n"
            "    with open(path) as handle:\n        return parsed(handle)\n"
        ),
        "sandbox/util/held.py": "import csv\n\nclass Held:\n    def rows(self, path):\n        return csv.reader(path)\n",
        "sandbox/reads/kinds.py": "import csv\n\ndef page(path):\n    return csv.reader(path)\n",
    }

    found, way = _scan(sources)

    assert found == {("sandbox/util/lines.py", "read.parsed"): 1}
    assert _way_to(way, ("sandbox/util/lines.py", "read.parsed")) == (
        "sandbox/util/lines.py:read.parsed <- sandbox/util/tables.py:rows <- backend/app/datasets/views.py:page"
    )


def test_a_parse_with_json_counts_in_the_datasets_and_discovery_and_what_they_reach():
    """A helper's ``json.load`` counts when a function of
    ``backend/app/datasets`` reaches it; one only another feature reaches,
    and one in another feature's function, do not."""
    helper = "import json\n\ndef load(path):\n    with open(path) as handle:\n        return json.load(handle)\n"
    sources = {
        "backend/app/datasets/views.py": (
            "from utk_curio.sandbox.util import shared\n"
            "from utk_curio.backend.app.agents import notes\n\n"
            "def page(path):\n    return shared.load(path), notes.load(path)\n"
        ),
        "backend/app/agents/notes.py": helper,
        "backend/app/agents/turns.py": "from utk_curio.sandbox.util import other\n\ndef f(path):\n    return other.load(path)\n",
        "sandbox/util/shared.py": helper,
        "sandbox/util/other.py": helper,
    }

    found, _way = _scan(sources)

    assert found == {("sandbox/util/shared.py", "load"): 1}


def test_the_backends_parses_of_files_are_the_listed_ones():
    found, way = _scan(_package_sources())
    listed = {function: entry.count for function, entry in ALLOWED.items()}
    reached = {path for path, _unit in way}

    for module in ("backend/app/datasets/application/preview.py", "sandbox/util/catalog_helpers.py",
                   "backend/app/common/safe_archive.py", "shipped.py"):
        assert module in reached, f"the scan must reach {module}"
    differ = [
        f"{function[0]}:{function[1]} holds {found.get(function, 0)}, listed {listed.get(function, 0)}"
        + (f" (reached: {_way_to(way, function)})" if function in way else "")
        for function in sorted(set(found) | set(listed))
        if found.get(function, 0) != listed.get(function, 0)
    ]
    assert differ == [], "\n".join(differ)


def test_each_listed_cap_is_named_where_it_is_checked():
    """Each cap an entry names is named in its function or one it is nested
    in, or, for a file Curio writes, in each function that writes it."""
    package = _Package(_package_sources())
    missing = []
    for (path, function), entry in ALLOWED.items():
        places = list(entry.checked_in) or [(path, function)]
        for where, unit in places:
            module = package.by_path(where)
            assert module is not None and unit in module.units, f"{where}:{unit} is gone"
            missing += [f"{path}:{function} {cap} ({where}:{unit})" for cap in entry.caps
                        if cap not in _names_in(module, unit)]
    assert missing == []


def test_a_parse_of_a_file_another_chose_names_its_cap():
    uncapped = sorted(
        f"{path}:{function}"
        for (path, function), entry in ALLOWED.items()
        if CHOSEN_BY_OTHERS & set(entry.whose) and not entry.caps and not entry.to_go
    )
    assert uncapped == []


def test_no_parse_is_marked_to_go():
    """Each parse a change was to move into a read or bound anew has moved,
    its entry gone, or has its cap, its mark taken off."""
    marked = sorted(f"{path}:{function}: {entry.to_go}" for (path, function), entry in ALLOWED.items() if entry.to_go)
    assert marked == [], "\n".join(marked)

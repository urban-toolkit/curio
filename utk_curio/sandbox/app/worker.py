"""
Execution worker for the Curio sandbox.

_worker_init() is called once at sandbox startup to pre-load all heavy imports
into _globals_cache. execute_code() then runs user code in-process using those
cached imports - no subprocess spawning, no IPC overhead.

Thread safety: _exec_lock serializes calls because contextlib.redirect_stdout
mutates the global sys.stdout, and os.chdir and os.environ are process-wide.
All three are restored after each call via a finally block. For a single-user
tool this is acceptable.
The swap also catches what other threads print meanwhile, so the sandbox's own
log lines go to sys.__stderr__, never to sys.stderr (#770).

execute_js_code() runs JavaScript via a Node.js subprocess, and those run in
parallel: the child isolates the user code, so no lock is needed for
correctness. What it does have is a ceiling (_js_slot) on how many children
exist at once, because a hundred simultaneous Autark loads is a memory
problem, not a correctness one. Its DuckDB access is protected by the
connection guard in util/db.py, not by a lock of its own.
"""

import collections
import contextlib
import os
import re
import sys
import threading
import time

from utk_curio.common.backend_address import backend_base_url
from utk_curio.common.exec_pool import js_parallelism
from utk_curio.common.json_zlib import MAX_JSON_BYTES
from utk_curio.common.node_code_environment import duckdb_spilling_in
from utk_curio.common.redaction import redact_lines, redact_text
from utk_curio.sandbox import run_place
from utk_curio.sandbox.util.node_runtime import (
    OVERPASS_USER_AGENT,
    link_duckdb_extensions,
    node_env,
    node_modules_dir,
    resolve_pkg_entry_url,
)
from utk_curio.sandbox.util.js_inputs import JSON_NUMBER, JSON_STRING, JSON_WORDS
from utk_curio.sandbox.util.secrets import make_curio_secret
from utk_curio.sandbox.util.stored_inputs import (
    Gathered,
    InputNotLoaded,
    NotALiteral,
    raster_from_output,
    read_bundle,
    request_list,
)

_globals_cache: dict = {}


class _ExecLock:
    """``_exec_lock``, plus the numbers that say whether it is the bottleneck.

    The lock itself is unchanged: one process-wide mutex, ``with _exec_lock:``
    still works, and nothing about who waits for whom is different. What is new
    is that each acquisition records how long it waited and how long it held,
    under a label naming the call site.

    This exists because a stress run cannot otherwise tell a slot queue from a
    lock queue. Raising ``CURIO_EXEC_PARALLELISM`` from 8 to 32 left the
    100-user tier's throughput unchanged while /get's median got 7.5x worse,
    which says the waiting moved from the execution semaphore to this lock --
    but says it by inference. These counters say it directly.

    Accounting costs two ``perf_counter`` calls and a dict update per
    acquisition, against critical sections that run for seconds. The stats
    mutex is separate from the real one and is never held across user work, so
    it cannot become a second queue.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._stats = {}
        self._waiting = 0
        self._holder = None

    @contextlib.contextmanager
    def hold(self, label="other"):
        """Take the lock, recording the wait and the hold under ``label``."""
        requested = time.perf_counter()
        with self._stats_lock:
            self._waiting += 1
        try:
            self._lock.acquire()
        finally:
            with self._stats_lock:
                self._waiting -= 1
        waited = time.perf_counter() - requested
        acquired = time.perf_counter()
        self._holder = label
        try:
            yield
        finally:
            held = time.perf_counter() - acquired
            self._holder = None
            self._lock.release()
            self._record(label, waited, held)

    def __enter__(self):
        """``with _exec_lock:`` still works, and lands under "other"."""
        self._ctx = self.hold()
        return self._ctx.__enter__()

    def __exit__(self, *exc):
        ctx, self._ctx = self._ctx, None
        return ctx.__exit__(*exc)

    def _record(self, label, waited, held):
        with self._stats_lock:
            entry = self._stats.get(label)
            if entry is None:
                entry = {"acquisitions": 0, "wait_seconds": 0.0,
                         "held_seconds": 0.0, "max_wait_seconds": 0.0}
                self._stats[label] = entry
            entry["acquisitions"] += 1
            entry["wait_seconds"] += waited
            entry["held_seconds"] += held
            if waited > entry["max_wait_seconds"]:
                entry["max_wait_seconds"] = waited

    def snapshot(self):
        """Counters so far, as plain data. Cumulative, never reset.

        A stress tier takes the difference between two of these, the same way
        the container stats sampler is read: an absolute total across a run
        that includes the baseline would not describe any one tier.
        """
        with self._stats_lock:
            labels = {
                label: dict(entry) for label, entry in self._stats.items()
            }
            waiting = self._waiting
        return {
            "waiting": waiting,
            "holder": self._holder,
            "labels": labels,
            "total_wait_seconds": round(
                sum(e["wait_seconds"] for e in labels.values()), 3
            ),
            "total_held_seconds": round(
                sum(e["held_seconds"] for e in labels.values()), 3
            ),
        }


_exec_lock = _ExecLock()


# Bounded, not serialized: how many Node subprocesses may run at once
# (common/exec_pool.js_parallelism). Sized on first use so the env is fully
# populated.
_js_slots: "threading.BoundedSemaphore | None" = None
_js_slots_lock = threading.Lock()


def _js_slot() -> "threading.BoundedSemaphore":
    global _js_slots
    with _js_slots_lock:
        if _js_slots is None:
            _js_slots = threading.BoundedSemaphore(js_parallelism())
        return _js_slots

# Module bindings created by user `import` statements, keyed by session. This is
# what makes an upstream node's `import numpy as np` visible downstream (#158).
#
# Deliberately narrow: only names produced by executing top-level Import /
# ImportFrom statements land here, never ordinary user variables. So a dataflow
# shares its imports but two nodes still cannot leak `df` into each other.
#
# Consequence worth knowing: a node that relies on an upstream import now depends
# on execution order. Run it alone in a fresh session and it fails, exactly as it
# did before. That is inherent to the requested behaviour, not a bug here.
#
# There is no session-close signal in this process (artifacts are session-scoped
# in DuckDB and simply persist), so this is an LRU capped at _MAX_IMPORT_SESSIONS
# rather than something evicted on disconnect. Mutated only under _exec_lock.
_session_imports: "collections.OrderedDict[str, dict]" = collections.OrderedDict()
_MAX_IMPORT_SESSIONS = 32


def _import_bindings_for(session_id):
    """Return the accumulated import bindings for ``session_id`` (never None).

    Marks the session most-recently-used. Call under ``_exec_lock``.
    """
    key = session_id or ''
    bindings = _session_imports.get(key)
    if bindings is None:
        return {}
    _session_imports.move_to_end(key)
    return bindings


# A node's code is the body of a function whose parameters are the inputs it
# reads, input_0, input_1, ... (util/input_names.py, shared with the isolated
# child and the JavaScript wrapper, so the three agree on every name).


def _hoist_user_imports(code, ns, session_id, skip=()):
    """Execute the user's top-level imports into ``ns`` and remember them.

    ``code`` is the node body as the frontend sends it - every line already
    indented by four spaces, ready to be dropped under
    ``input_names.user_code_header`` - so it has to be dedented before it will
    parse.

    Only ``import`` / ``from ... import`` statements at the *top level* of the
    body are hoisted. Imports nested inside ``try`` / ``if`` / a function are
    left alone: they are conditional by intent, and running them here would turn
    a guarded optional dependency into a hard failure.

    A failing import is swallowed. The statement is still present in the function
    body, so it raises there - at the line the user wrote, with the traceback they
    expect - instead of failing the node from inside this helper.

    *skip* names the modules the node's package ships (#468). Importing one of
    those is left to the function body and never remembered: they are this
    package's nodes' alone, and the isolated path does the same.

    Call under ``_exec_lock``.
    """
    import ast
    import textwrap

    from utk_curio.sandbox.util.package_modules import without_package_imports

    try:
        tree = ast.parse(textwrap.dedent(code))
    except SyntaxError:
        # Let the real exec report it, so the user sees one coherent error.
        return

    statements = [
        kept for kept in (
            without_package_imports(node, skip) for node in tree.body
            if isinstance(node, (ast.Import, ast.ImportFrom))
        )
        if kept is not None
    ]
    if not statements:
        return

    captured: dict = {}
    for statement in statements:
        module = ast.Module(body=[statement], type_ignores=[])
        try:
            exec(compile(module, '<curio-imports>', 'exec'), ns, captured)
        except Exception:
            continue

    if not captured:
        return

    ns.update(captured)

    key = session_id or ''
    bindings = _session_imports.get(key)
    if bindings is None:
        bindings = {}
        _session_imports[key] = bindings
        while len(_session_imports) > _MAX_IMPORT_SESSIONS:
            _session_imports.popitem(last=False)
    bindings.update(captured)
    _session_imports.move_to_end(key)


@contextlib.contextmanager
def chdir_locked(launch_dir):
    """Process-wide ``os.chdir`` guarded by ``_exec_lock``.

    Flask runs with ``threaded=True`` and ``os.chdir`` is process-wide, so
    without serialization the /get handler's save/chdir/restore can
    interleave with /exec's and leave cwd pointing at the wrong directory
    mid-execution. ``execute_code`` already takes ``_exec_lock``; callers
    that need cwd to point at ``launch_dir`` (e.g. /get re-opening a
    raster artifact via a relative path) must take the same lock.

    Falls back to a no-op when ``launch_dir`` is falsy or no longer exists,
    matching the prior /get behaviour.
    """
    if not launch_dir:
        yield
        return
    # Labelled: this is the artifact-serving side of the lock, and telling it
    # apart from execution is the whole point of the counters.
    with _exec_lock.hold("chdir"):
        original = os.getcwd()
        try:
            os.chdir(launch_dir)
        except OSError:
            yield
            return
        try:
            yield
        finally:
            os.chdir(original)


def _worker_init():
    """Load all heavy imports once. Called at sandbox startup."""
    global _globals_cache

    import warnings
    warnings.filterwarnings('ignore')

    # pyproj bundles a proj.db that can lag behind the system PROJ runtime
    # (e.g. conda proj 9.7+ uses layout 1.6 while pyproj 3.7.2's bundled
    # copy is layout 1.4).  set_data_dir() is pyproj's public API for this;
    # it is priority-1 in get_data_dir() and overrides the stale bundled
    # path.  The guard ensures this only fires when the conda-style directory
    # actually exists, so non-conda installs are unaffected.
    import pathlib as _pathlib
    import sys as _sys
    import pyproj.datadir as _pyproj_datadir
    _system_proj = _pathlib.Path(_sys.prefix) / "Library" / "share" / "proj"
    if (_system_proj / "proj.db").exists():
        _pyproj_datadir.set_data_dir(str(_system_proj))

    import geopandas as gpd
    import pandas as pd
    import json
    import mmap
    import zlib
    import os
    import time
    import hashlib
    import ast
    import io
    # The libraries below are not used by this module - they exist purely to be
    # pre-seeded into every node's namespace. The legacy subprocess wrapper
    # (utk_curio/sandbox/python_wrapper.txt) did `from ...util.parsers import *`,
    # and parsers.py has no __all__, so it leaked exactly these into user scope.
    # Moving execution in-process dropped them, which is why `np` and shapely
    # stopped working while `pd`/`gpd` kept working (#158). Keep this list
    # explicit rather than restoring `import *` so the contract is greppable.
    # Curio's own functions for node code are the curio_ ones
    # skills/node-functions/SKILL.md lists, and no other.
    import datetime
    import math
    import shapely
    import duckdb
    import numpy as np
    from shapely import wkt

    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.input_layers import curio_layer

    _globals_cache = {
        '__builtins__': __builtins__,
        'warnings': warnings,
        'gpd': gpd,
        'pd': pd,
        'json': json,
        'mmap': mmap,
        'zlib': zlib,
        'os': os,
        'time': time,
        'hashlib': hashlib,
        'ast': ast,
        'io': io,
        # Restored star-import leakage - see the import block above (#158).
        'np': np,
        'numpy': np,
        'shapely': shapely,
        'wkt': wkt,
        'math': math,
        'datetime': datetime,
        'Path': _pathlib.Path,
        'duckdb': duckdb,
        # The Edit Features node's code applies its edit list with it (#662).
        'curio_edit_features': edit_features,
        # A layer chip, [!! input_0:roads !!], reads one layer of an input with it.
        'curio_layer': curio_layer,
    }


def _resolve_outputs_elem(elem, session_id=None, saved_paths=None, *, raster_from=None):
    """Resolve one element of an 'outputs' bundle to its concrete Python value.

    An 'outputs' input - from a node's several input circles, or a Data Pool's
    multi-layer wrapper - bundles one entry per connected circle / layer. An entry is one of:
      * a DuckDB reference: a `{'path', ...}` dict, or a bare artifact-id/filename
        string (a project restored from persisted outputs seeds the latter):
        loaded from DuckDB, and read as an input reads a stored value
        (``stored_inputs.read_stored``), one Autark layer as its frame and
        several as the list of them;
      * an inline `{'dataType', 'data'}` envelope (e.g. a Data Pool layer
        `{'dataType':'geodataframe','data':<FeatureCollection>,'layerName':...}`
        wired straight into a code node): reconstructed with `parseInput`
        (``stored_inputs.read_element``), each Python node's raster in it
        read by *raster_from*, which a request's list is read with
        (``stored_inputs.raster_from_output``);
      * any other already-concrete value, used as-is.
    Distinguishing on the keys keeps refs loading while letting inline values flow
    through instead of raising KeyError('path'). A ref that is a saved output
    of the run's dataflow is read in place from *saved_paths* when the store
    has no row for it (``parsers.load_artifact``). A wrapper a loaded output
    holds that names other outputs is read as it is stored: only a node's one
    input reads the outputs its wrapper names (:func:`_expand_outputs_wrapper`).
    """
    from utk_curio.sandbox.util.parsers import load_artifact
    from utk_curio.sandbox.util.stored_inputs import is_ref, read_element, read_stored, ref_name

    if is_ref(elem):
        return read_stored(load_artifact(ref_name(elem), session_id=session_id, saved_paths=saved_paths))
    return read_element(elem, raster_from=raster_from)


def _read_request_list(file_path, into, session_id=None, saved_paths=None):
    """Read each input of a run's own list, *file_path*, into the list *into*
    as it comes (:func:`_resolve_outputs_elem`), those gathered on one circle
    into a list of their own there (``stored_inputs.request_list``). The list
    the request carries is taken as it is. The text of one, from a caller that
    sends it as text, is read as the literal it is
    (``stored_inputs.read_bundle``), never as an expression. Each Python
    node's raster an element holds is read from the output it was read from."""
    raster_from = raster_from_output(session_id=session_id, saved_paths=saved_paths)

    def read(elements, held):
        for elem in elements:
            if isinstance(elem, Gathered):
                held.append(type(elem)())
                read(elem, held[-1])
            else:
                held.append(_resolve_outputs_elem(
                    elem, session_id=session_id, saved_paths=saved_paths, raster_from=raster_from,
                ))

    read(request_list(file_path if isinstance(file_path, list) else read_bundle(file_path)), into)


def _expand_outputs_wrapper(input_data, session_id=None, saved_paths=None):
    """A node's one input as user code reads it (``stored_inputs.read_stored``).

    One envelope of a frame, as an Autark node hands on one layer, is that
    frame. A bundle (an ``outputs`` wrapper) reaches a code node in one of two
    shapes:
      * live  - an inline list of refs, already expanded by the caller's
        `data_type == 'outputs'` branch; passed through here untouched.
      * reloaded - when the upstream bundle was persisted (project save, an
        Autark node's layers, or the JS-node I/O round-trip through DuckDB),
        the node receives a single ref to it, which `load_from_duckdb` hands
        back as the whole `{dataType:'outputs', data:[...]}` wrapper dict,
        whatever dataType the request names. Without this, user code gets the
        wrapper object (e.g. `const [a,b] = input_0` → "input_0 is not iterable").
    In the reloaded case, resolve each inner element so the input matches the
    live list: the outputs it names are read too, which the backend checks
    first (``node_exec.wrapped_input_names``).
    """
    from utk_curio.sandbox.util.stored_inputs import read_stored

    return read_stored(
        input_data,
        lambda _index, elem: _resolve_outputs_elem(elem, session_id=session_id, saved_paths=saved_paths),
    )


def _make_curio_data_path(dataset_paths):
    """Resolver injected into user code as ``curio_data_path(dataset_id)``.

    Generated Data Loading nodes reference datasets by id instead of a baked-in
    absolute path; the backend resolves the ids it finds in the code and passes
    the mapping here. Missing ids raise with an actionable message rather than
    surfacing a broken foreign path from another machine or user. The whole
    path of a folder or a file outside Curio is in the mapping as itself, when
    the code holds it as text.
    """
    from utk_curio.sandbox.util.catalog_helpers import MAX_NAMED_DATASETS, names_a_path

    mapping = dict(dataset_paths or {})

    def curio_data_path(dataset_id):
        path = mapping.get(str(dataset_id))
        if not path and names_a_path(dataset_id):
            raise RuntimeError(
                f"Curio did not find the path {dataset_id} in this node's code. It looks at a path before the code "
                'runs, so write it whole, as text in the call, such as curio_data_path("/data/records"), or take it '
                f"from a Text widget. A node names at most {MAX_NAMED_DATASETS} datasets and paths."
            )
        if not path:
            raise RuntimeError(
                f"Dataset '{dataset_id}' is not available in this environment - "
                "install it from the Data Catalog drawer (or re-import the "
                "source file), then run this node again."
            )
        return path

    return curio_data_path


def _stage_package_modules(package_modules):
    """The modules the node's package ships, linked into a folder of this run's
    own as the isolated path links them into the child's scratch (#468).

    Returns ``(run_dir, (folder, names))``: *run_dir* is removed when the run
    ends, and ``(folder, names)`` is what ``package_modules.importable`` takes.
    ``(None, (None, ()))`` when the package ships none or nothing could be
    staged; the node's import then fails naming the module.
    """
    if not package_modules:
        return None, (None, ())
    from utk_curio.sandbox.isolation.supervisor import make_scratch_dir
    from utk_curio.sandbox.util.parsers import _shared_data_dir
    from utk_curio.sandbox.util.staging import stage_package_modules

    try:
        run_dir = make_scratch_dir(str(_shared_data_dir()))
    except OSError:
        return None, (None, ())
    staged = stage_package_modules(package_modules, run_dir)
    if not staged:
        return run_dir, (None, ())
    return run_dir, (os.path.join(run_dir, staged["root"]), tuple(staged["names"]))


def _stage_files(tiles, server_runs):
    """The map tiles the node's code reads and what servers have of its runs,
    linked into a folder of this run's own as the isolated path links them into
    the child's scratch.

    Returns ``(run_dir, tiles, runs)``: *run_dir* is removed when the run ends,
    and the others are what ``install_catalog_helpers`` takes. ``(None, {}, {})``
    for a run that reads neither. Raises ``staging.NotStaged``, and leaves no
    folder, when they cannot be linked: the node then fails in its words."""
    if not tiles and not server_runs:
        return None, {}, {}
    from utk_curio.sandbox.isolation.supervisor import cleanup_scratch, make_scratch_dir
    from utk_curio.sandbox.util.parsers import _shared_data_dir
    from utk_curio.sandbox.util.staging import not_staged, stage_server_runs, stage_source_tiles

    try:
        run_dir = make_scratch_dir(str(_shared_data_dir()))
    except OSError as error:
        raise not_staged(error, "the map tiles it reads" if tiles else "the files of its runs") from None
    try:
        return run_dir, stage_source_tiles(tiles, run_dir), stage_server_runs(server_runs or {}, run_dir)
    except BaseException:
        cleanup_scratch(run_dir)
        raise


def _node_duckdb_base():
    """``exec-scratch``, the folder that holds the runs' scratch folders,
    made by ``exec_folders`` when it is not there: while a run runs, each
    DuckDB database its code opens spills in a folder of its own there,
    named for the database, which DuckDB makes at the database's first spill
    and removes as the database closes, so one that outlives the run, as the
    module's default connection does, keeps its folder in the next run
    (``node_code_environment.duckdb_spilling_in``). No run removes it, as it
    holds every run's folders. None when it cannot be made: they spill where
    DuckDB spills."""
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    try:
        with exec_folders.open_base(exec_folders.scratch_base(str(_shared_data_dir())), create=True) as base:
            return base.path
    except OSError:
        # Not made, or not a folder (exec_folders.LinkRefused): the run's
        # databases spill where DuckDB spills.
        return None


def _put_back_the_environment(environment):
    """``os.environ`` as *environment* again, once a node's code has run in
    this process: each variable the code added removed, and each it changed
    or removed set back to its value.

    A node runs in the sandbox's own process (:func:`execute_code`), which
    every later node of every dataflow shares, so a variable its code set
    would reach them all. Only what the code changed is written, so a
    variable it left alone, a thread count's among them, is never set again.
    A library that read a variable when it started keeps what it read, as
    cuBLAS keeps the ``CUBLAS_WORKSPACE_CONFIG`` it read when CUDA started;
    and a library's own settings, such as torch's deterministic mode, are the
    code's to put back."""
    for name in [name for name in os.environ if name not in environment]:
        os.environ.pop(name, None)
    for name, value in environment.items():
        if os.environ.get(name) != value:
            os.environ[name] = value


def execute_code(code, file_path, node_type, data_type, launch_dir=None, session_id=None, save_dataset=True,
                 dataset_paths=None, secrets=None, collections=None, media_dir=None, models=None,
                 dataset_formats=None, package_modules=None, input_slots=None, saved_paths=None,
                 imports_session=None, model_weights=None, tiles=None, output_session=None, accounts=None,
                 document_rules=None, server_runs=None):
    """
    Execute user code in-process using pre-loaded library globals.

    file_path:  the node's input: an output's id, or for a bundled input
                (*data_type* ``outputs``) the list of its references and
                inline values, taken as it is, or the text of that list, read
                as the literal it is (``stored_inputs.read_bundle``).

    session_id: Bearer token of the requesting session. Artifacts are stored and
                loaded scoped to this session so concurrent sessions never share
                execution state - even if they share the same user account.

    imports_session: the session the code's top-level imports are remembered
                under for the nodes after it (#158); *session_id* when not
                given. A kept run's artifacts carry a session of their own, its
                imports the caller's.

    output_session: the session the output is stored under, *session_id* when
                not given: a kept run's own, when it reads its input in the
                caller's. One that names an account has the output, and the
                files the run writes for it, in that account's folder
                (``util/results.py``).

    save_dataset: changes nothing for a Python node, whose saved output is its
                artifact's own file, linked by the Data Catalog. Kept so this
                and ``runner.execute_isolated``, which the caller picks
                between, take the same arguments.

    saved_paths: {name: {"path" or "session", "dataType"}} for the inputs the
                backend resolved for the run's dataflow, each read, when the
                store has no row for it this session may read, in place from
                the file its owner's store holds, or from the store under the
                kept session that made it (``parsers.load_artifact``).

    dataset_paths: {datasetId: absolutePath} for the code's
                curio_load_data / curio_data_path / curio_load_collection
                calls, resolved (auth-scoped and containment-checked) by the
                backend.

    dataset_formats: {datasetId: {"format", "layerType"}}, how
                curio_load_data reads each of those datasets.

    collections, media_dir: where each curio_load_collection("<id>")
                collection's files are, and where a node may write the files
                it derives.

    models:     {modelId: folder} for the code's curio_load_model("<id>") calls.

    model_weights: {modelId: folder} for the models whose weights their
                operator fetched under --model-weights-dir, read where they are.

    tiles:      the map tiles of the code's curio_load_tiles calls, each among
                those this Curio keeps (``collections.tile_refs``), linked into
                a folder of this run's own until it ends.

    server_runs: what servers have of the setups the code's curio_load_runs
                calls name (``common/server_runs.handed``), in the same folder.

    package_modules: {"root", "names"}, or a list of them: the modules the
                node's package ships beside its templates, and those of the
                packages it depends on, importable by name for this run only
                (#468, ``util/package_modules.py``).

    input_slots: the wired circles, in circle order: the value on circle k is
                the code's ``input_k`` (``util/input_names.py``).

    accounts:   the accounts whose files the run opens
                (``own_files.accounts_of``): a file its inputs, or a dataset
                it loads, name in another account's media folder is opened in
                that of one of these that holds it.

    document_rules: the rules of the document the node's code gives to a
                function of its package (``util/documents.py``): the run checks
                the document by them, and shows the message of an error the
                package defines alone.

    Returns {'stdout': [str, ...], 'stderr': str, 'output': {'path': str, 'dataType': str}}
    """
    import io as _io
    import os
    import sys
    import time
    import contextlib
    import traceback
    import warnings

    from utk_curio.sandbox.isolation.supervisor import cleanup_scratch
    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util import documents, input_names, output_files, own_files
    from utk_curio.sandbox.util.codec import RasterNotWhole, TableNotWritten, detect_kind
    from utk_curio.sandbox.util.parsers import _make_id, load_artifact, save_to_duckdb
    from utk_curio.sandbox.util.staging import NotStaged
    from utk_curio.sandbox.util.user_code import compile_user_code

    # _exec_lock serializes sys.stdout mutation, os.chdir and os.environ.
    with _exec_lock.hold("exec_in_process"):
        # The run has its place: its reply goes quiet until it ends (#889).
        run_place.took_place()
        t0 = time.perf_counter()
        original_dir = os.getcwd()
        # Every later node of every dataflow runs in this process: what the
        # code does to the environment is put back once it ends.
        original_environment = dict(os.environ)
        if launch_dir:
            os.chdir(launch_dir)

        captured_stdout = _io.StringIO()
        captured_stderr = _io.StringIO()
        result = {'path': '', 'dataType': 'str'}
        t_load = t_code = t_save = t0
        # #468: the package's own modules, importable until the run ends.
        modules_dir, modules = _stage_package_modules(package_modules)
        # The folder of the map tiles and the runs the code reads, until the run
        # ends.
        files_dir = None
        # The id the output is stored as, and the folder of the files the run
        # returns, named after it (util/output_files.py): made when the code
        # first writes there, removed when the run stores no output.
        art_id, made_in = _make_id(), output_session or session_id
        # Where each DuckDB database the code opens spills, in a folder of its
        # own named for the database.
        node_duckdb_base = _node_duckdb_base()

        try:
            # catch_warnings: a node's run keeps the warning filters it changes
            # to itself (#749). A library imported here stays imported in this
            # process, and one that turns every warning on at import
            # (pythermalcomfort) did so for every later node, in every session.
            # _exec_lock serializes runs, so restoring the filters is safe.
            with warnings.catch_warnings(), \
                 contextlib.redirect_stdout(captured_stdout), \
                 contextlib.redirect_stderr(captured_stderr), \
                 importable(*modules), \
                 duckdb_spilling_in(node_duckdb_base):

                # Fresh namespace per call, so user *variables* never leak between
                # executions. Imports are the deliberate exception: this session's
                # accumulated import bindings are layered in so an upstream node's
                # `import numpy as np` reaches downstream nodes (#158).
                ns = dict(_globals_cache)
                imports_key = imports_session if imports_session is not None else session_id
                ns.update(_import_bindings_for(imports_key))
                # dev/116: connection keys, reachable only through this callable.
                ns['curio_secret'] = make_curio_secret(secrets)

                from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers

                files_dir, staged_tiles, staged_runs = _stage_files(tiles, server_runs)
                install_catalog_helpers(
                    ns,
                    data_path=_make_curio_data_path(dataset_paths),
                    formats=dataset_formats,
                    collections=collections,
                    media_dir=media_dir,
                    models=models,
                    model_weights=model_weights,
                    output_dir=str(output_files.run_output_dir(art_id, made_in)),
                    tiles=staged_tiles,
                    tiles_base=files_dir,
                    server_runs=staged_runs,
                    accounts=accounts,
                )
                # Code that still reads `arg` or `input`, or holds a chip spelled
                # [!! input 0 !!], is told what to write instead, rather than
                # reaching Python's built-in input() or a SyntaxError.
                legacy = input_names.legacy_input_problem(code)
                if legacy:
                    raise RuntimeError(legacy)
                # Hoist this node's own top-level imports before defining userCode,
                # so they are recorded for later nodes in the same session. The
                # statements stay in the function body too - re-importing is a
                # sys.modules hit, and it keeps a standalone run of this node working.
                _hoist_user_imports(code, ns, imports_key, skip=modules[1])
                if document_rules is not None:
                    # Last, so no name an earlier node imported takes its place.
                    ns['checked'] = documents.checker(document_rules)
                # A relative path in docs/ that this folder does not hold reads
                # the file Curio ships (util/user_code.py).
                exec(compile_user_code(code, os.getcwd()), ns)

                # Load input from DuckDB. What its read raises as a KeyError,
                # or refuses in words (a list or dict output's JSON past the
                # limit, or one that cannot be decompressed:
                # parsers._held_json), fails the node with that message
                # alone, before its code runs.
                input_data = ''
                try:
                    if data_type == 'outputs':
                        input_data = []
                        _read_request_list(file_path, input_data, session_id=session_id, saved_paths=saved_paths)
                    elif file_path:
                        # The store, or a saved output of the dataflow, read in
                        # place (#407).
                        input_data = load_artifact(file_path, session_id=session_id, saved_paths=saved_paths)
                    input_data = _expand_outputs_wrapper(input_data, session_id=session_id, saved_paths=saved_paths)
                except (KeyError, ReadRefused) as refused:
                    raise InputNotLoaded(refused) from None
                # A raster an Autark node handed on arrives as a rasterio
                # dataset, as a Python node's raster does.
                from utk_curio.sandbox.util.rasters import python_raster_dir, rasters_for_python
                input_data = rasters_for_python(input_data, python_raster_dir, several=data_type == 'outputs')
                t_load = time.perf_counter()

                # Each wired circle k is the code's input_k. dev/120: no
                # name-keyed I/O check here: the type contract is the
                # template's declared ports, enforced by the canvas at connect
                # time.
                inputs = input_names.split_inputs(input_data, input_slots, data_type)

                # Code that reads an input none arrived on would fail on the
                # first `input_0[...]` with a confusing `'NoneType' object is
                # not subscriptable`. Fail here instead, naming the circle, so
                # the user looks at what feeds it (unwired, unrun or failed).
                # An AST walk, so a node that merely spells the name in a
                # comment or a string is not refused (#273).
                missing = input_names.missing_input(code, inputs)
                if missing:
                    raise RuntimeError(missing)

                # Run user code, its inputs' files opened in the run's own
                # accounts where they hold them.
                output = ns['userCode'](**own_files.owned(inputs, accounts))
                t_code = time.perf_counter()

                # Classify output (dev/120: classified, never refused by node name).
                out_kind = detect_kind(output)

                # Save output to DuckDB, tagged with the session that produced
                # it. A saved output is this artifact's own file, which the
                # Data Catalog links (``bundle.install_node_output``), so a
                # run with Save on writes nothing else.
                result_path = save_to_duckdb(output, node_id=node_type, session_id=made_in, art_id=art_id)

                result = {'path': result_path, 'dataType': out_kind}
                t_save = time.perf_counter()

        except (NotALiteral, InputNotLoaded, NotStaged) as refused:
            # A bundled input whose text is not a literal, an input whose read
            # raised a KeyError or was refused in words, or a map tile or a file
            # of a run that is not there: the node fails with the message alone,
            # as on the isolated path, before its code runs.
            captured_stderr.write(str(refused))
        except (TableNotWritten, RasterNotWhole) as unwritten:
            # The store could not keep the output now (parsers.ArtifactKeep,
            # codec.NOT_KEPT_NOW), its table's write or spill, its JSON's
            # write, or its rows' write or commit, a raster written for the
            # run could not be written now, or a GeoTIFF of the run was left
            # cut short: the run fails in words, as on the isolated path.
            captured_stderr.write(str(unwritten))
        except BaseException as error:
            words = documents.words_of(error, modules[1]) if document_rules is not None else None
            captured_stderr.write(traceback.format_exc() if words is None else words)

        finally:
            _put_back_the_environment(original_environment)
            os.chdir(original_dir)
            for run_dir in (modules_dir, files_dir):
                if run_dir:
                    cleanup_scratch(run_dir)
            if not result['path']:
                output_files.forget_run_output(art_id, made_in)
            # The connection stays open. It used to be dropped here so the
            # backend could open the file read-only between runs, which made
            # the handle's lifetime a negotiation between two processes: the
            # reopen cost every execution, a collision made the backend read
            # nothing, and closing it under a concurrent request was the
            # cause of two failures the stress tiers found. The backend now
            # reads artifacts through /artifact-meta instead, so this process
            # is the only one that ever opens curio_data.duckdb and can keep
            # one connection for its lifetime. Anything that genuinely needs
            # the file free (teardown, tests) calls release_connection().
            t1 = time.perf_counter()
            print(
                f"[exec] load={t_load-t0:.3f}s  code={t_code-t_load:.3f}s"
                f"  save={t_save-t_code:.3f}s  total={t1-t0:.3f}s",
                file=sys.__stderr__,
                flush=True,
            )

        # dev/116: a printed key must not ride the response into the runtime
        # journal, the validation trail or a card. stderr, which holds the
        # traceback, is kept by the rule for a kept text, as the isolated
        # child keeps it (``redaction.redact_text``), and what the node
        # printed by the same rule a line at a time (``redaction.redact_lines``).
        stdout_lines = redact_lines(captured_stdout.getvalue(), secrets)
        return {
            'stdout': stdout_lines,
            'stderr': redact_text(captured_stderr.getvalue(), secrets),
            'output': result,
        }


def execute_tool(call, file_path, data_type, launch_dir=None, **staged):
    """Make the call *call* of a package's tool (``util/tool_calls.py``) in
    this process, as a node's code runs here: one at a time, in *launch_dir*,
    its input and its package's modules staged in a folder of its own
    (``runner.tool_request``, whose arguments *staged* holds), and what its
    code does to the environment and the warnings put back. Returns what
    ``runner.execute_tool`` does, checked by the same rules."""
    import json
    import warnings

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import runner, supervisor
    from utk_curio.sandbox.util import tool_calls

    with _exec_lock.hold("tool_in_process"):
        # The call has its place: its reply goes quiet until it ends (#889).
        run_place.took_place()
        folder = reads.folder_here("this tool")
        original_dir, original_environment = os.getcwd(), dict(os.environ)
        try:
            if launch_dir:
                os.chdir(launch_dir)
            request = runner.tool_request(call, file_path, data_type, folder, **staged)
            with warnings.catch_warnings(), duckdb_spilling_in(_node_duckdb_base()):
                written = tool_calls.made(request, folder)
            raw = json.dumps(written, ensure_ascii=False, allow_nan=False)
        finally:
            _put_back_the_environment(original_environment)
            os.chdir(original_dir)
            supervisor.cleanup_scratch(folder)
    return reads.tool_result(raw.encode("utf-8", "replace"), call)


# ── Node-internal stream crash ───────────────────────────────────────────────

# Node's bundled HTTP client asserts on its own state rather than raising:
#
#   AssertionError [ERR_ASSERTION]: assert(!this.paused)
#       at Parser.finish (node:internal/deps/undici/undici:7388:9)
#       at Socket.onHttpSocketEnd (node:internal/deps/undici/undici:7827:34)
#
# undici pauses its parser to apply backpressure while the consumer works on a
# chunk, and asserts if the socket ends in that window. Any JS node that streams
# a file and does per-chunk work is exposed: @urban-toolkit/autk-db's
# `streamPbfBlocks` awaits a callback for every block of the PBF it is reading
# over HTTP from the backend's /file route, so the OSM examples sit in that
# window for most of their runtime.
#
# It aborts the process from inside an internal event handler. There is no
# exception to catch (the JS wrapper's try//catch never sees it), no partial
# result, and no user-code defect to report - the same node succeeds on the next
# run. It is intermittent: in one CI run 10 of 12 autk-grammar executions
# finished normally and 2 died here, and it has been observed on main as well as
# on this branch.
#
# The cause is an undici regression (nodejs/undici#5360), bundled with Node 24
# from 24.17 on and fixed in undici 8.6. The project now runs Node 26, which
# bundles undici 8, so this should no longer fire; the retry stays as a safety
# net for a local install on an affected Node 24.
_NODE_INTERNAL_STREAM_CRASH_MARKERS = ('assert(!this.paused)', 'undici')


def is_node_internal_stream_crash(exit_code, stdout_lines, stderr_lines) -> bool:
    """Whether Node aborted inside its own HTTP parser, losing the execution.

    Narrow on purpose - all three must hold:

    - the process failed (``exit_code`` non-zero),
    - it produced no result line, so nothing of the run survived and re-running
      cannot discard a result the user would otherwise have seen,
    - stderr carries the assertion *and* names undici, so a user's own
      ``assert`` cannot be mistaken for it.

    A user-code error does not match: the wrapper catches it and still prints a
    ``__CURIO_JSON_RESULT__`` line with ``success: false``. Nor does a killed or
    OOM process, which leaves no such stderr. Callers may therefore treat a true
    return as "this run told us nothing" and retry it.
    """
    if exit_code == 0:
        return False
    if any(line.startswith('__CURIO_JSON_RESULT__') for line in stdout_lines):
        return False
    stderr_text = '\n'.join(stderr_lines)
    return all(marker in stderr_text for marker in _NODE_INTERNAL_STREAM_CRASH_MARKERS)


# Placeholder the frontend puts where a backend URL belongs in code destined for
# this sandbox (autkGrammarBehavior.SANDBOX_BACKEND_URL_TOKEN). It is resolved
# here, in the process that actually performs the fetch, rather than guessed in
# the browser bundle.
_SANDBOX_BACKEND_URL_TOKEN = '__CURIO_BACKEND_URL__'

#: The longest one Node.js run may take. Past it, Node is killed with every
#: process it started (on Windows, Node alone), and the run raises
#: ``subprocess.TimeoutExpired``.
JS_TIMEOUT_SECONDS = 3000

#: How long Node's pipes may stay open once Node and every process it started
#: have been killed. Only a process the kills missed can hold them; past this,
#: their readers stop, and the run ends and frees its slot.
JS_OUTPUT_GRACE_SECONDS = 5

#: POSIX: Node runs in a session of its own, so a kill of its process group
#: reaches every process it started, and a selector can wait on its pipes.
#: Windows has neither: a kill reaches Node alone, and a read just waits.
_IS_POSIX = os.name == 'posix'

#: Linux: no process Node starts can leave Node's process group, which a
#: seccomp filter denies it (:func:`_node_command`).
_IS_LINUX = sys.platform.startswith('linux')

#: The variable that marks a run's processes: Node's environment holds it,
#: with a value of the run's own, and every process Node starts inherits it
#: unless it is given an environment of its own. Off Linux it finds one that
#: left Node's process group.
_RUN_MARK = 'CURIO_JS_RUN'

#: How often a reader waiting on a quiet pipe looks whether to stop.
_PIPE_POLL_SECONDS = 0.1

#: How often the wait for Node looks whether the run was stopped where
#: ``Popen.wait`` waits for it (:func:`_wait_for_node`).
_STOP_LOOK_SECONDS = 0.25

#: The longest line of Node's standard output a run reads, in characters:
#: the most JSON Curio keeps of a node's output (``json_zlib.MAX_JSON_BYTES``).
#: A result line longer than this fails its run (:func:`run_js_script`).
MAX_RESULT_LINE = MAX_JSON_BYTES

#: How much of a line longer than a reader reads is kept: its start, which
#: says what the line was.
_CUT_LINE_START = 2_000


class _CutLine(str):
    """The start of a line of Node's output longer than its reader reads
    (:func:`_read_node_pipe`), the rest of it read and dropped."""


class _Line:
    """The parts of one line of Node's output read so far: all of them up to
    *most* characters (None: any number), then only the line's start."""

    def __init__(self, most):
        self._most = most
        self._parts = []
        self._held = 0
        self._cut = False

    def __bool__(self):
        return bool(self._parts)

    def add(self, part):
        if self._cut:
            return
        if self._most is not None and self._held + len(part) > self._most:
            start, count = [], 0
            for piece in self._parts + [part]:
                start.append(piece[:_CUT_LINE_START - count])
                count += len(start[-1])
                if count >= _CUT_LINE_START:
                    break
            self._parts, self._cut = [''.join(start)], True
            return
        self._parts.append(part)
        self._held += len(part)

    def taken(self):
        """The line read, ended: its text, or its start (:class:`_CutLine`)."""
        text = ''.join(self._parts)
        line = _CutLine(text) if self._cut else text
        self._parts, self._held, self._cut = [], 0, False
        return line


def _pipe_lines(pipe, most):
    """Each line the text pipe *pipe* reads, without its newline, one longer
    than *most* characters as its start alone (:class:`_CutLine`), the rest
    of it read and dropped."""
    while True:
        line = pipe.readline() if most is None else pipe.readline(most + 1)
        if not line:
            return
        if most is None or line.endswith('\n') or len(line) <= most:
            yield line.rstrip('\n')
            continue
        start = _CutLine(line[:_CUT_LINE_START])
        while line and not line.endswith('\n'):
            line = pipe.readline(most + 1)
        yield start


def _read_node_pipe(pipe, keep, stop, most=None):
    """Hand *keep* each line of one of Node's pipes, without its newline,
    until the pipe ends or *stop* is set, then close the pipe. A line longer
    than *most* characters is handed as its start alone (:class:`_CutLine`),
    the rest of it read and dropped, so the reader holds at most *most*
    characters of a line.

    On POSIX it reads the pipe's descriptor only when a selector says
    something came, so it is never inside a read: it sees *stop* while a
    process Node started holds the pipe open and writes nothing, and no other
    thread has to close the pipe under a read (that close would wait for the
    read). Where a selector cannot wait on the pipe (Windows, or a pipe with
    no descriptor) it reads lines, and a read waits for a line or the end.
    """
    import codecs
    import io
    import selectors

    try:
        fd = None
        if _IS_POSIX:
            with contextlib.suppress(AttributeError, OSError, ValueError):
                fd = pipe.fileno()
        if fd is None:
            for line in _pipe_lines(pipe, most):
                keep(line)
                if stop.is_set():
                    break
            return
        # Read as the text pipe would: utf-8 with bad bytes replaced, and a
        # line ended by \r\n or \r as by \n.
        decoder = io.IncrementalNewlineDecoder(
            codecs.getincrementaldecoder('utf-8')(errors='replace'), translate=True)
        line = _Line(most)
        with getattr(selectors, 'PollSelector', selectors.SelectSelector)() as selector:
            selector.register(fd, selectors.EVENT_READ)
            while not stop.is_set():
                if not selector.select(_PIPE_POLL_SECONDS):
                    continue
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    data = b''
                *ends, rest = decoder.decode(data, final=not data).split('\n')
                for end in ends:
                    line.add(end)
                    keep(line.taken())
                if rest:
                    line.add(rest)
                if not data:
                    break
        if line:
            keep(line.taken())
    finally:
        with contextlib.suppress(OSError):
            pipe.close()


def _wait_for_node(proc, timeout):
    """Wait up to *timeout* for Node to exit, and raise
    ``subprocess.TimeoutExpired`` past it, as ``Popen.wait`` does, or
    ``run_place.RunStopped`` once the run is stopped.

    Where ``os.waitid`` is (Linux), Node is left unreaped: until it is reaped
    its pid, which is its process group's id, names no other process, so the
    kill of that group reaches this run's processes alone. Elsewhere
    ``Popen.wait`` reaps it.
    """
    import subprocess

    deadline = time.monotonic() + timeout
    if not (_IS_POSIX and hasattr(os, 'waitid') and proc.pid > 0):
        while True:
            run_place.raise_if_stopped()
            remaining = max(deadline - time.monotonic(), 0)
            try:
                proc.wait(timeout=min(remaining, _STOP_LOOK_SECONDS))
                return
            except subprocess.TimeoutExpired:
                if remaining <= _STOP_LOOK_SECONDS:
                    raise subprocess.TimeoutExpired(proc.args, timeout) from None
    delay = 0.0005
    while True:
        run_place.raise_if_stopped()
        try:
            if os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                return
        except ChildProcessError:  # reaped already
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout)
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, 0.05)


def _kill_marked(mark, since):
    """Kill every process started since *since* whose environment carries
    the run's *mark*, and return how many. A process can start another
    before it is killed, so this looks again until a look finds none, five
    looks at most."""
    try:
        import psutil
    except ImportError:  # a broken install: the group kill still runs
        return 0

    killed = 0
    for _ in range(5):
        found = 0
        for process in psutil.process_iter():
            try:
                if process.create_time() < since or process.environ().get(_RUN_MARK) != mark:
                    continue
                process.kill()
                found += 1
            except (psutil.Error, OSError):
                continue
        killed += found
        if not found:
            break
    return killed


def _kill_node(proc, mark, since):
    """Kill Node, if it still runs, with every process it started, and return
    how many processes carrying the run's *mark* were killed.

    On POSIX: every process started since *since* whose environment carries
    *mark* (every process Node starts inherits it unless given an environment
    of its own; off Linux, one that left Node's process group still carries
    it: ``detached: true`` calls setsid), then the group, which on Linux holds
    every process Node started, marked or not (:func:`_node_command`). On
    Windows, Node alone.
    """
    import signal

    killed = 0
    # A pid of 0 would name the sandbox's own group.
    if _IS_POSIX and proc.pid > 0:
        killed = _kill_marked(mark, since)
        # Node is unreaped here where _wait_for_node leaves it so, and a group
        # outlives Node while any process is in it: either way the group's id
        # names what this run started.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
    proc.kill()
    return killed


def _joined(threads, seconds):
    """Join *threads*, *seconds* for all of them; True when every one ended."""
    deadline = time.monotonic() + seconds
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    return not any(thread.is_alive() for thread in threads)


def _node_account(user_key=None, library_keys=None, visitor=False):
    """What a JavaScript run's Node switches to, ``{"uid", "gid", "groups",
    "nproc"}``, or None where Node runs as the sandbox does: the system
    account of the account the run is for, *user_key*, with the execution
    account's group and the group of each account whose files the run reads,
    *library_keys*, or for a hosted guest's run, which *visitor* marks, the
    hosted guests' own, as an isolated Python run switches
    (``runner.run_identity``), and the limit on that account's processes
    such a run has (``nproc``, ``CURIO_EXEC_NPROC``).

    Node switches exactly where an isolated Python child does: under
    ``CURIO_ISOLATION=fork``, with ``CURIO_EXEC_USER`` naming an account, and
    with a sandbox that can switch accounts. On Linux, where Node starts
    through the exec wrapper that switches it (:func:`_node_command`). Read
    on each run, from the environment, so the wrapper is given numbers.
    Raises KeyError when no account has the name ``CURIO_EXEC_USER`` gives,
    ``accounts.NotAnAccount`` when *user_key* names no account, and
    :class:`_NotARunsIdentity` for ids the zygote would refuse a run
    (``accounts.refusal``): a uid outside the accounts' range or the
    execution account's own, a gid that is not the uid, or a group that is
    neither the execution account's nor of the range. So the folder Node's
    run is given (:func:`_node_home`) and the wrapper are handed only ids
    the zygote would switch a child to.
    """
    if not _IS_LINUX or os.getuid() != 0:
        return None
    from utk_curio.sandbox.isolation import accounts, mode, runner

    name = os.environ.get('CURIO_EXEC_USER') or None
    if name is None or mode.mode_from_environment()[0].strip().lower() != mode.FORK:
        return None
    import pwd

    # Looked up here first: the isolation config takes a name no account
    # has for no execution account at all.
    execution = pwd.getpwnam(name)
    config = runner.IsolationConfig.from_environment()
    identity = runner.run_identity(config, user_key, library_keys, visitor=visitor)
    if identity is None:
        return None
    refused = accounts.refusal(identity, execution=(execution.pw_uid, execution.pw_gid))
    if refused is not None:
        raise _NotARunsIdentity(refused)
    return {**identity, "nproc": config.limits["nproc"]}


class _NotARunsIdentity(Exception):
    """Ids :func:`_node_account` made that the zygote would refuse a run
    (``accounts.refusal``), with its words."""


def _node_account_or_refusal(user_key, library_keys, visitor, node_type):
    """``(account, None)``: what a JavaScript run's Node switches to
    (:func:`_node_account`), None where it runs as the sandbox does; or
    ``(None, why)`` for a run that starts no Node and reads nothing for it,
    *why* the words it fails with, which go to the sandbox's log here with
    *node_type*. Where accounts apply, that is a run whose execution account
    does not exist, as the zygote does not start for one, a run that names
    no account, or a key that names none, in the words ``/exec`` answers it
    with (``runner.NO_ACCOUNT_WORDS``), and a run whose ids the zygote would
    refuse, in one line that names them (:class:`_NotARunsIdentity`)."""
    from utk_curio.sandbox.isolation import accounts

    try:
        return _node_account(user_key, library_keys, visitor), None
    except KeyError:
        refused = (
            f"Curio did not start Node.js: the execution account {os.environ.get('CURIO_EXEC_USER')!r} "
            f"does not exist, and a JavaScript node never runs as the sandbox's own account in its place."
        )
        print(f"[execJs] {refused}  node={node_type}", file=sys.__stderr__, flush=True)
        return None, refused
    except accounts.NotAnAccount:
        from utk_curio.sandbox.isolation import runner

        print(f"[execJs] refused: the run names no account  node={node_type}", file=sys.__stderr__, flush=True)
        return None, runner.NO_ACCOUNT_WORDS
    except _NotARunsIdentity as not_a_runs:
        refused = f"Curio did not start Node.js: {not_a_runs}."
        print(f"[execJs] {refused}  node={node_type}", file=sys.__stderr__, flush=True)
        return None, refused


@contextlib.contextmanager
def _node_home(account):
    """The HOME and TMPDIR of one Node process run as *account*, the system
    account :func:`_node_account` gives: a folder of that process's own,
    0700 and the account's, removed once the run has ended it and every
    process it started. It holds a link to each of Curio's DuckDB extensions
    where duckdb-wasm looks (``node_runtime.link_duckdb_extensions``), and a
    node's own files go there through ``os.tmpdir()``. Made, handed over and
    filled by descriptor, beside the runs' scratch folders
    (``exec_folders.new_folder``). None without the switch: Node then keeps
    the sandbox's HOME and TMPDIR."""
    if account is None:
        yield None
        return
    from utk_curio.sandbox.isolation import exec_folders, supervisor
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    folder, home = exec_folders.new_folder(
        exec_folders.scratch_base(str(_shared_data_dir())), "exec-", owner=account["uid"], group=account["gid"],
    )
    try:
        with folder:
            link_duckdb_extensions(folder, uid=account["uid"], gid=account["gid"])
        yield home
    finally:
        supervisor.cleanup_scratch(home)


def _node_command(env, user=None):
    """The command that starts Node for one run, *env* its environment.

    On Linux, Node starts through the exec wrapper of
    ``isolation/seccomp_filter.py``, the isolated child's filter code: Popen's
    ``start_new_session`` makes the wrapper a session and process group
    leader, and the wrapper denies the isolated child's denylist but its
    network calls (``seccomp_filter.NODE_CODE_DENIED``: ptrace, namespaces and
    mounts, setsid and setpgid among them) with EPERM to itself and to every
    process it starts, then execs Node, which keeps its pid. So no
    process Node starts can leave Node's process group, which the run kills
    when Node exits (:func:`_end_node_run`), whatever its environment. libuv's
    ``detached: true`` ignores the EPERM its setsid gets, so a detached child
    still starts, in that group. ``tests/test_js_run_kills_at_return.py``
    guards it; never weaken, skip or remove its tests.

    Under ``CURIO_ISOLATION=fork`` a run whose filter cannot be installed
    does not start Node and fails, saying why, as an isolated child that
    cannot confine itself does; otherwise Node then runs without it. With
    *user*, the system account :func:`_node_account` gives, whose ids it
    checked as the zygote checks a run's (``accounts.refusal``), the wrapper
    then switches to its uid, gid and groups with the isolated child's code,
    under the child's mask and its limit on the account's processes, and a
    run it cannot switch fails: Node never starts as the sandbox's account
    in its place. Node is found on *env*'s PATH, as Popen finds it, so a
    missing Node raises FileNotFoundError here, as Popen does. Off Linux,
    Node starts as it is.
    """
    import errno
    import shutil

    if not _IS_LINUX:
        return ['node', '--input-type=commonjs']
    node = shutil.which('node', path=os.pathsep.join(os.get_exec_path(env)))
    if node is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), 'node')
    from utk_curio.sandbox.isolation import mode, seccomp_filter

    requested = mode.mode_from_environment()[0].strip().lower()
    return seccomp_filter.exec_command(
        [node, '--input-type=commonjs'], required=requested == mode.FORK,
        user=None if user is None else (user["uid"], user["gid"]),
        groups=() if user is None else user["groups"],
        nproc=None if user is None else user.get("nproc"),
    )


def _end_node_run(proc, threads, stop, node_type, mark, since):
    """End a Node run once Node has exited or reached its timeout, or the run
    was stopped.

    Owner rule, 11-07, never to change and with no option to turn it off:
    every process a JavaScript node starts ends when the node returns. So
    first Node, if it still runs, is killed with every process it started
    (:func:`_kill_node`). Then Node is reaped and its pipes read out: their
    threads get ``JS_OUTPUT_GRACE_SECONDS`` to reach the pipes' end, readers
    still waiting are told to stop, and one that cannot stop (on Windows, a
    read under a process the kill did not reach) is left behind. The run
    ends anyway, and frees its slot. ``tests/test_js_run_kills_at_return.py``
    guards the rule; never weaken, skip or remove its tests.
    """
    import subprocess
    import sys

    killed = _kill_node(proc, mark, since)
    if killed:
        print(f"[execJs] Node.js ended; killed {killed} process(es) it started  node={node_type}",
              file=sys.__stderr__, flush=True)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=JS_OUTPUT_GRACE_SECONDS)
    if _joined(threads, JS_OUTPUT_GRACE_SECONDS):
        return
    stop.set()
    if not _joined(threads, 1):
        print(f"[execJs] left a pipe of Node.js open: a process it started still holds it  "
              f"node={node_type}", file=sys.__stderr__, flush=True)


def run_js_script(code, inputs, *, cwd, node_type, t0=None, node_modules=None, inputs_json=None,
                  user_key=None, library_keys=None, visitor=False):
    """Run JavaScript in one Node.js subprocess, the way a JS node runs.

    The code is wrapped by ``util/js_wrapper.mjs`` with each of *inputs*,
    ``{"input_k": value}``, as a parameter of that name (an ``input_k`` the
    code reads and *inputs* lacks is a parameter too, undefined), its bare
    package imports are resolved against *node_modules* (default: the
    sandbox's, ``node_runtime.node_modules_dir``), and it runs under the JS
    slot, once more if Node died in its own HTTP parser. The inputs go to
    Node as ``js_inputs.inputs_json`` writes them, or as *inputs_json*, that
    JSON already made of them (:func:`_js_inputs_in_a_child`), and there each
    file they name of another account is the run's own (``own_files.for_node``).

    :func:`execute_js_code` runs Node through this. Returns
    ``(result_json, user_log_lines, stderr_lines)``: the
    text of the result line, or None when Node printed none. A result line
    longer than :data:`MAX_RESULT_LINE` is read no further than its start
    and raises ``reads.ReadRefused`` in the words a Python node's output of
    that size fails with (``parsers.output_past_the_limit``). A missing Node
    raises, as ``subprocess`` does. Node runs at most ``JS_TIMEOUT_SECONDS``:
    past it, it is killed, and this raises ``subprocess.TimeoutExpired``. A
    run that is stopped (``run_place.stop``) has Node killed then, and this
    raises ``run_place.RunStopped``.
    Every process Node started is killed when Node exits, at that timeout or
    at the stop (:func:`_end_node_run`), so a run always ends and gives its
    slot back.

    Where an isolated Python run of the account *user_key* would switch to
    that account's system account, Node runs as it, with the groups of the
    accounts whose files the run reads, *library_keys*, or as the hosted
    guests' own for a hosted guest's run, which *visitor* marks
    (:func:`_node_account`), with a HOME and TMPDIR of its own
    (:func:`_node_home`), the account's USER and LOGNAME, its mask and its
    limit on processes. There a run that names no account does not start
    Node, as ``/exec`` starts no Python node for it, and neither does one
    whose execution account does not exist: this returns
    ``(None, [], [why])``.
    """
    import json
    import pathlib
    import re
    import secrets
    import subprocess
    import sys as _sys
    import threading
    import time

    if t0 is None:
        t0 = time.perf_counter()

    from utk_curio.sandbox.isolation import accounts

    # An account that does not exist stops the run here, as it stops the
    # zygote: Node never runs as the sandbox in the account's place. Nor
    # does a run that names no account, where each runs as its own.
    account, refused = _node_account_or_refusal(user_key, library_keys, visitor, node_type)
    if refused is not None:
        return None, [], [refused]

    # Resolve bare package specifiers (e.g. '@urban-toolkit/autk-db') to an
    # ABSOLUTE file URL under the sandbox's node_modules so the dynamic ESM
    # import() below resolves regardless of the Node subprocess cwd. Node's ESM
    # resolver does NOT consult NODE_PATH and resolves a bare specifier only by
    # walking node_modules up from the importing module - which fails when
    # CURIO_LAUNCH_CWD is outside that folder. Rewriting only the top-level
    # specifier is enough: the package's own internal imports still resolve
    # relative to its installed location.
    root_node_modules = pathlib.Path(node_modules) if node_modules is not None else node_modules_dir()

    def _resolved_source(quoted_source):
        # quoted_source keeps its surrounding quotes, e.g. "'@urban-toolkit/autk-db'".
        spec = quoted_source[1:-1]
        url = resolve_pkg_entry_url(spec, root_node_modules)
        return f"'{url}'" if url else quoted_source

    # Rewrite static `import` statements to dynamic `await import()` calls
    # so user code runs inside a CJS IIFE (--input-type=commonjs), where it
    # can also call require().
    named_re = re.compile(
        r'^import\s+(.*?)\s+from\s+([\'"][^\'"]+[\'"])\s*;?\s*$', re.MULTILINE)
    bare_re  = re.compile(
        r'^import\s+([\'"][^\'"]+[\'"])\s*;?\s*$', re.MULTILINE)

    dynamic_import_lines: list[str] = []

    def _rewrite_named(m):
        specs, source = m.group(1).strip(), _resolved_source(m.group(2))
        if specs.startswith('* as '):
            return f'  const {specs[5:].strip()} = await import({source});'
        if specs.startswith('{'):
            return f'  const {specs} = await import({source});'
        parts = specs.split(',', 1)
        default_name = parts[0].strip()
        if len(parts) == 2:
            named = parts[1].strip()
            inner = named[1:-1] if named.startswith('{') and named.endswith('}') else named
            return f'  const {{ default: {default_name}, {inner} }} = await import({source});'
        return f'  const {{ default: {default_name} }} = await import({source});'

    def _collect_named(m):
        dynamic_import_lines.append(_rewrite_named(m))
        return ''

    def _collect_bare(m):
        dynamic_import_lines.append(f'  await import({_resolved_source(m.group(1))});')
        return ''

    clean_code = bare_re.sub(_collect_bare, code)
    clean_code = named_re.sub(_collect_named, clean_code).strip()
    dynamic_imports_block = '\n'.join(dynamic_import_lines)
    indented = '\n'.join('    ' + line for line in clean_code.splitlines())

    # The inputs as an inline JS literal, and one parameter per input_k: each
    # one given, and each the code reads (util/input_names.py).
    from utk_curio.sandbox.util import js_inputs, own_files
    from utk_curio.sandbox.util.input_names import INPUT_NAME_RE, input_name, input_names_read_js

    inputs = {name: value for name, value in dict(inputs or {}).items() if INPUT_NAME_RE.match(name)}
    params = sorted(
        set(inputs) | {input_name(k) for k in input_names_read_js(code)},
        key=lambda name: int(INPUT_NAME_RE.match(name).group(1)),
    )
    if inputs_json is None:
        inputs_json = js_inputs.inputs_json(inputs)

    # Build script from static template - no temp file written to disk. Every
    # placeholder is filled in one pass over the template alone, so the text
    # an input's value or the node's code holds reaches Node as written.
    template_path = pathlib.Path(__file__).parent.parent / 'util' / 'js_wrapper.mjs'
    template = template_path.read_text(encoding='utf-8')
    filled = {
        '__INPUT_PARAMS__': ', '.join(params),
        '__INPUT_ARGS__': ', '.join(f'__inputs.{name}' for name in params),
        '__DYNAMIC_IMPORTS__': dynamic_imports_block,
        '__INPUTS_JSON__': inputs_json,
        '__OWN_FILES__': json.dumps(own_files.for_node(inputs_json, user_key, library_keys)),
        '__OVERPASS_USER_AGENT__': json.dumps(OVERPASS_USER_AGENT),
        '__USER_CODE__': indented,
    }
    placeholders = re.compile('|'.join(re.escape(placeholder) for placeholder in filled))
    script = placeholders.sub(lambda found: filled[found.group(0)], template)

    # NODE_PATH is a belt-and-braces aid for any CJS require() autk-db's
    # worker threads perform (see node_runtime.node_env). cwd stays
    # launch_dir so other JS nodes' relative file reads keep working.
    node_env_vars = node_env(node_modules=root_node_modules)

    def _run_node():
        """Run the script in one Node subprocess, up to the JS ceiling.

        Returns ``(exit_code, stdout_lines, stderr_lines)``. Factored out of
        the body only so a crash inside Node itself can be retried: every
        input it reads (``script``, ``cwd``, ``node_env_vars``) is fully built by
        this point, so a second call re-runs the same execution rather than a
        different one.
        """
        slot = _js_slot()
        waited_at = time.perf_counter()
        slot.acquire()
        try:
            queued = time.perf_counter() - waited_at
            if queued > 1.0:
                print(f"[execJs] waited {queued:.1f}s for a slot  node={node_type}",
                      file=_sys.__stderr__, flush=True)
            # The run has its place: its reply goes quiet until it ends (#889).
            run_place.took_place()
            # A folder of each Node process's own, so a retry gets its own.
            with _node_home(account) as home:
                return _run_node_holding_slot(home)
        finally:
            slot.release()

    def _run_node_holding_slot(home):
        print(f"[execJs] starting Node.js  node={node_type}", file=_sys.__stderr__, flush=True)
        t_start = time.perf_counter()

        # A session of its own (POSIX), so a kill of its group reaches every
        # process Node starts, not Node alone, and on Linux none can leave it
        # (_node_command); and the run's mark, which finds, off Linux, those
        # that leave the group. psutil reads a process's start to the second
        # at worst (Linux counts from the boot second), hence the 2 s.
        mark = secrets.token_hex(16)
        since = time.time() - 2
        env = {**node_env_vars, _RUN_MARK: mark}
        if home is not None:
            # HOME and TMPDIR the run's folder, USER and LOGNAME the system
            # account's name, as an isolated child of the account has them.
            env.update(accounts.run_environment(account["uid"], home))
        proc = subprocess.Popen(
            _node_command(env, user=account),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', errors='replace', cwd=cwd,
            env=env, start_new_session=_IS_POSIX,
        )

        stdout_lines: list[str] = []
        stderr_lines: list[str] = []

        def _keeper(lines, label):
            def keep(line):
                lines.append(line)
                if not line.startswith('__CURIO_JSON_RESULT__'):
                    print(f"[execJs] {label}: {line}", file=_sys.__stderr__, flush=True)
            return keep

        def _write_stdin(proc, data):
            try:
                proc.stdin.write(data)
            except OSError:  # Node is gone: it crashed, or was killed
                pass
            finally:
                with contextlib.suppress(OSError):
                    proc.stdin.close()

        stop = threading.Event()
        threads = (
            threading.Thread(target=_write_stdin, args=(proc, script), daemon=True),
            threading.Thread(target=_read_node_pipe, daemon=True,
                             args=(proc.stdout, _keeper(stdout_lines, 'stdout'), stop),
                             kwargs={'most': MAX_RESULT_LINE}),
            threading.Thread(target=_read_node_pipe, daemon=True,
                             args=(proc.stderr, _keeper(stderr_lines, 'stderr'), stop)),
        )
        for thread in threads:
            thread.start()

        try:
            _wait_for_node(proc, JS_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            print(f"[execJs] Node.js ran past {JS_TIMEOUT_SECONDS} s; killing it with every "
                  f"process it started  node={node_type}", file=_sys.__stderr__, flush=True)
            _end_node_run(proc, threads, stop, node_type, mark, since)
            raise
        except run_place.RunStopped:
            print(f"[execJs] the run was stopped; killing Node.js with every process it "
                  f"started  node={node_type}", file=_sys.__stderr__, flush=True)
            _end_node_run(proc, threads, stop, node_type, mark, since)
            raise
        _end_node_run(proc, threads, stop, node_type, mark, since)

        print(f"[execJs] Node.js finished  total={time.perf_counter()-t_start:.3f}s  "
              f"exit={proc.returncode}  node={node_type}",
              file=_sys.__stderr__, flush=True)
        return proc.returncode, stdout_lines, stderr_lines

    exit_code, stdout_lines, stderr_lines = _run_node()

    # One retry, and only for a crash inside Node's own HTTP parser. See
    # is_node_internal_stream_crash for why re-running is the only response
    # available to us. The cost is bounded: a run that does not hit it pays
    # one substring scan of stderr.
    if is_node_internal_stream_crash(exit_code, stdout_lines, stderr_lines):
        print(f"[execJs] Node died inside its own HTTP parser before user code "
              f"could either fail or produce a result; retrying once  "
              f"node={node_type}", file=_sys.__stderr__, flush=True)
        exit_code, stdout_lines, stderr_lines = _run_node()
        print(f"[execJs] retry {'hit it too' if is_node_internal_stream_crash(exit_code, stdout_lines, stderr_lines) else 'cleared it'}"
              f"  total_with_retry={time.perf_counter()-t0:.3f}s  node={node_type}",
              file=_sys.__stderr__, flush=True)

    # Extract result from stdout - a single line prefixed with __CURIO_JSON_RESULT__.
    RESULT_PREFIX = '__CURIO_JSON_RESULT__'
    result_json = None
    cut = False
    user_log_lines = []
    for line in stdout_lines:
        if line.startswith(RESULT_PREFIX):
            result_json, cut = line[len(RESULT_PREFIX):], isinstance(line, _CutLine)
        else:
            user_log_lines.append(line)
    if cut:
        # A result line longer than MAX_RESULT_LINE, read no further than its
        # start: the run fails as a Python node's output of that size fails.
        from utk_curio.sandbox.util.parsers import output_past_the_limit

        raise output_past_the_limit(MAX_RESULT_LINE)

    return result_json, user_log_lines, stderr_lines


def _js_inputs_read_in_a_child(file_path, data_type, session_id=None, saved_paths=None) -> bool:
    """Whether a JavaScript node's input, read as :func:`execute_js_code`
    reads it here, reads what this sandbox reads only in a process of its
    own: a raster, a bundle, a geo table or the JSON of a node's list or
    dict, told from the request and the store's rows alone, with no value
    read (``parsers.artifact_read_in_a_child``):
    an element of its list that holds a Python node's raster
    (``stored_inputs.python_rasters``) or names an output that holds one,
    those gathered on one circle among them, or
    the one output it names. A stored wrapper that one output turns out to
    be is told as it is read (:func:`_wrapper_names_a_read_in_a_child`).
    Bundled text that is not a literal raises ``NotALiteral``, and gathered
    inputs a run cannot read ``KeyError``, as the read does."""
    from utk_curio.sandbox.util.parsers import artifact_read_in_a_child
    from utk_curio.sandbox.util.stored_inputs import is_ref, leaves, python_rasters, ref_name

    def holds(name):
        return artifact_read_in_a_child(name, session_id=session_id, saved_paths=saved_paths)

    if data_type == 'outputs' and (isinstance(file_path, list) or file_path):
        elements = file_path if isinstance(file_path, list) else read_bundle(file_path)
        try:
            elements = leaves(request_list(elements))
        except TypeError:
            return False  # read here, it fails as it always did
        return any(holds(ref_name(elem)) if is_ref(elem) else bool(python_rasters(elem)) for elem in elements)
    return bool(file_path) and holds(file_path)


def _wrapper_names_a_read_in_a_child(value, session_id=None, saved_paths=None) -> bool:
    """Whether *value*, a node's one input as its stored output holds it,
    is a wrapper whose outputs, read as :func:`_expand_outputs_wrapper`
    reads them, read what this sandbox reads only in a process of its own
    (``parsers.artifact_read_in_a_child``), told before any is read. A
    wrapper an element of which holds a Python node's raster by its name
    fails first, as it always does (``stored_inputs.refuse_rasters_by_name``)."""
    from utk_curio.sandbox.util.parsers import artifact_read_in_a_child
    from utk_curio.sandbox.util.stored_inputs import is_ref, names_outputs, ref_name, refuse_rasters_by_name

    if not names_outputs(value):
        return False
    refuse_rasters_by_name(value["data"])
    return any(
        artifact_read_in_a_child(ref_name(item), session_id=session_id, saved_paths=saved_paths)
        for item in value["data"] if is_ref(item)
    )


def _js_inputs_in_a_child(file_path, data_type, input_slots, session_id, saved_paths, isolation, *,
                          user_key=None, library_keys=None):
    """``(inputs, text)``: a JavaScript node's inputs prepared in a process
    of its own (``reads.read``, ``js.inputs``) under *isolation*, made for
    the account *user_key* and those whose files it reads, *library_keys*,
    read as an isolated Python node's are, and the JSON the run hands Node:
    *text*, which is not parsed here, and *inputs*, ``{"input_k": True}``
    for each input that holds a value and None for one that holds none, as
    the read answers. Text that holds anything but JSON's parts
    (``js_inputs.inert_json``) is refused. Its read slot is given back
    before Node takes a JavaScript slot. Raises ``KeyError`` for an input
    that is not there for the run, and :class:`InputNotLoaded` for one
    that could not be read."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.input_names import INPUT_NAME_RE
    from utk_curio.sandbox.util.js_inputs import inert_json

    try:
        result = reads.read(
            "js.inputs",
            [reads.node_input(file_path, data_type, session_id=session_id, saved_paths=saved_paths)],
            {"slots": list(input_slots) if input_slots else None, "dataType": data_type or ""},
            isolation=isolation, user_key=user_key, library_keys=library_keys,
        )
    except (reads.ReadRefused, reads.ReadFailed) as failed:
        raise InputNotLoaded(failed) from None
    try:
        with result.open(reads.INPUTS_FILE) as handle:
            text = handle.read().decode("utf-8")
    except (OSError, ValueError, reads.ReadFailed) as unread:
        raise InputNotLoaded(f"its inputs as prepared could not be read: {unread}") from None
    finally:
        result.close()
    held = result.json.get("held") if isinstance(result.json, dict) else None
    if (not isinstance(held, dict) or not all(isinstance(name, str) and INPUT_NAME_RE.match(name) for name in held)
            or not inert_json(text)):
        raise InputNotLoaded("its inputs as prepared are not the node's inputs")
    return {name: True if value else None for name, value in held.items()}, text


#: How the result line Curio's wrapper writes starts (``util/js_wrapper.mjs``),
#: by whether its run succeeded, and the key of what follows its logs: the
#: run's value, or its error.
_RESULT_STARTS = {
    True: ('{"success":true,"logs":', ',"value":'),
    False: ('{"success":false,"logs":', ',"error":'),
}

#: A result line's logs as Curio's wrapper writes them: a list of strings.
_LOGS = re.compile(rf'\[(?:{JSON_STRING}(?:,{JSON_STRING})*+)?\]')
#: A result line's error as Curio's wrapper writes it: a string.
_ERROR = re.compile(JSON_STRING)
#: A result line's value that is no list or dict: one string, number or word.
_SCALAR = re.compile(rf'(?:{JSON_STRING}|{JSON_NUMBER}|{JSON_WORDS})')
#: JSON's white space, as ``str.strip`` takes it.
_JSON_SPACES = ' \t\n\r'

#: The most of a result line of another layout than its wrapper's, in
#: characters, that the sandbox server parses itself, as it parses a stored
#: wrapper's JSON (``staging.WRAPPER_PARSED_HERE``): a longer one is parsed
#: only in a read of its own (:func:`_js_result_read`).
RESULT_PARSED_HERE = 1 << 20


def _js_result(text, read_isolation=None):
    """``(run_result, kept)`` of the result line *text* of a JavaScript run,
    what follows its prefix: ``run_result`` its ``success``, ``logs`` and
    ``error`` or ``value``, and ``kept`` a value that is a list or dict as
    ``(kind, its JSON)``, which stays text, unparsed here; else None. A
    line as Curio's wrapper writes it has only its logs, its error
    and a value that is no list or dict parsed here (:func:`_wrapper_result`).
    A line of another layout, which a run's code can print itself, is parsed
    here up to :data:`RESULT_PARSED_HERE`, and a longer one only in a read
    of its own (:func:`_js_result_read`), under *read_isolation*; either
    way its logs and its error are text (``kinds.result_told``). Raises
    ``ValueError`` for a line that is no JSON object, JSON nested too deep
    to read among them, and ``reads.ReadRefused`` for one that read refused
    or could not make."""
    import json

    from utk_curio.sandbox.reads.kinds import result_told

    found = _wrapper_result(text)
    if found is not None:
        return found
    if len(text) > RESULT_PARSED_HERE:
        return _js_result_read(text, read_isolation)
    try:
        run_result = json.loads(text)
    except RecursionError:
        # Nested deeper than the parser reads: no JSON object either, as the
        # read of a longer line answers (kinds.js_result).
        raise ValueError("a result line nested too deep to read") from None
    if not isinstance(run_result, dict):
        raise ValueError("a result line that is no JSON object")
    told = result_told(run_result)
    if 'value' in run_result:
        told['value'] = run_result['value']
    return told, None


def _wrapper_result(text):
    """:func:`_js_result` of a line as Curio's wrapper writes it, its logs
    first (:data:`_RESULT_STARTS`); None for a line of any other layout.
    Its logs are a list of strings, in whose JSON a ``]`` followed by the
    key outside a string is their end: the first one. Each part is what the
    wrapper writes before any of it is parsed: the logs a list of strings
    (:data:`_LOGS`), an error a string (:data:`_ERROR`), and the value a
    list or dict whose brackets outside its strings close in turn, the first
    at its end, kept as its text, or one string, number or word
    (:func:`_value_part`), white space around the error and the value left
    out (``test_confined_reads.py``'s
    ``test_a_result_line_is_read_as_its_wrappers_only_when_its_value_closes_at_its_end``
    and ``test_a_result_line_whose_error_is_no_string_is_not_read_as_its_wrappers``)."""
    import json

    for success, (start, key) in _RESULT_STARTS.items():
        if text.startswith(start) and text.endswith('}'):
            break
    else:
        return None
    end = text.find(']' + key, len(start))
    if end < 0:
        return None
    logs, rest = text[len(start):end + 1], text[end + 1 + len(key):-1].strip(_JSON_SPACES)
    if _LOGS.fullmatch(logs) is None:
        return None
    try:
        if not success:
            if _ERROR.fullmatch(rest) is None:
                return None
            return {'success': False, 'logs': json.loads(logs), 'error': json.loads(rest)}, None
        kept, value = _value_part(rest)
        run_result = {'success': True, 'logs': json.loads(logs)}
        if kept is None:
            run_result['value'] = value
        return run_result, kept
    except ValueError:
        return None


def _value_part(text):
    """``(kept, value)`` of a result line's value, *text* its JSON, white
    space around it left out: a list or dict kept as ``(kind, its text)``,
    unparsed, its value None, when its bytes show its brackets close in turn,
    the first at its end (``json_bytes.one_list_or_dict``); else one string,
    number or word (:data:`_SCALAR`) parsed as its value, with nothing kept.
    Raises ``ValueError`` for any other text."""
    import json

    from utk_curio.common.json_bytes import one_list_or_dict

    if text[:1] in ('[', '{'):
        if not one_list_or_dict(text.encode('utf-8')):
            raise ValueError("a list or dict whose brackets do not close in turn at its end")
        return ('list' if text[0] == '[' else 'dict', text), None
    if _SCALAR.fullmatch(text) is None:
        raise ValueError("a value that is no list, dict, string, number or word")
    return None, json.loads(text)


def _js_result_read(text, read_isolation):
    """:func:`_js_result` of the result line *text* of another layout than
    the wrapper's, past :data:`RESULT_PARSED_HERE`, parsed by the read
    ``js.result``, in a process of its own under *read_isolation*'s
    ``runner.IsolationConfig`` while this sandbox parses a node's JSON only
    there (``geo_open.in_a_child_only``), else here, the same function
    either way. Its answer holds the run's ``success``, ``logs`` and
    ``error`` as text, which this process parses; its value comes as the
    JSON the read wrote of it, read here as a line's value is
    (:func:`_value_part`), up to :data:`MAX_RESULT_LINE`. Raises
    ``ValueError`` for a line that is no JSON object, and
    ``reads.ReadRefused`` when the read is refused or cannot be made, or
    the value holds more than Curio keeps."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import RESULT_VALUE_FILE
    from utk_curio.sandbox.reads.geo_open import in_a_child_only
    from utk_curio.sandbox.util.parsers import output_past_the_limit

    isolation = read_isolation() if read_isolation is not None and in_a_child_only("json") else None
    try:
        result = reads.read("js.result", [reads.bytes_file(text.encode("utf-8"))], isolation=isolation)
        try:
            told, held = result.json, None
            if RESULT_VALUE_FILE in result.files:
                with result.open(RESULT_VALUE_FILE) as handle:
                    held = handle.read(MAX_RESULT_LINE + 1)
        finally:
            result.close()
    except reads.ReadFailed as failed:
        raise reads.ReadRefused(500, "read-failed", str(failed)) from None
    except OSError:
        raise reads.ReadRefused(
            500, "read-failed", "The value this node's result line holds could not be read.",
        ) from None
    run_result = _told_result(told)
    if held is None:
        return run_result, None
    if len(held) > MAX_RESULT_LINE:
        raise output_past_the_limit(MAX_RESULT_LINE)
    kept, value = _value_part(held.decode("utf-8").strip(_JSON_SPACES))
    if kept is None:
        run_result['value'] = value
    return run_result, kept


def _told_result(told):
    """The ``run_result`` the read ``js.result`` answered, *told*, once it
    holds what that read answers (``kinds.result_told``): ``success``, a
    bool, and the ``logs``, a list of strings, and the ``error``, a string,
    when the line held them. Raises ``ValueError`` for None, which that read
    answers for a line that is no JSON object, and for anything else."""
    if not (isinstance(told, dict) and isinstance(told.get('success'), bool)
            and isinstance(told.get('logs', []), list) and all(isinstance(line, str) for line in told.get('logs', []))
            and isinstance(told.get('error', ''), str) and set(told) <= {'success', 'logs', 'error'}):
        raise ValueError("a result line that is no JSON object, or a read's answer of another kind")
    return dict(told)


def _keep_js_value(kind, text, node_type, session_id):
    """Keep the list or dict a JavaScript node returned, *kind*, *text* its
    JSON (:func:`_js_result`), unparsed, compressed as the store keeps a Python
    node's, through the one place that keeps an artifact in the store
    (``parsers.ArtifactKeep``): its id. One whose JSON holds more than
    :data:`MAX_RESULT_LINE` bytes is refused as a Python node's output of
    that size is (``parsers.output_past_the_limit``), and one the store could
    not keep now raises ``codec.TableNotWritten``, its file and row gone."""
    import io

    from utk_curio.sandbox.util import parsers

    held = text.encode('utf-8')
    if len(held) > MAX_RESULT_LINE:
        raise parsers.output_past_the_limit(MAX_RESULT_LINE)
    art_id = parsers._make_id()
    with parsers.ArtifactKeep(session_id) as keep:
        keep.row(art_id, kind, node_id=node_type, value_str=keep.json_file(art_id, io.BytesIO(held)))
    return art_id


#: How the JSON of a list whose first element is an object starts: its
#: bracket, any white space, then a brace.
_LIST_OF_OBJECTS = re.compile(r'\[[ \t\n\r]*\{')


def _may_be_a_table(kind, text):
    """Whether the list or dict a JavaScript node returned, *text* its JSON
    (:func:`_js_result`), may be a table
    (``parsers.js_value_to_saveable_frame``), told without parsing it: a
    list whose first element is an object, white space after its bracket
    or none (``test_confined_reads.py``'s
    ``test_a_javascript_list_of_objects_written_with_white_space_after_its_bracket_is_saved_as_a_dataset``),
    or a dict that names a FeatureCollection."""
    return _LIST_OF_OBJECTS.match(text) is not None if kind == 'list' else '"FeatureCollection"' in text


def _js_dataset(art_id, node_type, session_id, read_isolation):
    """The table the JavaScript node's stored list or dict output *art_id*
    is (``parsers.js_value_to_saveable_frame``), kept as a frame output of
    its own, as a Python node's run's frame is kept
    (``staging.persist_output``): its id, or None for a value that is no
    table. A read makes the table (``js.dataset``), in a process of its own
    under *read_isolation*'s ``runner.IsolationConfig`` while this sandbox
    parses a node's JSON only there (``geo_open.in_a_child_only``), else
    here, the same function either way."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import protocol
    from utk_curio.sandbox.reads.geo_open import in_a_child_only
    from utk_curio.sandbox.util import staging

    isolation = read_isolation() if read_isolation is not None and in_a_child_only("json") else None
    result = reads.read("js.dataset", [reads.artifact(art_id, session_id=session_id)], isolation=isolation)
    try:
        if result.json is None:
            return None
        made = protocol.validate_payload(result.json)
        if made["kind"] not in ("dataframe", "geodataframe"):
            raise protocol.ProtocolError(f"a JavaScript node's table was read as a {made['kind']}")
        protocol._resolve_files(made, result.folder)
        return staging.persist_output(made, node_id=node_type, session_id=session_id,
                                      exec_uid=isolation.exec_uid if isolation is not None else None)
    finally:
        result.close()


def execute_js_code(code, file_path, node_type, data_type, launch_dir=None, session_id=None, save_dataset=True,
                    input_slots=None, saved_paths=None, read_isolation=None, user_key=None, library_keys=None,
                    visitor=False, output_session=None):
    """
    Execute user JavaScript code in an isolated Node.js subprocess.

    user_key, library_keys: the account the run is for and those whose files
    it reads for it, as ``/exec`` takes them: the process that prepares its
    inputs runs as that account's system account (``reads.read``), and so
    does Node (:func:`run_js_script`). visitor: a hosted guest's run of the
    shared guest account (``accounts.hosted_guests_run``), whose inputs are
    read for the hosted guests' account (``accounts.VISITORS_KEY``) and whose
    Node runs as it, in the launch folder as every account's does. A run that
    would start no Node (:func:`_node_account_or_refusal`), such as one that
    names no account where each runs as its own, is refused before any of
    its input is read, in the words :func:`run_js_script` gives.

    file_path: the node's input, as :func:`execute_code` takes it.

    input_slots: the wired circles, in circle order: the value on circle k is
    the code's ``input_k``, as in :func:`execute_code`.

    saved_paths: the inputs that are saved outputs of the run's dataflow, read
    in place as :func:`execute_code` reads them.

    output_session: the session what the run makes is stored under, as
    :func:`execute_code` takes it.

    read_isolation: what gives the ``runner.IsolationConfig`` this sandbox
    reads rasters with in processes of their own, or None. When it gives one
    and the node's input holds a raster, a bundle, a geo table or a node's
    JSON (:func:`_js_inputs_read_in_a_child`,
    :func:`_wrapper_names_a_read_in_a_child`), the whole input is prepared
    in one such process (:func:`_js_inputs_in_a_child`), before Node starts,
    and none of it is read here. Any other input is read here, once, as with
    isolation off, and asks *read_isolation* nothing, so its run starts no
    isolated runner. A hosted instance whose isolated runner cannot start
    refuses a run whose input holds a raster, a bundle, a geo table or a
    node's JSON, as ``/exec`` refuses a Python node's run.

    Input is loaded from Python DuckDB, serialized to JSON, and embedded directly
    in the script piped to `node --input-type=commonjs` via stdin - no temp files.
    The result arrives as a specially-prefixed stdout line (:func:`_js_result`)
    and is stored in Python DuckDB: a list or dict as its JSON, unparsed
    here (:func:`_keep_js_value`), the table it is, when the node saves it,
    made by a read (:func:`_js_dataset`), and any other value as execute_code()
    stores it. Each raster read for the run is closed once Node has ended,
    whatever the run ends with.

    Returns {'stdout': [str, ...], 'stderr': str, 'output': {'path': str, 'dataType': str}}
    """
    import os
    import subprocess
    import sys as _sys
    import time
    import traceback

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import accounts
    from utk_curio.sandbox.reads.geo_open import ReadInAChild, in_a_child_only
    from utk_curio.sandbox.util.codec import TableNotWritten
    from utk_curio.sandbox.util.parsers import (
        load_artifact, save_to_duckdb, detect_kind,
    )
    from utk_curio.sandbox.util.rasters import close_datasets

    t0 = time.perf_counter()
    cwd = launch_dir or os.getcwd()

    # A run that starts no Node has none of its input read either, here or
    # in a process of its own: refused before anything is read, as /exec
    # refuses a Python node's run before anything starts.
    refused = _node_account_or_refusal(user_key, library_keys, visitor, node_type)[1]
    if refused is not None:
        return {'stdout': [], 'stderr': refused, 'output': {'path': '', 'dataType': 'str'}}

    # Resolve the frontend's backend-URL placeholder now, while the real host and
    # port are in this process's environment. Done before the import rewriting
    # below so the substituted code is what gets parsed and run.
    code = code.replace(_SANDBOX_BACKEND_URL_TOKEN, backend_base_url())

    input_data = None
    try:
        from utk_curio.sandbox.util import input_names

        def in_children():
            # Whether this sandbox reads rasters only in processes of their
            # own, which starts nothing (geo_open.in_a_child_only).
            return read_isolation is not None and in_a_child_only("raster")

        def load():
            # Load input from Python DuckDB (same pattern as execute_code).
            nonlocal input_data
            if data_type == 'outputs' and (isinstance(file_path, list) or file_path):
                # As execute_code reads it, an empty list included. Each
                # element joins the list as it is read.
                input_data = []
                _read_request_list(file_path, input_data, session_id=session_id, saved_paths=saved_paths)
            elif file_path:
                input_data = load_artifact(file_path, session_id=session_id, saved_paths=saved_paths)
            if in_children() and _wrapper_names_a_read_in_a_child(input_data, session_id, saved_paths):
                raise ReadInAChild("raster")
            input_data = _expand_outputs_wrapper(input_data, session_id=session_id, saved_paths=saved_paths)

        def read_in_a_child():
            # Only an input a process of its own reads asks for the isolated
            # runner, which may start it. A local launch whose runner could
            # not start reads the input here after all, as it runs nodes here.
            isolation = read_isolation()
            if isolation is None:
                load()
                return None
            return _js_inputs_in_a_child(
                file_path, data_type, input_slots, session_id, saved_paths, isolation,
                user_key=accounts.VISITORS_KEY if accounts.hosted_guests_run(visitor, user_key) else user_key,
                library_keys=library_keys,
            )

        # A read's KeyError, or a read refused in words, fails the run as
        # execute_code's does: Node never starts, and the run says the words
        # a node whose input could not be loaded says, then the read's. A
        # sandbox that cannot run code refuses the read as it is, marked
        # below as /exec marks it. With isolation on, an input that holds a
        # raster, a bundle, a geo table or a node's JSON is read whole,
        # once, in one process of its own; any other input is read here,
        # once, as this sandbox reads it with isolation off.
        prepared = None
        try:
            if file_path and in_children() and _js_inputs_read_in_a_child(
                file_path, data_type, session_id, saved_paths,
            ):
                prepared = read_in_a_child()
            else:
                try:
                    load()
                except ReadInAChild:
                    # A raster, a bundle, a geo table or a node's JSON met
                    # as the input was read here: what was read goes, and
                    # the whole input is read in one process of its own.
                    if read_isolation is None:
                        raise
                    close_datasets(input_data)
                    input_data = None
                    prepared = read_in_a_child()
        except KeyError as refused:
            raise InputNotLoaded(refused) from None
        except reads.ReadRefused as refused:
            if refused.code == 'runner-unavailable':
                raise
            raise InputNotLoaded(refused) from None

        # Each wired circle k is the code's input_k (util/input_names.py), as
        # in a Python node; old names and old chips are told the new ones.
        refused = input_names.legacy_input_problem(code, javascript=True)
        inputs = prepared[0] if prepared else input_names.split_inputs(input_data, input_slots, data_type)
        refused = refused or input_names.missing_input(code, inputs, javascript=True)
        if refused:
            return {'stdout': [], 'stderr': refused, 'output': {'path': '', 'dataType': 'str'}}

        result_json, user_log_lines, stderr_lines = run_js_script(
            code, inputs, cwd=cwd, node_type=node_type, t0=t0, user_key=user_key, library_keys=library_keys,
            visitor=visitor, **({'inputs_json': prepared[1]} if prepared else {}),
        )

        stderr_text = '\n'.join(stderr_lines)

        if result_json is None:
            err = stderr_text.strip() or '\n'.join(user_log_lines).strip() or 'Node.js exited without a result.'
            return {'stdout': [], 'stderr': err, 'output': {'path': '', 'dataType': 'str'}}

        try:
            run_result, kept = _js_result(result_json, read_isolation)
        except ValueError:
            return {'stdout': [], 'stderr': 'Node.js returned malformed result JSON.',
                    'output': {'path': '', 'dataType': 'str'}}
        except reads.ReadRefused as refused:
            # The read that parses a result line of another layout was
            # refused, or could not be made: the run fails in its words, as
            # Node has run, never marked as refused before it ran.
            return {'stdout': [], 'stderr': str(refused), 'output': {'path': '', 'dataType': 'str'}}

        if not run_result.get('success'):
            return {
                'stdout': run_result.get('logs', []),
                'stderr': run_result.get('error', 'Unknown JavaScript error'),
                'output': {'path': '', 'dataType': 'str'},
            }

        made_in = output_session or session_id
        try:
            if kept is not None:
                # A list or dict: kept as the JSON Node wrote, none of it parsed.
                out_kind, text = kept
                result_artifact = _keep_js_value(out_kind, text, node_type, made_in)
            else:
                raw_value = run_result.get('value')
                result_artifact = save_to_duckdb(raw_value, node_id=node_type, session_id=made_in)
                out_kind = detect_kind(raw_value)
        except TableNotWritten as unwritten:
            # The store could not keep the value now (parsers.ArtifactKeep,
            # codec.NOT_KEPT_NOW): the run fails in its words, as a Python
            # node's does, with the lines it logged.
            return {'stdout': run_result.get('logs', []), 'stderr': str(unwritten),
                    'output': {'path': '', 'dataType': 'str'}}

        output = {'path': result_artifact, 'dataType': out_kind}

        # A JS node's value is JSON in the store. When the node saves its
        # output and the value is a table, the table is stored once more as a
        # frame artifact of its own, whose parquet the Data Catalog links as a
        # Python node's is: output['dataset'] names it. A read makes it of the
        # stored value (_js_dataset), in a process of its own while isolation
        # is on.
        if save_dataset and out_kind in ('list', 'dict') and (kept is None or _may_be_a_table(*kept)):
            try:
                dataset = _js_dataset(result_artifact, node_type, made_in, read_isolation)
                if dataset is not None:
                    output['dataset'] = dataset
            except Exception:  # noqa: BLE001 - dataset save is best-effort
                print(f"[execJs] save_dataset failed for node={node_type}",
                      file=_sys.__stderr__, flush=True)

        return {
            'stdout': run_result.get('logs', []),
            'stderr': stderr_text,
            'output': output,
        }

    except (NotALiteral, InputNotLoaded, reads.ReadRefused) as refused:
        # A bundled input whose text is not a literal, an input whose read
        # raised a KeyError, or a read the sandbox refused, as a hosted
        # instance whose isolated runner cannot start refuses its reads, and
        # any sandbox whose zygote exited and cannot start again: Node never
        # starts. A result past the most Curio keeps of a node's output
        # (run_js_script, _keep_js_value) fails the run once Node has ended.
        reply = {'stdout': [], 'stderr': str(refused), 'output': {'path': '', 'dataType': 'str'}}
        if getattr(refused, 'code', None) == 'runner-unavailable':
            # Refused before any of the node's code ran, marked as /exec
            # marks it, so the backend reads it as the sandbox's.
            reply[run_place.REFUSED] = 'runner-unavailable'
        return reply
    except subprocess.TimeoutExpired:
        return {'stdout': [], 'stderr': f'JavaScript execution timed out ({JS_TIMEOUT_SECONDS} s)',
                'output': {'path': '', 'dataType': 'str'}}
    except FileNotFoundError:
        return {'stdout': [], 'stderr': 'Node.js not found. Please install Node.js to use JS Computation nodes.',
                'output': {'path': '', 'dataType': 'str'}}
    except Exception:
        return {'stdout': [], 'stderr': traceback.format_exc(), 'output': {'path': '', 'dataType': 'str'}}
    finally:
        # Node has ended, or never started: each raster read for the run is
        # closed, at any depth of its input.
        close_datasets(input_data)
    # No release here either: see the note in execute_code. The JS path is the
    # one where dropping the connection mid-flight actually bit, since several
    # Autark loads finish at once.

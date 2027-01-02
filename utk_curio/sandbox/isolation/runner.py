"""Top-level entry point for one isolated node execution.

The sequence, and why it is in this order:

1. Create a private scratch directory on the same filesystem as the artifact
   store, so staging can hardlink instead of copy.
2. Stage inputs and dataset files into it. This is the only point where the
   session-scoping check runs, and it runs here, in the parent.
3. Ask the zygote to fork a child. Wait, with a wall-clock deadline.
4. Read the child's manifest and validate it as hostile input.
5. Publish the dataset copy **before** persisting, because persisting moves the
   file out of the scratch directory.
6. Persist into DuckDB, then delete the scratch directory.

Failures at every step become ``stderr`` in the standard response shape, never
an exception and never a 500, matching what ``execute_code`` already promises
and what the frontend renders.
"""

import collections
import contextlib
import math
import os
import threading
from typing import NamedTuple, Optional

from utk_curio.common.exec_pool import js_parallelism, map_tile_builds, read_parallelism, tool_places, usable_cpus
from utk_curio.sandbox import metrics, run_place
from utk_curio.sandbox.isolation import lifecycle, protocol, supervisor
from utk_curio.sandbox.isolation.map_tile_places import MapTilePlaces
from utk_curio.sandbox.isolation.protocol import ProtocolError
from utk_curio.sandbox.isolation.supervisor import IsolatedExecutionError
from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, ReadRefused
from utk_curio.sandbox.util.stored_inputs import NotALiteral, read_bundle, request_list

# Per-session import statements, the isolated counterpart of
# worker._session_imports. That one caches live module objects, which cannot
# cross a process boundary, so this keeps the source lines instead and the
# child replays them. Same LRU bound, same reasoning: there is no
# session-close signal to evict on.
_session_imports = collections.OrderedDict()
_MAX_IMPORT_SESSIONS = 32
_imports_lock = threading.Lock()


def _remember_imports(session_id, statements):
    if not statements:
        return
    key = session_id or ""
    with _imports_lock:
        existing = _session_imports.get(key)
        if existing is None:
            existing = []
            _session_imports[key] = existing
            while len(_session_imports) > _MAX_IMPORT_SESSIONS:
                _session_imports.popitem(last=False)
        for statement in statements:
            if statement not in existing:
                existing.append(statement)
        _session_imports.move_to_end(key)


def _imports_for(session_id):
    key = session_id or ""
    with _imports_lock:
        existing = _session_imports.get(key)
        if existing is None:
            return []
        _session_imports.move_to_end(key)
        return list(existing)


def _failure(stderr):
    """The standard response shape for a node that did not produce output."""
    return {"stdout": [], "stderr": stderr, "output": {"path": "", "dataType": "str"}}


def _persist_output(descriptor, *, node_type, session_id, exec_uid=None, art_id=None):
    """File the child's output away as *art_id*. Returns its artifact id,
    whose file the Data Catalog links when the output is saved, as in
    process. With an account the child ran as (*exec_uid*), each file the
    child wrote becomes the sandbox's own (``staging.persist_output``). A list or
    dict that holds more JSON than the sandbox keeps raises
    ``reads.ReadRefused``, in words that name the limit, and an output the
    store could not keep now raises ``codec.TableNotWritten``
    (``parsers.ArtifactKeep``).

    The write handle is no longer dropped here. It used to be, because the
    backend opened the DuckDB file read-only for the catalog, auto-install and
    output resolution, so the sandbox had to hand the file back between runs.
    The backend reads through ``/artifact-meta`` now, leaving this process the
    only one that opens it.

    ``_exec_lock`` still wraps the persist. It is not about DuckDB: the staging
    step moves files relative to the process's working directory, which
    ``chdir_locked`` and the in-process executor also move. Isolated executions
    deliberately do not hold the lock while the child runs, which is what makes
    them parallel; taking it for the persist alone costs nothing, because the
    slow part is the child.
    """
    from utk_curio.sandbox.app.worker import _exec_lock
    from utk_curio.sandbox.util import staging

    with _exec_lock.hold("isolated_persist"):
        return staging.persist_output(
            descriptor, node_id=node_type, session_id=session_id, exec_uid=exec_uid, art_id=art_id,
        )


def _parse_outputs_refs(file_path):
    """Return the list of refs a bundled input names, or None if it names one.

    A bundle of several inputs reaches a node in two shapes, both documented on
    ``worker._expand_outputs_wrapper``:

    * **live** -- the list of ``{'path': id}`` dicts the request carries,
      taken as it is, with the inputs it gathers on one circle told apart
      (``stored_inputs.request_list``, which raises ``KeyError`` for those a
      run cannot read). A caller that sends it as text, a list literal, has it
      read as the literal it is (``stored_inputs.read_bundle``). Text that is
      not a literal raises ``stored_inputs.NotALiteral``, which fails the node.
    * **reloaded** -- when the upstream bundle was persisted (a project
      save, or the JS-node round trip through DuckDB), the node receives a
      single bare ref to it instead.

    Reading the second shape parses an artifact id as Python:
    ``1787698132616_820e772c`` is a decimal literal followed by a name, so it
    raised ``SyntaxError: invalid decimal literal`` and the node failed before
    running. Returning None says "this is one ref, not a list" and lets the
    caller load it the way the in-process path does.
    """
    if isinstance(file_path, list):
        return request_list(file_path)
    text = (file_path or "").strip()
    if not text.startswith("["):
        return None
    refs = read_bundle(text)
    return request_list(refs) if isinstance(refs, list) else None


def _build_input_spec(file_path, data_type, scratch_dir, session_id, saved_paths=None, names=None):
    """Stage whatever this node's input references, returning its spec. An
    input that is a saved output of the run's dataflow (*saved_paths*) is
    staged from its own file when the store has no row for it. Whatever
    *data_type* names, a stored list or dict is read as the in-process path
    reads it (``staging.stage_input``, ``stored_inputs.read_stored``): one
    Autark layer as its frame, an ``outputs`` wrapper as the list it holds.
    Each raster staged is named in *names* (``staging.stage_input``), when
    the caller passes one."""
    from utk_curio.sandbox.util import staging

    named = {} if names is None else {"names": names}
    if data_type == "outputs":
        refs = _parse_outputs_refs(file_path)
        if refs is not None:
            return staging.stage_outputs_list(
                refs, scratch_dir, session_id=session_id, saved_paths=saved_paths, **named,
            )
        # The reloaded shape. What is stored under this id is the whole
        # ``{'dataType': 'outputs', 'data': [refs]}`` wrapper, so expand it to
        # the per-slot list user code expects -- staging it as a plain artifact
        # would hand the node the wrapper dict and break destructuring, which is
        # the same bug ``_expand_outputs_wrapper`` exists to prevent in-process.
        try:
            wrapper = staging.read_outputs_wrapper(file_path, session_id=session_id)
        except KeyError:
            # No row this session may read: a saved output, staged below from
            # its own file, as ``parsers.load_artifact`` reads one in process.
            wrapper = None
        if wrapper is not None:
            # A Python node's raster an element of the stored wrapper holds
            # fails the input; a request's list reads one from the output its
            # ``artifact`` names (``stored_inputs.refuse_rasters_by_name``).
            from utk_curio.sandbox.util.stored_inputs import refuse_rasters_by_name

            refuse_rasters_by_name(wrapper)
            return staging.stage_outputs_list(
                wrapper, scratch_dir, session_id=session_id, saved_paths=saved_paths, **named,
            )
        # Tagged 'outputs' but holding something else. Stage it as it is rather
        # than failing: the in-process path is equally permissive here.
    if file_path:
        return staging.stage_input(
            file_path, scratch_dir, session_id=session_id, slot="in_0",
            saved_paths=saved_paths, **named,
        )
    return dict(protocol.INPUT_NONE)


class NotReady(RuntimeError):
    """What a process that runs node code for an account gets there could not
    be made ready, so it does not start: why, in a sentence."""


class _Ready(NamedTuple):
    """What a process that runs node code for an account gets
    (:func:`_ready_for`): the *identity* it switches to and the *uid* its files
    have, both None where it runs as the sandbox does, the *work_dir* it runs
    in, the *overlay_dir* of the node libraries it reads, a list of them for
    those of several accounts, and its own *scratch_dir*, which its caller
    removes."""

    identity: Optional[dict]
    uid: Optional[int]
    work_dir: Optional[str]
    overlay_dir: object
    scratch_dir: str


def _ready_for(config, user_key, library_keys, launch_dir, *, visitor=False, files_of=(), what="This node") -> _Ready:
    """What *what*, a node run or a call of a package's tool, gets for the
    account *user_key*, a hosted guest's when *visitor* marks it so: the
    account's own work folder, *launch_dir* with no account, and node
    libraries, then those of *library_keys*. Where each account runs as a
    system account of its own, it runs as this one's, with the groups of
    *library_keys* and of *files_of*, whose files it opens too. Raises
    :class:`NotReady`, with nothing left behind."""
    from utk_curio.sandbox.isolation import accounts
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    try:
        identity = run_identity(config, user_key, [*(library_keys or ()), *files_of], visitor=visitor)
    except accounts.NotAnAccount:
        raise NotReady(NO_ACCOUNT_WORDS) from None
    visitors = accounts.hosted_guests_run(visitor, user_key)
    run_uid = identity["uid"] if identity is not None else config.exec_uid

    work_dir = launch_dir
    overlay_dir = None
    account_dir = supervisor.user_work_dir(str(_shared_data_dir()), user_key) if user_key else None
    if account_dir and identity is not None:
        try:
            work_dir = (
                supervisor.prepare_visitors_work_dir(str(_shared_data_dir()), identity["uid"]) if visitors
                else supervisor.prepare_account_work_dir(account_dir, identity["uid"])
            )
        except OSError as exc:
            if exc.errno in CANNOT_OPEN_NOW:
                raise NotReady(f"{what} did not run: its account's folder cannot be prepared now ({exc}).") from exc
            raise NotReady(f"{what} did not run: its account's folder is not ready for it ({exc}).") from exc
    elif account_dir:
        work_dir = supervisor.prepare_user_work_dir(account_dir, exec_uid=config.exec_uid)
    if user_key:
        # #332: the libraries this user installed. Prepared rather than merely
        # located, so a user who has installed nothing still gets an empty
        # directory instead of the child skipping a path that does not exist.
        overlay_dir = supervisor.prepare_user_overlay_dir(
            supervisor.user_overlay_dir(str(_shared_data_dir()), user_key),
            exec_uid=config.exec_uid,
        )
        # An editor's run of the owner's dataflow: her libraries too, after
        # the editor's own. Located, not prepared: an owner who installed
        # nothing adds no folder, and none of hers is written here.
        others = [
            supervisor.user_overlay_dir(str(_shared_data_dir()), key)
            for key in supervisor.library_keys(library_keys, user_key)
        ]
        if others:
            overlay_dir = [overlay_dir, *others]

    try:
        scratch_dir = supervisor.make_scratch_dir(
            str(_shared_data_dir()), exec_uid=run_uid,
            exec_gid=identity["gid"] if identity is not None else None,
        )
    except OSError as exc:
        raise NotReady(f"Could not create a scratch directory for {what[0].lower()}{what[1:]}: {exc}") from exc
    return _Ready(identity, run_uid, work_dir, overlay_dir, scratch_dir)


def execute_isolated(
    code,
    file_path,
    node_type,
    data_type,
    launch_dir=None,
    *,
    session_id=None,
    save_dataset=True,
    dataset_paths=None,
    user_key=None,
    config,
    secrets=None,
    collections=None,
    media_dir=None,
    models=None,
    dataset_formats=None,
    package_modules=None,
    input_slots=None,
    saved_paths=None,
    imports_session=None,
    library_keys=None,
    model_weights=None,
    visitor=False,
    tiles=None,
    output_session=None,
    document_rules=None,
    server_runs=None,
):
    """Run one node in an isolated child. Returns the standard response dict.

    *config* is an :class:`IsolationConfig`, carrying the socket path, limits
    and execution uid resolved once at startup.

    *imports_session* is the session the code's top-level imports are
    remembered under for the nodes after it (#158), *session_id* when not
    given, as in process, and *output_session* the one its output is stored
    under, *session_id* when not given.

    *launch_dir* is the fallback working directory, matching the in-process
    path's ``cwd``. Positional and third-from-last so this signature lines up
    with ``worker.execute_code``, which the caller picks between. So is
    *save_dataset*, which changes nothing here: a saved output is its
    artifact's own file, which the Data Catalog links.

    *user_key* also selects that user's node-library overlay (#332), which the
    child puts on ``sys.path``: a library one user installed is importable by
    their nodes and by nobody else's. *library_keys*
    (``supervisor.library_keys``) name the other accounts whose overlays the
    run reads too, read-only, after the user's own: the dataflow owner's, for
    a run of an editor she invited, which the backend alone decides. A file an
    input names in any other account is opened in one of these, where it holds
    it (``util/own_files.py``).

    *package_modules* (``{"root", "names"}``, or a list of them, #468) are
    the modules the node's package ships beside its templates, and those of
    the packages it depends on. The package store is out of the
    child's reach, so they are staged into the scratch directory, as models
    are, and the child makes that folder importable for the run.

    *document_rules* are the rules of the document the node's code gives to a
    function of its package (``util/documents.py``), staged as a file of the
    scratch directory: the child alone works through them.

    *input_slots* are the wired circles, in circle order: the value on circle k
    is the code's ``input_k``, as in process.

    *saved_paths* are the inputs that are saved outputs of the run's dataflow,
    each staged from the file its owner's store holds when the store has no
    row for it (``staging.stage_saved_output``).

    *model_weights* (``{model id: folder}``) are weights an operator fetched
    under ``--model-weights-dir``. They go to the child as they are, absolute,
    and it reads them in place: staged, a checkpoint of gigabytes would be
    copied into every run, since a link cannot cross the mount they sit on.

    *tiles* are the map tiles of the code's ``curio_load_tiles`` calls
    (``collections.tile_refs``), linked into the scratch directory from those
    this Curio keeps. A tile that is no longer there fails the node in words
    (``staging.NotStaged``) before any child starts. So are the files of
    *server_runs*, what servers have of the setups its ``curio_load_runs`` calls
    name (``staging.stage_server_runs``).

    *user_key* switches the child into that user's own work directory instead:
    persistent and writable, where relative reads and writes in node code land.
    Isolated mode only -- in-process execution shares
    the sandbox's privileges anyway, so confining its cwd would buy nothing and
    would change behaviour for every existing dataflow.

    Where each account runs as a system account of its own
    (:func:`accounts_apply`), the child switches to *user_key*'s
    (:func:`run_identity`), and works in the ``work`` folder of its
    account's folder; a run that names no account does not run
    (:data:`NO_ACCOUNT_WORDS`). A run of the shared guest account that
    *visitor* says is a hosted guest's switches to the hosted guests' own
    instead (:func:`visitors_identity`), and works in their folder
    (``supervisor.prepare_visitors_work_dir``).
    """
    from utk_curio.sandbox.util import output_files, own_files, staging
    from utk_curio.sandbox.util.codec import TableNotWritten
    from utk_curio.sandbox.util.parsers import _make_id

    try:
        ready = _ready_for(config, user_key, library_keys, launch_dir, visitor=visitor)
    except NotReady as why:
        return _failure(str(why))
    identity, run_uid, work_dir, overlay_dir, scratch_dir = ready

    try:
        try:
            input_spec = _build_input_spec(
                file_path, data_type, scratch_dir, session_id, saved_paths
            )
        except KeyError as exc:
            # Matches load_from_duckdb: a missing or foreign artifact.
            return _failure(f"This node's input could not be loaded: {exc}")
        except ReadRefused as refused:
            # A stored list or dict that holds more JSON than the sandbox
            # reads, or that cannot be decompressed (parsers._held_json).
            return _failure(f"This node's input could not be loaded: {refused}")
        except NotALiteral as refused:
            # A bundled input whose text is not a literal: nothing of it read.
            return _failure(str(refused))

        staged_datasets = staging.stage_dataset_paths(
            dataset_paths or {}, scratch_dir
        )
        # A model is a folder: linked in whole, at its own relative paths.
        staged_models = staging.stage_model_dirs(models or {}, scratch_dir)
        # So are the package's modules, the in-process path's way too.
        staged_modules = staging.stage_package_modules(package_modules, scratch_dir)
        staged_rules = staging.stage_document_rules(document_rules, scratch_dir)
        try:
            staged_tiles = staging.stage_source_tiles(tiles, scratch_dir)
            staged_runs = staging.stage_server_runs(server_runs or {}, scratch_dir)
        except staging.NotStaged as refused:
            return _failure(str(refused))

        request = protocol.build_exec_request(
            code=code,
            node_type=node_type,
            data_type=data_type,
            scratch_dir=scratch_dir,
            input_spec=input_spec,
            work_dir=work_dir,
            overlay_dir=overlay_dir,
            dataset_paths=staged_datasets,
            models=staged_models,
            model_weights=model_weights,
            package_modules=staged_modules,
            document_rules=staged_rules,
            dataset_formats=dataset_formats,
            collections=collections,
            media_dir=media_dir,
            session_imports=_imports_for(imports_session if imports_session is not None else session_id),
            limits=config.limits,
            wall_timeout=config.wall_timeout,
            secrets=secrets,
            input_slots=input_slots,
            tiles=staged_tiles,
            server_runs=staged_runs,
            accounts=own_files.accounts_of(user_key, library_keys),
        )
        if identity is not None:
            request["identity"] = identity

        client = supervisor.ZygoteClient(config.socket_path)
        # metrics.slot() is a gauge only; config.slot() is what actually bounds
        # concurrency. Nesting rather than merging keeps the limiter unaware of
        # the monitor, so bookkeeping can never affect whether work runs.
        with metrics.slot(), config.slot():
            # The run has its place: its reply goes quiet until it ends (#889).
            run_place.took_place()
            exit_code, signal_number, timed_out = client.run(
                request, wall_timeout=config.wall_timeout
            )
        # What the run's place said of it, when it had one: whether it was
        # stopped at its memory budget.
        memory = getattr(client, "memory", None)
        if memory is not None:
            lifecycle.node_ran_in_a_cgroup()

        if timed_out or exit_code not in (0, None) or signal_number is not None:
            sentence = supervisor.describe_child_death(
                exit_code, signal_number, timed_out,
                wall_timeout=config.wall_timeout, limits=config.limits,
                memory=memory,
            )
            metrics.record_child_death(
                supervisor.classify_child_death(exit_code, signal_number, timed_out, memory=memory),
                detail=sentence,
                context={"nodeType": node_type},
            )
            return _failure(sentence)

        manifest = supervisor.read_child_manifest(scratch_dir)

        if not manifest["ok"]:
            return {
                "stdout": manifest["stdout"],
                "stderr": manifest["stderr"],
                "output": {"path": "", "dataType": "str"},
            }

        _remember_imports(imports_session if imports_session is not None else session_id, manifest["imports"])

        descriptor = manifest["output"]
        # The id the output is stored as, chosen first: the file a text
        # output names leaves the scratch directory for the folder named
        # after it (util/output_files.py).
        art_id, made_in = _make_id(), output_session or session_id
        try:
            output_files.keep_named_file(
                descriptor, scratch_dir, manifest["outputFiles"], art_id, exec_uid=run_uid, session=made_in,
            )
            art_id = _persist_output(
                descriptor, node_type=node_type, session_id=made_in, exec_uid=run_uid, art_id=art_id,
            )
        except TableNotWritten as unwritten:
            # The store could not keep the output now (parsers.ArtifactKeep,
            # codec.NOT_KEPT_NOW): the run fails in its words, as in
            # process, with what the node printed.
            output_files.forget_run_output(art_id, made_in)
            return {
                "stdout": manifest["stdout"],
                "stderr": str(unwritten),
                "output": {"path": "", "dataType": "str"},
            }
        except BaseException:
            output_files.forget_run_output(art_id, made_in)
            raise
        return {
            "stdout": manifest["stdout"],
            "stderr": manifest["stderr"],
            "output": {"path": art_id, "dataType": descriptor["kind"]},
        }

    except ProtocolError as exc:
        # The child sent something the parent will not act on. Worth naming as
        # such rather than as a generic failure: it means either a bug in the
        # child, or node code that tried to steer the parent.
        return _failure(
            f"The isolated execution returned a result the sandbox refused: {exc}"
        )
    except IsolatedExecutionError as exc:
        return _failure(f"Isolated execution failed: {exc}")
    except ReadRefused as refused:
        # A list or dict output that holds more JSON than the sandbox keeps
        # (staging.persist_output): the run fails in the words that say so.
        return _failure(str(refused))
    except Exception as exc:  # noqa: BLE001 - must never surface as a 500
        import traceback

        return _failure(
            f"Isolated execution failed unexpectedly: {exc}\n{traceback.format_exc()}"
        )
    finally:
        if scratch_dir:
            supervisor.cleanup_scratch(scratch_dir)


#: Each read's memory budget, in MB. A read holds what one stored value
#: needs: a raster's cells within the page's caps and GDAL's cache, which its
#: child sets to 256 MB. It is read at each read, not at startup.
READ_MEMORY_MB = 1024


#: The reads of a Discovery job's files and answers, which the backend asks
#: for as it adds a source's data: a combine of its files, a collection's
#: metadata table, a GTFS feed's table, a JSON Lines file, a remote
#: GeoParquet file's footer and the rows of an area, an OpenStreetMap layer,
#: and the box an area makes in a remote file's coordinate system.
DISCOVERY_READS = frozenset({
    "discovery.combine", "discovery.area", "discovery.metadata", "discovery.gtfs", "discovery.json_lines",
    "discovery.parquet_footer", "discovery.parquet_rows", "discovery.osm_layer",
})


#: The reads whose memory budget is a node run's (``--exec-memory-mb``), not
#: :data:`READ_MEMORY_MB`: what a node's one input names when it is a dict
#: that spells ``outputs`` (``json.wrapper``), read for the run it is staged
#: for, whose own process parses that input at the run's budget, and for the
#: backend's ask of the same before a run, and for a dashboard's map
#: (``/artifacts/wraps``)
#: (``test_confined_reads.py``'s
#: ``test_a_python_nodes_input_that_names_outputs_is_read_at_the_runs_budget``);
#: the media URLs a saved output's rows hold (``media.refs``), whose
#: JSON a run's process held whole as it wrote it
#: (``test_saved_rows_reads.py``'s
#: ``test_a_saved_outputs_media_urls_are_read_at_the_runs_budget``);
#: a copy's table with its paths pointed at the account it goes into
#: (``carry.paths``), which holds a whole row group of the table at a time
#: (``saved_rows.write_pointed``; ``test_saved_rows_reads.py``'s
#: ``test_a_copys_paths_are_pointed_at_the_runs_budget``);
#: and the reads of a Discovery job (:data:`DISCOVERY_READS`,
#: ``test_discovery_reads.py``'s
#: ``test_every_discovery_read_has_a_node_runs_budget``).
RUN_BUDGET_READS = frozenset({"json.wrapper", "media.refs", "carry.paths"}) | DISCOVERY_READS


#: The reads with a budget of their own, as ``(MB, seconds)``: a block of map
#: tiles, which a page waits for, and the smaller copies of a large raster
#: its tiles are drawn from, which nothing waits for. The seconds are the time
#: each may take, where any other read has a node run's. Their processes run in
#: places their caller takes first (:class:`MapTilePlaces`), so
#: :func:`execute_read` waits for no slot for them.
READ_BUDGETS = {"map_tiles.block": (512, 8), "map_tiles.overviews": (1024, 300)}


def read_limits(config, kind=None):
    """The limits of a read's child, of the kind *kind*: the node runs' own,
    with :data:`READ_MEMORY_MB` as its memory budget, or with their own
    budget for a read of :data:`RUN_BUDGET_READS`, or with the one
    :data:`READ_BUDGETS` gives it."""
    if kind in RUN_BUDGET_READS:
        return dict(config.limits)
    if kind in READ_BUDGETS:
        memory_mb, seconds = READ_BUDGETS[kind]
        # The CPU allowance stays the backstop behind the time limit that it
        # is for a node run: that time on every CPU, in whole seconds.
        return {**config.limits, "memory_mb": memory_mb, "cpu_seconds": math.ceil(seconds * usable_cpus())}
    return {**config.limits, "memory_mb": READ_MEMORY_MB}


def read_timeout(config, kind=None):
    """The seconds a read of the kind *kind* may take: what
    :data:`READ_BUDGETS` gives it, else a node run's."""
    return READ_BUDGETS[kind][1] if kind in READ_BUDGETS else config.wall_timeout


#: The reads adds make: those that describe a collection's files, which a
#: collection's add makes several at once, and a Discovery job's
#: (:data:`DISCOVERY_READS`). Together they take at most every read slot but
#: one, at least one, however many adds make them, so with two slots or more
#: they leave one that they never take, for any other read, a view's among
#: them (``IsolationConfig.add_slot``,
#: ``test_confined_reads.py``'s
#: ``test_a_views_read_is_served_while_adds_reads_hold_the_slots_they_may_take``
#: and ``test_discovery_reads.py``'s
#: ``test_a_views_read_is_served_while_discovery_reads_hold_the_slots_they_may_take``).
#: The blocks of map tiles take their read slots from the same share
#: (:class:`MapTilePlaces`).
ADD_READS = frozenset({"collection.probe"}) | DISCOVERY_READS


class ReadDeath(str):
    """What a read whose child died answers, and why it died, in
    ``reason``, as ``supervisor.classify_child_death`` calls it."""

    reason = None

    @classmethod
    def of(cls, sentence, reason):
        death = cls(sentence)
        death.reason = reason
        return death


def execute_read(request, *, config, descriptors=()):
    """Make the read *request* asks for (``protocol.build_read_request``) in
    a child of its own, forked by the zygote and confined as a node run is,
    once a read slot is free, a read of :data:`ADD_READS` once one of the
    slots those share is free first, one of :data:`READ_BUDGETS` in the place
    its caller took for it, with *descriptors*, the files the read
    takes open, sent with its request. Returns None when the child ended as
    it should, its result in its scratch directory (``reads.read_result``);
    else what a read whose child died answers (``reads.READ_DEATH_WORDS``,
    :class:`ReadDeath`), or one whose child could not write its result
    (``child.RESULT_NOT_WRITTEN``, ``reads.RESULT_NOT_WRITTEN_WORDS``),
    counted in the monitor as a node run's death is."""
    from utk_curio.sandbox.isolation.child import RESULT_NOT_WRITTEN
    from utk_curio.sandbox.reads import READ_DEATH_WORDS, RESULT_NOT_WRITTEN_WORDS

    client = supervisor.ZygoteClient(config.socket_path)
    handed = {"descriptors": list(descriptors)} if descriptors else {}
    kind = request["read"]["kind"]
    seconds = read_timeout(config, kind)
    slot = contextlib.nullcontext() if kind in READ_BUDGETS else config.read_slot()
    with config.add_slot(kind), slot:
        exit_code, signal_number, timed_out = client.run(request, wall_timeout=seconds, **handed)
    if not (timed_out or exit_code not in (0, None) or signal_number is not None):
        return None
    memory = getattr(client, "memory", None)
    reason = supervisor.classify_child_death(exit_code, signal_number, timed_out, memory=memory)
    if reason == "exit" and exit_code == RESULT_NOT_WRITTEN:
        sentence = RESULT_NOT_WRITTEN_WORDS
    else:
        sentence = supervisor.describe_death(
            exit_code, signal_number, timed_out, wall_timeout=seconds, limits=request["limits"],
            memory=memory, words=READ_DEATH_WORDS,
        )
    metrics.record_child_death(reason, detail=sentence, context={"read": kind})
    return ReadDeath.of(sentence, reason)


#: The code the refusal of a call of a package's tool has whose child died, by
#: the branch a node run's death takes (``supervisor.classify_child_death``):
#: the backend says it to the agent. The monitor records it in a read's words.
_TOOL_DEATH_CODES = {"timeout": "tool-time", "oom": "tool-memory", "refused": "runner-unavailable"}


def tool_request(call, file_path, data_type, folder, *, input_slots=None, session_id=None, saved_paths=None,
                 package_modules=None, accounts=None, **of_the_child):
    """The request of the call *call* of a package's tool
    (``protocol.build_tool_request``), whose input, a node's as ``/exec``
    names it, and the package's modules are staged in *folder*. A stored
    output that is not there refuses it 404 ``not-found``."""
    from utk_curio.sandbox.util import staging

    try:
        input_spec = _build_input_spec(file_path, data_type, folder, session_id, saved_paths)
    except (KeyError, NotALiteral) as missing:
        raise ReadRefused(404, "not-found", f"This tool's input could not be loaded: {missing}") from None
    return protocol.build_tool_request(
        call=call, input_spec=input_spec, data_type=data_type, scratch_dir=folder, input_slots=input_slots,
        package_modules=staging.stage_package_modules(package_modules, folder), accounts=accounts, **of_the_child,
    )


def execute_tool(call, file_path, data_type, launch_dir=None, *, config, user_key=None, library_keys=None,
                 files_of=(), visitor=False, **staged):
    """Make the call *call* of a package's tool (``util/tool_calls.py``) in a
    child of its own, forked by the zygote and confined as a node run of the
    account *user_key* is (:func:`_ready_for`), with a read's memory budget and
    a node run's time, once one of the tools' places is free
    (``IsolationConfig.tool_place``). *files_of* are the accounts whose runs
    derived files that the rows it reads name, which it opens; *staged* is
    what :func:`tool_request` takes. Returns the answer its process wrote,
    checked (``protocol.parse_tool_result``), and raises
    ``reads.ReadRefused`` for a call that has none."""
    from utk_curio.sandbox.isolation import accounts
    from utk_curio.sandbox.reads import READ_DEATH_WORDS, read_tool_result
    from utk_curio.sandbox.util import own_files

    try:
        ready = _ready_for(
            config, user_key, library_keys, launch_dir, visitor=visitor, files_of=files_of, what="This tool")
    except NotReady as why:
        raise ReadRefused(503, "runner-unavailable", str(why)) from None
    limits = read_limits(config)
    try:
        request = tool_request(
            call, file_path, data_type, ready.scratch_dir,
            accounts=own_files.accounts_of(user_key, [*(library_keys or ()), *files_of]),
            work_dir=ready.work_dir, overlay_dir=ready.overlay_dir, limits=limits, wall_timeout=config.wall_timeout,
            **staged,
        )
        if ready.identity is not None:
            request["identity"] = ready.identity
        client = supervisor.ZygoteClient(config.socket_path)
        try:
            with config.tool_place(accounts.hosted_guests_run(visitor, user_key), user_key):
                run_place.took_place()
                exit_code, signal_number, timed_out = client.run(request, wall_timeout=config.wall_timeout)
        except IsolatedExecutionError as exc:
            raise ReadRefused(503, "runner-unavailable", f"This tool could not run in a process of its own: {exc}") from exc
        if timed_out or exit_code not in (0, None) or signal_number is not None:
            memory = getattr(client, "memory", None)
            reason = supervisor.classify_child_death(exit_code, signal_number, timed_out, memory=memory)
            sentence = supervisor.describe_death(
                exit_code, signal_number, timed_out, wall_timeout=config.wall_timeout, limits=limits,
                memory=memory, words=READ_DEATH_WORDS,
            )
            metrics.record_child_death(reason, detail=sentence, context={"tool": f"{call['module']}:{call['function']}"})
            raise ReadRefused(
                503 if reason == "refused" else 422, _TOOL_DEATH_CODES.get(reason, "tool-ended"), sentence,
                {"seconds": config.wall_timeout, "megabytes": limits["memory_mb"]},
            )
        return read_tool_result(ready.scratch_dir, call)
    finally:
        supervisor.cleanup_scratch(ready.scratch_dir)


def _default_parallelism() -> int:
    """How many isolated nodes may run at once when nobody says otherwise:
    ``common/exec_pool.py``, which the backend reads too."""
    from utk_curio.common.exec_pool import default_exec_parallelism

    return default_exec_parallelism()


class IsolationConfig:
    """Everything resolved once at sandbox startup for the isolated path."""

    def __init__(self, *, socket_path, limits, wall_timeout, exec_uid=None,
                 parallelism=2, read_parallelism=2, exec_gid=None):
        self.socket_path = socket_path
        self.limits = limits
        self.wall_timeout = wall_timeout
        self.exec_uid = exec_uid
        # The execution account's group, which every run keeps where each
        # account runs as a system account of its own (accounts.py).
        self.exec_gid = exec_gid
        # Bounds concurrent children. The real memory ceiling is
        # parallelism * limits['memory_mb'], which is why this is small by
        # default and documented alongside --exec-memory-mb.
        self._semaphore = threading.BoundedSemaphore(max(1, parallelism))
        self.parallelism = max(1, parallelism)
        # The reads' own slots (--read-parallelism): a read never waits for a
        # node run's slot, nor a node run for a read's, so neither can wait
        # on the other in a cycle.
        self._read_semaphore = threading.BoundedSemaphore(max(1, read_parallelism))
        self.read_parallelism = max(1, read_parallelism)
        # The read slots an add's reads may take (ADD_READS): every one but
        # one, so another read never waits for them all to end.
        self._add_semaphore = threading.BoundedSemaphore(max(1, self.read_parallelism - 1))
        # The blocks of map tiles take their slots from that same share, and
        # the rasters made ready for them have places of their own.
        self.map_tiles = MapTilePlaces(self.read_parallelism, slots=(self._add_semaphore, self._read_semaphore))
        # So do the calls of packages' tools.
        self._tool_places = _ToolPlaces(*tool_places(self.read_parallelism))

    def slot(self):
        """Context manager bounding how many children run at once."""
        return _Slot(self._semaphore)

    def read_slot(self):
        """Context manager bounding how many reads' children run at once."""
        return _Slot(self._read_semaphore)

    def add_slot(self, kind):
        """Context manager bounding how many reads of :data:`ADD_READS` run
        at once, every read slot but one (at least one), for a read of the
        kind *kind*; for a read of any other kind, nothing. A read takes it
        before its read slot (:func:`execute_read`), so a read waiting for
        it holds no read slot."""
        return _Slot(self._add_semaphore) if kind in ADD_READS else contextlib.nullcontext()

    def tool_place(self, visitors: bool, account=None):
        """Context manager bounding how many calls of packages' tools run at
        once (:class:`_ToolPlaces`): for hosted guests, *visitors*, or for
        *account*. A call waits for no node run and no read, and none of them
        for it."""
        return self._tool_places.held(visitors, account)

    @classmethod
    def from_environment(cls, env=None):
        env = env if env is not None else os.environ

        def _int(name, default):
            try:
                return int(env.get(name, default))
            except (TypeError, ValueError):
                return default

        limits = dict(supervisor.DEFAULT_LIMITS)
        limits["memory_mb"] = _int("CURIO_EXEC_MEMORY_MB", limits["memory_mb"])
        parallelism = _int("CURIO_EXEC_PARALLELISM", _default_parallelism())
        reads = read_parallelism(env)
        # RLIMIT_NPROC is per real UID on Linux, not per process, and every
        # isolated child of one account runs as that account's system account
        # (accounts.py), so this number is a budget the concurrent children
        # of an account SHARE, not one each. A budget of one child's allowance
        # fails nodes with "can't start new thread" inside ordinary library
        # code once several children run at once, because numpy, pyogrio and
        # friends all start threads of their own.
        #
        # Scaled with parallelism so each child keeps the allowance it always
        # had. Deliberately not lowered per child instead: a node is allowed
        # its threads, and taking them away would make user code slower rather
        # than the instance safer.
        #
        # A JavaScript node's Node runs as its account's system account under
        # the same limit (worker's _node_command), so its threads count against
        # that account's budget: each Node slot adds the allowance a child has.
        # So does each read slot, whose child runs as an account too, each
        # place a raster is made ready for map tiles in, and each place of a
        # package's tool. The
        # zygote's runs of every account together are held to the same number
        # by their cgroups, where the server can make them (node_cgroups.Places).
        limits["nproc"] = _int(
            "CURIO_EXEC_NPROC",
            supervisor.DEFAULT_LIMITS["nproc"] * (
                parallelism + js_parallelism(env) + reads + sum(map_tile_builds(reads)) + sum(tool_places(reads))
            ),
        )
        wall_timeout = _int(
            "CURIO_EXEC_TIMEOUT", supervisor.DEFAULT_WALL_TIMEOUT_SECONDS
        )
        # RLIMIT_CPU counts the CPU time of every thread, so a node busy on
        # every CPU spends it that many times faster than wall time. The
        # allowance is the wall allowance on every CPU: the wall clock is what
        # stops a node, and this is a backstop behind it. Equal to the wall
        # allowance, it killed example 10's Image Segmentation after 9 s of
        # its 300 on the 64-CPU deploy host.
        limits["cpu_seconds"] = wall_timeout * usable_cpus()

        return cls(
            socket_path=env.get("CURIO_EXEC_SOCKET")
            or os.path.join(
                env.get("CURIO_LAUNCH_CWD", os.getcwd()),
                ".curio", "exec-zygote.sock",
            ),
            limits=limits,
            wall_timeout=wall_timeout,
            exec_uid=_resolve_exec_uid(env.get("CURIO_EXEC_USER")),
            parallelism=parallelism,
            read_parallelism=reads,
            exec_gid=_resolve_exec_gid(env.get("CURIO_EXEC_USER")),
        )


#: The places map tiles are made in with isolation off (:func:`map_tile_places`).
_places_here = None
_places_lock = threading.Lock()


def map_tile_places(config):
    """The places map tiles are made in: those of *config*, or, with isolation
    off (None), this process's own, as many, whose reads wait for no slot."""
    global _places_here
    if config is not None:
        return config.map_tiles
    with _places_lock:
        if _places_here is None:
            _places_here = MapTilePlaces(read_parallelism())
        return _places_here


class _Slot:
    def __init__(self, semaphore):
        self._semaphore = semaphore

    def __enter__(self):
        self._semaphore.acquire()
        return self

    def __exit__(self, *_exc):
        self._semaphore.release()
        return False


class _ToolPlaces:
    """The places the calls of packages' tools run in: *accounts* for
    accounts, each of which holds one at a time, and *guests* for hosted
    guests, who are many and share one account."""

    def __init__(self, accounts: int, guests: int):
        self._changed = threading.Condition()
        self._free = {False: accounts, True: guests}
        self._holding = set()

    @contextlib.contextmanager
    def held(self, visitors: bool, account):
        """One of them, once it is free: a guest's when *visitors*, else
        *account*'s, once a call of that account holds none."""
        its = set() if visitors or account is None else {account}
        with self._changed:
            self._changed.wait_for(lambda: self._free[visitors] and not its & self._holding)
            self._free[visitors] -= 1
            self._holding |= its
        try:
            yield
        finally:
            with self._changed:
                self._free[visitors] += 1
                self._holding -= its
                self._changed.notify_all()


def _resolve_exec_uid(user):
    """uid for the configured execution user, or None when not applicable."""
    if not user:
        return None
    try:
        import pwd

        return pwd.getpwnam(user).pw_uid
    except (ImportError, KeyError):
        return None


def _resolve_exec_gid(user):
    """The group of the configured execution user, or None when not
    applicable."""
    if not user:
        return None
    try:
        import pwd

        return pwd.getpwnam(user).pw_gid
    except (ImportError, KeyError):
        return None


# -- each account's system account ------------------------------------------

#: What a node run that names no account answers where each account runs as
#: a system account of its own: nothing runs.
NO_ACCOUNT_WORDS = (
    "This node did not run: on this server node code runs only for an account, "
    "and this run names no account."
)


def accounts_apply(config) -> bool:
    """Whether each run switches to the system account of the account it
    serves (``accounts.py``): an execution account is set (*config*'s
    ``exec_uid``), and this server can switch accounts, as its zygote
    does."""
    return config.exec_uid is not None and hasattr(os, "geteuid") and os.geteuid() == 0


def _execution_gid(config):
    """The execution account's group, from *config*, else from its uid."""
    if config.exec_gid is not None:
        return config.exec_gid
    import pwd

    return pwd.getpwuid(config.exec_uid).pw_gid


def run_identity(config, user_key, library_keys=None, *, visitor=False):
    """What a node run of the account *user_key* switches to, in either
    language (``accounts.identity``): its uid and gid, the execution
    account's group, and the group of each account whose files it reads by
    name, *library_keys* (``supervisor.library_keys``); for a hosted guest's
    run, which *visitor* marks (``accounts.hosted_guests_run``), the hosted
    guests' own (:func:`visitors_identity`). None where accounts do not
    apply (:func:`accounts_apply`). A key that names no account raises
    ``accounts.NotAnAccount``."""
    from utk_curio.sandbox.isolation import accounts

    if not accounts_apply(config):
        return None
    if accounts.hosted_guests_run(visitor, user_key):
        return visitors_identity(config)
    return accounts.identity(
        user_key, supervisor.library_keys(library_keys, user_key), execution_gid=_execution_gid(config),
    )


def read_identity(config, user_key=None, library_keys=None):
    """What a read's child switches to: the account *user_key*'s, with the
    group of each account whose files it reads for it, *library_keys*, left
    out as a node run's are (:func:`run_identity`); or, for a read that
    names no account, or a key that names none, ``accounts.NO_ACCOUNT``,
    with the execution account's group. A read made for a hosted guest,
    which names the hosted guests' account (``accounts.VISITORS_KEY``),
    switches to theirs (:func:`visitors_identity`). None where accounts do
    not apply."""
    from utk_curio.sandbox.isolation import accounts

    if not accounts_apply(config):
        return None
    if user_key == accounts.VISITORS_KEY:
        return visitors_identity(config)
    if user_key:
        try:
            return run_identity(config, user_key, library_keys)
        except accounts.NotAnAccount:
            pass  # read as no account's
    return accounts.no_account(execution_gid=_execution_gid(config))


def visitors_identity(config):
    """What a hosted guest's run, or a read made for one, switches to
    (``accounts.visitors``): a run of the shared guest account, in either
    language, that the backend says is a hosted guest's (``visitor`` of
    ``/exec`` and ``/execJs``, ``exec_collections.visitors_run``,
    :func:`run_identity`), and a read that names the hosted guests' account
    (``accounts.VISITORS_KEY``, :func:`read_identity`). None where accounts
    do not apply (:func:`accounts_apply`)."""
    from utk_curio.sandbox.isolation import accounts

    if not accounts_apply(config):
        return None
    return accounts.visitors(execution_gid=_execution_gid(config))

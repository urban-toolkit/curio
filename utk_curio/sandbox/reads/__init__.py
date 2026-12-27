"""Reads of stored rasters and datasets, each made in a process of its own.

:func:`read` makes one read of a kind ``kinds.KINDS`` names, on its inputs
(:func:`artifact`, :func:`node_input`, :func:`file`, :func:`bytes_file`,
:func:`held_file`):

- With isolation on (*isolation*, the node runs' ``runner.IsolationConfig``),
  the inputs are staged into a scratch directory as a node run's are, and a
  child the zygote forks, confined as a node run is and with a memory budget
  of its own (``runner.READ_MEMORY_MB``, or a node run's for the kinds
  ``runner.RUN_BUDGET_READS`` names), runs the kind's function, once a read
  slot is free. It leaves what it made in that directory: a manifest, read as
  hostile input (``protocol.parse_read_result``), and the files it names.
- With isolation off, the same function runs in this process.

Either way the caller gets a :class:`ReadResult`, or :class:`ReadRefused`
with the status and words to answer, or :class:`ReadFailed` when the read's
process ended without a result: :class:`ReadStopped` when it was stopped,
over its memory budget among others. A read that cannot be made now is
refused 503 ``runner-unavailable``, as a read is when the zygote cannot
start (``api._read_isolation``): it says nothing of the files the read was
to read. That is a read whose folder is not made, one of whose files
cannot be taken open now (:func:`held_file`; :data:`CANNOT_OPEN_NOW`: out
of open files or memory, or a bucket's mount gone), or whose file named
by its path cannot be staged now (``staging.stage_dataset_paths``,
:func:`_staged`), or whose kind meets
such an error as it opens a file, raised with its number, as Python and
Arrow raise one (:func:`refusal_of`), or meets any error that carries its
number as it writes a file of its own, the bytes it was handed among them
(:func:`written_now`), with isolation on as with it off, and with isolation
on, one whose process is not made, not confined or cannot write its result,
or whose result cannot be opened now. A route
that sends a file a read made answers so too when it cannot open that file
now (``api._streamed``). GDAL's and DuckDB's errors carry no number: an
open or a write made inside them answers as its error says, 422 for a
raster's and 500 for any other (:func:`refusal_of`), but for an open or a
write of a table DuckDB writes, a Discovery job's or a JavaScript node's,
an open of a file DuckDB spills in as it writes such a table or the making
of that folder, or a sync of a table to the disk, whose DuckDB words end
with the C library's for an error out of room or an input or output error,
or a sync DuckDB says met an input or output error in the fatal error it
raises for it alone, which is refused 503 as :func:`written_now` refuses
one that carries that number (``combine.written_by_duckdb_now``).
"""
from __future__ import annotations

import contextlib
import errno
import os
import shutil

#: The file ``artifact.raster`` writes: the raster as a GeoTIFF.
RASTER_FILE = "raster.tif"
#: The file ``artifact.envelope`` writes: the JSON ``/get`` answers.
ENVELOPE_FILE = "envelope.json"
#: The file ``js.inputs`` writes: a JavaScript node's inputs as JSON.
INPUTS_FILE = "inputs.json"
#: The file ``js.result`` writes: the value a JavaScript node's result line
#: holds, as JSON.
RESULT_VALUE_FILE = "value.json"
#: The file ``bundle.zip`` writes.
ZIP_FILE = "bundle.zip"
#: The file ``geo.preview``, ``json.preview`` and ``geojson.preview``
#: write: a page of a Parquet file's rows, or of a JSON or GeoJSON file's,
#: as JSON.
PREVIEW_FILE = "preview.json"
#: The file ``parquet.first_rows`` writes: a Parquet file's first rows, as
#: JSON.
FIRST_ROWS_FILE = "first_rows.json"
#: The file ``output.match`` writes: the key values of the rows of a stored
#: table a selection names, as JSON (``reads/matches.py``).
MATCH_FILE = "match.json"
#: The file ``output.check`` writes: what each check an agent runs on a
#: stored table answers, as JSON (``reads/checks.py``).
CHECK_FILE = "check.json"
#: The file ``map.network`` writes: what the lines a map draws from a node's
#: input answer, as JSON (``reads/networks.py``).
NETWORK_FILE = "network.json"
#: The file ``geo.geojson`` writes: a GeoParquet file as GeoJSON.
GEOJSON_FILE = "export.geojson"
#: The file ``geo.geojson`` writes of a Parquet file it reads as no geo
#: table: its CSV.
CSV_FILE = "export.csv"
#: The file ``import.gpkg`` and ``import.osm_pbf`` write: each layer's
#: Parquet, listed first (``imports.pack_layers``).
LAYERS_FILE = "layers"
#: The file ``import.shapefile`` writes: the shapefile as GeoParquet.
PARQUET_FILE = "import.parquet"
#: The file ``discovery.combine`` writes: a source's files as one Parquet
#: table, GeoParquet for geo files.
COMBINED_FILE = "combined.parquet"
#: The file ``discovery.osm_layer`` writes: an OpenStreetMap layer as the
#: GeoJSON a Discovery add keeps.
OSM_LAYER_FILE = "layer.geojson"
#: The file ``discovery.gtfs`` writes: a GTFS feed's table as Parquet.
GTFS_FILE = "table.parquet"
#: The file ``discovery.metadata`` writes: a collection's index with its
#: metadata tables joined on.
INDEX_FILE = "index.parquet"
#: The file ``discovery.json_lines`` writes: one Parquet part of a JSON
#: Lines file's rows.
JSON_LINES_FILE = "part.parquet"
#: The file ``discovery.parquet_rows`` writes: the rows of remote GeoParquet
#: files in an area, as GeoParquet.
AREA_FILE = "area.parquet"

#: How many bytes of a result file are read at a time when it is streamed.
CHUNK_BYTES = 1 << 20

#: GDAL's block cache in a read's child, in MB. Unset, GDAL takes a share of
#: the host's memory, which on a large host is past a read's budget.
GDAL_CACHE_MB = 256


class ReadRefused(Exception):
    """A read answered with a refusal: its HTTP status, a code, the words a
    page shows, and its ``meta``, when it has one: what it read of the
    value, or, for a read that ran out of memory as it read a dataset's
    file, or that met ``ENOMEM`` raised with its number, or whose kind ran
    out of memory otherwise, :data:`OUT_OF_MEMORY`
    (``kinds._the_files_own_answer``, :func:`refusal_of`), or, for a read
    that met another error with its number as it read a dataset's file,
    :data:`ERROR_NUMBER` (``kinds._the_files_own_answer``)."""

    def __init__(self, status: int, code: str, message: str, meta=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.meta = meta


#: The key of the ``meta`` of the refusal of a read that ran out of memory
#: as it read a dataset's file, or that met ``ENOMEM`` raised with its
#: number, or whose kind ran out of memory otherwise as it ran,
#: ``{"outOfMemory": true}`` (``kinds._the_files_own_answer``,
#: :func:`refusal_of`), by which the backend tells it from another read
#: that cannot be made now (``backend/app/reads.ran_out_of_memory``).
OUT_OF_MEMORY = "outOfMemory"

#: The key of the ``meta`` of the refusal of a read that met an error with
#: its number as it read a dataset's file (an ``OSError``'s: an input or
#: output error, a permission, a stale handle), refused 422 ``unreadable``
#: as the file's own: that number, ``{"errorNumber": 5}``
#: (``kinds._the_files_own_answer``), by which the backend tells it from a
#: file that does not read as its format (``backend/app/reads.error_number``).
ERROR_NUMBER = "errorNumber"

#: The words of the refusal of a read whose kind ran out of memory as it ran,
#: past what a read may use (:func:`refusal_of`).
PAST_A_READS_MEMORY = "This read needed more memory than a read may use."


class ReadFailed(Exception):
    """A read whose process ended without a result, or whose result the
    sandbox refused: why, in words a page shows."""


class ReadStopped(ReadFailed):
    """A read whose process was stopped, or ended, before it wrote a result:
    past its time or its memory budget, among others, in the words
    :data:`READ_DEATH_WORDS` gives, which name no folder. *reason* is what
    ``supervisor.classify_child_death`` calls its end."""

    def __init__(self, words, reason=None):
        super().__init__(words)
        self.reason = reason


#: The most bytes of one header line of the sandbox's answers that
#: http.client, the backend's reader of them, reads: the header's name,
#: ``: `` and the line's end among them.
HEADER_LINE_BYTES = 65_536


def most_in_a_header(name: str) -> int:
    """The most bytes of the value of the header *name* that one line of
    :data:`HEADER_LINE_BYTES` holds beside its name."""
    return HEADER_LINE_BYTES - len(f"{name}: \r\n")


#: The most bytes of the JSON of a read's answer beside the file it made, as
#: the sandbox's ``/read`` sends it to the backend: in one header line
#: (``api.READ_ANSWER_HEADER``).
MAX_ANSWER_BESIDE_A_FILE = most_in_a_header("X-Curio-Read")


def json_in_a_header(name: str, value, *, what: str, beside: str, allow_nan: bool = True) -> str:
    """The JSON of *value*, sent as the value of the header *name*:
    ``json.dumps`` writes ASCII, a byte a character, and with *allow_nan*
    False raises ``ValueError`` for a NaN or an infinity, which JSON has no
    number for. One that takes more than :func:`most_in_a_header` gives
    *name* is refused, 400 ``too-large``, in words that say *what* takes
    more than the sandbox sends beside *beside*: a read's answer beside the
    file it made (:func:`answer_beside_a_file`), a stored table's column
    types and a geo table's metadata beside its Arrow rows, and a raster's
    description beside its GeoTIFF (``api._json_header``)."""
    import json

    text = json.dumps(value, allow_nan=allow_nan)
    most = most_in_a_header(name)
    if len(text) > most:
        raise ReadRefused(400, "too-large", (
            f"{what} takes more than {most:,} bytes, more than the sandbox sends beside {beside}."
        ))
    return text


def answer_beside_a_file(answer) -> str:
    """The JSON of *answer*, the answer of a read beside the file it made,
    as ``/read`` sends it (``api.read_for_the_backend``). One that takes more
    than :data:`MAX_ANSWER_BESIDE_A_FILE` is refused, 400 ``too-large``, in
    words (:func:`json_in_a_header`); the backend's read with isolation off
    holds its answer to it too (``backend/app/reads._read_here``)."""
    return json_in_a_header("X-Curio-Read", answer, what="This read's answer", beside="the file it made")


def artifact(art_id, *, session_id=None, saved_path=None, rows=None, saved_first=False) -> dict:
    """An input: the stored output *art_id*, read under *session_id*, or a
    dataflow's saved output from its own file, *saved_path*, which only the
    backend names (``parsers.load_artifact``): when the store does not have
    it, or, with *saved_first*, before the store is asked. With *rows*, a geo
    table is read as its first *rows* rows alone (:class:`FirstRows`)."""
    item = {"artifact": str(art_id), "session": session_id, "saved": saved_path, "rows": rows}
    return {**item, "saved_first": True} if saved_first and saved_path else item


class FirstRows:
    """The first rows of a table a read was given (:func:`artifact`'s
    *rows*): *frame*, those rows, and *total*, the rows the table has."""

    def __init__(self, frame, total):
        self.frame = frame
        self.total = total


def node_input(file_path, data_type, *, session_id=None, saved_paths=None) -> dict:
    """An input: a node's input as its run receives it, read as an isolated
    Python node's is (``runner._build_input_spec``)."""
    return {"node_input": file_path, "dataType": data_type, "session": session_id,
            "saved_paths": saved_paths or None}


def file(path, *, alone=False) -> dict:
    """An input: the file at *path*, a catalog's or the store's, with the
    files read beside it (``catalog_helpers.files_read_beside``), or
    *alone*, as a stored raster is staged; a ``bundle.json`` with its
    parts."""
    return {"path": str(path), "alone": True} if alone else {"path": str(path)}


def bytes_file(data) -> dict:
    """An input: the bytes *data*, which no file holds, written into the
    read's own folder as a file of their own (:func:`_write_bytes_file`),
    and read as :func:`file`'s file is, by its path. Nothing is taken open
    or handed to the read's process, as a :func:`held_file` is."""
    return {"bytes": bytes(data)}


def file_the_backend_names(path) -> dict:
    """The input :func:`file` of *path*, a file the backend names for a read
    (``/read``), read from the launch folder when relative: the file of that
    name in its folder, its links followed, which is the path the read
    stages. Its folder must lie in one of :func:`read_folders`, and the file
    there must be no link. Raises :class:`ReadRefused`, 403, for one that
    does not."""
    absolute = os.path.join(_launch_folder(), str(path))
    name = os.path.basename(absolute)
    folder = os.path.realpath(os.path.dirname(absolute))
    if name in ("", os.curdir, os.pardir) or not any(_within(folder, accepted) for accepted in read_folders()):
        raise ReadRefused(
            403, "outside-the-read-folders", f"{name or path} is not in a folder this sandbox reads from.",
        )
    resolved = os.path.join(folder, name)
    if os.path.islink(resolved):
        raise ReadRefused(403, "a-link", f"{name} is a link, which a read does not follow.")
    return file(resolved)


def read_folders() -> list:
    """The folders a file the backend names for a read must lie in, their
    links followed: those a sandbox whose isolation is on closes to node
    runs and stages from by link (``hardening.HARDLINK_SOURCES``, under the
    launch folder), the store, the folders of each account's files, of
    fetched files and of the backend's read inbox, where it writes a file a
    read is made of first (``backend/app/reads.py``), where the server keeps
    its state (``CURIO_STATE_DIR``, its test rig's when ``CURIO_TESTING`` is
    on, by the rule the launcher and the backend read it by,
    ``env_flags.testing``), the Data Catalog
    (``CURIO_CATALOG_ROOT``, and the shipped ``datasets/``), and the folders
    of Workspace data and of Curio's sample data
    (``data_roots.data_root_dirs``)."""
    from utk_curio import shipped
    from utk_curio.common import env_flags
    from utk_curio.common.data_roots import data_root_dirs
    from utk_curio.sandbox.isolation import hardening
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    launch = _launch_folder()
    folders = [
        os.path.join(launch, relative)
        for pattern in sorted(hardening.HARDLINK_SOURCES) for relative in hardening.expand(launch, pattern)
    ]
    state = os.environ.get("CURIO_STATE_DIR") or os.path.join(launch, ".curio")
    states = [state]
    if env_flags.testing():
        states.append(os.path.join(state, "test"))
    folders += [os.path.join(top, name) for top in states for name in ("users", "fetched", "read-inbox")]
    folders += [str(_shared_data_dir()), str(shipped.path("datasets"))]
    folders += [str(data) for data in data_root_dirs()]
    if os.environ.get("CURIO_CATALOG_ROOT", "").strip():
        folders.append(os.path.expanduser(os.environ["CURIO_CATALOG_ROOT"].strip()))
    return [os.path.realpath(os.path.join(launch, folder)) for folder in folders]


def _launch_folder() -> str:
    """The folder the servers were started from (``CURIO_LAUNCH_CWD``)."""
    return os.path.abspath(os.environ.get("CURIO_LAUNCH_CWD") or os.getcwd())


def _within(folder, top) -> bool:
    """Whether the real path *folder* is *top* or lies in it."""
    try:
        return os.path.commonpath([folder, top]) == top
    except ValueError:
        return False


def read(kind: str, inputs, options=None, *, isolation=None, user_key=None, library_keys=None):
    """Make the read *kind* of *inputs* with *options*, in a child of its own
    when *isolation* is given, else in this process. Returns a
    :class:`ReadResult`; raises :class:`ReadRefused` or :class:`ReadFailed`,
    and ``KeyError`` for an artifact that is not there for the session.

    The child runs as the system account of the account the read is made
    for, *user_key*, with the group of each account whose files it reads for
    it, *library_keys*, where each account runs as one of its own
    (``runner.read_identity``), and each file the read takes open
    (:func:`held_file`) is checked against that system account
    (:func:`open_held`). It opens the files a raster reads in those accounts,
    where they hold them (``util/own_files.py``)."""
    from utk_curio.sandbox.reads.kinds import KINDS
    from utk_curio.sandbox.util import own_files

    if kind not in KINDS:
        raise ReadRefused(400, "unknown-read", f"there is no read of the kind {kind!r}")
    options = dict(options or {})
    identity = _child_identity(isolation, user_key, library_keys)
    with _handed(list(inputs), account=identity["uid"] if identity is not None else None) as handed:
        if isolation is None:
            return _read_here(kind, handed, options)
        accounts = own_files.accounts_of(user_key, library_keys)
        return _read_in_a_child(kind, handed, options, isolation, identity, accounts)


def _child_identity(isolation, user_key, library_keys):
    """What the child of a read made under *isolation* switches to
    (``runner.read_identity``): the system account of the account the read
    is made for, *user_key*, where each account runs as one of its own. None
    for a read made in this process (no *isolation*), and where accounts do
    not apply."""
    if isolation is None:
        return None
    from utk_curio.sandbox.isolation import runner

    return runner.read_identity(isolation, user_key, library_keys)


#: What gives the isolation the sandbox server makes its reads with
#: (:func:`serve_own_reads_with`), or None in a process that serves none.
_own_isolation = None


def serve_own_reads_with(provider) -> None:
    """Make *provider* what :func:`own_isolation` asks: the sandbox server's
    (``api._read_isolation``), which gives the ``runner.IsolationConfig`` it
    makes its reads with, None when it makes them in its own process, and
    raises :class:`ReadRefused` when it cannot make one."""
    global _own_isolation
    _own_isolation = provider


def own_isolation():
    """The isolation the sandbox server makes its reads with, for a read its
    own code makes, such as ``staging._wrapper_refs``: None in a process
    that serves none, or whose reads are made in its own process."""
    provider = _own_isolation
    return provider() if provider is not None else None


class ReadResult:
    """What a read made: its answer (:attr:`json`) and the files it left in
    its folder, read through :meth:`open` or :meth:`stream`. :meth:`close`
    removes the folder."""

    def __init__(self, folder, answer, files):
        self.folder = folder
        self.json = answer
        self._files = {entry["name"]: entry for entry in files}
        #: The path of each stored raster the read was handed, by the name it
        #: was staged under, as this server staged it (:func:`_staged`): what a
        #: read made in a child cannot say otherwise. Empty for a read made in
        #: this process, which reads each from its own path.
        self.names = {}

    @property
    def files(self) -> list:
        return list(self._files)

    def media_type(self, name) -> str:
        """The media type of the file *name* the read made."""
        return self._files[name]["media_type"]

    def open(self, name):
        """The file *name* the read made, opened to read (:func:`_open_result`)."""
        entry = self._files.get(name)
        if entry is None:
            raise ReadFailed(f"This read made no {name}.")
        return _open_result(self.folder, name, entry["size"])

    def stream(self, name):
        """The file *name* in chunks of :data:`CHUNK_BYTES`, for a response's
        body, opened now (:class:`_Chunks`), so the folder can go at once: a
        route removes it as soon as the file is open (``api._streamed``)."""
        size = self._files.get(name, {}).get("size", 0)
        return _Chunks(self.open(name), size)

    def close(self):
        """Remove the read's folder and what it holds."""
        shutil.rmtree(self.folder, ignore_errors=True)


class _Chunks:
    """The open file *handle*, read in chunks of :data:`CHUNK_BYTES` up to
    *size* bytes. It is closed once read to its end, or by :meth:`close`,
    which a response calls when it ends, whether or not it was read."""

    def __init__(self, handle, size):
        self._handle = handle
        self._remaining = size

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        if self._remaining > 0 and not self._handle.closed:
            chunk = self._handle.read(min(CHUNK_BYTES, self._remaining))
            if chunk:
                self._remaining -= len(chunk)
                return chunk
        self.close()
        raise StopIteration

    def close(self):
        self._handle.close()


def _open_result(folder, name, most):
    """The file *name* a read left in *folder*, opened to read: a name of the
    folder's own, a regular file that is no link
    (``output_files.open_regular_file``), and no larger than *most* bytes.
    Every file a read leaves is read through this."""
    from utk_curio.sandbox.isolation import protocol
    from utk_curio.sandbox.util import output_files

    protocol.validate_scratch_filename(name)
    handle = output_files.open_regular_file(os.path.join(folder, name))
    with contextlib.ExitStack() as unless_kept:
        unless_kept.callback(handle.close)
        if os.fstat(handle.fileno()).st_size > most:
            raise ReadFailed(f"This read's {name} is larger than it said.")
        unless_kept.pop_all()
    return handle


#: The errors of an open that cannot be made now, which asking again later
#: can make: out of open files (``EMFILE``, ``ENFILE``) or of memory
#: (``ENOMEM``), or a bucket's mount gone (``ENOTCONN``). A read whose file
#: it takes open (:func:`open_held`), whose file named by its path as it is
#: staged (``staging.stage_dataset_paths``, :func:`_staged`), whose kind as
#: it opens a file (:func:`refusal_of`), whose result (:func:`read_result`),
#: or whose file it made, opened to be sent (``api._streamed``), meets one
#: is refused 503 ``runner-unavailable``, as one whose folder cannot be made
#: now is (:func:`_read_in_a_child`): it says nothing of the file. With
#: isolation on, a read's process with no cgroup of its own is held to its
#: memory budget by an address-space cap (``RLIMIT_AS``): an ``ENOMEM`` its
#: kind meets under that cap, as on a file too large for its budget, is
#: refused so too (:func:`refusal_of`), at each ask, as a read that ran out
#: of memory (:func:`out_of_memory_by_number`), its answer marked
#: (:data:`OUT_OF_MEMORY`).
CANNOT_OPEN_NOW = frozenset({errno.EMFILE, errno.ENFILE, errno.ENOMEM, errno.ENOTCONN})


def not_opened_now(name, error) -> ReadRefused:
    """The refusal of a read whose *name* met *error*, one of
    :data:`CANNOT_OPEN_NOW`, as it opened: 503 ``runner-unavailable``,
    saying why."""
    return ReadRefused(503, "runner-unavailable", f"{name} could not be opened now: {error.strerror or error}")


def out_of_memory_by_number(exc) -> bool:
    """Whether *exc*, or an error it was raised from or while handling, is
    an ``OSError`` that carries ``ENOMEM``, as an open or an allocation past
    a read's address-space cap (``RLIMIT_AS``) raises it with its number.
    Such a read ran out of memory, as one that raised ``MemoryError`` did
    (``imports._ran_out_of_memory``): its refusal is marked
    (:data:`OUT_OF_MEMORY`), by :func:`refusal_of` and by
    ``kinds._the_files_own_answer``."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, OSError) and exc.errno == errno.ENOMEM:
            return True
        exc = exc.__cause__ or exc.__context__
    return False


@contextlib.contextmanager
def written_now(what="What this read made"):
    """A block that writes a file a read makes in its own folder, the file
    its kind answers with or one it makes on the way. An error of it that
    carries its number, as Python's, Arrow's and a zip's do, out of room or
    an input or output error among them, says nothing of the files the read
    was to read, whatever it is: the read is refused as one that cannot be
    made now, 503 ``runner-unavailable``, in words that say *what* could not
    be written, and why. An error with no number, as GDAL's is, may be of a
    file the write copies from: it is raised as it is, and the read answers
    as that error says (:func:`refusal_of`)."""
    try:
        yield
    except OSError as exc:
        if exc.errno is None:
            raise
        raise ReadRefused(
            503, "runner-unavailable", f"{what} could not be written now: {exc.strerror or exc}",
        ) from exc


def read_result(folder) -> dict:
    """The manifest a read's child left in *folder*, read and checked as
    hostile input (``protocol.parse_read_result``). Raises
    :class:`ReadFailed` for one that is not there, that cannot be opened or
    that does not parse, and :class:`ReadRefused`, 503
    ``runner-unavailable``, for one that cannot be opened now
    (:data:`CANNOT_OPEN_NOW`)."""
    from utk_curio.sandbox.isolation import protocol
    from utk_curio.sandbox.isolation.child import RESULT_FILENAME

    if not os.path.lexists(os.path.join(folder, RESULT_FILENAME)):
        raise ReadFailed("This read ended without a result.")
    try:
        with _open_result(folder, RESULT_FILENAME, protocol.MAX_MANIFEST_BYTES) as handle:
            raw = handle.read(protocol.MAX_MANIFEST_BYTES + 1)
        return protocol.parse_read_result(raw)
    except OSError as exc:
        if exc.errno in CANNOT_OPEN_NOW:
            # This server's own open of the result: an ENOMEM here is its
            # passing state, not the file's, so it stays a plain 503, not
            # marked as out of memory (:func:`refusal_of`), which a count
            # would keep as a lasting "no count" (``file_meta.counted``).
            raise not_opened_now("This read's result", exc) from exc
        raise ReadFailed(f"The sandbox refused what this read returned: {exc}") from exc
    except protocol.ProtocolError as exc:
        raise ReadFailed(f"The sandbox refused what this read returned: {exc}") from exc


def _result(folder, manifest) -> ReadResult:
    """The result *manifest* says, or its refusal raised."""
    _raise_a_refusal(manifest)
    return ReadResult(folder, manifest["json"], manifest["files"])


def _raise_a_refusal(manifest) -> None:
    """Raise the refusal *manifest*, a checked one, holds, if it holds one."""
    if not manifest["ok"]:
        refused = manifest["refused"]
        raise ReadRefused(refused["status"], refused["code"], refused["message"], refused.get("meta"))


def tool_result(raw, call) -> dict:
    """What the call *call* of a package's tool answers, from *raw*, the JSON
    its process wrote, once checked (``protocol.parse_tool_result``):
    ``{"answer", "read"}``, or its refusal raised."""
    from utk_curio.sandbox.isolation import protocol

    manifest = protocol.parse_tool_result(raw, call)
    _raise_a_refusal(manifest)
    return {"answer": manifest["answer"], "read": manifest["read"]}


def read_tool_result(folder, call) -> dict:
    """:func:`tool_result` of the call *call* whose child left its result in
    *folder*, of which no more is read than an answer holds. One that left
    none, or a file that is no regular one, is refused ``tool-ended``."""
    from utk_curio.sandbox.isolation.child import RESULT_FILENAME
    from utk_curio.sandbox.util import output_files, tool_answers

    try:
        with output_files.open_regular_file(os.path.join(folder, RESULT_FILENAME)) as handle:
            raw = handle.read(tool_answers.MAX_BYTES + 1)
    except OSError as exc:
        if exc.errno in CANNOT_OPEN_NOW:
            raise not_opened_now("This tool's result", exc) from exc
        raise ReadRefused(422, "tool-ended", "This tool ended without a result.") from exc
    return tool_result(raw, call)


# ---------------------------------------------------------------------------
# The kind's function, in a child or in this process
# ---------------------------------------------------------------------------

def run_kind(kind, values, options, folder, files=()) -> dict:
    """Run ``KINDS[kind]`` on *values*, writing into *folder*, and return the
    manifest: ``{"ok": true, "json", "files"}`` or ``{"ok": false,
    "refused"}``. Each raster *values* holds is closed after. A refusal's
    words name no folder the read was made in or from: *folder*, and the
    folder of each of *files*, the paths of its files as it reads them
    (:func:`without_folders`)."""
    from utk_curio.sandbox.reads.kinds import KINDS
    from utk_curio.sandbox.util.rasters import RasterRefused, close_datasets

    folders = [folder, *(os.path.dirname(path) for path in files)]
    try:
        answer, made = KINDS[kind](values, options, folder)
        return {"ok": True, "json": answer, "files": [_made(folder, name, media_type) for name, media_type in made]}
    except (ReadRefused, RasterRefused) as refused:
        return {"ok": False, "refused": {
            "status": refused.status, "code": refused.code, "message": without_folders(str(refused), folders),
            "meta": refused.meta,
        }}
    except Exception as exc:  # noqa: BLE001 - every failure of a read is its answer
        return {"ok": False, "refused": refusal_of(exc, folders)}
    finally:
        close_datasets(values)


def refusal_of(exc, folders=()) -> dict:
    """What a read that raised *exc* answers: 503 ``runner-unavailable`` for
    an open that cannot be made now (:data:`CANNOT_OPEN_NOW`), raised with
    its number, as Python and Arrow raise one, which says nothing of the
    file (:func:`not_opened_now`), its ``meta`` marked as a read that ran
    out of memory (:data:`OUT_OF_MEMORY`) for an ``ENOMEM``
    (:func:`out_of_memory_by_number`); 503 ``runner-unavailable`` too, as
    an import's layer that ran out of memory is refused
    (``imports._out_of_memory``), for an error that ran out of memory
    otherwise (``imports._ran_out_of_memory``: Python's ``MemoryError``,
    Arrow's among them, or GDAL's own), as an allocation past a read's
    address-space cap (``RLIMIT_AS``) raises one, in words that say so
    (:data:`PAST_A_READS_MEMORY`), its ``meta`` marked the same way; 422
    ``unreadable`` with GDAL's words for a raster rasterio could not read;
    else 500 with the error. Its words name no folder of *folders*
    (:func:`without_folders`)."""
    from utk_curio.sandbox.reads.imports import _ran_out_of_memory

    if isinstance(exc, OSError) and exc.errno in CANNOT_OPEN_NOW:
        named = os.path.basename(os.fsdecode(exc.filename)) if isinstance(
            exc.filename, (str, bytes, os.PathLike)) else ""
        refused = not_opened_now(named or "A file of this read", exc)
        return {"status": refused.status, "code": refused.code, "message": without_folders(str(refused), folders),
                "meta": {OUT_OF_MEMORY: True} if out_of_memory_by_number(exc) else None}
    if _ran_out_of_memory(exc):
        return {"status": 503, "code": "runner-unavailable", "message": PAST_A_READS_MEMORY,
                "meta": {OUT_OF_MEMORY: True}}
    words = without_folders(str(exc), folders)
    if type(exc).__module__.split(".")[0] == "rasterio":
        return {"status": 422, "code": "unreadable", "message": f"This raster could not be read: {words}", "meta": None}
    return {"status": 500, "code": type(exc).__name__, "message": words, "meta": None}


def without_folders(words, folders) -> str:
    """*words* with each of *folders* that is an absolute path other than
    ``/``, as given and as its real path, taken out where it starts a
    path, the longest first: a file the words name is named by its name
    alone, as it is with isolation on and off."""
    prefixes = set()
    for place in folders:
        for found in ((str(place), os.path.realpath(place)) if place else ()):
            if os.path.isabs(found) and os.path.dirname(found) != found:
                prefixes.add(os.path.join(found, ""))
    for prefix in sorted(prefixes, key=len, reverse=True):
        words = words.replace(prefix, "")
    return words


def _made(folder, name, media_type) -> dict:
    """The manifest's entry of the file *name* a kind wrote in *folder*."""
    from utk_curio.sandbox.isolation import protocol

    protocol.validate_scratch_filename(name)
    return {"name": name, "size": os.path.getsize(os.path.join(folder, name)), "media_type": media_type}


def run_in_a_child(read_request, folder) -> dict:
    """What a read's child does once confined (``child.main``): rebuild its
    inputs from what the parent staged in *folder*, as a node run's are, run
    its kind, and return the manifest it writes."""
    from utk_curio.sandbox.util.rasters import close_datasets

    specs = read_request.get("inputs") or []
    files = [os.path.join(folder, spec["file"]) for spec in specs if spec.get("kind") == STAGED_FILE]
    values = []
    try:
        for spec in specs:
            values.append(_rebuilt(spec, folder, read_request.get("accounts") or ()))
    except Exception as exc:  # noqa: BLE001 - a value that cannot be read is the read's answer
        close_datasets(values)
        return {"ok": False, "refused": refusal_of(exc, [folder, *map(os.path.dirname, files)])}
    return run_kind(read_request["kind"], values, read_request.get("options") or {}, folder, files)


def _rebuilt(spec, folder, accounts=()):
    """The value of the staged input *spec*: a staged file's path, or what
    ``child.rebuild_input`` makes of an artifact or a node's input; a geo
    table staged with ``rows`` as its first rows (:class:`FirstRows`), read
    no further. A raster opens the files of *accounts*
    (``own_files.own_raster``)."""
    from utk_curio.sandbox.isolation.child import rebuild_input
    from utk_curio.sandbox.util import own_files

    if spec.get("kind") == STAGED_FILE:
        return own_files.own_raster(os.path.join(folder, spec["file"]), accounts, folder)
    if spec.get("kind") == HELD_FILE:
        return os.fdopen(spec["fd"], "rb")
    if spec.get("rows") is not None:
        import pyarrow.parquet as pq

        with pq.ParquetFile(os.path.join(folder, spec["file"])) as parquet_file:
            total = parquet_file.metadata.num_rows
        return FirstRows(rebuild_input(spec, folder), total)
    return rebuild_input(spec, folder, accounts)


#: The input spec of a file staged with the files read beside it.
STAGED_FILE = "staged-file"


# ---------------------------------------------------------------------------
# In this process
# ---------------------------------------------------------------------------

def folder_here(what) -> str:
    """A folder of its own for *what* this process makes, a read or a call of a
    package's tool. Refused 503 ``runner-unavailable`` when it cannot be made,
    as that of one made in a child is (:func:`_read_in_a_child`)."""
    from utk_curio.sandbox.isolation import supervisor
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    try:
        return supervisor.make_scratch_dir(str(_shared_data_dir()))
    except OSError as exc:
        raise ReadRefused(503, "runner-unavailable", f"Could not make a folder for {what}: {exc}") from exc


def _read_here(kind, inputs, options) -> ReadResult:
    """:func:`read` with isolation off: the kind's function in this process,
    on the inputs as this process reads them. An input that cannot be read is
    the read's refusal, as it is in a child (:func:`run_in_a_child`)."""
    from utk_curio.sandbox.isolation import supervisor
    from utk_curio.sandbox.util.rasters import close_datasets

    folder = folder_here("this read")
    files = [item["path"] for item in inputs if "path" in item]
    done = False
    try:
        values, loaded = [], False
        try:
            for index, item in enumerate(inputs):
                try:
                    values.append(_loaded(item, folder, f"in_{index}"))
                except (ReadRefused, KeyError):
                    raise
                except Exception as exc:  # noqa: BLE001 - a value that cannot be read is the read's answer
                    raise ReadRefused(**refusal_of(exc, [folder, *map(os.path.dirname, files)])) from exc
            loaded = True
        finally:
            if not loaded:
                close_datasets(values)
        result = _result(folder, run_kind(kind, values, options, folder, files))
        done = True
        return result
    finally:
        if not done:
            supervisor.cleanup_scratch(folder)


def _loaded(item, folder, slot):
    """The value of the input *item*, the read's *slot*, read in this
    process: an artifact as ``parsers.load_artifact`` reads it, a geo table
    asked for by its first rows as those rows of the whole
    (:class:`FirstRows`), a file as its path, bytes the read was handed as
    the path of the file they are written to in *folder*
    (:func:`_write_bytes_file`), and a node's input as an isolated run's
    child rebuilds it."""
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.isolation.child import rebuild_input
    from utk_curio.sandbox.util.codec import is_geospatial_frame

    if "bytes" in item:
        return os.path.join(folder, _write_bytes_file(item["bytes"], folder, slot))
    if "path" in item:
        if not os.path.exists(item["path"]):
            raise ReadRefused(404, "not-found", f"{os.path.basename(item['path'])} is not there.")
        return item["path"]
    if "fd" in item:
        return _held_value(item["fd"])
    if "artifact" in item:
        value = _artifact_here(item)
        if item.get("rows") is not None and is_geospatial_frame(value):
            return FirstRows(value.head(item["rows"]), len(value))
        return value
    spec = runner._build_input_spec(
        item["node_input"], item["dataType"], folder, item.get("session"), item.get("saved_paths"),
    )
    return rebuild_input(spec, folder)


def _artifact_here(item):
    """The value of the artifact input *item* (:func:`artifact`), read in this
    process: the store's, or its saved output's from its own file, whichever
    *item* asks for first when it has both."""
    from utk_curio.sandbox.util.parsers import load_artifact, load_saved_output

    if item.get("saved_first"):
        with contextlib.suppress(KeyError):  # not there: the store may have it
            return load_saved_output(item["saved"], item["artifact"])
    saved = {item["artifact"]: {"path": item["saved"]}} if item.get("saved") else None
    return load_artifact(item["artifact"], session_id=item.get("session"), saved_paths=saved)


def _write_bytes_file(data, folder, slot) -> str:
    """The name of the file that holds the bytes *data* a read was handed
    (:func:`bytes_file`) as its *slot*, written into the read's own
    *folder*, a name no other file there has. The file is the read's own:
    an error of its write that carries its number refuses the read 503
    (:func:`written_now`)."""
    name = f"{slot}.bytes"
    with written_now("The bytes this read was handed"), open(os.path.join(folder, name), "xb") as handle:
        handle.write(data)
    return name


# ---------------------------------------------------------------------------
# In a child of its own
# ---------------------------------------------------------------------------

def _read_in_a_child(kind, inputs, options, config, identity, accounts=()) -> ReadResult:
    """:func:`read` with isolation on, its child switched to *identity*
    (:func:`_child_identity`), the system account of the account it is made
    for where each account runs as one of its own, else None, and told the
    *accounts* whose files it opens (``own_files.accounts_of``). A read whose
    folder or process cannot be made, whose process the sandbox could not
    confine (the death :data:`READ_DEATH_WORDS` calls ``refused``) or could
    not write its result (:data:`RESULT_NOT_WRITTEN_WORDS`), or whose result
    cannot be opened now (:func:`read_result`), is refused 503
    ``runner-unavailable`` in words that say why: it cannot be made now, and
    asking again later can make it."""
    from utk_curio.sandbox.isolation import protocol, runner, supervisor
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    try:
        folder = supervisor.make_scratch_dir(
            str(_shared_data_dir()),
            exec_uid=identity["uid"] if identity is not None else config.exec_uid,
            exec_gid=identity["gid"] if identity is not None else None,
        )
    except OSError as exc:
        raise ReadRefused(503, "runner-unavailable", f"Could not make a folder for this read: {exc}") from exc
    done = False
    try:
        specs, names = _staged(inputs, folder)
        if names:
            options = {**options, "names": names}
        limits = runner.read_limits(config, kind)
        # The child runs in the launch folder, as a node run and an
        # in-process read do, so a path a raster names from there reads the
        # same file.
        request = protocol.build_read_request(
            kind=kind, inputs=specs, options=options, scratch_dir=folder,
            work_dir=os.environ.get("CURIO_LAUNCH_CWD") or None,
            limits=limits, wall_timeout=runner.read_timeout(config, kind), accounts=accounts,
        )
        if identity is not None:
            request["identity"] = identity
        try:
            died = runner.execute_read(request, config=config, descriptors=_descriptors(inputs))
        except supervisor.IsolatedExecutionError as exc:
            raise ReadRefused(
                503, "runner-unavailable", f"This read could not be made in a process of its own: {exc}",
            ) from exc
        if died in (READ_DEATH_WORDS["refused"], RESULT_NOT_WRITTEN_WORDS):
            raise ReadRefused(503, "runner-unavailable", died)
        if died is not None:
            raise ReadStopped(died, getattr(died, "reason", None))
        result = _result(folder, read_result(folder))
        result.names = names
        done = True
        return result
    finally:
        if not done:
            supervisor.cleanup_scratch(folder)


def _staged(inputs, folder):
    """``(specs, names)``: each input staged into *folder* as a node run's
    are, bytes the read was handed as the file they are written to
    (:func:`_write_bytes_file`), and the name of each stored raster by the
    file staged for it. A geo table asked for by its first rows is staged
    whole, and its spec says how many its child reads (:func:`_rebuilt`). A
    file named by its path that cannot be opened now, or whose folder or
    copy here cannot be made, refuses the read 503 ``runner-unavailable``
    (``staging.stage_dataset_paths``); one that is not there, or that cannot
    be staged for any other reason, 404."""
    from pathlib import Path

    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.util import staging

    names = {}
    files = {f"in_{index}": item["path"] for index, item in enumerate(inputs) if "path" in item}
    alone = {f"in_{index}" for index, item in enumerate(inputs) if item.get("alone")}
    staged_files = staging.stage_dataset_paths(files, folder, for_a_read=True, alone=alone) if files else {}
    specs = []
    for index, item in enumerate(inputs):
        slot = f"in_{index}"
        if "bytes" in item:
            specs.append({"kind": STAGED_FILE, "file": _write_bytes_file(item["bytes"], folder, slot)})
        elif "path" in item:
            if slot not in staged_files:
                raise ReadRefused(404, "not-found", f"{Path(item['path']).name} is not there.")
            specs.append({"kind": STAGED_FILE, "file": staged_files[slot]})
        elif "artifact" in item:
            spec = _staged_artifact(item, folder, slot, names)
            if item.get("rows") is not None and spec.get("kind") == "geodataframe":
                spec = {**spec, "rows": int(item["rows"])}
            specs.append(spec)
        elif "fd" in item:
            specs.append(_held_spec(inputs, index))
        else:
            specs.append(runner._build_input_spec(
                item["node_input"], item["dataType"], folder, item.get("session"), item.get("saved_paths"),
                names=names,
            ))
    return specs, names


def _staged_artifact(item, folder, slot, names):
    """The input spec of the artifact input *item*, staged into *folder* as
    the read's *slot*, its rasters named in *names*: from the store, or from
    its saved output's own file, as :func:`_artifact_here` reads one."""
    from utk_curio.sandbox.util import staging

    saved = _saved_output(item)
    if saved and item.get("saved_first"):
        # Under names of its own: a file it staged before it failed is a link
        # to the saved one, which the store's copy must not be written over.
        found = {}
        with contextlib.suppress(KeyError, OSError, ValueError):  # not there: the store may have it
            spec = staging.stage_saved_output(
                saved[item["artifact"]], folder, name=item["artifact"], slot=f"{slot}_saved", names=found,
            )
            names.update(found)
            return spec
    return staging.stage_input(
        item["artifact"], folder, session_id=item.get("session"), slot=slot,
        saved_paths=saved, read_as=None, names=names,
    )


def _saved_output(item):
    """The saved output an artifact input names, as staging takes it: its
    file, and the kind its first bytes and its name say it holds, as
    ``parsers.load_saved_output`` tells one (``parsers.saved_output_kind``)."""
    from pathlib import Path

    from utk_curio.sandbox.util.parsers import saved_output_kind

    if not item.get("saved"):
        return None
    try:
        path = Path(item["saved"]).resolve()
    except (OSError, ValueError):
        return None
    return {item["artifact"]: {"path": str(path), "dataType": saved_output_kind(path)}}


#: What a read whose child died answers, by the branch a node run's death
#: takes (``supervisor.NODE_DEATH_WORDS``), filled as a node run's words are
#: (``supervisor.describe_death``): :class:`ReadStopped`, but for ``refused``,
#: a child the sandbox could not confine, whose read is refused 503
#: ``runner-unavailable`` in its words (:func:`_read_in_a_child`).
READ_DEATH_WORDS = {
    "timeout": "This read was stopped after {wall_timeout} s.",
    "budget": "This read used more than its memory budget of {memory_mb} MB, so it was stopped.{peak}",
    "oom": (
        "This read was stopped by the operating system. The usual cause is going "
        "over its memory budget of {memory_mb} MB."
    ),
    "cpu": "This read used up its CPU allowance of {cpu_seconds} s.",
    "signal": "This read ended with signal {signal_number}.",
    "refused": (
        "The sandbox could not confine this read, so it did not make it. Check the sandbox "
        "log for the failing step."
    ),
    "exit": "This read ended with status {exit_code} without a result.",
    "unknown": "This read ended without a result.",
}

#: What a read whose child could not write its result answers
#: (``child.RESULT_NOT_WRITTEN``, ``runner.execute_read``): refused 503
#: ``runner-unavailable`` (:func:`_read_in_a_child`), since the result is the
#: read's own, and asking again later can make it.
RESULT_NOT_WRITTEN_WORDS = "This read's result could not be written now."


# ---------------------------------------------------------------------------
# Files a read takes open
# ---------------------------------------------------------------------------

#: The most files one read takes open (:func:`held_file`): a batch of a
#: collection's files (``collection.probe``), sent with the read's request
#: (``zygote.MAX_DESCRIPTORS``).
MAX_HELD_FILES = 64

#: The input spec of a file a read takes open: its place among the
#: descriptors sent with the read's request, which its child turns into the
#: number it holds that descriptor at (``child._take_descriptors``), and its
#: name.
HELD_FILE = "held-file"


def held_file(path, beneath) -> dict:
    """An input: the file at *path*, which the read takes open, opened once
    below the folder *beneath* without following a link (:func:`open_held`)
    and handed to the read's process, which reads it as a file open to read.
    *beneath* is a folder node code cannot change, nor any folder on its way
    from the top folder (``exec_folders.why_open_to``): ``exec-scratch`` for
    a file in an account's media folder, never the account's own folder."""
    return {"held": str(path), "beneath": str(beneath)}


def open_held(path, beneath, *, account=None) -> int:
    """A descriptor of the file *path*, to read, opened below the folder
    *beneath* by descriptor (``isolation/exec_folders``): where node code
    runs confined, *beneath*'s way from the top folder must be closed to the
    execution account and to every account's system account
    (``exec_folders.open_base``), each folder below it is reached by its
    plain name without following a link, and the file must be a regular
    file that has a single name, or is a fixed copy, or is owned by
    *account*, the uid of the system account the read is made for where each
    account runs as one of its own (:func:`_child_identity`), else by the
    execution account (``Folder.open_fd``). Raises :class:`ReadRefused`: 403
    for a path that is not below *beneath*, 404 for a file that is not
    there, 503 ``runner-unavailable`` for one that cannot be opened now
    (:data:`CANNOT_OPEN_NOW`: out of open files among the reasons), which
    says nothing of the file, and 422 ``unreadable`` for anything else."""
    from utk_curio.sandbox.isolation import exec_folders

    names = _names_below(str(path), str(beneath))
    try:
        with exec_folders.open_base(str(beneath), account=exec_folders.confined_uid()) as base:
            with base.reach(names[:-1]) as folder:
                if account is not None:
                    # The way there is checked against the execution account
                    # above; the file, against the account it is read for.
                    folder.account = account
                return folder.open_fd(names[-1])
    except FileNotFoundError:
        raise ReadRefused(404, "not-found", f"{names[-1]} is not there.") from None
    except (exec_folders.LinkRefused, exec_folders.NotARegularFile):
        raise ReadRefused(
            422, "unreadable",
            f"{names[-1]} was not read: it is a link, is reached through one, is not a regular file, "
            "or lies in a folder node code may change.",
        ) from None
    except OSError as exc:
        if exc.errno in CANNOT_OPEN_NOW:
            # This server's own open of the file it hands the read: an ENOMEM
            # here is its passing state, not the file's, so it stays a plain
            # 503, not marked as out of memory (:func:`refusal_of`), which a
            # count would keep as a lasting "no count" (``file_meta.counted``).
            raise not_opened_now(names[-1], exc) from None
        raise ReadRefused(422, "unreadable", f"{names[-1]} could not be opened: {exc.strerror or exc}") from None


def _names_below(path, beneath) -> list:
    """The names, one below the other, that lead from the folder *beneath*,
    an absolute path, to *path*, each a plain name
    (``exec_folders.plain_name``). Raises :class:`ReadRefused`, 403, for a
    path that is not below *beneath*."""
    from utk_curio.sandbox.isolation import exec_folders

    top = beneath.rstrip(os.sep) + os.sep
    names = path[len(top):].split(os.sep) if os.path.isabs(beneath) and path.startswith(top) else [""]
    try:
        return [exec_folders.plain_name(name) for name in names]
    except exec_folders.LinkRefused:
        raise ReadRefused(
            403, "outside-its-folder", f"{os.path.basename(path) or path} is not below the folder it is read from.",
        ) from None


@contextlib.contextmanager
def _held_open(item, account=None):
    """The descriptor of the file *item* names (:func:`held_file`), taken
    open once (:func:`open_held`), checked against *account*, and closed
    when the block ends, however it ends."""
    fd = open_held(item["held"], item["beneath"], account=account)
    try:
        yield fd
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


@contextlib.contextmanager
def _handed(inputs, *, account=None):
    """*inputs*, each file a read takes open (:func:`held_file`) opened once
    here (:func:`_held_open`), for either way of making the read, as
    ``{"fd", "name"}``, each checked against *account*, the uid of the
    system account the read is made for (:func:`open_held`). Its descriptor
    is closed when the read ends, and each one opened before a file that
    cannot be is closed then (``test_media_reads_in_children.py``'s
    ``test_the_files_a_read_takes_open_are_closed_when_it_ends_or_one_is_refused``).
    More than :data:`MAX_HELD_FILES` of them is refused, 400, before any is
    opened."""
    if sum(1 for item in inputs if "held" in item) > MAX_HELD_FILES:
        raise ReadRefused(400, "too-many-files", f"A read takes at most {MAX_HELD_FILES} files open.")
    with _handed_from(inputs, account) as handed:
        yield handed


@contextlib.contextmanager
def _handed_from(inputs, account=None):
    """*inputs* as :func:`_handed` gives them, in their order: those before
    the first file a read takes open as they are, then that file's
    descriptor, taken open in a ``with`` block of its own
    (:func:`_held_open`) and checked against *account*, and the rest of
    *inputs* handed the same way inside that block, so each descriptor is
    closed when its block ends, however it ends. The blocks nest as deep as
    the files *inputs* take open, at most :data:`MAX_HELD_FILES`."""
    first = next((index for index, item in enumerate(inputs) if "held" in item), len(inputs))
    if first == len(inputs):
        yield list(inputs)
    else:
        with _held_open(inputs[first], account) as fd:
            with _handed_from(inputs[first + 1:], account) as later:
                yield [*inputs[:first], {"fd": fd, "name": os.path.basename(inputs[first]["held"])}, *later]


def _held_value(fd):
    """The file the descriptor *fd* holds, as a file open to read in this
    process, which leaves the descriptor to :func:`_handed` to close."""
    return os.fdopen(fd, "rb", closefd=False)


def _descriptors(inputs) -> list:
    """The descriptor of each file *inputs* holds open, in their order: what
    the read's request is sent with (``runner.execute_read``)."""
    return [item["fd"] for item in inputs if "fd" in item]


def _held_spec(inputs, index) -> dict:
    """The spec of the file *inputs* holds open at *index*: its place among
    the descriptors sent with the read (:func:`_descriptors`), and its
    name."""
    place = sum(1 for item in inputs[:index] if "fd" in item)
    return {"kind": HELD_FILE, "held": place, "name": inputs[index]["name"]}

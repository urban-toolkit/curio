"""The environment of every process node code runs in: what it starts with
(:data:`NODE_CODE_ENVIRONMENT`), what it may not hold
(:data:`NOT_FOR_NODE_CODE` and ``llm_endpoint.BACKEND_ONLY_VARIABLES``), and
the folder node code's own DuckDB spills in (:func:`duckdb_spills_in`).

Shared by the launcher (``cli/services.py``), which starts the sandbox server
with :data:`NODE_CODE_ENVIRONMENT`, and the sandbox, whose server sets it in
its own environment as it starts when run as its entry point (``python -m``,
by the launcher or by hand; ``sandbox/server.py``), and which starts the
zygote, whose environment every isolated child inherits, and each JavaScript
run's Node in the environment :func:`for_node_code` makes of its own.

DuckDB spills what its memory cannot hold into files of a folder: by default
``.tmp`` in the working folder for a database in memory and the module's
default connection, and ``<file>.tmp`` beside a file database. That is a
folder the runs of one process share, where two spills at once failed or
crashed (measured on macOS, DuckDB 1.5.3), and one the account an isolated
run is made as may not write, where a spill failed. No variable of the
environment moves it. So each DuckDB database node code opens spills in a
folder of its own, named for the database, unless the code names one
itself: under isolation in the run's scratch directory, which the child
names before node code runs (``isolation/child.py``), and with isolation off
in the folder that holds the runs' scratch folders, which outlives every run
(``app/worker.py``), so a database that lives from one run to the next, as
the module's default connection does with its tables, keeps its folder.
DuckDB makes the folder at the database's first spill and removes it when
the database closes. A process that ends with a database open, as the
sandbox does when it stops, leaves the folder: with isolation off, the
sandbox's next start removes each folder a process that ended left
(:func:`spill_folder_left_behind`, ``isolation/account_folders.py``). Node
code's working folder is unchanged. A JavaScript node's DuckDB runs in
WebAssembly, which never spills to a folder.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import itertools
import os
import re
import sys
import threading
from typing import Mapping

from utk_curio.common.llm_endpoint import BACKEND_ONLY_VARIABLES

#: What the sandbox server holds and node code may not: the token every
#: sandbox route asks for. With it, node code could call the sandbox as the
#: backend does, and ``/exec`` stages any absolute path it is sent.
NOT_FOR_NODE_CODE = ("CURIO_SANDBOX_TOKEN",)

#: What every process node code runs in starts with, whatever the environment
#: it starts from held: the sandbox server, which the launcher starts with it
#: (``cli/services.py``) and which sets it as it starts, started by hand too
#: (``sandbox/server.py``), and through :func:`for_node_code` the zygote, which
#: every isolated child inherits its environment from, and a JavaScript run's
#: Node. Not a setting.
#:
#: ``USE_HUB_KERNELS=NO``: Transformers loads a model with no kernels fetched
#: from the Hugging Face Hub. From 5.25 it kernelizes a model as it loads it
#: unless this says not to: for a model on a GPU it fetches compiled kernels
#: from the Hub, such as ``kernels-community/activation`` for a GELU, and runs
#: them, which fails with no internet access and runs code Curio never
#: checked. With it off the model keeps Transformers' own layers. 5.25 and
#: later read it at each load and before each kernel they look up by name,
#: earlier versions once, as Transformers is imported. It does not reach the
#: few lookups that fetch a kernel without asking it, such as SAM 3's video
#: model's for cv-utils. Node code that wants the Hub's kernels sets it to
#: ``YES`` before it loads a model. With isolation off the sandbox puts the
#: variable back after the run, though a kernel Transformers looked up by name
#: meanwhile stays loaded for the nodes after it; an isolated node, which has
#: no network, cannot fetch one.
NODE_CODE_ENVIRONMENT = {"USE_HUB_KERNELS": "NO"}


def for_node_code(environ: Mapping[str, str]) -> dict:
    """*environ* without :data:`BACKEND_ONLY_VARIABLES` or
    :data:`NOT_FOR_NODE_CODE`, and with :data:`NODE_CODE_ENVIRONMENT`, for a
    process node code runs in: the zygote, which every isolated child
    inherits its environment from (``sandbox/isolation/lifecycle.py``), and a
    JavaScript run's Node (``sandbox/util/node_runtime.py``)."""
    withheld = (*BACKEND_ONLY_VARIABLES, *NOT_FOR_NODE_CODE)
    kept = {name: value for name, value in environ.items() if name not in withheld}
    return {**kept, **NODE_CODE_ENVIRONMENT}


#: The start of the name of the folder each DuckDB database node code opens
#: spills in, in the folder :func:`duckdb_spills_in` names:
#: ``node-duckdb-<pid>-<mark>-<n>`` for one in memory, numbered as they
#: open, the module's default connection among them, and
#: ``node-duckdb-<pid>-<mark>-`` and 16 hex digits of the SHA-256 of its
#: absolute path for a file, as DuckDB resolves it (:func:`_as_duckdb_resolves`),
#: or of its name for a named database in memory, so two connections to one
#: database, in one run or in two, name one folder. ``<pid>`` is the id of
#: the process that names it and ``<mark>`` 8 random hex digits drawn once in
#: a process and kept by the processes it forks, so two processes of one id,
#: as an id comes again after a restart, name two folders; the zygote's
#: children carry its mark and are told apart by their ids. One folder for
#: each database, as two databases spilling in one folder at once crashed
#: (measured on macOS, DuckDB 1.5.3). DuckDB makes it at the database's
#: first spill and removes it when the database closes.
NODE_SPILL_FOLDER = "node-duckdb-"

#: The rest of a folder's name :data:`NODE_SPILL_FOLDER` describes, after
#: that prefix, read back: the id of the process that named it, its mark,
#: and the part named for the database.
_SPILL_FOLDER_NAME = re.compile(r"([1-9][0-9]*)-([0-9a-f]{8})-([0-9]+|[0-9a-f]{16})")

#: DuckDB's module functions that build an expression or read no database,
#: and ``close``, which closes the default connection: looking one up opens
#: no default connection (:class:`_NodeDuckDB`).
OPENS_NO_DEFAULT = frozenset({
    "CaseExpression", "CoalesceOperator", "ColumnExpression", "ConstantExpression", "DefaultExpression",
    "FunctionExpression", "LambdaExpression", "SQLExpression", "StarExpression", "build_info", "close", "coalesce",
    "col", "count_all", "dense_rank", "first_value", "fn", "lag", "last_value", "lead", "lit", "ntile", "rank",
    "row_number", "sql_expr", "star", "tokenize", "version", "when",
})

#: DuckDB's ``connect``'s arguments, in their order.
_CONNECT_ARGUMENTS = ("database", "read_only", "config")

#: Where DuckDB spills by default, as its ``temp_directory`` says it:
#: ``.tmp`` under the working folder.
WHERE_DUCKDB_SPILLS = ".tmp"


class _NodeDuckDB:
    """DuckDB as node code finds it in this process (:func:`duckdb_spills_in`).

    Its ``connect`` adds ``temp_directory``, a folder named for the database
    in :attr:`folder` (:meth:`folder_of`), to a connection's configuration
    that names none, and its ``set_default_connection`` keeps the connection
    the code makes the module's default as it is. Each other function of the
    module that reaches the default connection, ``sql``, ``query`` and
    ``execute`` among them, is DuckDB's own, found through the module's
    ``__getattr__``, which first gives the default connection a folder of its
    own (:meth:`give_the_default_a_folder`): so it is called from node code's
    own line, and finds the frames named in its query in node code's
    variables, as DuckDB looks for them in the frame it is called from. With
    :attr:`folder` None every call is DuckDB's own.

    Nothing here closes or replaces a connection: each database keeps the
    folder it was given for as long as it is open, in a folder that outlives
    runs where one process runs several, as the sandbox's does with isolation
    off. So the default connection, which lives from run to run there with
    its tables, and a connection a library keeps from one run to the next,
    spill in the same folder in every run.
    """

    def __init__(self, duckdb):
        #: The folder that each database opened from now on spills in a folder of its own in, while a run runs;
        #: None: where DuckDB spills.
        self.folder = None
        self.numbers = itertools.count(1)
        #: Random hex digits drawn once, as this is made, and kept by the processes forked after, beside the id of
        #: the process in each folder's name (NODE_SPILL_FOLDER).
        self.mark = os.urandom(4).hex()
        #: The module's default connection as this last found it: one it gave a folder, one DuckDB kept, or one the
        #: code set.
        self.default = None
        self.lock = threading.RLock()
        self.duckdbs_connect = duckdb.connect
        self.duckdbs_default_connection = duckdb.default_connection
        self.duckdbs_set_default_connection = duckdb.set_default_connection

    def folder_of(self, folder, database):
        """The folder in *folder* that the database ``connect`` is given as
        *database* spills in, named for the database and for this process
        (:data:`NODE_SPILL_FOLDER`): a file for its path as DuckDB resolves
        it (:func:`_as_duckdb_resolves`), so the spellings DuckDB takes for
        one database name one folder."""
        if database is None or (isinstance(database, str) and database in ("", ":memory:")):
            name = str(next(self.numbers))
        else:
            text = os.fsdecode(os.fspath(database)) if isinstance(database, (str, os.PathLike)) else repr(database)
            key = text if text.startswith(":memory:") else _as_duckdb_resolves(text)
            name = hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:16]
        return os.path.join(folder, f"{NODE_SPILL_FOLDER}{os.getpid()}-{self.mark}-{name}")

    def connect(self, *args, **kwargs):
        """DuckDB's ``connect``, its database given a folder of its own to
        spill in (:meth:`folder_of`) when its configuration names none.
        Arguments it cannot read as ``connect``'s, and a configuration that
        is not a dict of names, which DuckDB refuses, go to DuckDB as they
        are."""
        folder = self.folder
        if folder is None or len(args) > len(_CONNECT_ARGUMENTS):
            return self.duckdbs_connect(*args, **kwargs)
        given = dict(zip(_CONNECT_ARGUMENTS, args))
        if given.keys() & kwargs.keys():
            return self.duckdbs_connect(*args, **kwargs)
        given.update(kwargs)
        database = given.get("database", ":memory:")
        if isinstance(database, str) and database == ":default:":
            self.give_the_default_a_folder()
            return self.duckdbs_connect(*args, **kwargs)
        config = given.get("config", {})
        if (
            not isinstance(config, dict)
            or not all(isinstance(key, str) for key in config)
            or any(key.lower() == "temp_directory" for key in config)
        ):
            return self.duckdbs_connect(*args, **kwargs)
        config = {**config, "temp_directory": self.folder_of(folder, database)}
        if len(args) == len(_CONNECT_ARGUMENTS):
            return self.duckdbs_connect(*args[:-1], config, **kwargs)
        return self.duckdbs_connect(*args, **{**kwargs, "config": config})

    def give_the_default_a_folder(self):
        """Have the module's default connection spill in a folder of its own
        in :attr:`folder` (:meth:`folder_of`), unless this found it already:
        one it gave a folder, one DuckDB kept, or one the code set. The
        connection stays the one DuckDB holds, opened by DuckDB when none is
        open, as after the code closes the default, with its tables: its
        folder is set through a cursor of its own (:meth:`move`), and only
        while its ``temp_directory`` is still where DuckDB spills, so a
        folder the code named is kept. Where DuckDB refuses the move, as it
        does for a database that spilled already or whose configuration the
        code locked, the default spills where DuckDB spills."""
        with self.lock:
            folder = self.folder
            if folder is None:
                return
            default = self.duckdbs_default_connection()
            if default is self.default:
                return
            self.default = default
            try:
                if self.its_folder(default) == WHERE_DUCKDB_SPILLS:
                    self.move(default, self.folder_of(folder, ":memory:"))
            except Exception:  # noqa: BLE001
                # DuckDB refuses the move once the database spilled, or once
                # the code locked its configuration: the default spills where
                # DuckDB spills.
                return

    def set_default_connection(self, connection, *args, **kwargs):
        """DuckDB's ``set_default_connection``, the connection kept as the
        code made it: it spills in the folder its configuration names, one
        of its own when :meth:`connect` opened it while a run ran."""
        with self.lock:
            answer = self.duckdbs_set_default_connection(connection, *args, **kwargs)
            self.default = connection
            return answer

    @staticmethod
    def its_folder(connection):
        """The folder *connection*'s database spills in, read through a
        cursor of its own, so no result the code has yet to fetch is lost."""
        cursor = connection.cursor()
        try:
            return cursor.execute("SELECT current_setting('temp_directory')").fetchone()[0]
        finally:
            cursor.close()

    @staticmethod
    def move(connection, folder):
        """Have *connection*'s database spill in *folder* from now on, through
        a cursor of its own, so no result the code has yet to fetch is lost.
        DuckDB refuses it once the database spilled, and once the code locked
        its configuration (``lock_configuration``)."""
        cursor = connection.cursor()
        try:
            cursor.execute("SET temp_directory = '" + folder.replace("'", "''") + "'")
        finally:
            cursor.close()


def _as_duckdb_resolves(path):
    """*path*, a file database's, as DuckDB resolves it when the database
    opens, which is how it finds a database open already. A leading ``~``
    is replaced by the value ``HOME`` holds then, ``USERPROFILE`` on
    Windows, or by nothing when it is unset: DuckDB reads no account's name
    after it, so ``~other/x`` is that value followed by ``other/x``, where
    ``os.path.expanduser`` reads another account's home; the
    ``home_directory`` a connection's configuration names takes no part in
    it, and a ``~`` anywhere else stays. The path is then made absolute and
    normal as it is written, so ``.``, ``..`` and runs of slashes go, a
    leading ``//`` among them, and ``a/b/..`` is ``a`` even where ``b`` is a
    link; then each link left in it is followed. So ``//a/x``, ``/a//x``,
    ``/a/./x``, ``/a/b/../x`` and a path through a link to ``/a`` all name
    ``/a/x``, while a name the file was given with ``os.link`` names another
    database (measured on macOS, DuckDB 2.0.1). On Windows, where two
    leading slashes or backslashes name a computer of the network, the path
    is only made absolute."""
    if path.startswith("~"):
        path = os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", "") + path[1:]
    path = os.path.abspath(path)
    if os.name == "nt":
        return path
    try:
        # abspath keeps POSIX's leading "//", which realpath reads as "/".
        return os.path.realpath(path)
    except (OSError, ValueError):
        # A link it cannot read, or a name no file can have: the path as it
        # is written, which DuckDB opens or refuses.
        return path


def _in_its_stead(function, method):
    """*method*, named and documented as DuckDB's *function*."""

    @functools.wraps(function)
    def in_its_stead(*args, **kwargs):
        return method(*args, **kwargs)

    return in_its_stead


def _install(duckdb):
    """Make the DuckDB module *duckdb* node code's (:class:`_NodeDuckDB`):
    ``connect`` and ``set_default_connection`` replaced, and each other
    function that reaches the default connection taken out of the module's
    names into its ``__getattr__``, which ``dir`` still lists."""
    node_duckdb = _NodeDuckDB(duckdb)
    names = vars(duckdb)
    replaced, found_on_lookup = {}, {}
    for name, value in names.items():
        if name.startswith("_") or name in OPENS_NO_DEFAULT or isinstance(value, type) or not callable(value):
            continue
        if name in ("connect", "set_default_connection"):
            replaced[name] = _in_its_stead(value, getattr(node_duckdb, name))
        else:
            found_on_lookup[name] = value
    modules_own = names.get("__getattr__")
    added = {"__getattr__", "__dir__"} - set(names)

    def __getattr__(name):
        function = found_on_lookup.get(name)
        if function is None:
            if modules_own is not None:
                return modules_own(name)
            raise AttributeError(f"module 'duckdb' has no attribute {name!r}")
        node_duckdb.give_the_default_a_folder()
        return function

    def __dir__():
        return sorted(({*names} - added) | set(found_on_lookup))

    names.update(replaced, __getattr__=__getattr__, __dir__=__dir__)
    for name in found_on_lookup:
        del names[name]
    return node_duckdb


_NODE_DUCKDB = None
_INSTALLING = threading.Lock()


def _node_duckdb():
    """This process's :class:`_NodeDuckDB`, installed once; None without
    DuckDB, or with one it cannot be installed on, which then spills where
    DuckDB spills, as a line says in the process's own error output
    (``sys.__stderr__``), the sandbox's log, never in a run's output, with
    isolation on or off."""
    global _NODE_DUCKDB
    with _INSTALLING:
        if _NODE_DUCKDB is None:
            try:
                import duckdb
            except ImportError:
                # No DuckDB in this process: nothing of node code's spills.
                _NODE_DUCKDB = False
            else:
                try:
                    _NODE_DUCKDB = _install(duckdb)
                except Exception as error:  # noqa: BLE001 - a run with DuckDB as it is, not a failed start
                    print(f"[sandbox] node code's DuckDB spills where DuckDB spills: {error!r}",
                          file=sys.__stderr__, flush=True)
                    _NODE_DUCKDB = False
        return _NODE_DUCKDB or None


def ready_node_duckdb():
    """Make DuckDB node code's in this process (:func:`duckdb_spills_in`),
    spilling where DuckDB spills until a folder is named. Opens no database
    and starts no thread, so the zygote does it before its first fork and no
    child pays for it."""
    _node_duckdb()


def duckdb_spills_in(folder):
    """From now on in this process, each DuckDB database node code opens
    with no ``temp_directory`` of its own spills in a folder of its own in
    *folder*, named for the database (:data:`NODE_SPILL_FOLDER`), which
    DuckDB makes at the database's first spill and removes when the
    database closes: ``duckdb.connect()``, with any database, and the
    module's default connection, which ``duckdb.sql``, ``duckdb.query``,
    ``duckdb.execute`` and the module's other functions reach, given its
    folder when the first of them is looked up
    (``_NodeDuckDB.give_the_default_a_folder``). *folder* outlives each
    database that may spill in it: with isolation off the folder that holds
    the runs' scratch folders (``app/worker.py``), under isolation the run's
    scratch directory, whose process ends with the run
    (``isolation/child.py``). A configuration that names ``temp_directory``
    keeps it, and so does a default connection whose folder the code named
    with ``SET``. *folder* None: the run ended, and each database opened from
    now on spills where DuckDB spills; one open already keeps its folder.
    Nothing without DuckDB."""
    node_duckdb = _node_duckdb()
    if node_duckdb is None:
        return
    with node_duckdb.lock:
        node_duckdb.folder = None if folder is None else os.fspath(folder)


@contextlib.contextmanager
def duckdb_spilling_in(folder):
    """:func:`duckdb_spills_in` *folder* while the block runs, a run's code,
    then where DuckDB spills again, the run ended."""
    duckdb_spills_in(folder)
    try:
        yield
    finally:
        duckdb_spills_in(None)


def spill_folder_left_behind(name) -> bool:
    """Whether *name*, an entry of the folder :func:`duckdb_spills_in`
    names, is a database's folder (:data:`NODE_SPILL_FOLDER`) that a process
    which ended named, with the database still open: one of this process's
    id but another mark, which an earlier process of the same id named, or
    one of an id no running process has. The process that named it is told
    by its id and its mark together, as a process often has the same id at
    each start, under Docker among others. A folder of this process's id
    and mark is its own, and one of another running process's id may be
    that process's, in which its database still spills: neither is one, as
    a folder taken from an open database fails its next spill. Nor is a
    name of any other shape. The ids are those this process sees: a folder
    a process of another process namespace named, such as a Docker stack's
    while this process runs outside it, cannot be told by its id."""
    if not name.startswith(NODE_SPILL_FOLDER):
        return False
    found = _SPILL_FOLDER_NAME.fullmatch(name, len(NODE_SPILL_FOLDER))
    if found is None:
        return False
    pid, mark = int(found.group(1)), found.group(2)
    if pid == os.getpid():
        own = _NODE_DUCKDB
        return not own or own.mark != mark
    return not _running(pid)


def _running(pid) -> bool:
    """Whether a process of the id *pid* runs, as far as this process can
    tell, asked of psutil on every platform, so a test on Linux runs the code
    Windows runs (``psutil.pid_exists``; on Windows ``os.kill`` with signal 0
    would send CTRL_C_EVENT). One this process may not signal counts, and so
    do the id 0, which on Linux names no process to psutil but this one's
    process group to ``os.kill``, and on Windows the system's idle process,
    an id too large to be a process's, and any id psutil cannot answer for,
    or without psutil."""
    if pid == 0:
        return True
    try:
        import psutil
    except ImportError:
        return True  # nothing to ask: taken as running
    try:
        return psutil.pid_exists(pid)
    except (psutil.Error, OSError, OverflowError, ValueError):
        return True  # no answer: taken as running

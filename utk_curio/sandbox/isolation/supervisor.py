"""Parent side of isolated execution: stage, dispatch, time out, persist.

The dispatch half needs Linux (AF_UNIX, killpg). It is exercised by
``sandbox/tests/test_isolation_linux.py``, which runs in the ``unit`` CI job
(its sandbox half) and nowhere else.

This module keeps every privilege the child must not have. It owns the DuckDB
connection, resolves artifacts under session scoping, and decides what a
child's claimed output is allowed to become. The child gets a scratch directory
and nothing else.

The timeout is the part worth reading twice, and it is enforced by the *zygote*,
not here. Two reasons:

- ``proc.kill()`` on the child alone is not enough. Node code can spawn
  processes and those outlive it, so the child calls ``setsid`` and the whole
  process group is killed. The seccomp filter, where it is installed, keeps
  every process node code starts in that group.
- The killer has to be the child's parent. While the zygote holds an unreaped
  child, that pid cannot be recycled, so the signal is guaranteed to reach the
  intended process. This module used to ``killpg`` a pid it did not own, which
  races pid reuse; inside a container that could have signalled the backend or
  the zygote itself. Its one kill now is the process group of a run whose
  zygote died mid-run, at once (``ZygoteClient.run`` says why no other process
  can be hit).
"""

import contextlib
import json
import os
import re
import shutil
import signal
import socket
import sys

from utk_curio import shipped
from utk_curio.sandbox import run_place
from utk_curio.sandbox.isolation import exec_folders, protocol
from utk_curio.sandbox.isolation.child import RESULT_FILENAME
from utk_curio.sandbox.util import output_files

# Scratch directories sit BESIDE the shared data dir, not inside it.
#
# Same filesystem either way, which is what lets input staging use a hardlink
# and output persistence use a rename instead of a copy. But inside the store,
# the store itself had to stay traversable by node code for a child to
# reach its own scratch directory -- and a directory the child can traverse is
# one where an artifact whose name it can guess is one open() away. Beside the
# store, `.curio/data` can be 0700 with nothing to reach through it.
#
# That is also what makes hardlinking safe where a child runs as a system
# account of its own. A hardlink
# shares its source's inode, so the staged copy cannot have permissions of its
# own: whatever the child may read here, it may read at the source. Access is
# denied by the *path* instead -- the store is unreachable, the scratch
# directory is the child's own -- which is a property of the directories, not
# of the file. See hardening.HARDLINK_SOURCES.
def scratch_root(shared_data_dir):
    """The directory holding every execution's scratch directory
    (``exec_folders.scratch_base``)."""
    return exec_folders.scratch_base(shared_data_dir)

DEFAULT_LIMITS = {
    "memory_mb": 4096,
    # Under the backend's 600s SANDBOX_EXEC_TIMEOUT so the node fails with a
    # real message rather than the browser giving up first.
    "cpu_seconds": 300,
    "nproc": 256,
    "fsize_mb": 8192,
    "nofile": 1024,
}

# The lowest ``--exec-memory-mb`` the launcher will accept, below which it
# clamps and says so.
#
# Not a recommendation - it is the point where the budget stops being able to
# carry what is spent against it. ``codec`` derives DuckDB's memory_limit as
# half the budget and will not go below its own 32MB floor, so under 64MB the
# writer starts claiming most of the child's address space, which is what #334
# was. A host too small for this wants fewer concurrent nodes
# (``--exec-parallelism``), not a smaller budget each.
#
# ``test_codec.py::TestParquetWriterFootprint`` pins the relation to codec's
# two constants so lowering either cannot silently invalidate this.
MIN_EXEC_MEMORY_MB = 64

# Wall-clock allowance. Separate from cpu_seconds because a node that blocks on
# I/O burns no CPU and would otherwise hang until the backend's own deadline.
DEFAULT_WALL_TIMEOUT_SECONDS = 300

# How long past the child's own deadline the parent waits before deciding
# the zygote itself has stopped responding. Only a liveness backstop: the
# zygote enforces the real deadline, so this should never fire.
_BACKSTOP_GRACE_SECONDS = 30

# Windows has neither SIGKILL nor SIGXCPU. Only the POSIX paths in this module
# ever send a signal, but describe_child_death is a pure function that the
# Windows unit suite exercises, so looking these up eagerly would crash it.
# The numeric fallbacks are the Linux values, which is what a status reported
# by the zygote would carry.
SIGKILL = int(getattr(signal, "SIGKILL", 9))
SIGXCPU = int(getattr(signal, "SIGXCPU", 24))


class IsolatedExecutionError(RuntimeError):
    """The child could not be dispatched or its result could not be trusted."""


class ZygoteClient:
    """One request/response exchange with the zygote, over its own connection.

    A connection per execution is what lets several executions run at once
    without the zygote needing threads (it must stay single-threaded to fork
    safely). See ``zygote.py`` for the wire protocol.
    """

    def __init__(self, socket_path, *, connect_timeout=10.0):
        self.socket_path = socket_path
        self.connect_timeout = connect_timeout
        # What the run's place said of it once :meth:`run` returns, when it
        # had a place (zygote.py): whether it reached its memory budget, and
        # its peak where the kernel can say it. None for a run without one.
        self.memory = None

    def _connect(self):
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(self.connect_timeout)
        try:
            connection.connect(self.socket_path)
        except OSError as exc:
            connection.close()
            raise IsolatedExecutionError(
                f"could not reach the execution zygote at {self.socket_path}: {exc}"
            ) from exc
        return connection

    def run(self, request, *, wall_timeout, descriptors=()):
        """Dispatch *request* and wait for the zygote to report the child.
        *descriptors*, the files a read takes open, go with the request
        (:func:`_send_request`).

        Returns ``(exit_code, signal_number, timed_out)``.

        The deadline is enforced by the zygote, not here. The zygote is the
        child's parent, so while the child is unreaped its pid cannot be
        recycled and a kill is guaranteed to hit the right process; a kill from
        this process would race pid reuse and could signal something unrelated.
        The socket read below is therefore only a backstop for a zygote that has
        stopped responding altogether. Its timeout closes the connection, and
        a zygote that still runs then kills the child, as it does for every
        caller that hangs up (``zygote._enforce_deadlines``).

        A stop of the run this is made for (``run_place.stop``) goes the same
        way. From the pid on, the connection is the run's
        (``run_place.attached``), and the stop shuts its writing side: the
        zygote kills the child with everything it started, and its report
        comes once they are gone. Before the pid, the stop waits for it; before
        the connection, no child is started. Once the run is stopped, every
        way out of here is ``run_place.RunStopped``.

        This process kills in one case only: the connection ends before the
        status, so the zygote died mid-run. The kernel kills the child with the
        zygote (``child._die_with_the_zygote``), but not what node code
        started: that setting is cleared at each fork, so such a process would
        run on for nobody. The child called ``setsid``, so its pid from the
        handshake is its process group's id, and the whole group is killed at
        once. While any member of the group lives, the kernel gives that id to
        no new process, so the kill cannot reach another group.
        """
        run_place.raise_if_stopped()
        try:
            return self._exchange(request, wall_timeout, descriptors)
        finally:
            run_place.raise_if_stopped()

    def _exchange(self, request, wall_timeout, descriptors):
        """:meth:`run`'s exchange, on a connection of its own."""
        connection = self._connect()
        try:
            _send_request(connection, protocol.encode_request(request) + b"\n", descriptors)

            handshake = _read_json_line(connection, timeout=self.connect_timeout)
            if handshake is None:
                raise IsolatedExecutionError("the zygote closed the connection")
            if "error" in handshake:
                raise IsolatedExecutionError(f"zygote refused: {handshake['error']}")
            if not isinstance(handshake.get("pid"), int):
                raise IsolatedExecutionError(f"zygote sent no pid: {handshake!r}")

            # Let go of before the connection closes, whatever happens in it.
            with run_place.attached(connection):
                try:
                    status = _read_json_line(
                        connection, timeout=wall_timeout + _BACKSTOP_GRACE_SECONDS
                    )
                except socket.timeout as exc:
                    raise IsolatedExecutionError(
                        "the zygote did not report this execution within "
                        f"{wall_timeout + _BACKSTOP_GRACE_SECONDS}s, which means it "
                        "stopped enforcing its own deadline. The child may still be "
                        "running; check the sandbox log."
                    ) from exc

                if status is None:
                    # In the block: a stopped run's group is killed here too.
                    _stop_a_dead_zygotes_run(handshake["pid"])
                    raise IsolatedExecutionError(
                        "the zygote closed the connection before reporting the child"
                    )
            memory = status.get("memory")
            self.memory = memory if isinstance(memory, dict) else None
            return (
                status.get("exit"),
                status.get("signal"),
                bool(status.get("timed_out")),
            )
        finally:
            try:
                connection.close()
            except OSError:
                pass


def _send_request(connection, data, descriptors=()):
    """Send the request line *data* on *connection*, with *descriptors*,
    open files the request names, on its first part (``socket.send_fds``),
    where the zygote takes them (``zygote._read_request``); the rest of the
    line follows as it is."""
    if not descriptors:
        connection.sendall(data)
        return
    sent = socket.send_fds(connection, [data], list(descriptors))
    connection.sendall(data[sent:])


def _stop_a_dead_zygotes_run(pid):
    """SIGKILL the process group of child *pid*, whose zygote died mid-run.

    Only ``killpg``: the group holds the child and everything it started, so
    a ``kill`` of the pid alone adds nothing, and once the group is gone a new
    process could hold that pid. A group that is already gone, or a zygote
    that died before the child's ``setsid``, leaves nothing to kill; such a
    child stops at its own check before any node code runs. Never 0 or 1,
    which ``killpg`` reads as this process's own group and as every process,
    nor this process's own group.
    """
    if isinstance(pid, bool) or pid <= 1 or pid == os.getpgrp():
        return
    try:
        os.killpg(pid, SIGKILL)
    except ProcessLookupError:
        outcome = "nothing of its process group was left"
    except OSError as exc:
        outcome = f"its process group could not be stopped: {exc}"
    else:
        outcome = "its process group was stopped"
    print(
        f"[isolation] the execution zygote died while child {pid} ran; {outcome}",
        file=sys.stderr, flush=True,
    )


def _read_json_line(connection, *, timeout):
    connection.settimeout(timeout)
    chunks = []
    while True:
        byte = connection.recv(1)
        if not byte:
            return None
        if byte == b"\n":
            break
        chunks.append(byte)
    return json.loads(b"".join(chunks).decode("utf-8"))


def user_work_dir(shared_data_dir, user_key):
    """The persistent, writable directory a user's isolated nodes run in.

    Beside the store rather than under ``.curio/users/<key>/``. The user's own
    folder is the more natural home, but ``.curio/users`` is 0700 root-owned so
    that a node cannot reach any *other* user's datasets and projects
    (``hardening.SENSITIVE_PATHS``). Putting a child-writable directory inside
    it means relaxing that to 0711, and then every ``<key>/datasets/`` needs its
    own 0700 -- applied as users appear at runtime, not once at boot. That trades
    a closed cross-user read for a convenience. Here the property is identical:
    per user, persistent, writable, and nothing else is reachable through it.

    Where each account runs as a system account of its own (``accounts.py``),
    the folder is that account's at ``0710``, and its runs work in the
    ``work`` folder in it, its own alone (:func:`prepare_account_work_dir`);
    its ``media`` folder beside ``work`` is where the runs of the editors it
    invited read its cached files by name. Elsewhere it is the execution
    user's, and its runs work in it.
    """
    return os.path.join(scratch_root(shared_data_dir), exec_folders.USERS, str(user_key))


#: #332: the per-user node-library tree, sibling to ``exec-scratch``. The backend
#: writes it; an isolated child reads it and nothing more. Spelled in
#: ``packages.backend_runtime`` too - one of the two has to be the definition
#: and the backend owns overlay paths, but the sandbox must not import the
#: backend, so the pair is pinned by test instead.
OVERLAY_SUBDIR = "exec-overlays"


def user_overlay_dir(shared_data_dir, user_key):
    """The node libraries this user installed, as an importable directory.

    Beside the store for the same reason :func:`user_work_dir` is: under
    ``.curio/users/<key>/`` it would be unreachable, because that tree is 0700
    root-owned so a node cannot reach another user's datasets and projects
    (``hardening.SENSITIVE_PATHS``).

    The difference from the work directory is ownership. That one belongs to
    the system account the account's node code runs as, because a node writes
    into it; this one must NOT, or
    node code could plant a module into its own import path and shadow a later
    import. The backend writes it as itself and the child only reads.
    """
    return os.path.join(
        os.path.dirname(os.path.abspath(shared_data_dir)),
        OVERLAY_SUBDIR, "users", str(user_key),
    )


#: The most accounts other than the run's own whose node libraries one run
#: reads (:func:`library_keys`).
MAX_LIBRARY_KEYS = 4

#: A storage key as one path segment: no separator, no dot.
_STORAGE_KEY_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def library_keys(raw, user_key=None):
    """The storage keys of the accounts other than the run's own, *user_key*,
    whose node libraries a run reads, from an ``/exec`` body's
    ``library_keys``: the dataflow owner's, for a run of an editor she invited,
    then those of the members whose files its inputs name (the backend's
    ``node_exec.library_keys_of``, which alone decides). Each a plain storage
    key, in order, at most :data:`MAX_LIBRARY_KEYS`; anything else, and the
    run's own key, is left out."""
    if not isinstance(raw, (list, tuple)):
        return []
    found = []
    for key in raw:
        if isinstance(key, str) and _STORAGE_KEY_RE.fullmatch(key) and key != user_key and key not in found:
            found.append(key)
    return found[:MAX_LIBRARY_KEYS]


#: How :func:`prepare_user_overlay_dir` opens an account's library folder, to
#: set its mode: the folder itself, never a link in its place.
_LIBRARY_FOLDER = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                   | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0))


def prepare_user_overlay_dir(path, *, exec_uid=None):
    """Create the overlay directory readable by the child and writable only by
    the backend.

    0755, and deliberately never handed to *exec_uid* or to any account's
    system account - the asymmetry with the work folders is the point: every
    account's runs read it and none writes it. ``exec_uid`` is accepted so
    the caller does not have to know that.

    Its mode is set through a descriptor of the folder, opened without
    following a link, 0755 whatever the creation mask, where it leaves the
    sandbox the read of the folder: where a link stands in the folder's
    place, what it leads to keeps its mode. A folder that cannot be opened
    so, or whose mode cannot be set, keeps the mode it has.
    """
    os.makedirs(path, exist_ok=True)
    if sys.platform == "win32":
        return path
    with contextlib.suppress(OSError):
        fd = os.open(path, _LIBRARY_FOLDER)
        try:
            os.fchmod(fd, 0o755)
        finally:
            os.close(fd)
    return path


def prepare_user_work_dir(path, *, exec_uid=None):
    """Create the user's work directory and make it usable by the child,
    where accounts do not apply (``runner.accounts_apply``); where each
    account runs as a system account of its own, its ``work`` folder is
    :func:`prepare_account_work_dir`'s.

    0700, and handed to *exec_uid* where this process can hand it over: it
    is where an isolated node works, and ``confine`` chdirs into it, so
    relative reads and writes in node code both land here.

    A ``docs`` link to the ``docs/`` Curio ships (``utk_curio/shipped.py``) is
    dropped in, whatever folder Curio started from. The shipped examples read
    their data relatively (``gpd.read_file("docs/examples/data/x.geojson")``),
    and with the cwd moved off the launch directory those paths would resolve
    to nothing. A link left by another install (a virtual environment rebuilt
    elsewhere) is pointed at this one's; a ``docs`` of the user's own that is
    not a link is left alone.

    All of it by descriptor, from ``exec-scratch/users``, following no link
    (``exec_folders.prepare_account``): a link, or anything else that is not
    a folder, where the work directory belongs is removed, and a work
    directory made in its place.
    """
    if sys.platform == "win32":
        os.makedirs(path, exist_ok=True)
        return path
    docs = shipped.path("docs")
    return exec_folders.prepare_account(
        path,
        owner=exec_uid if exec_uid is not None and os.getuid() == 0 else None,
        docs=str(docs) if docs.is_dir() else None,
    )


def prepare_account_work_dir(path, uid):
    """Make the folder of an account, *path* (:func:`user_work_dir`), ready
    for a run of its system account *uid*, where each account runs as one of
    its own, and return the folder the run works in: the account's ``work``
    folder in it, with the ``docs`` link :func:`prepare_user_work_dir`
    gives (``exec_folders.prepare_account_work``)."""
    docs = shipped.path("docs")
    return exec_folders.prepare_account_work(path, uid, docs=str(docs) if docs.is_dir() else None)


def prepare_visitors_work_dir(shared_data_dir, uid):
    """Make the hosted guests' folder ready for a run of their system account
    *uid* (``accounts.VISITORS``), where each account runs as one of its own,
    and return it, the folder the run works in, with the ``docs`` link
    :func:`prepare_user_work_dir` gives (``exec_folders.prepare_visitors_work``)."""
    docs = shipped.path("docs")
    return exec_folders.prepare_visitors_work(shared_data_dir, uid, docs=str(docs) if docs.is_dir() else None)


def make_scratch_dir(shared_data_dir, *, exec_uid=None, exec_gid=None):
    """Create a private scratch directory for one execution, and return its
    path for the run's request.

    0700, and owned by the account the run switches to, *exec_uid* and
    *exec_gid*, when this process can hand folders over and one was
    configured. Group and other get nothing. A new folder of a random name in
    :func:`scratch_root`, made and handed over by descriptor
    (``exec_folders.new_folder``).
    """
    hands_over = hasattr(os, "getuid") and os.getuid() == 0
    owner = exec_uid if exec_uid is not None and hands_over else None
    group = exec_gid if exec_gid is not None and hands_over else None
    folder, path = exec_folders.new_folder(
        exec_folders.scratch_base(shared_data_dir), "exec-", owner=owner, group=group,
    )
    folder.close()
    return path


def read_child_manifest(scratch_dir):
    """Read and validate the manifest the child left behind.

    Anything here is attacker-controlled, so it goes through
    ``protocol.parse_child_result`` with the scratch directory supplied, which
    is what makes the containment check run against real paths. It is read
    only as a regular file (``output_files.open_regular_file``).
    """
    path = os.path.join(scratch_dir, RESULT_FILENAME)
    if not os.path.lexists(path):
        raise IsolatedExecutionError(
            "the child produced no result manifest, which usually means it was "
            "killed before it finished"
        )
    try:
        handle = output_files.open_regular_file(path)
    except OSError as exc:
        raise IsolatedExecutionError("the child's result manifest is not a regular file") from exc
    with handle:
        raw = handle.read(protocol.MAX_MANIFEST_BYTES + 1)
    return protocol.parse_child_result(raw, scratch_dir=scratch_dir)


DEATH_REASONS = ("timeout", "oom", "cpu", "signal", "refused", "exit", "unknown")


def classify_child_death(exit_code, signal_number, timed_out, *, memory=None):
    """One stable token per branch of ``describe_child_death`` below.

    Split out so a tally of how children die and the sentence a user reads
    cannot drift apart: both come from this single branch order. The tokens
    are a closed vocabulary (``DEATH_REASONS``), which is what lets a caller
    put them in a payload without leaking anything a user typed.

    *memory* is what the run's place said of it (``ZygoteClient.memory``),
    None for a run without one. A place tells a node stopped at its budget
    from one killed for another reason, so there a SIGKILL with no budget
    reached is a signal like any other; without one, the budget is a
    SIGKILL's usual cause.
    """
    if timed_out:
        return "timeout"
    if memory is not None and memory.get("budget_hit"):
        return "oom"
    if signal_number == SIGKILL and memory is None:
        return "oom"
    if signal_number == SIGXCPU:
        return "cpu"
    if signal_number is not None:
        return "signal"
    if exit_code == 3:
        return "refused"
    if exit_code not in (0, None):
        return "exit"
    return "unknown"


#: What a node run whose child died is told, by the branch
#: :func:`classify_child_death` names, and ``budget`` for an ``oom`` its place
#: stopped at its budget. A bare "killed by signal 9" tells a data scientist
#: nothing, so each names the limit that fired and what to do next. Filled by
#: :func:`describe_death`.
NODE_DEATH_WORDS = {
    "timeout": (
        "This node was stopped after {wall_timeout}s. It is still counted "
        "as a failure rather than a partial result. If the work genuinely "
        "needs longer, raise --exec-timeout; if it is stuck, look for an "
        "unbounded loop or a wait on something that never arrives."
    ),
    "budget": (
        "This node used more than its memory budget of {memory_mb} MB "
        "(--exec-memory-mb), so it was stopped.{peak} Try selecting fewer "
        "columns or filtering rows before returning."
    ),
    "oom": (
        "This node was killed by the operating system. The usual cause is "
        "exceeding the memory limit of {memory_mb} MB. Try selecting fewer "
        "columns or filtering rows before returning, or raise "
        "--exec-memory-mb."
    ),
    "cpu": (
        "This node used up its CPU allowance of {cpu_seconds}s "
        "of CPU time, which counts the time of all its threads. Raise "
        "--exec-timeout if the work is genuinely this heavy."
    ),
    "signal": "This node was killed by signal {signal_number}.",
    "refused": (
        "The sandbox could not confine this execution, so it refused to run "
        "the node rather than run it unprotected. Check the sandbox log for "
        "the failing step."
    ),
    "exit": (
        "This node's process exited with status {exit_code} without "
        "reporting a result. If it called os._exit or crashed a C "
        "extension, that would do it."
    ),
    "unknown": "This node's process ended without reporting a result.",
}


def describe_death(exit_code, signal_number, timed_out, *, wall_timeout, limits, memory=None, words):
    """The sentence *words* give a child that died without a result, by the
    branch :func:`classify_child_death` names, ``budget`` in place of ``oom``
    when the run's place said it stopped the child at its budget: one table
    of words per kind of run (:data:`NODE_DEATH_WORDS`, a read's in
    ``sandbox/reads``). Each is filled with the run's ``wall_timeout``, the
    ``memory_mb`` and ``cpu_seconds`` of its *limits*, the ``signal_number``
    and ``exit_code`` it ended with, and ``peak``, the peak its place reached
    where the kernel can say it, as a sentence of its own. *memory* is what
    the run's place said of it, as for :func:`classify_child_death`."""
    reason = classify_child_death(exit_code, signal_number, timed_out, memory=memory)
    if reason == "oom" and memory is not None:
        reason = "budget"
    peak_bytes = memory.get("peak_bytes") if memory is not None else None
    return words[reason].format(
        wall_timeout=wall_timeout, memory_mb=limits.get("memory_mb"), cpu_seconds=limits.get("cpu_seconds"),
        signal_number=signal_number, exit_code=exit_code,
        peak=f" Its peak was {peak_bytes // (1024 * 1024)} MB." if isinstance(peak_bytes, int) else "",
    )


def describe_child_death(exit_code, signal_number, timed_out, *, wall_timeout,
                         limits, memory=None):
    """Turn an abnormal exit of a node run's child into a sentence a user can
    act on (:data:`NODE_DEATH_WORDS`). *memory* is what the run's place said
    of it, as for :func:`classify_child_death`.
    """
    return describe_death(
        exit_code, signal_number, timed_out, wall_timeout=wall_timeout, limits=limits, memory=memory,
        words=NODE_DEATH_WORDS,
    )


def cleanup_scratch(scratch_dir):
    """Remove an execution's scratch directory, best effort.

    Never allowed to fail an execution: a leaked temporary directory is a
    housekeeping problem, while an exception here would turn a successful node
    into a failed one.
    """
    with contextlib.suppress(Exception):
        shutil.rmtree(scratch_dir, ignore_errors=True)

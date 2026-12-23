"""Starting, watching, and stopping the execution zygote.

The zygote is a child process of the sandbox, started lazily on the first
isolated execution rather than at import time. Lazy matters for two reasons:

- With isolation off (``CURIO_ISOLATION=off``, and the default for a local launch) nothing extra is ever spawned, so the
  in-process path carries none of this cost or risk.
- ``sandbox/app/api.py`` runs ``_worker_init()`` at import, and starting a
  second heavyweight process there would double sandbox startup for every
  launch, isolated or not.

It is started with ``subprocess``, not ``fork``, on purpose: see the note at
the top of ``zygote.py``. A fork of the Flask process would inherit its threads
and its DuckDB handle, which is exactly what this is meant to avoid.

The memory limit isolated nodes run under is settled as the sandbox starts,
before it serves (:func:`lay_out_at_start`, called by ``server.py``): a cgroup
at the node's budget for each run where the container's cgroups can hold
them, laid out then and tried with one place (``node_cgroups``), else the
address-space cap, with the reason in the log and on /monitor. So /version
says the outcome before any node has run. Each zygote's start keeps it
(:func:`ensure_running`), unless the zygote cannot make its places. Where that
failed, the zygote tries again for each run, and /version says the cgroup once
a node ran in one (:func:`node_ran_in_a_cgroup`).
"""

import contextlib
import json
import os
import subprocess
import sys
import threading

from utk_curio.sandbox.isolation import node_cgroups

_lock = threading.Lock()
_process = None
# ensure_running's arguments for the zygote it last started, so
# restart_if_exited starts the next one the same way, and a start while it
# runs answers the socket it was started with.
_started_with = None
# The memory limit the running zygote's children have, (kind, reason), once
# one started; memory_limit() reads it. After a setup that failed, the cap
# until a node ran in a cgroup (node_ran_in_a_cgroup).
_memory = None
# The memory limit the sandbox's start settled, (kind, reason), as it laid out
# the container's cgroups (lay_out_at_start), or the cgroup once a node ran in
# one after a start that failed (node_ran_in_a_cgroup), or None in a process
# that did not start as the sandbox server, as the unit suites' app.
_laid_out = None

# The zygote imports geopandas/pandas/shapely/duckdb before it can serve, which
# is the cost being amortised. Generous, because a cold import on a loaded
# machine is slow and failing here fails the user's first node.
_READY_TIMEOUT_SECONDS = 180


#: What one glibc malloc arena reserves: HEAP_MAX_SIZE, twice the 32 MiB
#: ceiling of the mmap threshold on a 64-bit build.
MALLOC_ARENA_MB = 64

#: The share of a child's budget its malloc arenas may reserve between them.
MALLOC_ARENA_SHARE = 4

#: The Arrow memory pool a memory-capped zygote's children allocate from:
#: glibc's malloc, in the arenas capped above.
ARROW_POOL_UNDER_A_CAP = "system"

#: glibc's mmap threshold in the sandbox and backend servers, held fixed: a
#: block of this size or more is mapped on its own, and unmapped as soon as it
#: is freed.
SERVER_MMAP_THRESHOLD_BYTES = 8 * 1024 * 1024

#: glibc's trim threshold in the sandbox and backend servers, held fixed: an
#: arena gives its free top back once a free leaves it bigger than this.
SERVER_TRIM_THRESHOLD_BYTES = 16 * 1024 * 1024

#: How many malloc arenas the backend server may hold, whatever the node-code
#: budget: it runs no node code.
BACKEND_MALLOC_ARENAS = 16


class ZygoteStartupError(RuntimeError):
    """The zygote could not be started or never became ready."""


def malloc_arena_cap(memory_mb):
    """How many malloc arenas a child with *memory_mb* of budget may hold."""
    return max(2, int(memory_mb) // MALLOC_ARENA_SHARE // MALLOC_ARENA_MB)


def zygote_environment(limits, environ=None, *, memory_limit=None):
    """The zygote's environment: this process's, without what node code may
    not hold and with what it starts with, its allocators fitted to the cap.

    Every isolated child inherits it, and node code runs in the child, so the
    sandbox's token, which opens every sandbox route, is left out, and
    Transformers loads models with no kernels from the Hugging Face Hub
    (``USE_HUB_KERNELS=NO``), as for a JavaScript run's Node
    (``common/node_code_environment.for_node_code``).

    With *memory_limit* ``node_cgroups.CGROUP`` the children have no
    address-space cap, and neither fitting below is theirs: they keep the
    sandbox server's allocator settings (:func:`server_environment`), an
    operator's own among them. Below is the cap's.

    glibc gives every thread that mallocs an arena of its own, up to eight per
    core, and each one reserves ``MALLOC_ARENA_MB`` of address space up front.
    A child's RLIMIT_AS counts the reservation, not what is used, and a node's
    libraries start threads by the core: onnxruntime one per physical core. At
    64 threads, as on a 64-core host, its session could not even be created
    inside the default budget. With the cap, threads beyond it share the
    arenas there are; how many threads a library starts is unchanged.

    Set here, before the zygote's first allocation, because glibc settles its
    arena limit once per process and a forked child inherits what the zygote
    settled: a ``mallopt`` in the child comes too late. A lower
    ``MALLOC_ARENA_MAX`` already in the environment stands.

    Arrow's allocator is the other reservation (#376). pyarrow's default pool,
    mimalloc, reserves an arena of address space on a child's first Arrow
    allocation: 1 GiB when that fits under the cap, else 128 MiB. RLIMIT_AS
    counts the whole arena, so at the default budget a quarter of it is gone
    before the node's own data. And when the space left is just over an
    arena's size, the arena fits but the 64 KiB its page map needs next does
    not, and the allocation fails with ``ArrowMemoryError``: budgets of 128
    and 1024 MB, the two arena sizes, failed a node's first 64 bytes. pandas
    reaches Arrow for any string, column labels included, since its default
    string dtype is Arrow-backed. Under a cap Arrow allocates through glibc
    instead (``ARROW_DEFAULT_MEMORY_POOL``), which maps only what it uses, in
    the arenas capped above. Arrow reads that variable once, when it is
    loaded, and the zygote loads it before its first fork, so a child could
    not change it; unlike ``MALLOC_ARENA_MAX``, a pool already named in the
    environment does not stand under a cap.
    """
    from utk_curio.common.node_code_environment import for_node_code

    env = for_node_code(os.environ if environ is None else environ)
    memory_mb = (limits or {}).get("memory_mb")
    if memory_mb and memory_limit != node_cgroups.CGROUP:
        _cap_arenas(env, malloc_arena_cap(memory_mb))
        env["ARROW_DEFAULT_MEMORY_POOL"] = ARROW_POOL_UNDER_A_CAP
    return env


def _cap_arenas(env, cap):
    """Cap *env*'s malloc arenas at *cap*; a lower ``MALLOC_ARENA_MAX``
    already in *env* stands."""
    try:
        current = int(env.get("MALLOC_ARENA_MAX", ""))
    except ValueError:
        current = 0
    env["MALLOC_ARENA_MAX"] = str(min(current, cap) if current > 0 else cap)


def _fit_server_allocators(env, arenas):
    """Fit *env*'s allocators as a server's: its malloc arenas capped at
    *arenas*, Arrow allocating through glibc, in those arenas, and glibc's two
    thresholds held fixed. An operator's lower cap, own pool and own
    thresholds stand."""
    _cap_arenas(env, arenas)
    if not env.get("ARROW_DEFAULT_MEMORY_POOL"):
        env["ARROW_DEFAULT_MEMORY_POOL"] = ARROW_POOL_UNDER_A_CAP
    for name, value in (("MALLOC_MMAP_THRESHOLD_", SERVER_MMAP_THRESHOLD_BYTES),
                        ("MALLOC_TRIM_THRESHOLD_", SERVER_TRIM_THRESHOLD_BYTES)):
        if not env.get(name):
            env[name] = str(value)
    return env


def server_environment(environ=None):
    """The sandbox server's environment: its allocators fitted as its isolated
    children's are. Its malloc arenas are capped from the same budget
    (``CURIO_EXEC_MEMORY_MB``, 4096 MB by default, so 16 arenas), and Arrow
    allocates through glibc, in those arenas, unless the environment names
    another pool.

    The server runs node code itself when isolation is off, a local launch's
    default, and serves every run's outputs either way. When it goes idle it
    hands free memory back (``util/memory_release.py``), and two allocators
    kept what that cannot reach:

    * glibc gives each thread that allocates an arena of its own, up to eight
      per core, and a block a thread frees goes back to the top of its arena,
      which glibc keeps while it is smaller than its trim threshold. That
      threshold rises with the blocks a process frees, up to 64 MiB, and
      ``malloc_trim`` trims only the main arena's top.
    * Arrow's default pool, mimalloc, kept a region of up to about 500 MiB
      resident in every sandbox while no Arrow memory was in use.

    #408 measured on four cores, 32 arenas at most. A 64-core CI runner allows
    512, and a sandbox there runs about 500 threads: its libraries' pools,
    sized by the cores, and one per request. In a repeat run of test-gpu its
    six sandboxes grew 3.5 GiB in the second pass and 2.9 in the third, while
    what glibc held in use stayed at 140 to 190 MiB (run 40715721924). With
    the arena cap they grew 1.6 and 0.9 (run 40736034556), and with Arrow on
    glibc as well 0.6 and 0.3, on a 192-core runner (run 40747314481). Threads
    beyond the cap share the arenas there are, as an isolated child's do; how
    many threads a library starts is unchanged.

    glibc's two thresholds are held at fixed values too
    (``MALLOC_MMAP_THRESHOLD_``, ``MALLOC_TRIM_THRESHOLD_``). glibc raises
    them by itself: freeing a mapped block bigger than the mmap threshold, up
    to 32 MiB, makes that block's size the new threshold and twice it the trim
    threshold. After a run's first big frees, blocks of up to 32 MiB come from
    the arenas, and up to 64 MiB of free top stays in each arena that is not
    the main one, where the idle release cannot trim. With Arrow allocating in
    glibc, that is where a run's columns go. Held at 8 MiB, the mmap threshold
    maps a block of that size or more on its own and unmaps it as soon as it
    is freed; held at 16 MiB, the trim threshold has an arena give back a free
    top bigger than that when a block is freed into it, rather than keep up to
    64 MiB. After ten re-runs of #408's replay on four cores
    (``tests/_rerun_memory.py``, kernel 7.0) the sandbox kept 1.06 to 1.75
    times its largest request at rest without them, and 0.45 to 0.72 with
    them, its peaks about 30% lower (diagnostic runs 40830598948 and
    40833698033 on ``tmp/rerun-memory-probe``). Measured on one runner,
    interleaved, the replay's loaders ran 5 to 8% slower, a pandas groupby and
    merge on a million rows 11 to 13% faster, and numpy temporaries of 256 KiB
    to 2 MiB as before. An operator's own values stand.

    Set in the environment the server starts with, because glibc settles its
    arena limit and thresholds, and Arrow its pool, once per process. The
    server's children inherit them, the zygote among them, whose own arena
    and pool settings from the same budget are the same.
    """
    from utk_curio.sandbox.isolation.supervisor import DEFAULT_LIMITS

    env = dict(os.environ if environ is None else environ)
    try:
        memory_mb = int(env.get("CURIO_EXEC_MEMORY_MB") or DEFAULT_LIMITS["memory_mb"])
    except ValueError:
        memory_mb = DEFAULT_LIMITS["memory_mb"]
    return _fit_server_allocators(env, malloc_arena_cap(memory_mb))


def backend_server_environment(environ=None):
    """The backend server's environment: its allocators fitted as the sandbox
    server's are (:func:`server_environment`), but with its malloc arenas
    capped at ``BACKEND_MALLOC_ARENAS``, 16, whatever the node-code budget.
    Arrow allocates through glibc, in those arenas, unless the environment
    names another pool, and glibc's two thresholds are held at the sandbox
    server's 8 and 16 MiB.

    The backend runs no node code, so its cap does not follow that budget
    (``CURIO_EXEC_MEMORY_MB``). Dev and stable start with
    ``--exec-memory-mb 24576``, from which the sandbox server's rule gives
    96 arenas: a case never measured, in which a backend could keep about
    1.5 GB of free memory.

    The backend serves each request and socket on a thread of its own, about
    700 at the stress job's peak, and glibc gives each thread that allocates
    an arena of its own, up to eight per core. With no settings, a backend on
    utk's 64 cores made 512 arenas. Over every stress stage run three times
    on one stack its RSS went from 120 to 2908 MiB, growing 30 to 630 MiB a
    pass and never levelling off, with 2635 MiB resident in its arenas
    against 135 MiB in use, and ``malloc_trim(0)`` gave back 330 MiB (run
    43752339941 on ``tmp/backend-rss-probe``). Started with these settings,
    the same job ended at 656 MiB, 601 after a trim, growing 8 to 23 MiB a
    pass, with at most about 255 MiB of free memory held in its 16 arenas
    (run 43762927879). Turns, sync with and without agents, the HTTP tiers'
    times, node runs and the backend's CPU stayed within the passes' own
    spread.

    An operator's lower ``MALLOC_ARENA_MAX`` stands, and so do an operator's
    own thresholds and Arrow pool. Set in the environment the server starts
    with, because glibc settles its arena limit and thresholds, and Arrow its
    pool, once per process.
    """
    env = dict(os.environ if environ is None else environ)
    return _fit_server_allocators(env, BACKEND_MALLOC_ARENAS)


def memory_limit():
    """The memory limit isolated nodes run under, as ``(kind, reason)``:
    ``node_cgroups.CGROUP`` and None, or ``node_cgroups.ADDRESS_SPACE`` and
    why not a cgroup, a key of ``node_cgroups.REASONS``.

    The running zygote's children's once one started, else the one the
    sandbox's start laid out (:func:`lay_out_at_start`): /version answers with
    the outcome before any node has run. After a setup that failed, the cap
    until a node ran in a cgroup (:func:`node_ran_in_a_cgroup`). In a process
    that laid nothing out, as the unit suites' app, what the container would
    allow."""
    if _memory is not None:
        return _memory
    if _laid_out is not None:
        return _laid_out
    reason = node_cgroups.predicted()
    if reason is None:
        return node_cgroups.CGROUP, None
    return node_cgroups.ADDRESS_SPACE, reason


def node_memory_line(kind, reason, memory_mb):
    """What the sandbox log says of the memory limit isolated nodes run under."""
    if kind == node_cgroups.CGROUP:
        return f"[isolation] node memory: a cgroup limit of {memory_mb} MB for each run (--exec-memory-mb)"
    why = node_cgroups.REASONS.get(reason, reason)
    return (f"[isolation] node memory: the address-space cap (RLIMIT_AS), {memory_mb} MB above the "
            f"zygote's footprint, not a cgroup limit: {why}")


def lay_out_at_start(memory_mb):
    """Lay out the container's cgroups as the sandbox starts, before it
    serves (``server.py``), and return the memory limit isolated nodes run
    under, ``(kind, reason)`` as :func:`memory_limit` gives it.

    Laid out here, not at the first zygote's start, so that /version and
    /monitor say the outcome from the sandbox's first answer, and a deploy
    that checks it checks what its nodes get, not what the container would
    allow. Once the layout is made, a place is made as a zygote makes its
    runs' and removed (``node_cgroups.try_a_place``): cgroups that could not
    hold a run give the address-space cap, for ``places``, from the start
    too. Every zygote this process starts keeps the outcome
    (:func:`_choose_node_memory`), and after a start that failed tries again
    itself, for each run (``zygote.Zygote._take_place``). Nodes with no
    budget, *memory_mb*, have the address-space cap, as :func:`ensure_running`
    gives them.
    """
    global _laid_out
    if not memory_mb:
        _laid_out = node_cgroups.ADDRESS_SPACE, "requested"
        return _laid_out
    outcome = _lay_out()
    if outcome[0] == node_cgroups.CGROUP:
        try:
            node_cgroups.try_a_place(memory_mb)
        except OSError as exc:
            print(f"[isolation] a run's cgroup could not be made: {exc}",
                  file=sys.stderr, flush=True)
            outcome = node_cgroups.ADDRESS_SPACE, "places"
    _laid_out = outcome
    return _laid_out


def _choose_node_memory(requested):
    """``(kind, reason)`` for the zygote about to start: the limit the
    sandbox's start laid out, else, in a process that laid nothing out, a
    cgroup where the container's cgroups can hold its nodes, laid out now,
    else the address-space cap. *requested* ``node_cgroups.ADDRESS_SPACE``
    asks for the cap whatever the container allows."""
    if requested == node_cgroups.ADDRESS_SPACE:
        return node_cgroups.ADDRESS_SPACE, "requested"
    if _laid_out is not None:
        return _laid_out
    return _lay_out()


def _lay_out():
    """``(kind, reason)`` once the container's cgroups are laid out for
    isolated nodes: a cgroup where they can hold its nodes, else the
    address-space cap and why."""
    reason = node_cgroups.unavailable()
    if reason is not None:
        return node_cgroups.ADDRESS_SPACE, reason
    try:
        node_cgroups.lay_out()
    except OSError as exc:
        print(f"[isolation] the container's cgroups could not be laid out: {exc}",
              file=sys.stderr, flush=True)
        return node_cgroups.ADDRESS_SPACE, "layout"
    return node_cgroups.CGROUP, None


def ensure_running(config, *, exec_user=None, require_seccomp=True, memory_limit=None):
    """Start the zygote if it is not already up. Returns the socket path.

    Idempotent and safe to call from several request threads at once: the lock
    means only the first caller spawns, and a process that has since died is
    replaced rather than reused.

    Each start gives its children the memory limit the sandbox's start laid
    out (:func:`_choose_node_memory`), *memory_limit*
    ``node_cgroups.ADDRESS_SPACE`` asking for the address-space cap, and says
    it in the log. After a setup that failed, the zygote tries it again for
    each run.
    """
    with _lock:
        return _start(config, exec_user=exec_user, require_seccomp=require_seccomp,
                      memory_limit=memory_limit)


def _start(config, *, exec_user, require_seccomp, memory_limit):
    """:func:`ensure_running`'s start, under ``_lock``, which its caller
    holds."""
    global _process, _started_with, _memory

    if _process is not None and _process.poll() is None:
        # Set with the process it started, and never taken back.
        return _started_with[0].socket_path

    if _process is not None:
        # Died since last time. Say so; the next launch is a fresh start,
        # not a silent retry.
        print(
            f"[isolation] the execution zygote exited with "
            f"{_process.returncode}; restarting it",
            file=sys.stderr, flush=True,
        )

    socket_path = config.socket_path
    os.makedirs(os.path.dirname(socket_path), exist_ok=True)

    memory_mb = (config.limits or {}).get("memory_mb")
    kind, reason = _choose_node_memory(memory_limit if memory_mb else node_cgroups.ADDRESS_SPACE)

    command = [
        sys.executable, "-u", "-m", "utk_curio.sandbox.isolation.zygote",
        "--socket", socket_path,
    ]
    if exec_user:
        command += ["--exec-user", exec_user]
    if require_seccomp:
        command.append("--require-seccomp")
    # After a setup that failed too: the zygote tries again for each run.
    if kind == node_cgroups.CGROUP or reason in ("layout", "places"):
        command += ["--cgroup-memory-mb", str(memory_mb)]
        # The processes and threads of all its runs together, every
        # account's: the count each account's runs share (RLIMIT_NPROC).
        nproc = (config.limits or {}).get("nproc")
        if nproc:
            command += ["--cgroup-pids-max", str(nproc)]

    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=None,          # inherit, so its errors reach the log
            text=True,
            env=zygote_environment(config.limits, memory_limit=kind),
            # Its own process group, so a signal aimed at the sandbox's
            # group does not race the zygote's own children.
            start_new_session=True,
        )
    except OSError as exc:
        raise ZygoteStartupError(f"could not spawn the execution zygote: {exc}")

    said = _wait_for_ready(process, socket_path)
    # A zygote that could not make its places runs its children under
    # the address-space cap until it can, and said so.
    if kind == node_cgroups.CGROUP and (said or {}).get("limit") != node_cgroups.CGROUP:
        kind, reason = node_cgroups.ADDRESS_SPACE, (said or {}).get("reason") or "places"

    _process = process
    _started_with = (config, exec_user, require_seccomp, memory_limit)
    _memory = (kind, reason)
    print(node_memory_line(kind, reason, memory_mb), file=sys.stderr, flush=True)
    return socket_path


def node_ran_in_a_cgroup():
    """What ``runner`` calls when a node ran in a cgroup at its budget. After
    a setup that failed, :func:`memory_limit` and the log say so from then on,
    and never before one did."""
    global _laid_out, _memory
    before = _memory  # None once the zygote is shut down, on another thread
    if before is not None and before[0] != node_cgroups.CGROUP:
        _laid_out = _memory = node_cgroups.CGROUP, None
        print(node_memory_line(node_cgroups.CGROUP, None, _started_with[0].limits["memory_mb"]),
              file=sys.stderr, flush=True)


class StartFailures:
    """How many starts of one kind of the zygote failed: its first start
    (``sandbox/app/api.py``'s ``_isolated_runner``) or its start again after
    it exited (:func:`restart_if_exited`). Read and counted in place, on the
    object, by the runs that wait for such a start (:func:`hold_for_a_start`)."""

    def __init__(self):
        self.count = 0


class FailedWhileWaiting(ZygoteStartupError):
    """A start of the zygote failed while this run waited for it."""


def hold_for_a_start(lock, failures, done):
    """Take *lock*, which a start of the zygote holds while it runs, for a
    run that may start the zygote itself.

    The lock serves its waiters in no fixed order, so the run takes it a
    second at a time. Between tries, and once it holds it, the run asks
    first whether the start it waited for is done (*done*), then whether a
    start *failures* counts failed since the run came. Returns True holding
    *lock*, for the run to start the zygote; False, without it, once the
    start is done. Raises :class:`FailedWhileWaiting`, without it, once a
    start failed: a run that waited while a start failed is refused with it
    within a second, and neither starts another nor waits through another
    run's start.
    """
    failed_before = failures.count
    while True:
        held = lock.acquire(timeout=1)
        started, failed = done(), failures.count != failed_before
        if held and not (started or failed):
            return True
        if held:
            lock.release()
        if started:
            return False
        if failed:
            raise FailedWhileWaiting("a start of the execution zygote failed while this run waited for it")


# How many starts of the zygote again after it exited failed.
_failed_restarts = StartFailures()


def restart_if_exited():
    """Start the zygote again, as it was last started, if it has exited.

    The sandbox starts it on its first isolated run and keeps that run's
    runner, so without this a zygote that died stayed dead. Does nothing
    while it runs, before its first start and after :func:`shutdown`. Raises
    :class:`ZygoteStartupError` when the new one does not start, and when a
    restart failed while this run waited for it (:func:`hold_for_a_start`):
    the runs that found the zygote gone together try one restart between
    them, as a burst of runs before its first start tries one start.
    """
    found = _process
    # Between tries a waiting run reads which process runs, never its poll
    # (below): a restart that succeeded meanwhile put another in its place.
    if not hold_for_a_start(_lock, _failed_restarts, lambda: _process is not found):
        return
    try:
        # Under the lock, so two runs never ask at once: ``Popen.poll``
        # answers None while another thread is inside it, as if still alive.
        if _process is None or _started_with is None or _process.poll() is None:
            return
        config, exec_user, require_seccomp, memory_limit = _started_with
        # In the same hold as the check, so the runs that found the zygote
        # gone together start one zygote between them.
        try:
            _start(config, exec_user=exec_user, require_seccomp=require_seccomp,
                   memory_limit=memory_limit)
        except Exception:
            _failed_restarts.count += 1
            raise
    finally:
        _lock.release()


def _wait_for_ready(process, socket_path):
    """Block until the zygote prints ZYGOTE_READY, or fail loudly. Returns
    what the zygote said of its nodes' memory limit before it, or None.

    Reading a line is better than polling for the socket file: the socket
    exists before the imports finish, so a connect could succeed against a
    zygote that cannot yet serve.
    """
    import selectors

    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    remaining = _READY_TIMEOUT_SECONDS
    said = None

    while remaining > 0:
        if process.poll() is not None:
            raise ZygoteStartupError(
                f"the execution zygote exited with {process.returncode} before "
                "becoming ready; check the sandbox log for its traceback"
            )
        events = selector.select(timeout=min(5.0, remaining))
        remaining -= 5.0
        if not events:
            continue
        line = process.stdout.readline()
        if not line:
            continue
        if line.strip() == "ZYGOTE_READY":
            _drain_in_background(process)
            return said
        if line.startswith(node_cgroups.MEMORY_LINE + " "):
            with contextlib.suppress(ValueError):
                said = json.loads(line[len(node_cgroups.MEMORY_LINE) + 1:])
            continue
        # Anything else it printed is diagnostic; pass it through.
        print(f"[zygote] {line.rstrip()}", file=sys.stderr, flush=True)

    _terminate(process)
    raise ZygoteStartupError(
        f"the execution zygote did not become ready within "
        f"{_READY_TIMEOUT_SECONDS}s"
    )


def _drain_in_background(process):
    """Keep reading the zygote's stdout so its pipe never fills.

    A full pipe would block the zygote inside a print and wedge every
    execution, which is a miserable failure to diagnose.
    """

    def _drain():
        with contextlib.suppress(Exception):
            for line in process.stdout:
                print(f"[zygote] {line.rstrip()}", file=sys.stderr, flush=True)

    thread = threading.Thread(target=_drain, name="zygote-stdout", daemon=True)
    thread.start()


def _terminate(process):
    try:
        process.terminate()
        process.wait(timeout=5)
    except Exception:
        with contextlib.suppress(Exception):
            process.kill()


def shutdown():
    """Stop the zygote. Registered with atexit by the sandbox."""
    global _process, _memory
    with _lock:
        if _process is None:
            return
        _terminate(_process)
        _process = None
        _memory = None


def is_running():
    return _process is not None and _process.poll() is None

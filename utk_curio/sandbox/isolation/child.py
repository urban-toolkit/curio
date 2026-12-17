"""What runs inside a forked child, before and around the user's node code.

Order is the whole game here. Each step gives up a capability, and once given
up it cannot be taken back, so anything that needs a capability must happen
before the step that drops it:

0. its place           the child moves into its run's cgroup, whose memory.max
                       is the node's budget (``node_cgroups``), when the zygote
                       gave it one. First, while it is root: a cgroup file is
                       root's to write. Its oom_score_adj goes up with it, so
                       a host out of memory stops a node before a server.
1. ``setsid``          the child leads its own process group, so the parent can
                       kill the child *and anything it spawned* with one
                       ``killpg``. Must precede the seccomp filter, which
                       denies it, and running user code, or a runaway
                       grandchild survives the timeout.
2. ``PR_SET_NO_NEW_PRIVS``  no ``setuid`` binary can regain privilege later.
                       Must precede the seccomp filter, and is what makes the
                       filter irrevocable.
3. seccomp             blocks the syscall groups the child has no business
                       using: sockets, ptrace, mount, and leaving its process
                       group, for every process it starts as well.
                       Irrevocable once installed.
4. ``setgid``/``setuid``    drop to the system account of the account the run
                       serves, where each runs as one of its own
                       (``accounts.py``), with the execution account's group
                       and those of the accounts whose files it reads; else
                       to the execution user. Groups must be set
                       *before* the uid, or the process keeps its
                       supplementary groups forever. An account's run then
                       makes its files private (``umask 077``) and names its
                       account and its own folder in HOME, TMPDIR, USER and
                       LOGNAME.
5. ``PR_SET_PDEATHSIG``  the kernel kills the child when the zygote dies,
                       since nothing else would then end it or read its
                       result. After the uid drop, which clears it. What
                       node code starts loses it at its fork, so the
                       sandbox kills the child's group then
                       (``ZygoteClient.run``).
6. ``setrlimit``       CPU, processes, file size, and memory where the child
                       has no place. Applied after the uid
                       drop so the child cannot raise its own soft limits back
                       to the (higher) hard limits.
7. ``chdir``           into the launch directory, so relative paths in node
                       code resolve the way they do in-process. Writes are
                       bounded by ownership, not by cwd: that tree is
                       root-owned and this process is no longer root.

There is no blanket close of inherited descriptors, and that is deliberate:
closing fds under a live pyarrow/GDAL/duckdb crashed the child with SIGSEGV.
See :func:`confine` for what replaced it.

Only then is user code compiled and run. The result goes to a file in the
scratch directory (not a pipe) so a child that dies mid-write cannot wedge the
parent on a half-read stream; the parent reads the file after the child exits.
"""

import contextlib
import json
import os
import sys

from utk_curio.common.node_code_environment import duckdb_spills_in
from utk_curio.common.redaction import redact_cut, redact_lines
from utk_curio.sandbox.isolation import node_cgroups, seccomp_filter
from utk_curio.sandbox.util import input_names
from utk_curio.sandbox.util.secrets import make_curio_secret, shape_secrets
from utk_curio.sandbox.util.user_code import compile_user_code

RESULT_FILENAME = "result.json"

#: The status a read's child exits with when it cannot write its result
#: (:func:`write_result`), for an error that carries its number: the read is
#: refused as one that cannot be made now (``runner.execute_read``).
RESULT_NOT_WRITTEN = 5

# How far RLIMIT_CPU's hard limit sits above its soft one, in CPU-seconds. The
# kernel sends SIGXCPU at the soft limit and SIGKILL at the hard one, checking
# the hard one first: with the two equal, a node that ran out of CPU time was
# SIGKILLed and reported as the memory limit.
CPU_HARD_LIMIT_GRACE_SECONDS = 60

# The stack, in MiB, of a thread a library starts in a memory-capped child
# without asking for a size of its own: what glibc gives every thread on x86
# when there is no stack limit (ARCH_STACK_DEFAULT_SIZE). See
# _shrink_default_thread_stack.
THREAD_STACK_MB = 2

# Room for a pthread_attr_t, which is 56 bytes on x86_64 and 64 on aarch64.
_PTHREAD_ATTR_BYTES = 128

# A child's oom_score_adj in its place: a host out of memory kills it, and what
# it started, before the servers, whose score is 0.
OOM_SCORE_ADJ = 500

# Kept in step with protocol.MAX_* so a child never writes a manifest the
# parent will reject wholesale for being oversized.
_MAX_STDOUT_LINES = 5_000
_MAX_STDOUT_LINE_CHARS = 2_000
_MAX_STDERR_CHARS = 256 << 10


class ChildSetupError(RuntimeError):
    """A confinement step failed. The child must die rather than run user code."""


# ---------------------------------------------------------------------------
# Confinement
# ---------------------------------------------------------------------------

def _set_no_new_privs():
    """prctl(PR_SET_NO_NEW_PRIVS, 1). Required before installing seccomp."""
    try:
        seccomp_filter.set_no_new_privs()
    except OSError as exc:
        raise ChildSetupError(str(exc)) from exc


def _install_seccomp_filter(*, required):
    """Deny the syscall groups node code has no legitimate use for.

    A denylist, not an allowlist. An allowlist for arbitrary Python (which
    imports C extensions that use whatever they like) would break constantly
    and get widened until it meant nothing. The denylist is narrower in what it
    promises but is honest about it: it stops network egress, debugger
    attachment, mount games and leaving the process group, and it does not
    claim to be a full sandbox.

    Every process node code starts inherits the filter, so none can leave the
    child's process group (``setsid``, ``setpgid``): every kill of a run, at
    its deadline, when the child exits and when a zygote dies mid-run, is a
    ``killpg`` of that group, and a process outside it would run on for
    nobody. The child's own ``setsid`` comes before the filter, in
    :func:`confine`.

    Network denial is why hosting requires Linux. ``unshare(CLONE_NEWNET)``
    would be stronger but needs CAP_SYS_ADMIN, which Docker does not grant by
    default. Blocking ``socket`` for every family but ``AF_UNIX`` is available
    to an unprivileged process and is enough: the child's result travels
    through a file, and a local socket reaches no network.

    The local family stays open for CUDA: when its driver starts, it binds and
    listens on an abstract local socket (``cuda-uvmfd-<namespace>-<pid>``), and
    it gives up with error 304 when ``socket``, ``bind`` or ``listen`` is
    refused, so torch in a child would see no GPU. ``connect`` and ``accept``
    stay denied, and so do the send and receive calls: a child may make and
    bind a local socket, but no socket carries anything into or out of it.
    """
    try:
        # The zygote's own import, made before it forked this child
        # (zygote._import_pyseccomp), unless it failed there.
        seccomp = seccomp_filter.import_pyseccomp()
    except ImportError as exc:
        if required:
            raise ChildSetupError(
                "pyseccomp is not installed, so the child cannot be prevented "
                "from opening sockets. Install it (pip install pyseccomp) or "
                "run with CURIO_ISOLATION=off."
            ) from exc
        return False

    DENIED = (
        # Network. Without these the child can exfiltrate anything it reads.
        # ``socket`` itself is denied below for every family but AF_UNIX.
        "socketcall", "connect", "accept", "accept4",
        "sendto", "sendmsg", "recvfrom", "recvmsg",
        # Debugger attachment, namespaces and mounts, kernel modules, raw
        # kernel surfaces and leaving the child's process group, which a
        # JavaScript run's Node is denied too (seccomp_filter.py).
        *seccomp_filter.NODE_CODE_DENIED,
    )

    # Each denied with EPERM, so the failure surfaces as a normal Python
    # OSError at the user's line (seccomp_filter.denying).
    import socket

    filter_ = seccomp_filter.denying(seccomp, DENIED)
    # A socket of any family but AF_UNIX, the first argument of socket().
    filter_.add_rule(seccomp.ERRNO(1), "socket", seccomp.Arg(0, seccomp.NE, socket.AF_UNIX))
    filter_.load()
    return True


def _drop_privileges(uid, gid, groups=None):
    """Become an unprivileged user. No-op when not running as root.

    The drop is ``seccomp_filter.drop_privileges``, which a JavaScript run's
    exec wrapper makes too before it execs Node: groups, then gid, then uid,
    each id checked after. *groups* are the run's supplementary groups,
    where each account runs as a system account of its own; none else.
    """
    if os.getuid() != 0:
        # Already unprivileged, which is the normal case outside Docker. There
        # is nothing to drop, and asking would just fail.
        return False
    try:
        seccomp_filter.drop_privileges(uid, gid, groups or ())
    except OSError as exc:
        raise ChildSetupError(str(exc)) from exc
    return True


def _live_as_the_account(uid, scratch_dir):
    """Live as the system account *uid*, which has no entry in the system's
    list of users: what the run makes is its account's alone (the creation
    mask ``seccomp_filter.ACCOUNT_UMASK``, a JavaScript run's Node's too),
    its HOME and its temporary folder are its own folder *scratch_dir*,
    which goes when it ends, and USER and LOGNAME name it
    (``accounts.run_environment``). The temporary folder Python chose in the
    zygote is replaced, as Python keeps the one it chose."""
    import tempfile

    from utk_curio.sandbox.isolation import accounts

    os.umask(seccomp_filter.ACCOUNT_UMASK)
    os.environ.update(accounts.run_environment(uid, scratch_dir))
    tempfile.tempdir = os.fspath(scratch_dir)


def _die_with_the_zygote(zygote_pid):
    """Have the kernel SIGKILL this child when the zygote dies.

    The zygote is all that ends a child at its deadline and the one reader of
    its result, so a child it left behind ran on for nobody.

    ``PR_SET_PDEATHSIG``, armed after ``_drop_privileges``: a change of uid or
    gid clears it, and the seccomp denylist leaves ``prctl`` open. The signal
    comes when the thread that forked ends, not the process; the zygote forks
    on its main thread, in its accept loop, which ends only with the zygote. A
    zygote that died before this ran sends nothing, so a child that finds
    another parent stops here.
    """
    import ctypes
    import signal

    PR_SET_PDEATHSIG = 1
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    if libc.prctl(PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0) != 0:
        raise ChildSetupError(
            f"prctl(PR_SET_PDEATHSIG) failed: {os.strerror(ctypes.get_errno())}"
        )
    if os.getppid() != zygote_pid:
        raise ChildSetupError(
            "the zygote exited before this child started, so nothing would "
            "read its result"
        )


def _join_place(place):
    """Move this child into *place*, its run's cgroup, and raise its
    oom_score_adj.

    The place's memory.max is the node's budget, and what the child starts is
    in the place too, so the budget is what they all use together, and at it
    the kernel stops them all. A child that cannot join must not run: it
    would run with no budget at all. The score is best effort.
    """
    try:
        node_cgroups.join(place)
    except OSError as exc:
        raise ChildSetupError(f"could not join the cgroup of its run, {place}: {exc}") from exc
    with contextlib.suppress(OSError):
        with open("/proc/self/oom_score_adj", "w", encoding="ascii") as handle:
            handle.write(str(OOM_SCORE_ADJ))


def _address_space_baseline_bytes():
    """Virtual address space this process already occupies, or None.

    A forked child starts with everything the zygote had mapped: pandas,
    pyarrow, geopandas, GDAL/PROJ and duckdb. That is hundreds of megabytes of
    *virtual* space before user code runs a single line, most of it reservations
    and mapped shared libraries rather than resident memory.
    """
    try:
        with open("/proc/self/statm", encoding="ascii") as handle:
            pages = int(handle.read().split()[0])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None


def _shrink_default_thread_stack():
    """Give the threads a node's libraries start a ``THREAD_STACK_MB`` stack.

    RLIMIT_AS counts each thread's whole stack, reserved when the thread
    starts, and glibc sizes a thread's stack from RLIMIT_STACK: 8 MiB in
    Docker. onnxruntime starts an intra-op thread per physical core, DuckDB
    and OpenBLAS one per CPU. On a 192-CPU host the onnxruntime threads alone
    reserved 1.5 GiB of the 4096 MB budget, and the session failed to start
    with "Resource temporarily unavailable" (#743). A stack is reserved, not
    used: a worker thread touches a few pages of it.

    What does not change:

    - How many threads any library starts.
    - The cap itself: still the baseline plus the budget.
    - Node code, which runs on this process's main thread, whose stack is
      the process stack that RLIMIT_STACK governs.
    - Python's own threads (``threading``, ``concurrent.futures``), which keep
      the stack they inherited, so deep recursion in them behaves as before.
    - A library that asks for a stack size (libgomp with ``OMP_STACKSIZE``)
      gets what it asks for.

    Only ever lowers the default. Set with ``pthread_setattr_default_np``, in
    this process only: glibc read RLIMIT_STACK once, when the zygote started,
    and lowering RLIMIT_STACK would shrink the main thread's stack instead.
    Returns the default now in force, in bytes, or None where the C library
    has no way to change it, which leaves the stacks as they were.
    """
    import ctypes
    import threading

    try:
        libc = ctypes.CDLL(None, use_errno=True)
        get_default = libc.pthread_getattr_default_np
        set_default = libc.pthread_setattr_default_np
    except (OSError, AttributeError):
        return None

    attr = ctypes.create_string_buffer(_PTHREAD_ATTR_BYTES)
    if get_default(attr) != 0:
        return None
    try:
        size = ctypes.c_size_t()
        if libc.pthread_attr_getstacksize(attr, ctypes.byref(size)) != 0:
            return None
        inherited = size.value
        wanted = min(inherited, THREAD_STACK_MB * 1024 * 1024)
        if wanted == inherited:
            return inherited
        try:
            threading.stack_size(inherited)
        except (ValueError, RuntimeError):
            # Python's threads could not be pinned, so leave every stack as
            # it was rather than shrink theirs.
            return inherited
        if (libc.pthread_attr_setstacksize(attr, ctypes.c_size_t(wanted)) != 0
                or set_default(attr) != 0):
            return inherited
        return wanted
    finally:
        libc.pthread_attr_destroy(attr)


def _apply_rlimits(limits, *, address_space=True):
    """Cap memory, CPU, processes, file size, fds, and core dumps.

    Memory is capped here only with *address_space*, for a child that has no
    place (``node_cgroups``): where the container's cgroups cannot hold its
    nodes. A child in a place has its budget there, and neither the
    address-space cap nor the smaller thread stacks it needs.

    ``RLIMIT_AS`` is what turns a runaway allocation into a ``MemoryError``
    inside the child instead of the kernel's OOM killer picking a victim, which
    on a busy host is as likely to be the backend as the offending child.

    **``memory_mb`` is headroom, not a total.** RLIMIT_AS bounds virtual address
    space, and a child forked from the warm zygote already has the whole
    scientific stack mapped, so a small absolute cap leaves nothing for user
    code: a 256 MB total made ``pd.DataFrame({'a': [1, 2, 3]})`` fail with
    ``ArrowMemoryError: malloc of size 64 failed``. Worse, it made a
    runaway-allocation test pass for the wrong reason, because *every*
    allocation was failing.

    So the limit is the interpreter's current footprint plus the configured
    budget. That makes the knob mean "how much may this node allocate", which
    is the question an operator can actually answer, and it cannot be set below
    what the interpreter already needs to exist.
    """
    import resource

    def _set(what, value, name, hard=None):
        if value is None:
            return
        try:
            resource.setrlimit(what, (value, value if hard is None else hard))
        except (ValueError, OSError) as exc:
            raise ChildSetupError(f"could not set {name}: {exc}") from exc

    memory_mb = limits.get("memory_mb")
    if memory_mb and address_space:
        budget = memory_mb * 1024 * 1024
        baseline = _address_space_baseline_bytes()
        # Without /proc there is no way to read the baseline. Skip the cap
        # rather than apply a total that would break the interpreter; the
        # wall-clock deadline and the other limits still apply, and
        # hardening/mode reporting is where an operator learns what is active.
        _set(resource.RLIMIT_AS,
             baseline + budget if baseline is not None else None,
             "RLIMIT_AS")
        # The malloc arenas this budget allows are capped in the zygote's
        # environment, which every child inherits: lifecycle.zygote_environment.
        # The thread stacks it allows are sized here.
        if baseline is not None:
            _shrink_default_thread_stack()

    # The hard limit above the soft one, so the kernel's first signal is
    # SIGXCPU, which the node reports as its CPU allowance, and not SIGKILL.
    cpu_seconds = limits.get("cpu_seconds")
    _set(resource.RLIMIT_CPU, cpu_seconds, "RLIMIT_CPU",
         hard=cpu_seconds + CPU_HARD_LIMIT_GRACE_SECONDS if cpu_seconds else None)

    _set(resource.RLIMIT_NPROC, limits.get("nproc"), "RLIMIT_NPROC")

    fsize_mb = limits.get("fsize_mb")
    _set(resource.RLIMIT_FSIZE, fsize_mb * 1024 * 1024 if fsize_mb else None,
         "RLIMIT_FSIZE")

    _set(resource.RLIMIT_NOFILE, limits.get("nofile"), "RLIMIT_NOFILE")

    # No core dumps: a dump of this process would contain the staged input data
    # and land somewhere the child does not control.
    _set(resource.RLIMIT_CORE, 0, "RLIMIT_CORE")


def confine(*, limits, uid=None, gid=None, scratch_dir, require_seccomp,
            work_dir=None, overlay_dir=None, keep_fds=(), zygote_pid=None,
            place=None, groups=None):
    """Apply every confinement step, in the order the module docstring sets out.

    Raises :class:`ChildSetupError` if any step fails. The caller must treat
    that as fatal for the child: running user code after a partial confinement
    is worse than not running it, because the operator would believe the
    boundary held.

    **There is deliberately no blanket close of inherited descriptors.** An
    earlier version walked ``/proc/self/fd`` and closed everything outside a
    keep-set, which crashed the child with SIGSEGV while pandas built a
    DataFrame: pyarrow's allocator, GDAL/PROJ's ``proj.db`` and duckdb all hold
    internal descriptors, and closing those under a live native library is
    undefined behaviour. It was intermittent, because fd numbers move between
    runs.

    Nothing is lost by dropping it. The descriptors that actually mattered are
    handled where they are known rather than guessed at:

    - The zygote is a separate process that never opens DuckDB, so there is no
      store handle in this descriptor table at all
      (``test_the_zygote_holds_no_duckdb_handle`` pins that).
    - The zygote closes its listening socket, its end of every caller's
      connection (the child's own, those accepted and not read yet, and
      those of the children still running), the pidfds it watches the
      running children through, and its selector in the child immediately
      after the fork, by name, in ``Zygote._fork_child``.

    ``keep_fds`` is retained in the signature for callers that pass it, and is
    now unused.

    ``zygote_pid``, the zygote's pid as it was before the fork, ties the
    child's life to the zygote's (:func:`_die_with_the_zygote`).

    ``place``, the path of the run's cgroup when the zygote gave it one, is
    joined first (:func:`_join_place`), and then holds the node's memory
    budget in place of ``RLIMIT_AS``.

    ``groups``, given where each account runs as a system account of its
    own (``accounts.py``), are the run's supplementary groups, and the run
    then lives as that account (:func:`_live_as_the_account`).
    """
    if place is not None:
        _join_place(place)
    os.setsid()
    _set_no_new_privs()
    seccomp_active = _install_seccomp_filter(required=require_seccomp)
    _drop_privileges(uid, gid, groups)
    if groups is not None:
        _live_as_the_account(uid, scratch_dir)
    if zygote_pid is not None:
        _die_with_the_zygote(zygote_pid)
    _apply_rlimits(limits, address_space=place is None)
    # *work_dir*, not *scratch_dir*. Node code addresses its inputs by paths
    # relative to the launch directory -- the bundled examples all do
    # `gpd.read_file("docs/examples/data/...")` -- and the in-process path runs
    # with that cwd. Landing in the scratch directory instead made every such
    # node fail with "No such file or directory", a failure that had nothing to
    # do with permissions: the child could read the file perfectly well, it was
    # looking in the wrong place.
    #
    # This does not widen what the child may touch. Reads were already possible
    # by absolute path, and writes are bounded by ownership rather than by cwd:
    # the launch tree is root-owned and the child has dropped to the execution
    # user by the time it gets here. Falls back to the scratch directory when
    # no work_dir was sent, so an older parent still lands somewhere it owns.
    os.chdir(work_dir or scratch_dir)
    _add_overlay_to_path(overlay_dir)
    return {"seccomp": seccomp_active}


def _add_overlay_to_path(overlay_dir):
    """Put the calling user's node libraries on ``sys.path`` (#332).

    Here, in the child, and never in the zygote: the zygote is forked once per
    execution for whoever asks next, so a path installed there would be every
    user's path. After the fork it is this execution's alone and dies with it.

    Prepended, so a user's own copy of a library wins over one that happens to
    be in the shared interpreter. That only affects what has not been imported
    yet -- pandas, geopandas, shapely and duckdb are already resident from the
    zygote's warm-up, and a per-user VERSION of those would need a zygote per
    user. Additions are the case this serves, and the common one.

    A list is an editor's run of the dataflow's owner's dataflow: the editor's
    own directory, then the owner's, which the child only reads. They go on
    the path in that order, so the editor's own copy of a library wins.
    """
    if not overlay_dir:
        return
    folders = list(overlay_dir) if isinstance(overlay_dir, (list, tuple)) else [overlay_dir]
    # Each at the front, the last first, so the first ends up first.
    for folder in reversed(folders):
        try:
            if folder and os.path.isdir(folder) and folder not in sys.path:
                sys.path.insert(0, folder)
        except OSError:
            # A missing or unreadable overlay is a user with nothing installed,
            # or a permissions problem the operator has to fix. Neither is a
            # reason to refuse to run the node: it fails later with a plain
            # ImportError naming the library, which is the message that helps.
            pass


# ---------------------------------------------------------------------------
# Rebuilding the node's input
# ---------------------------------------------------------------------------

#: What an input fails with when a raster it holds inline names no file
#: staged for it (:func:`_staged_raster`).
NOT_STAGED = "a raster this input holds is read from the file staged for it"


def _staged_raster(scratch_dir, name):
    """The raster the parent staged in *scratch_dir* as *name*
    (``staging._stage_inline``), opened: a file in that directory."""
    from utk_curio.sandbox.reads import geo_open

    folder = os.path.realpath(scratch_dir)
    path = os.path.realpath(os.path.join(folder, name))
    if os.path.dirname(path) != folder or not os.path.isfile(path):
        raise KeyError(NOT_STAGED)
    return geo_open.raster(path)


def rebuild_input(spec, scratch_dir):
    """Turn a parent-authored input spec back into the object user code expects.

    The parent is trusted here (see the asymmetry note in ``protocol.py``), so
    this parses without validation. Reading happens from the scratch directory
    only, and every payload was staged there by the parent.
    """
    kind = spec.get("kind")

    if kind in ("none", None):
        return None
    if kind == "null":
        return None
    if kind in ("bool", "int", "float", "str"):
        return spec.get("value")
    if kind == "saved-scalar":
        # A dataflow's saved scalar output, the JSON its file holds, which a
        # bundle's part keeps as {"value": ...}: parsed here, never in the
        # parent (staging._stage_saved_file).
        with open(os.path.join(scratch_dir, spec["file"]), encoding="utf-8") as handle:
            value = json.load(handle)
        if spec.get("part"):
            if not isinstance(value, dict) or "value" not in value:
                raise KeyError(f"No artifact with id {spec.get('name')}")
            value = value["value"]
        if spec.get("as") == "null" or value is None:
            return None
        return bool(value) if spec.get("as") == "bool" else value

    if kind == "json":
        with open(os.path.join(scratch_dir, spec["file"]), encoding="utf-8") as handle:
            value = json.load(handle)
        if not spec.get("stored"):
            return value
        # An input's stored list or dict, read by the rule the in-process path
        # follows: one Autark layer as its frame, several as the list of them,
        # each output a wrapper names from the spec the parent staged for it.
        from utk_curio.sandbox.util.stored_inputs import read_stored

        refs = spec.get("refs")
        if refs is None:
            return read_stored(value)
        return read_stored(value, lambda index, _elem: rebuild_input(refs[index], scratch_dir))

    if kind == "inline":
        # An element an 'outputs' input holds itself, such as the envelope of
        # a layer a Data Pool hands on, read as the in-process path reads it
        # (worker._resolve_outputs_elem). Each Python node's raster in it
        # names the file the parent staged it as (staging._stage_inline),
        # which is read from the scratch directory (_staged_raster).
        from utk_curio.sandbox.util.stored_inputs import read_element

        with open(os.path.join(scratch_dir, spec["file"]), encoding="utf-8") as handle:
            value = json.load(handle)
        return read_element(value, raster_from=lambda envelope: _staged_raster(scratch_dir, envelope["data"]))

    if kind == "dataframe":
        import pandas as pd
        from utk_curio.sandbox.util import codec

        path = os.path.join(scratch_dir, spec["file"])
        frame = pd.read_parquet(path)
        frame = codec._restore_frame_from_parquet(
            frame, spec.get("encoded_object_columns") or [], source=path
        )
        return codec.restore_table_metadata(frame, spec.get("frame_metadata"))

    if kind == "geodataframe":
        # A read of a geo table's first rows names how many it reads
        # (``reads._staged``): those alone are read.
        from utk_curio.sandbox.reads import geo_open
        from utk_curio.sandbox.util import codec

        frame = geo_open.geoframe(os.path.join(scratch_dir, spec["file"]), rows=spec.get("rows"))
        frame = codec._restore_frame_from_parquet(
            frame,
            spec.get("encoded_object_columns") or [],
            geometry_col=codec.active_geometry_name(frame),
        )
        frame_metadata = spec.get("frame_metadata")
        if frame_metadata:
            frame.__dict__["metadata"] = frame_metadata
        return frame

    if kind == "raster":
        from utk_curio.sandbox.reads import geo_open

        return geo_open.raster(os.path.join(scratch_dir, spec["file"]))

    if kind == "sequence":
        items = [rebuild_input(item, scratch_dir) for item in spec["items"]]
        return tuple(items) if spec.get("container") == "tuple" else items

    if kind == "mapping":
        return {
            key: rebuild_input(item, scratch_dir)
            for key, item in spec["items"].items()
        }

    raise ValueError(f"unknown input spec kind: {kind!r}")


# ---------------------------------------------------------------------------
# Serializing the node's output
# ---------------------------------------------------------------------------

def serialize_output(value, scratch_dir, *, slot="out", spill_folder=None, numbers=None):
    """Write *value* into the scratch directory and describe it for the parent.

    Produces exactly the descriptor shape ``protocol.validate_payload``
    accepts. Filenames are flat by construction, because that is all the parent
    will accept. A table with no geometry is written by DuckDB
    (``codec._write_dataframe_parquet``), which spills in *spill_folder*, by
    default in the folder it writes in, a run's own scratch directory or a
    read's folder (``combine.spill_folder``), and a geo table by Arrow
    (``codec._write_geo_parquet``). A write of either, of a list's or a
    dict's JSON, or of a raster whose file is not directly in the scratch
    directory (:func:`_raster_output`), that fails for an error of *numbers*
    raises ``codec.TableNotWritten``: out of room or for an input or output
    error (``combine.WRITE_ERRORS_NOW``), as a read's own write, unless its
    caller names others, as a node's run names those the store's keep names
    (``codec.NOT_KEPT_NOW``, :func:`run_node`).
    """
    from utk_curio.sandbox.reads import combine
    from utk_curio.sandbox.util import codec

    kind = codec.detect_kind(value)
    numbers = numbers or combine.WRITE_ERRORS_NOW
    # How each item of an output of several is written: as the output is.
    writes = {"spill_folder": spill_folder, "numbers": numbers}

    if kind == "outputs":
        return {
            "kind": "outputs",
            "items": [
                serialize_output(item, scratch_dir, slot=f"{slot}_{index}", **writes)
                for index, item in enumerate(value)
            ],
        }

    if kind in ("null", "bool", "int", "float", "str"):
        # json.dumps in the manifest cannot carry NaN or Infinity as valid
        # JSON, so scrub here rather than letting the parent reject it.
        return {"kind": kind, "value": codec._json_safe_value(value)}

    if kind in ("list", "dict"):
        name = f"{slot}.json"
        path = os.path.join(scratch_dir, name)
        # Walked before its file is made: a value the walk refuses leaves none.
        safe = codec._json_safe_value(value)
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(safe, handle, ensure_ascii=False, allow_nan=False)
            return {"kind": kind, "file": name}
        except TypeError:
            # It holds values JSON cannot carry, such as a layer group's
            # frames: each item is an output of its own, as save_to_duckdb
            # stores it in process (list_of_ids, dict_of_ids).
            os.remove(path)
        except RecursionError:
            # Python's writer of a file (json.dump) stops a level or two
            # before the walk does: refused in the walk's words, as in
            # process, its file gone.
            os.remove(path)
            raise ValueError(codec.NESTED_TOO_DEEP_TO_WRITE) from None
        except OSError as unwritten:
            if unwritten.errno not in numbers:
                raise
            raise codec.TableNotWritten(unwritten.errno, os.strerror(unwritten.errno)) from unwritten
        if kind == "list":
            return {"kind": kind, "items": [
                serialize_output(item, scratch_dir, slot=f"{slot}_{index}", **writes)
                for index, item in enumerate(value)
            ]}
        return {"kind": kind, "items": {
            _json_key(key): serialize_output(item, scratch_dir, slot=f"{slot}_{index}", **writes)
            for index, (key, item) in enumerate(value.items())
        }}

    if kind == "geodataframe":
        name = f"{slot}.parquet"
        prepared, encoded = codec._prepare_frame_for_parquet(
            value, geometry_col=codec.active_geometry_name(value)
        )
        codec._write_geo_parquet(prepared, os.path.join(scratch_dir, name), numbers=numbers)
        meta = {"encoded_object_columns": encoded}
        # The frame's own metadata, never a column of that name, its numpy
        # numbers JSON's (codec.kept_geo_table_metadata).
        frame_metadata = codec.kept_geo_table_metadata(value)
        if isinstance(frame_metadata, dict):
            meta["frame_metadata"] = frame_metadata
        return {"kind": kind, "file": name, "meta": meta}

    if kind == "dataframe":
        name = f"{slot}.parquet"
        prepared, encoded = codec._prepare_frame_for_parquet(value)
        codec._write_dataframe_parquet(
            prepared, os.path.join(scratch_dir, name), spill_folder=spill_folder or combine.spill_folder(scratch_dir),
            numbers=numbers,
        )
        meta = {"encoded_object_columns": encoded}
        # A plain table keeps only its bundle part's label (codec.PART_LABEL).
        frame_metadata = codec.kept_table_metadata(value)
        if frame_metadata:
            meta["frame_metadata"] = frame_metadata
        return {"kind": kind, "file": name, "meta": meta}

    if kind == "raster":
        # A raster is stored from one file in the scratch directory, which the
        # parent moves into the store by its flat name. A raster whose file is
        # directly there (staged in, or written there) is named as it is. Any
        # other (a Data Catalog file staged in a folder of its own, a file
        # elsewhere, a VRT, a raster held in memory) is written there whole
        # first, under a name of the output's own (_raster_output).
        return {"kind": "raster", "file": _raster_output(value, scratch_dir, slot, numbers)}

    raise codec.cannot_hand_on(value)


#: The compressions a raster written whole into the scratch directory keeps
#: from its source: those that give every cell back as it was
#: (:func:`_kept_compression`).
LOSSLESS_COMPRESSION = frozenset({"DEFLATE", "LZW", "ZSTD", "LZMA", "PACKBITS"})

#: How many bytes :func:`_why_gdal_stopped` writes past the end of a file
#: GDAL's write stopped in.
_PROBE_BYTES = 64 * 1024


def _raster_output(dataset, scratch_dir, slot, numbers):
    """The flat name in *scratch_dir* of the file the raster *dataset* a
    node returns is stored from (``staging._persist`` moves it into the
    store).

    A raster whose file is directly in *scratch_dir*, staged in or written
    there, is that file, named as it is: told from its name alone, with
    nothing read or written, so a raster the node closed is named too. Any
    other is written into *scratch_dir* first (:func:`_written_raster`), a
    closed one opened again by its name for it.
    """
    name = getattr(dataset, "name", "") or ""
    if not name:
        raise ValueError("raster output has no backing file")
    if os.path.realpath(os.path.dirname(name)) == os.path.realpath(scratch_dir):
        return os.path.basename(name)
    if not dataset.closed:
        return _written_raster(dataset, scratch_dir, slot, numbers)
    from utk_curio.sandbox.reads import geo_open

    try:
        reopened = geo_open.raster(name)
    except Exception as unopened:
        raise ValueError(
            f"The raster this node returned was closed, and {name} could not be opened again: "
            "return the raster open."
        ) from unopened
    with reopened:
        return _written_raster(reopened, scratch_dir, slot, numbers)


def _written_raster(dataset, scratch_dir, slot, numbers):
    """The open raster *dataset*, written into *scratch_dir* as a file of
    this run's own: its flat name, the first of ``<slot>.tif``,
    ``<slot>-1.tif``, ... that is free (:func:`_reserved_name`), so no file
    the node made is written over.

    A GeoTIFF GDAL reads from its one file on disk is copied byte for byte.
    Any other (one whose coordinate system or nodata a file beside it holds,
    a VRT, a raster held in memory, a part of a file) is written whole by
    GDAL as one GeoTIFF, its compression kept when it gives every cell back
    as it was (:func:`_kept_compression`), and named only once that file
    holds every block whole (:func:`_written_whole`): GDAL writes the last
    part of a GeoTIFF as it closes the file, and raises nothing when that
    write fails. A write that fails raises ``codec.TableNotWritten`` for an
    error of *numbers*, as a table's write does (for GDAL's write, the error
    :func:`_why_gdal_stopped` finds); else the write's own error, or, for a
    file GDAL left cut short, an ``OSError`` that says the raster could not
    be written whole. A write that fails leaves no file.
    """
    import shutil

    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import codec

    name, fd = _reserved_name(scratch_dir, slot, numbers)
    path = os.path.join(scratch_dir, name)
    try:
        whole = _one_file_of(dataset)
        if whole is not None:
            try:
                with open(whole, "rb") as source, open(fd, "wb", closefd=False) as target:
                    shutil.copyfileobj(source, target)
            except OSError as unwritten:
                if unwritten.errno not in numbers:
                    raise
                raise codec.TableNotWritten(unwritten.errno, os.strerror(unwritten.errno)) from unwritten
        else:
            try:
                geo_open.copy_raster(
                    dataset, path, driver="GTiff", COMPRESS=_kept_compression(dataset), BIGTIFF="IF_SAFER",
                )
            except Exception as unwritten:
                number = _why_gdal_stopped(fd, numbers)
                if number is None:
                    raise
                raise codec.TableNotWritten(number, os.strerror(number)) from unwritten
            if not _written_whole(path, os.fstat(fd).st_size):
                number = _why_gdal_stopped(fd, numbers)
                if number is not None:
                    raise codec.TableNotWritten(number, os.strerror(number))
                raise OSError("This node's output could not be written whole: GDAL's write of the raster stopped "
                              "before its end")
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        raise
    finally:
        os.close(fd)
    return name


def _reserved_name(scratch_dir, slot, numbers):
    """The first of ``<slot>.tif``, ``<slot>-1.tif``, ``<slot>-2.tif``, ...
    that names nothing in *scratch_dir*, made there as an empty file of this
    run's own, and a descriptor open on that file to read and write it. A
    file that cannot be made for an error of *numbers* raises
    ``codec.TableNotWritten``."""
    from utk_curio.sandbox.util import codec

    index = 0
    while True:
        name = f"{slot}-{index}.tif" if index else f"{slot}.tif"
        try:
            return name, os.open(os.path.join(scratch_dir, name), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            index += 1
        except OSError as unmade:
            if unmade.errno not in numbers:
                raise
            raise codec.TableNotWritten(unmade.errno, os.strerror(unmade.errno)) from unmade


def _one_file_of(dataset):
    """The path of the one file on disk GDAL reads the open raster *dataset*
    from, when it is a GeoTIFF read from that file alone, else None: not one
    with files beside it (an ``.aux.xml``, a world file, overviews), a VRT,
    one in GDAL's virtual files (``/vsimem/``, ``/vsizip/``, ``/vsicurl/``)
    or a part of a file (``GTIFF_DIR:``, ``NETCDF:``)."""
    if dataset.driver != "GTiff":
        return None
    files = dataset.files
    if len(files) != 1:
        return None
    [path] = files
    if path.startswith("/vsi") or not os.path.isfile(path):
        return None
    if os.path.realpath(path) != os.path.realpath(dataset.name):
        return None
    return path


def _kept_compression(dataset):
    """The compression a GeoTIFF of the raster *dataset* is written with:
    its own, as GDAL names it, when it gives every cell back as it was
    (:data:`LOSSLESS_COMPRESSION`), none for a GeoTIFF that has none, else
    DEFLATE: a VRT's or a raster's in memory that has none, and a lossy
    one, such as JPEG, which is not encoded again."""
    named = dataset.tags(ns="IMAGE_STRUCTURE").get("COMPRESSION") or ""
    # GDAL names a JPEG of YCbCr cells "YCbCr JPEG".
    compression = named.split(" ")[-1].upper()
    if compression in LOSSLESS_COMPRESSION:
        return compression
    if not compression and dataset.driver == "GTiff":
        return "NONE"
    return "DEFLATE"


def _written_whole(path, size):
    """Whether the GeoTIFF GDAL wrote at *path*, a file of *size* bytes,
    holds every block whole: each block of each band GDAL stores apart
    (band 1 alone when the bands are interleaved by pixel) has an offset and
    a size in GDAL's ``TIFF`` domain (``BLOCK_OFFSET_<x>_<y>``,
    ``BLOCK_SIZE_<x>_<y>``), neither zero, as GDAL's copy writes every
    block, and ends within the file. A file that does not open, or one that
    opens but whose items do not read, is not whole."""
    from utk_curio.sandbox.reads import geo_open

    try:
        with geo_open.raster(path) as written:
            interleave = written.tags(ns="IMAGE_STRUCTURE").get("INTERLEAVE") or ""
            bands = (1,) if interleave.upper() == "PIXEL" else written.indexes
            for band in bands:
                rows, columns = written.block_shapes[band - 1]
                for row in range((written.height + rows - 1) // rows):
                    for column in range((written.width + columns - 1) // columns):
                        offset = int(written.get_tag_item(f"BLOCK_OFFSET_{column}_{row}", "TIFF", bidx=band) or 0)
                        length = int(written.get_tag_item(f"BLOCK_SIZE_{column}_{row}", "TIFF", bidx=band) or 0)
                        if not offset or not length or offset + length > size:
                            return False
    except Exception:
        # A directory or an array of offsets cut short can fail the file's
        # open, or the read of an item after the file opened.
        return False
    return True


def _why_gdal_stopped(fd, numbers):
    """The error of *numbers* a write by GDAL into the file open as *fd*
    stopped for, or None.

    GDAL raises a failed write with a message alone (``CPLE_FileIOError``,
    "I/O error"), the C library's error number nowhere in it, and a write
    that fails as it closes the file it raises not at all
    (:func:`_written_whole` finds that one). Either way its file, which GDAL
    removes when it raises, is still open here at the size GDAL reached, so
    a write of :data:`_PROBE_BYTES` past its end fails for that same error
    now when GDAL stopped out of room, past a quota, or within that many
    bytes of the largest file the process may write.
    """
    zeros = memoryview(bytes(_PROBE_BYTES))
    try:
        end = os.fstat(fd).st_size
        written = 0
        while written < len(zeros):
            count = os.pwrite(fd, zeros[written:], end + written)
            if not count:
                return None
            written += count
    except OSError as stopped:
        return stopped.errno if stopped.errno in numbers else None
    return None


def _json_key(key):
    """*key* as JSON writes a dict's key, which the store's ``dict_of_ids``
    keeps in process; a key JSON cannot write fails as it would there."""
    if isinstance(key, str):
        return key
    if key is None or isinstance(key, (bool, int, float)):
        return json.dumps(key)
    raise TypeError(f"keys must be str, int, float, bool or None, not {type(key).__name__}")


# ---------------------------------------------------------------------------
# Running the node
# ---------------------------------------------------------------------------

# A node's code is the body of a function whose parameters are the inputs it
# reads, input_0, input_1, ...: ``util/input_names.py``, which the in-process
# worker binds them through too, so the two paths agree on every name and say
# the same thing when code reads an input none arrived on, or an old name.


def _hoisted_import_statements(code, skip=()):
    """Top-level import statements in *code*, as source lines.

    The in-process path caches live module objects for this
    (``worker._session_imports``); module objects cannot cross a process
    boundary, so the isolated path remembers the statements instead and replays
    them in the next child. Only top-level imports, matching
    ``worker._hoist_user_imports``: an import nested in ``try`` is conditional
    by intent and replaying it would turn a guarded optional dependency into a
    hard failure. *skip* names the modules the node's package ships (#468),
    whose imports are left to the function body and never replayed, as
    in process.
    """
    import ast
    import textwrap

    from utk_curio.sandbox.util.package_modules import without_package_imports

    try:
        tree = ast.parse(textwrap.dedent(code))
    except SyntaxError:
        return []

    statements = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            node = without_package_imports(node, skip)
        if isinstance(node, ast.Import):
            for alias in node.names:
                statements.append(
                    f"import {alias.name}"
                    + (f" as {alias.asname}" if alias.asname else "")
                )
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # A relative import in node code cannot resolve; skip it rather
                # than emitting a statement that always fails on replay.
                continue
            names = ", ".join(
                alias.name + (f" as {alias.asname}" if alias.asname else "")
                for alias in node.names
            )
            statements.append(f"from {node.module} import {names}")
    return statements


def run_node(request, namespace_factory):
    """Execute one node and return the manifest dict for the parent.

    *namespace_factory* returns the pre-seeded globals dict (the zygote's warm
    ``_globals_cache``), so this function stays testable without a fork.

    Never raises: every failure becomes ``ok: false`` plus a traceback in
    ``stderr``, because that is the contract the frontend renders and the
    in-process path already honours; an output this run could not write in
    its own folder now, its table, which DuckDB or Arrow writes, DuckDB's
    spill among it, its JSON, or a raster it returned from outside that
    folder, for an error the store's keep says in words
    (``codec.NOT_KEPT_NOW``), out of room, past a quota, for an input or
    output error or past the largest file the process may write, is said in
    those words instead (``codec.TableNotWritten``), as in process.
    """
    import io
    import traceback
    import warnings

    from utk_curio.sandbox.util.codec import NOT_KEPT_NOW, TableNotWritten
    from utk_curio.sandbox.util.package_modules import importable

    scratch_dir = request["scratch_dir"]
    code = request["code"]
    # dev/116: taken OUT of the request before anything else runs, so no later
    # traceback, dump or manifest can carry the values.
    secrets = shape_secrets(request.pop("secrets", None))
    # #468: the package's own modules, staged by the parent, importable from
    # before the session's imports are replayed until the node returns.
    modules = request.get("package_modules") or {}
    module_names = tuple(modules.get("names") or ())
    module_folder = (
        os.path.join(scratch_dir, modules["root"]) if modules.get("root") and module_names else None
    )

    captured_stdout = io.StringIO()
    captured_stderr = io.StringIO()
    succeeded_imports = []
    # The names curio_output_file gave this node: the files of the scratch
    # directory the parent may keep for the output (util/output_files.py).
    output_names = []
    output_descriptor = None
    ok = False

    try:
        with contextlib.redirect_stdout(captured_stdout), \
             contextlib.redirect_stderr(captured_stderr), \
             importable(module_folder, module_names):
            namespace = namespace_factory()
            namespace["curio_secret"] = make_curio_secret(secrets)

            from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers

            install_catalog_helpers(
                namespace,
                data_path=_make_dataset_path_resolver(
                    request.get("dataset_paths") or {}, scratch_dir
                ),
                formats=request.get("dataset_formats") or {},
                collections=request.get("collections") or {},
                media_dir=request.get("media_dir"),
                # The staged model folders, under the scratch directory, and
                # the fetched weights read in place, absolute.
                models=request.get("models") or {},
                model_base=scratch_dir,
                model_weights=request.get("model_weights") or {},
                # A file a node writes to return goes in scratch, flat-named:
                # the parent moves it into the artifact store from there.
                output_dir=scratch_dir,
                output_names=output_names,
            )

            # Code that still reads `arg` or `input`, or holds a chip spelled
            # [!! input 0 !!], is told what to write instead, as in process.
            legacy = input_names.legacy_input_problem(code)
            if legacy:
                raise RuntimeError(legacy)

            # Replay this session's earlier imports so an upstream node's
            # `import numpy as np` is visible here, matching the in-process
            # behaviour (#158). A statement that no longer resolves is skipped:
            # it was recorded because it once worked, and failing the whole
            # node for it would be a surprising regression.
            #
            # Inside catch_warnings, so a replayed library's warning filters
            # stay with the replay (#749): pythermalcomfort turns every warning
            # on when it is imported, and that reached every later node of the
            # session. This node starts with the filters it was forked with.
            with warnings.catch_warnings():
                for statement in request.get("session_imports") or []:
                    try:
                        exec(statement, namespace)
                    except Exception:
                        continue

            # This node's own top-level imports, recorded for later nodes only
            # if they actually work here.
            for statement in _hoisted_import_statements(code, skip=module_names):
                try:
                    exec(statement, namespace)
                    succeeded_imports.append(statement)
                except Exception:
                    continue

            # A relative path in docs/ that the folder the child runs in does
            # not hold reads the file Curio ships, as in-process.
            exec(compile_user_code(code, os.getcwd()), namespace)

            argument = rebuild_input(request.get("input") or {"kind": "none"},
                                     scratch_dir)
            # A raster an Autark node handed on arrives as a rasterio dataset,
            # written into the scratch directory, where a raster it returns
            # is collected from too.
            from utk_curio.sandbox.util.rasters import rasters_for_python

            argument = rasters_for_python(argument, scratch_dir)

            # Each wired circle k is the code's input_k, as in process, and
            # code that reads an input none arrived on is told which circle,
            # by the same AST walk (#273).
            inputs = input_names.split_inputs(
                argument, input_names.parse_slots(request.get("input_slots")),
                request.get("data_type") or "",
            )
            missing = input_names.missing_input(code, inputs)
            if missing:
                raise RuntimeError(missing)

            result = namespace["userCode"](**inputs)
            output_descriptor = serialize_output(result, scratch_dir, numbers=NOT_KEPT_NOW)
            ok = True
    except TableNotWritten as unwritten:
        # The output's table, JSON or raster could not be written in this
        # run's own folder now, or DuckDB could not spill there, for an
        # error the store's keep says in words: the run fails in them, as in
        # process.
        captured_stderr.write(str(unwritten))
    except BaseException:  # noqa: BLE001 - mirrors execute_code's catch-all
        captured_stderr.write(traceback.format_exc())

    # dev/116: redacted before the manifest is written — a printed key never
    # touches the scratch directory or the parent. stderr, which holds the
    # traceback, is kept by the rule for a kept text, then cut
    # (``redaction.redact_cut``); what the node printed, by the same rule a
    # line at a time, each line cut (``redaction.redact_lines``).
    stdout_lines = redact_lines(
        captured_stdout.getvalue(), secrets, limit=_MAX_STDOUT_LINE_CHARS, count=_MAX_STDOUT_LINES,
    )

    return {
        "ok": ok,
        "stdout": stdout_lines,
        "stderr": redact_cut(captured_stderr.getvalue(), secrets, _MAX_STDERR_CHARS),
        "output": output_descriptor,
        "imports": succeeded_imports,
        "outputFiles": output_names,
    }


def _make_dataset_path_resolver(staged, scratch_dir):
    """Rebuild ``curio_data_path`` over the staged copies.

    The in-process path injects a closure over absolute paths. Here the files
    were linked into the scratch directory, so the closure resolves to those
    instead; user code sees a working path either way.
    """
    mapping = dict(staged)

    def curio_data_path(dataset_id):
        name = mapping.get(str(dataset_id))
        if name is None:
            raise RuntimeError(
                f"Dataset '{dataset_id}' is not available in this environment - "
                "install it from the Data Catalog drawer."
            )
        return os.path.join(scratch_dir, name)

    return curio_data_path


def write_result(manifest, scratch_dir):
    """Write the manifest where the parent will look for it.

    A file rather than a pipe: a child killed on timeout leaves either no file
    or a partial one, and both are unambiguous to the parent. A half-written
    pipe would instead leave the parent blocking on a read that never
    completes.
    """
    path = os.path.join(scratch_dir, RESULT_FILENAME)
    temporary = path + ".partial"
    with open(temporary, "w", encoding="utf-8") as handle:
        try:
            json.dump(manifest, handle, ensure_ascii=False, allow_nan=False)
        except RecursionError:
            # A geo table's metadata as its walk keeps it
            # (codec.kept_geo_table_metadata) can nest a level or two past
            # what Python's writer of a file takes: written again whole by
            # its compact writer, which goes deeper, as in process.
            handle.seek(0)
            handle.truncate()
            handle.write(json.dumps(manifest, ensure_ascii=False, allow_nan=False))
    # Atomic rename, so the parent never observes a truncated manifest.
    os.replace(temporary, path)


#: Where numba keeps what a library compiles with ``cache=True``, inside the
#: child's scratch directory.
NUMBA_CACHE_DIRNAME = "numba-cache"


def point_numba_at_scratch(scratch_dir):
    """Give numba a cache folder this child can write: one in its scratch directory.

    numba keeps what a library compiles with ``cache=True`` beside the
    library's source, else under HOME, and refuses to import the library when
    it can write to neither ("cannot cache function ...: no locator
    available"). Under an execution user both belong to the account the
    sandbox runs as, so pythermalcomfort (``curio.weather``) failed at import.
    The scratch directory is made for this run and removed when it ends, so
    the cache lasts one run and no later run, or user, picks it up.
    """
    folder = os.path.join(scratch_dir, NUMBA_CACHE_DIRNAME)
    os.environ["NUMBA_CACHE_DIR"] = folder
    # numba reads the variable when it is first imported; one the zygote
    # already holds is told directly.
    config = sys.modules.get("numba.core.config")
    if config is not None:
        config.CACHE_DIR = folder


def main(request, namespace_factory, *, uid=None, gid=None, require_seccomp=False,
         zygote_pid=None, place=None, descriptors=(), groups=None):
    """Full child lifecycle: confine, run, write, exit. Never returns.

    Uses ``os._exit`` so no ``atexit`` handler inherited from the parent runs in
    the child. In particular the sandbox registers one that kills the whole
    process group (``sandbox/server.py::_kill_descendants``), which a normal
    exit here would fire against its siblings.

    *descriptors* are the files the request was sent with, at the numbers
    this process holds them at (:func:`_take_descriptors`).
    """
    # A child that dies on a signal writes no manifest, so the parent can only
    # report "killed by signal 11". faulthandler turns that into a Python
    # traceback on the inherited stderr, which reaches the sandbox log. Cheap,
    # and it is the difference between diagnosing a native crash and guessing
    # at it: the fd-closing bug above presented only as signal 11.
    with contextlib.suppress(Exception):
        import faulthandler

        faulthandler.enable()

    scratch_dir = request["scratch_dir"]
    try:
        request = _take_descriptors(request, descriptors)
        confine(
            limits=request.get("limits") or {},
            uid=uid,
            gid=gid,
            scratch_dir=scratch_dir,
            require_seccomp=require_seccomp,
            work_dir=request.get("work_dir"),
            overlay_dir=request.get("overlay_dir"),
            zygote_pid=zygote_pid,
            place=place,
            groups=groups,
        )
        point_numba_at_scratch(scratch_dir)
        if not isinstance(request.get("read"), dict):
            # Each DuckDB database node code opens spills in a folder of its
            # own in this run's scratch directory, which this account can
            # write, the working folder unchanged.
            duckdb_spills_in(scratch_dir)
    except BaseException:
        import traceback
        with contextlib.suppress(Exception):
            write_result(
                {"ok": False, "stdout": [], "stderr": traceback.format_exc(),
                 "output": None, "imports": []},
                scratch_dir,
            )
        os._exit(3)

    try:
        read = request.get("read")
        if isinstance(read, dict):
            manifest = run_read(read, scratch_dir)
        else:
            manifest = run_node(request, namespace_factory)
        try:
            write_result(manifest, scratch_dir)
        except OSError as unwritten:
            if not isinstance(read, dict) or unwritten.errno is None:
                raise
            # A read's result is its own: one it cannot write says nothing of
            # the files it read. The sandbox log says why.
            with contextlib.suppress(Exception):
                print(f"[read] its result could not be written: {unwritten}", file=sys.stderr, flush=True)
            os._exit(RESULT_NOT_WRITTEN)
    # Whatever escapes the run, a node's sys.exit() included, ends the child
    # here: nothing below a fork may run the zygote's code.
    except BaseException:
        os._exit(4)
    os._exit(0)


def _take_descriptors(request, descriptors):
    """*request* with each file its read takes open (``reads.HELD_FILE``)
    named by the number this process holds its descriptor at: the request
    names each by its place among *descriptors*, the files it was sent with,
    which the fork left at the numbers the zygote took them at
    (``zygote._read_request``). They are not moved to numbers of their own: a
    library the zygote imported may hold any number, and a descriptor moved
    onto one would close it under that library."""
    read = request.get("read")
    if not descriptors or not isinstance(read, dict):
        return request
    from utk_curio.sandbox.reads import HELD_FILE

    inputs = [
        {**spec, "fd": descriptors[spec["held"]]} if isinstance(spec, dict) and spec.get("kind") == HELD_FILE
        else spec
        for spec in read.get("inputs") or []
    ]
    return {**request, "read": {**read, "inputs": inputs}}


def run_read(read, scratch_dir):
    """What a read's child does in place of a node's run, once confined: the
    read ``read`` names (``reads.run_in_a_child``), with GDAL's block cache
    held to the read's share (``reads.GDAL_CACHE_MB``). No node code runs."""
    from utk_curio.sandbox import reads

    os.environ["GDAL_CACHEMAX"] = str(reads.GDAL_CACHE_MB)
    return reads.run_in_a_child(read, scratch_dir)

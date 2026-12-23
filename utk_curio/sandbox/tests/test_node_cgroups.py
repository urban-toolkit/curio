"""Isolated nodes' memory as a cgroup limit, in the parts that run anywhere.

``isolation/node_cgroups.py`` writes cgroups only where a container may
arrange its own: Linux, root, a read-write cgroup v2 mount, and private cgroup
and process namespaces. Anywhere else, a write could move every process of a
host, so :func:`unavailable` is a pure function of what it reads, handed in
here, and each case names why nodes keep the address-space cap.

The rest is what a run's place says of it: a node stopped at its budget is
told its budget, and a SIGKILL with no budget reached is a signal like any
other. A zygote gives its nodes the limit the sandbox's start laid out, and
tries again for each run where that failed. And a zygote whose children have a
cgroup leaves their allocators as the sandbox server set them.

What needs a container's cgroups is in ``test_isolation_linux.py``.

Run:  pytest utk_curio/sandbox/tests/test_node_cgroups.py -v
"""

import pytest

#: /proc/self/mountinfo as a container with writable cgroups reads it.
MOUNTINFO_RW = (
    "1078 1077 0:84 / / rw,relatime - overlay overlay rw,lowerdir=/l,upperdir=/u,workdir=/w\n"
    "1083 1081 0:30 / /sys/fs/cgroup rw,nosuid,nodev,noexec,relatime - cgroup2 cgroup rw,nsdelegate\n"
)
#: The same container without Docker's writable-cgroups option.
MOUNTINFO_RO = MOUNTINFO_RW.replace("/sys/fs/cgroup rw,", "/sys/fs/cgroup ro,")
#: A host on cgroup v1: a tmpfs at /sys/fs/cgroup, a mount per controller below it.
MOUNTINFO_V1 = (
    "25 22 0:23 / /sys/fs/cgroup ro,nosuid,nodev,noexec shared:9 - tmpfs tmpfs ro,mode=755\n"
    "30 25 0:27 / /sys/fs/cgroup/memory rw,nosuid,nodev,noexec shared:13 - cgroup cgroup rw,memory\n"
)

#: A container's own namespaces, any inode but the host's.
PRIVATE_CGROUP_NAMESPACE = 4026532610
PRIVATE_PID_NAMESPACE = 4026532611

CONTAINER = {
    "platform": "linux",
    "euid": 0,
    "mountinfo": MOUNTINFO_RW,
    "cgroup_namespace": PRIVATE_CGROUP_NAMESPACE,
    "pid_namespace": PRIVATE_PID_NAMESPACE,
    "own_cgroup": "/",
    "controllers": "cpuset cpu io memory hugetlb pids rdma misc",
}


def test_a_private_writable_cgroup_v2_mount_as_root_holds_nodes():
    from utk_curio.sandbox.isolation import node_cgroups

    assert node_cgroups.unavailable(**CONTAINER) is None
    # And once laid out, from its servers' cgroup.
    assert node_cgroups.unavailable(**{**CONTAINER, "own_cgroup": "/curio"}) is None


@pytest.mark.parametrize("change,reason", [
    ({"platform": "darwin"}, "no-linux"),
    ({"platform": "win32"}, "no-linux"),
    ({"euid": 1000}, "not-root"),
    ({"mountinfo": MOUNTINFO_V1}, "no-cgroup2"),
    ({"mountinfo": ""}, "no-cgroup2"),
    ({"cgroup_namespace": 0xEFFFFFFB}, "host-namespace"),
    ({"pid_namespace": 0xEFFFFFFC}, "host-pid-namespace"),
    ({"mountinfo": MOUNTINFO_RO}, "read-only"),
    ({"own_cgroup": "/../../system.slice/docker-1f2e.scope"}, "outside"),
    ({"controllers": "cpuset cpu io pids"}, "no-memory"),
])
def test_each_missing_condition_keeps_the_address_space_cap_and_says_why(change, reason):
    from utk_curio.sandbox.isolation import node_cgroups

    assert node_cgroups.unavailable(**{**CONTAINER, **change}) == reason
    assert node_cgroups.REASONS[reason]


def test_a_root_launch_in_the_hosts_namespaces_writes_nothing_even_where_it_could():
    """Root on a host, its cgroup2 mount read-write: the one case where a write
    would reach every process of the host."""
    from utk_curio.sandbox.isolation import node_cgroups

    host = {**CONTAINER, "cgroup_namespace": 0xEFFFFFFB, "pid_namespace": 0xEFFFFFFC,
            "own_cgroup": "/user.slice/user-0.slice/session-1.scope"}
    assert node_cgroups.unavailable(**host) == "host-namespace"


def test_every_reason_is_short_enough_for_the_monitor():
    from utk_curio.sandbox.isolation import node_cgroups

    for key, words in node_cgroups.REASONS.items():
        assert 0 < len(words) <= 120, key


@pytest.mark.parametrize("failing,reason,tried", [
    ("lay_out", "layout", ["lay_out"]),
    ("try_a_place", "places", ["lay_out", "try_a_place"]),
])
def test_a_zygotes_start_keeps_what_the_sandboxs_start_said(monkeypatch, failing, reason, tried):
    """The sandbox lays out the container's cgroups as it starts, then tries
    a run's. Where either failed, a zygote's start tries neither in the
    sandbox again: /version and /monitor say the address-space cap, for the
    reason the start gave, until a node ran in a cgroup, which the zygote
    itself tries to make for each run
    (:func:`test_a_zygote_with_no_places_tries_to_make_them_for_each_run`)."""
    import errno

    from utk_curio.sandbox.isolation import lifecycle, node_cgroups

    tries = []

    def step(name):
        def attempt(*_args, **_kwargs):
            tries.append(name)
            if name == failing:
                raise OSError(errno.EBUSY, "Device or resource busy")
        return attempt

    monkeypatch.setattr(node_cgroups, "unavailable", lambda **_: None)
    monkeypatch.setattr(node_cgroups, "lay_out", step("lay_out"))
    monkeypatch.setattr(node_cgroups, "try_a_place", step("try_a_place"))
    monkeypatch.setattr(lifecycle, "_laid_out", None)
    monkeypatch.setattr(lifecycle, "_memory", None)
    failed = (node_cgroups.ADDRESS_SPACE, reason)
    started = lifecycle.lay_out_at_start(4096)
    assert started == failed
    assert lifecycle.memory_limit() == failed
    assert lifecycle._choose_node_memory(None) == failed
    assert tries == tried, f"the start and a zygote's start tried {tries}"


def _busy_container(monkeypatch, root, seconds):
    """A container's cgroups in the folder *root*, whose own cgroup is busy
    for *seconds*, as while a process ends there: it is listed no more, and
    the kernel hands no controller down yet. Meanwhile another, 42, starts
    there. Returns what was handed down."""
    import errno
    import time

    from utk_curio.sandbox.isolation import node_cgroups

    for folder in (root, root / node_cgroups.NODES):
        folder.mkdir(exist_ok=True)
        (folder / "cgroup.controllers").write_text("cpu memory pids\n")
    (root / "cgroup.procs").write_text("")
    ends = time.monotonic() + seconds
    handed = {}

    def enable(path, names):
        if path == str(root) and time.monotonic() < ends:
            (root / "cgroup.procs").write_text("42\n")
            raise OSError(errno.EBUSY, "Device or resource busy")
        handed[path] = names

    monkeypatch.setattr(node_cgroups, "_enable", enable)
    return handed


def test_the_layout_waits_for_a_process_that_is_ending(monkeypatch, tmp_path):
    """A health check that runs as the sandbox starts keeps the container's
    own cgroup busy for a moment. The start waits for it, rather than say its
    nodes get the address-space cap, at which a deploy stops."""
    from utk_curio.sandbox.isolation import node_cgroups

    handed = _busy_container(monkeypatch, tmp_path, seconds=0.3)
    node_cgroups.lay_out(str(tmp_path))
    assert handed == {str(tmp_path): ["memory", "pids"],
                      str(tmp_path / node_cgroups.NODES): ["memory", "pids"]}
    assert (tmp_path / node_cgroups.SERVERS / "cgroup.procs").read_text() == "42"


def test_the_layout_gives_up_on_a_cgroup_that_stays_busy(monkeypatch, tmp_path):
    """The sandbox serves only once the layout ends, so the wait has an end."""
    import errno

    from utk_curio.sandbox.isolation import node_cgroups

    handed = _busy_container(monkeypatch, tmp_path, seconds=3600)
    monkeypatch.setattr(node_cgroups, "_LAYOUT_WAIT_SECONDS", 0.05)
    with pytest.raises(OSError) as caught:
        node_cgroups.lay_out(str(tmp_path))
    assert caught.value.errno == errno.EBUSY, caught.value
    assert handed == {}


def test_a_zygote_with_no_places_tries_to_make_them_for_each_run(monkeypatch, tmp_path, capfd):
    """The container's own cgroup stays busy past the sandbox's start, the
    zygote's and its first two runs. Those runs keep the address-space cap,
    said once, and the third and every run after it get a place. No try
    waits: the zygote keeps every other run's deadline meanwhile. A later run
    that gets no place is said too."""
    import errno

    from utk_curio.sandbox.isolation import node_cgroups, zygote

    waits, took = [], []

    def lay_out(wait=None):
        waits.append(wait)
        if len(waits) < 4:
            raise OSError(errno.EBUSY, "Device or resource busy")

    class Places:
        def __init__(self, memory_mb, pids_max=None):
            if len(waits) < 4:
                raise FileNotFoundError(errno.ENOENT, "No such file or directory", "/sys/fs/cgroup/nodes")

        def take(self, memory_mb):
            if len(took) == 4:
                raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
            return f"a place at {memory_mb} MB"

    def five_runs(self):
        for _ in range(5):
            took.append(self._take_place(4096))

    monkeypatch.setattr(node_cgroups, "lay_out", lay_out)
    monkeypatch.setattr(node_cgroups, "Places", Places)
    monkeypatch.setattr(zygote.Zygote, "warm_up", lambda self: None)
    monkeypatch.setattr(zygote.Zygote, "bind", lambda self: None)
    monkeypatch.setattr(zygote.Zygote, "serve_forever", five_runs)
    zygote.main(["--socket", str(tmp_path / "zygote.sock"), "--cgroup-memory-mb", "4096"])

    assert took == [None, None, "a place at 4096 MB", "a place at 4096 MB", None]
    assert waits == [0, 0, 0, 0], "its start and each run until one had a place try once, with no wait"
    said = [line for line in capfd.readouterr().err.splitlines() if "a run got no cgroup" in line]
    assert len(said) == 2 and "busy" in said[0] and "unavailable" in said[1], said


def test_a_zygote_is_asked_for_places_only_where_the_container_can_hold_them(monkeypatch, tmp_path):
    """A zygote asked for places lays out the cgroups where that is not done
    yet, which on a host would move every process of the host. So of all the
    reasons a start gives for the address-space cap, only the two of a setup
    that failed on the way have the zygote try again."""
    import subprocess
    from types import SimpleNamespace

    from utk_curio.sandbox.isolation import lifecycle, node_cgroups

    config = SimpleNamespace(socket_path=str(tmp_path / "zygote.sock"), limits={"memory_mb": 4096})
    commands = {}

    def spawn(command, **_kwargs):
        commands[lifecycle._laid_out[1]] = command
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr(lifecycle, "subprocess", SimpleNamespace(Popen=spawn, PIPE=subprocess.PIPE))
    monkeypatch.setattr(lifecycle, "_wait_for_ready", lambda process, socket_path: None)
    monkeypatch.setattr(lifecycle, "_started_with", None)
    for reason in node_cgroups.REASONS:
        monkeypatch.setattr(lifecycle, "_process", None)
        monkeypatch.setattr(lifecycle, "_memory", None)
        monkeypatch.setattr(lifecycle, "_laid_out", (node_cgroups.ADDRESS_SPACE, reason))
        lifecycle.ensure_running(config, require_seccomp=False)

    assert set(commands) == set(node_cgroups.REASONS)
    asked = {reason for reason, command in commands.items() if "--cgroup-memory-mb" in command}
    assert asked == {"layout", "places"}


def test_memory_events_are_read_as_counters():
    from utk_curio.sandbox.isolation import node_cgroups

    events = "low 0\nhigh 0\nmax 18\noom 1\noom_kill 3\n"
    assert node_cgroups.counters(events) == {"low": 0, "high": 0, "max": 18, "oom": 1, "oom_kill": 3}
    assert node_cgroups.counters("") == {}


LIMITS = {"memory_mb": 24576, "cpu_seconds": 300}


def _describe(**kwargs):
    from utk_curio.sandbox.isolation import supervisor

    return supervisor.describe_child_death(wall_timeout=300, limits=LIMITS, **kwargs)


def test_a_node_stopped_at_its_budget_is_told_its_budget():
    from utk_curio.sandbox.isolation import supervisor

    memory = {"limit": "cgroup", "budget_hit": True, "peak_bytes": None}
    message = _describe(exit_code=None, signal_number=9, timed_out=False, memory=memory)
    assert message.startswith(
        "This node used more than its memory budget of 24576 MB (--exec-memory-mb), so it was stopped."
    ), message
    assert "peak" not in message
    assert supervisor.classify_child_death(None, 9, False, memory=memory) == "oom"


def test_where_the_kernel_says_the_peak_the_message_names_it():
    memory = {"limit": "cgroup", "budget_hit": True, "peak_bytes": 24576 * 1024 * 1024}
    message = _describe(exit_code=None, signal_number=9, timed_out=False, memory=memory)
    assert "Its peak was 24576 MB." in message, message


def test_a_sigkill_with_no_budget_reached_reads_signal_9():
    """The place's memory.events tells the two apart, so a node killed for
    another reason is not told it ran out of memory."""
    from utk_curio.sandbox.isolation import supervisor

    memory = {"limit": "cgroup", "budget_hit": False, "peak_bytes": None}
    message = _describe(exit_code=None, signal_number=9, timed_out=False, memory=memory)
    assert message == "This node was killed by signal 9.", message
    assert supervisor.classify_child_death(None, 9, False, memory=memory) == "signal"


def test_a_deadline_is_still_a_deadline_in_a_place():
    memory = {"limit": "cgroup", "budget_hit": False, "peak_bytes": None}
    message = _describe(exit_code=None, signal_number=9, timed_out=True, memory=memory)
    assert "--exec-timeout" in message


def test_under_a_cgroup_the_zygote_leaves_the_servers_allocators():
    """The address-space cap's fitting (the arena cap, Arrow on glibc) is the
    cap's alone: under a cgroup the children keep what the server has, an
    operator's own pool among it, with Transformers' kernels from the Hugging
    Face Hub off, as always (``test_no_hub_kernels.py``)."""
    from utk_curio.sandbox.isolation import lifecycle, node_cgroups

    server = {"MALLOC_ARENA_MAX": "96", "ARROW_DEFAULT_MEMORY_POOL": "mimalloc", "PATH": "/bin"}
    env = lifecycle.zygote_environment({"memory_mb": 4096}, server, memory_limit=node_cgroups.CGROUP)
    assert env == {**server, "USE_HUB_KERNELS": "NO"}
    capped = lifecycle.zygote_environment({"memory_mb": 4096}, server,
                                          memory_limit=node_cgroups.ADDRESS_SPACE)
    assert (capped["MALLOC_ARENA_MAX"], capped["ARROW_DEFAULT_MEMORY_POOL"]) == ("16", "system")

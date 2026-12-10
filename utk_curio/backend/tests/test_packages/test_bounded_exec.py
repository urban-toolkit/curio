"""A bounded child gets its limits after exec, never from a ``preexec_fn``.

``preexec_fn`` runs Python in the forked copy of a threaded process, and a lock
another thread held at the fork stays held in that copy, so the child can hang
before exec with the parent waiting on it for good. CI caught it in
``test_invocation_waits_out_the_replace_window``: the invocation's child was
still a copy of pytest, parked on a futex. ``bounded_exec`` execs a fresh
interpreter first, which sets the limits and then execs the real command.

Asked to switch accounts and started as uid 0, that interpreter switches to
the uid and gid its bounds name, with no supplementary group, and execs the
command only once ``getresuid``, ``getresgid`` and ``getgroups`` show the
switch took. A switch it cannot make, one to uid or gid 0, or a limit it
cannot set before a switch, ends it with exit 126 and one line on stderr,
and the command never starts. The tests of
the switch run as uid 0, as the unit job runs them in the CI image, which
carries ``curio-exec``. The one of a switch that cannot be made starts the
helper through a starter of its own, which takes CAP_SETUID and CAP_SETGID
away first.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.infrastructure import bounded_exec
from utk_curio.backend.app.packages.infrastructure import workspace as build_workspace
from utk_curio.backend.app.packages.infrastructure.workspace import WorkerLimits


@pytest.fixture(autouse=True)
def runs_on_posix():
    """Each test here runs on POSIX, which has the rlimits: anywhere else it
    fails, never skips."""
    if os.name != "posix":
        pytest.fail("POSIX rlimits")


# The whole packages tree: its modules sit in layer directories now.
PACKAGES = Path(build_workspace.__file__).resolve().parents[1]

#: Created by the Dockerfile, as the deployments' execution account.
EXEC_USER = "curio-exec"

#: CAP_SETGID (6) and CAP_SETUID (7), the capabilities a switch of account takes.
SWITCH_CAPABILITIES = (1 << 6) | (1 << 7)

#: The command the switch tests hand the helper. It prints its real, effective
#: and saved uids and gids, its supplementary groups, and its permitted and
#: effective capability sets, as JSON.
PRINTS_ITS_IDS = [sys.executable, "-I", "-c", (
    "import json, os\n"
    "sets = dict(line.split(':', 1) for line in open('/proc/self/status') if line.startswith('Cap'))\n"
    "print(json.dumps({'uids': os.getresuid(), 'gids': os.getresgid(), 'groups': os.getgroups(),\n"
    "                  'permitted': int(sets['CapPrm'], 16), 'effective': int(sets['CapEff'], 16)}))\n"
)]

#: Run as ``python -I -S -c WITHOUT_THE_SWITCH <argv...>``. It takes CAP_SETGID
#: and CAP_SETUID out of its bounding set and out of its effective, permitted,
#: inheritable and ambient sets, then execs *argv*, which, started as uid 0,
#: holds neither. A call that fails ends it with exit 3 and one line on stderr.
WITHOUT_THE_SWITCH = r"""
import ctypes, errno, os, sys
CAP_SETGID, CAP_SETUID = 6, 7
PR_CAPBSET_DROP, PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL = 24, 47, 4
LINUX_CAPABILITY_VERSION_3 = 0x20080522
libc = ctypes.CDLL("libc.so.6", use_errno=True)


def failed(call):
    sys.stderr.write("the starter's %s failed: %s\n" % (call, os.strerror(ctypes.get_errno())))
    os._exit(3)


class Header(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class Sets(ctypes.Structure):
    _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32),
                ("inheritable", ctypes.c_uint32)]


for capability in (CAP_SETGID, CAP_SETUID):
    if libc.prctl(PR_CAPBSET_DROP, capability, 0, 0, 0) != 0:
        failed("PR_CAPBSET_DROP")
header, sets = Header(LINUX_CAPABILITY_VERSION_3, 0), (Sets * 2)()
if libc.capget(ctypes.byref(header), sets) != 0:
    failed("capget")
kept = ~((1 << CAP_SETGID) | (1 << CAP_SETUID)) & 0xFFFFFFFF
sets[0].effective &= kept
sets[0].permitted &= kept
sets[0].inheritable &= kept
if libc.capset(ctypes.byref(header), sets) != 0:
    failed("capset")
if libc.prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) != 0 and ctypes.get_errno() != errno.EINVAL:
    failed("PR_CAP_AMBIENT_CLEAR_ALL")
os.execv(sys.argv[1], sys.argv[1:])
"""


def _run(argv, bounds):
    return subprocess.run(
        bounded_exec.bounded_argv(argv, bounds), capture_output=True, text=True, timeout=60,
    )


class TestTheCommandStartsBounded:
    def test_its_limits_are_set_before_it_runs(self):
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = min(64, soft)
        out = _run(
            [sys.executable, "-c",
             "import resource; print(resource.getrlimit(resource.RLIMIT_NOFILE))"],
            {"rlimits": [[resource.RLIMIT_NOFILE, target]]},
        )
        assert out.returncode == 0, out.stderr
        assert out.stdout.strip() == str((target, target))

    def test_it_is_the_command_itself_not_a_child_of_the_trampoline(self):
        # exec replaces the trampoline, so killing the pid Popen returned kills
        # the command, as it did before.
        proc = subprocess.Popen(
            bounded_exec.bounded_argv(
                [sys.executable, "-c", "import os, sys; sys.stdout.write(str(os.getpid()))"],
                {"rlimits": []},
            ),
            stdout=subprocess.PIPE, text=True,
        )
        out, _ = proc.communicate(timeout=60)
        assert out == str(proc.pid)

    def test_a_missing_command_says_so_and_exits_127(self):
        out = _run(["/nonexistent/curio-worker"], {"rlimits": []})
        assert out.returncode == 127
        assert "cannot start /nonexistent/curio-worker" in out.stderr

    def test_the_bounds_can_be_read_back(self):
        argv = bounded_exec.bounded_argv(["pip", "install"], {"rlimits": [[1, 2]], "drop": [5, 6]})
        assert bounded_exec.bounds_of(argv) == {"rlimits": [[1, 2]], "drop": [5, 6]}
        assert bounded_exec.command_of(argv) == ["pip", "install"]
        assert bounded_exec.bounds_of(["pip", "install"]) is None


class TestRunWorker:
    def test_it_passes_no_preexec_fn(self, tmp_path, monkeypatch):
        seen: dict = {}

        class _Stop(Exception):
            pass

        def _popen(argv, **kwargs):
            seen["argv"], seen["kwargs"] = argv, kwargs
            raise _Stop

        monkeypatch.setattr(build_workspace.subprocess, "Popen", _popen)
        ws = build_workspace.create_workspace("bounded-exec-test")
        try:
            with pytest.raises(_Stop):
                build_workspace.run_worker(
                    ws, [sys.executable, "-c", "pass"], limits=WorkerLimits(wall_time_seconds=5.0),
                )
        finally:
            build_workspace.destroy_workspace(ws)
        assert "preexec_fn" not in seen["kwargs"]
        bounds = bounded_exec.bounds_of(seen["argv"])
        assert bounds is not None and bounds["rlimits"]
        assert bounded_exec.command_of(seen["argv"]) == [sys.executable, "-c", "pass"]


def test_nothing_in_the_package_runtime_forks_with_a_preexec_fn():
    # A new subprocess call reaching for preexec_fn would bring the hang back.
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(PACKAGES.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"\bpreexec_fn\s*=", line)
    ]
    assert offenders == []


@pytest.fixture
def execution_account():
    """``(uid, gid)`` of ``curio-exec``. The helper switches accounts only
    when it starts as uid 0, as the unit job starts these tests in the CI
    image."""
    import pwd

    if os.getuid() != 0:
        pytest.fail("these tests start the helper as uid 0, as the unit job starts them in the CI image")
    account = pwd.getpwnam(EXEC_USER)
    return account.pw_uid, account.pw_gid


def _started_without_the_switch(argv):
    """*argv*, run through :data:`WITHOUT_THE_SWITCH`."""
    return subprocess.run(
        [sys.executable, "-I", "-S", "-c", WITHOUT_THE_SWITCH, *argv],
        capture_output=True, text=True, timeout=60,
    )


def _assert_the_command_never_started(out, drop):
    """The helper ended with exit 126 and its one line on stderr, naming the
    account it could not switch to, and the command printed nothing."""
    assert (out.returncode, out.stdout) == (126, ""), (
        f"expected exit 126 with nothing printed: exit {out.returncode}, "
        f"printed {out.stdout!r}, stderr {out.stderr!r}"
    )
    assert out.stderr.count("\n") == 1 and out.stderr.endswith("\n"), out.stderr
    assert f"could not switch to its account, uid {drop[0]} and gid {drop[1]}" in out.stderr, out.stderr
    assert re.fullmatch(
        re.escape(f"Curio did not start the command: it could not switch to its account, uid {drop[0]} and gid {drop[1]} (")
        + r"[^\n]+\)\n",
        out.stderr,
    ), out.stderr


def test_a_drop_that_cannot_be_made_runs_nothing(execution_account):
    """Started as uid 0 without CAP_SETUID and CAP_SETGID, the helper cannot
    switch to the account it is given: it exits 126 with one line on stderr,
    and the command never starts."""
    alone = _started_without_the_switch(PRINTS_ITS_IDS)
    assert alone.returncode == 0, alone.stderr
    seen = json.loads(alone.stdout)
    assert seen["uids"] == [0, 0, 0], seen
    assert not (seen["permitted"] | seen["effective"]) & SWITCH_CAPABILITIES, (
        f"the starter left CAP_SETUID or CAP_SETGID: {seen}"
    )

    drop = list(execution_account)
    out = _started_without_the_switch(
        bounded_exec.bounded_argv(PRINTS_ITS_IDS, {"rlimits": [], "drop": drop}),
    )
    _assert_the_command_never_started(out, drop)


@pytest.mark.parametrize("zero", ["uid", "gid", "both"])
def test_a_drop_to_uid_or_gid_zero_runs_nothing(execution_account, zero):
    """A drop whose uid or gid is 0 is refused before any switch: exit 126
    with one line on stderr, and the command never starts."""
    uid, gid = execution_account
    drop = [0 if zero in ("uid", "both") else uid, 0 if zero in ("gid", "both") else gid]
    out = _run(PRINTS_ITS_IDS, {"rlimits": [], "drop": drop})
    _assert_the_command_never_started(out, drop)


def test_a_limit_that_cannot_be_set_before_a_drop_runs_nothing(execution_account):
    """Asked to switch accounts and started as uid 0, the helper sets every
    limit it is given before the switch, or runs nothing: a limit the system
    refuses, here more open files than any process may hold (``fs.nr_open``
    is at most 2**31 - 64), ends it with exit 126 and one line on stderr
    that names the limit, and the command never starts. With no switch the
    same limit is left as it is, and the command runs."""
    import resource

    beyond = 2 ** 31
    out = _run(PRINTS_ITS_IDS, {"rlimits": [[resource.RLIMIT_NOFILE, beyond]], "drop": list(execution_account)})
    assert (out.returncode, out.stdout) == (126, ""), (
        f"expected exit 126 with nothing printed: exit {out.returncode}, "
        f"printed {out.stdout!r}, stderr {out.stderr!r}"
    )
    assert out.stderr.count("\n") == 1 and out.stderr.endswith("\n"), out.stderr
    assert f"could not set its limit RLIMIT_NOFILE to {beyond}" in out.stderr, out.stderr
    assert re.fullmatch(
        re.escape(f"Curio did not start the command: it could not set its limit RLIMIT_NOFILE to {beyond} (")
        + r"[^\n]+\)\n",
        out.stderr,
    ), out.stderr

    unswitched = _run(PRINTS_ITS_IDS, {"rlimits": [[resource.RLIMIT_NOFILE, beyond]]})
    assert unswitched.returncode == 0, unswitched.stderr
    assert json.loads(unswitched.stdout)["uids"] == [0, 0, 0], unswitched.stdout


def test_a_drop_takes_and_is_checked(execution_account):
    """A drop that takes: the command runs with the account's uid and gid as
    its real, effective and saved ids, and with no supplementary group."""
    uid, gid = execution_account
    out = _run(PRINTS_ITS_IDS, {"rlimits": [], "drop": [uid, gid]})
    assert out.returncode == 0, out.stderr
    seen = json.loads(out.stdout)
    assert (seen["uids"], seen["gids"], seen["groups"]) == ([uid] * 3, [gid] * 3, []), seen

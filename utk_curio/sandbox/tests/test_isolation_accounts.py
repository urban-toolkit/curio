"""Each account's node code runs as a system account of its own.

The numbers (``isolation/accounts.py``) are checked here on any platform.
The runs themselves are checked on Linux as the CI image runs them, started
as the system's first account with ``curio-exec`` there, where each run
switches to the account it serves.
"""

import contextlib
import importlib
import os
import stat
import sys
import threading
import time
from xml.sax.saxutils import escape

import pytest

#: The execution account the CI image makes.
EXEC_USER = "curio-exec"

try:  # pragma: no cover - probe
    importlib.import_module("pyseccomp")

    HAS_PYSECCOMP = True
except Exception:  # pragma: no cover - probe
    HAS_PYSECCOMP = False

#: The longest any wait of these tests lasts, in seconds.
WAIT = 15

#: What a canary file holds.
CANARY = "the canary of an account"

#: The header the backend names the account a read is made for in, then the
#: owners it reads for (``accounts.ACCOUNT_HEADER``).
ACCOUNT_HEADER = "X-Curio-Account"

#: A layer whose cells come from another GeoTIFF, as a mosaic's layer is made.
LAYER = """<VRTDataset rasterXSize="4" rasterYSize="3">
  <SRS>EPSG:32618</SRS>
  <GeoTransform>580000.0, 10.0, 0.0, 4520000.0, 0.0, -10.0</GeoTransform>
  <VRTRasterBand dataType="Byte" band="1">
    <SimpleSource>
      <SourceFilename relativeToVRT="0">{source}</SourceFilename>
      <SourceBand>1</SourceBand>
      <SrcRect xOff="0" yOff="0" xSize="4" ySize="3"/>
      <DstRect xOff="0" yOff="0" xSize="4" ySize="3"/>
    </SimpleSource>
  </VRTRasterBand>
</VRTDataset>
"""


def test_each_account_has_a_uid_of_its_own_in_a_fixed_range():
    from utk_curio.sandbox.isolation import accounts

    assert accounts.uid_of("guest") == 2_000_000
    assert accounts.uid_of("1") == 2_000_001
    assert accounts.uid_of("41") == 2_000_041
    assert accounts.uid_of("42") == 2_000_042
    assert accounts.uid_of("16777214") == 18_777_214
    for key in ("guest", "1", "41", "16777214"):
        assert accounts.in_range(accounts.uid_of(key))
    assert accounts.NO_ACCOUNT == 18_777_215
    assert accounts.in_range(accounts.NO_ACCOUNT)
    for outside in (0, 999, 1_999_999, 35_554_432, True, "2000041", None):
        assert not accounts.in_range(outside)


@pytest.mark.parametrize("key", ["", "0", "041", "+41", " 41", "16777215", "ci-exec-user-boundary",
                                 "²", None, 41, "Guest"])
def test_a_key_that_names_no_account_is_refused(key):
    from utk_curio.sandbox.isolation import accounts

    with pytest.raises(accounts.NotAnAccount):
        accounts.uid_of(key)


def test_a_runs_groups_are_the_execution_group_and_those_of_the_owners_it_reads_for():
    from utk_curio.sandbox.isolation import accounts

    assert accounts.groups_for("42", execution_gid=998) == [998]
    assert accounts.groups_for("42", ["41"], execution_gid=998) == [998, 2_000_041]
    # Its own key, a key that names no account and a repeat are left out.
    assert accounts.groups_for("42", ["42", "ci-x", "41", "41"], execution_gid=998) == [998, 2_000_041]
    many = [str(n) for n in range(1, 20)]
    assert len(accounts.groups_for("42", many, execution_gid=998)) == 1 + accounts.MAX_OWNERS
    assert accounts.identity("42", ["41"], execution_gid=998) == {
        "uid": 2_000_042, "gid": 2_000_042, "groups": [998, 2_000_041],
    }


@pytest.mark.parametrize("given", [
    None,
    {},
    {"uid": 0, "gid": 0, "groups": [998]},
    {"uid": 999, "gid": 998, "groups": [998]},
    {"uid": 5, "gid": 5, "groups": [998]},
    {"uid": 2_000_041, "gid": 2_000_042, "groups": [998]},
    {"uid": 2_000_041, "gid": 2_000_041, "groups": [0]},
    {"uid": 2_000_041, "gid": 2_000_041, "groups": [998, 7]},
    {"uid": 2_000_041, "gid": 2_000_041, "groups": "998"},
    {"uid": True, "gid": True, "groups": []},
    {"uid": 2_000_041, "gid": 2_000_041, "groups": [998] + [2_000_001 + n for n in range(9)]},
])
def test_an_identity_outside_the_range_is_refused(given):
    from utk_curio.sandbox.isolation import accounts

    assert accounts.refusal(given, execution=(999, 998))


def test_an_identity_whose_uid_is_the_execution_accounts_is_refused_in_those_words():
    """A uid of the range that is the execution account's own is refused, in
    words that say so."""
    from utk_curio.sandbox.isolation import accounts

    assert accounts.refusal(
        {"uid": 2_000_041, "gid": 2_000_041, "groups": [998]}, execution=(2_000_041, 998),
    ) == "the run's uid 2000041 is the execution account's"


def test_an_identity_of_the_range_is_taken():
    from utk_curio.sandbox.isolation import accounts

    assert accounts.refusal({"uid": 2_000_041, "gid": 2_000_041, "groups": [998]}, execution=(999, 998)) is None
    assert accounts.refusal(
        {"uid": 2_000_042, "gid": 2_000_042, "groups": [998, 2_000_041]}, execution=(999, 998),
    ) is None
    assert accounts.refusal(
        {"uid": accounts.NO_ACCOUNT, "gid": accounts.NO_ACCOUNT, "groups": [998]}, execution=(999, 998),
    ) is None


def test_a_run_names_its_account_and_its_own_folders_in_its_environment():
    from utk_curio.sandbox.isolation import accounts

    assert accounts.run_environment(2_000_041, "/scratch/exec-1") == {
        "HOME": "/scratch/exec-1", "TMPDIR": "/scratch/exec-1",
        "USER": "curio-2000041", "LOGNAME": "curio-2000041",
    }


def test_a_reads_header_names_its_account_then_the_owners_it_reads_for():
    from utk_curio.sandbox.isolation import accounts

    assert accounts.ACCOUNT_HEADER == ACCOUNT_HEADER
    assert accounts.header_of("42", ["41"]) == "42,41"
    assert accounts.header_of("41") == "41"
    assert accounts.read_for("42,41") == ("42", ["41"])
    assert accounts.read_for("41") == ("41", [])
    assert accounts.read_for("") == (None, [])
    assert accounts.read_for(None) == (None, [])


@pytest.mark.parametrize("number, said", [
    ("EMFILE", "cannot be prepared now"),
    ("ENOMEM", "cannot be prepared now"),
    ("EPERM", "is not ready for it"),
])
def test_a_run_whose_accounts_folder_cannot_be_prepared_now_says_so(tmp_path, monkeypatch, number, said):
    """A run whose preparation of its account's folder meets an error of an
    open that cannot be made now (``reads.CANNOT_OPEN_NOW``), out of open
    files or out of memory, does not run, in words that say its account's
    folder cannot be prepared now; one that meets another error, here one
    of permission, in words that say the folder is not ready for it. Each
    account runs as a system account of its own here, whatever the platform
    (``runner.accounts_apply``)."""
    import errno
    from types import SimpleNamespace

    from utk_curio.sandbox.isolation import runner, supervisor

    code = getattr(errno, number)
    error = OSError(code, os.strerror(code))
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(runner, "accounts_apply", lambda config: True)
    prepared = []

    def prepare_account_work_dir(path, uid):
        prepared.append(uid)
        raise error

    monkeypatch.setattr(supervisor, "prepare_account_work_dir", prepare_account_work_dir)

    result = runner.execute_isolated(
        "    return 1\n", "", "curio.builtin/python-computation", "",
        launch_dir=str(tmp_path), save_dataset=False,
        config=SimpleNamespace(exec_uid=4242, exec_gid=4242), user_key="41",
    )

    assert prepared == [2_000_041], prepared
    assert result["stderr"] == f"This node did not run: its account's folder {said} ({error}).", result


# ---------------------------------------------------------------------------
# The runs, on Linux as the CI image starts the sandbox
# ---------------------------------------------------------------------------


class _Accounts:
    """What ``two_accounts`` gives a test: the zygote's *config*, the test's
    folder *base* with the shared data folder in it, *drop*, a folder every
    run may write in, and the *execution* account's entry."""

    def __init__(self, config, base, drop, execution):
        self.config = config
        self.base = base
        self.drop = drop
        self.execution = execution
        self.shared = str(base / "data")

    def folder(self, key) -> str:
        """The folder of the account *key*, ``exec-scratch/users/<key>``."""
        from utk_curio.sandbox.isolation import supervisor

        return supervisor.user_work_dir(self.shared, key)


@pytest.fixture
def two_accounts(tmp_path_factory, monkeypatch):
    """A zygote started as the CI image starts one: by the system's first
    account, with fork isolation and ``curio-exec`` as the execution
    account, so that each run switches to the system account of the account
    it serves; the tests run those of the keys ``"41"`` and ``"42"``. Its
    folder is open to every account to pass through up the chain, as
    ``isolated_dropped``'s is, and holds ``drop/`` (``1777``), where the
    tests and their runs leave each other what they must. Fails, never
    skips, where it cannot start so: the unit job's image starts it."""
    import pwd

    from utk_curio.sandbox.isolation import lifecycle, runner
    from utk_curio.sandbox.util.db import init_db, release_connection

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("these runs need Linux and a start by the system's first account, as in the CI image")
    try:
        execution = pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")

    base = tmp_path_factory.mktemp("accounts", numbered=True)
    current = base
    while str(current) != os.path.dirname(str(current)):
        mode = stat.S_IMODE(os.stat(current).st_mode)
        if not mode & stat.S_IXOTH:
            os.chmod(current, mode | stat.S_IXGRP | stat.S_IXOTH)
        current = current.parent
    drop = base / "drop"
    drop.mkdir()
    os.chmod(drop, 0o1777)

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(base))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(base / "data"))
    monkeypatch.setenv("CURIO_EXEC_SOCKET", str(base / "zygote.sock"))
    monkeypatch.setenv("CURIO_EXEC_TIMEOUT", "20")
    monkeypatch.setenv("CURIO_EXEC_MEMORY_MB", "256")
    monkeypatch.setenv("CURIO_EXEC_PARALLELISM", "4")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    release_connection()
    init_db()
    os.chmod(base / "data", 0o711)
    config = runner.IsolationConfig.from_environment()
    lifecycle.ensure_running(config, exec_user=EXEC_USER, require_seccomp=HAS_PYSECCOMP, memory_limit=None)
    try:
        yield _Accounts(config, base, drop, execution)
    finally:
        lifecycle.shutdown()
        release_connection()


def _run(accounts, key, code, **kwargs):
    """The result of *code*, a node's body, run for the account *key*."""
    from utk_curio.sandbox.isolation import runner

    return runner.execute_isolated(
        code, "", "curio.builtin/python-computation", "",
        launch_dir=str(accounts.base), save_dataset=False, config=accounts.config, user_key=key, **kwargs,
    )


def _said(result) -> str:
    """What a run printed; a run that failed fails the test with its error."""
    assert result["stderr"] == "", result["stderr"]
    return "\n".join(result["stdout"])


def _answers(result) -> dict:
    """The ``name=answer`` lines a run printed (:func:`_tries`)."""
    found = {}
    for line in _said(result).splitlines():
        name, sep, answer = line.partition("=")
        if sep:
            found[name] = answer
    return found


def _tries(**attempts) -> str:
    """Node code that tries each of *attempts*, a Python expression by name,
    and prints for each ``name=done``, ``name=refused`` for a permission
    error, or the name of any other error."""
    lines = [
        "    import errno, os, shutil",
        "    def attempt(name, do):",
        "        try:",
        "            do()",
        "        except PermissionError:",
        "            print(name + '=refused')",
        "        except OSError as error:",
        "            print(name + '=' + errno.errorcode.get(error.errno, str(error.errno)))",
        "        else:",
        "            print(name + '=done')",
    ]
    lines += [f"    attempt({name!r}, lambda: {expression})" for name, expression in attempts.items()]
    return "\n".join(lines + ["    return 1"]) + "\n"


def _canary(accounts, key, names=("canary.txt",)) -> str:
    """The folder a run of *key* works in, where it left a canary file of
    each of *names*, ``canary.txt`` by default."""
    said = _answers(_run(accounts, key, (
        "    import os\n"
        f"    for name in {list(names)!r}:\n"
        "        with open(name, 'w') as f:\n"
        f"            f.write({CANARY!r})\n"
        "    print('cwd=' + os.getcwd())\n"
        "    return 1\n"
    )))
    return said["cwd"]


def _cached_object(key, dataset="ds-1") -> str:
    """A cached object file of the collection *dataset* of the account *key*,
    put where and as the server puts one (``media_dirs.media_folder``); its
    path."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    with media_dirs.media_folder(key, "objects", dataset, create=True) as folder:
        with os.fdopen(folder.create("object.txt"), "w") as handle:
            handle.write(CANARY)
        return folder.at("object.txt")


@contextlib.contextmanager
def _a_process_of(accounts, key):
    """The pid of a ``sleep`` that a run of *key* starts and holds while the
    block runs, for at most :data:`WAIT` seconds: the run leaves the pid in
    ``drop/`` and waits for ``go`` there, which the test leaves as the block
    ends, then joins the run. The ``sleep`` is started by ``exec``, so its
    files in ``/proc`` are its account's to open."""
    pid_file = accounts.drop / f"pid-{key}"
    part = accounts.drop / f"pid-{key}.part"
    go = accounts.drop / f"go-{key}"
    code = (
        "    import os, subprocess, time\n"
        "    held = subprocess.Popen(['sleep', '20'])\n"
        f"    with open({str(part)!r}, 'w') as f:\n"
        "        f.write(str(held.pid))\n"
        f"    os.rename({str(part)!r}, {str(pid_file)!r})\n"
        f"    deadline = time.monotonic() + {WAIT}\n"
        f"    while not os.path.exists({str(go)!r}) and time.monotonic() < deadline:\n"
        "        time.sleep(0.05)\n"
        "    held.kill()\n"
        "    held.wait()\n"
        "    return 1\n"
    )
    results = []
    run = threading.Thread(target=lambda: results.append(_run(accounts, key, code)), daemon=True)
    run.start()
    try:
        deadline = time.monotonic() + WAIT
        while not pid_file.exists() and run.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert pid_file.exists(), f"the run of {key} left no pid: {results}"
        yield int(pid_file.read_text())
    finally:
        go.write_text("go")
        run.join(timeout=2 * WAIT)
    assert not run.is_alive(), f"the run of {key} did not end"
    assert results and results[0]["stderr"] == "", results


def test_each_account_runs_as_a_uid_of_its_own(two_accounts):
    """The runs of two accounts switch to their own uids, each with its own
    group and the execution account's, and each account's folder is its
    own: ``users/<key>/`` at ``0710``, its ``work/`` at ``0700``."""
    ids = {}
    for key in ("41", "42"):
        said = _answers(_run(two_accounts, key, (
            "    import os\n"
            "    numbers = (*os.getresuid(), *os.getresgid(), *sorted(set(os.getgroups())))\n"
            "    print('ids=' + ' '.join(str(number) for number in numbers))\n"
            "    return 1\n"
        )))
        ids[key] = [int(number) for number in said["ids"].split()]

    group = two_accounts.execution.pw_gid
    assert ids["41"] == [2_000_041] * 6 + [group], ids
    assert ids["42"] == [2_000_042] * 6 + [group], ids
    for key, uid in (("41", 2_000_041), ("42", 2_000_042)):
        folder = os.lstat(two_accounts.folder(key))
        work = os.lstat(os.path.join(two_accounts.folder(key), "work"))
        assert (folder.st_uid, folder.st_gid, stat.S_IMODE(folder.st_mode)) == (uid, uid, 0o710)
        assert (work.st_uid, work.st_gid, stat.S_IMODE(work.st_mode)) == (uid, uid, 0o700)


def test_a_run_cannot_list_another_accounts_folder(two_accounts):
    _canary(two_accounts, "42")

    answers = _answers(_run(two_accounts, "41", _tries(listed=f"os.listdir({two_accounts.folder('42')!r})")))

    assert answers == {"listed": "refused"}


def test_a_run_cannot_read_another_accounts_file(two_accounts):
    canary = os.path.join(_canary(two_accounts, "42"), "canary.txt")

    answers = _answers(_run(two_accounts, "41", _tries(read=f"open({canary!r}).read()")))

    assert answers == {"read": "refused"}


def test_a_run_cannot_write_or_add_files_in_another_accounts_folder(two_accounts):
    work = _canary(two_accounts, "42")
    canary = os.path.join(work, "canary.txt")
    added = os.path.join(work, "added.txt")

    answers = _answers(_run(two_accounts, "41", _tries(
        appended=f"open({canary!r}, 'a').write('41')",
        added=f"open({added!r}, 'w').write('41')",
        added_above=f"open({os.path.join(two_accounts.folder('42'), 'added.txt')!r}, 'w').write('41')",
    )))

    assert answers == {"appended": "refused", "added": "refused", "added_above": "refused"}
    with open(canary) as handle:
        assert handle.read() == CANARY
    assert not os.path.exists(added)


def test_a_run_cannot_remove_or_rename_another_accounts_files(two_accounts):
    """Each try has a file of its own, so the rename is tried on a file that
    is there whatever the removal did."""
    work = _canary(two_accounts, "42", ("removed.txt", "renamed.txt"))
    removed = os.path.join(work, "removed.txt")
    renamed = os.path.join(work, "renamed.txt")

    answers = _answers(_run(two_accounts, "41", _tries(
        removed=f"os.unlink({removed!r})",
        renamed=f"os.rename({renamed!r}, {renamed + '.moved'!r})",
    )))

    assert answers == {"removed": "refused", "renamed": "refused"}
    for canary in (removed, renamed):
        with open(canary) as handle:
            assert handle.read() == CANARY


def test_a_run_cannot_link_another_accounts_file(two_accounts):
    canary = os.path.join(_canary(two_accounts, "42"), "canary.txt")

    answers = _answers(_run(two_accounts, "41", _tries(
        linked=f"os.link({canary!r}, os.path.join(os.getcwd(), 'linked.txt'))",
    )))

    assert answers == {"linked": "refused"}


def test_a_run_cannot_signal_another_accounts_process(two_accounts):
    with _a_process_of(two_accounts, "42") as pid:
        answers = _answers(_run(two_accounts, "41", _tries(signalled=f"os.kill({pid}, 0)")))

    assert answers == {"signalled": "refused"}


def test_a_run_cannot_read_the_proc_files_of_another_accounts_process(two_accounts):
    with _a_process_of(two_accounts, "42") as pid:
        answers = _answers(_run(two_accounts, "41", _tries(
            environ=f"open('/proc/{pid}/environ', 'rb').read()",
            cwd=f"os.readlink('/proc/{pid}/cwd')",
        )))

    assert answers == {"environ": "refused", "cwd": "refused"}


def test_files_a_run_makes_are_private_and_its_temp_folder_is_its_own(two_accounts):
    """A file and a folder a run makes are its account's alone, and its
    temporary folder and HOME are its own folder, which goes when it ends,
    named in USER and LOGNAME as ``curio-<uid>``."""
    from utk_curio.sandbox.isolation import exec_folders

    said = _answers(_run(two_accounts, "41", (
        "    import getpass, os, stat, tempfile\n"
        "    with open('made.txt', 'w') as f:\n"
        "        f.write('made')\n"
        "    os.mkdir('made-folder')\n"
        "    print('file=' + oct(stat.S_IMODE(os.stat('made.txt').st_mode)))\n"
        "    print('folder=' + oct(stat.S_IMODE(os.stat('made-folder').st_mode)))\n"
        "    print('temp=' + tempfile.gettempdir())\n"
        "    handle, name = tempfile.mkstemp()\n"
        "    os.close(handle)\n"
        "    print('made_temp=' + os.path.dirname(name))\n"
        "    print('home=' + os.environ.get('HOME', '') + ' ' + os.path.expanduser('~'))\n"
        "    print('user=' + getpass.getuser() + ' ' + os.environ.get('LOGNAME', ''))\n"
        "    return 1\n"
    )))

    assert (said["file"], said["folder"]) == ("0o600", "0o700"), said
    scratch = os.path.join(exec_folders.scratch_base(two_accounts.shared), "exec-")
    assert said["temp"].startswith(scratch), said
    assert said["made_temp"] == said["temp"], said
    assert said["home"] == f"{said['temp']} {said['temp']}", said
    assert said["user"] == "curio-2000041 curio-2000041", said


def test_an_editors_run_reads_the_owners_cached_files(two_accounts):
    cached = _cached_object("41")

    answers = _answers(_run(
        two_accounts, "42", _tries(read=f"print('text=' + open({cached!r}).read())"), library_keys=["41"],
    ))

    assert answers == {"text": CANARY, "read": "done"}


def test_an_editors_run_reads_the_owners_cached_files_after_her_own_run_made_her_media_folder(two_accounts):
    """The owner's own run is the first to make her ``media`` folder, as a
    node that derives files does: the server makes it before that run and
    settles it hers at ``0710``, so her group, which the runs of the editors
    she invited carry, passes through it to the files the server caches
    there."""
    from utk_curio.sandbox.isolation import supervisor

    media = os.path.join(supervisor.user_work_dir(str(two_accounts.base / "data"), "41"), "media")
    made = _run(two_accounts, "41", f"    import os\n    os.makedirs({media!r}, exist_ok=True)\n    return 1\n")
    assert made["stderr"] == "", made["stderr"]
    status = os.lstat(media)
    assert (status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)) == (2_000_041, 2_000_041, 0o710)
    cached = _cached_object("41")

    answers = _answers(_run(
        two_accounts, "42", _tries(read=f"print('text=' + open({cached!r}).read())"), library_keys=["41"],
    ))

    assert answers == {"text": CANARY, "read": "done"}


def test_an_editors_run_cannot_change_the_owners_cached_files(two_accounts):
    cached = _cached_object("41")
    folder = os.path.dirname(cached)

    answers = _answers(_run(two_accounts, "42", _tries(
        appended=f"open({cached!r}, 'a').write('42')",
        added=f"open({os.path.join(folder, 'added.txt')!r}, 'w').write('42')",
        listed=f"os.listdir({folder!r})",
    ), library_keys=["41"]))

    assert answers == {"appended": "refused", "added": "refused", "listed": "refused"}
    with open(cached) as handle:
        assert handle.read() == CANARY


def test_an_editors_run_cannot_read_a_file_the_owner_made_in_her_work_folder(two_accounts):
    """A file copied in with its mode, as ``shutil.copy`` copies it, stays
    the owner's alone: her ``work/`` is hers whatever its files' modes."""
    fixture = two_accounts.drop / "fixture.txt"
    fixture.write_text(CANARY)
    os.chmod(fixture, 0o644)
    said = _answers(_run(two_accounts, "41", (
        "    import os, shutil\n"
        f"    shutil.copy({str(fixture)!r}, 'copied.txt')\n"
        "    print('cwd=' + os.getcwd())\n"
        "    return 1\n"
    )))
    copied = os.path.join(said["cwd"], "copied.txt")
    assert stat.S_IMODE(os.stat(copied).st_mode) == 0o644

    answers = _answers(_run(two_accounts, "42", _tries(
        listed=f"os.listdir({said['cwd']!r})",
        read=f"open({copied!r}).read()",
        listed_account=f"os.listdir({two_accounts.folder('41')!r})",
    ), library_keys=["41"]))

    assert answers == {"listed": "refused", "read": "refused", "listed_account": "refused"}


def test_a_request_with_no_account_is_refused(two_accounts, monkeypatch):
    import json

    from utk_curio.sandbox.app import api, app
    from utk_curio.sandbox.isolation import runner

    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, two_accounts.config))
    canary = two_accounts.drop / "no-account.txt"

    resp = app.test_client().post("/exec", json={
        "code": f"    open({str(canary)!r}, 'w').write('ran')\n    return 1\n",
        "file_path": "", "nodeType": "curio.builtin/python-computation", "dataType": "",
        "save_dataset": False,
    })
    reply = json.loads(resp.get_data(as_text=True))
    resp.close()

    assert not canary.exists(), "a run that named no account ran"
    assert "names no account" in reply["stderr"], reply


def test_the_zygote_refuses_a_uid_outside_the_range(two_accounts):
    """A request that names no uid, the system's first account's or the
    execution account's runs nothing."""
    from utk_curio.sandbox.isolation import protocol, supervisor

    config = two_accounts.config
    group = two_accounts.execution.pw_gid
    given = {
        "none": None,
        "first": {"uid": 0, "gid": 0, "groups": [group]},
        "execution": {"uid": two_accounts.execution.pw_uid, "gid": group, "groups": [group]},
    }
    for name, identity in given.items():
        canary = two_accounts.drop / f"ran-{name}.txt"
        scratch = supervisor.make_scratch_dir(two_accounts.shared, exec_uid=config.exec_uid)
        refused = None
        try:
            request = protocol.build_exec_request(
                code=f"    open({str(canary)!r}, 'w').write('ran')\n    return 1\n",
                node_type="curio.builtin/python-computation", data_type="", scratch_dir=scratch,
                input_spec=dict(protocol.INPUT_NONE), work_dir=str(two_accounts.drop),
                limits=config.limits, wall_timeout=config.wall_timeout,
            )
            if identity is not None:
                request["identity"] = identity
            try:
                supervisor.ZygoteClient(config.socket_path).run(request, wall_timeout=config.wall_timeout)
            except supervisor.IsolatedExecutionError as error:
                refused = str(error)
        finally:
            supervisor.cleanup_scratch(scratch)

        assert not canary.exists(), f"a request naming {name} ran"
        assert refused and "refused" in refused, (name, refused)


# ---------------------------------------------------------------------------
# Reads, each made in a process of its own
# ---------------------------------------------------------------------------


def _sandbox_of(accounts, monkeypatch):
    """A client of this sandbox's routes, their isolation the zygote of
    *accounts*."""
    from utk_curio.sandbox.app import api, app
    from utk_curio.sandbox.isolation import runner

    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, accounts.config))
    return app.test_client()


def _read_by(monkeypatch) -> list:
    """The system account each read's process ran as, in order: the owner
    of the manifest it left in its folder (``reads.read_result``)."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation.child import RESULT_FILENAME

    owners = []
    real = reads.read_result

    def noted(folder):
        owners.append(os.lstat(os.path.join(folder, RESULT_FILENAME)).st_uid)
        return real(folder)

    monkeypatch.setattr(reads, "read_result", noted)
    return owners


def _geotiff(path, mode=0o644) -> str:
    """A GeoTIFF of one band, 4 cells by 3, at *path*, at *mode*."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(
        str(path), "w", driver="GTiff", width=4, height=3, count=1, dtype="uint8",
        crs="EPSG:32618", transform=from_origin(580000.0, 4520000.0, 10.0, 10.0),
    ) as target:
        target.write(np.full((1, 3, 4), 7, dtype="uint8"))
    os.chmod(path, mode)
    return str(path)


def _stored_raster(path) -> str:
    """The raster at *path* stored as a Python node's output: its id."""
    import rasterio

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    with rasterio.open(str(path)) as dataset:
        return save_to_duckdb(dataset)


@pytest.mark.parametrize("named, uid", [("41", 2_000_041), (None, 18_777_215)], ids=["an-account", "no-account"])
@pytest.mark.parametrize("route", ["/read", "/get", "/raster", "/raster-picture"])
def test_a_read_runs_as_the_account_the_backend_names(two_accounts, monkeypatch, route, named, uid):
    """``/read``, ``/get``, ``/raster`` and ``/raster-picture`` make their
    read in a process of the system account of the account the backend
    names, and a read that names none in one of no account's."""
    client = _sandbox_of(two_accounts, monkeypatch)
    tif = _geotiff(os.path.join(two_accounts.shared, "cells.tif"))
    headers = {ACCOUNT_HEADER: named} if named else {}
    read_by = _read_by(monkeypatch)

    if route == "/read":
        resp = client.post("/read", json={
            "kind": "dataset.extent", "files": [{"path": tif}], "options": {"format": "geotiff"},
        }, headers=headers)
    else:
        # A raster's picture names the most cells and the longest side it draws.
        bounds = {"maxCells": 100, "maxSide": 100} if route == "/raster-picture" else {}
        resp = client.get(route, query_string={"fileName": _stored_raster(tif), **bounds}, headers=headers)
    status, body = resp.status_code, resp.get_data()
    resp.close()

    assert status == 200, body[:500]
    assert read_by == [uid]


@pytest.mark.parametrize("named, uid", [
    ({"user_key": "41"}, 2_000_041), ({"user_key": "42", "library_keys": ["41"]}, 2_000_042),
], ids=["its-own", "an-editor-the-owner-invited"])
def test_a_javascript_nodes_input_is_read_for_the_account_its_run_names(two_accounts, monkeypatch, named, uid):
    """``/execJs`` takes the account a JavaScript node's run is for as
    ``/exec`` takes it, and the node's input is read in a process of that
    account's system account: a layer whose cells come from a file of the
    account 41, which her group reads by name, is handed to a run of hers
    and to one of an editor she invited."""
    client = _sandbox_of(two_accounts, monkeypatch)
    sources = two_accounts.drop / "sources-41"
    sources.mkdir()
    source = _geotiff(sources / "cells.tif", mode=0o640)
    os.chown(source, 2_000_041, 2_000_041)
    os.chown(sources, 2_000_041, 2_000_041)
    os.chmod(sources, 0o710)
    layer = two_accounts.base / "layer.vrt"
    layer.write_text(LAYER.format(source=escape(source)), encoding="utf-8")
    os.chmod(layer, 0o644)
    stored = _stored_raster(layer)
    read_by = _read_by(monkeypatch)

    resp = client.post("/execJs", json={
        "code": "return typeof input_0;", "file_path": [{"path": stored}], "input_slots": [0],
        "nodeType": "curio.builtin/js-computation", "dataType": "outputs", "save_dataset": False, **named,
    })
    status, reply = resp.status_code, resp.get_json()
    resp.close()

    assert status == 200, reply
    assert reply["stderr"] == "", reply["stderr"]
    assert read_by == [uid], f"the node's input was read by {read_by}, not by the system account {uid}"


@pytest.mark.parametrize("named, served", [
    ("41", True), ("42", False), ("42,41", True),
], ids=["its-own", "another-accounts", "an-editor-the-owner-invited"])
def test_a_layer_is_read_with_the_rights_of_the_account_it_is_read_for(two_accounts, monkeypatch, named, served):
    """A layer whose cells come from a file of the account 41, which her
    group reads by name, is served to a read made for her and to one made
    for an editor she invited, and is answered as a raster that could not be
    read to a read made for another account."""
    client = _sandbox_of(two_accounts, monkeypatch)
    sources = two_accounts.drop / "sources-41"
    sources.mkdir()
    source = _geotiff(sources / "cells.tif", mode=0o640)
    os.chown(source, 2_000_041, 2_000_041)
    os.chown(sources, 2_000_041, 2_000_041)
    os.chmod(sources, 0o710)
    layer = two_accounts.base / "layer.vrt"
    layer.write_text(LAYER.format(source=escape(source)), encoding="utf-8")
    os.chmod(layer, 0o644)

    resp = client.get("/raster", query_string={"fileName": _stored_raster(layer)}, headers={ACCOUNT_HEADER: named})
    status, body = resp.status_code, resp.get_data()
    resp.close()

    assert status == (200 if served else 422), body[:500]

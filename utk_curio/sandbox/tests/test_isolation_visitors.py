"""Hosted guests' node code runs as one system account of their own.

Every hosted guest, a guest of a Curio started with ``--deploy``, signs in to
the shared guest account. The backend marks each of their runs
(``"visitor": true`` on ``/exec``), and the sandbox runs it as the hosted
guests' account (``isolation/accounts.py``), apart from the shared guest
account's own, in the hosted guests' folder of that account's media folder.
A read made for a hosted guest names their account, and runs as it.

The number is checked here on any platform. The runs are checked on Linux as
the CI image runs them, started as the system's first account with
``curio-exec`` there, through this sandbox's routes.
"""

import contextlib
import importlib
import json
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
CANARY = "the canary of the shared guest account"

#: The system account of every hosted guest's run, and of a read made for one.
HOSTED_GUESTS = 18_777_216

#: The system account of the shared guest account.
GUEST_ACCOUNT = 2_000_000

#: The header the backend names the account a read is made for in.
ACCOUNT_HEADER = "X-Curio-Account"

#: What a read made for a hosted guest names in it.
HOSTED_GUESTS_KEY = "visitors"

#: Two hosted guests, named as ``visitor_copies.visitor_of`` names them, and
#: two folders of runs of theirs (``media_dirs.kept_media_name``).
VISITOR = "v" + "1" * 32
OTHER_VISITOR = "v" + "2" * 32
KEPT = "k" + "3" * 32
OTHER_KEPT = "k" + "4" * 32

#: A node's code that prints the ids it runs with.
IDS = (
    "    import os\n"
    "    numbers = (*os.getresuid(), *os.getresgid(), *sorted(set(os.getgroups())))\n"
    "    print('ids=' + ' '.join(str(number) for number in numbers))\n"
    "    return 1\n"
)

#: A node's code that derives a file from a collection's file, as Image
#: Segmentation does, and prints where it wrote it.
DERIVES = (
    "    derived = curio_derived_file('ds-1', '0123456789abcdef', 0)\n"
    "    with open(derived['path'], 'wb') as handle:\n"
    "        handle.write(b'derived')\n"
    "    print('path=' + derived['path'])\n"
    "    return 1\n"
)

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


def test_the_hosted_guests_account_has_a_number_of_its_own():
    """Their account is the first number after the one a read no account
    asked for runs as, with the execution account's group and the shared
    guest account's, which every run may switch to. The key reads name it
    by names no account's folder."""
    from utk_curio.sandbox.isolation import accounts

    assert accounts.VISITORS == HOSTED_GUESTS == accounts.NO_ACCOUNT + 1
    assert accounts.VISITORS_KEY == HOSTED_GUESTS_KEY
    given = accounts.visitors(execution_gid=998)
    assert given == {"uid": HOSTED_GUESTS, "gid": HOSTED_GUESTS, "groups": [998, GUEST_ACCOUNT]}
    assert accounts.refusal(given, execution=(999, 998)) is None
    with pytest.raises(accounts.NotAnAccount):
        accounts.uid_of(accounts.VISITORS_KEY)


def test_a_run_is_a_hosted_guests_only_when_marked_true_and_for_the_shared_guest_account():
    """The one rule ``/exec`` and ``/execJs`` both follow: the mark counts
    only when it is exactly true, and only on a run of the shared guest
    account."""
    from utk_curio.sandbox.isolation import accounts

    assert accounts.hosted_guests_run(True, "guest") is True
    for mark, key in ((True, "41"), (True, None), ("true", "guest"), (1, "guest"), (None, "guest"), (False, "guest")):
        assert accounts.hosted_guests_run(mark, key) is False, (mark, key)


# ---------------------------------------------------------------------------
# The runs, on Linux as the CI image starts the sandbox
# ---------------------------------------------------------------------------


class _Sandbox:
    """What ``hosted`` gives a test: the zygote's *config*, the test's folder
    *base* with the shared data folder in it, *drop*, a folder every run may
    write in, and the *execution* account's entry."""

    def __init__(self, config, base, drop, execution):
        self.config = config
        self.base = base
        self.drop = drop
        self.execution = execution
        self.shared = str(base / "data")

    def guest_folder(self) -> str:
        """The shared guest account's folder, ``exec-scratch/users/guest``."""
        from utk_curio.sandbox.isolation import supervisor

        return supervisor.user_work_dir(self.shared, "guest")


@pytest.fixture
def hosted(tmp_path_factory, monkeypatch):
    """A zygote started as the CI image starts one: by the system's first
    account, with fork isolation and ``curio-exec`` as the execution
    account, and this sandbox's routes running their nodes through it. Its
    folder is open to every account to pass through up the chain, and holds
    ``drop/`` (``1777``), where the tests and their runs leave each other
    what they must. Fails, never skips, where it cannot start so: the unit
    job's image starts it."""
    import pwd

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import lifecycle, runner
    from utk_curio.sandbox.util.db import init_db, release_connection

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("these runs need Linux and a start by the system's first account, as in the CI image")
    try:
        execution = pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")

    base = tmp_path_factory.mktemp("hosted-guests", numbered=True)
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
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, config))
    try:
        yield _Sandbox(config, base, drop, execution)
    finally:
        lifecycle.shutdown()
        release_connection()


def _exec(code, *, visitor=False, media_dir=None) -> dict:
    """The reply of this sandbox's ``/exec`` to *code*, a node's body, run
    for the shared guest account as the backend sends a run of it: marked a
    hosted guest's with *visitor*, deriving in *media_dir*."""
    from utk_curio.sandbox.app import app

    body = {
        "code": code, "file_path": "", "nodeType": "curio.builtin/python-computation", "dataType": "",
        "save_dataset": False, "user_key": "guest",
    }
    if visitor:
        body["visitor"] = True
    if media_dir:
        body["media_dir"] = media_dir
    resp = app.test_client().post("/exec", json=body)
    try:
        return json.loads(resp.get_data(as_text=True))
    finally:
        resp.close()


def _guest_accounts_run(sandbox, code) -> dict:
    """The result of *code*, a node's body, run for the shared guest account
    itself, as an example's dashboard's step runs."""
    from utk_curio.sandbox.isolation import runner

    return runner.execute_isolated(
        code, "", "curio.builtin/python-computation", "",
        launch_dir=str(sandbox.base), save_dataset=False, config=sandbox.config, user_key="guest",
    )


def _said(result) -> str:
    """What a run printed; a run that failed fails the test with its reply."""
    assert result.get("stderr") == "", result
    printed = result.get("stdout")
    return "\n".join(printed) if isinstance(printed, list) else str(printed or "")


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
        "    import errno, os",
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


def _ids(result) -> list:
    """The ids a run of :data:`IDS` printed."""
    return [int(number) for number in _answers(result)["ids"].split()]


def _run_folder(visitor, kept) -> str:
    """The folder of a hosted guest's run, as the backend names it in the
    shared guest account's media folder (``media_dirs``)."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return str(media_dirs.derived_root("guest", visitor, kept=kept))


def _cached_object(dataset="ds-1") -> str:
    """A cached object file of the shared guest account's collection
    *dataset*, put where and as the server puts one
    (``media_dirs.media_folder``); its path."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    with media_dirs.media_folder("guest", "objects", dataset, create=True) as folder:
        with os.fdopen(folder.create("object.txt"), "w") as handle:
            handle.write(CANARY)
        return folder.at("object.txt")


@contextlib.contextmanager
def _a_process_of_the_guest_account(sandbox):
    """The pid of a ``sleep`` that a run of the shared guest account starts
    and holds while the block runs, for at most :data:`WAIT` seconds: the run
    leaves the pid in ``drop/`` and waits for ``go`` there, which the test
    leaves as the block ends, then joins the run."""
    pid_file = sandbox.drop / "pid-guest"
    part = sandbox.drop / "pid-guest.part"
    go = sandbox.drop / "go-guest"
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
    run = threading.Thread(target=lambda: results.append(_guest_accounts_run(sandbox, code)), daemon=True)
    run.start()
    try:
        deadline = time.monotonic() + WAIT
        while not pid_file.exists() and run.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert pid_file.exists(), f"the shared guest account's run left no pid: {results}"
        yield int(pid_file.read_text())
    finally:
        go.write_text("go")
        run.join(timeout=2 * WAIT)
    assert not run.is_alive(), "the shared guest account's run did not end"
    assert results and results[0]["stderr"] == "", results


def test_hosted_guests_runs_run_as_their_own_account_apart_from_the_guest_accounts(hosted):
    """Two hosted guests' runs switch to the hosted guests' account, with the
    execution account's group and the shared guest account's; a run of the
    shared guest account itself, which the backend does not mark, switches
    to the shared guest account's."""
    first = _ids(_exec(IDS, visitor=True, media_dir=_run_folder(VISITOR, KEPT)))
    second = _ids(_exec(IDS, visitor=True, media_dir=_run_folder(OTHER_VISITOR, OTHER_KEPT)))
    accounts_own = _ids(_exec(IDS))

    group = hosted.execution.pw_gid
    assert first == [HOSTED_GUESTS] * 6 + sorted({group, GUEST_ACCOUNT}), first
    assert second == first, second
    assert accounts_own == [GUEST_ACCOUNT] * 6 + [group], accounts_own


def test_hosted_guests_runs_work_in_their_own_folder_of_the_guest_accounts_media_folder(hosted):
    """Their runs work in ``users/guest/media/visitors/``, their account's
    alone at ``0700``, with the ``docs`` link every account's work folder
    has, where the folder of each of their runs is."""
    from utk_curio import shipped

    said = _answers(_exec("    import os\n    print('cwd=' + os.getcwd())\n    return 1\n", visitor=True))

    work = os.path.join(hosted.guest_folder(), "media", "visitors")
    assert os.path.realpath(said["cwd"]) == os.path.realpath(work), said
    status = os.lstat(work)
    assert (status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)) == (HOSTED_GUESTS, HOSTED_GUESTS, 0o700)
    if shipped.path("docs").is_dir():
        assert os.path.islink(os.path.join(work, "docs"))


def test_a_hosted_guests_run_works_where_a_run_of_the_guest_account_made_its_media_folder(hosted):
    """A run of the shared guest account leaves its ``media`` folder its own
    alone, ``0700``, as a run's mask makes a folder: the next hosted guest's
    run still works in the hosted guests' folder there, for the server
    settles that ``media`` folder first, the account's at ``0710``, which
    their account passes through by the account's group."""
    media = os.path.join(hosted.guest_folder(), "media")
    made = _guest_accounts_run(hosted, (
        "    import os\n"
        f"    os.makedirs({media!r}, exist_ok=True)\n"
        f"    os.chmod({media!r}, 0o700)\n"
        "    return 1\n"
    ))
    assert made["stderr"] == "", made

    said = _answers(_exec("    import os\n    print('cwd=' + os.getcwd())\n    return 1\n", visitor=True))

    assert os.path.realpath(said["cwd"]) == os.path.realpath(os.path.join(media, "visitors")), said
    status = os.lstat(media)
    assert (status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)) == (GUEST_ACCOUNT, GUEST_ACCOUNT, 0o710)


def test_the_hosted_guests_folder_is_made_again_where_another_account_made_it(hosted):
    """A run of the shared guest account makes ``media/visitors`` itself,
    its own, with a file in it: the next hosted guest's run removes it and
    makes it again, their account's alone at ``0700``, and works there."""
    work = os.path.join(hosted.guest_folder(), "media", "visitors")
    made = _guest_accounts_run(hosted, (
        "    import os\n"
        f"    os.makedirs({work!r}, exist_ok=True)\n"
        f"    with open({os.path.join(work, 'left.txt')!r}, 'w') as f:\n"
        "        f.write('left')\n"
        "    return 1\n"
    ))
    assert made["stderr"] == "", made

    said = _answers(_exec("    import os\n    print('cwd=' + os.getcwd())\n    return 1\n", visitor=True))

    assert os.path.realpath(said["cwd"]) == os.path.realpath(work), said
    status = os.lstat(work)
    assert (status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)) == (HOSTED_GUESTS, HOSTED_GUESTS, 0o700)
    assert not os.path.lexists(os.path.join(work, "left.txt"))


def test_a_hosted_guests_run_never_works_in_a_folder_another_account_made(hosted, monkeypatch):
    """A run of the shared guest account makes ``media/visitors`` itself,
    and a folder of that account's is there again between the server's
    removing it and making the hosted guests' own (here, made as the removal
    ends): the next hosted guest's run stops, its folder not ready for it,
    and leaves nothing in that account's folder."""
    from utk_curio.sandbox.isolation import exec_folders

    media = os.path.join(hosted.guest_folder(), "media")
    work = os.path.join(media, "visitors")
    made = _guest_accounts_run(hosted, f"    import os\n    os.makedirs({work!r}, exist_ok=True)\n    return 1\n")
    assert made["stderr"] == "", made
    removing = exec_folders.Folder.remove

    def made_again_as_it_is_removed(folder, name, **kwargs):
        removed = removing(folder, name, **kwargs)
        if name == "visitors" and os.path.realpath(folder.path) == os.path.realpath(media):
            os.mkdir(work)
            os.chown(work, GUEST_ACCOUNT, GUEST_ACCOUNT)
            os.chmod(work, 0o750)
        return removed

    monkeypatch.setattr(exec_folders.Folder, "remove", made_again_as_it_is_removed)

    reply = _exec("    import os\n    print('cwd=' + os.getcwd())\n    return 1\n", visitor=True)

    assert "is not ready for it" in str(reply.get("stderr")), reply
    status = os.lstat(work)
    assert (status.st_uid, status.st_gid) == (GUEST_ACCOUNT, GUEST_ACCOUNT)
    assert os.listdir(work) == []


#: How long the first of two preparations at once waits, in seconds, for the
#: second to come to the removal it is about to make: where one preparation
#: holds the next back, the second never comes, and the first goes on.
PAUSE = 2


def _prepared_twice_at_once(monkeypatch, prepare, parent, name) -> tuple[list, list]:
    """``(paths, errors)`` of two runs' preparations at once of the folder
    *name* in the folder *parent*, each by *prepare*, which makes it ready
    and returns its path. The first, once its check has found there what it
    does not take and it comes to remove it, waits up to :data:`PAUSE`
    seconds for the second to come to that removal too; the second, if it
    does, removes only once the first has made the folder again and its run
    has written ``first.txt`` in it."""
    from utk_curio.sandbox.isolation import exec_folders

    removing = exec_folders.Folder.remove
    first_removes, second_removes, first_wrote = threading.Event(), threading.Event(), threading.Event()
    arrivals, arrived = [], threading.Lock()
    paths, errors = [None, None], []

    def removed_in_turn(folder, entry, **kwargs):
        if entry == name and os.path.realpath(folder.path) == os.path.realpath(parent):
            with arrived:
                arrivals.append(entry)
                second = len(arrivals) > 1
            if second:
                second_removes.set()
                first_wrote.wait(WAIT)
            else:
                first_removes.set()
                second_removes.wait(PAUSE)
        return removing(folder, entry, **kwargs)

    def first():
        try:
            paths[0] = prepare()
            with open(os.path.join(paths[0], "first.txt"), "w", encoding="utf-8") as handle:
                handle.write("the first run's")
        except Exception as error:  # noqa: BLE001 - the test reports it
            errors.append(error)
        finally:
            first_wrote.set()

    def second():
        try:
            paths[1] = prepare()
        except Exception as error:  # noqa: BLE001 - the test reports it
            errors.append(error)

    monkeypatch.setattr(exec_folders.Folder, "remove", removed_in_turn)
    one = threading.Thread(target=first, daemon=True)
    one.start()
    assert first_removes.wait(WAIT), f"the first preparation never came to remove {name}: {errors}"
    two = threading.Thread(target=second, daemon=True)
    two.start()
    one.join(WAIT + PAUSE)
    two.join(WAIT + PAUSE)
    assert not one.is_alive() and not two.is_alive(), "a preparation has not ended"
    return paths, errors


def test_the_hosted_guests_folder_one_run_made_again_is_not_removed_for_anothers_at_once(hosted, monkeypatch):
    """Two hosted guests' runs prepare their folder at once, where a run of
    the shared guest account made ``media/visitors``: the first removes it
    and makes it again, theirs, and its run writes there; the second, held
    back until the first's preparation is done, works in that folder and
    leaves what the first's run wrote."""
    from utk_curio.sandbox.isolation import exec_folders

    work = exec_folders.prepare_visitors_work(hosted.shared, HOSTED_GUESTS)
    os.chown(work, GUEST_ACCOUNT, GUEST_ACCOUNT)

    paths, errors = _prepared_twice_at_once(
        monkeypatch, lambda: exec_folders.prepare_visitors_work(hosted.shared, HOSTED_GUESTS),
        os.path.dirname(work), "visitors",
    )

    assert errors == [], errors
    assert paths == [work, work], paths
    assert os.path.exists(os.path.join(work, "first.txt")), (
        "the second preparation removed the folder the first had just made for its run"
    )
    status = os.lstat(work)
    assert (status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)) == (HOSTED_GUESTS, HOSTED_GUESTS, 0o700)


def test_an_accounts_work_folder_one_run_made_again_is_not_removed_for_anothers_at_once(hosted, monkeypatch):
    """Two runs of one account prepare its folder at once, where ``work`` is
    a link, as the account's own node code may leave one in the account's
    folder: the first removes the link and makes the folder, and its run
    writes there; the second, held back until the first's preparation is
    done, works in that folder and leaves what the first's run wrote."""
    import shutil

    from utk_curio.sandbox.isolation import exec_folders, supervisor

    account = supervisor.user_work_dir(hosted.shared, "41")
    work = exec_folders.prepare_account_work(account, 2_000_041)
    shutil.rmtree(work)
    os.symlink(str(hosted.drop), work)

    paths, errors = _prepared_twice_at_once(
        monkeypatch, lambda: exec_folders.prepare_account_work(account, 2_000_041), account, "work",
    )

    assert errors == [], errors
    assert paths == [work, work], paths
    assert os.path.exists(os.path.join(work, "first.txt")), (
        "the second preparation removed the folder the first had just made for its run"
    )
    status = os.lstat(work)
    assert (stat.S_ISDIR(status.st_mode), status.st_uid, stat.S_IMODE(status.st_mode)) == (True, 2_000_041, 0o700)


def test_what_a_hosted_guests_run_derives_is_their_accounts_in_their_own_folder(hosted):
    media_dir = _run_folder(VISITOR, KEPT)

    said = _answers(_exec(DERIVES, visitor=True, media_dir=media_dir))

    path = said["path"]
    assert os.path.realpath(path).startswith(os.path.realpath(media_dir) + os.sep), (path, media_dir)
    status = os.lstat(path)
    assert (status.st_uid, status.st_gid) == (HOSTED_GUESTS, HOSTED_GUESTS), path


def test_a_hosted_guests_run_reads_the_guest_accounts_cached_files(hosted):
    cached = _cached_object()

    answers = _answers(_exec(_tries(read=f"print('text=' + open({cached!r}).read())"), visitor=True))

    assert answers == {"text": CANARY, "read": "done"}


def test_a_hosted_guests_run_cannot_change_the_guest_accounts_files(hosted):
    """The shared guest account's cached files, a file its own run kept in a
    folder of a run of its own, and its work folder stay its own."""
    cached = _cached_object()
    folder = os.path.dirname(cached)
    kept = os.path.join(hosted.guest_folder(), "media", "kept", KEPT)
    kept_file = os.path.join(kept, "kept.txt")
    made = _answers(_guest_accounts_run(hosted, (
        "    import os\n"
        f"    os.makedirs({kept!r}, exist_ok=True)\n"
        f"    with open({kept_file!r}, 'w') as f:\n"
        f"        f.write({CANARY!r})\n"
        "    print('cwd=' + os.getcwd())\n"
        "    return 1\n"
    )))

    answers = _answers(_exec(_tries(
        appended=f"open({cached!r}, 'a').write('v')",
        added=f"open({os.path.join(folder, 'added.txt')!r}, 'w').write('v')",
        removed=f"os.unlink({cached!r})",
        kept=f"open({kept_file!r}, 'a').write('v')",
        work=f"os.listdir({made['cwd']!r})",
    ), visitor=True))

    assert answers == {
        "appended": "refused", "added": "refused", "removed": "refused", "kept": "refused", "work": "refused",
    }
    for path in (cached, kept_file):
        with open(path) as handle:
            assert handle.read() == CANARY
    assert not os.path.exists(os.path.join(folder, "added.txt"))


def test_a_hosted_guests_run_cannot_signal_or_read_a_process_of_the_guest_account(hosted):
    with _a_process_of_the_guest_account(hosted) as pid:
        answers = _answers(_exec(_tries(
            signalled=f"os.kill({pid}, 0)",
            environ=f"open('/proc/{pid}/environ', 'rb').read()",
        ), visitor=True))

    assert answers == {"signalled": "refused", "environ": "refused"}


def test_the_hosted_guests_folder_goes_at_the_start_and_no_link_in_it_is_followed(hosted):
    """``forget_visitors``, which the backend's start runs, removes the
    hosted guests' folder with what their runs left in it, and removes a
    link there without touching what it names."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    media_dir = _run_folder(VISITOR, KEPT)
    _said(_exec(DERIVES, visitor=True, media_dir=media_dir))
    outside = hosted.drop / "outside"
    outside.mkdir()
    (outside / "kept.txt").write_text(CANARY)
    os.symlink(str(outside), os.path.join(os.path.dirname(media_dir), "linked"))

    media_dirs.forget_visitors("guest")

    assert not os.path.lexists(os.path.join(hosted.guest_folder(), "media", "visitors"))
    assert (outside / "kept.txt").read_text() == CANARY


# ---------------------------------------------------------------------------
# JavaScript runs, each Node started through the exec wrapper
# ---------------------------------------------------------------------------


def _sent(route, code, *, user_key="guest", mark=None, input_path="", data_type="") -> dict:
    """The reply of this sandbox's *route*, ``/exec`` or ``/execJs``, to
    *code*, a node's body, run for *user_key* as the backend sends a run,
    with ``visitor`` set to *mark* as given unless it is None, and the stored
    output *input_path* of *data_type* as its input."""
    from utk_curio.sandbox.app import app

    node_type = "curio.builtin/js-computation" if route == "/execJs" else "curio.builtin/python-computation"
    body = {
        "code": code, "file_path": input_path, "nodeType": node_type, "dataType": data_type,
        "save_dataset": False, "user_key": user_key,
    }
    if mark is not None:
        body["visitor"] = mark
    resp = app.test_client().post(route, json=body)
    try:
        return json.loads(resp.get_data(as_text=True))
    finally:
        resp.close()


def _written_by_node(sandbox, name, code, **sent) -> dict:
    """What *code*, JavaScript that writes JSON to the file ``__AT__`` names,
    wrote there when run through ``/execJs`` as :func:`_sent` sends it."""
    at = sandbox.drop / name
    reply = _sent("/execJs", code.replace("__AT__", json.dumps(str(at))), **sent)
    assert at.exists(), f"Node wrote nothing: {reply}"
    return json.loads(at.read_text())


#: JavaScript that writes the ids in its ``/proc/self/status`` and in that of
#: a process it starts, its working directory, and its HOME's owner and mode.
_JS_IDS = r"""
const fs = await import('node:fs');
const os = await import('node:os');
const { execFileSync } = await import('node:child_process');
const ids = (text) => Object.fromEntries(text.split('\n')
  .filter((line) => /^(Uid|Gid|Groups):/.test(line))
  .map((line) => [line.slice(0, line.indexOf(':')), line.slice(line.indexOf(':') + 1).trim().split(/\s+/).filter(Boolean)]));
const home = fs.statSync(os.homedir());
fs.writeFileSync(__AT__, JSON.stringify({
  node: ids(fs.readFileSync('/proc/self/status', 'utf8')),
  child: ids(execFileSync('cat', ['/proc/self/status'], { encoding: 'utf8' })),
  cwd: process.cwd(), home: [home.uid, home.mode & 0o777],
}));
return 1;
"""

#: JavaScript that writes the uid it runs as.
_JS_UID = "const fs = await import('node:fs');\nfs.writeFileSync(__AT__, JSON.stringify(process.getuid()));\nreturn 1;\n"


def test_a_hosted_guests_javascript_node_runs_as_their_account(hosted):
    """Node and what it starts run as the hosted guests' account, with the
    execution account's group and the shared guest account's, in the launch
    folder, as every account's Node does, with a HOME of the run's own that
    is their account's at ``0700``."""
    found = _written_by_node(hosted, "ids.json", _JS_IDS, mark=True)

    group = hosted.execution.pw_gid
    for who in ("node", "child"):
        assert found[who]["Uid"] == [str(HOSTED_GUESTS)] * 4, found
        assert found[who]["Gid"] == [str(HOSTED_GUESTS)] * 4, found
        assert sorted(found[who]["Groups"], key=int) == sorted([str(group), str(GUEST_ACCOUNT)], key=int), found
    assert os.path.realpath(found["cwd"]) == os.path.realpath(str(hosted.base)), found
    assert found["home"] == [HOSTED_GUESTS, 0o700], found


def test_the_mark_makes_a_run_the_hosted_guests_alike_in_both_languages(hosted):
    """``/exec`` and ``/execJs`` follow one rule: a run of the shared guest
    account marked exactly true runs as the hosted guests' account; a mark
    of any other value, or on another account's run, changes nothing."""
    cases = [("guest", True, HOSTED_GUESTS), ("guest", "true", GUEST_ACCOUNT), ("guest", 1, GUEST_ACCOUNT),
             ("41", True, 2_000_041)]
    ran = {}
    for number, (key, mark, _uid) in enumerate(cases):
        ran[("/exec", key, repr(mark))] = _ids(_sent("/exec", IDS, user_key=key, mark=mark))[0]
        ran[("/execJs", key, repr(mark))] = _written_by_node(
            hosted, f"uid-{number}.json", _JS_UID, user_key=key, mark=mark,
        )

    assert ran == {(route, key, repr(mark)): uid for route in ("/exec", "/execJs") for key, mark, uid in cases}


def test_a_hosted_guests_javascript_node_reads_what_their_python_node_made_in_their_own_folder(hosted, monkeypatch):
    """A JavaScript node downstream of a hosted guest's Python node: the
    Python run writes a GeoTIFF in its folder in the hosted guests' folder,
    their account's alone; the JavaScript node's input, a layer whose cells
    come from that file, is read in a process of its own as their account,
    which opens it."""
    template = _geotiff(hosted.drop / "template.tif")
    with open(template, "rb") as handle:
        cells = handle.read().hex()
    made = _answers(_exec((
        "    derived = curio_derived_file('ds-1', '0123456789abcdef', 0)\n"
        "    with open(derived['path'], 'wb') as handle:\n"
        f"        handle.write(bytes.fromhex({cells!r}))\n"
        "    print('path=' + derived['path'])\n"
        "    return 1\n"
    ), visitor=True, media_dir=_run_folder(VISITOR, KEPT)))
    layer = hosted.base / "theirs.vrt"
    layer.write_text(LAYER.format(source=escape(made["path"])), encoding="utf-8")
    os.chmod(layer, 0o644)
    stored = _stored_raster(layer)
    read_by = _read_by(monkeypatch)

    reply = _sent("/execJs", "return 1;", mark=True, input_path=stored, data_type="raster")

    assert reply.get("stderr") == "", reply
    assert read_by == [HOSTED_GUESTS]
    theirs = os.path.realpath(os.path.join(hosted.guest_folder(), "media", "visitors"))
    assert os.path.realpath(made["path"]).startswith(theirs + os.sep), made


def test_a_javascript_run_that_names_no_account_reads_none_of_its_input(hosted, monkeypatch):
    """A JavaScript run whose request names no account starts no Node, as a
    Python node's run of no account starts nothing, and the process of its
    own that would read its input, a raster, never starts either: the run is
    refused first, in the words ``/exec`` answers it with."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import runner

    stored = _stored_raster(_geotiff(hosted.drop / "cells.tif"))
    asked = []
    real_read = reads.read

    def noted(kind, *args, **kwargs):
        asked.append(kind)
        return real_read(kind, *args, **kwargs)

    monkeypatch.setattr(reads, "read", noted)
    read_by = _read_by(monkeypatch)

    reply = _sent("/execJs", "return 1;", user_key=None, input_path=stored, data_type="raster")

    assert asked == [] and read_by == [], (
        f"the input of a run that names no account was read ({asked}), as the system accounts {read_by}"
    )
    assert reply.get("stderr") == runner.NO_ACCOUNT_WORDS, reply


#: An execution account no host has.
MISSING_EXEC_USER = "curio-exec-no-such-account"


@pytest.mark.parametrize("refused", [
    pytest.param("missing", id="no-execution-account"),
    pytest.param("ids", id="ids-the-zygote-refuses"),
])
def test_a_javascript_run_whose_account_cannot_be_run_as_reads_none_of_its_input(hosted, monkeypatch, refused):
    """A JavaScript run whose execution account does not exist, or whose
    ids the zygote would refuse a run (``accounts.refusal``: here a uid
    outside the accounts' range, which ``accounts.uid_of`` is made to give
    for the account), starts no Node, and the process of its own that would
    read its input, a raster, never starts either: the run is refused
    first, in one line that says Curio did not start Node.js and names the
    account or the uid."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import accounts

    stored = _stored_raster(_geotiff(hosted.drop / "cells.tif"))
    asked = []
    real_read = reads.read

    def noted(kind, *args, **kwargs):
        asked.append(kind)
        return real_read(kind, *args, **kwargs)

    monkeypatch.setattr(reads, "read", noted)
    read_by = _read_by(monkeypatch)

    with monkeypatch.context() as refusing:
        if refused == "missing":
            refusing.setenv("CURIO_EXEC_USER", MISSING_EXEC_USER)
            named = repr(MISSING_EXEC_USER)
        else:
            real_uid_of = accounts.uid_of
            refusing.setattr(accounts, "uid_of", lambda key: 4242 if key == "41" else real_uid_of(key))
            named = "4242"
        reply = _sent("/execJs", "return 1;", user_key="41", input_path=stored, data_type="raster")

    assert asked == [] and read_by == [], (
        f"the input of a run that starts no Node was read ({asked}), as the system accounts {read_by}"
    )
    said = reply.get("stderr") or ""
    assert said.startswith("Curio did not start Node.js: ") and named in said and "\n" not in said, reply


def test_a_hosted_guests_javascript_node_cannot_change_the_guest_accounts_files_or_signal_its_processes(hosted):
    cached = _cached_object()
    code = (
        "const fs = await import('node:fs');\n"
        "const tried = {};\n"
        f"try {{ fs.appendFileSync({json.dumps(cached)}, 'v'); tried.appended = 'done'; }} "
        "catch (error) { tried.appended = error.code; }\n"
        "try { process.kill(__PID__, 0); tried.signalled = 'done'; } catch (error) { tried.signalled = error.code; }\n"
        "fs.writeFileSync(__AT__, JSON.stringify(tried));\n"
        "return 1;\n"
    )
    with _a_process_of_the_guest_account(hosted) as pid:
        tried = _written_by_node(hosted, "tried.json", code.replace("__PID__", str(pid)), mark=True)

    assert tried == {"appended": "EACCES", "signalled": "EPERM"}
    with open(cached) as handle:
        assert handle.read() == CANARY


# ---------------------------------------------------------------------------
# Reads, each made in a process of its own
# ---------------------------------------------------------------------------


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


def _layer_of(sandbox, name, *, owner, mode, folder_mode) -> str:
    """A layer whose cells come from a GeoTIFF of the system account *owner*
    at *mode*, in a folder of its own at *folder_mode*: the layer stored as a
    node's output, its id."""
    sources = sandbox.drop / name
    sources.mkdir()
    source = _geotiff(sources / "cells.tif", mode=mode)
    os.chown(source, owner, owner)
    os.chown(sources, owner, owner)
    os.chmod(sources, folder_mode)
    layer = sandbox.base / f"{name}.vrt"
    layer.write_text(LAYER.format(source=escape(source)), encoding="utf-8")
    os.chmod(layer, 0o644)
    return _stored_raster(layer)


@pytest.mark.parametrize("route", ["/read", "/get", "/raster", "/raster-picture"])
def test_a_read_made_for_hosted_guests_runs_as_their_account(hosted, monkeypatch, route):
    from utk_curio.sandbox.app import app

    client = app.test_client()
    tif = _geotiff(os.path.join(hosted.shared, "cells.tif"))
    headers = {ACCOUNT_HEADER: HOSTED_GUESTS_KEY}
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
    assert read_by == [HOSTED_GUESTS]


@pytest.mark.parametrize("named, served", [
    (HOSTED_GUESTS_KEY, True), ("guest", False),
], ids=["for-hosted-guests", "for-the-guest-account"])
def test_a_layer_a_hosted_guests_run_made_is_read_for_hosted_guests(hosted, monkeypatch, named, served):
    """A layer whose cells come from a file of the hosted guests' account,
    private to it as their runs make their files, is served to a read made
    for hosted guests, and is answered as a raster that could not be read to
    one made for the shared guest account."""
    from utk_curio.sandbox.app import app

    stored = _layer_of(hosted, "theirs", owner=HOSTED_GUESTS, mode=0o600, folder_mode=0o700)

    resp = app.test_client().get("/raster", query_string={"fileName": stored}, headers={ACCOUNT_HEADER: named})
    status, body = resp.status_code, resp.get_data()
    resp.close()

    assert status == (200 if served else 422), body[:500]


def test_a_read_made_for_hosted_guests_reads_the_guest_accounts_files_by_its_group(hosted, monkeypatch):
    from utk_curio.sandbox.app import app

    stored = _layer_of(hosted, "the-accounts", owner=GUEST_ACCOUNT, mode=0o640, folder_mode=0o710)

    resp = app.test_client().get(
        "/raster", query_string={"fileName": stored}, headers={ACCOUNT_HEADER: HOSTED_GUESTS_KEY},
    )
    status, body = resp.status_code, resp.get_data()
    resp.close()

    assert status == 200, body[:500]

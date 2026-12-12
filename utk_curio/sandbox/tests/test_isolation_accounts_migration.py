"""The start hands each account's folders to its own system account.

Where each account runs as a system account of its own
(``isolation/accounts.py``), what earlier starts made in
``exec-scratch/users/<key>/`` is the execution account's. The sandbox's start
hands it to the account's system account, once, before any run
(``account_folders.hand_over_at_start``, in ``hardening.apply_and_report``).
These tests make such folders as an earlier start left them, the execution
account's with the modes its runs gave them, in the test's own folder, then
start as the CI image starts the sandbox: by the system's first account, with
``curio-exec`` as the execution account.
"""

import errno
import os
import stat
import sys
from pathlib import Path

import pytest

from utk_curio.sandbox.tests import test_isolation_accounts as account_runs

#: The execution account the CI image makes.
EXEC_USER = "curio-exec"

#: The system accounts of the accounts whose user ids are 41 and 42, and of
#: the shared guest account (``accounts.uid_of``).
ACCOUNT_41 = 2_000_041
ACCOUNT_42 = 2_000_042
GUEST = 2_000_000

#: What a file of these tests holds.
CANARY = "the canary of an account"

#: The name of a run's folder (``media_dirs.kept_media_name``).
RUN = "k" + "0123456789abcdef" * 2

#: The zygote of ``test_isolation_accounts``, which runs the keys 41 and 42.
two_accounts = account_runs.two_accounts


class _OldFolders:
    """``exec-scratch`` beside the shared data folder *shared*, of the start
    whose launch folder is *launch*, and the system's temporary folder the
    start looks in, *temporary*: what the tests make in an account's folder
    is the execution account's, *execution*, as an earlier start left it."""

    def __init__(self, launch, shared, execution, temporary):
        from utk_curio.sandbox.isolation import exec_folders

        self.launch = Path(launch)
        self.shared = Path(shared)
        self.execution = execution
        self.temporary = Path(temporary)
        self.scratch = Path(exec_folders.scratch_base(str(shared)))
        self.users = self.scratch / "users"
        self.users.mkdir(parents=True, exist_ok=True)
        for folder in (self.scratch, self.users):
            os.chmod(folder, 0o711)

    def path(self, key, *names) -> Path:
        return self.users.joinpath(key, *names)

    def folder(self, key, *names, mode=0o755) -> Path:
        """The folder *names* of the account *key*'s folder, made with each
        folder above it: the account's folder ``0700``, as earlier starts made
        it, the others *mode*."""
        current = self.users / key
        self.own(current, 0o700, folder=True)
        for name in names:
            current = current / name
            self.own(current, mode, folder=True)
        return current

    def file(self, key, *names, text=CANARY, mode=0o644) -> Path:
        """The file *names* of the account *key*'s folder, holding *text*."""
        path = self.folder(key, *names[:-1]) / names[-1]
        path.write_text(text)
        self.own(path, mode)
        return path

    def own(self, path, mode, *, folder=False) -> Path:
        """*path* made the execution account's, at *mode*: a folder made
        first with *folder*."""
        if folder and not path.is_dir():
            path.mkdir()
        os.chmod(path, mode)
        os.chown(path, self.execution.pw_uid, self.execution.pw_gid, follow_symlinks=False)
        return path

    def mark(self) -> Path:
        """The mark the start writes once every account's folders are done."""
        return self.scratch / ".accounts"


def _deployed(monkeypatch, temporary):
    """The execution account's entry, named as the CI image names it, with
    *temporary* as the system's temporary folder the start looks in. Fails,
    never skips, where the start cannot run so: the unit job's image runs
    it."""
    import pwd

    from utk_curio.sandbox.isolation import hardening

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("these starts need Linux and the system's first account, as in the CI image")
    try:
        execution = pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    temporary.mkdir(exist_ok=True)
    os.chmod(temporary, 0o1777)
    monkeypatch.setattr(hardening, "TEMPORARY_FOLDERS", (str(temporary),), raising=False)
    return execution


@pytest.fixture
def old_folders(tmp_path, monkeypatch):
    """:class:`_OldFolders` of a start in the test's own folder."""
    execution = _deployed(monkeypatch, tmp_path / "temporary")
    launch = tmp_path / "launch"
    shared = launch / ".curio" / "data"
    shared.mkdir(parents=True)
    for folder in (launch, launch / ".curio", shared):
        os.chmod(folder, 0o755)
    return _OldFolders(launch, shared, execution, tmp_path / "temporary")


def _start(old):
    """The sandbox's start, as it starts with fork isolation."""
    from utk_curio.sandbox.isolation import hardening

    return hardening.apply_and_report(
        str(old.launch), str(old.shared), uid=old.execution.pw_uid, gid=None, hosted=False,
    )


def _owner_and_mode(path) -> tuple | None:
    """``(uid, gid, mode)`` of *path* itself; None when nothing has that
    name."""
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        return None
    return status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)


def _owners_below(top) -> set:
    """The owners of *top* and of everything below it, following no link;
    empty when nothing has that name."""
    if not os.path.lexists(top):
        return set()
    return {os.lstat(top).st_uid} | {status[1] for status in _every_status(top).values()}


def _every_status(top) -> dict:
    """Each entry below *top*, by its path from it: its inode, owner, group,
    mode and the time its status last changed."""
    found = {}
    for here, folders, files in os.walk(top):
        for name in folders + files:
            path = os.path.join(here, name)
            status = os.lstat(path)
            found[os.path.relpath(path, top)] = (
                status.st_ino, status.st_uid, status.st_gid, status.st_mode, status.st_ctime_ns,
            )
    return found


def test_boot_hands_each_accounts_folder_to_its_uid(old_folders):
    """Each account's folder, and all it holds, is its system account's, at
    the modes each account's folders have: its folder and its media
    folder's folders pass its group through, its cached objects are read by
    its group, and everything else is its own alone. A second start changes
    nothing."""
    for key in ("41", "42"):
        old_folders.file(key, "notes.txt")
        old_folders.file(key, "results", "table.csv")
        old_folders.file(key, "media", "objects", "ds-1", "object.txt")
        old_folders.file(key, "media", "kept", RUN, "frames", "frame.txt")
    expected = {
        (): 0o710,
        ("work",): 0o700,
        ("work", "notes.txt"): 0o600,
        ("work", "results"): 0o700,
        ("work", "results", "table.csv"): 0o600,
        ("media",): 0o710,
        ("media", "objects"): 0o710,
        ("media", "objects", "ds-1"): 0o710,
        ("media", "objects", "ds-1", "object.txt"): 0o640,
        ("media", "kept"): 0o710,
        ("media", "kept", RUN): 0o700,
        ("media", "kept", RUN, "frames"): 0o700,
        ("media", "kept", RUN, "frames", "frame.txt"): 0o600,
    }

    _start(old_folders)

    for key, uid in (("41", ACCOUNT_41), ("42", ACCOUNT_42)):
        found = {names: _owner_and_mode(old_folders.path(key, *names)) for names in expected}
        assert found == {names: (uid, uid, mode) for names, mode in expected.items()}, key
        assert sorted(os.listdir(old_folders.path(key))) == ["media", "work"]
    done = _every_status(old_folders.users)

    _start(old_folders)

    assert _every_status(old_folders.users) == done
    assert old_folders.mark().is_file()


def test_boot_moves_the_old_work_files_and_closes_their_modes(two_accounts, monkeypatch):
    """What the account's runs left at the top of its folder moves into its
    ``work`` folder, its own alone: a run of the account still opens it by
    the name it had, and a run of an editor it invited cannot."""
    _deployed(monkeypatch, two_accounts.base / "temporary")
    old = _OldFolders(two_accounts.base, two_accounts.shared, two_accounts.execution, two_accounts.base / "temporary")
    old.file("41", "notes.txt")
    old.file("41", "results", "table.csv")

    _start(old)

    moved = old.path("41", "work", "notes.txt")
    assert _owner_and_mode(moved) == (ACCOUNT_41, ACCOUNT_41, 0o600)
    assert _owner_and_mode(old.path("41", "work", "results")) == (ACCOUNT_41, ACCOUNT_41, 0o700)
    own = account_runs._answers(account_runs._run(two_accounts, "41", account_runs._tries(
        read="print('text=' + open('notes.txt').read())",
        listed="print('names=' + ','.join(os.listdir('results')))",
    )))
    assert own == {"text": CANARY, "read": "done", "names": "table.csv", "listed": "done"}
    editor = account_runs._answers(account_runs._run(two_accounts, "42", account_runs._tries(
        read=f"open({str(moved)!r}).read()",
    ), library_keys=["41"]))
    assert editor == {"read": "refused"}


def test_boot_gives_each_account_its_own_copy_of_a_shared_file(old_folders):
    """A file whose names are in two accounts' folders becomes two files,
    each its account's alone, with the same bytes."""
    first = old_folders.file("41", "shared.txt")
    os.link(first, old_folders.folder("42") / "shared.txt")

    _start(old_folders)

    for key, uid in (("41", ACCOUNT_41), ("42", ACCOUNT_42)):
        assert _owner_and_mode(old_folders.path(key, "work", "shared.txt")) == (uid, uid, 0o600), key
    mine = os.lstat(old_folders.path("41", "work", "shared.txt"))
    theirs = os.lstat(old_folders.path("42", "work", "shared.txt"))
    assert (mine.st_nlink, theirs.st_nlink) == (1, 1)
    assert mine.st_ino != theirs.st_ino
    for key in ("41", "42"):
        assert old_folders.path(key, "work", "shared.txt").read_text() == CANARY


def test_boot_copies_a_file_with_a_name_outside_the_accounts_folders_for_each_account(old_folders):
    """A file of the execution account's whose name is also outside the
    accounts' folders, as the files a dataset published before publishing
    kept fixed copies still are, stays the execution account's as it was,
    for the backend's start to make that name a fixed copy
    (``carry.fixed_copies_at_start``) whichever start reaches it first: each
    account's name of it becomes a copy of the account's own."""
    from utk_curio.sandbox.isolation import exec_folders

    publisher = old_folders.file("41", "media", "kept", RUN, "frame.txt")
    published = old_folders.launch / ".curio" / "published" / "ds-1@1" / "kept" / RUN
    published.mkdir(parents=True)
    os.link(publisher, published / "frame.txt")
    os.link(publisher, old_folders.folder("42", "media", "kept", RUN) / "frame.txt")
    was = os.lstat(publisher)

    _start(old_folders)

    kept = os.lstat(published / "frame.txt")
    assert (kept.st_ino, kept.st_uid, stat.S_IMODE(kept.st_mode)) == (was.st_ino, was.st_uid, 0o644)
    assert kept.st_nlink == 1
    for key, uid in (("41", ACCOUNT_41), ("42", ACCOUNT_42)):
        name = old_folders.path(key, "media", "kept", RUN, "frame.txt")
        status = os.lstat(name)
        assert (status.st_uid, status.st_nlink) == (uid, 1), key
        assert status.st_ino != was.st_ino
        assert name.read_text() == CANARY
    # The backend's start opens the published name as the execution account's.
    with exec_folders.open_base(str(published)) as folder:
        folder.account = old_folders.execution.pw_uid
        os.close(folder.open_fd("frame.txt"))


def test_boot_leaves_a_fixed_copy_as_it_is(old_folders):
    """After the backend's start made a published file a fixed copy and
    pointed an adder's name at it, the start leaves both names of the copy
    as they are and hands the publisher's own file to the publisher."""
    publisher = old_folders.file("41", "media", "kept", RUN, "frame.txt")
    published = old_folders.launch / ".curio" / "published" / "ds-1@1" / "kept" / RUN
    published.mkdir(parents=True)
    fixed = published / "frame.txt"
    fixed.write_text(CANARY)
    os.chmod(fixed, 0o644)
    os.link(fixed, old_folders.folder("42", "media", "kept", RUN) / "frame.txt")
    was = os.lstat(fixed)

    _start(old_folders)

    added = os.lstat(old_folders.path("42", "media", "kept", RUN, "frame.txt"))
    assert (added.st_ino, added.st_uid, added.st_gid, stat.S_IMODE(added.st_mode)) == (
        was.st_ino, was.st_uid, was.st_gid, 0o644,
    )
    assert added.st_nlink == 2
    assert _owner_and_mode(publisher) == (ACCOUNT_41, ACCOUNT_41, 0o600)


def test_boot_follows_no_link(old_folders):
    """A link in an account's folder is handed over as a link: what it
    names, the server's file or the execution account's, keeps its owner
    and mode."""
    servers = old_folders.launch / "servers.txt"
    servers.write_text(CANARY)
    os.chmod(servers, 0o644)
    elsewhere = old_folders.launch / "elsewhere.txt"
    elsewhere.write_text(CANARY)
    old_folders.own(elsewhere, 0o644)
    folder = old_folders.folder("41")
    os.symlink(servers, folder / "to-servers.txt")
    os.symlink(elsewhere, folder / "to-elsewhere.txt")
    os.symlink(old_folders.launch, folder / "to-launch")
    for name in ("to-servers.txt", "to-elsewhere.txt", "to-launch"):
        os.chown(folder / name, old_folders.execution.pw_uid, old_folders.execution.pw_gid, follow_symlinks=False)
    targets = {path: _owner_and_mode(path) for path in (servers, elsewhere, old_folders.launch)}

    _start(old_folders)

    for name, target in (("to-servers.txt", servers), ("to-elsewhere.txt", elsewhere), ("to-launch", old_folders.launch)):
        link = old_folders.path("41", "work", name)
        assert link.is_symlink(), name
        assert os.readlink(link) == str(target)
        assert os.lstat(link).st_uid == ACCOUNT_41
    assert {path: _owner_and_mode(path) for path in targets} == targets


def test_boot_leaves_a_folder_with_another_name_as_it_is(old_folders, capsys):
    """A folder of ``users`` whose name names no account is left as it is,
    and the start's log names it."""
    other = old_folders.folder("ci-x")
    inside = old_folders.file("ci-x", "notes.txt")
    was = {path: _owner_and_mode(path) for path in (other, inside)}

    _start(old_folders)

    assert {path: _owner_and_mode(path) for path in was} == was
    assert "ci-x" in capsys.readouterr().err


def test_boot_removes_what_past_runs_left(old_folders):
    """The execution account's folders of past runs in ``exec-scratch`` go,
    and so do its entries at the top of the system's temporary folder, and
    the shared guest account's hosted guests' folders: a folder of a run as
    an account's system account, and an entry of the server's, stay."""
    left = old_folders.own(old_folders.scratch / "exec-1a2b3c4d", 0o700, folder=True)
    (left / "out.txt").write_text(CANARY)
    old_folders.own(left / "out.txt", 0o644)
    pip = old_folders.own(old_folders.scratch / "pip-5e6f7a8b", 0o700, folder=True)
    accounts_run = old_folders.scratch / "exec-9c8d7e6f"
    accounts_run.mkdir()
    os.chown(accounts_run, ACCOUNT_41, ACCOUNT_41)
    temporary_file = old_folders.temporary / "past-run.txt"
    temporary_file.write_text(CANARY)
    old_folders.own(temporary_file, 0o644)
    temporary_folder = old_folders.own(old_folders.temporary / "past-run", 0o755, folder=True)
    (temporary_folder / "inside.txt").write_text(CANARY)
    servers = old_folders.temporary / "servers.txt"
    servers.write_text(CANARY)
    old_folders.file("guest", "media", "visitors", "v1", "kept", RUN, "frame.txt")
    guests = old_folders.file("guest", "media", "kept", RUN, "frame.txt")

    _start(old_folders)

    for gone in (left, pip, temporary_file, temporary_folder, old_folders.path("guest", "media", "visitors")):
        assert not os.path.lexists(gone), gone
    assert accounts_run.is_dir() and servers.is_file()
    assert _owner_and_mode(guests) == (GUEST, GUEST, 0o600)


def test_boot_never_gives_the_hosted_guests_folder_to_the_guest_account(old_folders):
    """The shared guest account's ``media/visitors`` is the hosted guests'
    own: the start removes it, and what of it cannot be removed, here
    folders deeper than any walk goes, stays the execution account's as it
    was, while the rest of the guest account's folder is handed over."""
    from utk_curio.sandbox.isolation import exec_folders

    old_folders.file("guest", "media", "visitors", "v1", "kept", RUN, "frame.txt")
    old_folders.folder("guest", "media", "visitors", "v1", *["d"] * (exec_folders.DEPTH + 4))
    old_folders.file("guest", "media", "objects", "ds-1", "object.txt")

    _start(old_folders)

    assert _owner_and_mode(old_folders.path("guest")) == (GUEST, GUEST, 0o710)
    assert _owner_and_mode(old_folders.path("guest", "media", "objects", "ds-1", "object.txt")) == (
        GUEST, GUEST, 0o640,
    )
    owners = _owners_below(old_folders.path("guest", "media", "visitors"))
    assert owners <= {old_folders.execution.pw_uid}, owners


def test_an_account_whose_folder_cannot_be_handed_over_is_left_and_the_others_go_on(old_folders, capsys):
    """An account whose folder another uid holds keeps it as it is, its runs
    refused, and the start's log names it; the other account's folder is
    handed over all the same, and a later start that finds the folder the
    execution account's finishes it."""
    blocked = old_folders.file("41", "notes.txt").parent
    os.chown(blocked, 4242, 4242)
    old_folders.file("42", "notes.txt")

    _start(old_folders)

    assert _owner_and_mode(blocked) == (4242, 4242, 0o700)
    assert _owner_and_mode(old_folders.path("42")) == (ACCOUNT_42, ACCOUNT_42, 0o710)
    said = capsys.readouterr().err
    assert "account 41" in said and "4242" in said, said
    assert not old_folders.mark().exists()

    os.chown(blocked, old_folders.execution.pw_uid, old_folders.execution.pw_gid)
    _start(old_folders)

    assert _owner_and_mode(blocked) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(old_folders.path("41", "work", "notes.txt")) == (ACCOUNT_41, ACCOUNT_41, 0o600)
    assert old_folders.mark().is_file()


def _made_the_servers(old, key) -> Path:
    """The folder of the account *key* in *old* made the server's own,
    ``0700``, as a backend made one while no account ran as a system account
    of its own; what it holds stays as it is. Its path."""
    folder = old.path(key)
    folder.mkdir(exist_ok=True)
    os.chown(folder, 0, 0)
    os.chmod(folder, 0o700)
    return folder


def test_a_runs_preparation_is_refused_a_folder_of_the_servers_own_that_holds_anything_before_the_pass_is_over(
    old_folders,
):
    """While the start's pass is not over, its mark not written, the folder
    of an account that is the server's own and holds anything is the pass's
    alone to hand over: a run's preparation is refused, in words that say
    the server hands it over as it starts, and leaves the folder as it
    was."""
    from utk_curio.sandbox.isolation import exec_folders

    old_folders.file("41", "notes.txt")
    folder = _made_the_servers(old_folders, "41")
    was = _every_status(folder)

    with pytest.raises(exec_folders.NotHandedOver, match="the server hands it over as it starts"):
        exec_folders.prepare_account_work(str(folder), ACCOUNT_41)

    assert _owner_and_mode(folder) == (0, 0, 0o700)
    assert _every_status(folder) == was


@pytest.mark.parametrize("found", ["the-pass-over", "nothing-in-it"])
def test_a_runs_preparation_hands_over_a_folder_of_the_servers_own_once_the_pass_is_over_or_when_it_holds_nothing(
    old_folders, found,
):
    """A run's preparation hands the folder of an account that is the
    server's own to the account's system account once the start's pass is
    over, its mark written, and before that when the folder holds nothing,
    nothing in it waiting for the pass; the run's ``work`` folder is made
    there."""
    from utk_curio.sandbox.isolation import exec_folders

    if found == "the-pass-over":
        old_folders.file("41", "notes.txt")
        old_folders.mark().write_text("{}\n")
    folder = _made_the_servers(old_folders, "41")

    work = exec_folders.prepare_account_work(str(folder), ACCOUNT_41)

    assert _owner_and_mode(folder) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(work) == (ACCOUNT_41, ACCOUNT_41, 0o700)


def test_a_new_accounts_folder_another_process_made_and_fills_is_not_refused_before_the_pass_is_over(
    old_folders, monkeypatch,
):
    """While the start's pass is not over, its mark not written, a run's
    preparation finds the folder of an account the server's own and holding
    nothing, as another preparation or a request has just made it, and that
    one hands it to the account and makes its ``media`` folder there as this
    one looks in it: the preparation reads the folder's owner again once it
    finds an entry there, takes the folder as the account's and makes its
    run's ``work`` folder there."""
    from utk_curio.sandbox.isolation import exec_folders

    folder = _made_the_servers(old_folders, "41")
    media = folder / "media"
    scanning = exec_folders.Folder.scan

    def made_meanwhile(self):
        if os.path.realpath(self.path) == os.path.realpath(folder) and not media.exists():
            os.chown(folder, ACCOUNT_41, ACCOUNT_41)
            media.mkdir()
            os.chown(media, ACCOUNT_41, ACCOUNT_41)
        return scanning(self)

    monkeypatch.setattr(exec_folders.Folder, "scan", made_meanwhile)

    work = exec_folders.prepare_account_work(str(folder), ACCOUNT_41)

    assert _owner_and_mode(folder) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(media) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(work) == (ACCOUNT_41, ACCOUNT_41, 0o700)
    assert not old_folders.mark().exists()


def test_the_start_after_a_pass_that_left_a_folder_of_the_servers_own_walks_it_and_hands_it_over(
    old_folders, monkeypatch,
):
    """A pass that leaves the folder of an account that is the server's own
    leaves it as it was, and a run's preparation is refused there until a
    later start finishes it, while the other account's folder is handed
    over. The next start walks it as any other: what the account's runs
    left at its top moves into its ``work`` folder, its name of a file with
    a name outside the accounts' folders becomes a copy of its own, and the
    folder is handed over last."""
    from utk_curio.sandbox.isolation import account_folders, exec_folders

    old_folders.file("41", "notes.txt")
    publisher = old_folders.file("41", "media", "kept", RUN, "frame.txt")
    published = old_folders.launch / ".curio" / "published" / "ds-1@1" / "kept" / RUN
    published.mkdir(parents=True)
    os.link(publisher, published / "frame.txt")
    was = os.lstat(publisher)
    folder = _made_the_servers(old_folders, "41")
    old_folders.file("42", "notes.txt")
    moving = account_folders._move_into_work

    def failing_for_41(account, uid, done):
        if uid == ACCOUNT_41:
            raise OSError(errno.EIO, "Input/output error")
        return moving(account, uid, done)

    with monkeypatch.context() as stopped:
        stopped.setattr(account_folders, "_move_into_work", failing_for_41)
        _start(old_folders)

    assert _owner_and_mode(folder) == (0, 0, 0o700)
    assert sorted(os.listdir(folder)) == ["media", "notes.txt"]
    assert _owner_and_mode(old_folders.path("42")) == (ACCOUNT_42, ACCOUNT_42, 0o710)
    assert not old_folders.mark().exists()
    with pytest.raises(exec_folders.NotHandedOver):
        exec_folders.prepare_account_work(str(folder), ACCOUNT_41)
    assert _owner_and_mode(folder) == (0, 0, 0o700)

    _start(old_folders)

    assert sorted(os.listdir(folder)) == ["media", "work"]
    assert _owner_and_mode(old_folders.path("41", "work", "notes.txt")) == (ACCOUNT_41, ACCOUNT_41, 0o600)
    copied = os.lstat(publisher)
    assert (copied.st_uid, copied.st_nlink) == (ACCOUNT_41, 1)
    assert copied.st_ino != was.st_ino
    assert publisher.read_text() == CANARY
    kept = os.lstat(published / "frame.txt")
    assert (kept.st_ino, kept.st_nlink) == (was.st_ino, 1)
    assert _owner_and_mode(folder) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert old_folders.mark().is_file()


def test_what_past_runs_left_that_stays_is_named_with_why_and_the_accounts_go_on(old_folders, capsys):
    """A past run's folder deeper than any removal goes stays, and keeps
    the mark from being written: the start's log names it and why, and says
    what keeps the hand-over from being over, while each account's folder is
    handed over all the same."""
    from utk_curio.sandbox.isolation import exec_folders

    past = old_folders.own(old_folders.scratch / "exec-1a2b3c4d", 0o700, folder=True)
    inner = past
    for _ in range(exec_folders.DEPTH + 2):
        inner = old_folders.own(inner / "d", 0o700, folder=True)
    old_folders.file("41", "notes.txt")

    _start(old_folders)

    said = capsys.readouterr().err
    assert f"{past}, left by a past run, could not be removed" in said, said
    assert f"a removal goes no deeper than {exec_folders.DEPTH} folders" in said, said
    assert "the hand-over is not over: 1 entr(ies) left by past runs not removed;" in said, said
    assert past.is_dir()
    assert _owner_and_mode(old_folders.path("41")) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert not old_folders.mark().exists()


def test_a_start_goes_on_past_a_temporary_folder_it_cannot_list_and_is_not_over(old_folders, monkeypatch, capsys):
    """A temporary folder that cannot be listed now, however it is listed,
    keeps what past runs left in it, and keeps the mark from being written:
    the start's log names the folder, while the past run's folder in
    ``exec-scratch`` goes and each account's folder is handed over all the
    same. The next start, which lists it, removes what is left and writes
    the mark."""
    from utk_curio.backend.tests._support import folder_links
    from utk_curio.sandbox.isolation import exec_folders

    past = old_folders.own(old_folders.scratch / "exec-1a2b3c4d", 0o700, folder=True)
    left = old_folders.temporary / "past-run.txt"
    left.write_text(CANARY)
    old_folders.own(left, 0o644)
    old_folders.file("41", "notes.txt")
    temporary = os.path.realpath(old_folders.temporary)
    whole = exec_folders.Folder.entries

    with monkeypatch.context() as refusing:
        refused = folder_links.cannot_list(
            refusing, old_folders.temporary.name, errno.EIO, within=old_folders.temporary.parent,
        )

        def entries(folder):
            if os.path.realpath(folder.path) == temporary:
                refused.append(folder.path)
                raise OSError(errno.EIO, os.strerror(errno.EIO), folder.path)
            return whole(folder)

        refusing.setattr(exec_folders.Folder, "entries", entries)
        _start(old_folders)

    assert refused, "the temporary folder was never listed"
    assert _owner_and_mode(old_folders.path("41")) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert not os.path.lexists(past)
    assert left.is_file()
    assert not old_folders.mark().exists()
    said = capsys.readouterr().err
    assert f"what past runs left in {old_folders.temporary} could not all be read or removed:" in said, said
    assert (
        "the hand-over is not over: 1 folder(s) where what past runs left could not all be read or removed;"
    ) in said, said

    _start(old_folders)

    assert not os.path.lexists(left)
    assert old_folders.mark().is_file()


@pytest.mark.parametrize("where", ["its-listing", "a-folders-status"])
def test_a_start_goes_on_past_the_accounts_folders_it_cannot_list_or_read_and_is_not_over(
    old_folders, monkeypatch, capsys, where,
):
    """The folder of the accounts' folders cannot be listed now past its
    first account, or the second account's folder's status cannot be read
    now: the start hands the first account's folder over all the same,
    leaves the second's as it is, says in its log that the accounts' folders
    could not all be listed or read, and writes no mark. The next start,
    which reads them all, hands the second over and writes the mark."""
    from utk_curio.backend.tests._support import folder_links

    for key in ("41", "42"):
        old_folders.file(key, "notes.txt")
    execution = (old_folders.execution.pw_uid, old_folders.execution.pw_gid)

    with monkeypatch.context() as refusing:
        if where == "its-listing":
            met = folder_links.cannot_list(refusing, "users", errno.EIO, within=old_folders.scratch, after=1)
        else:
            met = folder_links.cannot_look_up(refusing, "42", errno.EIO, within=old_folders.users)
        _start(old_folders)

    assert met, "the start met nothing it could not list or read"
    assert _owner_and_mode(old_folders.path("41")) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(old_folders.path("42"))[:2] == execution
    assert _owner_and_mode(old_folders.path("42", "notes.txt"))[:2] == execution
    assert not old_folders.mark().exists()
    said = capsys.readouterr().err
    assert (
        f"the accounts' folders in {old_folders.users} could not all be listed or read now (1 not read)"
    ) in said, said
    assert "the hand-over is not over: the accounts' folders not all listed or read;" in said, said

    _start(old_folders)

    assert _owner_and_mode(old_folders.path("42")) == (ACCOUNT_42, ACCOUNT_42, 0o710)
    assert _owner_and_mode(old_folders.path("42", "work", "notes.txt"))[:2] == (ACCOUNT_42, ACCOUNT_42)
    assert old_folders.mark().is_file()


def test_the_start_writes_how_far_it_has_come_while_it_runs_and_keeps_every_line(old_folders, monkeypatch):
    """While the start's pass runs, a line in ``exec-scratch`` says how far
    it has come, the accounts walked of how many among it, for the deploy's
    wait to read, and it goes as the pass ends. Every line the pass says is
    added to its log, the server's own alone, after those of an earlier
    start, which no start empties."""
    from utk_curio.sandbox.isolation import account_folders

    monkeypatch.setattr(account_folders, "PROGRESS_EVERY", 0)
    blocked = old_folders.file("41", "notes.txt").parent
    os.chown(blocked, 4242, 4242)
    for key in ("42", "43"):
        old_folders.file(key, "notes.txt")
    progress = old_folders.scratch / ".accounts-progress"
    log = old_folders.scratch / ".accounts.log"
    seen = []
    settle = account_folders._settle_shared_files

    def settling(*args):
        seen.append(progress.read_text())
        return settle(*args)

    monkeypatch.setattr(account_folders, "_settle_shared_files", settling)

    _start(old_folders)

    assert len(seen) == 1 and "2 of 2 account(s) walked, " in seen[0], seen
    assert not os.path.lexists(progress)
    first = log.read_text()
    assert "2 of 2 account(s) walked, " in first and "the folder of the account 41 " in first, first
    assert _owner_and_mode(log) == (0, 0, 0o600)

    os.chown(blocked, old_folders.execution.pw_uid, old_folders.execution.pw_gid)
    _start(old_folders)

    assert old_folders.mark().is_file()
    later = log.read_text()
    assert later.startswith(first), later
    assert "1 of 1 account(s) walked, " in later[len(first):], later


#: How a line that says how far a pass has come starts (``_Pass.progress``).
PROGRESS_LINE = "handing the accounts' folders over, "

#: The folder a past run left in ``exec-scratch``.
PAST_RUN = "exec-1a2b3c4d"

#: Each stretch of the start's pass, by the marks that open and close it
#: (:func:`_marks_of_the_pass`), with how many lines saying how far the pass
#: has come it holds at least, all its times together, while the pass says
#: one at each look: one for each entry or account's folder the pass reads,
#: walks, moves, removes or hands over there, in the folders
#: :func:`_left_by_earlier_starts` makes. Walking each account's folder is
#: the control.
STRETCHES = {
    "walking-each-accounts-folder": (("in", "walk"), ("out", "walk"), 3),
    "listing-the-accounts": (("in", "_accounts_to_hand_over"), ("out", "_accounts_to_hand_over"), 3),
    "moving-what-each-accounts-runs-left-into-work": (("in", "_move_into_work"), ("out", "_move_into_work"), 5),
    "looking-for-a-work-folder-an-earlier-start-began": (
        ("in", "_work_being_made"), ("out", "_work_being_made"), 6,
    ),
    "going-on-to-the-first-accounts-folder-to-move": (
        ("out", "_accounts_to_hand_over"), ("in", "_move_into_work"), 1,
    ),
    "removing-a-past-runs-folder": (("in", f"remove {PAST_RUN}"), ("out", f"remove {PAST_RUN}"), 4),
    "removing-the-hosted-guests-folder": (("in", "remove visitors"), ("out", "remove visitors"), 4),
    "reading-a-temporary-folder": (("in", "temporary"), ("out", "temporary"), 2),
    "handing-each-accounts-folder-over-last": (("out", "_settle_shared_files"), ("in", "_tell"), 3),
}


def _left_by_earlier_starts(old):
    """What earlier starts left in *old*: four entries at the top of the
    folder of the account 41 and one at the top of 42's, which move into
    their ``work`` folders, a hosted guest's folder four entries deep, a
    past run's folder of four entries, and two entries of the server's own
    at the top of the temporary folder, which stay."""
    for name in ("a.txt", "b.txt", "notes.txt"):
        old.file("41", name)
    old.file("41", "results", "table.csv")
    old.file("42", "notes.txt")
    old.file("guest", "media", "visitors", "v1", "kept", RUN, "frame.txt")
    past = old.own(old.scratch / PAST_RUN, 0o700, folder=True)
    inner = old.own(past / "inner", 0o700, folder=True)
    for folder, names in ((past, ("out.txt",)), (inner, ("a.txt", "b.txt"))):
        for name in names:
            (folder / name).write_text(CANARY)
            old.own(folder / name, 0o644)
    for name in ("servers.txt", "other.txt"):
        (old.temporary / name).write_text(CANARY)


def _marks_of_the_pass(monkeypatch, old) -> list:
    """What the start's pass in *old* says and where it goes, in order, as
    it goes: each line it says, ``("said", line)``, and the start and the
    end of each call that opens or closes a stretch of :data:`STRETCHES`,
    ``("in", name)`` and ``("out", name)``."""
    from utk_curio.sandbox.isolation import account_folders, exec_folders

    marks = []
    monkeypatch.setattr(account_folders, "_say", lambda line: marks.append(("said", line)))
    temporary = str(old.temporary)
    named = {
        (account_folders, "_accounts_to_hand_over"): lambda *_args: "_accounts_to_hand_over",
        (account_folders, "_move_into_work"): lambda *_args: "_move_into_work",
        (account_folders, "_work_being_made"): lambda *_args: "_work_being_made",
        (account_folders, "_settle_shared_files"): lambda *_args: "_settle_shared_files",
        (account_folders, "_tell"): lambda *_args: "_tell",
        (account_folders, "_hand_over_tree"): lambda _folder, names, *_rest: "walk" if names == () else None,
        (account_folders, "_remove_entries_of"): (
            lambda folder, *_rest: "temporary" if folder.path == temporary else None
        ),
        (exec_folders.Folder, "remove"): (
            lambda _folder, name, *_rest: f"remove {name}" if name in (PAST_RUN, "visitors") else None
        ),
    }
    for (owner, function), name_of in named.items():
        _mark_each_call(monkeypatch, owner, function, name_of, marks)
    return marks


def _mark_each_call(monkeypatch, owner, function, name_of, marks) -> None:
    """Put in *marks* the start and the end of each call of *owner*'s
    *function* that *name_of*, given the call's arguments, names, each
    call then made as it was asked."""
    real = getattr(owner, function)

    def marked(*args, **kwargs):
        name = name_of(*args)
        if name is None:
            return real(*args, **kwargs)
        marks.append(("in", name))
        try:
            return real(*args, **kwargs)
        finally:
            marks.append(("out", name))

    monkeypatch.setattr(owner, function, marked)


def _progress_within(marks, opening, closing) -> list:
    """How many lines saying how far the pass has come each stretch of
    *marks* holds, from each mark *opening* to the first mark *closing*
    after it."""
    counts = []
    for at, mark in enumerate(marks):
        if mark == opening:
            end = marks.index(closing, at + 1)
            counts.append(sum(
                1 for kind, said in marks[at + 1:end] if kind == "said" and said.startswith(PROGRESS_LINE)
            ))
    return counts


@pytest.mark.parametrize("stretch", list(STRETCHES))
def test_the_start_says_how_far_it_has_come_through_each_stretch_of_its_pass(old_folders, monkeypatch, stretch):
    """The start's pass looks whether to say how far it has come between the
    entries and the accounts' folders it reads, walks, moves, removes or
    hands over, in each stretch of the pass, inside a folder it removes
    too: with a line said at each look, each stretch holds one for each of
    them. So a stretch that takes long on a large server still changes the
    line the deploy's wait reads."""
    from utk_curio.sandbox.isolation import account_folders

    monkeypatch.setattr(account_folders, "PROGRESS_EVERY", 0)
    _left_by_earlier_starts(old_folders)
    marks = _marks_of_the_pass(monkeypatch, old_folders)
    opening, closing, least = STRETCHES[stretch]

    _start(old_folders)

    assert old_folders.mark().is_file(), [said for kind, said in marks if kind == "said"]
    within = _progress_within(marks, opening, closing)
    assert within and all(within) and sum(within) >= least, (stretch, within)


def test_the_start_says_how_far_it_has_come_between_the_lines_that_name_the_accounts_it_left(
    old_folders, monkeypatch,
):
    """The start's pass looks whether to say how far it has come before each
    line that names an account it left, and names every one: with a line
    said at each look, one comes before each of those lines. So a pass that
    leaves many accounts still changes the line the deploy's wait reads
    while it names them."""
    from utk_curio.sandbox.isolation import account_folders

    monkeypatch.setattr(account_folders, "PROGRESS_EVERY", 0)
    for key in ("41", "42", "43"):
        os.chown(old_folders.file(key, "notes.txt").parent, 4242, 4242)
    marks = _marks_of_the_pass(monkeypatch, old_folders)

    _start(old_folders)

    told = marks[marks.index(("in", "_tell")):marks.index(("out", "_tell"))]
    lines = [said for kind, said in told if kind == "said"]
    named = [at for at, line in enumerate(lines) if line.startswith("the folder of the account ")]
    assert [lines[at].split()[5] for at in named] == ["41", "42", "43"], lines
    assert all(at > 0 and lines[at - 1].startswith(PROGRESS_LINE) for at in named), lines


def test_a_copy_a_stopped_start_was_writing_goes(old_folders):
    """A copy an earlier start was writing when it stopped, the server's own
    under a name that starts with ``.curio-copy-``, goes as the next start
    walks the account's folder, while a file of such a name the account's
    runs made is handed over as any other."""
    table = old_folders.file("41", "results", "table.csv")
    stopped = table.parent / (".curio-copy-" + "0" * 32)
    stopped.write_text(CANARY)
    os.chmod(stopped, 0o600)
    made = old_folders.file("41", "results", ".curio-copy-" + "1" * 32)

    _start(old_folders)

    assert not os.path.lexists(old_folders.path("41", "work", "results", stopped.name))
    assert _owner_and_mode(old_folders.path("41", "work", "results", made.name)) == (ACCOUNT_41, ACCOUNT_41, 0o600)
    assert _owner_and_mode(old_folders.path("41", "work", "results", "table.csv")) == (ACCOUNT_41, ACCOUNT_41, 0o600)
    assert old_folders.mark().is_file()

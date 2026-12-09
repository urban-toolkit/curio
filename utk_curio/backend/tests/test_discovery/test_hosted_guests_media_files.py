"""A file in the hosted guests' folder of the shared guest account's media
folder is opened as theirs where each account runs as a system account of
its own (``media_dirs.media_folder``): a file of several names their runs
made there is served, and one of several names of another owner there is
not. Checked as the CI image runs the backend, by the system's first
account, with ``curio-exec`` as the execution account, in the test's own
folder.
"""

import os
import sys

import pytest

#: The execution account the CI image makes.
EXEC_USER = "curio-exec"

#: A hosted guest's folder, named as ``visitor_copies.visitor_of`` names it.
VISITOR = "v" + "0123456789abcdef" * 2

#: A run's folder (``media_dirs.kept_media_name``).
RUN = "k" + "fedcba9876543210" * 2

#: What a run derived.
FRAME = b"a frame a hosted guest's run derived"


def _hosted_guests_run(tmp_path, monkeypatch):
    """The folder of the run :data:`RUN` in the hosted guest :data:`VISITOR`'s
    own folder, every folder on the way as the start and their runs leave
    it, where each account runs as a system account of its own, in the
    test's own folder: its path. Fails, never skips, where the backend
    cannot run so: the unit job's image runs it."""
    import pwd

    from utk_curio.sandbox.isolation import accounts, exec_folders

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("this needs Linux and the system's first account, as in the CI image")
    try:
        pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    users = tmp_path / exec_folders.SCRATCH_SUBDIR / exec_folders.USERS
    guest = users / accounts.GUEST_KEY
    run = guest / "media" / "visitors" / VISITOR / "kept" / RUN
    run.mkdir(parents=True)
    for folder in (users.parent, users):
        os.chmod(folder, 0o711)
    for folder, owner, mode in (
        (guest, accounts.BASE, exec_folders.ACCOUNT_FOLDER_MODE),
        (guest / "media", accounts.BASE, exec_folders.MEDIA_MODES[0]),
        (guest / "media" / "visitors", accounts.VISITORS, 0o700),
        (guest / "media" / "visitors" / VISITOR, accounts.VISITORS, 0o700),
        (guest / "media" / "visitors" / VISITOR / "kept", accounts.VISITORS, 0o700),
        (run, accounts.VISITORS, 0o700),
    ):
        os.chown(folder, owner, owner)
        os.chmod(folder, mode)
    return run


def _of_two_names(run, name, owner):
    """The file *name* of the run's folder *run*, *owner*'s, given a second
    name beside it."""
    path = run / name
    path.write_bytes(FRAME)
    os.chown(path, owner, owner)
    os.chmod(path, 0o600)
    os.link(path, run / f"again-{name}")


def test_a_file_of_several_names_the_hosted_guests_runs_made_in_their_folder_is_served(tmp_path, monkeypatch):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts

    run = _hosted_guests_run(tmp_path, monkeypatch)
    _of_two_names(run, "frame.png", accounts.VISITORS)

    names = (*media_dirs.derived_names(VISITOR, kept=RUN), "frame.png")
    with media_dirs.open_media_file(accounts.GUEST_KEY, *names) as handle:
        assert handle.read() == FRAME


def test_a_file_of_several_names_of_another_owner_in_their_folder_is_not_served(tmp_path, monkeypatch):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts

    run = _hosted_guests_run(tmp_path, monkeypatch)
    _of_two_names(run, "frame.png", accounts.BASE)

    names = (*media_dirs.derived_names(VISITOR, kept=RUN), "frame.png")
    with pytest.raises(FileNotFoundError):
        media_dirs.open_media_file(accounts.GUEST_KEY, *names)

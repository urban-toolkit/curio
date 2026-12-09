"""The runs' folders saved outputs record, opened once at the start to the
editors each account invited (``media_grants.open_saved_outputs``), where
each account runs as a system account of its own: checked as the CI image
runs the backend, by the system's first account, with ``curio-exec`` as the
execution account, in the test's own folder.
"""

import json
import os
import stat
import sys

import pytest

#: The execution account the CI image makes.
EXEC_USER = "curio-exec"

#: The system account of the account whose user id is 41 (``accounts.uid_of``).
ACCOUNT_41 = 2_000_041

#: The name of a run's folder (``media_dirs.kept_media_name``).
RUN = "k" + "0123456789abcdef" * 2


@pytest.fixture
def saved_before(tmp_path, monkeypatch):
    """A run's folder of 41's, its own alone as its run made it, which a
    saved output of 41's records, beside a shared data folder where each
    account runs as a system account of its own: the folder's path. Fails,
    never skips, where the start cannot run so: the unit job's image runs
    it."""
    import pwd

    from utk_curio.backend.app.common.user_storage import users_base

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("this start needs Linux and the system's first account, as in the CI image")
    try:
        pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "data").mkdir()
    users = tmp_path / "exec-scratch" / "users"
    users.mkdir(parents=True)
    for folder in (tmp_path / "exec-scratch", users):
        os.chmod(folder, 0o711)
    account = users / "41"
    run = account / "media" / "kept" / RUN
    run.mkdir(parents=True)
    (run / "frame.txt").write_text("a frame")
    modes = ((account, 0o710), (account / "media", 0o700), (account / "media" / "kept", 0o700), (run, 0o700),
             (run / "frame.txt", 0o600))
    for path, mode in modes:
        os.chmod(path, mode)
        os.chown(path, ACCOUNT_41, ACCOUNT_41)
    record = users_base() / "41" / "datasets" / "computed.flow.node@1" / "data" / "data.json.media.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"folders": [RUN]}))
    return run


def _owner_and_mode(path) -> tuple:
    status = os.lstat(path)
    return status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)


def test_the_start_opens_the_runs_folders_saved_outputs_record_once(saved_before):
    """Once the sandbox's start has handed the accounts' folders over: the
    run's folder and the folders on the way pass the account's group
    through, and its file is read by that group; a later start does
    nothing."""
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.sandbox.isolation import account_folders

    (saved_before.parents[4] / account_folders.MARK).write_text("{}\n")

    assert media_grants.open_saved_outputs(wait=0) is True

    media, kept = saved_before.parents[1], saved_before.parents[0]
    for path, mode in ((media, 0o710), (kept, 0o710), (saved_before, 0o710), (saved_before / "frame.txt", 0o640)):
        assert _owner_and_mode(path) == (ACCOUNT_41, ACCOUNT_41, mode), path
    assert (curio_root() / media_grants.MARK).is_file()
    assert media_grants.open_saved_outputs(wait=0) is None


def test_the_start_opens_nothing_until_the_sandboxs_start_hands_the_folders_over(saved_before):
    """It waits, as long as it is given, then leaves the folders as they
    are and writes no mark, for the next start."""
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.install import media_grants

    ticks = iter(range(100))
    waited = []

    assert media_grants.open_saved_outputs(
        wait=3, look_every=1, clock=lambda: next(ticks), sleep=waited.append,
    ) is False

    assert waited == [1, 1]
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o700)
    assert _owner_and_mode(saved_before / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o600)
    assert not (curio_root() / media_grants.MARK).exists()

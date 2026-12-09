"""The start's checks of what node code reads and writes, where each account
runs as a system account of its own (``isolation/accounts.py``).

There every run carries the execution account's group, and its uid is one of
the accounts' range: the checks ask, besides the execution account, whether a
uid of the range that owns nothing there, with that group, could read what
node code may not read, or write what it must only read, and whether a uid or
a group of the range owns anything they look at. The questions are pure
(``hardening.accounts_could``) and checked on any platform. The start's own
checks (``hardening.apply_and_report``) are checked on Linux as the CI image
starts the sandbox: by the system's first account, with ``curio-exec`` as the
execution account.
"""

import os
import sys

import pytest

#: The execution account the CI image makes.
EXEC_USER = "curio-exec"

#: The execution account's group in the pure checks.
EXECUTION_GID = 998

#: The uids of the accounts whose user ids are 41 and 42 (``accounts.uid_of``).
ACCOUNT_41 = 2_000_041
ACCOUNT_42 = 2_000_042


class FakeStat:
    """Just enough of ``os.stat_result`` for the pure checks."""

    def __init__(self, mode, uid=0, gid=0):
        self.st_mode = mode
        self.st_uid = uid
        self.st_gid = gid


@pytest.mark.parametrize("mode", [0o000, 0o600, 0o700])
@pytest.mark.parametrize("write", [False, True])
def test_a_path_a_uid_of_the_range_owns_is_named_whatever_its_mode(mode, write):
    from utk_curio.sandbox.isolation import hardening

    why = hardening.accounts_could(FakeStat(mode, uid=ACCOUNT_41), execution_gid=EXECUTION_GID, write=write)

    assert why is not None and str(ACCOUNT_41) in why


def test_a_path_the_execution_group_or_an_accounts_group_may_read_is_named():
    from utk_curio.sandbox.isolation import hardening

    def could(mode, gid, write=False):
        return hardening.accounts_could(FakeStat(mode, gid=gid), execution_gid=EXECUTION_GID, write=write)

    assert could(0o640, EXECUTION_GID) is not None
    assert could(0o640, ACCOUNT_42) is not None
    assert could(0o640, EXECUTION_GID, write=True) is None
    assert could(0o660, EXECUTION_GID, write=True) is not None
    assert could(0o660, ACCOUNT_42, write=True) is not None


def test_a_path_every_account_may_read_or_write_is_named():
    from utk_curio.sandbox.isolation import hardening

    assert hardening.accounts_could(FakeStat(0o604), execution_gid=EXECUTION_GID) is not None
    assert hardening.accounts_could(FakeStat(0o604), execution_gid=EXECUTION_GID, write=True) is None
    assert hardening.accounts_could(FakeStat(0o602), execution_gid=EXECUTION_GID, write=True) is not None


def test_a_path_closed_to_every_uid_and_group_of_the_range_is_not_named():
    from utk_curio.sandbox.isolation import hardening

    for status in (
        FakeStat(0o750, uid=0, gid=1000),
        FakeStat(0o700, uid=999, gid=EXECUTION_GID),
        FakeStat(0o711, uid=0, gid=0),
        FakeStat(0o755, uid=0, gid=EXECUTION_GID),
    ):
        assert hardening.accounts_could(status, execution_gid=EXECUTION_GID, write=True) is None, oct(status.st_mode)
    assert hardening.accounts_could(FakeStat(0o700, uid=999, gid=EXECUTION_GID), execution_gid=EXECUTION_GID) is None


def test_each_audit_asks_the_accounts_question_only_where_accounts_apply():
    """With no execution group given the audits answer as before; with one,
    a path a uid of the range owns is a finding of each."""
    from utk_curio.sandbox.isolation import hardening

    owned = FakeStat(0o700, uid=ACCOUNT_41, gid=ACCOUNT_41)

    assert hardening.describe_exposure("instance", owned, uid=999, gid=None, reason="the user database") is None
    named = hardening.describe_exposure(
        "instance", owned, uid=999, gid=None, reason="the user database", account_group=EXECUTION_GID,
    )
    assert named is not None and "instance" in named and "the user database" in named
    assert not hardening._could_write(owned, uid=999, gid=None)
    assert hardening.accounts_could(owned, execution_gid=EXECUTION_GID, write=True) is not None


# ---------------------------------------------------------------------------
# The start, on Linux as the CI image starts the sandbox
# ---------------------------------------------------------------------------


@pytest.fixture
def start_as_deployed(tmp_path, monkeypatch):
    """``(launch folder, shared data folder, execution account's entry)`` for
    a start as the CI image makes one: by the system's first account, with
    ``curio-exec`` named as the execution account, and a folder of the
    test's own as the system's temporary folder the start looks in. Fails,
    never skips, where it cannot start so: the unit job's image starts it."""
    import pwd

    from utk_curio.sandbox.isolation import hardening

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("these starts need Linux and the system's first account, as in the CI image")
    try:
        execution = pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    os.chmod(temporary, 0o1777)
    monkeypatch.setattr(hardening, "TEMPORARY_FOLDERS", (str(temporary),), raising=False)
    launch = tmp_path / "launch"
    shared = launch / ".curio" / "data"
    shared.mkdir(parents=True)
    for folder in (launch, launch / ".curio", shared):
        os.chmod(folder, 0o755)
    return launch, shared, execution


def _start(start_as_deployed, **kwargs):
    from utk_curio.sandbox.isolation import hardening

    launch, shared, execution = start_as_deployed
    return hardening.apply_and_report(
        str(launch), str(shared), uid=execution.pw_uid, gid=None, hosted=True, **kwargs,
    )


def test_a_hosted_start_refuses_a_sensitive_folder_an_accounts_system_account_owns(start_as_deployed):
    launch, _shared, _execution = start_as_deployed
    instance = launch / "instance"
    instance.mkdir()
    os.chown(instance, ACCOUNT_41, ACCOUNT_41)

    findings, fatal = _start(start_as_deployed)

    assert [finding for finding in findings if "instance" in finding and str(ACCOUNT_41) in finding], findings
    assert fatal


def test_a_hosted_start_refuses_a_package_of_nodes_an_accounts_system_account_owns(start_as_deployed):
    launch, _shared, _execution = start_as_deployed
    module = launch / ".curio" / "nodejs" / "node_modules" / "left-pad" / "index.js"
    module.parent.mkdir(parents=True)
    module.write_text("module.exports = 1\n")
    os.chown(module, ACCOUNT_42, ACCOUNT_42)

    findings, fatal = _start(start_as_deployed)

    assert [finding for finding in findings if "left-pad" in finding and str(ACCOUNT_42) in finding], findings
    assert fatal


def test_a_hosted_start_refuses_model_weights_an_accounts_system_account_owns(start_as_deployed, tmp_path):
    weights = tmp_path / "model-weights"
    checkpoint = weights / "model.x@1" / "models" / "checkpoint"
    checkpoint.mkdir(parents=True)
    weights_file = checkpoint / "model.safetensors"
    weights_file.write_bytes(b"weights")
    os.chown(weights_file, ACCOUNT_41, ACCOUNT_41)

    findings, fatal = _start(start_as_deployed, model_weights_dir=str(weights))

    assert [finding for finding in findings if "model.safetensors" in finding and str(ACCOUNT_41) in finding], findings
    assert fatal


def test_a_hosted_start_refuses_an_accounts_libraries_folder_its_system_account_owns(start_as_deployed):
    from utk_curio.sandbox.isolation import supervisor

    launch, _shared, _execution = start_as_deployed
    libraries = launch / ".curio" / supervisor.OVERLAY_SUBDIR / "users" / "41"
    libraries.mkdir(parents=True)
    os.chmod(libraries, 0o755)
    os.chown(libraries, ACCOUNT_41, ACCOUNT_41)

    findings, fatal = _start(start_as_deployed)

    assert [finding for finding in findings if str(libraries) in finding and str(ACCOUNT_41) in finding], findings
    assert fatal

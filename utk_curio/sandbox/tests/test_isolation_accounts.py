"""Each account's node code runs as a system account of its own.

The numbers (``isolation/accounts.py``) are checked here on any platform.
The runs themselves are checked on Linux as the CI image runs them, started
as the system's first account with ``curio-exec`` there, where each run
switches to the account it serves.
"""

import pytest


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

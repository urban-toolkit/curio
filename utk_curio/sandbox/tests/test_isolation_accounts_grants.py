"""The files an account's runs derived, read by the runs of the others who
work on its dataflow.

Where each account runs as a system account of its own
(``isolation/accounts.py``), a file a run derives in its run's folder is its
account's alone. Once the install of a saved output that records that folder
has succeeded (``media_records.write_record``,
``take_back.Written.open_once_done``), the runs of an editor the account invited
read the file by its name and list none of its folders, and a run of an
account it did not invite still cannot read it. The file of a result that no
save recorded is read so by the run of another member of the dataflow, the
owner or an editor, once it is opened to that run
(``media_grants.open_to_a_run``). Checked on Linux as the CI image starts the
sandbox (``test_isolation_accounts.two_accounts``).
"""

import json
import os

import pytest

from utk_curio.sandbox.tests import test_isolation_accounts as account_runs

#: The name of a run's folder (``media_dirs.kept_media_name``).
RUN = "k" + "0123456789abcdef" * 2

#: The zygote of ``test_isolation_accounts``, which runs the keys 41 and 42.
two_accounts = account_runs.two_accounts


def _derived_by(accounts, key) -> str:
    """The path of a file a run of *key* derived in its run's folder, made as
    a run makes it."""
    folder = os.path.join(accounts.folder(key), "media", "kept", RUN, "frames")
    account_runs._said(account_runs._run(accounts, key, (
        "    import os\n"
        f"    os.makedirs({folder!r}, exist_ok=True)\n"
        f"    with open({os.path.join(folder, 'frame.txt')!r}, 'w') as f:\n"
        f"        f.write({account_runs.CANARY!r})\n"
        "    return 1\n"
    )))
    return os.path.join(folder, "frame.txt")


def _saved_by_the_owner(accounts, monkeypatch) -> set:
    """Save an output of 41's whose rows name a file of the run's folder
    :data:`RUN`, recorded as an install records it, the read of its rows
    made for 41 and answered by the sandbox's own route in this process
    (``sandbox_reads.answered_here``), and opened as it opens them once it
    has succeeded (``take_back.taken_back_if_it_fails``); the folders the
    record names."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.datasets.install.take_back import taken_back_if_it_fails
    from utk_curio.backend.tests._support import sandbox_reads

    monkeypatch.setenv("CURIO_STATE_DIR", str(accounts.base / "state"))
    sandbox_reads.answered_here(monkeypatch)
    data = users_base() / "41" / "datasets" / "computed.flow.node@1" / "data" / "data.json"
    data.parent.mkdir(parents=True)
    url = f"/api/datasets/ds-1/media/0123456789abcdef@1000?variant=original&kept={RUN}"
    data.write_text(json.dumps([{"frame": url}]))
    with taken_back_if_it_fails(data.parents[1]) as written:
        folders = media_records.write_record(data, account="41")
        written.open_once_done(data, folders)
    return folders


def test_an_editors_run_reads_the_files_the_owners_saved_output_names(two_accounts, monkeypatch):
    """By the name the output's rows give, and no listing of the owner's
    folders."""
    derived = _derived_by(two_accounts, "41")
    assert _saved_by_the_owner(two_accounts, monkeypatch) == {RUN}

    answers = account_runs._answers(account_runs._run(two_accounts, "42", account_runs._tries(
        read=f"print('text=' + open({derived!r}).read())",
        listed=f"os.listdir({os.path.dirname(derived)!r})",
    ), library_keys=["41"]))

    assert answers == {"text": account_runs.CANARY, "read": "done", "listed": "refused"}


def test_a_run_the_owner_did_not_invite_cannot_read_the_owners_saved_output_files(two_accounts, monkeypatch):
    derived = _derived_by(two_accounts, "41")
    assert _saved_by_the_owner(two_accounts, monkeypatch) == {RUN}

    answers = account_runs._answers(account_runs._run(two_accounts, "42", account_runs._tries(
        read=f"open({derived!r}).read()",
    )))

    assert answers == {"read": "refused"}


@pytest.mark.parametrize("maker, reader", [("42", "41"), ("41", "42")], ids=["an-editors-result", "the-owners-result"])
def test_a_members_run_reads_the_files_of_a_result_another_members_run_made(two_accounts, maker, reader):
    """guard, the owner's rule: whoever runs the next node reads the result,
    here one that no save recorded. Its file is read by the name its rows
    give once it is opened to the run, and no folder of its maker's is
    listed."""
    from utk_curio.backend.app.datasets.install import media_grants

    derived = _derived_by(two_accounts, maker)
    tries = account_runs._tries(
        read=f"print('text=' + open({derived!r}).read())",
        listed=f"os.listdir({os.path.dirname(derived)!r})",
    )
    not_yet = account_runs._answers(account_runs._run(two_accounts, reader, tries, library_keys=[maker]))
    assert not_yet == {"read": "refused", "listed": "refused"}

    held_by = media_grants.open_to_a_run(["41", "42"], [RUN])

    assert held_by == [maker]
    answers = account_runs._answers(account_runs._run(two_accounts, reader, tries, library_keys=held_by))
    assert answers == {"text": account_runs.CANARY, "read": "done", "listed": "refused"}

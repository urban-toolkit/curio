"""The runs' folders saved outputs record, opened to the editors each account
invited once its folder is its own (``media_grants.open_saved_outputs``), as
the backend starts and at each round of the kept outputs' sweep, where each
account runs as a system account of its own: checked as the CI image runs the
backend, by the system's first account, with ``curio-exec`` as the execution
account, in the test's own folder.
"""

import contextlib
import errno
import json
import logging
import os
import stat
import sys

import pytest

#: The execution account the CI image makes.
EXEC_USER = "curio-exec"

#: The system accounts of the accounts whose user ids are 41 and 42
#: (``accounts.uid_of``).
ACCOUNT_41 = 2_000_041
ACCOUNT_42 = 2_000_042

#: The names of two runs' folders (``media_dirs.kept_media_name``).
RUN = "k" + "0123456789abcdef" * 2
OTHER_RUN = "k" + "fedcba9876543210" * 2

#: Each entry of an account's folder these tests make, by its names below
#: it, with its mode, as a run of the account made it.
MODES = (
    ((), 0o710),
    (("media",), 0o700),
    (("media", "kept"), 0o700),
    (("media", "kept", "{run}"), 0o700),
    (("media", "kept", "{run}", "frame.txt"), 0o600),
)


def _deployed(tmp_path, monkeypatch) -> tuple:
    """Where each account runs as a system account of its own, in the
    test's own folder, each read the backend asks the sandbox for answered
    by the sandbox's own route in this process
    (``sandbox_reads.answered_here``): ``(uid, gid)`` of the execution
    account. Fails, never skips, where the start cannot run so: the unit
    job's image runs it."""
    import pwd

    from utk_curio.backend.tests._support import sandbox_reads

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("this start needs Linux and the system's first account, as in the CI image")
    try:
        execution = pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")
    sandbox_reads.answered_here(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "data").mkdir(exist_ok=True)
    users = tmp_path / "exec-scratch" / "users"
    users.mkdir(parents=True, exist_ok=True)
    for folder in (tmp_path / "exec-scratch", users):
        os.chmod(folder, 0o711)
    return execution.pw_uid, execution.pw_gid


def _own(account, run, owner) -> None:
    """Give each entry of the account's folder *account* :data:`MODES`'
    mode, for the run's folder *run*, and the owner and group *owner*,
    ``(uid, gid)``."""
    for names, mode in MODES:
        path = account.joinpath(*(name.format(run=run) for name in names))
        os.chmod(path, mode)
        os.chown(path, *owner)


def _saved(tmp_path, key, run, owner):
    """A run's folder *run* of the account *key*, its own alone as its run
    made it, which a saved output of the account records, with everything
    in the account's folder *owner*'s, ``(uid, gid)``: the account's system
    account once the sandbox's start handed it over, the execution
    account's before. The folder's path."""
    from utk_curio.backend.app.common.user_storage import users_base

    account = tmp_path / "exec-scratch" / "users" / key
    folder = account / "media" / "kept" / run
    folder.mkdir(parents=True)
    (folder / "frame.txt").write_text("a frame")
    _own(account, run, owner)
    record = users_base() / key / "datasets" / "computed.flow.node@1" / "data" / "data.json.media.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"folders": [run]}))
    return folder


@pytest.fixture
def saved_before(tmp_path, monkeypatch):
    """A run's folder of 41's, its own alone as its run made it, which a
    saved output of 41's records, beside a shared data folder where each
    account runs as a system account of its own, 41's folder handed over:
    the folder's path."""
    _deployed(tmp_path, monkeypatch)
    return _saved(tmp_path, "41", RUN, (ACCOUNT_41, ACCOUNT_41))


def _owner_and_mode(path) -> tuple:
    status = os.lstat(path)
    return status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)


def _accounts_in_the_mark() -> list:
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.install import media_grants

    return json.loads((curio_root() / media_grants.MARK).read_text())["accounts"]


def _later_run(saved_before):
    """A later run's folder of 41's, :data:`OTHER_RUN`, beside the one
    *saved_before*, its own alone as its run made it: its path."""
    later = saved_before.parent / OTHER_RUN
    later.mkdir()
    (later / "frame.txt").write_text("a frame")
    for path, mode in ((later, 0o700), (later / "frame.txt", 0o600)):
        os.chmod(path, mode)
        os.chown(path, ACCOUNT_41, ACCOUNT_41)
    return later


def _full_disk(*_args, **_kwargs):
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def _rows_naming(run) -> bytes:
    """A JSON table whose one row names a file of the run's folder *run*."""
    url = f"/api/datasets/ds-1/media/0123456789abcdef@1000?variant=original&kept={run}"
    return json.dumps([{"frame": url}]).encode()


def _install(output, rows, folder):
    """Install *rows* as 41's output of the node ``later`` of the dataflow
    ``flow``, as a play saves it: a table, or the one part of a bundle,
    whose source is written in *folder*. The data file whose record names
    the folders its rows name: the table's, or the bundle's ``bundle.json``,
    whose record names those of all its parts."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import bundle, installer

    dest = users_base() / "41" / "datasets" / "computed.flow.later@1"
    if output == "table":
        installer.install_computed_file_for_node("41", rows, "data.json", "json", node_id="later", dataflow_id="flow")
        return dest / "data" / "data.json"
    source = folder / "rows.json"
    source.write_bytes(rows)
    parent = "1765400000000_0123abcd"
    bundle.install_computed_bundle_for_node(
        "41", [bundle.BundlePart(0, f"{parent}_0", "dict", "json", "rows", source)],
        node_id="later", parent_artifact_id=parent, dataflow_id="flow",
    )
    return dest / "data" / "bundle.json"


def test_the_start_opens_the_runs_folders_saved_outputs_record_once(saved_before):
    """Once the account's folder is its own: the run's folder and the
    folders on the way pass the account's group through, and its file is
    read by that group; the mark names the account, and a later look leaves
    its folders as they are."""
    from utk_curio.backend.app.datasets.install import media_grants

    assert media_grants.open_saved_outputs(wait=0) is True

    media, kept = saved_before.parents[1], saved_before.parents[0]
    for path, mode in ((media, 0o710), (kept, 0o710), (saved_before, 0o710), (saved_before / "frame.txt", 0o640)):
        assert _owner_and_mode(path) == (ACCOUNT_41, ACCOUNT_41, mode), path
    assert _accounts_in_the_mark() == ["41"]
    os.chmod(saved_before, 0o700)
    assert media_grants.open_saved_outputs(wait=0) is True
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o700)


def test_the_start_opens_nothing_until_the_sandboxs_start_hands_the_folders_over(tmp_path, monkeypatch, caplog):
    """While the account's folder is still the execution account's, the
    start waits, as long as it is given, then leaves its folders as they
    are, writes no mark, and names the account in the log."""
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.install import media_grants

    execution = _deployed(tmp_path, monkeypatch)
    run = _saved(tmp_path, "41", RUN, execution)
    ticks = iter(range(100))
    waited = []

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(
            wait=3, look_every=1, clock=lambda: next(ticks), sleep=waited.append,
        ) is False

    assert waited == [1, 1]
    assert _owner_and_mode(run) == (*execution, 0o700)
    assert _owner_and_mode(run / "frame.txt") == (*execution, 0o600)
    assert not (curio_root() / media_grants.MARK).exists()
    assert "account(s) 41 record" in caplog.text and media_grants.NOT_HANDED_OVER in caplog.text, caplog.text


def test_a_left_account_does_not_keep_anothers_saved_outputs_closed(saved_before, tmp_path, caplog):
    """An account whose folder the sandbox's start left the execution
    account's waits, named in the log, while the account whose folder is its
    own has its runs' folders opened at once, and the mark names it alone."""
    import pwd

    from utk_curio.backend.app.datasets.install import media_grants

    entry = pwd.getpwnam(EXEC_USER)
    execution = (entry.pw_uid, entry.pw_gid)
    left = _saved(tmp_path, "42", OTHER_RUN, execution)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is False

    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(saved_before / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o640)
    assert _owner_and_mode(left) == (*execution, 0o700)
    assert _owner_and_mode(left / "frame.txt") == (*execution, 0o600)
    assert _accounts_in_the_mark() == ["41"]
    assert "account(s) 42 record" in caplog.text, caplog.text


def test_a_look_goes_on_past_a_listing_of_the_accounts_stores_that_breaks_off(saved_before, tmp_path, monkeypatch,
                                                                                caplog):
    """Two accounts' folders are their own, each with a run's folder a saved
    output of its records. While the listing of the folder of the accounts'
    stores breaks off past the first account, an input and output error, the
    look opens the runs' folders of the account it listed, leaves the
    other's as they are, and names in the log the one thing it could not
    read; it answers that it did not read all it went through, so a later
    look reads again."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.tests._support import folder_links

    unlisted = _saved(tmp_path, "42", OTHER_RUN, (ACCOUNT_42, ACCOUNT_42))
    met = folder_links.cannot_list(monkeypatch, "users", errno.EIO, within=users_base().parent, after=1)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is False

    assert met, "the look met no listing that broke off"
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(unlisted) == (ACCOUNT_42, ACCOUNT_42, 0o700)
    assert _accounts_in_the_mark() == ["41"]
    assert "could not read 1 folder(s) or file(s)" in caplog.text, caplog.text


def test_an_account_whose_records_cannot_be_read_waits_and_the_look_goes_on(saved_before, tmp_path, monkeypatch,
                                                                             caplog):
    """Two accounts' folders are their own, each with a run's folder a saved
    output of its records. While the first account's record cannot be read,
    refused whether it is read by descriptor or by its path, that account
    waits, its run's folder as it was, named in the log with why, and the
    look goes on to the second, whose run's folder it opens: the mark names
    the second alone, so a later look opens the first."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.tests._support import folder_links

    later = _saved(tmp_path, "42", OTHER_RUN, (ACCOUNT_42, ACCOUNT_42))
    record = users_base() / "41" / "datasets" / "computed.flow.node@1" / "data" / "data.json.media.json"
    met = folder_links.refused_at(monkeypatch, record)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is False

    assert met, "the look met no record it could not read"
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o700)
    assert _owner_and_mode(later) == (ACCOUNT_42, ACCOUNT_42, 0o710)
    assert _accounts_in_the_mark() == ["42"]
    assert "account(s) 41 record" in caplog.text and media_grants.RECORDS_NOT_READ in caplog.text, caplog.text


def test_an_account_whose_folders_owner_cannot_be_read_waits_in_words_that_say_so(saved_before, tmp_path,
                                                                                    monkeypatch, caplog):
    """Two accounts' folders are their own, each with a run's folder a saved
    output of its records. While the status of the first account's folder
    cannot be looked up, refused, the look does not tell that account as one
    the sandbox's start has not handed over yet: it waits, its run's folder
    as it was, named in the log in words that say its folder's owner could
    not be read now, and the look goes on to the second, whose run's folder
    it opens; the mark names the second alone."""
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.tests._support import folder_links

    later = _saved(tmp_path, "42", OTHER_RUN, (ACCOUNT_42, ACCOUNT_42))
    met = folder_links.cannot_look_up(monkeypatch, "41", errno.EACCES, within=tmp_path / "exec-scratch" / "users")

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is False

    assert met, "the look met no account's folder whose status it could not read"
    assert media_grants.NOT_HANDED_OVER not in caplog.text, caplog.text
    assert "account(s) 41 record" in caplog.text and media_grants.FOLDER_NOT_READ in caplog.text, caplog.text
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o700)
    assert _owner_and_mode(later) == (ACCOUNT_42, ACCOUNT_42, 0o710)
    assert _accounts_in_the_mark() == ["42"]


def test_a_look_goes_on_past_a_runs_folder_it_cannot_open(saved_before, tmp_path, monkeypatch, caplog):
    """An account's folder is its own, with two runs' folders its saved
    outputs record. While the first cannot be opened, out of open files, the
    look leaves it as it was, opens the second and its file, and counts the
    one it could not open: the account waits for a later look, named in the
    log with why, and no mark names it."""
    from utk_curio.backend.app.common.user_storage import curio_root, users_base
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.tests._support import folder_links

    account = tmp_path / "exec-scratch" / "users" / "41"
    second = account / "media" / "kept" / OTHER_RUN
    second.mkdir()
    (second / "frame.txt").write_text("a frame")
    _own(account, OTHER_RUN, (ACCOUNT_41, ACCOUNT_41))
    record = users_base() / "41" / "datasets" / "computed.flow.node@1" / "data" / "data.json.media.json"
    record.write_text(json.dumps({"folders": [RUN, OTHER_RUN]}))
    met = folder_links.cannot_open(monkeypatch, RUN, errno.EMFILE, within=saved_before.parent)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is False

    assert met, "the look met no run's folder it could not open"
    assert _owner_and_mode(second) == (ACCOUNT_41, ACCOUNT_41, 0o710), (
        "the look stopped at the folder it could not open"
    )
    assert _owner_and_mode(second / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o640)
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o700)
    assert _owner_and_mode(saved_before / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o600)
    assert not (curio_root() / media_grants.MARK).exists()
    assert "account(s) 41 record" in caplog.text and media_grants.RUNS_NOT_OPENED in caplog.text, caplog.text
    assert "could not read 1 folder(s) or file(s)" in caplog.text, caplog.text


def test_a_look_that_cannot_open_a_whole_runs_folder_leaves_its_account_waiting(saved_before, monkeypatch, caplog):
    """An account's folder is its own, with a run's folder its saved outputs
    record that holds more entries than a look opens: the look opens as many
    as it may and counts the rest, so the account waits for a later look,
    named in the log with why, and no mark names it."""
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    for index in range(3):
        more = saved_before / f"frame-{index}.txt"
        more.write_text("a frame")
        os.chmod(more, 0o600)
        os.chown(more, ACCOUNT_41, ACCOUNT_41)
    monkeypatch.setattr(media_dirs, "RUN_FOLDER_ENTRIES", 2)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is False

    assert sorted(_owner_and_mode(path)[2] for path in saved_before.iterdir()) == [0o600, 0o600, 0o640, 0o640]
    assert not (curio_root() / media_grants.MARK).exists(), (
        "a look marked an account whose run's folder it did not open whole"
    )
    assert "account(s) 41 record" in caplog.text and media_grants.RUNS_NOT_OPENED in caplog.text, caplog.text


def test_a_runs_folder_larger_than_one_look_opens_is_opened_over_two_looks(saved_before, monkeypatch):
    """An account's folder is its own, with a run's folder its saved outputs
    record that holds twice as many files as a look opens. The first look
    opens as many as it may, and the account waits; the next look passes
    over what the first opened, opens the rest, and the mark names the
    account."""
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    for index in range(3):
        more = saved_before / f"frame-{index}.txt"
        more.write_text("a frame")
        os.chmod(more, 0o600)
        os.chown(more, ACCOUNT_41, ACCOUNT_41)
    monkeypatch.setattr(media_dirs, "RUN_FOLDER_ENTRIES", 2)

    assert media_grants.open_saved_outputs(wait=0) is False
    assert sorted(_owner_and_mode(path)[2] for path in saved_before.iterdir()) == [0o600, 0o600, 0o640, 0o640]
    assert not (curio_root() / media_grants.MARK).exists()

    assert media_grants.open_saved_outputs(wait=0) is True, "the next look did not open the rest of the run's folder"
    assert sorted(_owner_and_mode(path) for path in saved_before.iterdir()) == [(ACCOUNT_41, ACCOUNT_41, 0o640)] * 4
    assert _accounts_in_the_mark() == ["41"]


def test_a_link_in_an_accounts_store_holds_no_account_and_the_look_opens_the_rest(saved_before, tmp_path,
                                                                                 monkeypatch, caplog):
    """An account's folder is its own, with a run's folder of two files its
    saved outputs record, and a link where another dataset's folder of its
    store belongs. A look opens one entry, so the start's look walks the
    account twice: it follows nothing through the link, opens the run's
    folder the record names, one file at each walk, and the mark names the
    account; the log names the link once, with how many."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    more = saved_before / "frame-0.txt"
    more.write_text("a frame")
    os.chmod(more, 0o600)
    os.chown(more, ACCOUNT_41, ACCOUNT_41)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "data").mkdir(parents=True)
    (elsewhere / "data" / "data.json.media.json").write_text(json.dumps({"folders": [OTHER_RUN]}))
    link = users_base() / "41" / "datasets" / "computed.flow.other@1"
    link.symlink_to(elsewhere, target_is_directory=True)
    monkeypatch.setattr(media_dirs, "RUN_FOLDER_ENTRIES", 1)
    now = [0]

    def sleep(seconds):
        now[0] += seconds

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=5, look_every=1, clock=lambda: now[0], sleep=sleep) is True

    assert now[0] == 1, "the look did not open the run's folder over two walks"
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert sorted(_owner_and_mode(path) for path in saved_before.iterdir()) == [(ACCOUNT_41, ACCOUNT_41, 0o640)] * 2
    assert _accounts_in_the_mark() == ["41"]
    assert caplog.text.count(str(link)) == 1, caplog.text
    assert "The store of the account 41 holds 1 link(s)" in caplog.text, caplog.text


#: More links than one line of the log names (``media_records.NAMED_LINKS``).
LINKS = 25


def test_a_look_names_each_link_in_an_accounts_store_however_many(saved_before, tmp_path, caplog):
    """An account's folder is its own, with a run's folder its saved outputs
    record, and more links than one line of the log names where other
    datasets' folders of its store belong. The start's look opens the run's
    folder and names each link once, over as many lines as it takes."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_grants, media_records

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    links = [users_base() / "41" / "datasets" / f"computed.flow.other{index:02d}@1" for index in range(LINKS)]
    for link in links:
        link.symlink_to(elsewhere, target_is_directory=True)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is True

    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _accounts_in_the_mark() == ["41"]
    assert [caplog.text.count(str(link)) for link in links] == [1] * LINKS, caplog.text
    assert LINKS > media_records.NAMED_LINKS


def test_an_accounts_folder_that_is_a_link_is_named_once_and_nothing_is_opened_through_it(saved_before, tmp_path,
                                                                                         caplog):
    """Two accounts' saved outputs each record a run's folder. The first's
    folder is its own; where the second's folder belongs is a link to a
    folder elsewhere that holds its run's folder, the account's alone as its
    run made it. The start's look takes the link for no folder handed over:
    it opens the first account's run's folder, opens nothing through the
    link, holds no look for it, so it ends at once, and the mark names the
    first account alone; the log names the link once, in words, though a
    second look meets it again."""
    from utk_curio.backend.app.datasets.install import media_grants

    _saved(tmp_path, "42", OTHER_RUN, (ACCOUNT_42, ACCOUNT_42))
    link = tmp_path / "exec-scratch" / "users" / "42"
    moved = tmp_path / "elsewhere-42"
    os.rename(link, moved)
    link.symlink_to(moved, target_is_directory=True)
    run = moved / "media" / "kept" / OTHER_RUN
    now = [0]

    def sleep(seconds):
        now[0] += seconds

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=5, look_every=1, clock=lambda: now[0], sleep=sleep) is True
        assert media_grants.open_saved_outputs(wait=0) is True

    assert now[0] == 0, "a look waited for an account whose folder is a link"
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(run) == (ACCOUNT_42, ACCOUNT_42, 0o700), "a look opened a run's folder through a link"
    assert _owner_and_mode(run / "frame.txt") == (ACCOUNT_42, ACCOUNT_42, 0o600)
    assert _accounts_in_the_mark() == ["41"]
    assert caplog.text.count(str(link)) == 1, caplog.text
    assert media_grants.NOT_A_FOLDER in caplog.text, caplog.text


def test_a_link_where_an_accounts_folder_of_datasets_belongs_is_named_where_it_is(saved_before, tmp_path, caplog):
    """An account's folder is its own, with a run's folder its saved outputs
    record, but its store's folder of datasets is moved elsewhere and a
    link to it is where it belongs. The start's look follows nothing through
    the link, so it opens nothing, and the log names the link once, where it
    is, the store's folder of datasets, not the store's folder that holds
    it."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_grants

    link = users_base() / "41" / "datasets"
    moved = tmp_path / "elsewhere-datasets"
    os.rename(link, moved)
    link.symlink_to(moved, target_is_directory=True)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        assert media_grants.open_saved_outputs(wait=0) is True

    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o700), "a look opened a folder through a link"
    assert caplog.text.count(str(link)) == 1, caplog.text
    assert "The store of the account 41 holds 1 link(s)" in caplog.text, caplog.text


def test_an_account_that_still_waits_is_walked_again_less_and_less_often(saved_before, monkeypatch):
    """An account's folder is its own, with a run's folder its saved outputs
    record that cannot be opened now, out of open files. The start's look
    looks every second for 30 seconds: it walks the account's records and
    runs' folders again a second after its first walk, then twice as long
    after each walk as after the one before, and leaves the run's folder as
    it was."""
    from utk_curio.backend.app.datasets.install import media_grants, media_records
    from utk_curio.backend.tests._support import folder_links

    reading, walks, now = media_records.account_folders, [], [0]

    def account_folders(key, **options):
        walks.append(now[0])
        return reading(key, **options)

    def sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(media_records, "account_folders", account_folders)
    met = folder_links.cannot_open(monkeypatch, RUN, errno.EMFILE, within=saved_before.parent)

    assert media_grants.open_saved_outputs(wait=30, look_every=1, clock=lambda: now[0], sleep=sleep) is False

    assert met, "the look met no run's folder it could not open"
    assert walks == [0, 1, 3, 7, 15], walks
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o700)


def test_a_runs_folder_a_save_could_not_open_is_opened_by_the_next_look(saved_before, tmp_path, monkeypatch,
                                                                          caplog):
    """A look opened an account's runs' folders, and the mark names it. A
    save of the account records a later run's folder that it cannot open,
    out of open files, and says so in the log: the next look opens it all
    the same, and the look after that leaves it as it is."""
    from utk_curio.backend.app.datasets.install import media_grants, media_records
    from utk_curio.backend.tests._support import folder_links

    assert media_grants.open_saved_outputs(wait=0) is True
    later = _later_run(saved_before)

    with monkeypatch.context() as refusing, caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        met = folder_links.cannot_open(refusing, OTHER_RUN, errno.EMFILE, within=saved_before.parent)
        data = _install("table", _rows_naming(OTHER_RUN), tmp_path)

    assert media_records.record_path(data).read_text() == json.dumps({"folders": [OTHER_RUN]})
    assert met, "the save met no run's folder it could not open"
    assert _owner_and_mode(later) == (ACCOUNT_41, ACCOUNT_41, 0o700)
    assert "were not all opened" in caplog.text, caplog.text
    assert _accounts_in_the_mark() == ["41"]
    assert media_grants.open_saved_outputs(wait=0) is True
    assert _owner_and_mode(later) == (ACCOUNT_41, ACCOUNT_41, 0o710), "no look opened the run's folder a save could not"
    assert _owner_and_mode(later / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o640)
    assert _accounts_in_the_mark() == ["41"]
    os.chmod(later, 0o700)
    assert media_grants.open_saved_outputs(wait=0) is True
    assert _owner_and_mode(later) == (ACCOUNT_41, ACCOUNT_41, 0o700)


@pytest.mark.parametrize("ends", ["fails", "succeeds"])
@pytest.mark.parametrize("output", ["table", "bundle"])
def test_an_install_opens_its_outputs_runs_folders_only_once_it_has_succeeded(saved_before, tmp_path,
                                                                              monkeypatch, output, ends):
    """An account's folder is its own. An install of an output of the
    account, a table or a bundle of one part, whose rows name a later run's
    folder of the account, fails as its manifest is written, a full disk:
    that folder and its file stay as its run made them, the account's
    alone, and the next look, which opens the runs' folders the account's
    saved outputs record, leaves them so. The same install that succeeds
    opens them to the editors the account invited."""
    from utk_curio.backend.app.datasets.install import bundle, installer, media_grants, media_records

    later = _later_run(saved_before)
    if ends == "fails":
        monkeypatch.setattr(installer if output == "table" else bundle, "replace_manifest", _full_disk)
        with pytest.raises(OSError):
            _install(output, _rows_naming(OTHER_RUN), tmp_path)
        assert media_grants.open_saved_outputs(wait=0) is True
        assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    else:
        data = _install(output, _rows_naming(OTHER_RUN), tmp_path)
        assert media_records.record_path(data).read_text() == json.dumps({"folders": [OTHER_RUN]})

    opened = ends == "succeeds"
    assert _owner_and_mode(later) == (ACCOUNT_41, ACCOUNT_41, 0o710 if opened else 0o700), (
        "an install opened its run's folder before it had succeeded" if not opened else "no install opened it"
    )
    assert _owner_and_mode(later / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o640 if opened else 0o600)


@pytest.mark.parametrize("output", ["table", "bundle"])
def test_a_look_while_an_install_is_under_way_opens_nothing_of_it(saved_before, tmp_path, monkeypatch, output):
    """An account's folder is its own, and no look has opened its runs'
    folders yet. An install of an output of the account, a table or a
    bundle of one part, whose rows name a later run's folder of the account,
    has written its data file and its record when a look runs, which opens the
    runs' folders the account's saved outputs record, as its manifest is
    about to be written; then the manifest fails, a full disk. The look
    opened the run's folder a saved output of the account records, and
    nothing the install names: the later run's folder and its file stay as
    its run made them, the account's alone."""
    from utk_curio.backend.app.datasets.install import bundle, installer, media_grants

    later = _later_run(saved_before)
    looked = []

    def look_then_full_disk(*_args, **_kwargs):
        looked.append(media_grants.open_saved_outputs(wait=0))
        _full_disk()

    monkeypatch.setattr(installer if output == "table" else bundle, "replace_manifest", look_then_full_disk)
    with pytest.raises(OSError):
        _install(output, _rows_naming(OTHER_RUN), tmp_path)

    assert looked == [True], "no look ran while the install was under way"
    assert _owner_and_mode(saved_before) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(later) == (ACCOUNT_41, ACCOUNT_41, 0o700), "a look opened what an install under way names"
    assert _owner_and_mode(later / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o600)


def _a_look_then_a_failed_move_at(monkeypatch, at) -> tuple:
    """Once a bundle's install has named it in its manifest
    (``bundle.replace_manifest``), count each of its moves into place: a
    file written under a name of its own, which starts with a dot, moved
    over a file of the output's name, or a file of the output's name
    removed. Before the *at*-th, a look runs, as the first since the start
    (``media_grants.open_saved_outputs``), and then that move fails, an
    input or output error. The moves counted, by the names they go to, and
    what the look answered."""
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.install import bundle, media_grants

    replacing, removing, writing = os.replace, os.unlink, bundle.replace_manifest
    named, tried, looked = [], [], []

    def counted(name):
        tried.append(name)
        if len(tried) == at:
            (curio_root() / media_grants.MARK).unlink(missing_ok=True)
            looked.append(media_grants.open_saved_outputs(wait=0))
            raise OSError(errno.EIO, os.strerror(errno.EIO))

    def replace(source, target, *args, **kwargs):
        moved = os.path.basename(source)
        if named and len(tried) < at and moved.startswith(".") and not moved.endswith(".part"):
            counted(os.path.basename(target))
        return replacing(source, target, *args, **kwargs)

    def unlink(path, *args, **kwargs):
        if named and len(tried) < at and not args and not kwargs and not os.path.basename(path).startswith("."):
            counted(os.path.basename(path))
        return removing(path, *args, **kwargs)

    def replace_manifest(*args, **kwargs):
        writing(*args, **kwargs)
        named.append(True)

    monkeypatch.setattr(bundle, "replace_manifest", replace_manifest)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "unlink", unlink)
    return tried, looked


def test_a_look_between_a_bundles_moves_into_place_opens_nothing_of_one_that_fails(saved_before, tmp_path,
                                                                                     monkeypatch):
    """An account's folder is its own. Its bundle of two parts, whose rows
    name no run's folder, is in place, its bundle.json not as the install
    writes it (as an older Curio wrote it), and the same artifact's bundle
    goes in again, each of its parts' rows naming a later run's folder of
    the account: once its manifest names it, its parts, its bundle.json and
    its record move into place one at a time. At each move in turn, a look
    runs, as the first since the start, between the move before and that
    one, which fails: no look opens the later run's folder, which stays as
    its run made it, the account's alone. Once no move fails, the install
    opens it."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import bundle

    later = _later_run(saved_before)
    parent = "1765400000000_0123abcd"

    def parts(tag, rows):
        made = []
        for index in range(2):
            source = tmp_path / f"{tag}-{index}.json"
            source.write_bytes(rows)
            made.append(bundle.BundlePart(index, f"{parent}_{index}", "dict", "json", "rows", source))
        return made

    def install(made):
        bundle.install_computed_bundle_for_node(
            "41", made, node_id="later", parent_artifact_id=parent, dataflow_id="flow",
        )

    install(parts("before", json.dumps([{"n": 1}]).encode()))
    held = users_base() / "41" / "datasets" / "computed.flow.later@1" / "data" / "bundle.json"
    held.write_text(json.dumps(json.loads(held.read_text(encoding="utf-8"))), encoding="utf-8")
    naming = parts("naming", _rows_naming(OTHER_RUN))

    for at in range(1, 20):
        with monkeypatch.context() as failing:
            tried, looked = _a_look_then_a_failed_move_at(failing, at)
            try:
                install(naming)
            except OSError:
                pass
            else:
                break
        assert (len(tried), looked) == (at, [True]), (tried, looked)
        assert _owner_and_mode(later) == (ACCOUNT_41, ACCOUNT_41, 0o700), (
            f"a look before the move of {tried[-1]}, which failed, opened what the install names"
        )
        assert _owner_and_mode(later / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o600)
    else:
        pytest.fail("the install failed at each of 19 moves into place")

    assert len(tried) == at - 1 and "bundle.json" in tried, tried
    assert at > 4, f"the install made {at - 1} moves into place, fewer than its two parts, bundle.json and record"
    assert _owner_and_mode(later) == (ACCOUNT_41, ACCOUNT_41, 0o710), "the install that succeeded did not open it"
    assert _owner_and_mode(later / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o640)


class _App:
    """What the kept outputs' sweep asks of the app: a context to run in."""

    def app_context(self):
        return contextlib.nullcontext()


def test_a_later_sweep_opens_an_account_handed_over_after_the_start(tmp_path, monkeypatch):
    """An account whose folder the sandbox's start hands over after the
    backend's start looked waits for the kept outputs' sweep, whose next
    round opens its runs' folders to the editors it invited."""
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.runs import kept

    execution = _deployed(tmp_path, monkeypatch)
    run = _saved(tmp_path, "41", RUN, execution)
    assert media_grants.open_saved_outputs(wait=0) is False
    assert _owner_and_mode(run) == (*execution, 0o700)

    # The sandbox's start hands the account's folder over, as its pass does.
    _own(tmp_path / "exec-scratch" / "users" / "41", RUN, (ACCOUNT_41, ACCOUNT_41))
    rounds = []

    class Timer:
        def __init__(self, seconds, function):
            rounds.append((seconds, function))
            self.daemon = False

        def start(self):
            pass

    for sweep in ("prune_quietly", "sweep_store_quietly", "sweep_kept_media_quietly", "sweep_tiles_quietly"):
        monkeypatch.setattr(kept, sweep, lambda: None)
    monkeypatch.setattr(kept, "_prune_timer", None)
    monkeypatch.setattr(kept.threading, "Timer", Timer)

    # The scheduler starts only outside the test rig. The flag also picks the
    # state folder (``curio_root``), so it is off only while the scheduler
    # starts: the sweep's round looks, and the mark is read, in the state
    # folder the account's record was written to.
    with monkeypatch.context() as starting:
        starting.setattr("utk_curio.backend.config._is_testing", lambda: False)
        kept.start_prune_scheduler(_App())
    rounds[0][1]()

    assert _owner_and_mode(run) == (ACCOUNT_41, ACCOUNT_41, 0o710)
    assert _owner_and_mode(run / "frame.txt") == (ACCOUNT_41, ACCOUNT_41, 0o640)
    assert _accounts_in_the_mark() == ["41"]


def test_a_sweep_names_no_account_while_the_starts_look_still_looks(tmp_path, monkeypatch, caplog):
    """While the start's look still runs, looking every few seconds for the
    accounts the sandbox's start hands over, a round of the kept outputs'
    sweep does not look, and names no account that waits in the log; once
    that look is over, a round looks again and names each account that still
    waits, with why."""
    import threading

    from utk_curio.backend.app.datasets.install import media_grants

    execution = _deployed(tmp_path, monkeypatch)
    run = _saved(tmp_path, "41", RUN, execution)
    over = threading.Event()
    starts_look = threading.Thread(target=over.wait, name="the start's look", daemon=True)
    starts_look.start()
    monkeypatch.setattr(media_grants, "_thread", starts_look)
    looks = []
    look = media_grants._look

    def looking(**options):
        looks.append(starts_look.is_alive())
        return look(**options)

    monkeypatch.setattr(media_grants, "_look", looking)

    try:
        with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
            media_grants.open_saved_outputs_quietly()
    finally:
        over.set()
        starts_look.join()

    assert looks == [], "a round looked while the start's look still looked"
    assert "account(s) 41 record" not in caplog.text, caplog.text
    assert _owner_and_mode(run) == (*execution, 0o700)

    with caplog.at_level(logging.WARNING, logger=media_grants.__name__):
        media_grants.open_saved_outputs_quietly()

    assert looks == [False], "a round did not look once the start's look was over"
    assert "account(s) 41 record" in caplog.text and media_grants.NOT_HANDED_OVER in caplog.text, caplog.text

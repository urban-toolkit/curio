"""A listing of the Data Catalog that finds a dataset file with no count of
its rows counts it once and keeps the count (``file_meta.count_and_keep``,
``count_once``): the store's listing, an import whose manifest holds no
count, as an import whose
count could not be made as it was imported is left, and a node's output
whose count is owed, as an Install of it leaves it until the Install keeps
its count, its lock's file finding no room among what stops that, for the
account whose store it is, the count then kept in the
dataset's manifest (``UserDatasetRepository._counted_once``), a play's
output left uncounted; the listing of Workspace data, a
file with no counts sidecar, for no account, its files no account's own
(``LocalDatasetRepository.list_items``). A count whose read could not be
made now, refused 503, timed out in the backend's wait or not reached,
keeps nothing, so the next listing counts the file again; a count that gives
no count, of a file the read cannot count or whose read runs out of memory
or ends without a result, is kept as it is, so the next listing does not
count it again. A counts sidecar is read up to its cap, 4 KiB.

The store's listing writes a count beside the file and into its manifest
under the folder's install lock, which an action that makes, replaces or
removes the folder holds while it does, and only where the folder still
holds the file it counted: an action that replaces the folder as a listing
counts it gets no count of the file the folder held before. A listing waits
for no action: one that finds the lock held lists no count and writes
nothing, and the next counts the file again. An import keeps its count the
same way, and answers none it did not keep, but waits for the lock, as an
action waits for another, writing nothing beside its file while an action
holds it.

The folders the catalog counts files in are folders the sandbox's reads take
a file from (``sandbox/reads.read_folders``), with the server's state and its
Data Catalog where Curio keeps them or where they are named.
"""
from __future__ import annotations

import errno
import io
import json
import logging
import os
import shutil
from pathlib import Path

import pytest

#: A CSV file of two rows.
CSV = b"stop,riders\nalpha,1\nbeta,2\n"

#: A CSV file of three rows, the data file of an import's folder made anew.
CSV_OF_THREE = CSV + b"gamma,3\n"

#: A node's list output of two rows.
ROWS = [{"stop": "alpha", "riders": 1}, {"stop": "beta", "riders": 2}]

#: A CSV file that is not UTF-8, whose rows the read ``dataset.count``
#: cannot count.
NOT_UTF_8 = b"stop,riders\n\xe9t\xe9,1\n"

#: Where a listing is made: on a thread that serves no request, as an
#: agent's listing is; on a request no account is signed in to; on a request
#: of the account.
WHERE = ["a-thread-that-serves-no-request", "a-request-no-account-is-signed-in-to", "a-request-of-the-account"]


def _counts_asked(monkeypatch, read, refused=None) -> list:
    """The file of each read ``dataset.count`` the backend makes from now
    on, in order, its path resolved: each made by *read*, the backend's own
    ``reads.read``, or refused with *refused* when it is given."""
    from utk_curio.backend.app import reads

    asked = []

    def counting(kind, files, *args, **kwargs):
        if kind == "dataset.count":
            asked.append(Path(str(files[0])).resolve())
            if refused is not None:
                raise refused
        return read(kind, files, *args, **kwargs)

    monkeypatch.setattr(reads, "read", counting)
    return asked


def _listed(client, bearer, dataset_id) -> dict:
    """The item *dataset_id* as the Data Catalog's route lists it for the
    account *bearer* signs in."""
    listed = client.get("/api/datasets/catalog", headers={"Authorization": f"Bearer {bearer}"})
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return next(item for item in listed.get_json()["items"] if item.get("id") == dataset_id)


def _workspace_data(tmp_path, monkeypatch):
    """The listing of Workspace data whose one folder, ``data/`` in the
    launch folder, holds a CSV file of two rows with no counts sidecar."""
    from utk_curio.backend.app.datasets.repositories.local import LocalDatasetRepository

    data = tmp_path / "data"
    data.mkdir()
    (data / "stops.csv").write_bytes(CSV)
    repo = LocalDatasetRepository()
    monkeypatch.setattr(repo, "_roots", lambda: [("Workspace data", data)])
    return repo


def _listed_where(app, where, user, list_items) -> list:
    """What *list_items* lists where *where* says (:data:`WHERE`), *user*
    the account signed in to a request of the account."""
    import flask

    from utk_curio.backend.tests.test_execution.test_node_exec import _on_thread

    if where == "a-thread-that-serves-no-request":
        return _on_thread(app, list_items)
    with app.test_request_context("/"):
        if where == "a-request-of-the-account":
            flask.g.user = user
        try:
            return list_items()
        finally:
            flask.g.pop("user", None)


def _replace_the_folder(installed, replacement: dict) -> None:
    """Make the folder of the import *installed* anew, as an action that
    makes, replaces or removes a folder of the store does, under the
    folder's install lock (``installer.output_install_lock``): a data file
    of three rows where its data file was, and the manifest *replacement*."""
    from utk_curio.backend.app.datasets.install import installer

    folder = installed.dest
    with installer.output_install_lock(folder):
        shutil.rmtree(folder)
        data_file = folder / installed.manifest.data_file
        data_file.parent.mkdir(parents=True)
        data_file.write_bytes(CSV_OF_THREE)
        (folder / "manifest.json").write_text(json.dumps(replacement), encoding="utf-8")


def test_an_import_whose_count_could_not_be_made_then_is_counted_once_by_the_next_listing_and_kept(
    client, user_and_token, monkeypatch,
):
    """An import whose read of its rows could not be made now, 503, lists
    no count. The next listing of the Data Catalog counts its rows, once,
    and keeps the count in its manifest: that listing and the one after it
    give the count, and the one after it does not count the file again."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.sandbox.reads import ReadRefused

    user, bearer = user_and_token
    read = reads.read
    _counts_asked(monkeypatch, read, ReadRefused(503, "runner-unavailable", "No read slot is free now."))
    imported = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {bearer}"},
        data={"file": (io.BytesIO(CSV), "stops.csv")}, content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)
    item = imported.get_json()
    assert item.get("rowCount") is None, item

    asked = _counts_asked(monkeypatch, read)
    first = _listed(client, bearer, item["id"])
    second = _listed(client, bearer, item["id"])

    manifest = dataset_dir(_user_dir_key(user), item["dirName"]) / "manifest.json"
    kept = json.loads(manifest.read_text(encoding="utf-8")).get("rowCount")
    assert [first.get("rowCount"), second.get("rowCount")] == [2, 2], (first, second)
    assert asked.count(Path(item["path"]).resolve()) == 1, asked
    assert kept == 2, manifest.read_text(encoding="utf-8")


@pytest.mark.parametrize("where", WHERE)
def test_the_stores_listing_counts_an_import_for_the_account_whose_store_it_is(
    app, user_and_token, monkeypatch, where,
):
    """An import whose manifest holds no count, as one whose count could not
    be made as it was imported, is counted at the store's listing by the read
    ``dataset.count`` made for the account whose store holds it, as the
    import's own count is: on a thread that serves no request, on a request
    no account is signed in to, and on a request of the account alike."""
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository
    from utk_curio.backend.tests.test_datasets.test_dataset_reads_name_their_account import heard_by_this_sandbox

    user, _bearer = user_and_token
    key = str(user.id)
    install_imported_file(key, CSV, "stops.csv", "csv")
    store = UserDatasetRepository(user)
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    items = _listed_where(app, where, user, store.list_items)

    assert [item.get("rowCount") for item in items] == [2], items
    assert heard == [key], heard


def test_an_import_whose_rows_the_count_cannot_count_is_asked_once_and_lists_with_no_count(
    app, user_and_token, monkeypatch,
):
    """An import whose manifest holds no count and whose rows the read
    ``dataset.count`` cannot count, a CSV file that is not UTF-8, is counted
    at the store's first listing alone: that answer is kept beside its file
    (``file_meta.keep_counts``), and the next listing reads it in place of
    counting the file again. Both list the import with no count."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure.file_meta import meta_path
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

    user, _bearer = user_and_token
    installed = install_imported_file(str(user.id), NOT_UTF_8, "stops.csv", "csv")
    data_file = installed.dest / installed.manifest.data_file
    asked = _counts_asked(monkeypatch, reads.read)

    first = UserDatasetRepository(user).list_items()
    second = UserDatasetRepository(user).list_items()

    assert [item.get("rowCount") for item in first + second] == [None, None], (first, second)
    assert asked == [data_file.resolve()], asked
    assert meta_path(data_file).is_file()


@pytest.mark.parametrize("ended", ["stopped", "failed", "in-this-process"])
def test_an_import_whose_count_ends_without_a_result_is_asked_once_and_lists_with_no_count(
    app, user_and_token, monkeypatch, ended,
):
    """An import whose manifest holds no count and whose read of its rows
    ends without a result (``reads.ended_without_a_result``), stopped past
    its time or its memory budget, 500 ``read-stopped``, failed, 500
    ``read-failed``, or ended so in this process (``reads.ReadFailed``), is
    counted at the store's first listing alone, as one whose read runs out
    of memory is: that answer, no count, is kept beside its file
    (``file_meta.keep_counts``), and the next listing reads it in place of
    counting the file again. Both list the import with no count."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure.file_meta import meta_path
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    user, _bearer = user_and_token
    installed = install_imported_file(str(user.id), CSV, "stops.csv", "csv")
    data_file = installed.dest / installed.manifest.data_file
    if ended == "in-this-process":
        raised = ReadFailed("This read ended without a result.")
    else:
        raised = ReadRefused(500, f"read-{ended}", "This read ended without a result.")
    asked = _counts_asked(monkeypatch, reads.read, raised)

    first = UserDatasetRepository(user).list_items()
    second = UserDatasetRepository(user).list_items()

    assert [item.get("rowCount") for item in first + second] == [None, None], (first, second)
    assert asked == [data_file.resolve()], asked
    assert meta_path(data_file).is_file()


@pytest.mark.parametrize("past", [False, True], ids=["at-its-cap", "past-its-cap"])
def test_a_counts_sidecar_is_read_up_to_its_cap_and_one_past_it_gives_no_counts_unparsed(
    tmp_path, monkeypatch, past,
):
    """A dataset file's counts sidecar (``file_meta.meta_path``) of
    ``file_meta.MAX_COUNTS_SIDECAR_BYTES``, its counts padded with spaces,
    gives its counts and that its count is owed; one a byte longer gives
    neither, and none of it is parsed (``file_meta._counts_sidecar``), as
    the listings read one (``read_file_meta``, ``count_owed``)."""
    from utk_curio.backend.app.datasets.infrastructure import file_meta

    data_file = tmp_path / "stops.csv"
    data_file.write_bytes(CSV)
    text = json.dumps({"rowCount": 2, file_meta.COUNT_OWED: True})
    size = file_meta.MAX_COUNTS_SIDECAR_BYTES + (1 if past else 0)
    file_meta.meta_path(data_file).write_text(text + " " * (size - len(text)), encoding="utf-8")
    loads, parsed = json.loads, []

    def parse(text, *args, **kwargs):
        parsed.append(len(text))
        return loads(text, *args, **kwargs)

    monkeypatch.setattr(json, "loads", parse)
    read = (file_meta.read_file_meta(data_file), file_meta.count_owed(data_file))
    monkeypatch.setattr(json, "loads", loads)

    assert read == (((None, None), False) if past else ((2, None), True)), read
    assert parsed == ([] if past else [size, size]), parsed


def _not_made_now(case: str) -> Exception:
    """What the backend's read of a count raises where it cannot be made
    now, by *case*: the sandbox's refusal 503 (``refused-503``), the
    backend's wait for the sandbox's answer timed out, 504
    ``sandbox_timeout`` (``the-backends-wait-timed-out``), or the sandbox
    could not be reached, 502 ``sandbox_unreachable``
    (``the-sandbox-could-not-be-reached``), as ``reads.read`` raises each."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadRefused

    if case == "refused-503":
        return ReadRefused(503, "runner-unavailable", "No read slot is free now.")
    if case == "the-backends-wait-timed-out":
        return SandboxTransportError({
            "error": "sandbox_timeout",
            "message": "The sandbox's answer to this read timed out: it sent nothing for 600s.",
            "path": "/read", "timeout_seconds": 600,
        }, 504)
    return SandboxTransportError({
        "error": "sandbox_unreachable",
        "message": "Could not reach the sandbox on /read. Check that the sandbox process is running.", "path": "/read",
    }, 502)


@pytest.mark.parametrize("not_now", ["refused-503", "the-backends-wait-timed-out", "the-sandbox-could-not-be-reached"])
def test_a_store_listing_whose_count_cannot_be_made_now_keeps_nothing_and_the_next_listing_counts_it(
    app, user_and_token, monkeypatch, not_now,
):
    """A listing of the store whose read of an import's rows could not be
    made now (:func:`_not_made_now`: refused 503, the backend's wait for the
    sandbox's answer timed out, or the sandbox could not be reached) lists
    the import with no count and keeps nothing of that count, no sidecar
    beside its file and no count in its manifest, so the next listing counts
    the file."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure.file_meta import meta_path
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

    user, _bearer = user_and_token
    installed = install_imported_file(str(user.id), CSV, "stops.csv", "csv")
    data_file = installed.dest / installed.manifest.data_file
    manifest = installed.dest / "manifest.json"
    read = reads.read
    _counts_asked(monkeypatch, read, _not_made_now(not_now))

    first = UserDatasetRepository(user).list_items()
    kept = (meta_path(data_file).exists(), json.loads(manifest.read_text(encoding="utf-8")).get("rowCount"))
    asked = _counts_asked(monkeypatch, read)
    second = UserDatasetRepository(user).list_items()

    assert [item.get("rowCount") for item in first + second] == [None, 2], (first, second)
    assert kept == (False, None), kept
    assert asked == [data_file.resolve()], asked


def test_a_store_listing_keeps_its_count_before_an_action_that_replaces_the_folder_never_over_it(
    app, user_and_token, monkeypatch,
):
    """A listing of the store writes an import's count into its manifest
    under the folder's install lock, which an action that makes, replaces or
    removes the folder holds while it does: an action that replaces the
    folder as the listing writes the count waits for that write, and the
    manifest in place after both is the action's, with no count of the file
    the folder held before. The next listing counts the file the folder
    holds now."""
    import threading

    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.datasets.install import installer
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

    user, _bearer = user_and_token
    installed = install_imported_file(str(user.id), CSV, "stops.csv", "csv")
    manifest = installed.dest / "manifest.json"
    replacement = {**json.loads(manifest.read_text(encoding="utf-8")), "name": "Stops, replaced"}
    lock = installed.dest.parent / f".{installed.dest.name}.install.lock"
    write_whole = installer.write_whole
    actions: list = []
    outcome: list = []

    def replace():
        try:
            _replace_the_folder(installed, replacement)
            outcome.append("replaced")
        except Exception as error:  # named by the assertion below
            outcome.append(error)

    def written_as_the_folder_is_replaced(target, write, **kwargs):
        if Path(target) == manifest and not actions:
            # The action starts as the count is written. Where the write
            # holds the folder's lock the action waits for it; where it holds
            # none the action is over before the write goes on.
            held = file_locks.is_held(lock)
            action = threading.Thread(target=replace, daemon=True)
            actions.append(action)
            action.start()
            if not held:
                action.join(timeout=60)
        return write_whole(target, write, **kwargs)

    monkeypatch.setattr(installer, "write_whole", written_as_the_folder_is_replaced)

    UserDatasetRepository(user).list_items()
    for action in actions:
        action.join(timeout=60)
    kept = json.loads(manifest.read_text(encoding="utf-8"))
    after = UserDatasetRepository(user).list_items()

    assert outcome == ["replaced"], outcome
    assert kept == replacement, kept
    assert [item.get("rowCount") for item in after] == [3], after


def test_a_store_listings_count_of_a_folder_replaced_after_it_is_not_kept_and_the_next_listing_counts_it(
    app, user_and_token, monkeypatch,
):
    """A listing of the store that counts an import's file, the folder then
    replaced by an action before the listing keeps the count, keeps none of
    that count, neither in the manifest in place nor beside the file there,
    and lists the import with no count: the count is of the file the folder
    held before. The next listing counts the file the folder holds now and
    keeps that count in its manifest."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

    user, _bearer = user_and_token
    installed = install_imported_file(str(user.id), CSV, "stops.csv", "csv")
    manifest = installed.dest / "manifest.json"
    replacement = {**json.loads(manifest.read_text(encoding="utf-8")), "name": "Stops, replaced"}
    read = reads.read
    replaced: list = []

    def counted_as_the_folder_is_replaced(kind, files, *args, **kwargs):
        answer = read(kind, files, *args, **kwargs)
        if kind == "dataset.count" and not replaced:
            _replace_the_folder(installed, replacement)
            replaced.append(files[0])
        return answer

    monkeypatch.setattr(reads, "read", counted_as_the_folder_is_replaced)

    first = UserDatasetRepository(user).list_items()
    second = UserDatasetRepository(user).list_items()

    assert len(replaced) == 1, replaced
    assert [item.get("rowCount") for item in first + second] == [None, 3], (first, second)
    assert json.loads(manifest.read_text(encoding="utf-8")) == {**replacement, "rowCount": 3}


def test_a_store_listing_that_finds_the_folders_install_lock_held_waits_for_nothing_and_gives_no_count(
    app, user_and_token,
):
    """A listing of the store that counts an import while an action holds
    the folder's install lock does not wait for the action: it lists the
    import with no count, and the manifest is as it was. The next listing,
    once the action let the lock go, counts the file and keeps the count in
    the manifest."""
    from utk_curio.backend.app.datasets.install import installer
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository
    from utk_curio.backend.tests.test_execution.test_node_exec import _start_on_thread

    user, _bearer = user_and_token
    installed = install_imported_file(str(user.id), CSV, "stops.csv", "csv")
    manifest = installed.dest / "manifest.json"
    before = manifest.read_bytes()
    store = UserDatasetRepository(user)

    with installer.output_install_lock(installed.dest):
        held = _start_on_thread(app, store.list_items)()
        during = manifest.read_bytes()
    after = store.list_items()

    assert [item.get("rowCount") for item in held + after] == [None, 2], (held, after)
    assert during == before, during
    assert json.loads(manifest.read_text(encoding="utf-8")).get("rowCount") == 2


def _imported(client, bearer):
    """An import of :data:`CSV` as ``stops.csv`` by the account *bearer*
    signs in, through the Data Catalog's route: its answer."""
    return client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {bearer}"},
        data={"file": (io.BytesIO(CSV), "stops.csv")}, content_type="multipart/form-data",
    )


def test_an_imports_count_of_a_folder_replaced_after_it_is_not_kept_and_the_next_listing_counts_it(
    client, user_and_token, monkeypatch,
):
    """An import that counts its file, the folder then replaced by an action
    before the import keeps the count, keeps none of that count, neither in
    the manifest in place nor beside the file there, and answers with no
    count, as a listing keeps no count of a folder replaced after it: the
    count is of the file the folder held before. The next listing counts the
    file the folder holds now."""
    from types import SimpleNamespace

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure.file_meta import meta_path

    _user, bearer = user_and_token
    read = reads.read
    replaced: list = []

    def counted_as_the_folder_is_replaced(kind, files, *args, **kwargs):
        answer = read(kind, files, *args, **kwargs)
        if kind == "dataset.count" and not replaced:
            folder = Path(str(files[0])).parent.parent
            held = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            replacement = {**held, "name": "Stops, replaced"}
            installed = SimpleNamespace(dest=folder, manifest=SimpleNamespace(data_file=held["dataFile"]))
            _replace_the_folder(installed, replacement)
            replaced.append((folder, replacement))
        return answer

    monkeypatch.setattr(reads, "read", counted_as_the_folder_is_replaced)

    imported = _imported(client, bearer)

    assert imported.status_code == 201, imported.get_data(as_text=True)
    assert len(replaced) == 1, replaced
    folder, replacement = replaced[0]
    item = imported.get_json()
    kept = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    beside = meta_path(folder / replacement["dataFile"]).exists()
    after = _listed(client, bearer, item["id"])
    assert item.get("rowCount") is None, item
    assert (kept, beside) == (replacement, False), (kept, beside)
    assert after.get("rowCount") == 3, after


def test_an_import_that_finds_its_folders_install_lock_held_waits_for_it_then_keeps_its_count(
    client, user_and_token, monkeypatch,
):
    """An import that comes to keep its count while an action holds the
    folder's install lock waits for the action, as an action waits for
    another, where a listing waits for none: the manifest holds no count,
    and nothing is written beside the import's file, while the action holds
    the lock, and once the action lets it go the import keeps the count in
    the manifest and answers with it."""
    import threading

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure.file_meta import meta_path
    from utk_curio.backend.app.datasets.install import installer

    _user, bearer = user_and_token
    read = reads.read
    # Long enough for an import that does not wait to write its count.
    hold_seconds = 2
    holders: list = []
    during: list = []

    def hold(data_file: Path, holding) -> None:
        folder = data_file.parent.parent
        with installer.output_install_lock(folder):
            holding.set()
            threading.Event().wait(hold_seconds)
            during.append((
                json.loads((folder / "manifest.json").read_text(encoding="utf-8")).get("rowCount"),
                meta_path(data_file).exists(),
            ))

    def counted_as_an_action_takes_the_lock(kind, files, *args, **kwargs):
        answer = read(kind, files, *args, **kwargs)
        if kind == "dataset.count" and not holders:
            holding = threading.Event()
            holder = threading.Thread(target=hold, args=(Path(str(files[0])), holding), daemon=True)
            holders.append(holder)
            holder.start()
            holding.wait(60)
        return answer

    monkeypatch.setattr(reads, "read", counted_as_an_action_takes_the_lock)

    imported = _imported(client, bearer)
    for holder in holders:
        holder.join(timeout=60)

    assert imported.status_code == 201, imported.get_data(as_text=True)
    item = imported.get_json()
    manifest = Path(item["path"]).parent.parent / "manifest.json"
    assert during == [(None, False)], f"(the manifest's count, a sidecar beside the file) while held: {during}"
    assert item.get("rowCount") == 2, item
    assert json.loads(manifest.read_text(encoding="utf-8")).get("rowCount") == 2


def test_a_node_outputs_install_whose_count_could_not_be_made_is_counted_once_by_the_next_listing_and_kept(
    client, user_and_token, monkeypatch,
):
    """An Install of a node's output, a list of two rows, whose read of its
    rows could not be made now, 503, lists no count, and leaves its count
    owed. The next listing of the Data Catalog counts its rows, once, and
    keeps the count in its manifest: that listing and the one after it give
    the count, and the one after it does not count the file again."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        store_sandbox_artifact,
    )
    from utk_curio.sandbox.reads import ReadRefused

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops counted later")
    art_id = store_sandbox_artifact(ROWS, node_id="py-1")
    dataset_id = computed_dataset_id("py-1", project_id)
    read = reads.read
    _counts_asked(monkeypatch, read, ReadRefused(503, "runner-unavailable", "No read slot is free now."))
    installed = client.post(f"/api/dataflows/{project_id}/datasets/install", data=json.dumps({
        "datasetId": dataset_id,
        "sourceItem": {
            "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
            "producerNodeId": "py-1", "format": "json", "title": "Stops",
        },
    }), headers=auth_headers(bearer))
    assert installed.status_code == 200, installed.get_data(as_text=True)
    assert installed.get_json().get("rowCount") is None, installed.get_json()

    asked = _counts_asked(monkeypatch, read)
    first = _listed(client, bearer, dataset_id)
    second = _listed(client, bearer, dataset_id)

    manifest = dataset_dir(_user_dir_key(user), f"{dataset_id}@1") / "manifest.json"
    kept = json.loads(manifest.read_text(encoding="utf-8")).get("rowCount")
    assert [first.get("rowCount"), second.get("rowCount")] == [2, 2], (first, second)
    assert asked.count(Path(first["path"]).resolve()) == 1, asked
    assert kept == 2, manifest.read_text(encoding="utf-8")


@pytest.mark.parametrize("count", ["made", "cannot-be-made-now"])
def test_a_node_outputs_install_whose_folders_lock_finds_no_room_as_it_keeps_its_count_is_counted_by_the_next_listing(
    client, user_and_token, monkeypatch, count,
):
    """An Install of a node's output, a list of two rows, whose count is
    made, or cannot be made now, 503, and whose keep of it then finds no
    room for the file of the folder's install lock, answers 200 with no
    count. Its count is still owed, as its install kept it under that lock
    as it put the file in the folder: the next listing of the Data Catalog
    counts its rows, once, and keeps the count in its manifest, so that
    listing and the one after it give the count."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        store_sandbox_artifact,
    )
    from utk_curio.sandbox.reads import ReadRefused

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops kept with no room")
    art_id = store_sandbox_artifact(ROWS, node_id="py-1")
    dataset_id = computed_dataset_id("py-1", project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    lock = (folder.parent / f".{folder.name}.install.lock").resolve()
    read = reads.read
    not_now = ReadRefused(503, "runner-unavailable", "No read slot is free now.")
    asked = _counts_asked(monkeypatch, read, not_now if count == "cannot-be-made-now" else None)
    real = file_locks.interprocess_lock
    no_room: list = []

    def no_room_once_the_count_is_asked(lock_path, *args, **kwargs):
        if asked and not no_room and Path(lock_path).resolve() == lock:
            no_room.append(lock_path)
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(lock_path))
        return real(lock_path, *args, **kwargs)

    monkeypatch.setattr(file_locks, "interprocess_lock", no_room_once_the_count_is_asked)
    installed = client.post(f"/api/dataflows/{project_id}/datasets/install", data=json.dumps({
        "datasetId": dataset_id,
        "sourceItem": {
            "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
            "producerNodeId": "py-1", "format": "json", "title": "Stops",
        },
    }), headers=auth_headers(bearer))
    assert installed.status_code == 200, installed.get_data(as_text=True)
    assert (installed.get_json().get("rowCount"), len(no_room)) == (None, 1), installed.get_json()

    asked = _counts_asked(monkeypatch, read)
    first = _listed(client, bearer, dataset_id)
    second = _listed(client, bearer, dataset_id)

    manifest = folder / "manifest.json"
    kept = json.loads(manifest.read_text(encoding="utf-8")).get("rowCount")
    assert [first.get("rowCount"), second.get("rowCount")] == [2, 2], (first, second)
    assert asked.count(Path(first["path"]).resolve()) == 1, asked
    assert kept == 2, manifest.read_text(encoding="utf-8")


def test_a_plays_output_is_listed_with_no_count_and_its_rows_are_not_counted(app, user_and_token, monkeypatch):
    """A node's output a play saved to the store, whose manifest holds no
    count and whose count no Install left owed, lists with no count: the
    store's listing makes no read of its rows."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

    user, _bearer = user_and_token
    install_computed_file_for_node(str(user.id), CSV, "stops.csv", "csv", node_id="count", dataflow_id="streets")
    asked = _counts_asked(monkeypatch, reads.read)

    items = UserDatasetRepository(user).list_items()

    assert [item.get("rowCount") for item in items] == [None], items
    assert asked == [], asked


def test_a_manifest_patch_a_full_disk_stops_leaves_the_manifest_as_it_was_and_nothing_beside_it(
    tmp_path, monkeypatch,
):
    """A write of the counts into a manifest that a full disk stops partway
    leaves the manifest as it was and no other file in its folder: the
    manifest is written whole under a temporary name, then moved over the
    one there (``file_meta.patch_manifest_file``), as the store's listing
    keeps the count it makes."""
    from utk_curio.backend.app.datasets.infrastructure.file_meta import patch_manifest_file

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "imported.x0123456789ab", "name": "Stops"}), encoding="utf-8")
    before = manifest.read_bytes()
    write_text = Path.write_text

    def stopped_partway(self, data, *args, **kwargs):
        if "rowCount" not in data:
            return write_text(self, data, *args, **kwargs)
        with open(self, "w", encoding="utf-8") as handle:
            handle.write(data[: len(data) // 2])
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(self))

    monkeypatch.setattr(Path, "write_text", stopped_partway)

    patch_manifest_file(manifest, 2, None)

    assert manifest.read_bytes() == before, manifest.read_bytes()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["manifest.json"]


def test_a_manifest_patch_whose_folder_goes_after_its_read_makes_no_folder_again(tmp_path, monkeypatch):
    """A write of the counts into a manifest whose folder is removed once
    the manifest is read, as a delete of the dataset removes it, leaves no
    folder there (``file_meta.patch_manifest_file``): a listing that counts
    an import as it is deleted brings back no folder that holds a manifest
    alone. The folder goes once the manifest is read, as the patch reads it
    (``manifest._read_manifest_json``) or as a text (``Path.read_text``)."""
    from utk_curio.backend.app.datasets.domain import manifest as manifests
    from utk_curio.backend.app.datasets.infrastructure.file_meta import patch_manifest_file

    folder = tmp_path / "imported.x0123456789ab@1"
    folder.mkdir()
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps({"id": "imported.x0123456789ab", "name": "Stops"}), encoding="utf-8")
    removed = []

    def deleted():
        if folder.exists():
            shutil.rmtree(folder)
            removed.append(folder.name)

    read_text = Path.read_text
    read_manifest_json = manifests._read_manifest_json

    def read_then_deleted(self, *args, **kwargs):
        text = read_text(self, *args, **kwargs)
        if self == manifest:
            deleted()
        return text

    def read_json_then_deleted(dataset_dir, *args, **kwargs):
        raw = read_manifest_json(dataset_dir, *args, **kwargs)
        if Path(dataset_dir) == folder:
            deleted()
        return raw

    monkeypatch.setattr(Path, "read_text", read_then_deleted)
    monkeypatch.setattr(manifests, "_read_manifest_json", read_json_then_deleted)

    patch_manifest_file(manifest, 2, None)

    assert removed == [folder.name], "the patch read no manifest, so nothing removed its folder"
    assert not folder.exists(), sorted(path.name for path in folder.iterdir())


@pytest.mark.parametrize("where", WHERE)
def test_workspace_data_is_counted_for_no_account_wherever_it_is_listed_and_the_log_says_nothing_of_it(
    app, user_and_token, tmp_path, monkeypatch, caplog, where,
):
    """A file of Workspace data with no counts sidecar is counted at its
    listing by the read ``dataset.count`` made for no account, as the
    folder's files are no account's own, nor is the sidecar that keeps the
    count: on a thread that serves no request, on a request no account is
    signed in to, and on a request of an account alike; and the log does not
    say the read is made for none."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.tests.test_datasets.test_dataset_reads_name_their_account import heard_by_this_sandbox

    user, _bearer = user_and_token
    repo = _workspace_data(tmp_path, monkeypatch)
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    with caplog.at_level(logging.WARNING, logger=reads.__name__):
        items = _listed_where(app, where, user, repo.list_items)

    assert [item.get("rowCount") for item in items] == [2], items
    assert heard == [None], heard
    assert "it is made for none" not in caplog.text, caplog.text


@pytest.mark.parametrize("how", ["a-memory-error", "an-enomem-with-its-number"])
def test_a_workspace_file_whose_count_runs_out_of_memory_lists_with_no_count_and_is_not_counted_again(
    app, tmp_path, monkeypatch, how,
):
    """A file of Workspace data whose read ``dataset.count`` runs out of
    memory as it reads the file, by a ``MemoryError`` or by an ``ENOMEM``
    raised with its number, which the sandbox refuses 503 in words that say
    so (``kinds._the_files_own_answer``), lists with no count, and that
    answer is kept beside the file, as a count that ended without a result
    is: the next listing does not count the file again."""
    from utk_curio.backend.app.datasets.infrastructure.file_meta import meta_path
    from utk_curio.backend.tests.test_datasets.test_dataset_reads_name_their_account import heard_by_this_sandbox
    from utk_curio.sandbox.reads import counts

    repo = _workspace_data(tmp_path, monkeypatch)
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    def runs_out_of_memory(*_args, **_kwargs):
        if how == "an-enomem-with-its-number":
            raise OSError(errno.ENOMEM, os.strerror(errno.ENOMEM))
        raise MemoryError()

    monkeypatch.setattr(counts, "counted", runs_out_of_memory)

    first = repo.list_items()
    second = repo.list_items()

    assert [item.get("rowCount") for item in first + second] == [None, None], (first, second)
    assert len(heard) == 1, heard
    assert meta_path(tmp_path / "data" / "stops.csv").is_file()


@pytest.mark.parametrize("rig", ["a-server", "a-test-rig", "a-test-rig-said-on"])
@pytest.mark.parametrize("state", ["in-the-launch-folder", "named"])
@pytest.mark.parametrize("catalog", ["shipped", "named"])
def test_the_folders_the_catalog_counts_files_in_are_ones_the_sandboxs_reads_take_a_file_from(
    app, tmp_path, monkeypatch, rig, state, catalog,
):
    """A file the Data Catalog counts the rows of lies in a folder the
    sandbox's reads take a file the backend names from
    (``sandbox/reads.read_folders``), so its read is not refused 403
    ``outside-the-read-folders``: each folder the catalog reads datasets
    from for an account (``PathResolver._allowed_read_roots``: the Data
    Catalog, the files fetched for it and the account's store), the store
    of the owner of a dataflow the account edits, the folders of Workspace
    data and of Curio's sample data, and the shared data folder: with the
    server's state in its launch folder or named (``CURIO_STATE_DIR``), its
    Data Catalog shipped or named (``CURIO_CATALOG_ROOT``), on a server and
    on a test rig (``CURIO_TESTING``), whichever word that flag is turned on
    by, ``on`` among them."""
    from types import SimpleNamespace

    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.common.data_roots import data_root_dirs
    from utk_curio.sandbox import reads as sandbox_reads
    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    refused = {}
    with monkeypatch.context() as inside:
        if rig == "a-server":
            inside.delenv("CURIO_TESTING", raising=False)
        else:
            inside.setenv("CURIO_TESTING", "on" if rig == "a-test-rig-said-on" else "1")
        if state == "named":
            inside.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
        else:
            inside.delenv("CURIO_STATE_DIR", raising=False)
        if catalog == "named":
            inside.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "catalog"))
        else:
            inside.delenv("CURIO_CATALOG_ROOT", raising=False)
        account = SimpleNamespace(id=7, is_guest=False, username="alice")
        folders = [
            *DatasetCatalogService(account)._paths._allowed_read_roots(),
            user_datasets_dir("8"),
            *data_root_dirs(),
            _shared_data_dir(),
        ]
        for folder in folders:
            try:
                sandbox_reads.file_the_backend_names(Path(folder) / "stops@1" / "data" / "stops.csv")
            except ReadRefused as refusal:
                refused[str(folder)] = (refusal.status, refusal.code)

    assert refused == {}, refused

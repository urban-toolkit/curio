"""A node's new output goes into its computed dataset beside the old one.

A play with Save on installs each new output of a node into the same dataset
folder, ``computed.<dataflow>.<node>@1``, and it does so without the project's
spec lock. The install used to remove the folder first and then write the new
output, so a reader in between (a dashboard being built, a visitor's canvas, a
run reading the saved output as an input) found no output at all. Until now a
copy of each saved output in the shared data directory covered for it.

Now the new output's files go in beside the old one's, the manifest is then
replaced to name them, and only then do the old output's files go. A reader
finds the whole old output or the whole new one, and an install that fails
leaves the old one as it was. The Install of a node's output whose install a
full disk or an input or output error stops answers 503 in words, and the
install keeps nothing of the new output. One whose dataflow's row SQLite
cannot write now, after the dataflow lists the output, answers 503 in words
that say it is listed; one whose read of that row SQLite cannot make now,
before the list is written, answers 503 in words that say it is in the
store but not yet listed. The Install of a list output that names no node
counts its rows.

Artifacts are written through the real ``save_to_duckdb``, as node runs write
them.
"""
from __future__ import annotations

import errno
import json
import os
import re
from pathlib import Path

import pandas as pd
import pytest

from utk_curio.backend.app.datasets.domain import manifest as manifest_domain
from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
from utk_curio.backend.app.datasets.install import bundle as bundle_module
from utk_curio.backend.app.datasets.install import installer as installer_module
from utk_curio.backend.app.datasets.install.bundle import install_node_output
from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
    SQLITE_REFUSALS,
    store_sandbox_artifact,
    the_dataflows_log_stopped,
)
from utk_curio.sandbox.util.catalog_helpers import files_read_beside, listed_bundle_parts

USER = "1"
DATAFLOW = "df-beside"
NODE = "py-1"


def _install(art_id: str, data_type: str):
    return install_node_output(
        USER,
        node_id=NODE,
        path_ref=art_id,
        data_type=data_type,
        node_name="Python Computation",
        dataflow_id=DATAFLOW,
        node_type="curio.builtin/python-computation",
    )


def _dest() -> Path:
    return dataset_dir(USER, f"{computed_dataset_id(NODE, DATAFLOW)}@1")


def _whole_output(dest: Path):
    """What a reader finds in *dest*: the bytes of the data file its manifest
    names, and of every part a bundle lists, by name. None when the folder
    names no whole output."""
    try:
        manifest = manifest_domain.load_dataset_manifest(dest)
    except Exception:  # noqa: BLE001 - no manifest, or half of one, is no output
        return None
    data = dest / manifest.data_file
    if not data.is_file():
        return None
    if data.name != "bundle.json":
        return {manifest.data_file: data.read_bytes()}
    listed = listed_bundle_parts(data)
    if len(listed) != len(json.loads(data.read_text(encoding="utf-8"))["parts"]):
        return None
    return {entry["file"]: file.read_bytes() for entry, file in listed}


def _files_in(dest: Path) -> set[Path]:
    return {path for path in dest.rglob("*") if path.is_file()}


def _files_of_the_output(dest: Path) -> set[Path]:
    """The files of the output the manifest names: the manifest, the data
    file and the files read beside it, and for a bundle every part it lists
    with theirs."""
    data = dest / manifest_domain.load_dataset_manifest(dest).data_file
    files = {dest / "manifest.json", data, *files_read_beside(data)}
    if data.name == "bundle.json":
        for _entry, part in listed_bundle_parts(data):
            files |= {part, *files_read_beside(part)}
    return {file.resolve() for file in files}


def _table(n: int) -> str:
    return store_sandbox_artifact(pd.DataFrame({"n": list(range(n))}))


def _pair(n: int) -> str:
    return store_sandbox_artifact((pd.DataFrame({"a": [n]}), pd.DataFrame({"b": [n, n]})))


def _record_readers(monkeypatch, module, name: str, seen: list) -> None:
    """Have *module*.*name* note what a reader of the dataset finds each time
    the install calls it, then do what it does."""
    real = getattr(module, name)

    def noting(*args, **kwargs):
        seen.append(_whole_output(_dest()))
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, noting)


# -- A reader during an install --------------------------------------------

def test_a_reader_finds_the_old_table_while_the_new_one_goes_in(app, monkeypatch):
    _install(_table(2), "dataframe")
    old = _whole_output(_dest())
    assert old is not None
    seen: list = []
    _record_readers(monkeypatch, installer_module, "_link_or_copy", seen)

    _install(_table(3), "dataframe")

    assert seen, "the new table was never placed"
    assert all(found == old for found in seen), (
        "while the new table went in, a reader found "
        f"{[None if found is None else sorted(found) for found in seen]}, not the old output"
    )
    new = _whole_output(_dest())
    assert new is not None and new != old


def test_a_reader_finds_the_old_bundle_while_the_new_one_goes_in(app, monkeypatch):
    _install(_pair(1), "outputs")
    old = _whole_output(_dest())
    assert old is not None and len(old) == 2
    seen: list = []
    _record_readers(monkeypatch, bundle_module, "_write_frame_sidecar", seen)

    _install(_pair(2), "outputs")

    assert len(seen) == 2, "each new frame part is written with its sidecar"
    assert all(found == old for found in seen), (
        "while the new bundle went in, a reader found "
        f"{[None if found is None else sorted(found) for found in seen]}, not the old output"
    )
    new = _whole_output(_dest())
    assert new is not None and len(new) == 2 and new != old


# -- An install that fails --------------------------------------------------

def test_an_install_that_fails_leaves_the_old_table(app, monkeypatch):
    _install(_table(2), "dataframe")
    old = _whole_output(_dest())

    def disk_full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(installer_module, "_link_or_copy", disk_full)
    with pytest.raises(OSError):
        _install(_table(3), "dataframe")

    assert _whole_output(_dest()) == old


def test_an_install_that_fails_leaves_the_old_bundle(app, monkeypatch):
    _install(_pair(1), "outputs")
    old = _whole_output(_dest())

    def disk_full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(bundle_module, "_write_frame_sidecar", disk_full)
    with pytest.raises(OSError):
        _install(_pair(2), "outputs")

    assert _whole_output(_dest()) == old


#: A node's list output of two rows.
ROWS = [{"stop": "alpha", "riders": 1}, {"stop": "beta", "riders": 2}]

#: The writes of the install an Install of a node's list output makes, in
#: their order: its data file, the counts sidecar that keeps its count owed,
#: and the folder's manifest, each made under a temporary name and then moved
#: into place (``installer.write_whole``, ``manifest.replace_manifest``).
INSTALL_WRITES = ["its-file", "its-owed-mark", "its-manifest"]

#: What the dataset folder holds as the Install comes, with each write of its
#: install there: nothing, an earlier output of the node that a play
#: installed, or this output as a play installed it, under the node's earlier
#: name, which the install keeps in place, writing no data file
#: (``installer.keep_installed_output``).
STOPPED_WRITES = [
    *((held, write) for held in ("nothing", "an-earlier-output") for write in INSTALL_WRITES),
    *(("the-same-output", write) for write in INSTALL_WRITES[1:]),
]

#: A file's temporary name as it is written, and the name it goes to.
_PARTIAL = re.compile(r"\.(?P<target>.+)\.[0-9a-f]{32}\.part")


def _stopped_at(monkeypatch, folder: Path, write: str, number: int) -> list:
    """Have the first write *write* (:data:`INSTALL_WRITES`) into the dataset
    folder *folder* fail with the error *number*, as a full disk or a disk
    that fails a write fails it, and every other write go on: a write under
    a temporary name (``installer.write_whole``) or in place, as the install
    of an output that names no node writes its file and its manifest
    (``installer.install_computed_file``). The names of the writes it
    stopped."""
    stopped: list = []
    folder = folder.resolve()

    def is_it(path: Path) -> bool:
        if stopped:
            return False
        found = _PARTIAL.fullmatch(path.name)
        target, place = (found.group("target") if found else path.name), path.resolve().parent
        if write == "its-manifest":
            return place == folder and target == "manifest.json"
        if place != folder / "data":
            return False
        if write == "its-owed-mark":
            return target.endswith(".meta.json")
        return not target.endswith((".meta.json", ".media.json", ".decode.json"))

    def stopping(real):
        def written(self, *args, **kwargs):
            if is_it(Path(self)):
                stopped.append(Path(self).name)
                raise OSError(number, os.strerror(number), str(self))
            return real(self, *args, **kwargs)
        return written

    monkeypatch.setattr(Path, "write_bytes", stopping(Path.write_bytes))
    monkeypatch.setattr(Path, "write_text", stopping(Path.write_text))
    return stopped


def _held(folder: Path) -> dict | None:
    """What the folder *folder* holds, by each path in it: a file's bytes,
    None for a folder. None where there is no folder."""
    if not folder.exists():
        return None
    return {path.relative_to(folder).as_posix(): path.read_bytes() if path.is_file() else None
            for path in folder.rglob("*")}


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
@pytest.mark.parametrize(("held", "write"), STOPPED_WRITES, ids=[f"{held}-{write}" for held, write in STOPPED_WRITES])
def test_an_install_a_full_disk_or_an_input_or_output_error_stops_answers_503_and_keeps_nothing(
    client, user_and_token, monkeypatch, held, write, number,
):
    """The Install of a node's output, a list of two rows, whose write of its
    data file, of the mark that its count is owed or of its manifest finds
    no room, or meets an input or output error, answers 503, in words that
    say the output could not be added now, and why. Its install keeps
    nothing: the folder holds what it held, no folder where there was none,
    an earlier output a play installed there, or this output as a play
    installed it, under the node's earlier name. The same Install made again
    then adds the output, its rows counted."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    user_key = _user_dir_key(user)
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(user_key, f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    if held == "an-earlier-output":
        install_node_output(user_key, node_id=NODE, path_ref=store_sandbox_artifact(ROWS[:1], node_id=NODE),
                            data_type="list", node_name="Stops", dataflow_id=project_id)
    elif held == "the-same-output":
        install_node_output(user_key, node_id=NODE, path_ref=art_id, data_type="list",
                            node_name="Python Computation", dataflow_id=project_id)
    before = _held(folder)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})
    stopped = _stopped_at(monkeypatch, folder, write, number)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (
        503, {"error": f"Stops could not be added now: {os.strerror(number)}."},
    ), refused.get_data(as_text=True)
    assert len(stopped) == 1, stopped
    assert _held(folder) == before

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert added.get_json().get("rowCount") == 2, added.get_json()


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
def test_an_install_whose_folders_lock_file_cannot_be_made_now_answers_503_and_makes_nothing(
    client, user_and_token, monkeypatch, number,
):
    """The Install of a node's output, a list of two rows, whose install
    cannot make the file of its folder's install lock, no room or an input
    or output error stopping it, answers 503 in the words of an install that
    could not be made now, and makes no folder of the output. The same
    Install made again adds the output, its rows counted."""
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    lock = (folder.parent / f".{folder.name}.install.lock").resolve()
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})
    real = file_locks.interprocess_lock
    stopped: list = []

    def not_made_now(lock_path, *args, **kwargs):
        if not stopped and Path(lock_path).resolve() == lock:
            stopped.append(lock_path)
            raise OSError(number, os.strerror(number), str(lock_path))
        return real(lock_path, *args, **kwargs)

    monkeypatch.setattr(file_locks, "interprocess_lock", not_made_now)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (
        503, {"error": f"Stops could not be added now: {os.strerror(number)}."},
    ), refused.get_data(as_text=True)
    assert (len(stopped), _held(folder)) == (1, None), stopped

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert added.get_json().get("rowCount") == 2, added.get_json()


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
@pytest.mark.parametrize("write", ["its-file", "its-manifest"])
def test_an_output_that_names_no_node_whose_install_cannot_write_now_answers_503_and_keeps_nothing(
    client, user_and_token, monkeypatch, write, number,
):
    """The Install of a node's table output that names no node, which an
    install of its own copies into a folder named by its bytes
    (``installer.install_computed_file``), whose write of its file or of
    its manifest, each in place, finds no room, or meets an input or output
    error, answers 503 in the words of an install that could not be made
    now, and its install keeps nothing: no folder of the output. The same
    Install made again adds the output's file."""
    import hashlib

    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        stored_artifact_file,
    )

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    art_id = _table(2)
    stored = stored_artifact_file(art_id)
    folder = dataset_dir(_user_dir_key(user), f"computed.x{hashlib.sha256(stored.read_bytes()).hexdigest()[:8]}@1")
    body = json.dumps({"datasetId": f"computed.{art_id}", "nodeTitle": "Stops", "sourceItem": {
        "id": f"computed.{art_id}", "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "format": "parquet", "title": "Stops",
    }})
    stopped = _stopped_at(monkeypatch, folder, write, number)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (
        503, {"error": f"Stops could not be added now: {os.strerror(number)}."},
    ), refused.get_data(as_text=True)
    assert (len(stopped), _held(folder)) == (1, None), stopped

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (folder / "data" / stored.name).read_bytes() == stored.read_bytes()


def test_a_list_output_that_names_no_node_is_added_with_its_rows_counted(client, user_and_token):
    """The Install of a node's list output of two rows that names no node,
    which an install of its own copies as the store keeps it, compressed,
    into a folder named by its bytes (``installer.install_computed_file``),
    adds it with its two rows counted, in its answer and in the manifest the
    listing reads: the read that counts a JSON dataset reads a list output's
    compressed JSON (``sandbox/reads/counts._json_rows``)."""
    import hashlib

    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        stored_artifact_file,
    )

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    art_id = store_sandbox_artifact(ROWS)
    stored = stored_artifact_file(art_id)
    assert stored.name.endswith(".json.zlib"), stored.name
    folder = dataset_dir(_user_dir_key(user), f"computed.x{hashlib.sha256(stored.read_bytes()).hexdigest()[:8]}@1")
    body = json.dumps({"datasetId": f"computed.{art_id}", "nodeTitle": "Stops", "sourceItem": {
        "id": f"computed.{art_id}", "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "format": "json", "title": "Stops",
    }})

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert (added.get_json().get("rowCount"), manifest.get("format"), manifest.get("rowCount")) == (2, "json", 2), (
        added.get_json(), manifest,
    )


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO], ids=["ENOSPC", "EIO"])
def test_an_install_whose_dataflows_list_cannot_be_written_now_answers_503_and_keeps_the_output(
    client, user_and_token, monkeypatch, number,
):
    """The Install of a node's output, a list of two rows, whose install is
    made, and whose write of the dataflow's list of its datasets then finds
    no room, or meets an input or output error, in the dataflow's log,
    answers 503 in the words of an install that could not be made now, and
    says the output is in the store but not yet listed in the dataflow: the
    store keeps it whole, its rows counted, and the dataflow does not list
    it. The same Install made again lists it."""
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})

    def listed() -> bool:
        return dataset_id in {ref.get("datasetId") for ref in InstalledDatasetRepository(user).list_refs(project_id)}

    stopped = the_dataflows_log_stopped(monkeypatch, number)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert (refused.status_code, refused.get_json()) == (503, {"error": (
        f"Stops could not be added now: {os.strerror(number)}. It is in your store but not yet listed in this dataflow."
    )}), refused.get_data(as_text=True)
    assert len(stopped) == 1, stopped
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert ((folder / manifest["dataFile"]).is_file(), manifest.get("rowCount"), listed()) == (True, 2, False), manifest

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (added.get_json().get("rowCount"), listed()) == (2, True), added.get_json()


@pytest.mark.parametrize(("words", "status"), SQLITE_REFUSALS, ids=["full", "disk-io", "read-only"])
def test_an_install_whose_dataflows_row_sqlite_refuses_answers_503_where_it_cannot_be_written_now_else_500(
    client, user_and_token, monkeypatch, words, status,
):
    """The Install of a node's output, a list of two rows, whose install is
    made and whose dataflow lists it, and whose write of the dataflow's row,
    its updated date, which follows, SQLite then refuses for no room or an
    input or output error, answers 503 in words that say the output is
    listed in this dataflow, that the dataflow's updated date could not be
    written now, and SQLite's reason. A refusal of any other kind, as of a
    database opened read-only, answers 500 with SQLite's error, as before.
    Either way the dataflow lists the output, and the store holds it whole,
    its rows counted; the same Install made again answers 200."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.projects import repositories as projects_repositories
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})

    def listed() -> bool:
        return dataset_id in {ref.get("datasetId") for ref in InstalledDatasetRepository(user).list_refs(project_id)}

    writes = projects_repositories.upsert_project
    refused_rows: list = []

    def row_refused(*_args, **kwargs):
        """The write of the dataflow's row, which SQLite refuses with
        *words*, raised as SQLAlchemy raises SQLite's error at a write."""
        error = OperationalError("UPDATE project SET spec_revision=? WHERE project.id = ?",
                                 (2, kwargs.get("project_id")), sqlite3.OperationalError(words))
        refused_rows.append((kwargs.get("project_id"), str(error)))
        raise error

    monkeypatch.setattr(projects_repositories, "upsert_project", row_refused)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert [at for at, _said in refused_rows] == [project_id], "the Install never came to write the dataflow's row"
    listed_words = f"Stops is listed in this dataflow, but the dataflow's updated date could not be written now: {words}."
    assert (refused.status_code, refused.get_json()) == (
        status, {"error": listed_words if status == 503 else refused_rows[0][1]},
    ), refused.get_data(as_text=True)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert ((folder / manifest["dataFile"]).is_file(), manifest.get("rowCount"), listed()) == (True, 2, True), manifest
    monkeypatch.setattr(projects_repositories, "upsert_project", writes)

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (added.get_json().get("rowCount"), listed()) == (2, True), added.get_json()


#: How SQLite refuses a read, word for word as SQLite says it, and what an
#: Install that meets it at the dataflow's row answers: a database with no
#: room left and a disk that fails a read, for which the Install could not
#: be made now, and a database file that cannot be opened.
SQLITE_READ_REFUSALS = [
    ("database or disk is full", 503),
    ("disk I/O error", 503),
    ("unable to open database file", 500),
]


@pytest.mark.parametrize(("words", "status"), SQLITE_READ_REFUSALS, ids=["full", "disk-io", "cannot-open"])
def test_an_install_whose_read_of_its_dataflows_row_sqlite_refuses_answers_503_where_it_cannot_be_done_now_else_500(
    client, user_and_token, monkeypatch, words, status,
):
    """The Install of a node's output, a list of two rows, whose install is
    made, and whose read of the dataflow's row, as the write of the
    dataflow's list begins, SQLite refuses for no room or an input or output
    error, answers 503 in the words of an install that could not be made
    now, with SQLite's reason, naming no statement, and says the output is
    in the store but not yet listed in the dataflow, as a write of the list
    that the disk stops does. A refusal of any other kind, as of a database
    file that cannot be opened, answers 500 with SQLite's error, as before.
    Either way the store holds the output whole, its rows counted, and the
    dataflow does not list it; the same Install made again lists it."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.projects import repositories as projects_repositories
    from utk_curio.backend.app.projects import services as projects_services
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Stops")
    dataset_id = computed_dataset_id(NODE, project_id)
    folder = dataset_dir(_user_dir_key(user), f"{dataset_id}@1")
    art_id = store_sandbox_artifact(ROWS, node_id=NODE)
    body = json.dumps({"datasetId": dataset_id, "nodeTitle": "Stops", "sourceItem": {
        "id": dataset_id, "origin": "computed", "uri": f"curio://outputs/{art_id}",
        "producerNodeId": NODE, "format": "json", "title": "Stops",
    }})

    def listed() -> bool:
        return dataset_id in {ref.get("datasetId") for ref in InstalledDatasetRepository(user).list_refs(project_id)}

    reads, writes_the_list = projects_repositories.get_for_user, projects_services.mutate_dataflow_datasets
    listing: list = []
    refused_reads: list = []

    def list_written(*args, **kwargs):
        """The write of the dataflow's list, as it is made."""
        listing.append(True)
        try:
            return writes_the_list(*args, **kwargs)
        finally:
            listing.pop()

    def row_read(at: str, user_id: int):
        """The read of the dataflow's row, which SQLite refuses with *words*
        while the dataflow's list is written, raised as SQLAlchemy raises
        SQLite's error at a read; any other read is made."""
        if not listing:
            return reads(at, user_id)
        error = OperationalError("SELECT project.id, project.user_id FROM project WHERE project.id = ?",
                                 (at,), sqlite3.OperationalError(words))
        refused_reads.append((at, str(error)))
        raise error

    monkeypatch.setattr(projects_services, "mutate_dataflow_datasets", list_written)
    monkeypatch.setattr(projects_repositories, "get_for_user", row_read)

    refused = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert [at for at, _said in refused_reads] == [project_id], "the Install never came to read the dataflow's row"
    unlisted_words = f"Stops could not be added now: {words}. It is in your store but not yet listed in this dataflow."
    assert (refused.status_code, refused.get_json()) == (
        status, {"error": unlisted_words if status == 503 else refused_reads[0][1]},
    ), refused.get_data(as_text=True)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert ((folder / manifest["dataFile"]).is_file(), manifest.get("rowCount"), listed()) == (True, 2, False), manifest
    monkeypatch.setattr(projects_repositories, "get_for_user", reads)

    added = client.post(f"/api/dataflows/{project_id}/datasets/install", data=body, headers=auth_headers(bearer))

    assert added.status_code == 200, added.get_data(as_text=True)
    assert (added.get_json().get("rowCount"), listed()) == (2, True), added.get_json()


# -- What the folder holds afterwards ---------------------------------------

@pytest.mark.parametrize(
    "first,second",
    [
        ((_table, 2, "dataframe"), (_table, 3, "dataframe")),
        ((_pair, 1, "outputs"), (_pair, 2, "outputs")),
        ((_table, 2, "dataframe"), (_pair, 1, "outputs")),
        ((_pair, 1, "outputs"), (_table, 2, "dataframe")),
    ],
    ids=["table-then-table", "bundle-then-bundle", "table-then-bundle", "bundle-then-table"],
)
def test_the_old_output_files_go_once_the_new_one_is_named(app, first, second):
    make, n, data_type = first
    _install(make(n), data_type)
    make, n, data_type = second

    _install(make(n), data_type)

    dest = _dest()
    assert _whole_output(dest) is not None
    assert {file.resolve() for file in _files_in(dest)} == _files_of_the_output(dest)
    # No folder the old output's parts sat in is left behind.
    assert all(any(folder.iterdir()) for folder in dest.rglob("*") if folder.is_dir())


def test_a_keep_decided_before_a_newer_output_went_in_writes_nothing_over_it(app):
    """A save that found the folder holding its output only rewrites the
    manifest, and a play can install a newer output in between. The keep
    reads the folder again under the install lock and leaves the newer output
    as it is, rather than naming the files that install removed."""
    import dataclasses

    from utk_curio.backend.app.datasets.install.installer import keep_installed_output

    _install(_table(2), "dataframe")
    dest = _dest()
    as_the_save_saw_it = manifest_domain.load_dataset_manifest(dest)
    _install(_table(3), "dataframe")
    newer = _whole_output(dest)
    assert newer is not None

    keep_installed_output(USER, dest, dataclasses.replace(as_the_save_saw_it, name="Renamed by a save"))

    assert _whole_output(dest) == newer
    assert manifest_domain.load_dataset_manifest(dest).name != "Renamed by a save"


def test_the_same_output_again_keeps_its_files(app):
    art = _pair(1)
    _install(art, "outputs")
    data_files = {file for file in _files_in(_dest()) if file.name != "manifest.json"}
    before = {file: file.stat().st_ino for file in data_files}

    _install(art, "outputs")

    assert {file: file.stat().st_ino for file in data_files if file.exists()} == before

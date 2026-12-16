"""A dataset's file is read where its check found it.

A dataflow's ref with no folder names its file by the path its spec carries.
Before Curio reads that file it checks that the path is in a folder the Data
Catalog reads datasets from, and then it reads the file at the real path that
check found, every link on it followed and every ``..`` taken: a download, a
publish, a run and an editor's read of the owner's dataset. A folder on the
written path that changes after the check leaves the file read as it was.
What the listing shows and the dataflow keeps of the path stays as written, and
so do the names a download and a publish give the file.

Each test builds its folders in its own tmp folder. Its path goes through
``work/hop/../..``, and once the path is checked the test points ``hop`` at a
folder of another tree, where the same path names another file.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

TREES = b"tree,species\n1,elm\n2,oak\n"
OTHER = b"tree,species\n9,other\n"
DATASET_ID = "imported.xchanging"


def _catalog(tmp_path: Path, monkeypatch) -> Path:
    """The test's own Data Catalog folder, which the catalog reads datasets from."""
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    return catalog


def _file(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _a_folder_that_changes(tmp_path: Path, checked: Path):
    """A path that names the file *checked* through ``work/hop/../..``, with
    ``hop`` a folder of the test's own, and the change that points ``hop`` at
    a folder two levels down the tree ``away/``, where the same path then
    names a file holding :data:`OTHER`. The change is made once, however often
    it is asked for. Returns the path, ``hop`` and the change."""
    hop = tmp_path / "work" / "hop"
    hop.mkdir(parents=True)
    within = checked.resolve().relative_to(tmp_path.resolve())
    away = tmp_path / "away"
    (away / "a" / "b").mkdir(parents=True)
    _file(away / within, OTHER)

    def change() -> None:
        if not hop.is_symlink():
            hop.rmdir()
            hop.symlink_to(away / "a" / "b", target_is_directory=True)

    return hop / ".." / ".." / within, hop, change


def _install(client, token, project_id, path: Path, title: str = "Trees") -> None:
    """Put a ref with no folder in the dataflow, naming its file by *path*."""
    resp = client.post(
        f"/api/dataflows/{project_id}/datasets/install",
        data=json.dumps({"datasetId": DATASET_ID, "sourceItem": {
            "id": DATASET_ID, "title": title, "origin": "imported", "path": str(path), "format": "csv",
        }}),
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)


def _publish(client, token, project_id) -> Path:
    """Publish the ref's dataset; the folder the Data Catalog keeps it in."""
    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root

    resp = client.post("/api/datasets/publish", data=json.dumps({
        "datasetId": DATASET_ID, "dataflowId": project_id,
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return catalog_root() / resp.get_json()["dirName"]


@pytest.fixture()
def sandbox(monkeypatch):
    """The sandbox, answering every run with nothing; each run's body, in order."""
    bodies: list = []

    def fake_call(method, path, **kwargs):
        bodies.append(json.loads(kwargs["data"]))
        resp = MagicMock()
        resp.json.return_value = {"stdout": "", "stderr": "", "output": {}}
        return resp

    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", fake_call)
    return SimpleNamespace(bodies=bodies)


def _run(client, token, project_id) -> None:
    """Run a node that loads the ref's dataset."""
    resp = client.post("/processPythonCode", data=json.dumps({
        "code": f'    data = curio_load_data("{DATASET_ID}")\n    return data\n',
        "nodeType": "PYTHON_COMPUTATION",
        "dataflowId": project_id,
        "input": {"path": "", "dataType": "str"},
        "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)


def test_a_path_through_a_linked_folder_and_dotdot_is_read_at_its_real_path(app, tmp_path, monkeypatch):
    """The check of a dataset's path gives the real path it found, with no
    link left on it, and not the path as written."""
    from utk_curio.backend.app.datasets.application.paths import PathResolver

    catalog = _catalog(tmp_path, monkeypatch)
    checked = _file(catalog / "kept" / "trees.csv", TREES)
    (catalog / "kept" / "inner").mkdir()
    (tmp_path / "linked").symlink_to(catalog / "kept", target_is_directory=True)
    written = tmp_path / "linked" / "inner" / ".." / "trees.csv"

    read = PathResolver(user=None, registry=None, installed=None)._contained_path(str(written))

    assert read == checked.resolve().as_posix(), read
    assert not any(part.is_symlink() for part in (Path(read), *Path(read).parents)), read


def test_a_download_sends_the_file_its_check_found_when_a_folder_on_its_path_changes(
    client, user_and_token, tmp_path, monkeypatch,
):
    """The download checks the ref's path, and the folder on it changes before
    the file is sent: the download sends the file its check found."""
    from utk_curio.backend.app.datasets import routes

    token = user_and_token[1]
    checked = _file(_catalog(tmp_path, monkeypatch) / "kept" / "trees.csv", TREES)
    written, hop, change = _a_folder_that_changes(tmp_path, checked)
    pid = create_project(client, token, name="A folder that changes")
    _install(client, token, pid, written)

    sent = []
    send_file = routes.send_file

    def send_after_the_change(path_or_file, *args, **kwargs):
        change()
        sent.append(path_or_file)
        return send_file(path_or_file, *args, **kwargs)

    monkeypatch.setattr(routes, "send_file", send_after_the_change)
    resp = client.get(f"/api/datasets/{DATASET_ID}/download?dataflowId={pid}", headers=auth_headers(token))

    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    assert sent and hop.is_symlink(), "the folder on the path did not change before the file was sent"
    assert resp.get_data() == TREES, f"the download sent {sent[0]!s}"


def test_a_publish_copies_the_file_its_check_found_when_a_folder_on_its_path_changes(
    client, user_and_token, tmp_path, monkeypatch,
):
    """Publish checks the ref's path, and the folder on it changes before the
    file is counted (the read ``dataset.count`` of the file the check found)
    and copied: the Data Catalog gets the file the check found, under the
    name the ref's path gives it."""
    from utk_curio.backend.app import reads

    token = user_and_token[1]
    checked = _file(_catalog(tmp_path, monkeypatch) / "kept" / "trees.csv", TREES)
    written, hop, change = _a_folder_that_changes(tmp_path, checked)
    pid = create_project(client, token, name="A folder that changes")
    _install(client, token, pid, written)

    read = reads.read

    def count_after_the_change(kind, files, *args, **kwargs):
        if kind == "dataset.count" and [Path(path).resolve() for path in files] == [checked.resolve()]:
            change()
        return read(kind, files, *args, **kwargs)

    monkeypatch.setattr(reads, "read", count_after_the_change)
    published = _publish(client, token, pid)

    assert hop.is_symlink(), "the folder on the path did not change before the file was copied"
    manifest = json.loads((published / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataFile"] == "data/trees.csv"
    assert (published / manifest["dataFile"]).read_bytes() == TREES


def test_a_run_reads_the_file_its_check_found_when_a_folder_on_its_path_changes(
    client, user_and_token, sandbox, tmp_path, monkeypatch,
):
    """A run hands the sandbox the path its check found, which still names the
    file the check found once the folder on the written path changes."""
    token = user_and_token[1]
    checked = _file(_catalog(tmp_path, monkeypatch) / "kept" / "trees.csv", TREES)
    written, hop, change = _a_folder_that_changes(tmp_path, checked)
    pid = create_project(client, token, name="A folder that changes")
    _install(client, token, pid, written)

    _run(client, token, pid)
    paths = sandbox.bodies[-1]["dataset_paths"]
    change()

    assert set(paths) == {DATASET_ID}, paths
    assert hop.is_symlink()
    assert Path(paths[DATASET_ID]).read_bytes() == TREES, paths


def test_an_editor_reads_the_owners_file_its_check_found_when_a_folder_on_its_path_changes(
    client, db, user_and_token, tmp_path,
):
    """For an editor, a ref of the owner's dataflow whose path leads into the
    folder of a dataset the dataflow lists from her store is read where its
    check found it: the path handed on, which a run and the records beside the
    file are read from, still names that file once the folder on the written
    path changes."""
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.datasets.service import DatasetCatalogService
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.users.models import User

    alice, token = user_and_token
    bob = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(bob)
    db.session.commit()
    pid = create_project(client, token, name="Street trees")
    imported = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(TREES), "trees.csv")},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)
    trees = imported.get_json()
    listed = client.post(
        f"/api/dataflows/{pid}/datasets/install",
        data=json.dumps({"datasetId": trees["id"]}),
        headers=auth_headers(token),
    )
    assert listed.status_code == 200, listed.get_data(as_text=True)
    access.add_editor(alice, pid, "bob")
    written, hop, change = _a_folder_that_changes(tmp_path, Path(trees["path"]))
    InstalledDatasetRepository(alice).mutate_refs(pid, lambda refs: [*refs, {
        "datasetId": DATASET_ID, "title": "Trees by path", "origin": "imported", "path": str(written), "format": "csv",
    }])

    owners = DatasetCatalogService(bob).listed_from_the_owners_store(pid)
    change()

    assert DATASET_ID in owners, sorted(owners)
    assert hop.is_symlink()
    assert Path(owners[DATASET_ID]["path"]).read_bytes() == TREES, owners[DATASET_ID]["path"]


def test_a_path_through_links_is_listed_kept_and_named_as_written(client, user_and_token, tmp_path, monkeypatch):
    """A ref's path goes through a linked folder to a file that is itself a
    link, under another name and suffix. The listing shows the path as
    written and never the real one, the dataflow keeps it as written, the
    download is named by it and its publish keeps the file name it gives,
    while the file's own bytes are what is read. This holds before and after
    reads go to the real path."""
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository

    user, token = user_and_token
    catalog = _catalog(tmp_path, monkeypatch)
    stored = _file(catalog / "kept" / "stored.data", TREES)
    (catalog / "kept" / "shown.csv").symlink_to(stored)
    (catalog / "shown").symlink_to(catalog / "kept", target_is_directory=True)
    written = catalog / "shown" / "shown.csv"
    pid = create_project(client, token, name="Links")
    _install(client, token, pid, written)

    listing = client.get(f"/api/datasets/catalog?dataflowId={pid}", headers=auth_headers(token))
    assert listing.status_code == 200, listing.get_data(as_text=True)[:300]
    item = next(i for i in listing.get_json()["items"] if i["id"] == DATASET_ID)
    assert item["path"] == str(written)
    assert str(stored) not in listing.get_data(as_text=True)
    ref = next(r for r in InstalledDatasetRepository(user).list_refs(pid) if r.get("datasetId") == DATASET_ID)
    assert ref["path"] == str(written)

    download = client.get(f"/api/datasets/{DATASET_ID}/download?dataflowId={pid}", headers=auth_headers(token))
    assert download.status_code == 200, download.get_data(as_text=True)[:300]
    assert download.get_data() == TREES
    assert "Trees.csv" in download.headers["Content-Disposition"], download.headers["Content-Disposition"]

    published = _publish(client, token, pid)
    manifest = json.loads((published / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataFile"] == "data/shown.csv"
    assert (published / manifest["dataFile"]).read_bytes() == TREES


@pytest.mark.parametrize(
    "inside",
    ["state/data/artifacts/x.csv", "state/exec-scratch/users/1/work/x.csv", "state/exec-overlays/users/1/x.csv"],
    ids=["shared_data", "exec_scratch", "exec_overlays"],
)
def test_a_path_into_curios_own_folders_in_the_workspace_data_folder_is_not_read(tmp_path, monkeypatch, inside):
    """With the shared data folder inside the workspace's ``data/``, a
    dataset's path into it, or into either folder beside it, names no file
    the catalog reads; a file of the workspace's own beside them still does."""
    from utk_curio.backend.app.datasets.application.paths import PathResolver

    _catalog(tmp_path, monkeypatch)
    launch = tmp_path / "launch"
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(launch))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(launch / "data" / "state" / "data"))
    workspace_file = _file(launch / "data" / "trees.csv", TREES)
    curios_file = _file(launch / "data" / inside, TREES)
    paths = PathResolver(user=None, registry=None, installed=None)

    assert paths._contained_path(str(workspace_file)) == workspace_file.resolve().as_posix()
    assert paths._contained_path(str(curios_file)) is None


@pytest.mark.parametrize(
    "part",
    [".file-route-probe/x.csv", "outside/x.txt", "data/state/data/artifacts/x.csv"],
    ids=["hidden_folder", "outside_the_data_folder", "shared_data"],
)
def test_a_bundle_whose_part_the_catalog_does_not_read_is_not_available(tmp_path, monkeypatch, part):
    """A ``bundle.json`` at the top of the workspace's ``data/`` lists its
    parts from the folder Curio was started from. Each part it lists is read
    only where a path a dataset names is read: with every part in the
    workspace's ``data/`` the bundle is available, and with one anywhere else,
    or in the shared data folder there, the bundle is not, named as a bundle
    or as a file named ``bundle.json``, and it is not published."""
    from utk_curio.backend.app.datasets.application.paths import PathResolver
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    catalog = _catalog(tmp_path, monkeypatch)
    launch = tmp_path / "launch"
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(launch))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(launch / "data" / "state" / "data"))
    own = {"index": 0, "label": "trees", "format": "csv", "file": "data/parts/00_trees.csv"}
    _file(launch / own["file"], TREES)
    _file(launch / part, TREES)
    bundle = launch / "data" / "bundle.json"
    paths = PathResolver(user=None, registry=None, installed=None)

    bundle.write_text(json.dumps({"version": 1, "parts": [own]}), encoding="utf-8")
    assert paths._resolve_item_path({"format": "bundle", "path": str(bundle)}) == bundle.resolve().as_posix()

    listed = {"index": 1, "label": "x", "format": "csv", "file": part}
    bundle.write_text(json.dumps({"version": 1, "parts": [own, listed]}), encoding="utf-8")
    assert (
        paths._resolve_item_path({"format": "bundle", "path": str(bundle)}),
        paths._resolve_item_path({"format": "json", "path": str(bundle)}),
    ) == (None, None)

    service = DatasetCatalogService(user=None)
    monkeypatch.setattr(service, "get_dataset", lambda *a, **k: {
        "id": "bundle.parts", "title": "Parts", "format": "bundle", "path": str(bundle),
    })
    with pytest.raises(DatasetCatalogError) as refused:
        service.publish_dataset("bundle.parts", {})
    assert refused.value.status == 400
    assert not (catalog / "bundle.parts@1").exists()

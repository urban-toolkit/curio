"""Regression tests for publish_dataset (review findings B2, B5)."""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.datasets.infrastructure import storage as ds_storage
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
from utk_curio.backend.app.datasets.service import DatasetCatalogService


def _bundle_source(tmp_path):
    src = tmp_path / "src" / "computed.x@1"
    (src / "data" / "parts").mkdir(parents=True)
    (src / "data" / "bundle.json").write_text(
        json.dumps({"version": 1, "parts": [{"index": 0, "file": "data/parts/00_array.json"}]}),
        encoding="utf-8",
    )
    (src / "data" / "parts" / "00_array.json").write_text("[1, 2, 3]", encoding="utf-8")
    return src / "data" / "bundle.json"


def test_publish_bundle_copies_parts_subtree(tmp_path, monkeypatch):
    cat_root = tmp_path / "catalog"
    cat_root.mkdir()
    monkeypatch.setattr(ds_storage, "catalog_root", lambda: cat_root)
    # Publish reads a dataset's file only in a folder the catalog reads
    # datasets from, here the catalog's own.
    bundle_json = _bundle_source(cat_root)

    svc = DatasetCatalogService(user=None)
    monkeypatch.setattr(svc, "get_dataset", lambda *a, **k: {
        "id": "computed.x", "title": "Bundle", "format": "bundle",
        "path": bundle_json.as_posix(), "origin": "computed", "producerNodeId": "x",
    })

    svc.publish_dataset("computed.x", {})

    pub = cat_root / "computed.x@1"
    assert (pub / "data" / "bundle.json").is_file()
    # B2: the parts subtree must be copied, not just bundle.json.
    assert (pub / "data" / "parts" / "00_array.json").is_file()


def test_publish_rejects_missing_local_file(tmp_path, monkeypatch):
    cat_root = tmp_path / "catalog"
    cat_root.mkdir()
    monkeypatch.setattr(ds_storage, "catalog_root", lambda: cat_root)

    svc = DatasetCatalogService(user=None)
    monkeypatch.setattr(svc, "get_dataset", lambda *a, **k: {
        "id": "computed.y", "title": "Ghost", "format": "csv",
        "path": "curio://datasets/ghost", "origin": "computed", "producerNodeId": "y",
    })

    # B5: no on-disk file → raise rather than write a manifest pointing at nothing.
    with pytest.raises(DatasetCatalogError):
        svc.publish_dataset("computed.y", {})


def test_publish_persists_producer_lineage_in_hub_manifest(tmp_path, monkeypatch):
    """#170: the committed hub manifest must carry producer/upstream lineage —
    it is the only copy other users and fresh checkouts ever see."""
    cat_root = tmp_path / "catalog"
    cat_root.mkdir()
    monkeypatch.setattr(ds_storage, "catalog_root", lambda: cat_root)
    # In a folder the catalog reads datasets from, as the bundle's above.
    (cat_root / "src").mkdir()
    data_file = cat_root / "src" / "out.csv"
    data_file.write_text("a,b\n1,2\n", encoding="utf-8")

    svc = DatasetCatalogService(user=None)
    monkeypatch.setattr(svc, "get_dataset", lambda *a, **k: {
        "id": "computed.flow-1.n1", "title": "Lineaged", "format": "csv",
        "path": data_file.as_posix(), "origin": "computed",
        "producerNodeId": "n1",
        "producerNodeType": "curio.builtin/python-computation",
        "producerDataflowId": "flow-1",
        "producerDataflowName": "My Flow",
        "upstreamInputs": [{"nodeId": "up1", "nodeType": "DATA_LOADING"}],
    })

    svc.publish_dataset("computed.flow-1.n1", {})

    manifest = json.loads(
        (cat_root / "computed.flow-1.n1@1" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["producerNodeId"] == "n1"
    assert manifest["producerNodeType"] == "curio.builtin/python-computation"
    assert manifest["producerDataflowId"] == "flow-1"
    assert manifest["producerDataflowName"] == "My Flow"
    assert manifest["upstreamInputs"] == [{"nodeId": "up1", "nodeType": "DATA_LOADING"}]


def test_a_published_list_column_installs_as_lists(client, db, user_and_token, tmp_path, monkeypatch):
    """#700: a node output's list column survives publishing. Parquet holds the
    lists as JSON text, and the ``<file>.decode.json`` beside the file names the
    columns to decode. Publish copies it with the file, so another account that
    installs the published dataset loads the column as lists, not as strings."""
    import pandas as pd

    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        auth_headers,
        create_project,
        save_project_with_output,
        store_sandbox_artifact,
        stored_artifact_file,
    )
    from utk_curio.sandbox.util.catalog_helpers import read_dataset

    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "catalog"))
    _alice, token = user_and_token

    # Stored as a node run stores it: the lists encoded in its parquet, and the
    # columns to decode in the artifact's row, which the save writes beside the
    # saved file.
    filename = store_sandbox_artifact(
        pd.DataFrame({"stop": ["Clark", "State"], "routes": [["22", "36"], ["2"]]})
    )
    assert stored_artifact_file(filename).suffix == ".parquet", "the sandbox writer saved no Parquet file"
    project_id = create_project(client, token, name="Routes per stop")
    save_project_with_output(client, token, project_id, filename, node_id="node-routes")

    resp = client.post(
        "/api/datasets/publish",
        data=json.dumps({"datasetId": computed_dataset_id("node-routes", project_id), "dataflowId": project_id}),
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    catalog_id = resp.get_json()["id"]

    # Another account installs the published dataset into one of its dataflows.
    bob = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(bob)
    db.session.flush()
    db.session.add(UserSession(user_id=bob.id, token="bob-token-700"))
    db.session.commit()
    bob_project = create_project(client, "bob-token-700", name="Transit")
    resp = client.post(
        f"/api/dataflows/{bob_project}/datasets/install",
        data=json.dumps({"datasetId": catalog_id}),
        headers=auth_headers("bob-token-700"),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    installed = resp.get_json()

    # Read as ``curio_load_data`` reads it in a node.
    frame = read_dataset(installed["path"], "parquet")
    assert frame["routes"].tolist() == [["22", "36"], ["2"]], (
        f"the installed copy of {catalog_id} at {installed['path']} reads its list "
        f"column as {frame['routes'].tolist()!r}"
    )


def test_catalog_root_env_override(tmp_path, monkeypatch):
    """CURIO_CATALOG_ROOT relocates the hub/publish target for pip/Docker
    deployments where the package dir is read-only/ephemeral (review B10)."""
    from utk_curio.backend.app.datasets.infrastructure import storage as ds_storage

    monkeypatch.delenv("CURIO_CATALOG_ROOT", raising=False)
    default_root = ds_storage.catalog_root()
    assert default_root.name == "datasets"  # unchanged default

    override = tmp_path / "writable_catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(override))
    assert ds_storage.catalog_root() == override.resolve()


def test_a_bundle_publish_copies_only_its_bundle_and_the_parts_it_lists(tmp_path, monkeypatch):
    """A bundle is published as its ``data/bundle.json``, the parts it lists
    under ``data/`` and the files read beside each part, the files an install
    of it keeps; no other file of its folder is copied."""
    cat_root = tmp_path / "catalog"
    cat_root.mkdir()
    monkeypatch.setattr(ds_storage, "catalog_root", lambda: cat_root)
    bundle_json = _bundle_source(cat_root)
    data = bundle_json.parent
    (data / "parts" / "00_array.json.decode.json").write_text("{}", encoding="utf-8")
    (data / "parts" / "01_unlisted.json").write_text("[4]", encoding="utf-8")
    (data / "notes.txt").write_text("not a part", encoding="utf-8")
    (data / "extra").mkdir()
    (data / "extra" / "x.csv").write_text("a\n1\n", encoding="utf-8")

    svc = DatasetCatalogService(user=None)
    monkeypatch.setattr(svc, "get_dataset", lambda *a, **k: {
        "id": "computed.x", "title": "Bundle", "format": "bundle",
        "path": bundle_json.as_posix(), "origin": "computed", "producerNodeId": "x",
    })

    svc.publish_dataset("computed.x", {})

    published = cat_root / "computed.x@1" / "data"
    for listed in ("bundle.json", "parts/00_array.json", "parts/00_array.json.decode.json"):
        assert (published / listed).is_file(), listed
    for unlisted in ("parts/01_unlisted.json", "notes.txt", "extra/x.csv"):
        assert not (published / unlisted).exists(), unlisted


@pytest.mark.parametrize("name", ["data/notes.json", "bundle.json"], ids=["another_name_in_data", "beside_data"])
def test_a_dataset_whose_file_is_not_its_data_bundle_json_is_not_published_as_a_bundle(tmp_path, monkeypatch, name):
    """A dataset of format bundle whose file is not its folder's
    ``data/bundle.json`` is refused, and nothing is written for it."""
    cat_root = tmp_path / "catalog"
    cat_root.mkdir()
    monkeypatch.setattr(ds_storage, "catalog_root", lambda: cat_root)
    source = _bundle_source(cat_root).parent.parent
    file = source / name
    file.write_text(json.dumps({"version": 1, "parts": [{"index": 0, "file": "data/parts/00_array.json"}]}), encoding="utf-8")

    svc = DatasetCatalogService(user=None)
    monkeypatch.setattr(svc, "get_dataset", lambda *a, **k: {
        "id": "computed.y", "title": "Bundle", "format": "bundle",
        "path": file.as_posix(), "origin": "computed", "producerNodeId": "y",
    })

    with pytest.raises(DatasetCatalogError) as refused:
        svc.publish_dataset("computed.y", {})

    assert refused.value.status == 400
    assert not (cat_root / "computed.y@1").exists()


@pytest.mark.parametrize("data_type", ["outputs", "dict"], ids=["named_a_bundle", "named_a_dict"])
def test_a_live_dict_output_is_published_as_its_json_alone(client, user_and_token, tmp_path, monkeypatch, data_type):
    """A live dict output is published as the JSON it holds, as
    ``data/<id>.json``, and nothing else, whatever data type the request names
    for it. Its manifest names that file, as format json with one row."""
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    token = user_and_token[1]
    value = {"zone": "North", "pm25": 12.1}
    art_id = save_to_duckdb(value, node_id="n", session_id=token)
    save_to_duckdb({"zone": "South", "pm25": 9.8}, node_id="m", session_id=token)

    resp = client.post("/api/datasets/publish", data=json.dumps({
        "datasetId": "computed.n", "liveOutputs": [{"node_id": "n", "filename": art_id, "data_type": data_type}],
    }), headers=auth_headers(token))

    assert resp.status_code == 201, resp.get_data(as_text=True)
    data = catalog / f"{resp.get_json()['id']}@1" / "data"
    assert sorted(path.relative_to(data).as_posix() for path in data.rglob("*") if path.is_file()) == [f"{art_id}.json"]
    assert json.loads((data / f"{art_id}.json").read_text(encoding="utf-8")) == value
    manifest = json.loads((data.parent / "manifest.json").read_text(encoding="utf-8"))
    assert (manifest["format"], manifest["dataFile"], manifest["rowCount"]) == ("json", f"data/{art_id}.json", 1)


def test_a_live_table_is_published_with_what_decodes_its_list_and_dict_columns(
    client, db, user_and_token, tmp_path, monkeypatch,
):
    """A live table's list and dict columns are JSON text in its parquet, and
    its row in the store names them. Published from the live output, the
    entry keeps ``data/<id>.parquet.decode.json`` beside its file, so another
    account that installs it loads those columns as lists and dicts."""
    import pandas as pd

    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project
    from utk_curio.sandbox.util.catalog_helpers import read_dataset
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    token = user_and_token[1]
    art_id = save_to_duckdb(
        pd.DataFrame({"stop": ["Clark", "State"], "routes": [["22", "36"], ["2"]], "hours": [{"open": 5}, {"open": 6}]}),
        node_id="n",
        session_id=token,
    )

    resp = client.post("/api/datasets/publish", data=json.dumps({
        "datasetId": "computed.n", "liveOutputs": [{"node_id": "n", "filename": art_id, "data_type": "dataframe"}],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    catalog_id = resp.get_json()["id"]
    data = catalog / f"{catalog_id}@1" / "data"
    published = sorted(path.relative_to(data).as_posix() for path in data.rglob("*") if path.is_file())

    # Another account installs the published dataset into one of its dataflows.
    bob = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(bob)
    db.session.flush()
    db.session.add(UserSession(user_id=bob.id, token="bob-token-live-table"))
    db.session.commit()
    bob_project = create_project(client, "bob-token-live-table", name="Transit")
    resp = client.post(
        f"/api/dataflows/{bob_project}/datasets/install",
        data=json.dumps({"datasetId": catalog_id}),
        headers=auth_headers("bob-token-live-table"),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    # Read as ``curio_load_data`` reads it in a node.
    frame = read_dataset(resp.get_json()["path"], "parquet")

    assert (f"{art_id}.parquet.decode.json" in published, frame["routes"].tolist(), frame["hours"].tolist()) == (
        True, [["22", "36"], ["2"]], [{"open": 5}, {"open": 6}],
    ), f"the entry holds {published}"

"""What an invited editor's runs load on the owner's dataflow.

alice owns a dataflow that lists one dataset of her Data Catalog (the street
trees) and not another (the salaries). bob is an editor she invited, erin was
one until alice took her off the list, and carol was never invited. A run that
names alice's dataflow resolves, for alice and for bob, the datasets the
dataflow lists, from alice's store; with them the shared catalog's datasets and
the runner's own. Nothing else of alice's store is read for anyone but alice:
not a dataset her dataflow does not list, not a file a dataflow's ref names by
a path, and none for erin or carol. An editor reads the owner's dataset and does
not publish it, and an editor's run writes nothing into the editor's store.

The collections the dataflow lists (``curio_load_collection``) load the same
way: for bob, from alice's store, their files where her store keeps them,
beside his own collections and the shared ones; for erin and carol, none of
alice's. bob's canvas reads their files through her dataflow too, as Simple
View and the details show them, and no other media of hers; his agent finds
the file a cell of an output names as his canvas does, through the turn's
dataflow, never through her store.

Names main lacks are imported inside the tests, so the module imports there and
each test fails on its own.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
    auth_headers,
    create_project,
    store_sandbox_artifact,
)

TREES = b"tree,species\n1,elm\n2,oak\n"
SALARIES = b"name,salary\nalice,100\n"
BUS_STOPS = b"stop,routes\nClark,22\n"
LIGHTS = b"light,watts\n1,40\n"
SECRET = b"token\nnot-a-real-secret-for-tests\n"
HUB_ID = "data.test.street-lights"
TOKENS = {"bob": "bob-token-for-tests", "carol": "carol-token-for-tests", "erin": "erin-token-for-tests"}


def _account(db, username: str):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKENS[username]))
    db.session.commit()
    return user


def _import(client, token, name, body):
    resp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(body), name)},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()


def _install(client, token, project_id, dataset_id, source_item=None):
    resp = client.post(
        f"/api/dataflows/{project_id}/datasets/install",
        data=json.dumps({"datasetId": dataset_id, **({"sourceItem": source_item} if source_item else {})}),
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


@pytest.fixture()
def flow(client, db, user_and_token):
    """alice's dataflow, which lists her street trees and not her salaries,
    with bob invited to edit it and erin invited, then taken off."""
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    people = SimpleNamespace(alice=alice, bob=_account(db, "bob"), carol=_account(db, "carol"),
                             erin=_account(db, "erin"))
    pid = create_project(client, alice_token, name="Street trees")
    listed = _import(client, alice_token, "trees.csv", TREES)
    _install(client, alice_token, pid, listed["id"])
    unlisted = _import(client, alice_token, "salaries.csv", SALARIES)
    access.add_editor(alice, pid, "bob")
    access.add_editor(alice, pid, "erin")
    access.remove_editor(alice, pid, people.erin.id)
    return SimpleNamespace(
        pid=pid, listed=listed["id"], unlisted=unlisted, people=people,
        tokens={"alice": alice_token, **TOKENS},
    )


@pytest.fixture()
def sandbox(monkeypatch):
    """The sandbox, answering every run with *reply*; each run's body, in order."""
    bodies: list = []
    state = SimpleNamespace(bodies=bodies, reply={"stdout": "", "stderr": "", "output": {}})

    def fake_call(method, path, **kwargs):
        bodies.append(json.loads(kwargs["data"]))
        resp = MagicMock()
        resp.json.return_value = state.reply
        return resp

    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", fake_call)
    return state


def _run(client, token, project_id, *dataset_ids, **extra):
    """Run a node that loads *dataset_ids* on the dataflow *project_id*."""
    code = "".join(f'    d{i} = curio_load_data("{dataset_id}")\n' for i, dataset_id in enumerate(dataset_ids))
    resp = client.post("/processPythonCode", data=json.dumps({
        "code": code + "    return d0\n",
        "nodeType": "PYTHON_COMPUTATION",
        "dataflowId": project_id,
        "input": {"path": "", "dataType": "str"},
        "saveOutputDataset": False,
        **extra,
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp


def _paths(sandbox) -> dict:
    return sandbox.bodies[-1]["dataset_paths"]


def _hub_dataset(tmp_path, monkeypatch) -> Path:
    """A dataset of the shared catalog, which every account browses; its file."""
    from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest

    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    folder = catalog / f"{HUB_ID}@1"
    (folder / "data").mkdir(parents=True)
    data_file = folder / "data" / "lights.csv"
    data_file.write_bytes(LIGHTS)
    write_manifest(DatasetManifest(
        id=HUB_ID, name="Street lights", version="1.0.0", format="csv", description="",
        publisher="Curio", license="MIT", tags=["lights"], data_file="data/lights.csv", major=1,
    ), folder)
    return data_file


# ---------------------------------------------------------------------------
# Who loads the datasets the dataflow lists
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["alice", "bob", "erin", "carol"],
                         ids=["owner", "editor", "removed-editor", "uninvited"])
def test_a_run_on_the_owners_dataflow_loads_the_dataset_it_lists_for_the_owner_and_an_editor(
    client, flow, sandbox, who,
):
    """alice's run and bob's load the street trees from alice's store, with
    how the sandbox reads them. erin, whom alice took off her editors, and
    carol, never invited, get nothing of alice's store, as before."""
    _run(client, flow.tokens[who], flow.pid, flow.listed)
    paths, formats = _paths(sandbox), sandbox.bodies[-1]["dataset_formats"]
    if who in ("alice", "bob"):
        assert set(paths) == {flow.listed}, f"{who}'s run resolved {paths}"
        assert Path(paths[flow.listed]).read_bytes() == TREES
        assert formats == {flow.listed: {"format": "csv"}}
    else:
        assert paths == {}, f"{who}, who does not edit the dataflow, resolved {paths}"
        assert formats == {}


def test_an_editors_own_dataset_loads_on_the_owners_dataflow_beside_a_shared_one(
    client, flow, sandbox, tmp_path, monkeypatch,
):
    """bob's own bus stops, which his dataset index resolves, and the shared
    catalog's street lights, which only the listing resolves, both load in his
    run on alice's dataflow."""
    hub_file = _hub_dataset(tmp_path, monkeypatch)
    own = _import(client, flow.tokens["bob"], "bus_stops.csv", BUS_STOPS)

    _run(client, flow.tokens["bob"], flow.pid, own["id"], HUB_ID)

    paths = _paths(sandbox)
    assert set(paths) == {own["id"], HUB_ID}, f"bob's run resolved {paths}"
    assert Path(paths[own["id"]]).read_bytes() == BUS_STOPS
    assert Path(paths[HUB_ID]).resolve() == hub_file.resolve()


def test_a_dataset_of_the_owners_catalog_her_dataflow_does_not_list_stays_hers(client, flow, sandbox):
    """bob's run loads the street trees, which alice's dataflow lists, and not
    her salaries, by id or through a ref of the dataflow that names their file
    by its path. His listing of the dataflow lists neither, and he cannot
    preview them. alice still reads both."""
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository

    salaries_file = flow.unlisted["path"]
    # A ref with no folder, which names the salaries' file by its path.
    InstalledDatasetRepository(flow.people.alice).mutate_refs(flow.pid, lambda refs: [*refs, {
        "datasetId": "imported.xby-path", "title": "Salaries by path", "origin": "imported",
        "path": salaries_file, "format": "csv",
    }])
    bob = flow.tokens["bob"]

    _run(client, bob, flow.pid, flow.listed, flow.unlisted["id"], "imported.xby-path")
    paths = _paths(sandbox)
    assert set(paths) == {flow.listed}, f"bob's run resolved {paths}"

    listed = client.get(f"/api/datasets/catalog?dataflowId={flow.pid}", headers=auth_headers(bob))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    items = {item["id"]: item for item in listed.get_json()["items"]}
    assert flow.listed in items and flow.unlisted["id"] not in items
    assert items["imported.xby-path"]["path"] is None
    assert salaries_file not in listed.get_data(as_text=True)
    unlisted = client.get(f"/api/datasets/{flow.unlisted['id']}/preview?dataflowId={flow.pid}",
                          headers=auth_headers(bob))
    assert unlisted.status_code == 404, unlisted.get_data(as_text=True)[:200]
    by_path = client.get(f"/api/datasets/imported.xby-path/preview?dataflowId={flow.pid}", headers=auth_headers(bob))
    assert by_path.status_code == 200 and by_path.get_json()["rows"] == [], by_path.get_data(as_text=True)[:200]

    _run(client, flow.tokens["alice"], flow.pid, flow.unlisted["id"], "imported.xby-path")
    assert set(_paths(sandbox)) == {flow.unlisted["id"], "imported.xby-path"}


def test_an_editor_reads_the_owners_dataset_and_does_not_publish_it(client, flow, sandbox, tmp_path, monkeypatch):
    """bob's run loads the street trees; his Publish of them is refused before
    anything reaches the shared catalog."""
    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    _run(client, flow.tokens["bob"], flow.pid, flow.listed)
    assert set(_paths(sandbox)) == {flow.listed}

    from utk_curio.backend.app.datasets.application.mutations import OWNERS_DATASET_PUBLISH_REFUSAL

    resp = client.post("/api/datasets/publish", data=json.dumps({
        "datasetId": flow.listed, "dataflowId": flow.pid,
    }), headers=auth_headers(flow.tokens["bob"]))
    assert resp.status_code == 403, resp.get_data(as_text=True)
    assert resp.get_json()["error"] == OWNERS_DATASET_PUBLISH_REFUSAL
    assert not (catalog / f"{flow.listed}@1").exists()
    assert not any(TREES == path.read_bytes() for path in catalog.rglob("*") if path.is_file())


@pytest.mark.parametrize(("who", "status"), [("alice", 200), ("bob", 404), ("erin", 404), ("carol", 404)])
def test_only_the_owners_delete_removes_the_dataset_her_dataflow_lists(client, flow, who, status):
    """bob's runs read the street trees from alice's store, and his delete of
    them finds none of his to remove; hers takes them out."""
    resp = client.delete(f"/api/datasets/{flow.listed}", headers=auth_headers(flow.tokens[who]))

    assert resp.status_code == status, resp.get_data(as_text=True)
    hers = client.get("/api/datasets/catalog", headers=auth_headers(flow.tokens["alice"])).get_json()["items"]
    assert (flow.listed in {item["id"] for item in hers}) is (who != "alice")


@pytest.mark.parametrize("node_type", ["PYTHON_COMPUTATION", "curio.builtin/edit-features@1"], ids=["code", "map-editor"])
def test_an_editors_run_of_the_owners_dataflow_saves_nothing_in_the_editors_store(client, flow, sandbox, node_type):
    """A run that saves its output joins the account's Data Catalog and the
    dataflow's runtime journal: alice's does, in her store. bob's run of the
    same node on her dataflow saves neither into his store, as a run that
    names no dataflow. A Map Editor whose Save output the Network Fixer turned
    on for bob is such a node."""
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets
    from utk_curio.backend.app.projects import storage as projects_storage

    artifact = store_sandbox_artifact({"trees": 2})
    sandbox.reply = {"stdout": "", "stderr": "", "output": {"path": artifact, "dataType": "dict"}}
    saving = {"nodeId": "count", "nodeType": node_type, "saveOutputDataset": True}

    owners = _run(client, flow.tokens["alice"], flow.pid, flow.listed, **saving)
    assert (owners.get_json().get("installedDataset") or {}).get("id"), owners.get_json()

    editors = _run(client, flow.tokens["bob"], flow.pid, flow.listed, **saving)
    bob_key = str(flow.people.bob.id)
    assert editors.get_json().get("installedDataset") is None, editors.get_json()
    assert [folder.name for folder in list_user_datasets(bob_key)] == []
    assert not projects_storage.project_dir(bob_key, flow.pid).exists()


# ---------------------------------------------------------------------------
# The collections the dataflow lists
# ---------------------------------------------------------------------------

#: The repository, whose ``datasets/``, ``discovery/`` and ``docs/examples/``
#: the unit tests read.
REPO = Path(__file__).resolve().parents[4]
#: The shipped collection whose index the collections below copy: three noise
#: recordings, kept in a folder of the example storage source.
NOISE = REPO / "datasets" / "data.curio.storage-noise@1"
#: A collection of the shared catalog, which every account reads.
SHARED_COLLECTION = "data.curio.storage-orthos"
#: A service source: the images of a collection added from it are kept in the
#: media folder of the store that holds the collection.
SERVICE = "source.mapillary.imagery@1"


@pytest.fixture()
def shipped_discovery(monkeypatch):
    """The committed Discovery Catalog, pinned as ``test_discovery`` pins it."""
    from utk_curio.backend.app.discovery.infrastructure import storage

    monkeypatch.setenv(storage.ENV_ROOT, str(REPO / "discovery"))


def _a_collection(user, tmp_path, *, source_id: str | None = None) -> str:
    """A collection of *user*'s Data Catalog, added as the Discovery Catalog
    adds one (``StorageAcquire._add_collection``), its index the noise
    recordings'; its id. *source_id* names another source its files are of."""
    import shutil
    import uuid

    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    manifest = json.loads((NOISE / "manifest.json").read_text(encoding="utf-8"))
    source = {"sourceId": source_id} if source_id else {}
    staged = tmp_path / f"index-{uuid.uuid4().hex}.parquet"
    shutil.copyfile(NOISE / "data" / "index.parquet", staged)
    item = DatasetCatalogService(user)._mutations._install_imported_path(
        staged, "index.parquet", "collection", title=manifest["name"],
        discovery_source={**manifest["discoverySource"], **source},
        row_count=manifest["rowCount"], collection={**manifest["collection"], **source},
    )
    return item["id"]


def _load_collections(client, sandbox, token, project_id, *collection_ids) -> dict:
    """Run a node that loads *collection_ids* on the dataflow *project_id*;
    what the sandbox was sent for it."""
    code = "".join(f'    c{i} = curio_load_collection("{c}")\n' for i, c in enumerate(collection_ids))
    resp = client.post("/processPythonCode", data=json.dumps({
        "code": code + "    return c0\n",
        "nodeType": "PYTHON_COMPUTATION",
        "dataflowId": project_id,
        "input": {"path": "", "dataType": "str"},
        "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return sandbox.bodies[-1]


def _rows(body: dict, collection_id: str):
    """The rows a run sent *body* gets from ``curio_load_collection``, built
    by the sandbox's own helper."""
    from utk_curio.sandbox.util.collections import make_collection_helpers

    helpers = make_collection_helpers(
        lambda dataset_id: body["dataset_paths"][dataset_id], body["collections"], body["media_dir"],
    )
    return helpers["curio_load_collection"](collection_id)


def _files(rows) -> list[str]:
    """The rows' paths that name a file this machine holds. A file not here
    has no path: None, or NaN where pandas stores the column as strings."""
    return [path for path in rows["path"] if isinstance(path, str) and Path(path).is_file()]


@pytest.mark.parametrize("source", ["folder", "service"])
def test_an_editors_run_loads_a_collection_the_owners_dataflow_lists(
    client, flow, sandbox, shipped_discovery, tmp_path, source,
):
    """alice adds a collection to her dataflow. bob's run of a node that loads
    it on her dataflow gets its index from her store and its files: a folder's
    where its source keeps them, a service's where alice's store keeps them.
    The node reads them, and what it derives goes to bob's own media folder."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import kept_of

    alice_key, bob_key = str(flow.people.alice.id), str(flow.people.bob.id)
    collection = _a_collection(flow.people.alice, tmp_path, source_id=SERVICE if source == "service" else None)
    _install(client, flow.tokens["alice"], flow.pid, collection)
    if source == "service":
        # Its first recording came down with it, into alice's media folder.
        first = pd.read_parquet(NOISE / "data" / "index.parquet").iloc[0]
        cached = cache_collection.objects_dir(alice_key, collection) / f"{first.file_id}.{first.ext}"
        cached.write_bytes(b"RIFF")

    body = _load_collections(client, sandbox, flow.tokens["bob"], flow.pid, collection)

    assert set(body["collections"]) == {collection}, f"bob's run resolved the collections {body['collections']}"
    rows = _rows(body, collection)
    readable = _files(rows)
    if source == "folder":
        assert len(readable) == len(rows) == 3, list(rows["path"])
    else:
        assert body["collections"][collection]["objects"] == str(
            cache_collection.objects_dir(alice_key, collection, create=False)
        )
        assert readable == [str(cached)], list(rows["path"])
        assert not (media_dirs.media_work_root(bob_key) / "objects" / collection).exists()
    # A run's own folder of bob's media folder (<media>/kept/<name>).
    assert Path(body["media_dir"]).parent.parent == media_dirs.media_work_root(bob_key), body["media_dir"]
    assert kept_of(body["media_dir"]), body["media_dir"]


def test_an_editors_own_collection_and_a_shared_one_load_beside_the_dataflows(
    client, flow, sandbox, shipped_discovery, tmp_path,
):
    """bob's run on alice's dataflow loads, beside the collection her dataflow
    lists, his own collection and the shared catalog's."""
    listed = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, listed)
    own = _a_collection(flow.people.bob, tmp_path)

    body = _load_collections(client, sandbox, flow.tokens["bob"], flow.pid, listed, own, SHARED_COLLECTION)

    loaded = {listed, own, SHARED_COLLECTION}
    assert set(body["collections"]) == loaded, f"bob's run resolved the collections {body['collections']}"
    assert set(body["dataset_paths"]) == loaded, body["dataset_paths"]
    for collection in loaded:
        rows = _rows(body, collection)
        assert len(_files(rows)) == len(rows) > 0, (collection, list(rows["path"]))


def test_a_collection_of_the_owners_her_dataflow_does_not_list_stays_hers(
    client, flow, sandbox, shipped_discovery, tmp_path,
):
    """bob's run loads the collection alice's dataflow lists and not another
    of hers that it does not list: neither its files nor its index. alice's
    run on her dataflow loads both."""
    listed = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, listed)
    unlisted = _a_collection(flow.people.alice, tmp_path)

    bobs = _load_collections(client, sandbox, flow.tokens["bob"], flow.pid, listed, unlisted)
    assert set(bobs["collections"]) == {listed}, f"bob's run resolved the collections {bobs['collections']}"
    assert set(bobs["dataset_paths"]) == {listed}, bobs["dataset_paths"]

    alices = _load_collections(client, sandbox, flow.tokens["alice"], flow.pid, listed, unlisted)
    assert set(alices["collections"]) == {listed, unlisted}, alices["collections"]
    assert set(alices["dataset_paths"]) == {listed, unlisted}, alices["dataset_paths"]


def test_a_watcher_and_an_uninvited_account_get_nothing_from_the_owners_store(
    client, flow, sandbox, shipped_discovery, tmp_path,
):
    """One node on alice's dataflow loads the collection her dataflow lists
    and a collection of the runner's own. bob, her editor, reads both. erin,
    an editor she took off her list and so a watcher, and carol, never
    invited, read their own and nothing of alice's store: neither the
    collection nor its index, as in a run that names no dataflow."""
    listed = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, listed)
    owns = {who: _a_collection(getattr(flow.people, who), tmp_path) for who in ("bob", "erin", "carol")}

    read = {}
    for who, own in owns.items():
        body = _load_collections(client, sandbox, flow.tokens[who], flow.pid, listed, own)
        read[who] = {"collections": sorted(body["collections"]), "indexes": sorted(body["dataset_paths"])}

    assert read == {
        "bob": {"collections": sorted([listed, owns["bob"]]), "indexes": sorted([listed, owns["bob"]])},
        "erin": {"collections": [owns["erin"]], "indexes": [owns["erin"]]},
        "carol": {"collections": [owns["carol"]], "indexes": [owns["carol"]]},
    }


def test_an_editors_solve_runs_the_collection_the_owners_dataflow_lists(
    client, flow, shipped_discovery, tmp_path, monkeypatch,
):
    """Solve checks the code an agent writes in bob's chat by running it on a
    thread of its own (``validation.validate_candidate``). That run gets the
    collection alice's dataflow lists, as bob's Play does."""
    from utk_curio.backend.app.agents.domain import validation
    from utk_curio.backend.app.execution import runner

    listed = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, listed)
    sent: dict = {}

    def run_through_node(*_args, **kwargs):
        sent.update(kwargs)
        return {"ok": False, "order": [], "nodes": {}, "infrastructure": "the sandbox is not asked here"}

    monkeypatch.setattr(runner, "run_through_node", run_through_node)
    bob = flow.people.bob
    spec = {"dataflow": {"nodes": [{"id": "photos", "type": "curio.builtin/data-loading", "content": ""}], "edges": []}}
    validation.validate_candidate(
        str(flow.people.alice.id), flow.pid, spec, "photos",
        f'photos = curio_load_collection("{listed}")\nreturn photos',
        exec_user_key=str(bob.id), acting_user=bob,
    )

    assert set(sent.get("collections") or {}) == {listed}, (
        f"Solve's run of bob's node resolved the collections {sent.get('collections')}"
    )


# ---------------------------------------------------------------------------
# Their files, as an editor's canvas shows them (Simple View, the details)
# ---------------------------------------------------------------------------

def _media(client, token, collection, file_id, *, variant="thumb", dataflow=None, kept=None):
    """A collection's file as the browser asks for it, through *dataflow*;
    *kept* names the folder of the run that derived it, as its row's URLs do."""
    through = f"&dataflowId={dataflow}" if dataflow else ""
    run = f"&kept={kept}" if kept else ""
    return client.get(
        f"/api/datasets/{collection}/media/{file_id}?variant={variant}{through}{run}",
        headers={"Authorization": f"Bearer {token}"},
    )


def _first_recording():
    """The first row of the noise recordings' index, and the file it names."""
    import pandas as pd

    row = pd.read_parquet(NOISE / "data" / "index.parquet").iloc[0]
    return row, REPO / "docs" / "examples" / "data" / "storage" / row.relpath


def test_an_editors_canvas_shows_the_files_of_a_collection_the_owners_dataflow_lists(
    client, flow, shipped_discovery, tmp_path,
):
    """bob's canvas reads, through alice's dataflow, the files of a collection
    it lists: a recording's thumbnail for its Simple View card, the recording
    itself, the signed link its Play asks for, and the collection's status in
    its details. Without the dataflow it reads none of them, as before."""
    collection = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, collection)
    row, _recording = _first_recording()
    bob = flow.tokens["bob"]

    thumb = _media(client, bob, collection, row.file_id, dataflow=flow.pid)
    assert thumb.status_code == 200 and thumb.mimetype == "image/jpeg", thumb.get_data(as_text=True)[:300]
    original = _media(client, bob, collection, row.file_id, variant="original", dataflow=flow.pid)
    assert original.status_code == 200 and original.mimetype == "audio/wav", original.get_data(as_text=True)[:300]
    link = client.post(
        f"/api/datasets/{collection}/media/{row.file_id}/link?dataflowId={flow.pid}", headers=auth_headers(bob),
    )
    assert link.status_code == 200, link.get_data(as_text=True)
    played = client.get(link.get_json()["url"])
    assert played.status_code == 200 and played.mimetype == "audio/wav", played.get_data(as_text=True)[:300]
    status = client.get(f"/api/discovery/collections/{collection}?dataflowId={flow.pid}", headers=auth_headers(bob))
    assert status.status_code == 200, status.get_data(as_text=True)
    assert status.get_json()["fileCount"] == 3 and len(status.get_json()["samples"]) == 3

    assert _media(client, bob, collection, row.file_id).status_code == 404


def test_an_editors_canvas_reads_a_rows_file_through_the_dataflow_the_canvas_names_after_the_rows_own(
    client, flow, shipped_discovery, tmp_path,
):
    """A row's URL that names a dataflow, read by bob's canvas, which names
    its own after it, alice's, is read through the canvas's: it reads the
    file of a collection alice's dataflow lists, and a row naming alice's
    dataflow does not read it for a canvas that names another."""
    collection = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, collection)
    row, _recording = _first_recording()
    bob = flow.tokens["bob"]
    file_url = f"/api/datasets/{collection}/media/{row.file_id}?variant=thumb"

    the_canvases = client.get(f"{file_url}&dataflowId=another-dataflow&dataflowId={flow.pid}",
                              headers=auth_headers(bob))
    the_rows = client.get(f"{file_url}&dataflowId={flow.pid}&dataflowId=another-dataflow",
                          headers=auth_headers(bob))

    assert the_canvases.status_code == 200 and the_canvases.mimetype == "image/jpeg", (
        the_canvases.get_data(as_text=True)[:300]
    )
    assert the_rows.status_code == 404, the_rows.get_data(as_text=True)[:300]


def test_an_editors_canvas_reads_no_other_media_of_the_owners(client, flow, shipped_discovery, tmp_path):
    """A service's collection keeps its files in the media folder of the store
    that holds it. Through alice's dataflow, bob reads those of the collection
    it lists, from her folder, and nothing else of her media: not a collection
    of hers the dataflow does not list, not a clip her own run derived, which
    his runs did not and none of her dataflow's saved outputs names. A clip
    he derived from it, in his own run's folder, he reads. carol, never
    invited, reads none of it."""
    import shutil

    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.util.collections import derived_relpath

    alice_key, bob_key = str(flow.people.alice.id), str(flow.people.bob.id)
    listed = _a_collection(flow.people.alice, tmp_path, source_id=SERVICE)
    _install(client, flow.tokens["alice"], flow.pid, listed)
    unlisted = _a_collection(flow.people.alice, tmp_path, source_id=SERVICE)
    row, recording = _first_recording()
    # Its recordings came down with each collection, into alice's media folder.
    for collection in (listed, unlisted):
        shutil.copyfile(recording, cache_collection.objects_dir(alice_key, collection) / f"{row.file_id}.wav")
    clip = f"{row.file_id}@1000"
    alices_run = media_dirs.kept_media_name(new_session_id())
    alices_clip = media_dirs.derived_root(alice_key, kept=alices_run) / derived_relpath(
        "clips", listed, row.file_id, 1000, "wav",
    )
    alices_clip.parent.mkdir(parents=True)
    shutil.copyfile(recording, alices_clip)
    bob = flow.tokens["bob"]

    served = _media(client, bob, listed, row.file_id, variant="original", dataflow=flow.pid)
    assert served.status_code == 200 and served.mimetype == "audio/wav", served.get_data(as_text=True)[:300]
    assert _media(client, bob, unlisted, row.file_id, variant="original", dataflow=flow.pid).status_code == 404
    assert _media(client, bob, listed, clip, variant="original", dataflow=flow.pid, kept=alices_run).status_code == 404
    bobs_run = media_dirs.kept_media_name(new_session_id())
    bobs_clip = media_dirs.derived_root(bob_key, kept=bobs_run) / derived_relpath(
        "clips", listed, row.file_id, 1000, "wav",
    )
    bobs_clip.parent.mkdir(parents=True)
    shutil.copyfile(recording, bobs_clip)
    assert _media(client, bob, listed, clip, variant="original", dataflow=flow.pid, kept=bobs_run).status_code == 200
    carol = flow.tokens["carol"]
    assert _media(client, carol, listed, row.file_id, variant="original", dataflow=flow.pid).status_code == 404


# ---------------------------------------------------------------------------
# Their files, as an agent finds the file a cell of an output names
# ---------------------------------------------------------------------------

def _a_picture(path: Path) -> None:
    """A small PNG at *path*, as a node that draws a picture of a recording
    writes one where ``curio_derived_file`` puts it."""
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 24), (30, 120, 200)).save(path, "PNG")


def test_an_editors_agent_finds_no_picture_of_the_owners_unsaved_results_as_his_canvas_finds_none(
    client, flow, shipped_discovery, tmp_path,
):
    """alice's own run drew a picture of a recording of the collection her
    dataflow lists, in its run's folder, which none of her saved outputs
    records. A cell of bob's naming that picture and that folder names no
    file for bob's agent on her dataflow, as his canvas answers 404 for it,
    though a reader built with her store, the store a read tool is handed in
    his turn, finds it there. alice's agent finds it, and bob's agent finds
    the picture his own run drew, as his canvas shows it."""
    from utk_curio.backend.app.agents.application import cell_files
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.discovery.service import DiscoveryService
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.util.collections import derived_id, derived_relpath, derived_type, media_url

    alice_key, bob_key = str(flow.people.alice.id), str(flow.people.bob.id)
    listed = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, listed)
    row, _recording = _first_recording()
    folder, ext, kind, suffix = derived_type(row["kind"], "png")
    picture = derived_id(row.file_id, 1000, suffix=suffix)
    where = derived_relpath(folder, listed, row.file_id, 1000, ext)
    alices_run = media_dirs.kept_media_name(new_session_id())
    _a_picture(media_dirs.derived_root(alice_key, kept=alices_run) / where)
    cell = media_url(listed, picture, kept=alices_run)
    bob = flow.tokens["bob"]

    canvas = _media(client, bob, listed, picture, variant="original", dataflow=flow.pid, kept=alices_run)
    bobs = cell_files.file_of_cell(flow.people.bob, flow.pid, cell)
    assert canvas.status_code == 404, canvas.get_data(as_text=True)[:300]
    assert isinstance(bobs, cell_files.CellRefused) and bobs.status == canvas.status_code, bobs
    owners_store = DiscoveryService(alice_key, user=flow.people.bob, dataflow_id=flow.pid)
    assert media.locate(owners_store, listed, picture, kept=alices_run, to_draw=True).held[0] == alice_key

    alices = cell_files.file_of_cell(flow.people.alice, flow.pid, cell)
    assert isinstance(alices, cell_files.CellFile), alices
    assert (alices.kind, alices.found.held[0]) == (kind, alice_key)

    bobs_run = media_dirs.kept_media_name(new_session_id())
    _a_picture(media_dirs.derived_root(bob_key, kept=bobs_run) / where)
    own = cell_files.file_of_cell(flow.people.bob, flow.pid, media_url(listed, picture, kept=bobs_run))
    assert isinstance(own, cell_files.CellFile), own
    assert (own.kind, own.found.held[0]) == (kind, bob_key)
    shown = _media(client, bob, listed, picture, variant="original", dataflow=flow.pid, kept=bobs_run)
    assert shown.status_code == 200, shown.get_data(as_text=True)[:300]


def test_an_agents_cell_is_read_through_the_turns_dataflow_as_the_kind_its_collections_index_gives(
    client, flow, shipped_discovery, tmp_path,
):
    """A row of bob's names a recording of the collection alice's dataflow
    lists, with a dataflow and a kind of its own. On her dataflow, bob's agent
    finds the recording through her dataflow, whatever the link names, as the
    kind the collection's index gives, whatever the row says. On a turn of
    another dataflow, a link naming hers finds nothing, as his canvas finds
    nothing there."""
    from utk_curio.backend.app.agents.application import cell_files
    from utk_curio.sandbox.util.collections import media_url

    listed = _a_collection(flow.people.alice, tmp_path)
    _install(client, flow.tokens["alice"], flow.pid, listed)
    row, _recording = _first_recording()
    bobs_row = {
        "thumbnail": f"{media_url(listed, row.file_id)}&dataflowId=another-dataflow",
        "kind": "image",
        "dataflowId": "another-dataflow",
    }

    found = cell_files.file_of_cell(flow.people.bob, flow.pid, bobs_row["thumbnail"])

    assert isinstance(found, cell_files.CellFile), found
    assert (found.kind, found.service.dataflow_id) == (row["kind"], flow.pid) and row["kind"] != bobs_row["kind"]
    elsewhere = cell_files.file_of_cell(
        flow.people.bob, "another-dataflow", f"{media_url(listed, row.file_id)}&dataflowId={flow.pid}",
    )
    canvas = _media(client, flow.tokens["bob"], listed, row.file_id, dataflow="another-dataflow")
    assert canvas.status_code == 404, canvas.get_data(as_text=True)[:300]
    assert isinstance(elsewhere, cell_files.CellRefused) and elsewhere.status == canvas.status_code, elsewhere


# ---------------------------------------------------------------------------
# Also here: a dataflow's ref that names a file by its path
# ---------------------------------------------------------------------------

def test_a_ref_naming_a_file_outside_the_data_catalog_is_neither_listed_nor_published(
    client, user_and_token, sandbox, tmp_path, monkeypatch,
):
    """A dataflow's ref with no folder names its file by the path its spec
    carries, which a request may have written (here Add to project's item).
    Publishing it copied that file, wherever it was, into the shared catalog,
    where any account could download it. The file stays where it is: not
    published, not listed, not read by a run."""
    _, token = user_and_token
    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    secret = tmp_path / "outside" / "secret.csv"
    secret.parent.mkdir()
    secret.write_bytes(SECRET)
    pid = create_project(client, token, name="Outside")
    _install(client, token, pid, "imported.xoutside", source_item={
        "id": "imported.xoutside", "title": "Outside", "origin": "imported", "path": str(secret), "format": "csv",
    })

    resp = client.post("/api/datasets/publish", data=json.dumps({
        "datasetId": "imported.xoutside", "dataflowId": pid,
    }), headers=auth_headers(token))
    assert resp.status_code == 400, resp.get_data(as_text=True)
    assert not any(SECRET == path.read_bytes() for path in catalog.rglob("*") if path.is_file())

    listed = client.get(f"/api/datasets/catalog?dataflowId={pid}", headers=auth_headers(token))
    item = next(i for i in listed.get_json()["items"] if i["id"] == "imported.xoutside")
    assert item["path"] is None
    assert str(secret) not in listed.get_data(as_text=True)

    _run(client, token, pid, "imported.xoutside")
    assert _paths(sandbox) == {}

"""A dataset's derived files come with each copy of it into another account.

A computed dataset's rows name files a node derived from a collection's files
in its run's own folder (``&kept=<name>``), and the collection they came from
by its id, which a collection added from the Discovery Catalog holds in one
account alone. The stand-in node here, Draw, draws an overlay of one photo in
the colour its code names and returns the row it derived, as
``test_derived_files_per_run`` does, made in its run's session.

- alice publishes Draw's saved output, made from a collection she added from
  the Discovery Catalog; bob adds it to a dataflow of his: his canvas reads
  the overlay and the collection's photo, and carol, who holds neither, reads
  neither;
- bob's copy goes on reading them after alice runs Draw again, unpublishes it
  and deletes her dataset, and one added after alice's own files went reads
  them too;
- the sweep keeps bob's copy's files while the copy records them, and once
  alice unpublishes, bob's delete of his copy takes them;
- publishing again leaves only the new output in the shared catalog;
- a node of bob's reading a row's ``path`` opens his copy of the file;
- the collection bob gets lists only the photos the published rows name;
- carol, invited to edit bob's dataflow, reads its files through it;
- a hosted guest's add reads them too, and they stay when the server starts,
  as every guest's add of a shared catalog dataset does;
- Save a copy into another account points each row's ``path`` at the copy's
  file, and leaves the source account's dataset as it was; it holds the
  install lock of the collection it brings, and where carry would bring one
  it does not hold each time it tries, it says to try again and keeps none
  of it;
- alice's Apply of bob's request for his own computed dataset shows her its
  overlay;
- where the disk has no room for the files, a publish, Save a copy, an
  Apply and an add each say so, and leave no entry, dataset or run's folder
  of theirs, a publish again keeping the last one's as it was; so does a
  publish with no room for its data file, and an Apply with no room for the
  dataset's folder, naming no folder of the server;
- each action that copies a dataset's files, a publish, a publish again, an
  add, an Apply of a folder and of a collection, Save a copy into its own
  account and into another, a Duplicate, an unpublish, the open of a
  dataflow that lists a dataset of the shared catalog, a new dataflow that
  gets the datasets in all the account's projects, an add of all the layers
  of a group, an Apply of a shared catalog's dataset, and an Add to all
  projects, where the receiving store has
  no room at its lowest write, answers with its status, in words that end
  with the reason and name no path, and keeps nothing of itself, and so do a
  publish, an Apply of a folder and Save a copy into another account whose
  runs' folders alone find no room, and that Save a copy for a dataset, a
  collection's cached files or a result of the dataflow it copies; the
  owner's save of an invited editor's result keeps its table then, and says
  the same;
- an add of all the layers of a group whose second layer finds no room
  leaves the first layer's folder the store held, its manifest cut short, as
  it was; and an add of the first layer alone that starts while the group's
  add copies, to another dataflow of the account or by another hosted guest,
  answers 200 and lists the layer, which the store holds whole, while the
  group's add lists neither; a second add of the group that starts then, to
  another dataflow, answers 200 and lists both layers, which the store holds
  whole, looking the first up again where it found its folder gone;
- an add of all the layers of a group whose write of the dataflow's list
  then finds no room, or meets an input or output error, answers 503 in
  words that name the group, say why, and say its layers are in the store
  but not yet listed; the store keeps both copies whole, and the add again
  lists both, from those copies; one whose write of the dataflow's row, its
  updated date, SQLite then refuses for no room answers 503 in words that
  say the group's layers are listed, and the dataflow lists both;
- an owner's Apply that finds no room for what a dataset's rows need, while
  her Apply of the same dataset to another dataflow of hers starts, answers
  503, and the second answers 200 and lists the dataset, which her store
  holds whole, with its index row;
- an owner's Apply whose dataflow finds no room to list the dataset once its
  folder is copied answers 503, in words that say it is in her store but not
  yet listed, and her store keeps the copy whole, with its index row,
  unlisted; her Apply again answers 200 and lists it, from that copy and that
  row; one whose dataflow lists the dataset and whose updated date SQLite
  then refuses for no room answers 503 in words that say it is listed and
  why the date was not written, and its request leaves her review as an
  Apply that lands leaves it;
- an open whose copy of a dataset cut short in the store cannot be removed
  says why that dataset did not come;
- unpublishing leaves the publisher's newer output in her store as it is.

Names main lacks are imported inside the tests, so the module imports there
and each test fails on its own.
"""
from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support import folder_links
from utk_curio.backend.tests._support.result_copies import copied_here
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project

CODE = "curio.builtin/python-computation"
#: The committed street survey, which every account's Data Catalog holds.
SURVEY = "data.curio.storage-survey"
#: The Discovery Catalog's folder source of the repo, whose survey alice adds.
EXAMPLE = "source.curio.example-storage@1"
COLOURS = {"red": (200, 30, 30), "blue": (30, 30, 200)}
TOKENS = {"bob": "bob-token-for-published-files", "carol": "carol-token-for-published-files"}
#: Two hosted guests' sign-ins to the shared guest account.
GUESTS = ("hosted-guest-for-published-files-a", "hosted-guest-for-published-files-b")
REPO = Path(__file__).resolve().parents[4]


class _Reply:
    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        yield json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass


def _png(colour) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), colour).save(buffer, "PNG")
    return buffer.getvalue()


def _account(db, username: str, sign_in: str | None = None):
    """An account named *username*, signed in as *sign_in*, by default as
    :data:`TOKENS` names it."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=sign_in or TOKENS[username]))
    db.session.commit()
    return user


@pytest.fixture()
def people(db, user_and_token, tmp_path, monkeypatch):
    """alice, bob and carol, and a shared Data Catalog of the test's own,
    which holds the committed street survey as the shipped one does."""
    import shutil

    catalog = tmp_path / "catalog"
    shutil.copytree(REPO / "datasets" / f"{SURVEY}@1", catalog / f"{SURVEY}@1")
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    alice, alice_token = user_and_token
    return SimpleNamespace(
        alice=alice, bob=_account(db, "bob"), carol=_account(db, "carol"),
        tokens={"alice": alice_token, **TOKENS}, catalog=catalog,
    )


@pytest.fixture()
def draw(monkeypatch, client, people):
    """The sandbox as Draw's runs meet it: a run draws the photo *source*
    names, ``(collection id, file id)``, the committed street survey's first
    photo unless a test names another, in the colour its code names, where
    ``curio_derived_file`` says in the media folder the backend sent, and
    answers the row it derived as a table the store holds, made in the run's
    session. Each row, in order."""
    import pandas as pd

    from utk_curio.backend.app.discovery.infrastructure import storage as discovery_storage
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import kept
    from utk_curio.sandbox.util.collections import make_collection_helpers
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    monkeypatch.setenv(discovery_storage.ENV_ROOT, str(REPO / "discovery"))
    item = client.get(f"/api/datasets/{SURVEY}", headers=auth_headers(people.tokens["alice"]))
    assert item.status_code == 200, item.get_data(as_text=True)
    index = pd.read_parquet(item.get_json()["path"])
    state = SimpleNamespace(source=(SURVEY, index[index["kind"] == "image"]["file_id"].tolist()[0]), rows=[], made={})

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        colour = body["code"].split("# colour ", 1)[1].split("\n", 1)[0].strip()
        derive = make_collection_helpers(None, {}, body.get("media_dir"))["curio_derived_file"]
        row = derive(*state.source, 0, "png", kind="image")
        Path(row["path"]).write_bytes(_png(COLOURS[colour]))
        state.rows.append(row)
        made = save_to_duckdb(pd.DataFrame([{"colour": colour, **row}]), node_id="draw", session_id=body["session_id"])
        state.made[body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": "dataframe"}})

    def sessions(method, path, **kwargs):
        if path.endswith("/copy"):
            return _Reply(copied_here(kwargs["data"]))
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state.made.get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    return state


def _photos(client, token) -> tuple:
    """The Example storage source's survey, added from the Discovery Catalog:
    a collection under an id of this account's alone. Its id, its first
    photo's id, and its index."""
    from utk_curio.backend.tests.test_discovery.test_storage_media import collection

    dataset, index = collection(client, auth_headers(token), "survey", source=EXAMPLE)
    return dataset["id"], index[index["kind"] == "image"]["file_id"].iloc[0], index


def _draw(client, draw, token, project_id, colour, *, saved=True) -> dict:
    """A Play of Draw in *colour* on the dataflow *project_id*, its output
    *saved* to the Data Catalog or not: the row it derived."""
    body = {
        "code": f"    # node draw\n    # colour {colour}\n    return input_0\n",
        "nodeType": CODE, "nodeId": "draw", "dataflowId": project_id,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": saved,
    }
    resp = client.post("/processPythonCode", data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["output"].get("path"), resp.get_json()
    return draw.rows[-1]


def _first_save(client, draw, token, name: str) -> tuple:
    """A dataflow made by its first save, of Draw's red output from a play of
    the canvas before it was saved, as the canvas saves one: its id and the
    row the play derived."""
    body = {
        "code": "    # node draw\n    # colour red\n    return input_0\n",
        "nodeType": CODE, "nodeId": "draw", "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
    }
    resp = client.post("/processPythonCode", data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    artifact = resp.get_json()["output"]["path"]
    resp = client.post("/api/projects", data=json.dumps({
        "name": name,
        "spec": {"dataflow": {"name": name, "nodes": [{"id": "draw", "type": CODE}], "edges": []}},
        "outputs": [{"node_id": "draw", "filename": artifact, "data_type": "dataframe"}],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"], draw.rows[-1]


def _computed(project_id: str) -> str:
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    return computed_dataset_id("draw", project_id)


def _publish(client, token, project_id) -> str:
    """Publish Draw's saved output of *project_id*; the shared catalog's id."""
    resp = client.post("/api/datasets/publish", data=json.dumps(
        {"datasetId": _computed(project_id), "dataflowId": project_id},
    ), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _add(client, token, project_id, dataset_id) -> dict:
    """Add the shared catalog's *dataset_id* to the dataflow *project_id*."""
    resp = client.post(f"/api/dataflows/{project_id}/datasets/install",
                       data=json.dumps({"datasetId": dataset_id}), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _read(client, token, url):
    return client.get(url, headers={"Authorization": f"Bearer {token}"})


def _reads(client, token, url, colour) -> bool:
    read = _read(client, token, url)
    return (read.status_code, read.data == _png(COLOURS[colour])) == (200, True)


def _key(user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def _rows(data_path) -> list:
    from utk_curio.sandbox.util.catalog_helpers import read_dataset

    return read_dataset(str(data_path), "parquet").to_dict("records")


def _published_by_alice(client, people, draw) -> SimpleNamespace:
    """alice's dataflow of Draw on the survey she added from the Discovery
    Catalog, its red overlay saved and published: the collection's id, the
    photo's, the row, the dataflow's id and the published id."""
    collection_id, photo, index = _photos(client, people.tokens["alice"])
    draw.source = (collection_id, photo)
    project_id = create_project(client, people.tokens["alice"], name="Street overlays")
    row = _draw(client, draw, people.tokens["alice"], project_id, "red")
    assert row["dataset_id"] == collection_id, row
    return SimpleNamespace(collection=collection_id, photo=photo, index=index, row=row, project=project_id,
                           published=_publish(client, people.tokens["alice"], project_id))


def _added_by_bob(client, people, published: str) -> dict:
    """bob adds the published dataset to a dataflow of his: the copy, and
    the dataflow's id as ``project``."""
    project_id = create_project(client, people.tokens["bob"], name="Bob's street")
    return {**_add(client, people.tokens["bob"], project_id, published), "project": project_id}


# -- An account that adds a published dataset reads what its rows name ----------

def test_an_account_that_adds_a_published_dataset_reads_its_frames_and_its_collections_files(
    client, people, draw,
):
    """bob adds alice's published overlay. His canvas reads the overlay her
    node drew, and the photo of her collection it was drawn from, which his
    own Data Catalog never held. carol, who added nothing, reads neither."""
    alice = _published_by_alice(client, people, draw)
    _added_by_bob(client, people, alice.published)
    photo = f"/api/datasets/{alice.collection}/media/{alice.photo}?variant=thumb"

    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), (
        f"bob's copy reads no overlay: {_read(client, people.tokens['bob'], alice.row['image_url']).status_code}"
    )
    shown = _read(client, people.tokens["bob"], photo)
    assert shown.status_code == 200, f"bob's copy reads no photo of alice's collection: {shown.status_code}"
    assert _read(client, people.tokens["carol"], alice.row["image_url"]).status_code == 404
    assert _read(client, people.tokens["carol"], photo).status_code == 404


def test_the_copy_reads_its_files_after_the_publisher_runs_again_unpublishes_and_deletes(client, people, draw):
    """bob's copy goes on reading alice's red overlay after she draws Draw
    blue, unpublishes her dataset and deletes it."""
    alice = _published_by_alice(client, people, draw)
    _added_by_bob(client, people, alice.published)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), "bob's copy reads no overlay"

    _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    resp = client.delete(f"/api/datasets/publish/{alice.published}", headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    resp = client.delete(f"/api/datasets/{_computed(alice.project)}", headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)

    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), (
        "bob's copy lost its overlay with alice's run, unpublish and delete"
    )


def test_a_published_dataset_keeps_its_files_once_its_publishers_go(client, people, draw):
    """alice draws Draw blue after publishing her red overlay, and a week
    on her red file goes: no output of hers names it. bob adds the published
    dataset after that and reads the red overlay all the same: the published
    dataset holds its files for as long as it is published."""
    from datetime import timedelta

    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    alice = _published_by_alice(client, people, draw)
    _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    kept.prune(now=naive_utc_now() + timedelta(days=8))
    kept.sweep_kept_media(now=time.time() + 8 * 24 * 3600)
    assert not Path(alice.row["path"]).exists(), "alice's red overlay stayed a week after her dataset moved on"

    _added_by_bob(client, people, alice.published)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), (
        f"a later add reads no overlay: {_read(client, people.tokens['bob'], alice.row['image_url']).status_code}"
    )


def test_the_sweep_keeps_the_copys_files_while_the_copy_records_them(client, people, draw):
    """The sweep keeps bob's copy's files past a week, once alice drew
    again and no kept output names them, since his copy records them, and
    takes them once no dataset of his does."""
    import shutil
    from datetime import timedelta

    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    alice = _published_by_alice(client, people, draw)
    copy = _added_by_bob(client, people, alice.published)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), "bob's copy reads no overlay"
    _draw(client, draw, people.tokens["alice"], alice.project, "blue")

    a_week_on = time.time() + 8 * 24 * 3600
    kept.prune(now=naive_utc_now() + timedelta(days=8))
    kept.sweep_kept_media(now=a_week_on)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), "the sweep took bob's copy's overlay"

    shutil.rmtree(Path(copy["path"]).parents[1])
    kept.sweep_kept_media(now=a_week_on)
    assert _read(client, people.tokens["bob"], alice.row["image_url"]).status_code == 404, (
        "bob's overlay outlived the copy that named it"
    )


def test_a_node_of_the_adding_account_reads_its_own_copy_of_each_file(client, people, draw):
    """A node of bob's reading the copy's rows opens each row's ``path``: it
    names bob's copy of the overlay, in his own media folder, not alice's."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    alice = _published_by_alice(client, people, draw)
    copy = _added_by_bob(client, people, alice.published)
    (row,) = _rows(copy["path"])

    path = Path(row["path"])
    assert path.is_relative_to(media_dirs.media_work_root(_key(people.bob))), (
        f"bob's copy's row names {path}, outside his media folder"
    )
    assert path.read_bytes() == _png(COLOURS["red"])


def test_the_collection_an_adding_account_gets_lists_only_the_photos_the_rows_name(client, people, draw):
    """bob gets alice's collection under its own id, so the rows' links name
    a collection he holds, with only the photo her published rows name: not
    the rest of what she added from the Discovery Catalog."""
    import pandas as pd

    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    alice = _published_by_alice(client, people, draw)
    assert len(alice.index) > 1, "the survey holds one file: nothing is left out"
    _added_by_bob(client, people, alice.published)

    folder = dataset_dir(_key(people.bob), f"{alice.collection}@1")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8")) if folder.is_dir() else {}
    assert manifest.get("format") == "collection", f"bob holds no collection {alice.collection}"
    index = pd.read_parquet(folder / manifest["dataFile"])
    assert index["file_id"].tolist() == [alice.photo]


def test_an_accounts_own_add_of_the_resource_gets_every_file_beside_the_carried_part(client, people, draw):
    """bob holds alice's collection as her published rows carried it, with
    the one photo they name. His own add of the same resource from the
    Discovery Catalog is a collection of its own, with every file: the
    carried one is a part of the resource, which no add takes for the
    whole. It guards what this PR adds: main carries no collection."""
    alice = _published_by_alice(client, people, draw)
    _added_by_bob(client, people, alice.published)

    collection_id, _photo, index = _photos(client, people.tokens["bob"])
    assert collection_id != alice.collection, "bob's own add answered with the carried part of the resource"
    assert sorted(index["file_id"]) == sorted(alice.index["file_id"])


def test_the_copys_delete_takes_its_files_once_the_publisher_unpublishes(client, people, draw):
    """While alice's dataset is published, bob's copy is a copy of the shared
    catalog's, which the Data Catalog never offers to delete. Once she
    unpublishes it, bob's delete takes his copy, and its files go once no
    kept output names them, a week after she drew again."""
    from datetime import timedelta

    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now

    alice = _published_by_alice(client, people, draw)
    copy = _added_by_bob(client, people, alice.published)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), "bob's copy reads no overlay"
    resp = client.delete(f"/api/datasets/publish/{alice.published}", headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)

    resp = client.delete(f"/api/datasets/{copy['id']}", headers=auth_headers(people.tokens["bob"]))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    kept.prune(now=naive_utc_now() + timedelta(days=8))
    kept.sweep_kept_media(now=time.time() + 8 * 24 * 3600)
    assert _read(client, people.tokens["bob"], alice.row["image_url"]).status_code == 404, (
        "bob's overlay outlived his deleted copy"
    )


def test_publishing_again_leaves_only_the_new_output_in_the_shared_catalog(client, people, draw):
    """alice publishes her red overlay, draws Draw blue and publishes again:
    the shared catalog holds the blue output alone, not the red one's file
    and records beside it, and bob, adding it after, reads the blue overlay."""
    alice = _published_by_alice(client, people, draw)
    blue = _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    assert _publish(client, people.tokens["alice"], alice.project) == alice.published

    entry = people.catalog / f"{alice.published}@1"
    data_file = Path(json.loads((entry / "manifest.json").read_text(encoding="utf-8"))["dataFile"]).name
    left = sorted(path.name for path in (entry / "data").iterdir() if not path.name.startswith(data_file))
    assert left == [], f"publishing again left the earlier output's files in the shared catalog: {left}"
    _added_by_bob(client, people, alice.published)
    assert _reads(client, people.tokens["bob"], blue["image_url"], "blue"), "bob's later copy reads no blue overlay"


def test_an_editor_of_the_adding_accounts_dataflow_reads_its_files_through_it(client, people, draw):
    """bob adds alice's published overlay to his dataflow and invites carol
    to edit it. Her canvas reads the overlay and the collection's photo
    through his dataflow, as his does."""
    from utk_curio.backend.app.projects import access

    alice = _published_by_alice(client, people, draw)
    copy = _added_by_bob(client, people, alice.published)
    access.add_editor(people.bob, copy["project"], "carol")
    through = f"&dataflowId={copy['project']}"
    photo = f"/api/datasets/{alice.collection}/media/{alice.photo}?variant=thumb{through}"

    assert _reads(client, people.tokens["carol"], f"{alice.row['image_url']}{through}", "red"), (
        "carol reads no overlay of bob's copy: "
        f"{_read(client, people.tokens['carol'], alice.row['image_url'] + through).status_code}"
    )
    shown = _read(client, people.tokens["carol"], photo)
    assert shown.status_code == 200, f"carol reads no photo of bob's copy's collection: {shown.status_code}"


def test_a_hosted_guests_add_reads_its_files_and_keeps_them_when_the_server_starts(
    client, db, people, draw, monkeypatch,
):
    """A hosted guest adds alice's published overlay to an example of the
    shared guest account, and their canvas reads the overlay and the photo of
    her collection. A guest's add of a shared catalog dataset is the
    account's, which every guest reads, and stays when the server starts,
    which drops only what a guest uploaded or downloaded
    (``user_store.drop_uploads``). So its files are the account's too, not in
    the guest's own folder, which the start clears: after the start and a
    week's sweep, once alice drew again, another guest reads them."""
    from datetime import timedelta

    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import naive_utc_now
    from utk_curio.backend.app.users.models import User, UserSession

    alice = _published_by_alice(client, people, draw)
    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    db.session.add_all([UserSession(user_id=guest.id, token=token) for token in GUESTS])
    db.session.commit()
    # The example is saved as the local guest saves one; the guests come with
    # sign-in on, as on a Curio started with ``--deploy``
    # (``test_guest_copy_leaks.example``).
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    example = create_project(client, GUESTS[0], name="Example")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    adder, another = GUESTS
    opened = client.get(f"/api/projects/{example}", query_string={"results": "last"}, headers=auth_headers(adder))
    assert opened.status_code == 200, opened.get_data(as_text=True)
    _add(client, adder, example, alice.published)
    photo = f"/api/datasets/{alice.collection}/media/{alice.photo}?variant=thumb"

    assert _reads(client, adder, alice.row["image_url"], "red"), (
        f"the guest's add reads no overlay: {_read(client, adder, alice.row['image_url']).status_code}"
    )
    shown = _read(client, adder, photo)
    assert shown.status_code == 200, f"the guest's add reads no photo of alice's collection: {shown.status_code}"

    _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    visitor_copies.drop_all()
    kept.prune(now=naive_utc_now() + timedelta(days=8))
    kept.sweep_kept_media(now=time.time() + 8 * 24 * 3600)
    held = [path.name for path in list_user_datasets(GUEST_KEY) if path.name.split("@", 1)[0] == alice.published]
    assert held, "the start dropped the guest's add of a shared catalog dataset"
    assert _reads(client, another, alice.row["image_url"], "red"), (
        f"the add's overlay went with the start: {_read(client, another, alice.row['image_url']).status_code}"
    )
    shown = _read(client, another, photo)
    assert shown.status_code == 200, f"the add's photo went with the start: {shown.status_code}"


# -- Every copy into another account ------------------------------------------

def test_save_a_copy_into_another_account_points_each_rows_path_at_the_copys_file(client, people, draw):
    """bob's dataflow saved Draw's red overlay. alice saves a copy of it into
    her account: the copy's row names her copy of the overlay, in her media
    folder, and bob's dataset is left as it was."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    project_id, _row = _first_save(client, draw, people.tokens["bob"], "Bob's overlays")
    bobs = dataset_dir(_key(people.bob), f"{_computed(project_id)}@1")
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in bobs.rglob("*") if path.is_file()}

    shared = client.get(f"/api/projects/{project_id}/shared")
    assert shared.status_code == 200, shared.get_data(as_text=True)
    name = "Bob's overlays (copy)"
    resp = client.post("/api/projects", data=json.dumps({
        "name": name, "copy_of": project_id, "outputs": shared.get_json()["outputs"],
        "spec": {"dataflow": {"name": name, "nodes": [{"id": "draw", "type": CODE}], "edges": []}},
    }), headers=auth_headers(people.tokens["alice"]))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    copy = dataset_dir(_key(people.alice), f"{_computed(resp.get_json()['id'])}@1")
    data = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))["dataFile"]

    (row,) = _rows(copy / data)
    path = Path(row["path"])
    assert path.is_relative_to(media_dirs.media_work_root(_key(people.alice))), (
        f"alice's copy's row names {path}, outside her media folder"
    )
    assert path.read_bytes() == _png(COLOURS["red"])
    after = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in bobs.rglob("*") if path.is_file()}
    assert after == before, "alice's copy changed bob's dataset"


def test_the_owners_apply_of_an_editors_computed_dataset_shows_her_its_overlay(client, people, draw):
    """bob, invited to edit alice's dataflow, asks her to add his own Draw
    output, made on a dataflow of his. Her Apply copies it into her store,
    and her canvas reads its overlay."""
    from utk_curio.backend.app.projects import access

    bobs_project = create_project(client, people.tokens["bob"], name="Bob's overlays")
    row = _draw(client, draw, people.tokens["bob"], bobs_project, "red")
    hers = create_project(client, people.tokens["alice"], name="Street overlays")
    access.add_editor(people.alice, hers, "bob")

    asked = client.post(f"/api/dataflows/{hers}/datasets/requests", json={"datasetId": _computed(bobs_project)},
                        headers=auth_headers(people.tokens["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    request = asked.get_json()["request"]
    applied = client.post(f"/api/dataflows/{hers}/datasets/requests/{request['proposalId']}/apply",
                          headers=auth_headers(people.tokens["alice"]))
    assert applied.status_code == 200, applied.get_data(as_text=True)

    assert _reads(client, people.tokens["alice"], f"{row['image_url']}&dataflowId={hers}", "red"), (
        "alice's copy of bob's dataset reads no overlay: "
        f"{_read(client, people.tokens['alice'], row['image_url']).status_code}"
    )


def _bobs_overlays_of_his_photos(client, people, draw) -> tuple:
    """bob's dataflow that saved Draw's red overlay of a photo of his own
    collection, added from the Discovery Catalog, which the shared catalog
    does not hold: the dataflow's id, and the collection's."""
    collection, photo, _index = _photos(client, people.tokens["bob"])
    draw.source = (collection, photo)
    return _first_save(client, draw, people.tokens["bob"], "Bob's overlays")[0], collection


def test_save_a_copy_into_another_account_holds_the_install_lock_of_the_collection_it_brings(
    client, people, draw, monkeypatch,
):
    """alice saves a copy of bob's dataflow, whose saved output names a photo
    of his own collection, into her account: its output comes, and the copy
    holds the install lock of the collection each time carry brings it into
    her store."""
    from utk_curio.backend.tests.test_datasets.test_copies_hold_the_collections_they_bring import _brought

    project_id, _collection = _bobs_overlays_of_his_photos(client, people, draw)
    outputs = _shared_outputs(client, project_id)
    brought = _brought(monkeypatch)

    saved = _save_a_copy_of(client, people.tokens["alice"], project_id, outputs)

    assert (saved.status, saved.copy.get("files_not_copied") or "", bool(saved.copy.get("outputs"))) == (
        201, "", True,
    ), saved.copy
    assert (bool(brought), [name for name, held in brought if not held]) == (True, []), brought


def test_save_a_copy_whose_collections_change_each_time_it_tries_says_to_try_again_and_keeps_none_of_them(
    client, people, draw, monkeypatch,
):
    """alice saves a copy of bob's dataflow, whose saved output names a photo
    of his own collection, into her account where carry would bring the
    collection without the copy holding it, each time it tries, as where
    another action changed what the output's rows need under it: carry
    refuses each time, the copy tries three times, then the copy is made and
    its answer says to try again, and her account holds no dataset, no
    collection and no run's folder of it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.tests.test_datasets.test_copies_hold_the_collections_they_bring import (
        TRIES,
        TRY_AGAIN,
        _refused,
    )

    project_id, collection = _bobs_overlays_of_his_photos(client, people, draw)
    outputs = _shared_outputs(client, project_id)
    # Main lacks it: the copy holds its own folders alone.
    monkeypatch.setattr(carry, "to_hold", lambda *_args, **_kwargs: [], raising=False)
    refused = _refused(monkeypatch)

    saved = _save_a_copy_of(client, people.tokens["alice"], project_id, outputs)

    said = str(saved.copy.get("files_not_copied") or "")
    assert (saved.status, said.endswith(TRY_AGAIN), refused.count("NotHeld")) == (201, True, TRIES), (
        saved.copy, refused,
    )
    alices = _key(people.alice)
    made = [dataset_dir(alices, f"{dataset_id}@1").exists() for dataset_id in (_computed(saved.copy["id"]), collection)]
    assert (made, _no_run_folder(people.alice)) == ([False, False], True)


# -- A copy that finds no room ------------------------------------------------

#: How each action that copies a dataset's files ends what it says when the
#: disk has no room for them.
NO_ROOM = f" could not be copied: {os.strerror(errno.ENOSPC)}."


def _full_disk(_folder, _handle, _new_name, *, mode=None):
    """``exec_folders.Folder.copy_in`` where the disk has no room left."""
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def _published_folder():
    """The folder that holds what publishing keeps for each published
    dataset."""
    from utk_curio.backend.app.datasets.install import carry

    return carry.companion(f"{SURVEY}@1").parent


def _no_run_folder(user) -> bool:
    """Whether the media folder of *user* holds no run's folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    runs = media_dirs.media_work_root(_key(user)) / "kept"
    return not runs.is_dir() or not any(runs.iterdir())


def _publish_answer(client, token, project_id):
    resp = client.post("/api/datasets/publish", data=json.dumps(
        {"datasetId": _computed(project_id), "dataflowId": project_id},
    ), headers=auth_headers(token))
    return resp.status_code, str((resp.get_json() or {}).get("error", ""))


def test_a_first_publish_whose_files_find_no_room_says_so_and_leaves_nothing(client, people, draw, monkeypatch):
    """alice publishes her red overlay where the disk has no room for its
    files: the publish answers why, and the shared catalog holds no entry of
    it and nothing kept for it."""
    from utk_curio.sandbox.isolation import exec_folders

    draw.source = _photos(client, people.tokens["alice"])[:2]
    project_id = create_project(client, people.tokens["alice"], name="Street overlays")
    _draw(client, draw, people.tokens["alice"], project_id, "red")
    monkeypatch.setattr(exec_folders.Folder, "copy_in", _full_disk)

    status, said = _publish_answer(client, people.tokens["alice"], project_id)

    assert (status, said.startswith("The files of "), said.endswith(NO_ROOM)) == (503, True, True), (status, said)
    held = sorted(path.name for path in people.catalog.iterdir())
    assert held == [f"{SURVEY}@1"], f"a publish that failed left its entry in the shared catalog: {held}"
    kept = sorted(path.name for path in _published_folder().iterdir()) if _published_folder().is_dir() else []
    assert kept == [], f"a publish that failed kept files for it: {kept}"


def test_publishing_again_where_its_files_find_no_room_keeps_the_last_publish(client, people, draw, monkeypatch):
    """alice publishes her red overlay, draws Draw blue and publishes again
    where the disk has no room for its files: the publish answers why, the
    shared catalog keeps her red publish's entry and what was kept for it,
    and bob, adding it after, reads the red overlay."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import exec_folders

    alice = _published_by_alice(client, people, draw)
    entry = people.catalog / f"{alice.published}@1"
    kept = carry.companion(entry.name)
    before = (folder_links.snapshot(entry), folder_links.snapshot(kept))
    _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    copy_in = exec_folders.Folder.copy_in
    monkeypatch.setattr(exec_folders.Folder, "copy_in", _full_disk)

    status, said = _publish_answer(client, people.tokens["alice"], alice.project)

    monkeypatch.setattr(exec_folders.Folder, "copy_in", copy_in)
    assert (status, said.startswith("The files of "), said.endswith(NO_ROOM)) == (503, True, True), (status, said)
    assert (folder_links.snapshot(entry), folder_links.snapshot(kept)) == before, (
        "a publish that failed changed the last publish's entry or what was kept for it"
    )
    held = sorted(path.name for path in people.catalog.iterdir())
    assert held == sorted([f"{SURVEY}@1", entry.name]), held
    _added_by_bob(client, people, alice.published)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), "bob's add reads no red overlay"


def test_save_a_copy_whose_files_find_no_room_says_so_and_keeps_none_of_them(client, people, draw, monkeypatch):
    """alice saves a copy of bob's dataflow into her account where the disk
    has no room for its files: the copy is made, its answer says why its
    output did not come, and her account holds no dataset and no run's
    folder of it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.sandbox.isolation import exec_folders

    project_id = _first_save(client, draw, people.tokens["bob"], "Bob's overlays")[0]
    shared = client.get(f"/api/projects/{project_id}/shared")
    assert shared.status_code == 200, shared.get_data(as_text=True)
    monkeypatch.setattr(exec_folders.Folder, "copy_in", _full_disk)
    name = "Bob's overlays (copy)"

    resp = client.post("/api/projects", data=json.dumps({
        "name": name, "copy_of": project_id, "outputs": shared.get_json()["outputs"],
        "spec": {"dataflow": {"name": name, "nodes": [{"id": "draw", "type": CODE}], "edges": []}},
    }), headers=auth_headers(people.tokens["alice"]))

    assert resp.status_code == 201, resp.get_data(as_text=True)
    copy = resp.get_json()
    warned = {warning["node_id"]: warning["reason"] for warning in copy["dataset_install_warnings"]}
    assert (copy["outputs"], warned) == ([], {"draw": f"The files of Bob's overlays{NO_ROOM}"}), (
        copy["outputs"], warned,
    )
    # Once, for the toast that says the copy is saved.
    assert copy.get("files_not_copied") == f"The files of Bob's overlays{NO_ROOM}", copy.get("files_not_copied")
    assert not dataset_dir(_key(people.alice), f"{_computed(copy['id'])}@1").exists(), (
        "a copy whose files found no room left its dataset"
    )
    listing = client.get("/api/datasets/catalog?includeHub=true", headers=auth_headers(people.tokens["alice"]))
    assert listing.status_code == 200, listing.get_data(as_text=True)
    assert _computed(copy["id"]) not in {item["id"] for item in listing.get_json()["items"]}
    assert _no_run_folder(people.alice), "a copy whose files found no room left a run's folder"


def test_an_apply_whose_files_find_no_room_says_so_and_keeps_none_of_them(client, people, draw, monkeypatch):
    """bob asks alice to add his Draw output where the disk has no room for
    its files: her Apply answers why, and her account holds no copy of his
    dataset and no run's folder of it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.projects import access
    from utk_curio.sandbox.isolation import exec_folders

    bobs_project = create_project(client, people.tokens["bob"], name="Bob's overlays")
    _draw(client, draw, people.tokens["bob"], bobs_project, "red")
    hers = create_project(client, people.tokens["alice"], name="Street overlays")
    access.add_editor(people.alice, hers, "bob")
    asked = client.post(f"/api/dataflows/{hers}/datasets/requests", json={"datasetId": _computed(bobs_project)},
                        headers=auth_headers(people.tokens["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    request = asked.get_json()["request"]
    monkeypatch.setattr(exec_folders.Folder, "copy_in", _full_disk)

    applied = client.post(f"/api/dataflows/{hers}/datasets/requests/{request['proposalId']}/apply",
                          headers=auth_headers(people.tokens["alice"]))

    said = str((applied.get_json() or {}).get("error", ""))
    assert (applied.status_code, "The files of " in said, said.endswith(NO_ROOM)) == (503, True, True), (
        applied.status_code, said,
    )
    assert not dataset_dir(_key(people.alice), f"{_computed(bobs_project)}@1").exists(), (
        "an Apply whose files found no room left her copy of his dataset"
    )
    assert _no_run_folder(people.alice), "an Apply whose files found no room left a run's folder"


def _no_room(*_args, **_kwargs):
    """A copy or a second name of a file where the disk has no room left."""
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def _no_room_in(folder, real, tried=None):
    """*real*, ``shutil.copy2`` or ``shutil.copytree``, where the disk has no
    room left in *folder*: a copy into it fails, each target it was asked
    for kept in the list *tried*, and a copy anywhere else is made."""
    def copy(source, target, *args, **kwargs):
        if Path(target).is_relative_to(folder):
            if tried is not None:
                tried.append(str(target))
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(target))
        return real(source, target, *args, **kwargs)

    return copy


def test_a_first_publish_whose_data_file_finds_no_room_says_so_and_leaves_nothing(client, people, draw, monkeypatch):
    """alice publishes her red overlay where the disk has no room for its
    data file: the publish answers why, and the shared catalog holds no
    entry of it."""
    import shutil

    project_id = create_project(client, people.tokens["alice"], name="Street overlays")
    _draw(client, draw, people.tokens["alice"], project_id, "red")
    monkeypatch.setattr(shutil, "copy2", _no_room_in(people.catalog, shutil.copy2))

    status, said = _publish_answer(client, people.tokens["alice"], project_id)

    assert (status, said.startswith("The files of "), said.endswith(NO_ROOM)) == (503, True, True), (status, said)
    held = sorted(path.name for path in people.catalog.iterdir())
    assert held == [f"{SURVEY}@1"], f"a publish that failed left its entry in the shared catalog: {held}"


def test_publishing_again_where_its_data_file_finds_no_room_keeps_the_last_publish(
    client, people, draw, monkeypatch,
):
    """alice publishes her red overlay, draws Draw blue and publishes again
    where the disk has no room for the new data file: the publish answers
    why, the shared catalog keeps her red publish's entry as it was, with
    nothing beside it, and bob, adding it after, reads the red overlay."""
    import shutil

    alice = _published_by_alice(client, people, draw)
    entry = people.catalog / f"{alice.published}@1"
    before = folder_links.snapshot(entry)
    _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    copy2 = shutil.copy2
    monkeypatch.setattr(shutil, "copy2", _no_room_in(people.catalog, copy2))

    status, said = _publish_answer(client, people.tokens["alice"], alice.project)

    monkeypatch.setattr(shutil, "copy2", copy2)
    assert (status, said.startswith("The files of "), said.endswith(NO_ROOM)) == (503, True, True), (status, said)
    assert folder_links.snapshot(entry) == before, "a publish that failed changed the last publish's entry"
    held = sorted(path.name for path in people.catalog.iterdir())
    assert held == sorted([f"{SURVEY}@1", entry.name]), f"a publish that failed left beside the entry: {held}"
    _added_by_bob(client, people, alice.published)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), "bob's add reads no red overlay"


def test_an_add_whose_files_find_no_room_says_so_and_keeps_none_of_it(client, people, draw, monkeypatch):
    """alice publishes her red overlay, and bob adds it to a dataflow of his
    where the disk has no room for its files: the add answers why, and his
    account holds no copy of it, no row of it, no collection and no run's
    folder of it. Added again once there is room, it reads the overlay."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.sandbox.isolation import exec_folders

    alice = _published_by_alice(client, people, draw)
    project_id = create_project(client, people.tokens["bob"], name="Bob's street")
    link_in, copy_in = exec_folders.Folder.link_in, exec_folders.Folder.copy_in
    monkeypatch.setattr(exec_folders.Folder, "link_in", _no_room)
    monkeypatch.setattr(exec_folders.Folder, "copy_in", _no_room)

    added = client.post(f"/api/dataflows/{project_id}/datasets/install",
                        data=json.dumps({"datasetId": alice.published}), headers=auth_headers(people.tokens["bob"]))

    monkeypatch.setattr(exec_folders.Folder, "link_in", link_in)
    monkeypatch.setattr(exec_folders.Folder, "copy_in", copy_in)
    said = str((added.get_json() or {}).get("error", ""))
    assert (added.status_code, said.startswith("The files of "), said.endswith(NO_ROOM)) == (503, True, True), (
        added.status_code, said,
    )
    bobs = _key(people.bob)
    assert not dataset_dir(bobs, f"{alice.published}@1").exists(), "an add that failed left its copy"
    assert index_repo.get_by_dir(bobs, f"{alice.published}@1") is None, "an add that failed left its row"
    assert carry.held(bobs, alice.collection) is None, "an add that failed left the collection"
    assert _no_run_folder(people.bob), "an add that failed left a run's folder"
    _add(client, people.tokens["bob"], project_id, alice.published)
    assert _reads(client, people.tokens["bob"], alice.row["image_url"], "red"), "bob's add again reads no overlay"


def test_an_apply_whose_folder_finds_no_room_says_so_and_names_no_path(client, people, draw, monkeypatch):
    """bob asks alice to add his Draw output where the disk has no room for
    his dataset's folder: her Apply answers why, naming no folder of the
    server, and her account holds no copy of his dataset."""
    import shutil

    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.projects import access

    bobs_project = create_project(client, people.tokens["bob"], name="Bob's overlays")
    _draw(client, draw, people.tokens["bob"], bobs_project, "red")
    hers = create_project(client, people.tokens["alice"], name="Street overlays")
    access.add_editor(people.alice, hers, "bob")
    asked = client.post(f"/api/dataflows/{hers}/datasets/requests", json={"datasetId": _computed(bobs_project)},
                        headers=auth_headers(people.tokens["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    request = asked.get_json()["request"]
    store = user_datasets_dir(_key(people.alice))
    tried: list = []
    monkeypatch.setattr(shutil, "copytree", _no_room_in(store, shutil.copytree, tried))

    applied = client.post(f"/api/dataflows/{hers}/datasets/requests/{request['proposalId']}/apply",
                          headers=auth_headers(people.tokens["alice"]))

    said = str((applied.get_json() or {}).get("error", ""))
    assert (applied.status_code, "The files of " in said, said.endswith(NO_ROOM)) == (503, True, True), (
        applied.status_code, said,
    )
    named = [path for path in [str(store), *tried] if path in said]
    assert (bool(tried), named) == (True, []), f"an Apply named a folder of the server: {said}"
    assert not dataset_dir(_key(people.alice), f"{_computed(bobs_project)}@1").exists(), (
        "an Apply whose folder found no room left her copy of his dataset"
    )


# -- Every action that copies a dataset's files, where the disk is full ---------
#
# Each action runs where the store that receives the files has no room left:
# ENOSPC at the lowest write a copy into it makes (``_support/full_disk.py``),
# ``shutil.copyfile``, through which ``shutil.copytree`` fails with the
# ``shutil.Error`` a full disk gives it, and the raw write of a file opened by
# descriptor there.


def _strays(*folders) -> list:
    """What a copy stopped partway could leave in *folders*: a staging folder
    or file (``.copy-``, ``.copy``, ``.partial``, ``.part``) or a last publish
    set aside (``.earlier``), by its place in its folder."""
    found = []
    for folder in folders:
        for top, dirs, files in os.walk(folder):
            for name in dirs + files:
                if name.startswith(".copy-") or name.endswith((".copy", ".partial", ".part", ".earlier")):
                    found.append(os.path.relpath(os.path.join(top, name), folder))
    return sorted(found)


def _held(folder):
    """What *folder* holds (``folder_links.snapshot``); None where it is not
    there."""
    return folder_links.snapshot(folder) if os.path.lexists(folder) else None


def _companion_of(entry_name: str) -> Path:
    """The folder where publishing keeps what the rows of the published
    dataset *entry_name* need beyond its table (``carry.companion``)."""
    from utk_curio.backend.app.common.user_storage import users_base

    return users_base().parent / "published" / entry_name


def _answer(resp) -> SimpleNamespace:
    """A route's answer: its status and the words of its error."""
    return SimpleNamespace(status=resp.status_code, said=str((resp.get_json(silent=True) or {}).get("error", "")))


def _asked(client, people, hers: str, dataset_id: str) -> dict:
    """bob, invited to edit alice's dataflow *hers*, asks her to add his
    dataset *dataset_id*: the request."""
    from utk_curio.backend.app.projects import access

    access.add_editor(people.alice, hers, "bob")
    asked = client.post(f"/api/dataflows/{hers}/datasets/requests", json={"datasetId": dataset_id},
                        headers=auth_headers(people.tokens["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    return asked.get_json()["request"]


def _applied(client, people, hers: str, request: dict) -> SimpleNamespace:
    """alice's Apply of *request* on her dataflow *hers*: its answer."""
    return _answer(client.post(f"/api/dataflows/{hers}/datasets/requests/{request['proposalId']}/apply",
                               headers=auth_headers(people.tokens["alice"])))


def _bobs_overlays_with_counts(client, people, draw) -> str:
    """bob's dataflow that saved Draw's red overlay, its id. Its output holds
    the counts sidecar a read of its rows keeps beside its data file
    (``file_meta``), which a copy of the dataset's folder copies rather than
    links."""
    from utk_curio.backend.app.datasets.infrastructure.file_meta import write_file_meta
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    project_id = _first_save(client, draw, people.tokens["bob"], "Bob's overlays")[0]
    folder = dataset_dir(_key(people.bob), f"{_computed(project_id)}@1")
    write_file_meta(folder / json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["dataFile"], 1, None)
    return project_id


def _save_a_copy_of(client, token: str, project_id: str, outputs: list) -> SimpleNamespace:
    """Save a copy of *project_id*, whose saved outputs are *outputs*, as the
    account of *token*: the answer's status and the copy."""
    name = "Bob's overlays (copy)"
    resp = client.post("/api/projects", data=json.dumps({
        "name": name, "copy_of": project_id, "outputs": outputs,
        "spec": {"dataflow": {"name": name, "nodes": [{"id": "draw", "type": CODE}], "edges": []}},
    }), headers=auth_headers(token))
    return SimpleNamespace(status=resp.status_code, copy=resp.get_json(silent=True) or {})


def _shared_outputs(client, project_id: str) -> list:
    """The saved outputs the dataflow *project_id* shares."""
    shared = client.get(f"/api/projects/{project_id}/shared")
    assert shared.status_code == 200, shared.get_data(as_text=True)
    return shared.get_json()["outputs"]


def _a_first_publish(client, people, draw, full):
    """alice publishes her red overlay: the shared catalog and the folder of
    what publishing keeps receive it, and hold nothing of it after."""
    draw.source = _photos(client, people.tokens["alice"])[:2]
    project_id = create_project(client, people.tokens["alice"], name="Street overlays")
    _draw(client, draw, people.tokens["alice"], project_id, "red")
    companions = _companion_of(f"{SURVEY}@1").parent
    full.fill(people.catalog, companions)

    status, said = _publish_answer(client, people.tokens["alice"], project_id)

    left = [name for name in os.listdir(people.catalog) if name != f"{SURVEY}@1"]
    left += sorted(os.listdir(companions)) if companions.is_dir() else []
    return SimpleNamespace(status=status, said=said, left=left + _strays(people.catalog, companions))


def _a_publish_again(client, people, draw, full):
    """alice publishes her red overlay, draws Draw blue and publishes again:
    the last publish's entry and what was kept for it stay as they were, with
    nothing beside them."""
    alice = _published_by_alice(client, people, draw)
    entry = people.catalog / f"{alice.published}@1"
    kept = _companion_of(entry.name)
    before = (_held(entry), _held(kept))
    _draw(client, draw, people.tokens["alice"], alice.project, "blue")
    full.fill(people.catalog, kept.parent)

    status, said = _publish_answer(client, people.tokens["alice"], alice.project)

    left = [] if (_held(entry), _held(kept)) == before else ["a change to the last publish's entry or companion"]
    left += [name for name in os.listdir(people.catalog) if name not in (f"{SURVEY}@1", entry.name)]
    left += [name for name in os.listdir(kept.parent) if name != entry.name]
    return SimpleNamespace(status=status, said=said, left=left + _strays(people.catalog, kept.parent))


def _an_add(client, people, draw, full):
    """bob adds alice's published overlay to a dataflow of his: his store and
    his media folder receive it, and hold no copy, row, collection or run's
    folder of it after."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    alice = _published_by_alice(client, people, draw)
    project_id = create_project(client, people.tokens["bob"], name="Bob's street")
    bobs = _key(people.bob)
    full.fill(user_datasets_dir(bobs), media_dirs.media_work_root(bobs))

    added = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install",
                                data=json.dumps({"datasetId": alice.published}),
                                headers=auth_headers(people.tokens["bob"])))

    left = [what for what, there in (
        ("his copy", dataset_dir(bobs, f"{alice.published}@1").exists()),
        ("its row", index_repo.get_by_dir(bobs, f"{alice.published}@1") is not None),
        ("the collection", dataset_dir(bobs, f"{alice.collection}@1").exists()),
        ("a run's folder", not _no_run_folder(people.bob)),
    ) if there]
    return SimpleNamespace(status=added.status, said=added.said,
                           left=left + _strays(user_datasets_dir(bobs), media_dirs.media_work_root(bobs)))


def _an_apply_of_a_folder(client, people, draw, full):
    """bob asks alice to add his Draw output: her store and her media folder
    receive his dataset's folder and its runs' folders, and hold no copy,
    row or run's folder of it after."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    bobs_project = create_project(client, people.tokens["bob"], name="Bob's overlays")
    _draw(client, draw, people.tokens["bob"], bobs_project, "red")
    hers = create_project(client, people.tokens["alice"], name="Street overlays")
    request = _asked(client, people, hers, _computed(bobs_project))
    alices = _key(people.alice)
    full.fill(user_datasets_dir(alices), media_dirs.media_work_root(alices))

    applied = _applied(client, people, hers, request)

    left = [what for what, there in (
        ("her copy", dataset_dir(alices, f"{_computed(bobs_project)}@1").exists()),
        ("its row", index_repo.get_by_dir(alices, f"{_computed(bobs_project)}@1") is not None),
        ("a run's folder", not _no_run_folder(people.alice)),
    ) if there]
    return SimpleNamespace(status=applied.status, said=applied.said,
                           left=left + _strays(user_datasets_dir(alices), media_dirs.media_work_root(alices)))


def _an_apply_of_a_collection(client, people, draw, full):
    """bob asks alice to add a collection of his whose file his media cache
    holds, as a bucket's cache keeps one: her media cache receives the file,
    and her account holds no copy or row of the collection and no file of it
    after."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    collection_id = _photos(client, people.tokens["bob"])[0]
    his = media_dirs.media_work_root(_key(people.bob)) / "objects" / collection_id
    his.mkdir(parents=True, exist_ok=True)
    (his / "0.png").write_bytes(_png(COLOURS["red"]))
    hers = create_project(client, people.tokens["alice"], name="Street overlays")
    request = _asked(client, people, hers, collection_id)
    alices = _key(people.alice)
    cached = media_dirs.media_work_root(alices) / "objects" / collection_id
    full.fill(media_dirs.media_work_root(alices))

    applied = _applied(client, people, hers, request)

    left = [what for what, there in (
        ("her copy of the collection", dataset_dir(alices, f"{collection_id}@1").exists()),
        ("its row", index_repo.get_by_dir(alices, f"{collection_id}@1") is not None),
        ("a file of it in her media cache", cached.is_dir() and any(cached.iterdir())),
    ) if there]
    return SimpleNamespace(status=applied.status, said=applied.said,
                           left=left + _strays(user_datasets_dir(alices), media_dirs.media_work_root(alices)))


def _save_a_copy_into_its_own_account(client, people, draw, full):
    """bob saves a copy of his dataflow: his store receives the copy of its
    output, and holds none of it after, nor does the copy record it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir

    project_id = _bobs_overlays_with_counts(client, people, draw)
    outputs = _shared_outputs(client, project_id)
    bobs = _key(people.bob)
    full.fill(user_datasets_dir(bobs))

    saved = _save_a_copy_of(client, people.tokens["bob"], project_id, outputs)

    copy = saved.copy
    left = [what for what, there in (
        ("its output, recorded", bool(copy.get("outputs"))),
        ("the copy's dataset", "id" in copy and dataset_dir(bobs, f"{_computed(copy['id'])}@1").exists()),
    ) if there]
    return SimpleNamespace(status=saved.status, said=str(copy.get("files_not_copied") or ""),
                           left=left + _strays(user_datasets_dir(bobs)))


def _save_a_copy_into_another_account(client, people, draw, full):
    """alice saves a copy of bob's dataflow into her account: her store and
    her media folder receive the copy of its output, and hold none of it
    after, nor does the copy record it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    project_id = _bobs_overlays_with_counts(client, people, draw)
    outputs = _shared_outputs(client, project_id)
    alices = _key(people.alice)
    full.fill(user_datasets_dir(alices), media_dirs.media_work_root(alices))

    saved = _save_a_copy_of(client, people.tokens["alice"], project_id, outputs)

    copy = saved.copy
    left = [what for what, there in (
        ("its output, recorded", bool(copy.get("outputs"))),
        ("the copy's dataset", "id" in copy and dataset_dir(alices, f"{_computed(copy['id'])}@1").exists()),
        ("a run's folder", not _no_run_folder(people.alice)),
    ) if there]
    return SimpleNamespace(status=saved.status, said=str(copy.get("files_not_copied") or ""),
                           left=left + _strays(user_datasets_dir(alices), media_dirs.media_work_root(alices)))


def _save_a_copy_as_shared(client, token: str, project_id: str) -> SimpleNamespace:
    """Save a copy of *project_id* as a tab open on its link sends it, as the
    account of *token*: the answer's status and the copy."""
    shared = client.get(f"/api/projects/{project_id}/shared")
    assert shared.status_code == 200, shared.get_data(as_text=True)
    resp = client.post("/api/projects", data=json.dumps({
        "name": "Bob's street (copy)", "copy_of": project_id, "outputs": [], "spec": shared.get_json()["spec"],
    }), headers=auth_headers(token))
    return SimpleNamespace(status=resp.status_code, copy=resp.get_json(silent=True) or {})


def _save_a_copy_that_lists(client, people, dataset_id: str, full, *folders) -> SimpleNamespace:
    """alice saves a copy of bob's dataflow, which lists *dataset_id* of his
    own store, where *folders* have no room: the copy is made, and her account
    holds no copy, row, cached file or run's folder of the dataset after."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    project_id = create_project(client, people.tokens["bob"], name="Bob's street")
    _add(client, people.tokens["bob"], project_id, dataset_id)
    alices = _key(people.alice)
    cached = media_dirs.media_work_root(alices) / "objects" / dataset_id
    full.fill(*folders)

    saved = _save_a_copy_as_shared(client, people.tokens["alice"], project_id)

    left = [what for what, there in (
        ("her copy", dataset_dir(alices, f"{dataset_id}@1").exists()),
        ("its row", index_repo.get_by_dir(alices, f"{dataset_id}@1") is not None),
        ("a file of it in her media cache", cached.is_dir() and any(cached.iterdir())),
        ("a run's folder", not _no_run_folder(people.alice)),
    ) if there]
    return SimpleNamespace(status=saved.status, said=str(saved.copy.get("files_not_copied") or ""),
                           left=left + _strays(user_datasets_dir(alices), media_dirs.media_work_root(alices)))


def _save_a_copy_of_a_listed_dataset(client, people, draw, full):
    """The dataset is the output another dataflow of bob's saved: her store
    receives its folder, and her media folder its runs' folders."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    overlays = _computed(_bobs_overlays_with_counts(client, people, draw))
    alices = _key(people.alice)
    return _save_a_copy_that_lists(
        client, people, overlays, full, user_datasets_dir(alices), media_dirs.media_work_root(alices),
    )


def _save_a_copy_of_a_listed_collection(client, people, draw, full):
    """The dataset is a collection whose file bob's media cache holds, as a
    bucket's cache keeps one: her media cache receives the file."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    collection_id = _photos(client, people.tokens["bob"])[0]
    his = media_dirs.media_work_root(_key(people.bob)) / "objects" / collection_id
    his.mkdir(parents=True, exist_ok=True)
    (his / "0.png").write_bytes(_png(COLOURS["red"]))
    return _save_a_copy_that_lists(
        client, people, collection_id, full, media_dirs.media_work_root(_key(people.alice)),
    )


def _save_a_copy_of_a_result(client, people, draw, full):
    """alice saves a copy of bob's dataflow, where his run of Draw kept its
    output and saved it to no Data Catalog: her media folder receives the
    run's folder, and holds none of it after, nor does the copy show the
    output."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    name = "Bob's street"
    made = client.post("/api/projects", data=json.dumps({"name": name, "outputs": [], "spec": {"dataflow": {
        "name": name, "nodes": [{"id": "draw", "type": CODE, "content": "return input_0"}], "edges": [],
    }}}), headers=auth_headers(people.tokens["bob"]))
    assert made.status_code == 201, made.get_data(as_text=True)
    project_id = made.get_json()["id"]
    _draw(client, draw, people.tokens["bob"], project_id, "red", saved=False)
    alices = _key(people.alice)
    full.fill(media_dirs.media_work_root(alices))

    saved = _save_a_copy_as_shared(client, people.tokens["alice"], project_id)

    opened = client.get(f"/api/projects/{saved.copy.get('id')}?results=last",
                        headers=auth_headers(people.tokens["alice"]))
    assert opened.status_code == 200, opened.get_data(as_text=True)
    left = [what for what, there in (
        ("the output, shown", bool(opened.get_json()["outputs"])),
        ("a run's folder", not _no_run_folder(people.alice)),
    ) if there]
    return SimpleNamespace(status=saved.status, said=str(saved.copy.get("files_not_copied") or ""),
                           left=left + _strays(media_dirs.media_work_root(alices)))


def _a_save_of_an_editors_result(client, people, draw, full):
    """bob, who may edit alice's dataflow, ran Draw red there, and she saves
    it with his result: her store holds its table, which the save records,
    and her media folder no run's folder of it, neither as his run ends, whose
    result is kept all the same, nor as she saves."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.projects import access

    hers, alices = create_project(client, people.tokens["alice"], name="Street overlays"), _key(people.alice)
    access.add_editor(people.alice, hers, "bob")
    full.fill(media_dirs.media_work_root(alices))
    _draw(client, draw, people.tokens["bob"], hers, "red")
    assert full.failed and _no_run_folder(people.alice), "his run's folder did not find her disk full"
    his = list(draw.made.values())[-1]
    full.failed.clear()

    resp = client.put(f"/api/projects/{hers}", data=json.dumps({
        "outputs": [{"node_id": "draw", "filename": his, "data_type": "dataframe"}],
    }), headers=auth_headers(people.tokens["alice"]))

    saved = resp.get_json(silent=True) or {}
    assert [output["node_id"] for output in saved.get("outputs") or []] == ["draw"], saved
    said = " ".join(warning["reason"] for warning in saved["dataset_install_warnings"])
    left = [] if _no_run_folder(people.alice) else ["a run's folder"]
    return SimpleNamespace(status=resp.status_code, said=said,
                           left=left + _strays(user_datasets_dir(alices), media_dirs.media_work_root(alices)))


def _a_duplicate(client, people, draw, full):
    """bob duplicates his dataflow: his store receives the copy of its
    output, and holds none of it after, nor does the copy record it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir

    project_id = _bobs_overlays_with_counts(client, people, draw)
    bobs = _key(people.bob)
    full.fill(user_datasets_dir(bobs))

    resp = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(people.tokens["bob"]))

    copy = resp.get_json(silent=True) or {}
    left = [what for what, there in (
        ("its output, recorded", bool(copy.get("outputs"))),
        ("the copy's dataset", "id" in copy and dataset_dir(bobs, f"{_computed(copy['id'])}@1").exists()),
    ) if there]
    return SimpleNamespace(status=resp.status_code, said=str(copy.get("files_not_copied") or ""),
                           left=left + _strays(user_datasets_dir(bobs)))


def _an_unpublish(client, people, draw, full):
    """alice publishes her red overlay, her store's copy of it goes, and she
    unpublishes it: her store receives the published dataset's folder, and
    the shared catalog keeps its entry and what was kept for it."""
    import shutil

    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    alice = _published_by_alice(client, people, draw)
    entry = people.catalog / f"{alice.published}@1"
    kept = _companion_of(entry.name)
    before = (_held(entry), _held(kept))
    alices = _key(people.alice)
    for name in sorted({entry.name, f"{_computed(alice.project)}@1"}):
        shutil.rmtree(dataset_dir(alices, name), ignore_errors=True)
    full.fill(user_datasets_dir(alices), media_dirs.media_work_root(alices))

    unpublished = _answer(client.delete(f"/api/datasets/publish/{alice.published}",
                                        headers=auth_headers(people.tokens["alice"])))

    left = [] if (_held(entry), _held(kept)) == before else ["a change to the entry or what was kept for it"]
    left += ["a part of her copy"] if dataset_dir(alices, entry.name).exists() else []
    return SimpleNamespace(status=unpublished.status, said=unpublished.said,
                           left=left + _strays(user_datasets_dir(alices)))


#: The street survey as a dataflow lists it, as a shipped example's spec does.
SURVEY_REF = {
    "datasetId": SURVEY, "dirName": f"{SURVEY}@1", "origin": "imported", "producerNodeId": None,
    "consumerNodeIds": [], "installedAt": "2026-08-27T00:00:00Z",
}


def _what_bob_holds_of(bobs: str, dataset_id: str) -> list:
    """What the store of bob, *bobs*, holds of the dataset *dataset_id*: his
    copy and its row."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    return [what for what, there in (
        ("his copy", dataset_dir(bobs, f"{dataset_id}@1").exists()),
        ("its row", index_repo.get_by_dir(bobs, f"{dataset_id}@1") is not None),
    ) if there]


def _an_open(client, people, draw, full):
    """bob opens a dataflow of his whose spec lists the street survey, which
    his store does not hold yet: his store receives the survey's folder, and
    holds no copy or row of it after. The dataflow opens, and its answer says
    why the survey did not come."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir

    name = "Bob's survey"
    made = client.post("/api/projects", data=json.dumps({
        "name": name, "outputs": [],
        "spec": {"dataflow": {"name": name, "nodes": [], "edges": [], "datasets": [SURVEY_REF]}},
    }), headers=auth_headers(people.tokens["bob"]))
    assert made.status_code == 201, made.get_data(as_text=True)
    listed = ((made.get_json().get("spec") or {}).get("dataflow") or {}).get("datasets") or []
    assert [ref.get("dirName") for ref in listed] == [f"{SURVEY}@1"], listed
    bobs = _key(people.bob)
    full.fill(user_datasets_dir(bobs))

    opened = client.get(f"/api/projects/{made.get_json()['id']}", headers=auth_headers(people.tokens["bob"]))

    project = (opened.get_json(silent=True) or {}).get("project") or {}
    return SimpleNamespace(status=opened.status_code, said=str(project.get("files_not_copied") or ""),
                           left=_what_bob_holds_of(bobs, SURVEY) + _strays(user_datasets_dir(bobs)))


def _a_create_with_defaults(client, people, draw, full):
    """bob puts the street survey in all his projects, then makes a dataflow:
    his store receives the survey's folder, and holds no copy or row of it
    after, nor does the new dataflow list it. The dataflow is made, and its
    answer says why the survey did not come."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir

    defaults = client.post("/api/datasets/defaults", data=json.dumps({"datasetId": SURVEY}),
                           headers=auth_headers(people.tokens["bob"]))
    assert defaults.status_code == 200, defaults.get_data(as_text=True)
    bobs = _key(people.bob)
    full.fill(user_datasets_dir(bobs))

    name = "Bob's next"
    made = client.post("/api/projects", data=json.dumps({
        "name": name, "outputs": [], "spec": {"dataflow": {"name": name, "nodes": [], "edges": []}},
    }), headers=auth_headers(people.tokens["bob"]))

    answer = made.get_json(silent=True) or {}
    listed = ((answer.get("spec") or {}).get("dataflow") or {}).get("datasets") or []
    left = _what_bob_holds_of(bobs, SURVEY)
    left += ["its ref in the new dataflow"] if any(ref.get("datasetId") == SURVEY for ref in listed) else []
    return SimpleNamespace(status=made.status_code, said=str(answer.get("files_not_copied") or ""),
                           left=left + _strays(user_datasets_dir(bobs)))


#: Two layers of one group the shared catalog holds, the newer first, as
#: Install all layers installs them, and the group's id.
LAYERS = ("data.curio.layer-near", "data.curio.layer-far")
LAYER_GROUP = "netcdf.xlayers"
#: How the id of a dataset the shared catalog holds starts, by what it is:
#: one of Curio's own, whose copy in an account's store has no index row, and
#: an upload or a node's output an account published, whose copy has one.
LAYER_KINDS = ("data.curio", "imported", "computed")


def _two_layers(catalog: Path, layers: tuple = LAYERS) -> None:
    """Put each of *layers*, :data:`LAYERS` by default, in the shared catalog
    *catalog*, a table each, as the layers of :data:`LAYER_GROUP`."""
    from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest

    for layer, at in zip(layers, ("2026-08-02T00:00:00Z", "2026-08-01T00:00:00Z")):
        folder = catalog / f"{layer}@1"
        (folder / "data").mkdir(parents=True)
        (folder / "data" / "layer.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        write_manifest(DatasetManifest(
            id=layer, name=f"Street layer {layer.rsplit('-', 1)[1]}", version="1.0.0", format="csv",
            description="", publisher="Curio", license="CC0-1.0", tags=[], data_file="data/layer.csv", major=1,
            created_at=at, updated_at=at, row_count=1, group_id=LAYER_GROUP, layer_name=layer.rsplit("-", 1)[1],
        ), folder)


def _an_add_of_a_layer_group(client, people, draw, full):
    """bob adds a group of two layers the shared catalog holds to a dataflow
    of his, all its layers at once: his store receives the first layer's
    folder, then has no room for the second's. His store and his dataflow
    hold neither layer after."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir

    _two_layers(people.catalog)
    project_id = create_project(client, people.tokens["bob"], name="Bob's layers")
    bobs = _key(people.bob)
    full.fill(dataset_dir(bobs, f"{LAYERS[1]}@1"))

    added = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install",
                                data=json.dumps({"datasetId": LAYER_GROUP}),
                                headers=auth_headers(people.tokens["bob"])))

    listed = _listed_in(bobs, project_id)
    left = [f"{what} of {layer}" for layer in LAYERS
            for what in _what_bob_holds_of(bobs, layer) + (["its ref in his dataflow"] if layer in listed else [])]
    return SimpleNamespace(status=added.status, said=added.said, left=left + _strays(user_datasets_dir(bobs)))


def _listed_in(user_key: str, project_id: str) -> set:
    """The ids of the datasets the dataflow *project_id* lists."""
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(user_key, project_id) or {}
    return {ref.get("datasetId") for ref in (spec.get("dataflow") or {}).get("datasets") or []}


def _an_apply_of_a_shared_dataset(client, people, draw, full):
    """bob, invited to edit alice's dataflow, asks her to add the street
    survey, which the shared catalog holds: her store receives the survey's
    folder at her Apply, and holds no copy or row of it after, nor does her
    dataflow list it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.projects import access

    hers = create_project(client, people.tokens["alice"], name="Street overlays")
    access.add_editor(people.alice, hers, "bob")
    asked = client.post(f"/api/dataflows/{hers}/datasets/requests", json={"datasetId": SURVEY, "add": True},
                        headers=auth_headers(people.tokens["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    alices = _key(people.alice)
    full.fill(user_datasets_dir(alices))

    applied = _applied(client, people, hers, asked.get_json()["request"])

    left = [what for what, there in (
        ("her copy", dataset_dir(alices, f"{SURVEY}@1").exists()),
        ("its row", index_repo.get_by_dir(alices, f"{SURVEY}@1") is not None),
        ("its ref in her dataflow", SURVEY in _listed_in(alices, hers)),
    ) if there]
    return SimpleNamespace(status=applied.status, said=applied.said, left=left + _strays(user_datasets_dir(alices)))


def _an_add_to_all_projects(client, people, draw, full):
    """bob puts the street survey in all his projects, of which he has one:
    his store receives the survey's folder, and holds no copy or row of it
    after, nor does his dataflow list it. The answer says why for that
    dataflow."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir

    project_id = create_project(client, people.tokens["bob"], name="Bob's street")
    bobs = _key(people.bob)
    full.fill(user_datasets_dir(bobs))

    resp = client.post("/api/datasets/defaults", data=json.dumps({"datasetId": SURVEY}),
                       headers=auth_headers(people.tokens["bob"]))

    answer = resp.get_json(silent=True) or {}
    said = " ".join(str(row.get("error") or "") for row in answer.get("projects") or [] if row.get("id") == project_id)
    left = _what_bob_holds_of(bobs, SURVEY)
    left += ["its ref in his dataflow"] if SURVEY in _listed_in(bobs, project_id) else []
    return SimpleNamespace(status=resp.status_code, said=said, left=left + _strays(user_datasets_dir(bobs)))


class _StoreWithRoom:
    """No room (``_support/full_disk.NoRoom``) for an action whose first
    folder to fill is the store that receives the dataset's folder: that
    store keeps its room, and only the folders after it, where the runs'
    folders the dataset's rows name go, have none."""

    def __init__(self, full):
        self._full = full

    def fill(self, _store, *folders):
        return self._full.fill(*folders)


def _with_room_in_the_store(act):
    """*act* where the store that receives the dataset's folder has room, so
    the copy of the folder lands and the copy of its runs' folders finds
    none."""
    def acted(client, people, draw, full):
        return act(client, people, draw, _StoreWithRoom(full))

    return acted


#: Each action that copies a dataset's files, by its test id: what it does,
#: and the status it answers where they find no room. An id that ends in
#: ``-runs-folders`` is its action where only the folder the runs' folders go
#: to has none. ``test_dataset_copies_go_through_carry.py`` names, for each
#: function that copies a dataset's files, these ids and the scenario drop's.
ACTIONS = {
    "publish": (_a_first_publish, 503),
    "publish-again": (_a_publish_again, 503),
    "publish-runs-folders": (_with_room_in_the_store(_a_first_publish), 503),
    "add": (_an_add, 503),
    "apply-folder": (_an_apply_of_a_folder, 503),
    "apply-folder-runs-folders": (_with_room_in_the_store(_an_apply_of_a_folder), 503),
    "apply-collection": (_an_apply_of_a_collection, 503),
    "save-a-copy-own-account": (_save_a_copy_into_its_own_account, 201),
    "save-a-copy-another-account": (_save_a_copy_into_another_account, 201),
    "save-a-copy-another-account-runs-folders": (_with_room_in_the_store(_save_a_copy_into_another_account), 201),
    "save-a-copy-listed-dataset": (_save_a_copy_of_a_listed_dataset, 201),
    "save-a-copy-listed-dataset-runs-folders": (_with_room_in_the_store(_save_a_copy_of_a_listed_dataset), 201),
    "save-a-copy-listed-collection": (_save_a_copy_of_a_listed_collection, 201),
    "save-a-copy-result-runs-folders": (_save_a_copy_of_a_result, 201),
    "save-an-editors-result-runs-folders": (_a_save_of_an_editors_result, 200),
    "duplicate": (_a_duplicate, 201),
    "unpublish": (_an_unpublish, 503),
    "open-a-dataflow": (_an_open, 200),
    "create-with-defaults": (_a_create_with_defaults, 201),
    "add-layer-group": (_an_add_of_a_layer_group, 503),
    "apply-shared": (_an_apply_of_a_shared_dataset, 503),
    "add-to-all-projects": (_an_add_to_all_projects, 200),
}


@pytest.mark.parametrize("action", list(ACTIONS))
def test_each_action_that_copies_a_datasets_files_says_why_where_the_disk_is_full(
    action, client, people, draw, monkeypatch,
):
    """Each action that copies a dataset's files, where the store that
    receives them has no room left at its lowest write, answers with its
    status, in words that end with the reason and name no path, and keeps
    nothing of itself: an unpublish keeps the entry and what was kept for
    it, a save of an editor's result keeps its table, and an open or a
    create of a dataflow answers with the dataflow, the words beside it. So
    does each whose runs' folders alone find no room. The fault was
    met: an action that wrote nothing where the disk is full proves
    nothing."""
    from utk_curio.backend.tests._support.full_disk import NoRoom

    act, status = ACTIONS[action]
    full = NoRoom(monkeypatch)

    done = act(client, people, draw, full)

    assert full.failed, f"the {action} wrote nothing where the disk had no room"
    assert (done.status, "The files of " in done.said, done.said.endswith(NO_ROOM)) == (status, True, True), (
        done.status, done.said,
    )
    assert [word for word in done.said.split() if os.sep in word] == [], f"the {action} named a path: {done.said}"
    assert done.left == [], f"the {action} kept {done.left}"


#: A manifest a write cut short leaves: not JSON.
CUT_SHORT = b'{"id": "data.curio.layer-near", "name": "Street la'


def test_an_add_of_a_layer_group_whose_second_layer_finds_no_room_leaves_the_folder_his_store_held(
    client, people, monkeypatch,
):
    """bob's store holds the first layer's folder, with the shared catalog's
    data file and a manifest a write cut short. He adds the group, and the
    second layer finds no room: the add answers 503 in its words, his folder
    of the first layer keeps its data file and the same manifest, and his
    dataflow lists neither layer."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.tests._support.full_disk import NoRoom

    _two_layers(people.catalog)
    project_id = create_project(client, people.tokens["bob"], name="Bob's layers")
    bobs = _key(people.bob)
    near = dataset_dir(bobs, f"{LAYERS[0]}@1")
    (near / "data").mkdir(parents=True)
    data = (people.catalog / f"{LAYERS[0]}@1" / "data" / "layer.csv").read_bytes()
    (near / "data" / "layer.csv").write_bytes(data)
    (near / "manifest.json").write_bytes(CUT_SHORT)
    full = NoRoom(monkeypatch)
    full.fill(dataset_dir(bobs, f"{LAYERS[1]}@1"))

    added = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install",
                                data=json.dumps({"datasetId": LAYER_GROUP}),
                                headers=auth_headers(people.tokens["bob"])))

    assert full.failed, "the add wrote nothing where the disk had no room"
    assert (added.status, "The files of " in added.said, added.said.endswith(NO_ROOM)) == (503, True, True), (
        added.status, added.said,
    )
    assert [what for what, there in (
        ("its data file", (near / "data" / "layer.csv").is_file()
         and (near / "data" / "layer.csv").read_bytes() == data),
        ("its manifest", (near / "manifest.json").is_file() and (near / "manifest.json").read_bytes() == CUT_SHORT),
    ) if not there] == []
    assert _listed_in(bobs, project_id) & set(LAYERS) == set()


def _whole_layer(folder: Path):
    """Where the store's *folder* of a layer of :func:`_two_layers` is whole,
    its manifest loading and naming its data file, which holds the shared
    catalog's bytes: the inodes of that data file and of the manifest. None
    otherwise."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

    try:
        data = folder / load_dataset_manifest(folder).data_file
        if data.read_bytes() != b"a,b\n1,2\n":
            return None
        return os.stat(data).st_ino, os.stat(folder / "manifest.json").st_ino
    except (OSError, ValueError):
        return None


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EDQUOT, errno.EIO], ids=["ENOSPC", "EDQUOT", "EIO"])
def test_an_add_of_a_layer_group_whose_dataflows_list_cannot_be_written_now_answers_503_and_keeps_its_layers(
    client, people, monkeypatch, number,
):
    """bob adds a group of two layers the shared catalog holds to a dataflow
    of his. His store receives both layers' folders, and then the write of
    the dataflow's list of its datasets finds no room on the disk or within
    its quota, or meets an input or output error, as the dataflow's log
    refuses an append so (``dataflow_docs.NotLogged``): the add answers 503
    in words that name the group as its card does, say it could not be added
    now, and why, and that its layers are in his store but not yet listed in
    this dataflow, which lists neither; his store keeps each layer's folder
    whole. His add of the group again, once the list can be written, answers
    200 and lists both layers, from the same folders."""
    from utk_curio.backend.app.collaboration.dataflow_docs import NotLogged
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository

    _two_layers(people.catalog)
    project_id = create_project(client, people.tokens["bob"], name="Bob's layers")
    bobs = _key(people.bob)
    folders = [dataset_dir(bobs, f"{layer}@1") for layer in LAYERS]
    card = client.get(f"/api/datasets/{LAYER_GROUP}", headers=auth_headers(people.tokens["bob"]))
    assert card.status_code == 200, card.get_data(as_text=True)
    body = json.dumps({"datasetId": LAYER_GROUP})
    lists = InstalledDatasetRepository.mutate_refs
    listings = []

    def cannot_list(_repository, dataflow_id, *_args, **_kwargs):
        """The write of the dataflow's list, whose log refuses its append."""
        listings.append([_whole_layer(folder) is not None for folder in folders])
        raise NotLogged(number, f"dataflow {dataflow_id}: a change could not be added to its update log")

    monkeypatch.setattr(InstalledDatasetRepository, "mutate_refs", cannot_list)

    added = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install", data=body,
                                headers=auth_headers(people.tokens["bob"])))

    assert listings == [[True, True]], "the add never came to list the layers it copied"
    assert (added.status, added.said) == (503, (
        f"{card.get_json()['title']} could not be added now: {os.strerror(number)}. "
        "Its layers are in your store but not yet listed in this dataflow."
    )), added
    assert _listed_in(bobs, project_id) & set(LAYERS) == set()
    kept = [_whole_layer(folder) for folder in folders]
    assert None not in kept, f"his store did not keep each layer's folder whole: {kept}"
    monkeypatch.setattr(InstalledDatasetRepository, "mutate_refs", lists)

    again = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install", data=body,
                                headers=auth_headers(people.tokens["bob"])))

    assert (again.status, _listed_in(bobs, project_id) & set(LAYERS)) == (200, set(LAYERS)), again
    assert [_whole_layer(folder) for folder in folders] == kept, "the add again copied a layer anew"


def test_an_add_of_a_layer_group_whose_dataflows_row_cannot_be_written_now_answers_503_and_lists_its_layers(
    client, people, monkeypatch,
):
    """bob adds a group of two layers the shared catalog holds to a dataflow
    of his. His store receives both layers' folders and the dataflow lists
    both, and then SQLite refuses the write of the dataflow's row, its
    updated date, for no room: the add answers 503 in words that say the
    group's layers, the group named as its card names it, are listed in this
    dataflow, that its updated date could not be written now, and SQLite's
    reason. The dataflow lists both layers, and his store holds each whole."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.projects import repositories as projects_repositories

    _two_layers(people.catalog)
    project_id = create_project(client, people.tokens["bob"], name="Bob's layers")
    bobs = _key(people.bob)
    card = client.get(f"/api/datasets/{LAYER_GROUP}", headers=auth_headers(people.tokens["bob"]))
    assert card.status_code == 200, card.get_data(as_text=True)
    refused_rows = []

    def row_refused(*_args, **kwargs):
        """The write of the dataflow's row, which SQLite refuses for no room,
        raised as SQLAlchemy raises SQLite's error at a write."""
        refused_rows.append(kwargs.get("project_id"))
        raise OperationalError("UPDATE project SET spec_revision=? WHERE project.id = ?",
                               (2, kwargs.get("project_id")), sqlite3.OperationalError("database or disk is full"))

    monkeypatch.setattr(projects_repositories, "upsert_project", row_refused)

    added = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install",
                                data=json.dumps({"datasetId": LAYER_GROUP}),
                                headers=auth_headers(people.tokens["bob"])))

    assert refused_rows == [project_id], "the add never came to write the dataflow's row"
    assert (added.status, added.said) == (503, (
        f"The layers of {card.get_json()['title']} are listed in this dataflow, but the dataflow's updated date "
        "could not be written now: database or disk is full."
    )), added
    assert _listed_in(bobs, project_id) & set(LAYERS) == set(LAYERS)
    assert None not in [_whole_layer(dataset_dir(bobs, f"{layer}@1")) for layer in LAYERS]


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EDQUOT, errno.EIO], ids=["ENOSPC", "EDQUOT", "EIO"])
def test_an_add_of_a_layer_group_lists_a_layer_that_names_no_folder_of_the_store_in_its_one_write(
    client, people, monkeypatch, number,
):
    """bob adds a group of two layers the shared catalog holds to a dataflow
    of his, the second of which names no folder of his store, so the add
    makes it as an add of it alone makes it, not among the group's copies.
    The add lists both layers in its one write of the dataflow's list: where
    that write finds no room on the disk or within its quota, or meets an
    input or output error, as the dataflow's log refuses an append so, the
    add answers 503 in words that name the group as its card does, say it
    could not be added now, and why, and that its layers are in his store
    but not yet listed in this dataflow, which lists neither. His add of the
    group again, once the list can be written, lists both, in one write."""
    from utk_curio.backend.app.collaboration.dataflow_docs import NotLogged
    from utk_curio.backend.app.datasets.application.mutations import CatalogMutations
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository

    _two_layers(people.catalog)
    project_id = create_project(client, people.tokens["bob"], name="Bob's layers")
    bobs = _key(people.bob)
    card = client.get(f"/api/datasets/{LAYER_GROUP}", headers=auth_headers(people.tokens["bob"]))
    assert card.status_code == 200, card.get_data(as_text=True)
    body = json.dumps({"datasetId": LAYER_GROUP})
    store_folder = CatalogMutations._store_folder

    def no_folder_for_the_second_layer(mutations, item):
        """The second layer names no folder of the store, as an item with no
        ``dirName`` names none."""
        return None if item.get("id") == LAYERS[1] else store_folder(mutations, item)

    monkeypatch.setattr(CatalogMutations, "_store_folder", no_folder_for_the_second_layer)
    lists = InstalledDatasetRepository.mutate_refs
    writes: list = []
    refusing = [True]

    def listing(repository, dataflow_id, mutate, **kwargs):
        """A write of the dataflow's list: the group's layers it would list,
        where it would list any, kept in *writes*. While *refusing*, one that
        would list the second layer is refused, as the dataflow's log
        refuses its append."""

        def written(current):
            refs = mutate(current)
            layers = sorted({ref.get("datasetId") for ref in refs or []} & set(LAYERS))
            if layers:
                writes.append(layers)
            if refusing[0] and LAYERS[1] in layers:
                raise NotLogged(number, f"dataflow {dataflow_id}: a change could not be added to its update log")
            return refs

        return lists(repository, dataflow_id, written, **kwargs)

    monkeypatch.setattr(InstalledDatasetRepository, "mutate_refs", listing)

    added = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install", data=body,
                                headers=auth_headers(people.tokens["bob"])))

    assert (added.status, added.said) == (503, (
        f"{card.get_json()['title']} could not be added now: {os.strerror(number)}. "
        "Its layers are in your store but not yet listed in this dataflow."
    )), added
    assert writes == [sorted(LAYERS)], "the add did not list its layers in one write"
    assert _listed_in(bobs, project_id) & set(LAYERS) == set()
    refusing[0] = False
    writes.clear()

    again = _answer(client.post(f"/api/dataflows/{project_id}/datasets/install", data=body,
                                headers=auth_headers(people.tokens["bob"])))

    assert (again.status, _listed_in(bobs, project_id) & set(LAYERS)) == (200, set(LAYERS)), again
    assert writes == [sorted(LAYERS)], "the add again did not list its layers in one write"


def _a_layer_group_add_to_hold(file_db_app, db, tmp_path, monkeypatch, kind: str) -> SimpleNamespace:
    """What the tests below of a group's add and an add of one of its layers
    at once start from: bob, in the file database, as on a server
    (``file_db_app``), with two dataflows, ``flows``; a shared catalog of the
    test's own with a group of two layers of *kind* (:data:`LAYER_KINDS`),
    ``layers``, neither in his store, whose folders there would be ``near``
    and ``far``; no room in his store for the second layer's (``full``); and
    the hold of the group's add, on the thread ``group``, as it is about to
    copy the second layer's folder, the first layer's copied and listed by
    then (``reached``, ``release``). ``add`` is bob's add of a dataset to a
    dataflow of his: its status and the words of its error."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.tests._support.full_disk import NoRoom
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import _held_at

    layers = (f"{kind}.layer-near", f"{kind}.layer-far")
    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    _two_layers(catalog, layers)
    bobs = _key(_account(db, "bob"))
    client = file_db_app.test_client()
    flows = [create_project(client, TOKENS["bob"], name=name) for name in ("Bob's layers", "Bob's street")]
    near, far = (dataset_dir(bobs, f"{layer}@1") for layer in layers)
    full = NoRoom(monkeypatch)
    full.fill(far)
    reached, release = _held_at(
        monkeypatch, carry, "copy_folder", "group",
        lambda _source, target, *_args, **_kwargs: Path(target) == far,
    )

    def add(dataflow_id: str, dataset_id: str) -> tuple:
        answer = _answer(file_db_app.test_client().post(
            f"/api/dataflows/{dataflow_id}/datasets/install",
            data=json.dumps({"datasetId": dataset_id}), headers=auth_headers(TOKENS["bob"]),
        ))
        return answer.status, answer.said

    return SimpleNamespace(catalog=catalog, bobs=bobs, layers=layers, flows=flows, near=near, far=far, full=full,
                           reached=reached, release=release, add=add)


def _left_of_the_first_layer(held) -> tuple:
    """After the group's add of :func:`_a_layer_group_add_to_hold`: the
    layers each of bob's two dataflows lists, what his folder of the first
    layer holds (its manifest's data file, and that file's bytes), and
    whether the folder has its index row."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import _output_in

    return (
        _listed_in(held.bobs, held.flows[0]) & set(held.layers),
        _listed_in(held.bobs, held.flows[1]) & set(held.layers),
        _output_in(held.near),
        index_repo.get_by_dir(held.bobs, held.near.name) is not None,
    )


def _the_first_layer_kept(held) -> tuple:
    """:func:`_left_of_the_first_layer` where the group's dataflow lists
    neither layer, bob's other dataflow lists the first, and his store holds
    the first layer's folder whole, with its index row where a dataset of
    its kind has one (:data:`LAYER_KINDS`)."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    data = (held.catalog / held.near.name / "data" / "layer.csv").read_bytes()
    return set(), {held.layers[0]}, ("data/layer.csv", data), index_repo.origin_for_dir(held.near.name) is not None


@pytest.mark.parametrize("kind", LAYER_KINDS)
def test_an_add_of_a_layer_group_that_fails_keeps_a_layers_folder_another_dataflow_listed_meanwhile(
    kind, file_db_app, db, tmp_path, monkeypatch,
):
    """bob adds a group of two layers the shared catalog holds to a dataflow
    of his, and the add copies the first layer's folder into his store, which
    held none. As the add is about to copy the second layer's, he adds the
    first layer alone to another dataflow of his, and that add is let run
    until it ends or asks for the layer folder's install lock. The second
    layer then finds no room. Once both ended: the group's add answers 503
    in its words and its dataflow lists neither layer; the add alone answers
    200 and his other dataflow lists the first layer; and his store holds
    that layer's folder whole, with its index row where a dataset of its
    kind has one. Every wait is bounded."""
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
        STEP_SECONDS,
        _AskOrEnd,
        _release_and_join,
        _start,
    )

    held = _a_layer_group_add_to_hold(file_db_app, db, tmp_path, monkeypatch, kind)
    alone_step = _AskOrEnd(monkeypatch, "alone", held.reached, held.release)
    threads: list = []
    try:
        group = _start(threads, "group", lambda: held.add(held.flows[0], LAYER_GROUP))
        held.reached.wait(STEP_SECONDS)
        alone = _start(threads, "alone", alone_step.run(lambda: held.add(held.flows[1], held.layers[0])))
        alone_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, held.release)

    status, said = group.get("value") or (None, "")
    assert (alone_step.while_held, bool(held.full.failed), alone.get("value"), status,
            "The files of " in said, said.endswith(NO_ROOM)) == (True, True, (200, ""), 503, True, True), (
        alone, group,
    )
    assert _left_of_the_first_layer(held) == _the_first_layer_kept(held)


@pytest.mark.parametrize("kind", LAYER_KINDS)
def test_an_add_of_a_layer_group_that_fails_keeps_a_layers_folder_another_dataflow_is_about_to_list(
    kind, file_db_app, db, tmp_path, monkeypatch,
):
    """As the test above, but the add of the first layer alone is held where
    it is about to list the layer in his other dataflow, while the second
    layer finds no room and the group's add takes back what it added. As the
    add alone first asks for an install lock, the group's add has reached
    its held step and is not let go yet, which is asserted once both ended.
    The add alone comes to list the layer only after the group's add ends: the
    waits for it to come there and for the group's add to end are bounded
    and not asserted, and the add alone is let go once the group's add
    ended. Once both ended, the answers, the dataflows and his store are as
    above."""
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
        STEP_SECONDS,
        _AskOrEnd,
        _held_at,
        _release_and_join,
        _start,
    )

    held = _a_layer_group_add_to_hold(file_db_app, db, tmp_path, monkeypatch, kind)
    about_to_list, release_alone = _held_at(monkeypatch, InstalledDatasetRepository, "mutate_refs", "alone")
    alone_step = _AskOrEnd(monkeypatch, "alone", held.reached, held.release)
    group_ended = threading.Event()
    threads: list = []
    try:
        group = _start(threads, "group", lambda: held.add(held.flows[0], LAYER_GROUP), ended=group_ended)
        held.reached.wait(STEP_SECONDS)
        alone = _start(threads, "alone", alone_step.run(lambda: held.add(held.flows[1], held.layers[0])))
        # Not asserted: an add alone that waits for the group's add to end
        # comes to list the layer only after it.
        about_to_list.wait(STEP_SECONDS)
        held.release.set()
        # Not asserted either: the group's add ends once it is let go.
        group_ended.wait(STEP_SECONDS)
    finally:
        held.release.set()
        _release_and_join(threads, release_alone)

    status, said = group.get("value") or (None, "")
    assert (alone_step.while_held, bool(held.full.failed), alone.get("value"), status, "The files of " in said,
            said.endswith(NO_ROOM)) == (True, True, (200, ""), 503, True, True), (alone, group)
    assert _left_of_the_first_layer(held) == _the_first_layer_kept(held)


@pytest.mark.parametrize("kind", LAYER_KINDS)
def test_a_second_add_of_a_layer_group_that_starts_while_one_fails_waits_and_copies_its_layers_whole(
    kind, file_db_app, db, tmp_path, monkeypatch,
):
    """bob adds a group of two layers the shared catalog holds to a dataflow
    of his, and the add copies the first layer's folder into his store, which
    held none. As the add is about to copy the second layer's, he adds the
    same group to another dataflow of his, and that add is let run until it
    ends or asks for a layer folder's install lock. The second layer then
    finds no room, and room comes back once the first add took back the
    folder it made. A second add that finds the first layer in his store as
    it looks the group up, as it finds a node's output (``computed``), finds
    that folder gone under the locks and looks the layer up again once it
    lets go of them. Once both ended: the first add answers 503 in its words
    and its dataflow lists neither layer; the second answers 200 and his
    other dataflow lists both; and his store holds both layers' folders
    whole, the first with its index row where a dataset of its kind has one.
    Every wait is bounded."""
    from utk_curio.backend.app.datasets.install import copy as dataset_copy
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
        STEP_SECONDS,
        _AskOrEnd,
        _output_in,
        _release_and_join,
        _start,
    )

    held = _a_layer_group_add_to_hold(file_db_app, db, tmp_path, monkeypatch, kind)
    real_forget = dataset_copy.forget_placed

    def forget_then_room(*args, **kwargs):
        try:
            return real_forget(*args, **kwargs)
        finally:
            if threading.current_thread().name == "group":
                held.full.empty()

    monkeypatch.setattr(dataset_copy, "forget_placed", forget_then_room)
    second_step = _AskOrEnd(monkeypatch, "second", held.reached, held.release)
    threads: list = []
    try:
        group = _start(threads, "group", lambda: held.add(held.flows[0], LAYER_GROUP))
        held.reached.wait(STEP_SECONDS)
        second = _start(threads, "second", second_step.run(lambda: held.add(held.flows[1], LAYER_GROUP)))
        second_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, held.release)

    status, said = group.get("value") or (None, "")
    assert (second_step.while_held, bool(held.full.failed), second.get("value"), status,
            "The files of " in said, said.endswith(NO_ROOM)) == (True, True, (200, ""), 503, True, True), (
        second, group,
    )
    kept = _the_first_layer_kept(held)
    far = (held.catalog / held.far.name / "data" / "layer.csv").read_bytes()
    assert (*_left_of_the_first_layer(held), _output_in(held.far)) == (
        set(), set(held.layers), *kept[2:], ("data/layer.csv", far),
    )


def test_a_hosted_guests_add_of_a_layer_group_that_fails_leaves_the_layer_another_guest_adds_meanwhile(
    file_db_app, db, tmp_path, monkeypatch,
):
    """Two hosted guests are on an example of the shared guest account, whose
    store, the one every guest reads, holds neither layer of a group the
    shared catalog holds. The first adds the group to its copy of the
    example, and the add copies the first layer's folder into the store. As
    the add is about to copy the second layer's, the second guest adds the
    first layer alone to its own copy of the example, and that add is let
    run until it ends or asks for the layer folder's install lock. The second
    layer then finds no room. Once both ended: the first guest's add answers
    503 in its words and its copy lists neither layer; the second guest's add
    answers 200 and its copy lists the first layer; and the store holds that
    layer's folder whole. The database is a file, as on a server
    (``file_db_app``), and every wait is bounded."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.backend.tests._support.full_disk import NoRoom
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
        STEP_SECONDS,
        _AskOrEnd,
        _held_at,
        _output_in,
        _release_and_join,
        _start,
    )

    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    _two_layers(catalog)
    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.flush()
    for sign_in in GUESTS:
        db.session.add(UserSession(user_id=guest.id, token=sign_in))
    db.session.commit()
    client = file_db_app.test_client()
    # The example is saved as the local guest saves one; the guests come with
    # sign-in on, as on a Curio started with ``--deploy``.
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    example = create_project(client, GUESTS[0], name="Example")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)

    def opened(sign_in: str) -> set:
        """The layers the canvas of the guest signed in as *sign_in* opens
        the example with."""
        resp = client.get(f"/api/projects/{example}", query_string={"results": "last"}, headers=auth_headers(sign_in))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        refs = (resp.get_json()["spec"].get("dataflow") or {}).get("datasets") or []
        return set(LAYERS) & {ref.get("datasetId") for ref in refs}

    def add(sign_in: str, dataset_id: str) -> tuple:
        """The add of *dataset_id* to the example by the guest signed in as
        *sign_in*: its status and the words of its error."""
        answer = _answer(file_db_app.test_client().post(
            f"/api/dataflows/{example}/datasets/install",
            data=json.dumps({"datasetId": dataset_id}), headers=auth_headers(sign_in),
        ))
        return answer.status, answer.said

    assert [opened(sign_in) for sign_in in GUESTS] == [set(), set()]
    near, far = (dataset_dir(GUEST_KEY, f"{layer}@1") for layer in LAYERS)
    full = NoRoom(monkeypatch)
    full.fill(far)
    reached, release = _held_at(
        monkeypatch, carry, "copy_folder", "group",
        lambda _source, target, *_args, **_kwargs: Path(target) == far,
    )
    alone_step = _AskOrEnd(monkeypatch, "alone", reached, release)
    threads: list = []
    try:
        group = _start(threads, "group", lambda: add(GUESTS[0], LAYER_GROUP))
        reached.wait(STEP_SECONDS)
        alone = _start(threads, "alone", alone_step.run(lambda: add(GUESTS[1], LAYERS[0])))
        alone_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    status, said = group.get("value") or (None, "")
    assert (alone_step.while_held, bool(full.failed), alone.get("value"), status,
            "The files of " in said, said.endswith(NO_ROOM)) == (True, True, (200, ""), 503, True, True), (
        alone, group,
    )
    data = (catalog / near.name / "data" / "layer.csv").read_bytes()
    assert ([opened(sign_in) for sign_in in GUESTS], _output_in(near), far.exists()) == (
        [set(), {LAYERS[0]}], ("data/layer.csv", data), False,
    ), "a guest's copy lists the first layer, and the store every guest reads does not hold it whole"


def test_an_apply_that_fails_keeps_the_folder_another_dataflow_listed_meanwhile(
    file_db_app, db, monkeypatch,
):
    """bob, invited to edit two of alice's dataflows, asks her to add a table
    he uploaded to each. Her Apply of the first copies the table's folder
    into her store, which held none, and is held as it copies what the
    table's rows need. Her Apply of the second starts then, and is let run
    until it ends or asks for the folder's install lock. What the rows need
    then finds no room: the first Apply answers 503 in words that say why and
    its dataflow does not list the table; the second answers 200, its
    dataflow lists the table, and her store holds the table's folder whole,
    with its index row. The database is a file, as on a server
    (``file_db_app``), and every wait is bounded."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
        HOLD_SECONDS,
        STEP_SECONDS,
        _AskOrEnd,
        _output_in,
        _release_and_join,
        _start,
    )

    alice_sign_in = "alice-sign-in-for-published-files"
    alice, bob = _account(db, "alice", alice_sign_in), _account(db, "bob")
    client = file_db_app.test_client()
    table = b"tree,height\noak,12\n"
    uploaded = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {TOKENS['bob']}"},
        data={"file": (io.BytesIO(table), "trees.csv")}, content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201, uploaded.get_data(as_text=True)
    dataset_id = uploaded.get_json()["id"]
    flows, requests = [], []
    for name in ("Street trees", "Park trees"):
        flows.append(create_project(client, alice_sign_in, name=name))
        access.add_editor(alice, flows[-1], "bob")
        asked = client.post(f"/api/dataflows/{flows[-1]}/datasets/requests", json={"datasetId": dataset_id},
                            headers=auth_headers(TOKENS["bob"]))
        assert asked.status_code == 201, asked.get_data(as_text=True)
        requests.append(asked.get_json()["request"])
    alices = _key(alice)
    hers = dataset_dir(alices, f"{dataset_id}@1")
    data_file = _output_in(dataset_dir(_key(bob), f"{dataset_id}@1"))[0]
    reached, release = threading.Event(), threading.Event()
    real = carry.into_account

    def no_room_once_held(*args, **kwargs):
        """The first Apply's copy of what the rows need: held, then no room."""
        if threading.current_thread().name == "first" and not reached.is_set():
            reached.set()
            release.wait(timeout=HOLD_SECONDS)
            raise carry.FilesNotCopied("trees", OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)))
        return real(*args, **kwargs)

    monkeypatch.setattr(carry, "into_account", no_room_once_held)

    def apply(at: int) -> tuple:
        answer = _answer(file_db_app.test_client().post(
            f"/api/dataflows/{flows[at]}/datasets/requests/{requests[at]['proposalId']}/apply",
            headers=auth_headers(alice_sign_in),
        ))
        return answer.status, answer.said

    second_step = _AskOrEnd(monkeypatch, "second", reached, release)
    threads: list = []
    try:
        first = _start(threads, "first", lambda: apply(0))
        reached.wait(STEP_SECONDS)
        second = _start(threads, "second", second_step.run(lambda: apply(1)))
        second_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    status, said = first.get("value") or (None, "")
    assert (second_step.while_held, status, "The files of " in said, said.endswith(NO_ROOM),
            second.get("value")) == (True, 503, True, True, (200, "")), (first, second)
    assert [dataset_id in _listed_in(alices, flow) for flow in flows] == [False, True]
    assert (_output_in(hers), index_repo.get_by_dir(alices, hers.name) is not None) == ((data_file, table), True), (
        "her store lost the folder, or the row, of the table her other dataflow lists"
    )


def test_an_apply_whose_dataset_cannot_be_listed_keeps_its_whole_copy_in_her_store(
    file_db_app, db, monkeypatch,
):
    """bob, invited to edit a dataflow of alice's, asks her to add a table he
    uploaded. Her Apply copies the table's folder into her store, which held
    none, and then the dataflow finds no room to list the table: the Apply
    answers 503 in words that say the table could not be added now, and why,
    and that it is in her store but not yet listed in her dataflow, which
    does not list it, and her store keeps the table's folder whole, with its
    index row. Her Apply again, once the dataflow has room, answers 200 and
    lists the table, from the same folder and index row."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import _output_in

    alice_sign_in = "alice-sign-in-for-an-unlisted-copy"
    alice, bob = _account(db, "alice", alice_sign_in), _account(db, "bob")
    client = file_db_app.test_client()
    table = b"tree,height\noak,12\n"
    uploaded = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {TOKENS['bob']}"},
        data={"file": (io.BytesIO(table), "trees.csv")}, content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201, uploaded.get_data(as_text=True)
    dataset_id = uploaded.get_json()["id"]
    flow = create_project(client, alice_sign_in, name="Street trees")
    access.add_editor(alice, flow, "bob")
    asked = client.post(f"/api/dataflows/{flow}/datasets/requests", json={"datasetId": dataset_id},
                        headers=auth_headers(TOKENS["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    request = asked.get_json()["request"]
    alices = _key(alice)
    hers = dataset_dir(alices, f"{dataset_id}@1")
    data_file = _output_in(dataset_dir(_key(bob), f"{dataset_id}@1"))[0]
    listings = []
    lists = InstalledDatasetRepository.mutate_refs

    def no_room_to_list(*_args, **_kwargs):
        """The dataflow's listing of the table: no room for it."""
        listings.append(hers.is_dir())
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(InstalledDatasetRepository, "mutate_refs", no_room_to_list)

    applied = _answer(client.post(f"/api/dataflows/{flow}/datasets/requests/{request['proposalId']}/apply",
                                  headers=auth_headers(alice_sign_in)))

    assert listings == [True], "the Apply never came to list the table it copied"
    assert (applied.status, f" could not be added now: {os.strerror(errno.ENOSPC)}." in applied.said,
            applied.said.endswith(". It is in your store but not yet listed in this dataflow.")) == (
        503, True, True,
    ), applied
    assert dataset_id not in _listed_in(alices, flow)
    assert (_output_in(hers), index_repo.get_by_dir(alices, hers.name) is not None) == ((data_file, table), True), (
        "her store lost the folder, or the row, of the table her Apply copied whole"
    )
    row = index_repo.get_by_dir(alices, hers.name)
    kept = (folder_links.inodes(hers), row.id, row.dataset_id)
    monkeypatch.setattr(InstalledDatasetRepository, "mutate_refs", lists)

    again = _answer(client.post(f"/api/dataflows/{flow}/datasets/requests/{request['proposalId']}/apply",
                                headers=auth_headers(alice_sign_in)))

    assert (again.status, dataset_id in _listed_in(alices, flow)) == (200, True), again
    row = index_repo.get_by_dir(alices, hers.name)
    assert (folder_links.inodes(hers), row.id, row.dataset_id) == kept, (
        "her Apply again copied the table anew, or wrote its index row anew"
    )


def test_an_apply_whose_dataflows_updated_date_cannot_be_written_now_says_it_is_listed_and_leaves_her_review(
    file_db_app, db, monkeypatch,
):
    """bob, invited to edit a dataflow of alice's, asks her to add a table he
    uploaded. Her Apply copies the table into her store and her dataflow
    lists it, and then SQLite refuses the write of the dataflow's row, its
    updated date, for no room: the Apply answers 503 in words that say the
    table is listed in this dataflow, that the dataflow's updated date could
    not be written now, and SQLite's reason, and in none that say the table
    could not be added. Her dataflow lists the table, and the request has
    left her review as an Apply that lands leaves it, what such an Apply
    tells told once."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects import editor_requests as projects_editor_requests
    from utk_curio.backend.app.projects import repositories as projects_repositories

    alice_sign_in = "alice-sign-in-for-a-listed-table"
    alice, _bob = _account(db, "alice", alice_sign_in), _account(db, "bob")
    client = file_db_app.test_client()
    uploaded = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {TOKENS['bob']}"},
        data={"file": (io.BytesIO(b"tree,height\noak,12\n"), "trees.csv"), "title": "Street trees"},
        content_type="multipart/form-data",
    )
    assert (uploaded.status_code, uploaded.get_json().get("title")) == (201, "Street trees"), (
        uploaded.get_data(as_text=True)
    )
    dataset_id = uploaded.get_json()["id"]
    flow = create_project(client, alice_sign_in, name="Street trees")
    access.add_editor(alice, flow, "bob")
    asked = client.post(f"/api/dataflows/{flow}/datasets/requests", json={"datasetId": dataset_id},
                        headers=auth_headers(TOKENS["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    request = asked.get_json()["request"]
    told: list = []
    monkeypatch.setattr(projects_editor_requests, "_applied_hooks", list(projects_editor_requests._applied_hooks))
    projects_editor_requests.when_applied(lambda owner_key, project_id: told.append((owner_key, project_id)))
    refused_rows: list = []

    def row_refused(*_args, **kwargs):
        """The write of the dataflow's row, which SQLite refuses for no room,
        raised as SQLAlchemy raises SQLite's error at a write."""
        refused_rows.append(kwargs.get("project_id"))
        raise OperationalError("UPDATE project SET spec_revision=? WHERE project.id = ?",
                               (2, kwargs.get("project_id")), sqlite3.OperationalError("database or disk is full"))

    monkeypatch.setattr(projects_repositories, "upsert_project", row_refused)

    applied = _answer(client.post(f"/api/dataflows/{flow}/datasets/requests/{request['proposalId']}/apply",
                                  headers=auth_headers(alice_sign_in)))

    assert refused_rows == [flow], "the Apply never came to write the dataflow's row"
    assert (applied.status, applied.said) == (503, (
        "Street trees is listed in this dataflow, but the dataflow's updated date could not be written now: "
        "database or disk is full."
    )), applied
    assert dataset_id in _listed_in(_key(alice), flow)
    waiting = client.get(f"/api/dataflows/{flow}/datasets/requests", headers=auth_headers(alice_sign_in))
    assert (waiting.status_code, waiting.get_json()["requests"]) == (200, []), waiting.get_data(as_text=True)
    assert told == [(_key(alice), flow)], "what an Apply that lands tells was not told once"


def test_an_open_whose_cut_short_copy_cannot_be_removed_says_why(client, people, monkeypatch):
    """bob opens a dataflow of his whose spec lists the street survey while
    his store holds a copy of it cut short, its manifest with no data file,
    which cannot be removed: the dataflow opens, and its answer says why the
    survey did not come."""
    import shutil

    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    name = "Bob's survey"
    made = client.post("/api/projects", data=json.dumps({
        "name": name, "outputs": [],
        "spec": {"dataflow": {"name": name, "nodes": [], "edges": [], "datasets": [SURVEY_REF]}},
    }), headers=auth_headers(people.tokens["bob"]))
    assert made.status_code == 201, made.get_data(as_text=True)
    his = dataset_dir(_key(people.bob), f"{SURVEY}@1")
    shutil.rmtree(his, ignore_errors=True)
    his.mkdir(parents=True)
    (his / "manifest.json").write_bytes((people.catalog / f"{SURVEY}@1" / "manifest.json").read_bytes())
    real_rmtree = shutil.rmtree

    def rmtree(path, *args, **kwargs):
        if not kwargs.get("ignore_errors", args[0] if args else False) and Path(path) == his:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", rmtree)

    opened = client.get(f"/api/projects/{made.get_json()['id']}", headers=auth_headers(people.tokens["bob"]))

    survey = load_dataset_manifest(people.catalog / f"{SURVEY}@1").name
    said = str(((opened.get_json(silent=True) or {}).get("project") or {}).get("files_not_copied") or "")
    assert (opened.status_code, said) == (
        200, f"The files of {survey} could not be copied: {os.strerror(errno.EACCES)}.",
    ), opened.get_data(as_text=True)[:400]


def test_unpublishing_leaves_the_publishers_newer_output_as_it_is(client, people, draw):
    """alice publishes her red overlay, draws Draw blue, and unpublishes:
    her dataset holds her blue output still, not the red one the shared
    catalog held, and her canvas reads the blue overlay."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    alice = _published_by_alice(client, people, draw)
    blue = _draw(client, draw, people.tokens["alice"], alice.project, "blue")

    resp = client.delete(f"/api/datasets/publish/{alice.published}", headers=auth_headers(people.tokens["alice"]))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    hers = dataset_dir(_key(people.alice), f"{_computed(alice.project)}@1")
    data = json.loads((hers / "manifest.json").read_text(encoding="utf-8"))["dataFile"]
    colours = [row["colour"] for row in _rows(hers / data)]
    assert colours == ["blue"], f"unpublishing put the published output in place of her newer one: {colours}"
    assert _reads(client, people.tokens["alice"], blue["image_url"], "blue"), "her canvas reads no blue overlay"

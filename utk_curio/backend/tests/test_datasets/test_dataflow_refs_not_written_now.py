"""A publish, an unpublish and a delete of a dataset each write the list of
datasets of a dataflow that names it: a publish marks the dataset
published there, an unpublish clears that mark, and a delete takes the
dataset out. Where that write finds no room on the disk or within its
quota, or meets an input or output error, as the dataflow's log refuses
its append, or where SQLite refuses the dataflow's row for the same, the
action answers 503 in its own words, which say why, and leaves nothing a
later action cannot finish: a publish is done, and says this dataflow's
list could not be updated now, which an unpublish from it then clears; an
unpublish keeps the entry in the Data Catalog and the dataflow's mark of
it; a delete keeps the dataset whole, its entry and its folder among it.
The same unpublish or delete made again finishes it."""

from __future__ import annotations

import errno
import io
import json
import os
import sqlite3

import pytest
from sqlalchemy.exc import OperationalError

from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root, dataset_dir
from utk_curio.backend.app.projects import repositories as projects_repositories
from utk_curio.backend.app.projects.services import _user_dir_key
from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
    auth_headers,
    create_project,
    the_dataflows_log_stopped,
)

#: The title each publish here gives the dataset, which a publish's words name.
TITLE = "Street Trees"

#: A write that cannot be made now: no room on the disk or within its
#: quota, or an input or output error.
NOT_NOW = pytest.mark.parametrize(
    "number", [errno.ENOSPC, errno.EDQUOT, errno.EIO], ids=["ENOSPC", "EDQUOT", "EIO"],
)


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    """A Data Catalog of the test's own, which only its publishes write."""
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "catalog"))


def _upload_and_add(client, bearer, project_id: str, name: str) -> tuple[str, str]:
    """An upload of the account's, added to the dataflow *project_id*: its
    id and its folder's name."""
    imported = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {bearer}"},
        data={"file": (io.BytesIO(b"a,b\n1,2\n"), name)},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)
    dataset_id, dir_name = imported.get_json()["id"], imported.get_json()["dirName"]
    added = client.post(
        f"/api/dataflows/{project_id}/datasets/install",
        data=json.dumps({"datasetId": dataset_id}),
        headers=auth_headers(bearer),
    )
    assert added.status_code == 200, added.get_data(as_text=True)
    return dataset_id, dir_name


def _publish(client, bearer, project_id: str, dataset_id: str):
    return client.post(
        "/api/datasets/publish",
        data=json.dumps({"datasetId": dataset_id, "dataflowId": project_id, "title": TITLE}),
        headers=auth_headers(bearer),
    )


def _unpublish(client, bearer, project_id: str, dataset_id: str):
    return client.delete(f"/api/datasets/publish/{dataset_id}?dataflowId={project_id}", headers=auth_headers(bearer))


def _entries() -> list[str]:
    """The folders of the Data Catalog's entries, each with its manifest."""
    folder = catalog_root()
    if not folder.is_dir():
        return []
    return sorted(entry.name for entry in folder.iterdir() if (entry / "manifest.json").is_file())


def _listed(client, bearer, project_id: str) -> list[dict]:
    """The dataflow's list of its datasets, as a load reads it."""
    resp = client.get(f"/api/projects/{project_id}", headers=auth_headers(bearer))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    refs = ((resp.get_json()["spec"] or {}).get("dataflow") or {}).get("datasets") or []
    return [ref for ref in refs if isinstance(ref, dict)]


def _ref(client, bearer, project_id: str, dataset_id: str) -> dict:
    """The dataflow's ref of *dataset_id*, which its list must hold once."""
    refs = _listed(client, bearer, project_id)
    held = [ref for ref in refs if ref.get("datasetId") == dataset_id]
    assert len(held) == 1, refs
    return held[0]


@NOT_NOW
def test_a_publish_whose_dataflows_list_cannot_be_written_now_publishes_and_says_the_list_was_not_updated(
    client, user_and_token, catalog, monkeypatch, number,
):
    """Publish of an upload a dataflow lists, whose mark of it as published
    in that dataflow's list finds no room on the disk or within its quota,
    or meets an input or output error, publishes it all the same, and
    answers 503 in words that say it is published, that this dataflow's
    list of its datasets could not be updated now, and why, naming no file.
    The dataflow lists it unmarked, and its Data Catalog lists it published,
    from its entry, as the words say. An unpublish from the dataflow then
    removes the entry and marks it unpublished there."""
    _, bearer = user_and_token
    project_id = create_project(client, bearer, name="Publish, list not written")
    dataset_id, _dir_name = _upload_and_add(client, bearer, project_id, "trees.csv")
    stopped = the_dataflows_log_stopped(monkeypatch, number)

    resp = _publish(client, bearer, project_id, dataset_id)

    assert len(stopped) == 1, "the publish never came to write the dataflow's list"
    assert (resp.status_code, resp.get_json()) == (503, {"error": (
        f"{TITLE} is published, but this dataflow's list of its datasets could not be updated now: "
        f"{os.strerror(number)}."
    )}), resp.get_data(as_text=True)
    assert _entries() == [f"{dataset_id}@1"], "the publish left no entry in the Data Catalog"
    assert "publishedToHub" not in _ref(client, bearer, project_id, dataset_id)
    listed = client.get(
        f"/api/datasets/catalog?dataflowId={project_id}&includeHub=true", headers=auth_headers(bearer),
    ).get_json()["items"]
    assert [item.get("publishedToHub") for item in listed if item["id"] == dataset_id] == [True], listed

    unpublished = _unpublish(client, bearer, project_id, dataset_id)

    assert (unpublished.status_code, unpublished.get_json()) == (200, {"id": dataset_id, "unpublished": True}), (
        unpublished.get_data(as_text=True)
    )
    assert _entries() == []
    assert _ref(client, bearer, project_id, dataset_id)["publishedToHub"] is False


@NOT_NOW
def test_an_unpublish_whose_dataflows_list_cannot_be_written_now_keeps_the_entry_and_says_why(
    client, user_and_token, catalog, monkeypatch, number,
):
    """Unpublish, from a dataflow that lists the dataset, whose clear of its
    published mark in that dataflow's list finds no room on the disk or
    within its quota, or meets an input or output error, answers 503 in
    words that say the dataset could not be unpublished now, and why: its
    entry stays in the Data Catalog, and the dataflow keeps it marked
    published, so neither says it is published while the other does not.
    The same unpublish made again removes the entry and clears the mark."""
    _, bearer = user_and_token
    project_id = create_project(client, bearer, name="Unpublish, list not written")
    dataset_id, _dir_name = _upload_and_add(client, bearer, project_id, "lots.csv")
    published = _publish(client, bearer, project_id, dataset_id)
    assert (published.status_code, published.get_json()["id"]) == (201, dataset_id), published.get_data(as_text=True)
    stopped = the_dataflows_log_stopped(monkeypatch, number)

    resp = _unpublish(client, bearer, project_id, dataset_id)

    assert len(stopped) == 1, "the unpublish never came to write the dataflow's list"
    assert (resp.status_code, resp.get_json()) == (
        503, {"error": f"This dataset could not be unpublished now: {os.strerror(number)}."},
    ), resp.get_data(as_text=True)
    assert _entries() == [f"{dataset_id}@1"], "the unpublish removed the entry whose mark it could not clear"
    assert _ref(client, bearer, project_id, dataset_id)["publishedToHub"] is True

    again = _unpublish(client, bearer, project_id, dataset_id)

    assert (again.status_code, again.get_json()) == (200, {"id": dataset_id, "unpublished": True}), (
        again.get_data(as_text=True)
    )
    assert _entries() == []
    assert _ref(client, bearer, project_id, dataset_id)["publishedToHub"] is False


@NOT_NOW
def test_a_delete_whose_dataflows_list_cannot_be_written_now_keeps_the_dataset_whole_and_says_why(
    client, user_and_token, catalog, monkeypatch, number,
):
    """Delete of a published upload a dataflow lists, whose write of that
    dataflow's list, taking it out, finds no room on the disk or within its
    quota, or meets an input or output error, answers 503 in words that say
    the dataset was not deleted, and why, before its entry or its folder
    goes: the entry stays in the Data Catalog, the folder in the store, and
    the dataflow lists it. The same delete made again takes it out of the
    dataflow, unpublishes it and deletes it."""
    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Delete, list not written")
    dataset_id, dir_name = _upload_and_add(client, bearer, project_id, "stops.csv")
    folder = dataset_dir(_user_dir_key(user), dir_name)
    published = _publish(client, bearer, project_id, dataset_id)
    assert (published.status_code, published.get_json()["id"]) == (201, dataset_id), published.get_data(as_text=True)
    stopped = the_dataflows_log_stopped(monkeypatch, number)

    resp = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert len(stopped) == 1, "the delete never came to write the dataflow's list"
    assert (resp.status_code, resp.get_json()) == (503, {"error": (
        "This dataset was not deleted: a dataflow that lists it could not be changed now: "
        f"{os.strerror(number)}."
    )}), resp.get_data(as_text=True)
    assert _entries() == [f"{dataset_id}@1"], "the delete unpublished a dataset it did not delete"
    assert folder.is_dir(), "the delete removed the folder of a dataset a dataflow still lists"
    assert _ref(client, bearer, project_id, dataset_id)["publishedToHub"] is True

    again = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert again.status_code == 200, again.get_data(as_text=True)
    assert (again.get_json()["deleted"], again.get_json()["removedFrom"]) == (True, [project_id])
    assert (_entries(), folder.exists()) == ([], False)
    assert dataset_id not in {ref.get("datasetId") for ref in _listed(client, bearer, project_id)}


@pytest.mark.parametrize("words", ["database or disk is full", "disk I/O error"], ids=["full", "disk-io"])
def test_a_delete_whose_dataflows_row_cannot_be_written_now_keeps_its_folder_and_says_why(
    client, user_and_token, catalog, monkeypatch, words,
):
    """Delete of an upload a dataflow lists, whose write of that dataflow's
    list takes it out, and whose write of the dataflow's row, its updated
    date, which follows, SQLite refuses for no room or an input or output
    error, answers 503 in words that say the dataset was not deleted, and
    SQLite's reason, naming no statement: the strip of the dataflow's
    nodes' bindings of it, which comes after the row, was not made, so its
    folder stays for a later delete. The same delete made again deletes
    it."""
    user, bearer = user_and_token
    project_id = create_project(client, bearer, name="Delete, row not written")
    dataset_id, dir_name = _upload_and_add(client, bearer, project_id, "bins.csv")
    folder = dataset_dir(_user_dir_key(user), dir_name)
    writes = projects_repositories.upsert_project
    refused_rows: list = []

    def row_refused(*_args, **kwargs):
        """The write of the dataflow's row, which SQLite refuses with
        *words*, raised as SQLAlchemy raises SQLite's error at a write."""
        refused_rows.append(kwargs.get("project_id"))
        raise OperationalError("UPDATE project SET spec_revision=? WHERE project.id = ?",
                               (2, kwargs.get("project_id")), sqlite3.OperationalError(words))

    monkeypatch.setattr(projects_repositories, "upsert_project", row_refused)

    resp = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert refused_rows == [project_id], "the delete never came to write the dataflow's row"
    assert (resp.status_code, resp.get_json()) == (503, {"error": (
        f"This dataset was not deleted: a dataflow that lists it could not be changed now: {words}."
    )}), resp.get_data(as_text=True)
    assert folder.is_dir(), "the delete removed the folder of a dataset whose dataflow it could not finish changing"
    monkeypatch.setattr(projects_repositories, "upsert_project", writes)

    again = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert again.status_code == 200, again.get_data(as_text=True)
    assert again.get_json()["deleted"] is True
    assert not folder.exists()
    assert dataset_id not in {ref.get("datasetId") for ref in _listed(client, bearer, project_id)}

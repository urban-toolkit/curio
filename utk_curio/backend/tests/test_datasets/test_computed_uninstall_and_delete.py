"""Uninstall keeps the account-level computed asset; an explicit
Delete permanently removes it (cascading unpublish + ref removal). An
uninstall whose dataflow's list or row Curio's disk or database cannot
write now answers 503 in the words of the app's last handler, and one
whose list's log fails for any other reason answers 500 in the log's."""
from __future__ import annotations

import errno
import json
import os
import sqlite3
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy.exc import OperationalError

from utk_curio.backend.app.common.user_storage import users_base
from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
from utk_curio.backend.app.projects import repositories as projects_repositories
from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
    SQLITE_REFUSALS,
    auth_headers,
    create_project,
    save_project_with_output,
    store_sandbox_artifact,
    the_dataflows_log_failed,
    the_dataflows_log_stopped,
)


def _account_dir(node_id: str, project_id: str) -> Path:
    dir_name = f"{computed_dataset_id(node_id, project_id)}@1"
    return users_base() / "1" / "datasets" / dir_name


def _dataflow_dataset_ids(client, token, project_id):
    spec = client.get(f"/api/projects/{project_id}", headers=auth_headers(token)).get_json()
    datasets = (spec.get("spec") or {}).get("dataflow", {}).get("datasets") or []
    return {d.get("datasetId") for d in datasets if isinstance(d, dict)}


def _install(client, token, project_id, dataset_id):
    resp = client.post(
        f"/api/dataflows/{project_id}/datasets/install",
        data=json.dumps({"datasetId": dataset_id}),
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def test_uninstall_computed_keeps_account_dir(client, user_and_token):
    _, token = user_and_token
    project_id = create_project(client, token, name="Uninstall keeps asset")
    node_id = "keep-node"
    keep = store_sandbox_artifact(pd.DataFrame({"a": [1]}))
    save_project_with_output(client, token, project_id, keep, node_id=node_id)

    dataset_id = computed_dataset_id(node_id, project_id)
    account_dir = _account_dir(node_id, project_id)
    assert account_dir.is_dir()

    # Explicitly install into the project, then uninstall.
    _install(client, token, project_id, dataset_id)
    assert dataset_id in _dataflow_dataset_ids(client, token, project_id)

    resp = client.delete(
        f"/api/dataflows/{project_id}/datasets/{dataset_id}",
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)

    # Ref removed, but the account-level asset survives (installable again).
    assert dataset_id not in _dataflow_dataset_ids(client, token, project_id)
    assert account_dir.is_dir(), "uninstall must not delete the account-level dataset"


def _an_installed_output(client, bearer, node_id: str) -> tuple[str, str]:
    """A dataflow that lists a node's output, installed from its account's
    store: the dataflow's id and the output's."""
    project_id = create_project(client, bearer, name="Uninstall now")
    output = store_sandbox_artifact(pd.DataFrame({"a": [1]}))
    save_project_with_output(client, bearer, project_id, output, node_id=node_id)
    dataset_id = computed_dataset_id(node_id, project_id)
    _install(client, bearer, project_id, dataset_id)
    assert dataset_id in _dataflow_dataset_ids(client, bearer, project_id)
    return project_id, dataset_id


@pytest.mark.parametrize(("words", "status"), SQLITE_REFUSALS, ids=["full", "disk-io", "read-only"])
def test_an_uninstall_whose_dataflows_row_sqlite_refuses_answers_503_where_it_cannot_be_done_now_else_500(
    client, user_and_token, monkeypatch, words, status,
):
    """Remove from project of a node's output, whose write of the dataflow's
    list takes the output out, and whose write of the dataflow's row, its
    updated date, which follows, SQLite then refuses for no room or an
    input or output error, answers 503 in the words of the app's last
    handler, which say Curio could not finish this now, and SQLite's
    reason, naming no statement. A refusal of any other kind, as of a
    database opened read-only, answers 500 with SQLite's error, as before.
    Either way the dataflow no longer lists the output, and the account
    keeps it."""
    _, bearer = user_and_token
    node_id = "row-node"
    project_id, dataset_id = _an_installed_output(client, bearer, node_id)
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

    resp = client.delete(f"/api/dataflows/{project_id}/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert [at for at, _said in refused_rows] == [project_id], "the uninstall never came to write the dataflow's row"
    assert (resp.status_code, resp.get_json()) == (
        status, {"error": f"Curio could not finish this now: {words}." if status == 503 else refused_rows[0][1]},
    ), resp.get_data(as_text=True)
    monkeypatch.setattr(projects_repositories, "upsert_project", writes)
    assert dataset_id not in _dataflow_dataset_ids(client, bearer, project_id)
    assert _account_dir(node_id, project_id).is_dir(), "the uninstall deleted the account-level dataset"


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EDQUOT, errno.EIO], ids=["ENOSPC", "EDQUOT", "EIO"])
def test_an_uninstall_whose_dataflows_list_cannot_be_written_now_answers_503_and_keeps_it_listed(
    client, user_and_token, monkeypatch, number,
):
    """Remove from project of a node's output, whose write of the
    dataflow's list finds no room on the disk or within its quota, or meets
    an input or output error, as the dataflow's log refuses its append,
    answers 503 in the words of the app's last handler, which say Curio
    could not finish this now, and why, naming no file; the dataflow still
    lists the output. The same Remove made again takes it out."""
    _, bearer = user_and_token
    project_id, dataset_id = _an_installed_output(client, bearer, "list-node")
    stopped = the_dataflows_log_stopped(monkeypatch, number)

    resp = client.delete(f"/api/dataflows/{project_id}/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert len(stopped) == 1, "the uninstall never came to write the dataflow's list"
    assert (resp.status_code, resp.get_json()) == (
        503, {"error": f"Curio could not finish this now: {os.strerror(number)}."},
    ), resp.get_data(as_text=True)
    assert dataset_id in _dataflow_dataset_ids(client, bearer, project_id)

    again = client.delete(f"/api/dataflows/{project_id}/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert again.status_code == 200, again.get_data(as_text=True)
    assert dataset_id not in _dataflow_dataset_ids(client, bearer, project_id)


@pytest.mark.parametrize(
    "failure",
    [
        lambda file: OSError(f"{Path(file).name} could not be opened"),
        lambda file: ValueError("I/O operation on closed file."),
    ],
    ids=["an-error-with-no-number", "not-an-os-error"],
)
def test_an_uninstall_whose_dataflows_log_fails_for_another_reason_answers_500_and_keeps_it_listed(
    client, user_and_token, monkeypatch, failure,
):
    """Remove from project of a node's output, whose write of the
    dataflow's list fails as the dataflow's log refuses its append for a
    reason that is no full disk and no input or output error, an error that
    has no number among them, answers 500 in the words of the log's
    refusal, which say the change could not be added to the dataflow's
    log, and never that Curio could not finish this now for an input or
    output error; the dataflow still lists the output. The same Remove
    made again takes it out."""
    _, bearer = user_and_token
    project_id, dataset_id = _an_installed_output(client, bearer, "log-node")
    stopped = the_dataflows_log_failed(monkeypatch, failure)

    resp = client.delete(f"/api/dataflows/{project_id}/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert len(stopped) == 1, "the uninstall never came to write the dataflow's list"
    assert (resp.status_code, resp.get_json()) == (
        500, {"error": f"dataflow {project_id}: a change could not be added to its update log"},
    ), resp.get_data(as_text=True)
    assert dataset_id in _dataflow_dataset_ids(client, bearer, project_id)

    again = client.delete(f"/api/dataflows/{project_id}/datasets/{dataset_id}", headers=auth_headers(bearer))

    assert again.status_code == 200, again.get_data(as_text=True)
    assert dataset_id not in _dataflow_dataset_ids(client, bearer, project_id)


def test_delete_computed_removes_account_dir_and_refs(client, user_and_token):
    _, token = user_and_token
    project_id = create_project(client, token, name="Delete asset")
    node_id = "del-node"
    deleted = store_sandbox_artifact(pd.DataFrame({"a": [1]}))
    save_project_with_output(client, token, project_id, deleted, node_id=node_id)

    dataset_id = computed_dataset_id(node_id, project_id)
    account_dir = _account_dir(node_id, project_id)
    assert account_dir.is_dir()

    # Install it, then delete from the catalog.
    _install(client, token, project_id, dataset_id)
    assert dataset_id in _dataflow_dataset_ids(client, token, project_id)

    resp = client.delete(
        f"/api/datasets/{dataset_id}", headers=auth_headers(token)
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["deleted"] is True
    assert body["failedDirs"] == []
    assert project_id in body["removedFrom"]

    # Account dir gone AND the project ref removed.
    assert not account_dir.exists(), "delete must remove the account-store folder"
    assert dataset_id not in _dataflow_dataset_ids(client, token, project_id)

    # No longer browsable account-level.
    catalog = client.get(
        "/api/datasets/catalog?includeHub=true", headers=auth_headers(token)
    ).get_json()
    assert not any(i["id"] == dataset_id for i in catalog["items"])


def test_delete_missing_dataset_404(client, user_and_token):
    _, token = user_and_token
    resp = client.delete(
        "/api/datasets/computed.nope.ghost", headers=auth_headers(token)
    )
    assert resp.status_code == 404


def test_delete_reports_leftover_dirs(client, user_and_token, monkeypatch):
    """#173: when rmtree can't actually remove the folder (a locked/mmapped file
    on Windows), the API must say so instead of a hardcoded success."""
    _, token = user_and_token
    project_id = create_project(client, token, name="Locked delete")
    node_id = "locked-node"
    locked = store_sandbox_artifact(pd.DataFrame({"a": [1]}))
    save_project_with_output(client, token, project_id, locked, node_id=node_id)

    dataset_id = computed_dataset_id(node_id, project_id)
    account_dir = _account_dir(node_id, project_id)
    assert account_dir.is_dir()
    _install(client, token, project_id, dataset_id)

    # Portable stand-in for a Windows file lock: rmtree silently removes nothing.
    from utk_curio.backend.app.datasets.application import mutations
    monkeypatch.setattr(mutations.shutil, "rmtree", lambda *a, **k: None)

    resp = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["deleted"] is False
    assert body["failedDirs"] == [f"{dataset_id}@1"]
    # The ref strip already committed — the response still reports it.
    assert project_id in body["removedFrom"]
    assert account_dir.is_dir()

"""Deep Umbra on a pip install: listed, then fetched the first time a node runs it.

The pip package leaves out Deep Umbra's weights (``packages/model.scout.deep-umbra@1/
models/deep_umbra.onnx``, which its manifest names in ``downloadOnFirstUse``)
and keeps the rest of its model package. So a pip
install's Model Catalog lists the model as one that downloads on first use,
and a node that runs it, once its
package is in the user's store (seeded for the examples, or added), gets a
folder holding the package's manifest and the weights, fetched from GitHub on
that first run, as ``curio_load_model`` and the isolated sandbox's staging
read a model folder. DDRNet23-Slim's are left out too: its graph and the
external data beside it, both fetched into that folder.

No test opens a socket (``FakeGitHub``); the code under test is imported
inside each test.
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

import pytest

from utk_curio.backend.tests._support.left_out_files import (
    COMMIT,
    REPO,
    FakeGitHub,
    catalog_copy,
    url_of,
    write_record,
)

MODEL_ID = "model.scout.deep-umbra"
FOLDER = "packages/model.scout.deep-umbra@1"
WEIGHTS = f"{FOLDER}/models/deep_umbra.onnx"
CLONE = "https://github.com/urban-toolkit/curio"
DDRNET_ID = "model.curio.ddrnet23-slim"
DDRNET = "packages/model.curio.ddrnet23-slim@1"
#: DDRNet23-Slim's graph and the external data beside it, which the graph names.
DDRNET_FILES = [f"{DDRNET}/models/ddrnet23_slim.onnx", f"{DDRNET}/models/ddrnet23_slim.data"]


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def pip_packages(tmp_path, monkeypatch):
    """The package catalog as a pip install has it: Deep Umbra's model package
    without its weights, and the release's record of them."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    root = tmp_path / "site-packages"
    catalog_copy(FOLDER, root)
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(root / "packages"))
    monkeypatch.setattr(left_out_files, "RECORD_PATH", write_record(tmp_path / "record.json", [WEIGHTS]))
    assert (root / FOLDER / "manifest.json").is_file() and not (root / WEIGHTS).exists()
    return root


@pytest.fixture()
def pip_ddrnet(tmp_path, monkeypatch):
    """DDRNet23-Slim's package as a pip install has it: without its graph and
    the external data beside it, and the release's record of both."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    root = tmp_path / "site-packages"
    catalog_copy(DDRNET, root)
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(root / "packages"))
    monkeypatch.setattr(left_out_files, "RECORD_PATH", write_record(tmp_path / "record.json", DDRNET_FILES))
    assert (root / DDRNET / "manifest.json").is_file()
    assert not any((root / repo_path).exists() for repo_path in DDRNET_FILES)
    return root


def _capture_sandbox(monkeypatch):
    from utk_curio.backend.app.execution import node_exec

    sent = []

    class Reply:
        status_code = 200

        def json(self):
            return {"stdout": [], "stderr": "", "output": {"path": "", "dataType": "str"}}

    monkeypatch.setattr(
        node_exec, "sandbox_request", lambda method, path, **kw: sent.append(json.loads(kw["data"])) or Reply()
    )
    return sent


def _add(user, pip_packages, folder: str = FOLDER) -> None:
    """Deep Umbra's package, or the package in *folder*, in *user*'s store, as
    the examples' seeding puts it there on a pip install: a copy without the
    weights."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.projects.services import _user_dir_key

    install_package_from_directory(_user_dir_key(user), pip_packages / folder)


def _run(client, auth, model_id: str = MODEL_ID):
    return client.post("/processPythonCode", headers=auth, json={
        "code": f'model = curio_load_model("{model_id}")\nreturn 1',
        "nodeType": "PYTHON_COMPUTATION",
        "input": "",
    })


def _listed(client, auth, route: str, model_id: str = MODEL_ID) -> dict:
    resp = client.get(route, headers=auth)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    rows = {row["packageId"]: row for row in resp.get_json()["packages"]}
    assert model_id in rows, sorted(rows)
    return rows[model_id]


def test_the_model_catalog_lists_a_left_out_model_before_fetching_it(client, auth, pip_packages, monkeypatch):
    """Listed with its weights' size, and said to download on first use, with
    nothing downloaded to say so."""
    github = FakeGitHub().serve(monkeypatch)

    row = _listed(client, auth, "/api/packages/catalog?kind=model")

    assert row["kind"] == "model"
    assert row["model"]["sizeBytes"] == (REPO / WEIGHTS).stat().st_size
    assert row["model"]["downloadsOnFirstUse"] is True
    assert github.urls == []


def test_a_left_out_model_no_longer_downloads_on_first_use_once_fetched(
    client, auth, user_and_token, pip_packages, monkeypatch,
):
    """The account's copy says so too, until a node has fetched the weights."""
    FakeGitHub().serve(monkeypatch)
    _capture_sandbox(monkeypatch)
    _add(user_and_token[0], pip_packages)
    assert _listed(client, auth, "/api/packages?kind=model")["model"]["downloadsOnFirstUse"] is True

    resp = _run(client, auth)

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _listed(client, auth, "/api/packages?kind=model")["model"]["downloadsOnFirstUse"] is False
    assert _listed(client, auth, "/api/packages/catalog?kind=model")["model"]["downloadsOnFirstUse"] is False


def test_a_node_fetches_a_left_out_model_into_a_folder_it_loads(
    client, auth, user_and_token, pip_packages, monkeypatch,
):
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    github = FakeGitHub().serve(monkeypatch)
    sent = _capture_sandbox(monkeypatch)
    _add(user_and_token[0], pip_packages)

    for _ in range(2):
        resp = _run(client, auth)
        assert resp.status_code == 200, resp.get_data(as_text=True)

    assert len(sent) == 2
    folder = Path(sent[0]["models"][MODEL_ID])
    assert sent[1]["models"][MODEL_ID] == str(folder)
    assert folder == left_out_files.fetched_root(COMMIT) / FOLDER
    assert (folder / "models" / "deep_umbra.onnx").read_bytes() == (REPO / WEIGHTS).read_bytes()
    assert (folder / "manifest.json").read_bytes() == (REPO / FOLDER / "manifest.json").read_bytes()
    manifest = load_package_manifest(folder)
    assert (manifest.package_id, manifest.model.entry) == (MODEL_ID, "models/deep_umbra.onnx")
    # Fetched on the first run only.
    assert github.urls == [url_of(WEIGHTS)]


def test_a_node_fetches_an_onnx_graph_and_its_external_data_into_a_folder_onnxruntime_opens(
    client, auth, user_and_token, pip_ddrnet, monkeypatch,
):
    """DDRNet23-Slim's graph keeps its weights in an external-data file beside
    it. The Model Catalog lists both files' size and says the model downloads
    on first use; a node's first run fetches both into one folder, from which
    onnxruntime opens the model, its external data found beside the graph;
    the next run fetches nothing, and the catalog no longer says so."""
    import onnxruntime as ort

    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    github = FakeGitHub().serve(monkeypatch)
    sent = _capture_sandbox(monkeypatch)
    _add(user_and_token[0], pip_ddrnet, DDRNET)
    row = _listed(client, auth, "/api/packages/catalog?kind=model", DDRNET_ID)
    assert row["model"]["sizeBytes"] == sum((REPO / repo_path).stat().st_size for repo_path in DDRNET_FILES)
    assert row["model"]["downloadsOnFirstUse"] is True

    for _ in range(2):
        resp = _run(client, auth, DDRNET_ID)
        assert resp.status_code == 200, resp.get_data(as_text=True)

    assert len(sent) == 2
    folder = Path(sent[0]["models"][DDRNET_ID])
    assert sent[1]["models"][DDRNET_ID] == str(folder)
    assert folder == left_out_files.fetched_root(COMMIT) / DDRNET
    for repo_path in DDRNET_FILES:
        fetched = folder / "models" / PurePosixPath(repo_path).name
        assert fetched.read_bytes() == (REPO / repo_path).read_bytes(), repo_path
    # Fetched on the first run only.
    assert sorted(github.urls) == sorted(url_of(repo_path) for repo_path in DDRNET_FILES)
    assert _listed(client, auth, "/api/packages/catalog?kind=model", DDRNET_ID)["model"]["downloadsOnFirstUse"] is False

    session = ort.InferenceSession(str(folder / "models" / "ddrnet23_slim.onnx"), providers=["CPUExecutionProvider"])
    assert session.get_inputs() and session.get_outputs()


def test_a_failed_model_download_fails_the_node_with_what_failed(
    client, auth, user_and_token, pip_packages, monkeypatch,
):
    """The node fails with the download's own error, and the sandbox is not
    asked to run it."""
    FakeGitHub(fail=OSError("Network is unreachable")).serve(monkeypatch)
    sent = _capture_sandbox(monkeypatch)
    _add(user_and_token[0], pip_packages)

    resp = _run(client, auth)

    assert resp.status_code == 200, resp.get_data(as_text=True)
    reply = resp.get_json()
    assert not reply["output"].get("path"), reply
    for words in (WEIGHTS, url_of(WEIGHTS), "Network is unreachable", CLONE):
        assert words in reply["stderr"], reply["stderr"]
    assert sent == []


def test_a_failed_model_download_fails_an_agents_run_of_the_node_with_what_failed(
    tmp_curio, pip_packages, monkeypatch,
):
    """An agent's run of the node (``execution/runner.py``) fails it with the
    download's own error too, and journals it: the sandbox is not asked,
    where it would only say the model is not one of the account's."""
    from utk_curio.backend.app.execution import runner, runtime_journal
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    FakeGitHub(fail=OSError("Network is unreachable")).serve(monkeypatch)
    install_package_from_directory("4242", pip_packages / FOLDER)
    asked = []
    spec = {"dataflow": {"edges": [], "nodes": [{
        "id": "shade", "type": "curio.builtin/python-computation", "goal": "shade the streets",
        "content": f'model = curio_load_model("{MODEL_ID}")\nreturn 1',
    }]}}

    report = runner.run_through_node(
        "4242", "p-umbra", spec, "shade",
        exec_fn=lambda endpoint, payload: asked.append(payload) or {
            "stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "int"},
        },
    )

    assert asked == [], "the sandbox was asked to run a node whose model could not be downloaded"
    assert (report["ok"], report["blocker"], report["error"]) == (False, "shade", "node 'shade' failed"), report
    stderr = report["nodes"]["shade"]["stderrTail"]
    for words in (WEIGHTS, url_of(WEIGHTS), "Network is unreachable", CLONE):
        assert words in stderr, stderr
    record = runtime_journal.read_record("4242", "p-umbra", "shade")
    assert (record["status"], record["stderrTail"], record["validation"]) == ("error", stderr, True), record

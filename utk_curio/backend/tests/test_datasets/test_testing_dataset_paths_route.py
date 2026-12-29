"""``/api/testing/dataset-paths`` — the mapping the e2e ground truth runs on.

The e2e harness computes each workflow's expected output by POSTing node code
straight to the sandbox's ``/exec``, bypassing the backend on purpose so the
comparison stays independent. That means it also has to supply the
``dataset_paths`` mapping ``/processPythonCode`` would normally attach, and for
a while it built that mapping itself by scanning ``datasets/`` in the pytest
process.

That is only correct while the sandbox shares a filesystem with the test
runner. Against a compose stack under ``CURIO_E2E_USE_EXISTING`` it does not:
the harness handed the sandbox host paths like
``/home/runner/work/curio/curio/datasets/...`` for files the sandbox sees at
``/app/datasets/...``, and all six curated examples whose loaders resolve a
dataset by id died on ``FileNotFoundError``. It cost a full 24-minute e2e job
to learn that, which is why the property is pinned here instead.

The claim these tests make is the one that was violated: **the server resolves
the path, in the server's own filesystem, through the real catalog service**.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.app.datasets.domain.code_refs import MAX_DATASET_IDS
from utk_curio.backend.app.testing import routes as testing_routes
from utk_curio.backend.tests.dataset_catalog_coverage import catalog_datasets


def _post(client, body):
    return client.post(
        "/api/testing/dataset-paths",
        data=json.dumps(body),
        content_type="application/json",
    )


def _loader_code(*dataset_ids: str) -> str:
    """Node code shaped like the generated loaders the examples actually use."""
    return "\n".join(
        f'path_{i} = curio_data_path("{dataset_id}")'
        for i, dataset_id in enumerate(dataset_ids)
    )


class TestResolvesTheCommittedCatalog:
    def test_every_committed_dataset_resolves_to_a_real_file(self, client):
        """No install, no dataflow id — the path a seeded example takes.

        Parametrizing would hide the interesting case: the harness sends ONE
        request per node, and a loader may name several datasets, so they have
        to resolve together in a single pass. One node's code names at most
        ``MAX_DATASET_IDS`` of them (the cap the execution path shares), and
        the catalog holds more than that, so the catalog goes as loaders of
        that many ids each, every one resolving whole in its single pass.
        """
        datasets = catalog_datasets()
        assert datasets, "no committed datasets; this test would be vacuous"

        paths = {}
        for start in range(0, len(datasets), MAX_DATASET_IDS):
            batch = {d.dataset_id for d in datasets[start:start + MAX_DATASET_IDS]}
            resp = _post(client, {"code": _loader_code(*sorted(batch))})
            assert resp.status_code == 200
            resolved = resp.get_json()["paths"]
            assert set(resolved) == batch, f"unresolved: {sorted(batch - set(resolved))}"
            paths.update(resolved)

        assert set(paths) == {d.dataset_id for d in datasets}
        for dataset in datasets:
            assert Path(paths[dataset.dataset_id]).samefile(dataset.data_file)

    def test_the_path_is_absolute_and_the_servers_own(self, client):
        """The whole point: the caller must not have to know where the files are.

        A relative path would resolve against whatever cwd the sandbox happens
        to have, and a path built by the caller would be in the caller's
        filesystem — which is exactly the bug this route exists to remove.
        """
        dataset = catalog_datasets()[0]
        paths = _post(client, {"code": _loader_code(dataset.dataset_id)}).get_json()[
            "paths"
        ]
        resolved = Path(paths[dataset.dataset_id])
        assert resolved.is_absolute()
        assert resolved.is_file()

    def test_a_collection_resolves_to_its_files_too(self, client):
        """The harness also sends what ``curio_load_collection`` needs: where the
        collection's files are, and where a node writes what it derives."""
        code = 'media = curio_load_collection("data.curio.storage-orthos")'
        body = _post(client, {"code": code}).get_json()
        assert set(body["paths"]) == {"data.curio.storage-orthos"}
        entry = body["collections"]["data.curio.storage-orthos"]
        assert entry["kind"] == "rasters"
        assert (Path(entry["root"]) / "orthos" / "2024" / "tile_0001.tif").is_file()
        assert body["mediaDir"]

    def test_without_sign_in_it_resolves_as_the_guest_the_browser_runs_as(
        self, client, user_and_token, monkeypatch
    ):
        """A stack with ``CURIO_NO_AUTH`` runs every node as the shared guest,
        so the files a node derives land in a run's folder of the guest's
        media folder; the harness's run has to write in the guest's too, or
        it reads the collection as another account. Each resolution is a run
        of its own, with a folder of its own (``media_dirs.derived_root``):
        the media folder holding it is the account's."""
        from utk_curio.backend import config

        def account_of(media_dir: str) -> Path:
            """The media folder a run's folder (``<media>/kept/<name>``) is in."""
            return Path(media_dir).parent.parent

        user, _token = user_and_token
        code = 'media = curio_load_collection("data.curio.storage-orthos")'
        signed_in = _post(client, {"code": code, "username": user.username}).get_json()["mediaDir"]
        guest = _post(client, {"code": code}).get_json()["mediaDir"]
        assert account_of(signed_in) != account_of(guest)
        monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
        assert account_of(_post(client, {"code": code, "username": user.username}).get_json()["mediaDir"]) == (
            account_of(guest)
        )

    def test_a_folder_the_code_names_by_its_path_comes_as_that_path(self, client, tmp_path):
        """A run gives the sandbox the paths a node's code names beside its
        datasets (``named_paths``): without them the harness's own run of such
        a node fails."""
        code = f'return curio_data_path("{tmp_path.as_posix()}")'
        assert _post(client, {"code": code}).get_json()["paths"] == {tmp_path.as_posix(): tmp_path.as_posix()}

    def test_code_without_a_call_costs_nothing(self, client):
        resp = _post(client, {"code": "return 1 + 1"})
        assert resp.status_code == 200
        assert resp.get_json()["paths"] == {}

    def test_an_unknown_id_is_omitted_rather_than_an_error(self, client):
        """Fail-open, matching production: the sandbox raises the per-id error.

        The harness turns the omission into a named assertion of its own, so
        nothing is swallowed — but this route must not 500 on a typo.
        """
        dataset = catalog_datasets()[0]
        resp = _post(
            client, {"code": _loader_code(dataset.dataset_id, "no.such.dataset")}
        )
        assert resp.status_code == 200
        assert set(resp.get_json()["paths"]) == {dataset.dataset_id}

    def test_an_id_carrying_its_major_does_not_resolve(self, client):
        """``curio_data_path`` takes the bare id; ``<id>@1`` is a miss.

        Same distinction ``test_example_dataset_palette`` pins for the service.
        Asserted here too because the harness's own error message tells authors
        about it, and that message is only right while this stays true.
        """
        dataset = catalog_datasets()[0]
        paths = _post(
            client, {"code": _loader_code(dataset.manifest.dir_name)}
        ).get_json()["paths"]
        assert paths == {}


class TestResolvesModels:
    def test_a_model_the_harness_account_holds_resolves_as_execution_resolves_it(self, client):
        """Example 10's nodes call ``curio_load_model``: without the folder the
        harness's ``/exec`` ran them with no model, and the node failed. Models
        behave like nodes, so the folder comes from the store of the account
        the harness runs as (the shared guest's, seeded with the examples'
        packages on a stack): none before DDRNet23-Slim's package is there, its
        weights where they ship once it is."""
        from utk_curio.backend.app.common.user_storage import GUEST_KEY
        from utk_curio.backend.app.execution.node_exec import resolve_models_for
        from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

        code = 'model = curio_load_model("model.curio.ddrnet23-slim")'
        assert _post(client, {"code": code}).get_json()["models"] == {}

        repo = Path(__file__).resolve().parents[4]
        install_package_from_directory(GUEST_KEY, repo / "packages" / "model.curio.ddrnet23-slim@1")
        models = _post(client, {"code": code}).get_json()["models"]
        assert set(models) == {"model.curio.ddrnet23-slim"}
        folder = Path(models["model.curio.ddrnet23-slim"])
        assert (folder / "manifest.json").is_file() and (folder / "models" / "ddrnet23_slim.onnx").is_file()
        assert models == resolve_models_for(code, GUEST_KEY)

    def test_code_naming_no_model_resolves_none(self, client):
        assert _post(client, {"code": _loader_code()}).get_json()["models"] == {}


class TestTheRouteIsGatedLikeItsSiblings:
    def test_refused_when_curio_testing_is_unset(self, client, monkeypatch):
        monkeypatch.setattr(testing_routes, "_is_testing", lambda: False)
        assert _post(client, {"code": "x"}).status_code == 404

    def test_refused_in_production(self, client, monkeypatch):
        monkeypatch.setattr(testing_routes, "_is_dev", lambda: False)
        assert _post(client, {"code": "x"}).status_code == 404

    @pytest.mark.parametrize("code", [5, None, ["x"], {"a": 1}])
    def test_code_must_be_a_string(self, client, code):
        resp = _post(client, {"code": code})
        if code is None:
            # Absent is legitimate and means "nothing to scan".
            assert resp.status_code == 200
        else:
            assert resp.status_code == 400

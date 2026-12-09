"""The reads a Discovery source's add asks the sandbox's ``/read`` for name
the account the add is for, as its node runs name it: a storage source's
shapefile, converted to GeoParquet, and its geo files, combined into one
table. An add runs on a job's thread, which serves no request, so the add
names its account itself (``storage_acquire.StorageAcquire``). The backend
names it in the ``X-Curio-Account`` header (``sandbox_client.sandbox_request``),
and the sandbox makes the read as that account's system account.

The sandbox here is this process's, run with its isolation off
(``test_dataset_reads_name_their_account.heard_by_this_sandbox``).
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests.test_datasets.test_dataset_reads_name_their_account import heard_by_this_sandbox
from utk_curio.backend.tests.test_discovery.conftest import write_files
from utk_curio.backend.tests.test_discovery.test_storage_add_path import a_source, added, shapefile_parts


@pytest.fixture(autouse=True)
def _fresh():
    from utk_curio.backend.app.discovery.application import scan

    scan.listings.reset()
    yield
    scan.listings.reset()


def _signed_in(user_and_token) -> dict:
    return {"Authorization": f"Bearer {user_and_token[1]}"}


def test_a_storage_sources_shapefile_is_read_for_the_account_that_adds_it(
    client, user_and_token, app, discovery_dir, tmp_path, monkeypatch,
):
    user, _ = user_and_token
    folder = write_files(tmp_path / "f", {f"city/roads{suffix}": data for suffix, data in shapefile_parts(tmp_path).items()})
    a_source(discovery_dir, folder, [
        {"id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/roads.shp"}
    ])
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    dataset = added(client, _signed_in(user_and_token), "roads")

    assert dataset["format"] == "parquet"
    assert heard and heard == [str(user.id)] * len(heard), heard


def test_a_storage_sources_geo_files_are_combined_for_the_account_that_adds_them(
    client, user_and_token, app, discovery_dir, tmp_path, monkeypatch,
):
    user, _ = user_and_token

    def point(x):
        return json.dumps({"type": "FeatureCollection", "features": [{
            "type": "Feature", "properties": {"n": x}, "geometry": {"type": "Point", "coordinates": [x, 1.0]},
        }]})

    folder = write_files(tmp_path / "geo", {"2023/p.geojson": point(1), "2024/p.geojson": point(2)})
    a_source(discovery_dir, folder, [
        {"id": "p", "name": "P", "kind": "table", "format": "geojson", "path": "{year:int}/p.geojson"}
    ])
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    dataset = added(client, _signed_in(user_and_token), "p")

    assert dataset["format"] == "parquet"
    assert heard and heard == [str(user.id)] * len(heard), heard

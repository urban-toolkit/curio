from __future__ import annotations

import io
import json
from utk_curio.backend.app.common.user_storage import users_base


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def test_imported_dataset_lists_as_standalone_catalog_item(
    client, user_and_token, tmp_path, monkeypatch
):
    """An import with no open dataflow registers a standalone catalog item that
    shows up in the browse listing (include_hub) as not-installed."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    imp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(b"a,b\n1,2\n"), "cities.csv")},
        content_type="multipart/form-data",
    )
    assert imp.status_code == 201, imp.get_data(as_text=True)
    imported_id = imp.get_json()["id"]

    resp = client.get("/api/datasets/catalog", headers=_auth(token))
    assert resp.status_code == 200
    items = {item["id"]: item for item in resp.get_json()["items"]}
    assert imported_id in items, "imported dataset should be listed account-level"
    assert items[imported_id]["installed"] is False
    assert items[imported_id]["origin"] == "imported"


def test_import_does_not_auto_install_and_explicit_install_attaches(
    client, user_and_token, tmp_path, monkeypatch
):
    """Register-only import: even with a dataflow open, importing does not write
    a project ref; an explicit install attaches it, and it stays registered
    (visible, not-installed) in a different dataflow."""
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
        create_project,
    )

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    project_id = create_project(client, token, name="Decouple import")

    # Import WITH the dataflow open — must not auto-attach.
    imp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}", "X-Curio-Dataflow": project_id},
        data={
            "file": (io.BytesIO(b"a,b\n1,2\n"), "roads.csv"),
            "dataflowId": project_id,
        },
        content_type="multipart/form-data",
    )
    assert imp.status_code == 201, imp.get_data(as_text=True)
    imported = imp.get_json()
    imported_id = imported["id"]
    assert imported["installed"] is False

    # It lists for the open dataflow but as not-installed.
    listed = client.get(
        f"/api/datasets/catalog?dataflowId={project_id}", headers=_auth(token)
    ).get_json()["items"]
    row = next((i for i in listed if i["id"] == imported_id), None)
    assert row is not None and row["installed"] is False

    # Explicit install attaches it to this dataflow.
    inst = client.post(
        f"/api/dataflows/{project_id}/datasets/install",
        headers=_auth(token),
        data=json.dumps({"datasetId": imported_id}),
    )
    assert inst.status_code in (200, 201), inst.get_data(as_text=True)

    after = client.get(
        f"/api/datasets/catalog?dataflowId={project_id}", headers=_auth(token)
    ).get_json()["items"]
    row = next((i for i in after if i["id"] == imported_id), None)
    assert row is not None and row["installed"] is True

    # In a different dataflow it is registered but not installed.
    other_id = create_project(client, token, name="Other flow")
    other = client.get(
        f"/api/datasets/catalog?dataflowId={other_id}", headers=_auth(token)
    ).get_json()["items"]
    row = next((i for i in other if i["id"] == imported_id), None)
    assert row is not None and row["installed"] is False


def _osm_geo_available() -> bool:
    try:
        import geopandas  # noqa: F401
        import pyogrio
    except Exception:
        return False
    try:
        return bool(pyogrio.list_drivers().get("OSM"))
    except Exception:
        return False


def _sample_pbf() -> Path:
    from pathlib import Path as _P

    # repo_root/docs/examples/data/<file>.osm.pbf
    root = _P(__file__).resolve().parents[4]
    return root / "docs" / "examples" / "data" / "back_bay.osm.pbf"


def test_import_osm_pbf_creates_one_dataset_per_layer(
    client, user_and_token, tmp_path, monkeypatch
):
    """Importing an OSM PBF registers one standalone GeoParquet dataset per
    non-empty OSM layer (register-only)."""
    import pytest

    if not _osm_geo_available():
        pytest.skip("geopandas/pyogrio with the GDAL OSM driver is not available")
    pbf = _sample_pbf()
    # An assertion, not a skip: the OSM extract is committed on purpose and
    # stays under docs/examples/data even though the tabular, vector and raster
    # example inputs moved into the Data Catalog (a .pbf is not a catalog
    # format, and the browser fetches it from the unauthenticated /file/
    # route). If someone tidying that directory deletes it, a skip here would
    # lose all OSM-import coverage in silence. The _osm_geo_available() guard
    # above stays a skip -- that one is a genuine optional-dependency gate.
    assert pbf.is_file(), (
        f"the OSM import fixture is missing at {pbf}; it is committed "
        f"deliberately and this suite is the only coverage of PBF import"
    )

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    resp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(pbf.read_bytes()), "back_bay.osm.pbf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    item = resp.get_json()
    assert item["format"] == "parquet"
    assert item["origin"] == "imported"
    assert item["installed"] is False
    assert (item.get("featureCount") or 0) > 0
    layer_count = item.get("importedDatasetCount")
    assert isinstance(layer_count, int) and layer_count >= 2

    # Every layer is a distinct standalone catalog item titled "back_bay (<layer>)".
    listed = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()["items"]
    layer_items = [i for i in listed if (i.get("title") or "").startswith("back_bay (")]
    assert len(layer_items) == layer_count
    assert all(i["installed"] is False and i["format"] == "parquet" for i in layer_items)
    # All layers share one group id and carry their own layer name.
    group_ids = {i.get("groupId") for i in layer_items}
    assert len(group_ids) == 1 and next(iter(group_ids))
    assert all(i.get("layerName") for i in layer_items)
    assert item.get("groupId") == next(iter(group_ids))
    # The primary item previews as a real, homogeneous-geometry table.
    preview = client.get(
        f"/api/datasets/{item['id']}/preview", headers=_auth(token)
    )
    assert preview.status_code == 200, preview.get_data(as_text=True)
    assert (preview.get_json().get("totalRows") or 0) > 0


def test_osm_group_card_detail_and_install_all(
    client, user_and_token, tmp_path, monkeypatch
):
    """The per-layer OSM datasets present as one bundle-shaped group: grouped
    listing shows a single card, the group previews as tabbed parts, and
    installing the group id attaches every layer."""
    import pytest

    if not _osm_geo_available():
        pytest.skip("geopandas/pyogrio with the GDAL OSM driver is not available")
    pbf = _sample_pbf()
    # An assertion, not a skip: the OSM extract is committed on purpose and
    # stays under docs/examples/data even though the tabular, vector and raster
    # example inputs moved into the Data Catalog (a .pbf is not a catalog
    # format, and the browser fetches it from the unauthenticated /file/
    # route). If someone tidying that directory deletes it, a skip here would
    # lose all OSM-import coverage in silence. The _osm_geo_available() guard
    # above stays a skip -- that one is a genuine optional-dependency gate.
    assert pbf.is_file(), (
        f"the OSM import fixture is missing at {pbf}; it is committed "
        f"deliberately and this suite is the only coverage of PBF import"
    )

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    imp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(pbf.read_bytes()), "back_bay.osm.pbf")},
        content_type="multipart/form-data",
    )
    assert imp.status_code == 201, imp.get_data(as_text=True)
    group_id = imp.get_json()["groupId"]
    layer_count = imp.get_json()["importedDatasetCount"]
    assert group_id and layer_count >= 2

    # Grouped listing (drawer): one bundle card for the group, no loose layers.
    grouped = client.get(
        "/api/datasets/catalog?groupOsm=true", headers=_auth(token)
    ).get_json()["items"]
    group_cards = [i for i in grouped if i["id"] == group_id]
    assert len(group_cards) == 1
    assert group_cards[0]["format"] == "osm"
    assert group_cards[0]["title"] == "back_bay"
    assert not [i for i in grouped if i.get("groupId") == group_id and i["id"] != group_id]

    # Ungrouped listing (palette): individual layers, no group card.
    flat = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()["items"]
    layer_ids = {i["id"] for i in flat if i.get("groupId") == group_id}
    assert len(layer_ids) == layer_count
    assert not [i for i in flat if i["id"] == group_id]
    # The group card exposes the real per-layer ids for client-side install.
    assert set(group_cards[0]["groupLayerIds"]) == layer_ids

    # Group preview = one tabbed part per layer.
    overview = client.get(
        f"/api/datasets/{group_id}/preview", headers=_auth(token)
    ).get_json()
    assert overview["bundle"] is True
    assert len(overview["parts"]) == layer_count
    assert all(p.get("label") for p in overview["parts"])
    part0 = client.get(
        f"/api/datasets/{group_id}/preview?part=0", headers=_auth(token)
    ).get_json()
    assert part0["bundle"] is True and part0["partIndex"] == 0

    # Save a project, then "install all layers" via the group id.
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import create_project

    project_id = create_project(client, token, name="OSM group install")
    inst = client.post(
        f"/api/dataflows/{project_id}/datasets/install",
        headers=_auth(token),
        data=json.dumps({"datasetId": group_id}),
    )
    assert inst.status_code in (200, 201), inst.get_data(as_text=True)

    after = client.get(
        f"/api/datasets/catalog?groupOsm=true&dataflowId={project_id}",
        headers=_auth(token),
    ).get_json()["items"]
    grp = next(i for i in after if i["id"] == group_id)
    assert grp["installed"] is True
    # Every underlying layer is now installed in the dataflow.
    flat_after = client.get(
        f"/api/datasets/catalog?dataflowId={project_id}", headers=_auth(token)
    ).get_json()["items"]
    assert all(
        i["installed"] is True
        for i in flat_after
        if i.get("groupId") == group_id
    )


def test_a_delete_of_a_layer_groups_id_names_its_layers_and_deletes_nothing(
    client, user_and_token, tmp_path, monkeypatch
):
    """``DELETE /api/datasets/<group id>`` of a GeoPackage's two layers
    answers 404 in words that name each layer to delete by its own id, as the
    Data Catalog drawer's Delete on the group's card deletes them, and
    deletes nothing."""
    import geopandas as gpd
    import pandas as pd
    import pyogrio
    from shapely.geometry import Point

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    path = tmp_path / "chicago.gpkg"
    gpd.GeoDataFrame({"name": ["alpha"]}, geometry=[Point(-87.62, 41.88)], crs="EPSG:4326").to_file(
        path, layer="stops", driver="GPKG"
    )
    pyogrio.write_dataframe(pd.DataFrame({"code": ["a"]}), path, layer="lookup", driver="GPKG", append=True)
    imp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(path.read_bytes()), "chicago.gpkg")},
        content_type="multipart/form-data",
    )
    assert imp.status_code == 201, imp.get_data(as_text=True)
    group_id = imp.get_json()["groupId"]

    def layers() -> set:
        listed = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()["items"]
        return {i["id"] for i in listed if i.get("groupId") == group_id}

    made = layers()
    deleted = client.delete(f"/api/datasets/{group_id}", headers=_auth(token))

    assert len(made) == 2
    assert deleted.status_code == 404, deleted.get_data(as_text=True)
    words = deleted.get_json()["error"]
    lead = f"{group_id} names a group of layers, not a dataset: delete each of its layers by its own id: "
    assert words.startswith(lead) and words.endswith("."), words
    assert set(words[len(lead):-1].split(", ")) == made
    assert layers() == made


def test_a_usage_read_of_a_layer_groups_id_names_its_layers_as_its_delete_does(
    client, user_and_token, tmp_path, monkeypatch
):
    """``GET /api/datasets/<group id>/usage`` of a GeoPackage's two layers
    answers 404 in words that name each layer to ask the usage of by its own
    id, the layers ``DELETE /api/datasets/<group id>`` names, as the Data
    Catalog drawer's usage list on the group's card asks them; each layer's
    own usage read answers 200."""
    import geopandas as gpd
    import pandas as pd
    import pyogrio
    from shapely.geometry import Point

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    path = tmp_path / "chicago.gpkg"
    gpd.GeoDataFrame({"name": ["alpha"]}, geometry=[Point(-87.62, 41.88)], crs="EPSG:4326").to_file(
        path, layer="stops", driver="GPKG"
    )
    pyogrio.write_dataframe(pd.DataFrame({"code": ["a"]}), path, layer="lookup", driver="GPKG", append=True)
    imp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(path.read_bytes()), "chicago.gpkg")},
        content_type="multipart/form-data",
    )
    assert imp.status_code == 201, imp.get_data(as_text=True)
    group_id = imp.get_json()["groupId"]
    listed = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()["items"]
    made = {i["id"] for i in listed if i.get("groupId") == group_id}

    usage = client.get(f"/api/datasets/{group_id}/usage", headers=_auth(token))
    deleted = client.delete(f"/api/datasets/{group_id}", headers=_auth(token))
    own = {layer: client.get(f"/api/datasets/{layer}/usage", headers=_auth(token)) for layer in made}

    def named(answer, asked: str) -> set:
        words = answer.get_json()["error"]
        lead = f"{group_id} names a group of layers, not a dataset: {asked} each of its layers by its own id: "
        assert words.startswith(lead) and words.endswith("."), words
        return set(words[len(lead):-1].split(", "))

    assert len(made) == 2
    assert usage.status_code == 404, usage.get_data(as_text=True)
    assert named(usage, "ask the usage of") == made
    assert deleted.status_code == 404, deleted.get_data(as_text=True)
    assert named(deleted, "delete") == made
    for layer, answer in own.items():
        assert answer.status_code == 200, (layer, answer.get_data(as_text=True))
        assert answer.get_json() == {"dataflows": []}, (layer, answer.get_json())


def test_a_delete_of_a_shipped_layer_groups_id_answers_as_any_id_her_store_does_not_hold(
    client, user_and_token, tmp_path, monkeypatch
):
    """``DELETE /api/datasets/<group id>`` of a layer group the Data Catalog
    ships, none of whose layers is in the account's own store folders,
    answers 404 as a delete of any id her store does not hold does, and names
    no layer to delete."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    group_id = "osm.shipped"
    shipped = tmp_path / "catalog"
    ids = []
    for name in ("parks", "roads"):
        dataset_id = f"data.test.shipped-{name}"
        folder = shipped / f"{dataset_id}@1"
        (folder / "data").mkdir(parents=True)
        (folder / "data" / f"{name}.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        (folder / "manifest.json").write_text(json.dumps({
            "id": dataset_id,
            "name": f"Shipped {name}",
            "version": "1.0.0",
            "format": "csv",
            "description": f"The {name} of the example area.",
            "publisher": "Curio",
            "license": "MIT",
            "tags": ["csv"],
            "dataFile": f"data/{name}.csv",
            "compatibility": {"major": 1},
            "sourceLabel": "Curio",
            "groupId": group_id,
            "layerName": name,
        }), encoding="utf-8")
        ids.append(dataset_id)
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(shipped))
    listed = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()["items"]
    assert sorted(i["id"] for i in listed if i.get("groupId") == group_id and i.get("origin") == "hub") == ids

    deleted = client.delete(f"/api/datasets/{group_id}", headers=_auth(token))

    assert deleted.status_code == 404, deleted.get_data(as_text=True)
    assert deleted.get_json()["error"] == f"Dataset '{group_id}' was not found in your catalog"


def test_a_node_whose_code_loads_a_layer_group_by_its_id_uses_each_of_its_layers(
    client, user_and_token, tmp_path, monkeypatch
):
    """A loader whose code loads a GeoPackage's layer group by the group's
    own id, ``curio_load_data("<group id>")``, which reads each of its
    layers, uses each layer as a loader that names the layer's own id does:
    each layer's usage read lists its dataflow once, with the node wired
    after the loader as its consumer, in code alone (``codeOnly``), as the
    Data Catalog drawer's Delete and Remove questions and the group card's
    details read it, and each layer's card counts that consumer. A loader
    whose code names neither the group's id nor a layer's, but another
    group's and another dataset's, uses no layer (a control)."""
    import geopandas as gpd
    import pandas as pd
    import pyogrio
    from shapely.geometry import Point

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    path = tmp_path / "chicago.gpkg"
    gpd.GeoDataFrame({"name": ["alpha"]}, geometry=[Point(-87.62, 41.88)], crs="EPSG:4326").to_file(
        path, layer="stops", driver="GPKG"
    )
    pyogrio.write_dataframe(pd.DataFrame({"code": ["a"]}), path, layer="lookup", driver="GPKG", append=True)
    imp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(path.read_bytes()), "chicago.gpkg")},
        content_type="multipart/form-data",
    )
    assert imp.status_code == 201, imp.get_data(as_text=True)
    group_id = imp.get_json()["groupId"]
    for name, code in (
        ("Loads the group", f'layers = curio_load_data("{group_id}")\n'),
        ("Loads neither", 'layers = curio_load_data("gpkg.elsewhere")\nparks = curio_load_data("data.other.thing")\n'),
    ):
        made = client.post("/api/projects", data=json.dumps({"name": name, "spec": {"dataflow": {
            "name": name,
            "nodes": [
                {"id": "loader", "type": "curio.builtin/data-loading", "x": 0, "y": 0,
                 "content": code, "metadata": {"keywords": []}},
                {"id": "plot", "type": "VIS_VEGA", "x": 200, "y": 0},
            ],
            "edges": [{"source": "loader", "target": "plot"}],
            "datasets": [],
        }}, "outputs": []}), headers=_auth(token))
        assert made.status_code == 201, made.get_data(as_text=True)
    listed = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()["items"]
    counts = {i["id"]: i["consumerNodeCount"] for i in listed if i.get("groupId") == group_id}

    def flows(layer: str) -> list:
        answer = client.get(f"/api/datasets/{layer}/usage", headers=_auth(token))
        assert answer.status_code == 200, (layer, answer.get_data(as_text=True))
        return [(f["dataflowName"], [n["nodeId"] for n in f["nodes"]], f["codeOnly"])
                for f in answer.get_json()["dataflows"]]

    usage = {layer: flows(layer) for layer in counts}

    assert len(counts) == 2
    assert not [row for rows in usage.values() for row in rows if row[0] == "Loads neither"], usage
    assert usage == {layer: [("Loads the group", ["plot"], True)] for layer in counts}
    assert counts == {layer: 1 for layer in counts}


def test_import_pbf_reports_clear_error_when_geo_extras_missing(monkeypatch):
    """Without the geo stack the converter raises a user-facing OsmPbfError
    (surfaced as a 4xx by the route), never a raw ImportError."""
    from utk_curio.backend.app.datasets.install import osm_pbf

    def _boom():
        raise osm_pbf.OsmPbfError("geo extras missing")

    monkeypatch.setattr(osm_pbf, "_import_geo", _boom)
    import pytest

    with pytest.raises(osm_pbf.OsmPbfError):
        osm_pbf.convert_osm_pbf_layers(b"not-a-real-pbf", account=None)


def test_dataset_catalog_lists_hub_datasets(client, user_and_token, tmp_path, monkeypatch):
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    resp = client.get("/api/datasets/catalog", headers=_auth(token))

    assert resp.status_code == 200
    body = resp.get_json()
    titles = {item["title"] for item in body["items"]}
    assert "Chicago Community Areas" in titles
    assert body["facets"]["origin"]["hub"] >= 1


def test_install_hub_dataset_copies_to_user_store(client, user_and_token, tmp_path, monkeypatch):
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    create = client.post(
        "/api/projects",
        data=json.dumps({
            "name": "Hub install test",
            "spec": {"dataflow": {"name": "Hub install test", "nodes": [], "edges": []}},
            "outputs": [],
        }),
        headers=_auth(token),
    )
    assert create.status_code == 201, create.get_data(as_text=True)
    project_id = create.get_json()["id"]

    catalog = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()
    dataset = next(item for item in catalog["items"] if item["title"] == "Chicago Community Areas")

    install = client.post(
        f"/api/dataflows/{project_id}/datasets/install",
        data=json.dumps({"datasetId": dataset["id"]}),
        headers=_auth(token),
    )
    assert install.status_code == 200, install.get_data(as_text=True)
    body = install.get_json()
    assert body["installed"] is True
    assert body["path"]
    assert "datasets/data.utk.chicago-community-areas@1" in body["path"]

    user_store = users_base()
    copied = list(user_store.rglob("community-areas.geojson"))
    assert copied, "hub install should copy payload into the user dataset store"


def test_download_hub_dataset_streams_data_file(client, user_and_token, tmp_path, monkeypatch):
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    catalog = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()
    dataset = next(item for item in catalog["items"] if item["title"] == "Chicago Community Areas")

    resp = client.get(f"/api/datasets/{dataset['id']}/download", headers=_auth(token))

    assert resp.status_code == 200, resp.get_data(as_text=True)
    disposition = resp.headers.get("Content-Disposition", "")
    assert "attachment" in disposition
    assert ".geojson" in disposition
    assert len(resp.get_data()) > 0


def _in_workspace_data(launch, name):
    """*name* in the ``data/`` folder of the workspace launched at *launch*,
    an allowed read root (``data_root_dirs``). The store's files are not one:
    a store file is read only as an output its caller may read."""
    folder = launch / "data"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name


def test_download_name_falls_back_to_format_extension(tmp_path, monkeypatch):
    """A resolved file without an extension still gets the format's extension."""
    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    # The resolved path must sit under an allowed read root (#143): launch the
    # workspace at tmp_path so this synthetic file, in its data folder, passes
    # containment.
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    artifact = _in_workspace_data(tmp_path, "abc123_artifact")  # no suffix, like a computed output id
    artifact.write_text("a,b\n1,2\n")

    service = DatasetCatalogService(user=None)
    service.get_dataset = lambda *a, **k: {  # type: ignore[assignment]
        "id": "ds",
        "title": "My Output",
        "format": "csv",
        "path": str(artifact),
        "uri": str(artifact),
    }

    target = service.download_target("ds")
    assert target["download_name"] == "My Output.csv"
    assert target["mimetype"] == "text/csv"
    assert target["path"] == str(artifact)


def test_download_name_preserves_friendly_title():
    """The export name keeps the readable title, only stripping illegal chars."""
    from utk_curio.backend.app.datasets.application.listing import _download_name

    assert _download_name("Chicago Community Areas", ".geojson") == (
        "Chicago Community Areas.geojson"
    )
    # Reserved/path characters collapse to spaces; whitespace is normalized.
    assert _download_name("Traffic / Speed: 2026", ".csv") == "Traffic Speed 2026.csv"
    # An empty/whitespace title falls back to a sensible default.
    assert _download_name("   ", ".parquet") == "dataset.parquet"
    # Dots in the title are stripped so the only dot is the extension separator.
    assert _download_name("export.csv", ".csv") == "export csv.csv"
    assert _download_name("computed.n13351a78-885b", ".parquet") == (
        "computed n13351a78-885b.parquet"
    )


def test_download_tabular_parquet_exports_as_csv(tmp_path, monkeypatch):
    """A plain-DataFrame parquet is exported as CSV, not parquet."""
    import io

    import pandas as pd

    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))  # allowed read root (#143)
    artifact = _in_workspace_data(tmp_path, "abc123_artifact")  # no suffix, like a computed output id
    frame = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})
    frame.to_parquet(artifact)

    service = DatasetCatalogService(user=None)
    service.get_dataset = lambda *a, **k: {  # type: ignore[assignment]
        "id": "ds",
        "title": "My Output",
        "format": "parquet",
        "path": str(artifact),
        "uri": str(artifact),
    }

    target = service.download_target("ds")
    assert target["download_name"] == "My Output.csv"
    assert target["mimetype"] == "text/csv"
    assert "path" not in target

    exported = pd.read_csv(io.BytesIO(target["data"]))
    pd.testing.assert_frame_equal(exported, frame)


def test_download_geo_parquet_exports_as_geojson(tmp_path, monkeypatch):
    """A GeoParquet dataset is exported as GeoJSON."""
    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))  # allowed read root (#143)
    artifact = _in_workspace_data(tmp_path, "geo_artifact")  # no suffix
    gdf = gpd.GeoDataFrame(
        {"name": ["a", "b"]},
        geometry=[Point(0, 0), Point(1, 1)],
        crs="EPSG:4326",
    )
    gdf.to_parquet(artifact)

    service = DatasetCatalogService(user=None)
    service.get_dataset = lambda *a, **k: {  # type: ignore[assignment]
        "id": "ds",
        "title": "Geo Output",
        "format": "parquet",
        "path": str(artifact),
        "uri": str(artifact),
    }

    target = service.download_target("ds")
    assert target["download_name"] == "Geo Output.geojson"
    assert target["mimetype"] == "application/geo+json"
    assert "path" not in target

    payload = json.loads(target["data"])
    assert payload["type"] == "FeatureCollection"
    assert len(payload["features"]) == 2
    assert payload["features"][0]["geometry"]["type"] == "Point"


def test_download_geo_parquet_with_timestamp_exports_as_geojson(tmp_path, monkeypatch):
    """GeoParquet carrying datetime columns exports to GeoJSON.

    Regression: ``to_json`` serializes properties via ``json.dumps`` and used
    to raise "Object of type Timestamp is not JSON serializable" for temporal
    columns.
    """
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))  # allowed read root (#143)
    artifact = _in_workspace_data(tmp_path, "geo_ts_artifact")  # no suffix
    gdf = gpd.GeoDataFrame(
        {
            "name": ["a", "b"],
            "created": pd.to_datetime(["2026-06-17 13:51:00", "2026-06-17 14:00:00"]),
        },
        geometry=[Point(0, 0), Point(1, 1)],
        crs="EPSG:4326",
    )
    gdf.to_parquet(artifact)

    service = DatasetCatalogService(user=None)
    service.get_dataset = lambda *a, **k: {  # type: ignore[assignment]
        "id": "ds",
        "title": "Geo Output",
        "format": "parquet",
        "path": str(artifact),
        "uri": str(artifact),
    }

    target = service.download_target("ds")
    assert target["download_name"] == "Geo Output.geojson"
    assert target["mimetype"] == "application/geo+json"

    payload = json.loads(target["data"])
    assert payload["type"] == "FeatureCollection"
    assert len(payload["features"]) == 2
    assert payload["features"][0]["properties"]["created"] == "2026-06-17 13:51:00"


def test_download_missing_dataset_returns_404(client, user_and_token, tmp_path, monkeypatch):
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    resp = client.get("/api/datasets/does-not-exist/download", headers=_auth(token))

    assert resp.status_code == 404


def test_hub_dataset_preview_reads_catalog_payload(client, user_and_token, tmp_path, monkeypatch):
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    catalog = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()
    dataset = next(item for item in catalog["items"] if item["title"] == "ACS Neighborhood Profile")

    resp = client.get(f"/api/datasets/{dataset['id']}/preview?rowLimit=2", headers=_auth(token))
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["rows"][0]["tract_id"] == "17031010100"
    assert body.get("unsupported") is not True


def test_preview_rejects_non_integer_pagination_params(client, user_and_token, tmp_path, monkeypatch):
    """The int-parse error is reserved for genuinely bad pagination params — it
    must not leak from a ValueError raised deep inside preview parsing (that bug
    masked a UnicodeDecodeError on zlib-compressed outputs as this message)."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    catalog = client.get("/api/datasets/catalog", headers=_auth(token)).get_json()
    dataset = next(item for item in catalog["items"] if item["title"] == "ACS Neighborhood Profile")

    resp = client.get(f"/api/datasets/{dataset['id']}/preview?rowLimit=abc", headers=_auth(token))
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "rowLimit, offset and part must be integers"


def test_catalog_surfaces_workspace_data_without_dataflow(client, user_and_token, tmp_path, monkeypatch):
    """Workspace data (<launch>/data) must appear in the browse catalog even with
    no open dataflow (review #145a / dead LocalDatasetRepository)."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "workspace_blocks.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    resp = client.get("/api/datasets/catalog", headers=_auth(token))
    assert resp.status_code == 200
    body = resp.get_json()
    workspace = [i for i in body["items"] if i.get("sourceLabel") == "Workspace data"]
    assert any("blocks" in (i.get("title") or "").lower() for i in workspace), body["items"]


def test_catalog_search_ignores_surrounding_whitespace(
    client, user_and_token, tmp_path, monkeypatch
):
    """``?q=`` is normalised before matching (#231).

    The Data Catalog's search is a server query, so the whitespace bug the reporter
    hit on the Projects list lives here too - and worse: it only *looked* tolerant.
    The haystack is a ``" ".join([...])`` of five fields, so a single trailing space
    was absorbed by the separator between title and description, while a LEADING
    space (nothing precedes the title) and two trailing spaces both missed.

    Note also that the two callers of ``list_catalog`` disagreed: the HTTP route
    passes ``request.args`` through raw while the agent tool already stripped. The
    fix is in the service, so both agree now.
    """
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))

    imp = client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(b"a,b\n1,2\n"), "cities.csv")},
        content_type="multipart/form-data",
    )
    assert imp.status_code == 201, imp.get_data(as_text=True)
    imported_id = imp.get_json()["id"]
    title = imp.get_json()["title"]

    def ids_for(q):
        resp = client.get(f"/api/datasets/catalog?q={q}", headers=_auth(token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return {item["id"] for item in resp.get_json()["items"]}

    from urllib.parse import quote

    bare = quote(title)
    assert imported_id in ids_for(bare), "sanity: the untouched query must match"

    # The leading-space case is the one that genuinely missed before the fix.
    assert imported_id in ids_for("%20" + bare)
    assert imported_id in ids_for(bare + "%20%20")
    assert imported_id in ids_for("%20" + bare + "%20")

    # Whitespace alone is no query at all, not a query that matches nothing.
    everything = ids_for("")
    assert ids_for("%20%20") == everything


def test_what_is_typed_is_read_by_its_words(client, user_and_token, tmp_path, monkeypatch):
    """The search box of the Data Catalog and an agent's ``catalog.search``
    find a dataset that has every word typed, in any order, in any of what it
    says. Read as one piece of text, *Chicago neighborhood boundaries* was in
    no dataset."""
    from urllib.parse import quote

    found = {
        "Chicago neighborhood boundaries": ["data.test.one"],
        "boundaries CHICAGÓ": ["data.test.one"],
        "county photo 2025": ["data.test.two"],
        "polygons illinois": ["data.test.one"],
        "Illinois": ["data.test.one", "data.test.two"],
        "Nairobi aerial photo": [],
        "Chicago aerial photo": [],
        # Of a file's path, its own name: its folders hold every dataset's.
        "one.csv": ["data.test.one"],
        "manifolder": [],
        "data.test.": [],
        # An id, typed whole.
        "data.test.one": ["data.test.one"],
    }

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    shared = tmp_path / "manifolder"
    for name, title, description, tags in (
        ("one", "Chicago Neighborhoods", "Boundary polygons for Chicago's 98 neighborhoods", ["illinois"]),
        ("two", "Cook County aerial photo 2025", "Map tiles of the county, a photo of the ground", ["Illinois"]),
    ):
        folder = shared / f"data.test.{name}@1"
        (folder / "data").mkdir(parents=True)
        (folder / "data" / f"{name}.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        (folder / "manifest.json").write_text(json.dumps({
            "id": f"data.test.{name}", "name": title, "version": "1.0.0", "format": "csv", "description": description,
            "publisher": "Curio", "license": "MIT", "tags": tags, "dataFile": f"data/{name}.csv",
            "compatibility": {"major": 1},
        }), encoding="utf-8")
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(shared))

    def listed(typed: str) -> list[str]:
        answer = client.get(f"/api/datasets/catalog?q={quote(typed)}", headers=_auth(token))
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return sorted(item["id"] for item in answer.get_json()["items"])

    assert {typed: listed(typed) for typed in found} == found

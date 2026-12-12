"""Each read the backend asks the sandbox's ``/read`` for names the account
it is made for, as a node run of the same request names it: by default the
account signed in to the request it serves, and on a dataflow the request
names, for an editor its owner invited, him, then her
(``backend/app/reads.py``); an import, the account whose Data Catalog it
imports into. A read made outside any request with no account named is made
for none, and the log says so. The backend names the account in the
``X-Curio-Account`` header (``sandbox_client.sandbox_request``), and the
sandbox makes the read as that account's system account.

The sandbox here is this process's: a stand-in answers the HTTP calls of the
backend's own client of the sandbox with the sandbox's own routes, run with
its isolation off, as a sandbox whose child processes this process does not
see, so each read's header is the one the backend sends.
"""
from __future__ import annotations

import io
import json
import logging
from pathlib import Path

import pytest

#: The header a read names its account in, then the owners it reads for.
ACCOUNT_HEADER = "X-Curio-Account"

#: The example data Curio ships, an OpenStreetMap extract and a shapefile among it.
EXAMPLE_DATA = Path(__file__).resolve().parents[4] / "docs" / "examples" / "data"


def heard_by_this_sandbox(monkeypatch) -> list:
    """The account each read the backend asks the sandbox's ``/read`` for
    names (its ``X-Curio-Account`` header, None for none), in order; each
    call the backend's own client of the sandbox makes answered by the
    sandbox's own route in this process, with its isolation off."""
    from urllib.parse import urlsplit

    import requests

    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app import api

    heard = []

    def answering(method):
        def call(url, timeout=None, **kwargs):
            headers = dict(kwargs.get("headers") or {})
            if urlsplit(url).path == "/read":
                heard.append(headers.get(ACCOUNT_HEADER))
            with monkeypatch.context() as inside:
                inside.setenv("CURIO_ISOLATION", "off")
                inside.setattr(api, "_isolation_state", False)
                response = api.app.test_client().open(
                    urlsplit(url).path, method=method.upper(), json=kwargs.get("json"), data=kwargs.get("data"),
                    query_string=kwargs.get("params"), headers=headers,
                )
                try:
                    answered = requests.models.Response()
                    answered.status_code = response.status_code
                    answered.headers.update(dict(response.headers))
                    answered._content = response.get_data()
                    answered._content_consumed = True
                    answered.url = url
                finally:
                    response.close()
            return answered
        return call

    monkeypatch.setattr(sandbox_client._sandbox_session, "get", answering("get"))
    monkeypatch.setattr(sandbox_client._sandbox_session, "post", answering("post"))
    return heard


def _geotiff(path):
    """A GeoTIFF of 4 by 4 cells at *path*."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_bounds

    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=4, count=1, dtype="float32",
        crs="EPSG:4326", transform=from_bounds(-87.64, 41.875, -87.62, 41.89, 4, 4),
    ) as target:
        target.write(np.ones((1, 4, 4), dtype="float32"))
    return path


def test_a_read_a_request_makes_names_its_account_then_the_owner_for_an_editor_she_invited(
    client, db, user_and_token, tmp_path, monkeypatch,
):
    """A dataset's extent read in a request of the owner, of an editor she
    invited and of an account she did not, the last two on her dataflow."""
    import flask

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.users.models import User
    from utk_curio.backend.tests.test_projects.test_reads_name_their_account import (
        _another_account,
        _auth,
        _dataflow,
    )
    from utk_curio.common.backend_processes import ROUTE_HEADER

    owner, owner_token = user_and_token
    dataflow = _dataflow(client, owner_token)
    editor, _ = _another_account(db, "bob")
    stranger, _ = _another_account(db, "carol")
    invited = client.post(
        f"/api/projects/{dataflow}/editors", data=json.dumps({"username": "bob"}), headers=_auth(owner_token),
    )
    assert invited.status_code == 201, invited.get_data(as_text=True)
    tif = _geotiff(tmp_path / "datasets" / "heights.tif")
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    boxes = []
    for who, named in ((owner, None), (editor, dataflow), (stranger, dataflow)):
        with client.application.test_request_context("/", headers={ROUTE_HEADER: named} if named else {}):
            flask.g.user = db.session.get(User, who.id)
            boxes.append(reads.read("dataset.extent", [tif], {"format": "geotiff"}))

    assert all(box is not None for box in boxes), boxes
    assert heard == [str(owner.id), f"{editor.id},{owner.id}", str(stranger.id)]


def test_a_read_a_hosted_guests_request_makes_names_the_hosted_guests_account(client, db, tmp_path, monkeypatch):
    """A hosted guest, signed in to the shared guest account on a Curio with
    sign-in, whose runs run as the hosted guests' account: a dataset's
    extent read in their request is made for that account too."""
    import flask

    from utk_curio.backend import config
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.users.models import User

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    guest = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(guest)
    db.session.commit()
    tif = _geotiff(tmp_path / "datasets" / "heights.tif")
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    with client.application.test_request_context("/"):
        flask.g.user = db.session.get(User, guest.id)
        box = reads.read("dataset.extent", [tif], {"format": "geotiff"})

    assert box is not None
    assert heard == ["visitors"]


def test_a_json_datasets_preview_is_read_for_the_account_signed_in_to_its_request(
    client, db, user_and_token, tmp_path, monkeypatch,
):
    """The Data Catalog's preview of a JSON dataset, read in a request
    (``preview._json_page``), names the account signed in to it."""
    import flask

    from utk_curio.backend.app.datasets.service import DatasetPreviewService
    from utk_curio.backend.app.users.models import User

    user, _token = user_and_token
    rows = tmp_path / "datasets" / "rows.json"
    rows.parent.mkdir(parents=True, exist_ok=True)
    rows.write_text(json.dumps([{"a": 1}, {"a": 2}]), encoding="utf-8")
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    with client.application.test_request_context("/"):
        flask.g.user = db.session.get(User, user.id)
        page = DatasetPreviewService().preview({"path": str(rows), "format": "json"}, row_limit=10)

    assert [row.get("a") for row in page["rows"]] == [1, 2], page
    assert heard == [str(user.id)]


def _upload(kind, tmp_path) -> tuple:
    """``(bytes, file name)`` of an upload of *kind*: a GeoPackage, an
    OpenStreetMap extract or a zipped shapefile."""
    import zipfile

    if kind == "geopackage":
        import geopandas as gpd
        from shapely.geometry import Point

        gpkg = tmp_path / "chicago.gpkg"
        gpd.GeoDataFrame(
            {"name": ["alpha", "beta"]}, geometry=[Point(-87.62, 41.88), Point(-87.63, 41.89)], crs="EPSG:4326",
        ).to_file(gpkg, layer="stops", driver="GPKG")
        return gpkg.read_bytes(), gpkg.name
    if kind == "osm-extract":
        return (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes(), "back_bay.osm.pbf"
    archive = tmp_path / "roads.zip"
    with zipfile.ZipFile(archive, "w") as packed:
        for part in sorted((EXAMPLE_DATA / "storage" / "city").glob("roads.*")):
            packed.write(part, part.name)
    return archive.read_bytes(), archive.name


@pytest.mark.parametrize("kind", ["geopackage", "osm-extract", "zipped-shapefile"])
def test_an_import_is_read_for_the_account_that_imports_it(client, user_and_token, tmp_path, monkeypatch, kind):
    user, token = user_and_token
    blob, name = _upload(kind, tmp_path)
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    imported = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(blob), name)}, content_type="multipart/form-data",
    )

    assert imported.status_code == 201, imported.get_data(as_text=True)
    assert heard and heard == [str(user.id)] * len(heard), heard


#: A CSV, a JSON and a GeoJSON file of two rows, by their names, with the
#: count an import of each gives.
COUNTED_UPLOADS = {
    "stops.csv": (b"stop,riders\nalpha,1\nbeta,2\n", ("rowCount", 2)),
    "stops.json": (b'[{"stop": "alpha"}, {"stop": "beta"}]', ("rowCount", 2)),
    "stops.geojson": (json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"stop": stop}, "geometry": {"type": "Point", "coordinates": [-87.62, 41.88]}}
        for stop in ("alpha", "beta")
    ]}).encode("utf-8"), ("featureCount", 2)),
}


@pytest.mark.parametrize("name", list(COUNTED_UPLOADS))
def test_an_imports_rows_are_counted_for_the_account_that_imports_it(client, user_and_token, monkeypatch, name):
    """The rows of an imported CSV, JSON or GeoJSON file are counted by the
    read ``dataset.count``, made for the account whose Data Catalog it
    imports into, its one read; the imported item gives the count."""
    user, token = user_and_token
    blob, (field, count) = COUNTED_UPLOADS[name]
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    imported = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(blob), name)}, content_type="multipart/form-data",
    )

    assert imported.status_code == 201, imported.get_data(as_text=True)
    assert imported.get_json().get(field) == count, imported.get_json()
    assert heard == [str(user.id)], heard


def test_a_read_outside_a_request_that_names_no_account_is_made_for_none_and_said_so(
    app, tmp_path, monkeypatch, caplog,
):
    """The read is made on a thread of its own, under the app's context and
    no request, as a run that outlives its tab makes one: pytest-flask pushes
    a request for every test that asks for ``app``, so a read on the test's
    own thread would serve that request, signed in to no account."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.tests.test_execution.test_node_exec import _on_thread

    tif = _geotiff(tmp_path / "datasets" / "heights.tif")
    heard = heard_by_this_sandbox(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    with caplog.at_level(logging.WARNING, logger=reads.__name__):
        box = _on_thread(app, lambda: reads.read("dataset.extent", [tif], {"format": "geotiff"}))

    assert box is not None
    assert heard == [None]
    assert "serves no request and names no account" in caplog.text, caplog.text

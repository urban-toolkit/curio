"""The reads the backend makes for an account are made, in the sandbox, as
that account's system account, so what a read opens by path beyond the files
it is handed opens for that account, and for an editor its owner invited,
and for no other: a layer's cells in the account's work folder, which a
saved bundle's zip and a dashboard's map read, and a collection's cached
files in its media folder, which the Data Catalog's preview of its index
finds. A node's picked value and a notebook's chart specs are read back as
that account's too.

Each read is the backend's own (``backend/app/reads.py``,
``node_exec.input_value``, ``notebooks/charts.altair_specs``,
``projects/services.build_standalone_dashboard``), its HTTP calls answered by
this sandbox's routes, which make each read in a process of its own under
the zygote ``two_accounts`` starts, as the CI image starts one.
"""

import contextlib
import json
import os
import types
import zipfile
from xml.sax.saxutils import escape

import pytest

from utk_curio.sandbox.tests.test_isolation_accounts import (  # noqa: F401 - two_accounts is a fixture
    LAYER,
    _answers,
    _cached_object,
    _geotiff,
    _read_by,
    _run,
    _sandbox_of,
    _stored_raster,
    two_accounts,
)

#: The value a layer's cells hold (``test_isolation_accounts._geotiff``).
CELLS = 7


def _the_backend_asks(client, monkeypatch, *, exec_reply=None) -> None:
    """The backend's own client of the sandbox (``sandbox_client``) answered
    by *client*, this sandbox's routes, each answer as ``requests`` hands one
    to the backend; a run (``/exec``) answered by *exec_reply* instead, when
    given."""
    from urllib.parse import urlsplit

    import requests

    from utk_curio.backend.app.execution import sandbox_client

    def answered(url, status, headers, content):
        answer = requests.models.Response()
        answer.status_code = status
        answer.headers.update(headers)
        answer._content = content
        answer._content_consumed = True
        answer.url = url
        return answer

    def answering(method):
        def call(url, timeout=None, **kwargs):
            path = urlsplit(url).path
            if path == "/exec" and exec_reply is not None:
                return answered(url, 200, {"Content-Type": "application/json"}, json.dumps(exec_reply).encode())
            response = client.open(
                path, method=method.upper(), json=kwargs.get("json"), data=kwargs.get("data"),
                query_string=kwargs.get("params"), headers=kwargs.get("headers"),
            )
            try:
                return answered(url, response.status_code, dict(response.headers), response.get_data())
            finally:
                response.close()
        return call

    monkeypatch.setattr(sandbox_client._sandbox_session, "get", answering("get"))
    monkeypatch.setattr(sandbox_client._sandbox_session, "post", answering("post"))


@contextlib.contextmanager
def _a_request_of(key, *, dataflow=None):
    """A request of the backend signed in to the account *key*, none for
    None, on *dataflow* when given (``X-Curio-Dataflow``), as the page sends
    it."""
    import flask

    from utk_curio.common.backend_processes import ROUTE_HEADER

    page = flask.Flask("a-page-of-the-backend")
    with page.test_request_context("/", headers={ROUTE_HEADER: dataflow} if dataflow else {}):
        flask.g.user = (
            types.SimpleNamespace(id=int(key), is_guest=False, username=f"account-{key}") if key else None
        )
        yield


def _an_editor_of_41(monkeypatch) -> None:
    """The account 42 an editor the owner of the dataflow ``df-41``, the
    account 41, invited, as the database would say (``owners_packages_for``)."""
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(node_exec, "owners_packages_for", lambda user, dataflow: (
        types.SimpleNamespace(store_key="41") if user is not None and (user.id, dataflow) == (42, "df-41") else None
    ))


def _a_layer_of_41s_work(accounts, where) -> str:
    """A layer at *where* whose cells come from a GeoTIFF a run of the
    account 41 left in its work folder, which that account alone reads; the
    layer's path."""
    tif = _geotiff(accounts.drop / "cells.tif")
    said = _answers(_run(accounts, "41", (
        "    import os, shutil\n"
        f"    shutil.copy({tif!r}, 'cells.tif')\n"
        "    os.chmod('cells.tif', 0o600)\n"
        "    print('cwd=' + os.getcwd())\n"
        "    return 1\n"
    )))
    source = os.path.join(said["cwd"], "cells.tif")
    assert os.stat(source).st_uid == 2_000_041
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(LAYER.format(source=escape(source)), encoding="utf-8")
    os.chmod(where, 0o644)
    return str(where)


def _cells_of(geotiff: bytes) -> set:
    """The values the cells of *geotiff*, a GeoTIFF's bytes, hold."""
    from rasterio.io import MemoryFile

    with MemoryFile(geotiff) as memory, memory.open() as dataset:
        return set(dataset.read(1).ravel().tolist())


@pytest.mark.parametrize("named, served", [
    ("41", True), ("42", False), (None, False),
], ids=["its-owner", "another-account", "no-account"])
def test_a_saved_bundles_zip_holds_a_layers_cells_for_the_account_signed_in(two_accounts, monkeypatch, named, served):
    """The Data Catalog's Export of a saved bundle whose part is a layer of
    cells in the work folder of the account 41 (``bundle_export``)."""
    from utk_curio.backend.app.datasets.application import bundle_export
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

    dataset = two_accounts.base / "data" / "heights-41"
    _a_layer_of_41s_work(two_accounts, dataset / "data" / "layer.vrt")
    bundle = dataset / "data" / "bundle.json"
    bundle.write_text(json.dumps({"version": 1, "parts": [
        {"index": 0, "label": "layer", "kind": "raster", "format": "geotiff", "file": "data/layer.vrt"},
    ]}), encoding="utf-8")
    os.chmod(bundle, 0o644)
    _the_backend_asks(_sandbox_of(two_accounts, monkeypatch), monkeypatch)

    refused, zipped = None, None
    with _a_request_of(named):
        try:
            zipped = bundle_export.saved_bundle_zip("Heights", str(bundle))
        except DatasetCatalogError as error:
            refused = error

    if not served:
        assert zipped is None and refused is not None and refused.status == 422, refused
        return
    assert refused is None, f"{refused} ({refused.status})"
    with zipfile.ZipFile(zipped["path"]) as archive:
        [layer] = [name for name in archive.namelist() if name.endswith(".tif")]
        assert _cells_of(archive.read(layer)) == {CELLS}


@pytest.mark.parametrize("owner, served", [("41", True), ("42", False)], ids=["its-owner", "another-account"])
def test_a_dashboards_map_carries_a_layers_cells_read_for_the_dataflows_owner(two_accounts, monkeypatch, owner, served):
    """A dashboard's page, asked for with no sign-in, of a dataflow whose
    pinned Autark map reads a layer of cells in the work folder of the
    account 41: its map's raster is read for the dataflow's owner."""
    import base64

    from utk_curio.backend.app.projects import services

    layer = _stored_raster(_a_layer_of_41s_work(two_accounts, two_accounts.base / "data" / "dashboard" / "layer.vrt"))
    spec = {"dataflow": {
        "name": "heights", "task": "", "timestamp": 1748990000000, "provenance_id": "heights",
        "nodes": [
            {"id": "py", "type": "curio.builtin/python-computation", "x": 0, "y": 0},
            {
                "id": "map", "type": "curio.builtin/autk-grammar", "x": 300, "y": 0, "dashboardPinned": True,
                "content": json.dumps({"map": {"layerRefs": [{"dataRef": "input_0", "getFnv": "band_1"}]}}),
            },
        ],
        "edges": [{"id": "py-map", "source": "py", "target": "map"}],
    }}
    loaded = {
        "project": types.SimpleNamespace(name="Heights"), "spec": spec,
        "outputs": [{"node_id": "py", "filename": layer, "data_type": "raster"}],
    }
    monkeypatch.setattr(services, "_visitors_new_dataflow", lambda project_id: None)
    monkeypatch.setattr(services, "load_shared_project", lambda project_id, **kwargs: loaded)
    monkeypatch.setattr(services, "_as_the_visitors_copy", lambda project_id, shared: shared)
    monkeypatch.setattr(services, "_dashboard_row", lambda project_id: types.SimpleNamespace(user_id=int(owner)))
    monkeypatch.setattr(services, "_owner_user_dir_key", lambda project: owner)
    monkeypatch.setattr(services, "saved_output_of", lambda project_id, name: None)
    monkeypatch.setattr(services.visitor_copies, "dashboard_copy_id", lambda project_id: None)
    _the_backend_asks(_sandbox_of(two_accounts, monkeypatch), monkeypatch)

    with _a_request_of(None):
        page = services.build_standalone_dashboard("df-heights", registry={})

    [raster] = page["rasters"]
    if not served:
        assert raster["status"] == 422, raster
        return
    assert raster["status"] == 200, raster.get("message")
    assert _cells_of(base64.b64decode(raster["geotiff"])) == {CELLS}


@pytest.mark.parametrize("named, dataflow, found", [
    ("41", None, True), ("42", None, False), ("42", "df-41", True), (None, None, False),
], ids=["its-owner", "another-account", "an-editor-the-owner-invited", "no-account"])
def test_a_collections_preview_finds_its_cached_files_for_the_account_signed_in(
    two_accounts, monkeypatch, named, dataflow, found,
):
    """The Data Catalog's preview of a collection's index, whose file the
    account 41 cached in her media folder (``DatasetPreviewService``): its
    row names the file where the account it is read for may read it."""
    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.service import DatasetPreviewService

    cached = _cached_object("41", "ds-1")
    index = two_accounts.base / "data" / "collection" / "index.parquet"
    index.parent.mkdir(parents=True)
    gpd.GeoDataFrame(
        {"file_id": ["object"], "ext": ["txt"], "kind": ["file"]}, geometry=[Point(-73.95, 40.67)], crs=4326,
    ).to_parquet(index)
    os.chmod(index, 0o644)
    _an_editor_of_41(monkeypatch)
    _the_backend_asks(_sandbox_of(two_accounts, monkeypatch), monkeypatch)

    with _a_request_of(named, dataflow=dataflow):
        page = DatasetPreviewService().preview(
            {"id": "ds-1", "path": str(index), "format": "collection"},
            collection={"objects": os.path.dirname(cached), "kind": "file"},
        )

    assert not page.get("unsupported"), page.get("message")
    assert [row["path"] for row in page["rows"]] == [cached if found else None]


def test_a_picked_value_is_read_back_as_the_account_whose_run_picks_it(two_accounts, monkeypatch):
    """The value on a node's circle that a dataset widget picks, read before
    the node's code is written (``node_exec.input_value``)."""
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    camera = save_to_duckdb({"camera": "W042"})
    run = node_exec.NodeRun(
        code="", node_type="curio.builtin/python-computation", input={"filename": camera, "dataType": "dict"},
        input_slots=(0,),
    )
    monkeypatch.setattr(node_exec, "_input_access", lambda user, signed_in, of, ref: node_exec._InputAccess(
        visitor=None, kept_on=None, names=[camera], saved_inputs={}, wrapped=[], kept_run=None,
    ))
    _the_backend_asks(_sandbox_of(two_accounts, monkeypatch), monkeypatch)
    read_by = _read_by(monkeypatch)

    value = node_exec.input_value(types.SimpleNamespace(id=41, is_guest=False, username="account-41"), None, run, 0)

    assert value == {"camera": "W042"}
    assert read_by == [2_000_041]


def test_a_notebooks_chart_specs_are_read_back_as_the_account_that_imports_it(two_accounts, monkeypatch):
    """The specs a notebook's import made in its run, read back from the
    run's output (``charts.altair_specs``)."""
    from utk_curio.backend.app.notebooks import charts
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    spec = {"mark": {"type": "bar"}, "encoding": {"x": {"field": "city", "type": "nominal"}}}
    made = save_to_duckdb({"specs": [spec]})
    _the_backend_asks(
        _sandbox_of(two_accounts, monkeypatch), monkeypatch,
        exec_reply={"stdout": [], "stderr": "", "output": {"path": made, "dataType": "dict"}},
    )
    read_by = _read_by(monkeypatch)
    cell = {"cell": 0, "code": "chart = alt.Chart(df).mark_bar()", "last_var": "chart", "names": ["df"], "fields": []}

    specs = charts.altair_specs([cell], user=types.SimpleNamespace(id=41, is_guest=False, username="account-41"),
                                session_token=None)

    assert specs == {0: spec}
    assert read_by == [2_000_041]

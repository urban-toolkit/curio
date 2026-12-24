"""The endpoint that hands a dashboard everything it needs in one response.

Unauthenticated on purpose, like ``/shared``: a dashboard is opened by whoever
holds the link, and this serves what that page would otherwise have fetched a
piece at a time.

The case worth protecting is the refusal. A dashboard whose rows will not fit in
a page must fail loudly and say which tiles are heavy, because the tempting
alternative, embedding what fits and fetching the rest, produces a page that
looks standalone and is not. Nobody finds out until it is opened somewhere the
server cannot be reached, which is the one situation the whole feature exists
for.
"""
import base64
import json

from utk_curio.backend.app.projects import services


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _spec_with_pinned_chart():
    """A producer feeding a pinned chart, as a dataflow saved from the canvas
    holds it (``TrillGenerator``): the template id as ``type`` and
    ``dashboardPinned`` on the node, with no ``data`` block (#693)."""
    return {
        "dataflow": {
            "name": "dash-route-test",
            "task": "",
            "timestamp": 1748990000000,
            "provenance_id": "dash-route-test",
            "nodes": [
                {
                    "id": "py",
                    "type": "curio.builtin/python-computation",
                    "x": 0,
                    "y": 0,
                },
                {
                    "id": "chart",
                    "type": "curio.builtin/vis-vega",
                    "x": 300,
                    "y": 0,
                    "dashboardPinned": True,
                },
            ],
            "edges": [{"id": "py-chart", "source": "py", "target": "chart"}],
        }
    }


def _create(client, token, spec=None, outputs=None):
    resp = client.post(
        "/api/projects",
        data=json.dumps(
            {
                "name": "Dashboard",
                "spec": spec or _spec_with_pinned_chart(),
                "outputs": outputs or [],
            }
        ),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def test_a_missing_project_is_a_404(client, tmp_curio):
    resp = client.get("/api/projects/00000000-0000-0000-0000-000000000000/dashboard")
    assert resp.status_code == 404


def test_it_serves_the_spec_without_a_token(client, user_and_token, tmp_curio):
    _, token = user_and_token
    pid = _create(client, token)

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 200
    body = resp.get_json()
    # The spec as created: the one sent, by its nodes and the provenance id
    # only it carries, named as its row (the create names the dataflow it
    # makes, services.save_project), which the page's meta names too.
    dataflow = body["spec"]["dataflow"]
    assert sorted(node["id"] for node in dataflow["nodes"]) == ["chart", "py"]
    assert dataflow["provenance_id"] == "dash-route-test"
    assert dataflow["name"] == "Dashboard"
    assert body["meta"]["name"] == "Dashboard"
    assert body["meta"]["projectId"] == pid
    assert "outputs" in body


def test_it_carries_the_descriptors_a_tile_needs_to_render(client, user_and_token, tmp_curio):
    # Curio bundles node implementations but not node descriptors: the only
    # thing that registers a node type is the package loader, fed by
    # GET /api/packages, and `curio.builtin` is a real package in the owner's
    # store rather than a bundle constant. Without these a standalone page shows
    # "Loading node..." on every tile, however much data it carries.
    _, token = user_and_token
    pid = _create(client, token)

    body = client.get(f"/api/projects/{pid}/dashboard").get_json()

    registry = body["registry"]
    ids = [p.get("packageId") for p in registry["packages"]]
    assert "curio.builtin" in ids, ids
    assert isinstance(registry["starters"], list)


def test_the_payload_carries_no_rows_when_nothing_was_saved(client, user_and_token, tmp_curio):
    _, token = user_and_token
    pid = _create(client, token)

    body = client.get(f"/api/projects/{pid}/dashboard").get_json()

    # No manifest outputs, so nothing to embed. The page still builds: the tile
    # shows its own empty state rather than the whole dashboard failing.
    assert body["outputs"] == {}


def test_a_dashboard_too_large_to_embed_is_refused(
    client, user_and_token, tmp_curio, monkeypatch
):
    _, token = user_and_token
    pid = _create(client, token)

    # Shrink the budget rather than manufacture 25 MB of rows: the refusal is
    # what is under test, not the size of the number.
    from utk_curio.backend.app.projects import dashboard_payload

    monkeypatch.setattr(dashboard_payload, "DEFAULT_PAYLOAD_LIMIT_BYTES", 512)

    def fat_reader(_saved_path_of, *, account):
        def read(filename):
            return {"dataType": "dataframe", "data": {"a": list(range(500))}, "schema": {}}

        return read

    monkeypatch.setattr(services, "_dashboard_envelope_reader", fat_reader)
    monkeypatch.setattr(
        services,
        "load_shared_project",
        lambda project_id: {
            "project": type("D", (), {"name": "Dashboard"})(),
            "spec": _spec_with_pinned_chart(),
            "outputs": [
                {"node_id": "py", "filename": "py.parquet", "data_type": "dataframe"}
            ],
        },
    )

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 413
    body = resp.get_json()
    # The owner has to know which node to aggregate, not just that it was big.
    assert "py" in body["error"]
    assert body["heaviest"][0]["nodeId"] == "py"
    assert body["totalBytes"] > body["limitBytes"]


def test_only_what_a_tile_reads_is_embedded(client, user_and_token, tmp_curio, monkeypatch):
    _, token = user_and_token
    pid = _create(client, token)

    def reader(_saved_path_of, *, account):
        return lambda filename: {"dataType": "dataframe", "data": {"a": [1]}, "schema": {}}

    monkeypatch.setattr(services, "_dashboard_envelope_reader", reader)
    monkeypatch.setattr(
        services,
        "load_shared_project",
        lambda project_id: {
            "project": type("D", (), {"name": "Dashboard"})(),
            "spec": _spec_with_pinned_chart(),
            "outputs": [
                {"node_id": "py", "filename": "py.parquet", "data_type": "dataframe"},
                # Saved because the account runs with save-every-output on. No
                # pinned tile descends from it, so it must not ride along in a
                # page that gets handed out by link.
                {"node_id": "secret", "filename": "secret.parquet", "data_type": "dataframe"},
            ],
        },
    )

    body = client.get(f"/api/projects/{pid}/dashboard").get_json()

    assert set(body["outputs"]) == {"py.parquet"}


#: A frame's columns in the order its code wrote them, which sorted JSON loses.
FRAME_COLUMNS = ["Day", "From", "To", "Time counted", "Added"]


def _embedded(client, token, monkeypatch, envelope):
    """What the page receives of *envelope*, saved for the pinned chart."""
    pid = _create(client, token)
    monkeypatch.setattr(services, "_dashboard_envelope_reader", lambda _saved_path_of, *, account: lambda filename: envelope)
    monkeypatch.setattr(
        services,
        "load_shared_project",
        lambda project_id: {
            "project": type("D", (), {"name": "Dashboard"})(),
            "spec": _spec_with_pinned_chart(),
            "outputs": [{"node_id": "py", "filename": "py.parquet", "data_type": envelope["dataType"]}],
        },
    )
    resp = client.get(f"/api/projects/{pid}/dashboard")
    assert resp.status_code == 200
    return json.loads(resp.get_data(as_text=True))["outputs"]["py.parquet"]


def test_a_tables_columns_reach_the_page_in_the_frames_order(client, user_and_token, tmp_curio, monkeypatch):
    # #1166: a shared dashboard's table showed its columns alphabetically. The
    # page lists a table's columns in the order its JSON gives them, and the
    # route answered through jsonify, which sorts keys; the sandbox's `/get`
    # sends them in the frame's order (test_get_saved_output_in_place.py).
    _, token = user_and_token
    envelope = {
        "dataType": "dataframe",
        "data": {name: [name] for name in FRAME_COLUMNS},
        "columns": FRAME_COLUMNS,
        "schema": {},
    }

    embedded = _embedded(client, token, monkeypatch, envelope)

    assert list(embedded["data"]) == FRAME_COLUMNS


def test_a_features_properties_reach_the_page_in_the_frames_order(client, user_and_token, tmp_curio, monkeypatch):
    _, token = user_and_token
    feature = {
        "type": "Feature",
        "properties": {name: name for name in FRAME_COLUMNS},
        "geometry": {"type": "Point", "coordinates": [0, 0]},
    }
    envelope = {
        "dataType": "geodataframe",
        "data": {"type": "FeatureCollection", "features": [feature]},
        "columns": [*FRAME_COLUMNS, "geometry"],
        "schema": {},
    }

    embedded = _embedded(client, token, monkeypatch, envelope)

    assert list(embedded["data"]["features"][0]["properties"]) == FRAME_COLUMNS


# ---------------------------------------------------------------------------
# A raster behind a pinned Autark map
# ---------------------------------------------------------------------------

RASTER_META = {
    "width": 40, "height": 30, "count": 1, "crs": "EPSG:32616", "crsWkt": None,
    "transform": [100.0, 0.0, 447000.0, 0.0, -100.0, 4637000.0],
    "nodata": None, "dtype": "float32",
}


class _SandboxReply:
    """A sandbox answer, as ``requests`` hands one to the backend."""

    def __init__(self, status, *, body=None, content=b"", headers=None):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._body = body
        self.content = json.dumps(body).encode("utf-8") if body is not None else content
        self.headers = headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("no JSON body")
        return self._body

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")

    def close(self):
        pass


def _spec_with_pinned_raster_map():
    """A Python node's raster feeding a pinned Autark map."""
    spec = _spec_with_pinned_chart()
    spec["dataflow"]["nodes"][1] = {
        "id": "map",
        "type": "curio.builtin/autk-grammar",
        "x": 300,
        "y": 0,
        "dashboardPinned": True,
        "content": json.dumps({"map": {"layerRefs": [{"dataRef": "input_0", "getFnv": "band_1"}]}}),
    }
    spec["dataflow"]["edges"] = [{"id": "py-map", "source": "py", "target": "map"}]
    return spec


def _sandbox_serving_a_raster(monkeypatch, raster_reply):
    """The sandbox as the dashboard sees it, through the one call the backend
    asks it with; returns what it was asked."""
    from utk_curio.backend.app.api import routes as api_routes

    asked = []

    def sandbox_call(method, path, *, label, timeout, **kwargs):
        asked.append((path, dict(kwargs.get("params") or {})))
        if path == "/get":
            return _SandboxReply(200, body={"dataType": "raster", "data": "/srv/curio/data/r.tif"})
        if path == "/raster":
            return raster_reply
        raise AssertionError(f"the dashboard asked the sandbox for {path}")

    monkeypatch.setattr(api_routes, "_sandbox_call", sandbox_call)
    monkeypatch.setattr(
        services,
        "load_shared_project",
        lambda project_id: {
            "project": type("D", (), {"name": "Dashboard"})(),
            "spec": _spec_with_pinned_raster_map(),
            "outputs": [{"node_id": "py", "filename": "r_output", "data_type": "raster"}],
        },
    )
    return asked


def _assert_each_reads_alone(asked, sign_in):
    """Each read of *asked* names a session, one of its own: not *sign_in*,
    no kept run's, and no other read's."""
    from utk_curio.common.kept_sessions import is_kept_session

    sessions = [params.get("sessionId") for _path, params in asked]
    assert sessions and all(isinstance(session, str) and session for session in sessions), sessions
    assert len(set(sessions)) == len(sessions), "two reads share a session"
    assert sign_in not in sessions and not any(is_kept_session(session) for session in sessions), sessions


def test_a_raster_behind_a_pinned_map_travels_as_its_geotiff(
    client, user_and_token, tmp_curio, monkeypatch
):
    # The map loads the GeoTIFF /raster serves, which a page that needs no
    # server cannot ask for, so the page carries it.
    _, token = user_and_token
    pid = _create(client, token, spec=_spec_with_pinned_raster_map())
    geotiff = b"II*\x00" + bytes(range(256)) * 4
    asked = _sandbox_serving_a_raster(monkeypatch, _SandboxReply(
        200, content=geotiff, headers={"X-Curio-Raster": json.dumps(RASTER_META)},
    ))

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    rasters = resp.get_json().get("rasters")
    assert rasters, "the page carries no raster, so its map would ask /raster for one"
    [raster] = rasters
    assert (raster["filename"], raster["part"], raster["status"]) == ("r_output", None, 200)
    assert raster["meta"] == RASTER_META
    assert base64.b64decode(raster["geotiff"]) == geotiff
    # Asked as the editor's map asks: by name, for no more than a map loads.
    # Under a session of its own: the sandbox reads the saved output's own
    # file, which the backend names when the dataflow records one (see the
    # test below).
    [params] = [params for path, params in asked if path == "/raster"]
    assert params["fileName"] == "r_output"
    assert int(params["maxCells"]) == 4096 * 4096 and int(params["maxSide"]) == 8192
    assert "part" not in params
    _assert_each_reads_alone(asked, token)


def test_each_saved_output_is_read_from_the_file_its_owners_store_holds(
    client, user_and_token, tmp_curio, monkeypatch, tmp_path,
):
    # The page's builder names the sandbox the file the dataflow's owner's Data
    # Catalog keeps, for the envelope and for the raster alike, each read under
    # a session of its own, so that file is what is read.
    from utk_curio.backend.app.projects.storage import SavedOutputFile

    _, token = user_and_token
    pid = _create(client, token, spec=_spec_with_pinned_raster_map())
    asked = _sandbox_serving_a_raster(monkeypatch, _SandboxReply(
        200, content=b"II*\x00", headers={"X-Curio-Raster": json.dumps(RASTER_META)},
    ))
    held = tmp_path / "computed.df.py@1" / "data" / "r.tif"
    monkeypatch.setattr(
        services, "saved_output_of",
        lambda project_id, name: SavedOutputFile(held, "raster") if (project_id, name) == (pid, "r_output") else None,
    )

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert [(path, params.get("savedPath")) for path, params in asked] == [
        ("/get", str(held)), ("/raster", str(held)),
    ]
    _assert_each_reads_alone(asked, token)


def test_a_raster_too_large_for_a_map_travels_as_the_editors_refusal(
    client, user_and_token, tmp_curio, monkeypatch
):
    # The page then says what the editor says, and asks no server.
    _, token = user_and_token
    pid = _create(client, token, spec=_spec_with_pinned_raster_map())
    big = {**RASTER_META, "width": 5000, "height": 5000}
    _sandbox_serving_a_raster(monkeypatch, _SandboxReply(413, body={
        "error": "too-large",
        "message": "the raster is 5000 by 5000 cells",
        "meta": big,
        "fileName": "r_output",
    }))

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json().get("rasters") == [{
        "filename": "r_output",
        "part": None,
        "status": 413,
        "meta": big,
        "message": "the raster is 5000 by 5000 cells",
    }]


def test_a_raster_the_sandbox_cannot_be_asked_for_says_try_again(
    client, user_and_token, tmp_curio, monkeypatch
):
    # A page built without it would draw the map without its raster. A 503,
    # as for a saved output that cannot be read: asking again usually works.
    from flask import jsonify

    _, token = user_and_token
    pid = _create(client, token, spec=_spec_with_pinned_raster_map())
    # What ``_sandbox_call`` answers when the sandbox could not be reached.
    asked = _sandbox_serving_a_raster(monkeypatch, (jsonify({"error": "sandbox_unreachable"}), 502))

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 503, resp.get_data(as_text=True)
    body = resp.get_json()
    assert "Try again" in body["error"]
    assert "py" in body["error"]
    assert body["nodes"] == ["py"]
    assert body.get("name") == "Dashboard"
    # The envelope was read: the raster is what could not be.
    assert [path for path, _params in asked] == ["/get", "/raster"]


def test_a_raster_over_the_page_limit_is_refused_in_the_limits_own_words(
    client, user_and_token, tmp_curio, monkeypatch
):
    # Its GeoTIFF is what the page would carry, so it is what counts, and the
    # refusal names the raster's node as it names any heavy tile.
    _, token = user_and_token
    pid = _create(client, token, spec=_spec_with_pinned_raster_map())
    from utk_curio.backend.app.projects import dashboard_payload

    monkeypatch.setattr(dashboard_payload, "DEFAULT_PAYLOAD_LIMIT_BYTES", 4096)
    _sandbox_serving_a_raster(monkeypatch, _SandboxReply(
        200, content=b"II*\x00" + b"\x01" * 8192, headers={"X-Curio-Raster": json.dumps(RASTER_META)},
    ))

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 413, (
        f"a page carrying an 8 KB raster under a 4 KB limit answered {resp.status_code}"
    )
    body = resp.get_json()
    assert body["heaviest"][0]["nodeId"] == "py"
    assert body["heaviest"][0]["dataType"] == "raster"
    assert body["totalBytes"] > body["limitBytes"] == 4096
    assert "over the 4 KB limit" in body["error"]


# ---------------------------------------------------------------------------
# A refusal is what the page shows
# ---------------------------------------------------------------------------
#
# The page server carries a refusal in the page instead of the data, and the
# page shows it (cli/static_server.py). This body is all it has, so it names
# the dataflow too, for the page's bar.

def test_a_dashboard_too_large_to_embed_is_refused_by_its_dataflows_name(
    client, user_and_token, tmp_curio, monkeypatch
):
    _, token = user_and_token
    pid = _create(client, token)
    from utk_curio.backend.app.projects import dashboard_payload

    monkeypatch.setattr(dashboard_payload, "DEFAULT_PAYLOAD_LIMIT_BYTES", 512)
    monkeypatch.setattr(
        services,
        "_dashboard_envelope_reader",
        lambda _saved_path_of, *, account: lambda filename: {"dataType": "dataframe", "data": {"a": list(range(500))}, "schema": {}},
    )
    monkeypatch.setattr(
        services,
        "load_shared_project",
        lambda project_id: {
            "project": type("D", (), {"name": "Trips by hour"})(),
            "spec": _spec_with_pinned_chart(),
            "outputs": [{"node_id": "py", "filename": "py.parquet", "data_type": "dataframe"}],
        },
    )

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 413
    assert resp.get_json().get("name") == "Trips by hour", (
        "the refusal does not name its dataflow, so the page that shows it cannot either"
    )


def test_a_dashboard_whose_saved_output_cannot_be_read_says_try_again(
    client, user_and_token, tmp_curio, monkeypatch
):
    # A page built without the output would draw its tile empty, as if the
    # dataflow had never run (#941). A 503: reading it again usually works.
    _, token = user_and_token
    pid = _create(client, token)

    def unreadable(_saved_path_of, *, account):
        def read(filename):
            raise KeyError(filename)

        return read

    monkeypatch.setattr(services, "_dashboard_envelope_reader", unreadable)
    monkeypatch.setattr(
        services,
        "load_shared_project",
        lambda project_id: {
            "project": type("D", (), {"name": "Trips by hour"})(),
            "spec": _spec_with_pinned_chart(),
            "outputs": [{"node_id": "py", "filename": "py.parquet", "data_type": "dataframe"}],
        },
    )

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 503, resp.get_data(as_text=True)
    body = resp.get_json()
    assert "Try again" in body["error"]
    assert "py" in body["error"]
    assert body["nodes"] == ["py"]
    assert body.get("name") == "Trips by hour", (
        "the refusal does not name its dataflow, so the page that shows it cannot either"
    )


def test_a_tile_that_loads_its_own_data_is_refused_by_name(client, user_and_token, tmp_curio):
    _, token = user_and_token
    spec = _spec_with_pinned_chart()
    spec["dataflow"]["nodes"][1] = {
        "id": "map",
        "type": "curio.builtin/autk-grammar",
        "x": 300,
        "y": 0,
        "dashboardPinned": True,
        "content": json.dumps({
            "data": [{"id": "parks", "type": "osm"}],
            "map": {"layerRefs": [{"dataRef": "parks"}]},
        }),
    }
    pid = _create(client, token, spec=spec)

    resp = client.get(f"/api/projects/{pid}/dashboard")

    assert resp.status_code == 409
    body = resp.get_json()
    # The tile to change, in the refusal's own words.
    assert body["tiles"] == ["map"]
    assert "map" in body["error"]
    assert body.get("name") == "Dashboard", (
        "the refusal does not name its dataflow, so the page that shows it cannot either"
    )


# ---------------------------------------------------------------------------
# Who may edit the layout of a page served with its data
# ---------------------------------------------------------------------------
#
# Anyone with the link opens the page, so it names no account. A browser that
# holds a session asks GET /api/projects/<id>/dashboard/can-edit instead, and
# the page offers the layout controls on a yes: the answer is the gate a save
# of the layout passes, and it says nothing else about the dataflow.

def _second_session(db, username="bob"):
    """Another signed-in account, as ``user_and_token`` makes one."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    token = f"{username}-token-456"
    db.session.add(UserSession(user_id=user.id, token=token))
    db.session.commit()
    return token


def test_the_payload_names_no_account(client, user_and_token, tmp_curio):
    _, token = user_and_token
    pid = _create(client, token)

    body = client.get(f"/api/projects/{pid}/dashboard").get_json()

    assert set(body["meta"]) == {"projectId", "name", "generatedAt"}


def test_the_owner_may_edit_the_layout(client, user_and_token, tmp_curio):
    _, token = user_and_token
    pid = _create(client, token)

    resp = client.get(f"/api/projects/{pid}/dashboard/can-edit", headers=_auth(token))

    assert resp.status_code == 200, (
        f"{resp.status_code}: a page served with its data cannot ask whether this "
        "session may edit its layout, so it never offers its owner the controls"
    )
    assert resp.get_json() == {"canEdit": True}


def test_another_account_may_not(client, user_and_token, db, tmp_curio):
    _, token = user_and_token
    pid = _create(client, token)
    other = _second_session(db)

    resp = client.get(f"/api/projects/{pid}/dashboard/can-edit", headers=_auth(other))

    assert resp.status_code == 200, resp.status_code
    assert resp.get_json() == {"canEdit": False}


def test_an_unknown_dataflow_is_a_plain_no(client, user_and_token, tmp_curio):
    _, token = user_and_token

    resp = client.get(
        "/api/projects/00000000-0000-0000-0000-000000000000/dashboard/can-edit",
        headers=_auth(token),
    )

    assert resp.status_code == 200, resp.status_code
    assert resp.get_json() == {"canEdit": False}


def test_asking_needs_a_session(client, user_and_token, tmp_curio):
    _, token = user_and_token
    pid = _create(client, token)

    resp = client.get(f"/api/projects/{pid}/dashboard/can-edit")

    assert resp.status_code == 401

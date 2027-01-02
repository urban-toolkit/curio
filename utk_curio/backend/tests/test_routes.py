import contextlib
import os

import pytest

from flask import current_app


@pytest.fixture(autouse=True)
def _node_code_runs_in_the_servers_process(monkeypatch):
    """Each test here runs with ``CURIO_ISOLATION=off``, the mode what it says
    of ``/file/`` holds for, whatever mode the environment names; a test that
    names a mode itself names it after this."""
    monkeypatch.setenv("CURIO_ISOLATION", "off")


# test the app routes
def test_app_routes(app):
    expected_app_endpoints = [
        "/static/<path:filename>",
        "/",
        "/live",
        "/version",
        "/file/<path:filename>",
        "/processPythonCode",
        "/processJavaScriptCode",
        "/api/monitor",
        "/api/monitor/storage",
        "/api/monitor/errors",
        "/api/monitor/errors/client",
        "/api/monitor/llm",
        "/api/monitor/usage",
        "/api/monitor/open-files",
    ]

    expected_app_routes = [
        "static",
        "api.root",
        "api.live",
        "api.version",
        "api.serve_launch_cwd_file",
        "api.process_python_code",
        "api.process_javascript_code",
        "monitor.monitor_route",
        "monitor.monitor_storage_route",
        "monitor.monitor_errors_route",
        "monitor.monitor_client_error_route",
        "monitor.monitor_llm_route",
        "monitor.monitor_usage_route",
        "monitor.monitor_open_files_route",
    ]

    with app.app_context():
        app_endpoints = [rule.endpoint for rule in current_app.url_map.iter_rules()]
        app_routes = [rule.rule for rule in current_app.url_map.iter_rules()]
    # expected_app_endpoints are URL rules; expected_app_routes are endpoint names
    for route in expected_app_endpoints:
        assert route in app_routes, f"Missing route: {route}"
    for endpoint in expected_app_routes:
        assert endpoint in app_endpoints, f"Missing endpoint: {endpoint}"


def test_removed_legacy_routes_stay_removed(app):
    """Routes deleted in the loose-endpoint sweep must not come back.

    Each of these had zero callers when it was removed: debug probes that
    leaked server paths (``/cwd``, ``/launchCwd``, ``/sharedDataPath``),
    deprecated 308 shims superseded by ``/api/auth/me`` (``/getUser``,
    ``/saveUserType``), an unused DB probe (``/checkDB`` - the container
    healthcheck uses ``/health``), and two endpoints superseded by the
    packages and datasets blueprints (``/installPackages`` ->
    ``/api/packages/workflow-deps/install``, ``/upload`` ->
    ``/api/datasets/import``).

    ``/datasets`` joined them for #142: the bare dataset browser that
    ``list_datasets`` fed, removed in 02056f69 along with the frontend
    DatasetsWindow. Every dataset surface is namespaced under
    ``/api/datasets/`` now.
    """
    removed = [
        "/cwd",
        "/launchCwd",
        "/sharedDataPath",
        "/getUser",
        "/saveUserType",
        "/checkDB",
        "/installPackages",
        "/upload",
        "/datasets",
        "/api/packages/install-deps",
        # The pre-agent LLM assistance. The Researcher (agent.curio.researcher)
        # explains a node, from the context it reads.
        "/llm/chat",
        "/llm/check",
        "/llm/clean",
    ]
    with app.app_context():
        app_routes = {rule.rule for rule in current_app.url_map.iter_rules()}
    for route in removed:
        assert route not in app_routes, (
            f"{route} was removed as a loose endpoint; re-add a caller "
            f"(and this test entry) before restoring it"
        )


def test_file_route_serves_relative_to_launch_cwd(app):
    """GET /file/<path> serves a file resolved relative to CURIO_LAUNCH_CWD."""
    launch_cwd = os.environ["CURIO_LAUNCH_CWD"]
    # The URL path is always forward-slash separated (that's what the frontend
    # sends). Build the filesystem path separately with os.path.join — using
    # os.path.join for the URL would emit a backslash on Windows, and the route
    # splits on '/', so it would 404.
    url_rel = "data/file_route_probe.txt"
    abs_path = os.path.join(launch_cwd, "data", "file_route_probe.txt")
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "wb") as f:
        f.write(b"curio-file-route-ok")
    try:
        # buffered=True so werkzeug reads the body and closes send_file's file
        # handle before returning — otherwise os.remove below raises
        # PermissionError on Windows (the file is still held open).
        resp = app.test_client().get(f"/file/{url_rel}", buffered=True)
        assert resp.status_code == 200
        assert resp.data == b"curio-file-route-ok"
    finally:
        os.remove(abs_path)


def test_file_route_blocks_path_traversal(app):
    """Path-traversal payloads escaping CURIO_LAUNCH_CWD never serve content."""
    resp = app.test_client().get("/file/..%2f..%2f..%2fetc%2fpasswd")
    # werkzeug may normalize the URL (404) or safe_join may reject it (403);
    # either way the file must not be served.
    assert resp.status_code != 200
    assert b"root:" not in resp.data


class TestVersionPassesTheSandboxIsolationFields:
    """The badge's two fields have to survive the proxy.

    ``/api/version`` is what the browser reads; it asks the sandbox and
    forwards the answer. The sandbox reports both the mode it *resolved*
    (``isolation``) and what execution actually did (``isolation_active``),
    and only the second can reveal a stack that resolved ``fork`` and is
    running node code in-process anyway. A proxy that dropped it would put the
    badge back to claiming a boundary that is not there.
    """

    def _get(self, app, payload, *, status=200, boom=None):
        from unittest import mock

        import requests

        from utk_curio.backend.app.execution import sandbox_client

        class _Response:
            status_code = status

            @staticmethod
            def json():
                return payload

        def _fake_get(*_args, **_kwargs):
            if boom is not None:
                raise boom
            return _Response()

        with mock.patch.object(sandbox_client._sandbox_session, "get", _fake_get):
            return app.test_client().get("/version").get_json()

    def test_both_fields_are_forwarded(self, app):
        body = self._get(app, {"isolation": "fork", "isolation_active": "fork"})
        assert body["isolation"] == "fork"
        assert body["isolation_active"] == "fork"

    def test_a_degraded_stack_is_forwarded_as_such(self, app):
        """The combination the field exists for; the proxy must not flatten it."""
        body = self._get(app, {"isolation": "fork", "isolation_active": "off"})
        assert body["isolation"] == "fork"
        assert body["isolation_active"] == "off"

    def test_an_older_sandbox_yields_unknown_not_off(self, app):
        """Absence is not evidence of a failed zygote.

        Reporting ``off`` here would make the badge say "not isolated" on an
        instance that is isolated, which is the mirror of the bug this guards.
        """
        body = self._get(app, {"isolation": "fork"})
        assert body["isolation_active"] == "unknown"

    def test_an_unreachable_sandbox_still_answers(self, app):
        """The badge must render when the sandbox is slow or down."""
        import requests

        body = self._get(app, None, boom=requests.RequestException("down"))
        assert body["isolation"] == "unknown"
        assert body["isolation_active"] == "unknown"
        assert body["version"]

    def test_the_memory_limit_nodes_run_under_is_forwarded(self, app):
        """What a deploy checks after it starts the stack: a cgroup."""
        import requests

        for limit in ("cgroup", "address space", "none"):
            body = self._get(app, {"isolation": "fork", "isolation_active": "pending", "memory_limit": limit})
            assert body["memory_limit"] == limit
        assert self._get(app, {"isolation": "fork"})["memory_limit"] == "unknown"
        assert self._get(app, None, boom=requests.RequestException("down"))["memory_limit"] == "unknown"


_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


@pytest.fixture()
def launch_at_repo(monkeypatch):
    """Pin the launch directory: another test may have left it pointing elsewhere."""
    monkeypatch.setenv("CURIO_LAUNCH_CWD", _REPO_ROOT)
    return _REPO_ROOT


def _probe(path, payload=b"curio-private-probe"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(payload)
    return path


def _served(app, url_rel):
    resp = app.test_client().get(f"/file/{url_rel}", buffered=True)
    return resp.status_code == 200 and b"curio-private-probe" in resp.data


def test_file_route_never_serves_the_database(app, monkeypatch):
    """The SQLite file holds every session and stored token.

    Served from the database's own directory, so the URL has no hidden segment
    and only the database rule can refuse it.
    """
    from utk_curio.backend.extensions import db

    with app.app_context():
        database = os.path.realpath(db.engine.url.database)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", os.path.dirname(database))
    resp = app.test_client().get(f"/file/{os.path.basename(database)}", buffered=True)
    assert resp.status_code == 404


def test_file_route_never_serves_hidden_paths(app, launch_at_repo):
    probes = [
        (".file-route-probe/secret.txt", os.path.join(launch_at_repo, ".file-route-probe", "secret.txt")),
        ("data/.file-route-probe", os.path.join(launch_at_repo, "data", ".file-route-probe")),
    ]
    try:
        for url_rel, path in probes:
            _probe(path)
            assert not _served(app, url_rel), url_rel
    finally:
        import shutil

        shutil.rmtree(os.path.join(launch_at_repo, ".file-route-probe"), ignore_errors=True)
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(launch_at_repo, "data", ".file-route-probe"))


def test_file_route_never_serves_curio_stores(app, monkeypatch, launch_at_repo):
    """The instance folder, the ``.curio`` state root and the dataset hub."""
    import shutil
    import uuid

    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root

    tag = uuid.uuid4().hex[:8]
    instance = os.path.join(launch_at_repo, f"instance-probe-{tag}")
    monkeypatch.setattr(app, "instance_path", instance)
    state = os.path.join(launch_at_repo, f"state-probe-{tag}")
    monkeypatch.setenv("CURIO_STATE_DIR", state)
    hub = os.path.join(launch_at_repo, f"hub-probe-{tag}")
    monkeypatch.setenv("CURIO_CATALOG_ROOT", hub)
    try:
        _probe(os.path.join(instance, "urban_workflow.db"))
        _probe(os.path.join(str(curio_root()), "users", "1", "llm-configs.json"))
        _probe(os.path.join(str(catalog_root()), "some.dataset@1", "data", "x.csv"))
        assert not _served(app, f"instance-probe-{tag}/urban_workflow.db")
        rel_state = os.path.relpath(str(curio_root()), launch_at_repo).replace(os.sep, "/")
        assert not _served(app, f"{rel_state}/users/1/llm-configs.json")
        assert not _served(app, f"hub-probe-{tag}/some.dataset@1/data/x.csv")
    finally:
        for path in (instance, state, hub):
            shutil.rmtree(path, ignore_errors=True)


@pytest.mark.parametrize(
    "url_rel",
    ["state/data/x.csv", "state/exec-scratch/users/1/work/x.csv", "state/exec-overlays/users/1/x.py"],
    ids=["shared_data", "exec_scratch", "exec_overlays"],
)
@pytest.mark.parametrize("named", ["absolute", "relative"])
def test_file_route_never_serves_the_shared_data_folder_or_the_folders_beside_it(app, monkeypatch, tmp_path, named, url_rel):
    """The shared data folder and the two folders beside it, ``exec-scratch``,
    which holds the folders node code writes, and ``exec-overlays``, which
    holds its libraries, are Curio's own whatever folder holds them: here
    ``state``, in the launch folder. A relative ``CURIO_SHARED_DATA`` names a
    folder of the launch folder, as the servers read it."""
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    _probe(os.path.join(str(tmp_path), *url_rel.split("/")))
    shared = os.path.join(str(tmp_path), "state", "data") if named == "absolute" else "state/data"
    monkeypatch.setenv("CURIO_SHARED_DATA", shared)
    assert not _served(app, url_rel), f"/file/{url_rel} with CURIO_SHARED_DATA={shared}"


def test_file_route_never_serves_the_monitor_folder_or_the_backends_own_files(app, monkeypatch, tmp_path):
    """The monitor's folder (``--monitor-dir``), the file of this Curio's LLM
    endpoints (``--llm-endpoint-file``) and that of the servers it asks for runs
    (``--run-servers-file``) are Curio's own, whatever their names in the launch
    folder."""
    from utk_curio.common.llm_endpoint import ENDPOINT_FILE_VARIABLE
    from utk_curio.common.run_servers import SERVERS_FILE_VARIABLE

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    histories = _probe(os.path.join(str(tmp_path), "histories", "usage.json"))
    endpoints = _probe(os.path.join(str(tmp_path), "config", "endpoints.ini"))
    monkeypatch.setenv("CURIO_MONITOR_DIR", os.path.dirname(histories))
    monkeypatch.setenv(ENDPOINT_FILE_VARIABLE, endpoints)
    monkeypatch.setenv(SERVERS_FILE_VARIABLE, _probe(os.path.join(str(tmp_path), "config", "servers.ini")))
    assert not _served(app, "histories/usage.json")
    assert not _served(app, "config/endpoints.ini")
    assert not _served(app, "config/servers.ini")


def test_file_route_never_serves_a_hidden_file_through_a_link(app, monkeypatch, tmp_path):
    """A link with a plain name, to a hidden folder or file of the launch
    folder, is refused as the hidden path is: by the real path it leads to."""
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    hidden = tmp_path / ".file-route-probe"
    _probe(str(hidden / "secret.txt"))
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "plain").symlink_to(hidden, target_is_directory=True)
    (tmp_path / "data" / "plain.txt").symlink_to(hidden / "secret.txt")
    assert not _served(app, "data/plain/secret.txt")
    assert not _served(app, "data/plain.txt")


def test_file_route_sends_the_file_its_checks_found(app, monkeypatch, tmp_path):
    """``/file/`` sends the file at the real path its checks found, never the
    path as written read again: a folder on that path that changes after the
    checks changes nothing sent."""
    from utk_curio.backend.app.api import routes

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    for folder, payload in (("checked", b"the file the checks found"), ("changed", b"another file")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "x.txt").write_bytes(payload)
    (tmp_path / "work").mkdir()
    hop = tmp_path / "work" / "hop"
    hop.symlink_to(tmp_path / "checked", target_is_directory=True)
    check = routes._is_private_path

    def check_then_change(*args, **kwargs):
        private = check(*args, **kwargs)
        hop.unlink()
        hop.symlink_to(tmp_path / "changed", target_is_directory=True)
        return private

    monkeypatch.setattr(routes, "_is_private_path", check_then_change)
    resp = app.test_client().get("/file/work/hop/x.txt", buffered=True)
    assert resp.status_code == 200, resp.status_code
    assert resp.data == b"the file the checks found"


def test_file_route_still_serves_example_extracts(app, launch_at_repo):
    """The Autark examples read their committed PBF extracts through /file/."""
    resp = app.test_client().get("/file/docs/examples/data/chicago_loop.osm.pbf", buffered=True)
    assert resp.status_code == 200
    assert len(resp.data) > 0


def test_file_route_still_serves_vendored_duckdb_extensions(app, launch_at_repo):
    """The browser's duckdb worker loads its extensions through /file/vendor/."""
    import glob

    found = sorted(glob.glob(os.path.join(launch_at_repo, "vendor", "duckdb-extensions", "**", "*.wasm"), recursive=True))
    assert found, "no vendored duckdb extension in this checkout"
    url_rel = os.path.relpath(found[0], launch_at_repo).replace(os.sep, "/")
    resp = app.test_client().get(f"/file/{url_rel}", buffered=True)
    assert resp.status_code == 200


def test_file_route_serves_the_vendored_duckdb_extensions_to_any_launch_folder(app, monkeypatch, tmp_path):
    """Curio's copy of DuckDB's extensions sits beside ``utk_curio/``, and a
    pip install starts from a folder of the user's, which holds none: the
    route still serves every one, byte for byte."""
    import glob
    import hashlib

    found = sorted(glob.glob(os.path.join(_REPO_ROOT, "vendor", "duckdb-extensions", "**", "*.wasm"), recursive=True))
    assert found, "no vendored duckdb extension in this checkout"
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    client = app.test_client()
    for path in found:
        url_rel = os.path.relpath(path, _REPO_ROOT).replace(os.sep, "/")
        resp = client.get(f"/file/{url_rel}", buffered=True)
        assert resp.status_code == 200, (
            f"/file/{url_rel} answered {resp.status_code} with Curio started from a folder without "
            f"vendor/, so the browser's duckdb worker fetches it from extensions.duckdb.org"
        )
        with open(path, "rb") as f:
            assert hashlib.sha256(resp.data).hexdigest() == hashlib.sha256(f.read()).hexdigest(), url_rel


@pytest.mark.parametrize(
    "url_rel, status",
    [(".file-route-probe/out/x.txt", 404), ("data/.file-route-probe/out/x.txt", 404), ("data/../../x.txt", 403)],
    ids=["hidden_folder", "hidden_folder_in_data", "leaving_the_launch_folder"],
)
def test_file_route_refuses_a_hidden_or_leaving_path_before_reading_a_folder_on_it(app, monkeypatch, tmp_path, url_rel, status):
    """A path with a hidden name answers 404 and one that leaves the launch
    folder as written answers 403, both before any folder on the path is
    read: a link in a hidden folder answers as the hidden folder does,
    wherever the link leads."""
    from utk_curio.backend.app.common import safe_paths

    launch = tmp_path / "launch"
    outside = tmp_path / "outside"
    _probe(str(outside / "x.txt"))
    for hidden in (launch / ".file-route-probe", launch / "data" / ".file-route-probe"):
        hidden.mkdir(parents=True)
        (hidden / "out").symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(launch))
    join = safe_paths.safe_join
    joined = []

    def recorded_join(base, *parts, **kwargs):
        if os.path.realpath(str(base)) == os.path.realpath(str(launch)):
            joined.append(parts)
        return join(base, *parts, **kwargs)

    monkeypatch.setattr(safe_paths, "safe_join", recorded_join)
    resp = app.test_client().get(f"/file/{url_rel}", buffered=True)
    assert (resp.status_code, joined) == (status, [])


def test_file_route_serves_only_the_shipped_folders_where_node_code_runs_isolated(app, monkeypatch, tmp_path):
    """Where node code runs isolated, in its account's own work folder, the
    folders Curio ships are the only files it opens by a relative path:
    ``/file/`` serves them alone, and a file of the launch folder answers 404."""
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    _probe(os.path.join(str(tmp_path), "data", "x.csv"))
    assert app.test_client().get("/file/data/x.csv", buffered=True).status_code == 404
    shipped = app.test_client().get("/file/docs/examples/data/chicago_loop.osm.pbf", buffered=True)
    assert shipped.status_code == 200
    assert len(shipped.data) > 0


@pytest.mark.parametrize(
    "variable",
    ["CURIO_DISCOVERY_ROOT", "CURIO_PACKAGES_ROOT", "CURIO_MODEL_WEIGHTS_DIR", "CURIO_BUCKET_MOUNTS_DIR"],
    ids=["discovery", "packages", "model_weights", "bucket_mounts"],
)
def test_file_route_never_serves_the_folders_curio_reads_its_catalogs_and_models_from(app, monkeypatch, tmp_path, variable):
    """The folders a start names for the Discovery Catalog, the packages,
    the models' weights and the bucket mounts are Curio's own, whatever their
    names in the launch folder; a file of the launch folder's own beside them
    is still served."""
    from utk_curio.backend.app.discovery.infrastructure import bucket_mounts

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    _probe(os.path.join(str(tmp_path), "named", "x.txt"))
    _probe(os.path.join(str(tmp_path), "data", "plain.txt"))
    monkeypatch.setenv(variable, str(tmp_path / "named"))
    if variable == bucket_mounts.DIR_VARIABLE:
        monkeypatch.setenv(bucket_mounts.SOCKET_VARIABLE, str(tmp_path / "mounts.sock"))
    assert not _served(app, "named/x.txt")
    assert _served(app, "data/plain.txt")


def test_file_route_answers_404_for_a_file_named_as_a_folder(app, monkeypatch, tmp_path):
    """A file's path with a ``/`` after it names a folder, and answers 404."""
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    _probe(os.path.join(str(tmp_path), "data", "x.pbf"))
    assert _served(app, "data/x.pbf")
    assert app.test_client().get("/file/data/x.pbf/", buffered=True).status_code == 404

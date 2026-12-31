"""Integration tests for the /api/packages endpoints."""

from __future__ import annotations

import copy
import io
import json
import zipfile

import pytest

from utk_curio.backend.app.packages.builder.factory import _STARTER_CODE_SENTINEL
from utk_curio.backend.app.packages.repositories import catalog_dir


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _multipart_auth(token):
    return {"Authorization": f"Bearer {token}"}


def _draft():
    return {
        "manifest": {
            "id": "ai.test.factory",
            "version": "1.0.0",
            "createdAt": "2000-01-01T00:00:00Z",
            "name": "Factory test",
            "publisher": "Tests",
            "description": "Built by the wizard",
            "license": "MIT",
            "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
            "permissions": [],
            "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [
                {
                    "id": "demo",
                    "label": "Demo",
                    "category": "computation",
                    "engine": "python",
                    "editor": "code",
                    "hasCode": True,
                    "hasWidgets": False,
                    "hasGrammar": False,
                    "inputPorts": [],
                    "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
                    "source": "sources/demo.py",
                }
            ],
        },
        "sources": {
            "demo": {
                "filename": "demo.py",
                # Source-driven detection (factory.py / dependency_scanner.py) populates
                # ``dependencies.python`` from these imports; the test no longer needs
                # to declare them manually in the manifest.
                "code": "import numpy\n\ndef run():\n    return {}\n",
            },
        },
    }


# ---------------------------------------------------------------------------
# GET /api/packages/catalog
# ---------------------------------------------------------------------------

def test_catalog_lists_committed_fixtures(client, user_and_token, tmp_curio):
    """The catalog lists the packages Curio ships, ``curio.weather@1`` among them."""
    _, token = user_and_token
    resp = client.get("/api/packages/catalog", headers=_auth(token))
    assert resp.status_code == 200
    packages = resp.get_json()["packages"]
    ids = {p["packageId"] for p in packages}
    assert "curio.weather" in ids
    item = next(p for p in packages if p["packageId"] == "curio.weather")
    assert item["installed"] is False
    assert item["dirName"] == "curio.weather@1"
    assert item["lineage"] is None
    assert item["familyKey"] == "curio.weather@1"
    assert isinstance(item["installUpdatedAtMs"], int)
    assert isinstance(item["createdAtMs"], int)
    assert item["channel"] == "stable"
    body = resp.get_json()
    assert "families" in body and isinstance(body["families"], list)
    assert "catalogCollisions" in body and isinstance(body["catalogCollisions"], list)


def test_list_installed_serializes_lineage(
    client, user_and_token, tmp_curio, install_package, manifest_dict,
):
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    uk = _user_dir_key(user)
    lineage = {
        "forkedFrom": {"packageId": "ai.upstream.catalog", "major": 1},
        "root": {"packageId": "ai.upstream.catalog", "major": 1},
    }
    install_package(
        uk,
        manifest=manifest_dict(package_id="curio.test.lineage.package", lineage=lineage),
    )
    resp = client.get("/api/packages", headers=_auth(token))
    assert resp.status_code == 200
    package = next(p for p in resp.get_json()["packages"] if p["packageId"] == "curio.test.lineage.package")
    assert package["lineage"] == lineage
    assert package["familyKey"] == "ai.upstream.catalog@1"
    assert isinstance(package["installUpdatedAtMs"], int)
    assert isinstance(package["createdAtMs"], int)


def test_list_installed_orders_by_created_at_ms_newest_first(
    client, user_and_token, tmp_curio, install_package, manifest_dict,
):
    """``GET /api/packages`` lists packages sorted by canonical ``manifest.createdAt``."""

    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    uk = _user_dir_key(user)
    install_package(
        uk,
        manifest=manifest_dict(
            package_id="ai.sort.older",
            created_at="2020-01-01T00:00:00Z",
        ),
    )
    install_package(
        uk,
        manifest=manifest_dict(
            package_id="ai.sort.newer",
            created_at="2030-01-01T00:00:00Z",
        ),
    )
    packages = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    ours = [p for p in packages if p["packageId"] in ("ai.sort.older", "ai.sort.newer")]
    assert [p["packageId"] for p in ours] == ["ai.sort.newer", "ai.sort.older"]

def test_catalog_requires_auth(client, tmp_curio):
    resp = client.get("/api/packages/catalog")
    assert resp.status_code == 401


def test_install_from_catalog_endpoint(client, user_and_token, tmp_curio):
    """Hitting /catalog/install with a fixture's ``dirName`` materialises it."""
    _, token = user_and_token
    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": "curio.weather@1"}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["package"]["packageId"] == "curio.weather"

    listing = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    assert "curio.weather" in {p["packageId"] for p in listing}


def test_install_from_catalog_rejects_unknown(client, user_and_token, tmp_curio):
    _, token = user_and_token
    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": "ai.test.unknown@1"}),
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# POST /api/packages/upload -> GET /api/packages -> DELETE /api/packages/<dir>
# ---------------------------------------------------------------------------

def _archive_from_draft(d: dict) -> bytes:
    """Build a zip from a factory-shaped draft (no HTTP roundtrip)."""
    from utk_curio.backend.app.packages.builder.factory import build_package_archive
    return build_package_archive(d).archive


def _staged(user) -> list[str]:
    """The staging folders of *user*'s account, an archive's on its way in or
    out among them, by name."""
    from utk_curio.backend.app.packages.repositories.store import user_package_staging_dir

    return sorted(path.name for path in user_package_staging_dir(str(user.id)).glob("stage-*"))


def test_upload_then_list_then_delete(client, user_and_token, tmp_curio):
    _, token = user_and_token
    archive = _archive_from_draft(_draft())
    resp = client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(archive), "factory.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["package"]["packageId"] == "ai.test.factory"
    assert "manifest.json" in body["integrity"]

    listing = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    ids = {p["packageId"] for p in listing}
    assert "ai.test.factory" in ids

    resp = client.delete("/api/packages/ai.test.factory@1", headers=_auth(token))
    assert resp.status_code == 204
    listing = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    assert "ai.test.factory" not in {p["packageId"] for p in listing}


def test_upload_duplicate_without_replace_is_rejected(client, user_and_token, tmp_curio):
    _, token = user_and_token
    archive = _archive_from_draft(_draft())
    client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(archive), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    resp = client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(archive), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "already installed" in resp.get_json()["error"]


def test_upload_replace(client, user_and_token, tmp_curio):
    _, token = user_and_token
    archive = _archive_from_draft(_draft())
    client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(archive), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    bumped = _draft()
    bumped["manifest"]["version"] = "2.0.0"
    archive2 = _archive_from_draft(bumped)
    resp = client.post(
        "/api/packages/upload?replace=true",
        data={"file": (io.BytesIO(archive2), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201
    assert resp.get_json()["replacedExisting"] is True


def test_delete_unknown_package_returns_404(client, user_and_token, tmp_curio):
    _, token = user_and_token
    resp = client.delete("/api/packages/ai.unknown@1", headers=_auth(token))
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /api/packages/<dir>/archive
# ---------------------------------------------------------------------------

def test_export_after_install(client, user_and_token, tmp_curio):
    _, token = user_and_token
    archive = _archive_from_draft(_draft())
    client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(archive), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    resp = client.get(
        "/api/packages/ai.test.factory@1/archive", headers=_auth(token)
    )
    assert resp.status_code == 200
    assert resp.mimetype == "application/zip"
    # Round-trip: the exported archive must be itself installable.
    with zipfile.ZipFile(io.BytesIO(resp.data), "r") as zf:
        names = set(zf.namelist())
    assert "manifest.json" in names
    assert "sources/demo.py" in names
    assert "integrity.json" not in names


def test_archive_sets_content_disposition_filename(client, user_and_token, tmp_curio):
    """The download name comes from this header, and only a route test can see it.

    ``packagesApi.downloadArchive`` synthesises ``<dirName>.curio.zip`` client
    side and ignores the header entirely, so no browser test can catch the
    server dropping it - but anything fetching the endpoint directly (curl, a
    script, a future client that does read it) depends on it.
    """
    _, token = user_and_token
    client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(_archive_from_draft(_draft())), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    resp = client.get(
        "/api/packages/ai.test.factory@1/archive", headers=_auth(token)
    )
    assert resp.status_code == 200
    assert resp.headers["Content-Disposition"] == (
        'attachment; filename="ai.test.factory@1.curio.zip"'
    )


@pytest.mark.parametrize("read", ["left-unread", "read-to-its-end"])
def test_an_archives_folder_is_gone_once_its_download_exists(client, user_and_token, tmp_curio, read):
    """GET /archive writes the archive for its download alone, in a staging
    folder of its own, and that folder is gone once the response exists:
    before any of the archive is read, so a download left partway leaves
    nothing behind, and after it is read to its end. The download is the
    same archive, under the same name and type."""
    user, token = user_and_token
    client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(_archive_from_draft(_draft())), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    before = _staged(user)

    with client.get("/api/packages/ai.test.factory@1/archive", headers=_auth(token), buffered=False) as resp:
        if read == "read-to-its-end":
            resp.get_data()
            # As a server ends a response it has sent whole.
            resp.close()
        assert _staged(user) == before, f"the archive's staging folder is still there ({read})"
        assert resp.status_code == 200
        assert resp.mimetype == "application/zip"
        assert resp.headers["Content-Disposition"] == 'attachment; filename="ai.test.factory@1.curio.zip"'
        with zipfile.ZipFile(io.BytesIO(resp.get_data()), "r") as zf:
            names = set(zf.namelist())
    assert {"manifest.json", "sources/demo.py"} <= names


def test_export_then_upload_with_replace_round_trips(client, user_and_token, tmp_curio):
    """install -> GET /archive -> POST /upload?replace=true over HTTP.

    The byte round trip is covered at the installer layer and ``replace`` is
    covered on its own, but not the two joined - which is the actual shape of
    "export a package, edit it, put it back".
    """
    _, token = user_and_token
    client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(_archive_from_draft(_draft())), "x.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    exported = client.get(
        "/api/packages/ai.test.factory@1/archive", headers=_auth(token)
    ).data

    # Without replace the coordinate collides.
    rejected = client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(exported), "again.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert rejected.status_code == 400
    assert "already installed" in rejected.get_json()["error"]

    # With it, the same bytes reinstall cleanly.
    accepted = client.post(
        "/api/packages/upload?replace=true",
        data={"file": (io.BytesIO(exported), "again.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert accepted.status_code == 201, accepted.get_json()
    body = accepted.get_json()
    assert body["replacedExisting"] is True
    assert body["package"]["packageId"] == "ai.test.factory"


# ---------------------------------------------------------------------------
# The install paths that wrote package files and never ran pip
# ---------------------------------------------------------------------------
#
# Sideload, "Save and install" and "Reload from catalog" each installed a
# package and left its declared python deps to nobody. The wizard case is the
# sharpest: the build DERIVES ``dependencies.python`` from the node's source,
# so a node body that imports a library produced a manifest declaring it, an
# install that ignored the declaration, and a first run that failed on it.


@pytest.fixture()
def pip_spy(monkeypatch):
    """Record what pip was asked to install; never actually install."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    asked: list[dict] = []

    def _install(deps, on_line=None):
        asked.append(dict(deps))
        return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

    monkeypatch.setattr(pip_runner, "install_python_deps", _install)
    monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {})
    return asked


def _draft_importing(library: str) -> dict:
    """A wizard draft whose node body imports *library*, and nothing else."""
    draft = _draft()
    draft["sources"]["demo"]["code"] = (
        f"import {library}\n\ndef run():\n    return {{}}\n"
    )
    return draft


def _upload(client, token, archive, name="factory.curio.zip"):
    return client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(archive), name)},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )


def test_factory_install_installs_the_deps_it_derived_from_the_source(
    client, user_and_token, tmp_curio, pip_spy,
):
    """The manifest says the node needs it, so the install has to provide it."""
    _, token = user_and_token
    resp = client.post(
        "/api/packages/factory/install",
        data=json.dumps(_draft_importing("shapely")),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert pip_spy == [{"shapely": "*"}]
    assert resp.get_json()["importErrors"] == {}


def test_upload_installs_the_archives_declared_deps(
    client, user_and_token, tmp_curio, pip_spy,
):
    """A sideload is a distribution path, not a file copy.

    ``installToProject`` cannot repair this afterwards either: it returns early
    for a package that is already in the store.
    """
    _, token = user_and_token
    archive = _archive_from_draft(_draft_importing("shapely"))

    resp = _upload(client, token, archive)

    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert pip_spy == [{"shapely": "*"}]


def test_reload_from_catalog_installs_the_packages_declared_deps(
    client, user_and_token, tmp_curio, pip_spy,
):
    """Reached precisely when the package is misbehaving.

    Restoring the files and leaving the libraries alone repairs the half that
    was probably not broken.
    """
    _, token = user_and_token
    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": "curio.weather@1"}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert pip_spy == [
        {"geopandas": ">=1.1.3", "numpy": ">=1.26", "pandas": ">=3.0.2",
         "pythermalcomfort": "^3.9", "rasterio": ">=1.5.0", "rasterstats": "^0.20"},
    ]


@pytest.mark.parametrize("route", ["upload", "factory", "catalog"])
def test_every_file_first_install_reports_a_library_that_cannot_be_imported(
    client, user_and_token, tmp_curio, monkeypatch, route,
):
    """pip exiting 0 is not the library working, on every one of these too.

    A wheel whose native extension cannot load records a perfectly good
    version, so pip reports "already satisfied" and changes nothing. Without
    this the response is a clean 201 and the user meets the failure later as a
    node's ImportError.
    """
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    monkeypatch.setattr(
        pip_runner, "install_python_deps",
        lambda deps, on_line=None: pip_runner.InstallReport(
            installed=[], skipped=sorted(deps)),
    )
    monkeypatch.setattr(
        pip_runner, "import_failures",
        lambda deps: {"rasterio": "ImportError: DLL load failed"},
    )
    _, token = user_and_token

    if route == "upload":
        resp = _upload(client, token, _archive_from_draft(_draft_importing("rasterio")))
    elif route == "factory":
        resp = client.post(
            "/api/packages/factory/install",
            data=json.dumps(_draft_importing("rasterio")),
            headers=_auth(token),
        )
    else:
        resp = client.post(
            "/api/packages/catalog/install",
            data=json.dumps({"dirName": "curio.weather@1"}),
            headers=_auth(token),
        )

    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.get_json()["importErrors"] == {
        "rasterio": "ImportError: DLL load failed",
    }


def test_a_pip_failure_is_reported_and_the_package_stays_installed(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """The files are installed either way, so a 502 would describe neither.

    Discarding a package the user just authored to punish an unreachable index
    is a worse answer than naming the library that did not arrive.
    """
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    def _fail(deps, on_line=None):
        raise pip_runner.PipInstallError("ERROR: No matching distribution found")

    monkeypatch.setattr(pip_runner, "install_python_deps", _fail)
    monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {})
    _, token = user_and_token

    resp = client.post(
        "/api/packages/factory/install",
        data=json.dumps(_draft_importing("shapely")),
        headers=_auth(token),
    )

    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert "No matching distribution" in resp.get_json()["dependencyError"]

    listing = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    assert "ai.test.factory" in {p["packageId"] for p in listing}


def test_a_declaration_pip_cannot_parse_is_reported_not_a_500(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """A manifest is not a form field, and the files are already written.

    ``PipSpecError`` is not a ``PipInstallError``, so a declaration pip's
    grammar rejects escaped the dependency step and became a 500 AFTER the
    package had been installed - a response describing neither what happened
    nor what to do. Reached without anyone typing a constraint: a third-party
    ``.curio.zip`` can carry ``">= 1.26"``, and the wizard derives
    ``dependencies.python`` from a node body, so a private module name lands in
    the manifest as a requirement.
    """
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    def _bad_spec(deps, on_line=None):
        raise pip_runner.PipSpecError(
            "'>= 1.26' is not a valid version constraint for 'numpy'")

    monkeypatch.setattr(pip_runner, "install_python_deps", _bad_spec)
    monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {})
    _, token = user_and_token

    resp = _upload(client, token, _archive_from_draft(_draft_importing("numpy")))

    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert "not a valid version constraint" in body.get("dependencyError", ""), body
    # And the package it is describing really is installed.
    listing = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    assert "ai.test.factory" in {p["packageId"] for p in listing}


def test_a_package_declaring_nothing_never_pays_for_a_probe(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """The probe costs a subprocess and ~19s of cold imports; it is not free."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    def _boom(*a, **kw):  # pragma: no cover
        raise AssertionError("probed a package that declares no python deps")

    monkeypatch.setattr(pip_runner, "import_failures", _boom)
    monkeypatch.setattr(pip_runner, "install_python_deps", _boom)
    _, token = user_and_token

    draft = _draft()
    draft["sources"]["demo"]["code"] = "def run():\n    return {}\n"
    resp = client.post(
        "/api/packages/factory/install", data=json.dumps(draft), headers=_auth(token),
    )

    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.get_json()["importErrors"] == {}


# ---------------------------------------------------------------------------
# POST /api/packages/factory/build + /factory/install
# ---------------------------------------------------------------------------

def test_factory_build_returns_zip(client, user_and_token, tmp_curio):
    _, token = user_and_token
    resp = client.post(
        "/api/packages/factory/build",
        data=json.dumps(_draft()),
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.mimetype == "application/zip"
    assert resp.headers["X-Curio-Package-Dir"] == "ai.test.factory@1"
    assert resp.headers["X-Curio-Package-Version"] == "1.0.0"
    # The browser reads the download name from Content-Disposition
    # (packagesApi.factoryBuild), so the server must actually send it.
    assert resp.headers["Content-Disposition"] == (
        'attachment; filename="ai.test.factory@1-1.0.0.curio.zip"'
    )
    with zipfile.ZipFile(io.BytesIO(resp.data), "r") as zf:
        names = set(zf.namelist())
    assert "manifest.json" in names
    assert "sources/demo.py" in names
    # integrity.json is computed post-extraction by the installer, never shipped
    # in an archive. Regressing this would make every archive carry stale hashes.
    assert "integrity.json" not in names


@pytest.mark.parametrize("read", ["left-unread", "read-to-its-end"])
def test_a_built_drafts_folder_is_gone_once_its_download_exists(client, user_and_token, tmp_curio, read):
    """/factory/build writes the draft's archive for its download alone, in a
    staging folder of its own, and that folder is gone once the response
    exists: before any of the archive is read, so a download left partway
    leaves nothing behind, and after it is read to its end. The download is
    the same archive, under the same name and type."""
    user, token = user_and_token
    before = _staged(user)

    with client.post(
        "/api/packages/factory/build", data=json.dumps(_draft()), headers=_auth(token), buffered=False,
    ) as resp:
        if read == "read-to-its-end":
            resp.get_data()
            # As a server ends a response it has sent whole.
            resp.close()
        assert _staged(user) == before, f"the built archive's staging folder is still there ({read})"
        assert resp.status_code == 200
        assert resp.mimetype == "application/zip"
        assert resp.headers["Content-Disposition"] == 'attachment; filename="ai.test.factory@1-1.0.0.curio.zip"'
        with zipfile.ZipFile(io.BytesIO(resp.get_data()), "r") as zf:
            names = set(zf.namelist())
    assert {"manifest.json", "sources/demo.py"} <= names


def test_save_as_package_from_a_node_whose_code_holds_chips_lists_its_libraries(
    client, user_and_token, tmp_curio,
):
    """#707: a node reads its inputs, their columns and layers, its widgets
    and selections through ``[!! ... !!]`` references. They are not Python, so
    the import scan could not parse the node's code and the package it was
    saved as listed none of its libraries."""
    _, token = user_and_token
    draft = _draft()
    draft["sources"]["demo"]["code"] = (
        "import numpy as np\n"
        "from shapely.geometry import box\n"
        "frame = [!! input_0 !!]\n"
        "roads = [!! input_1:roads !!]\n"
        "area = frame[[!! input_0.area !!]]\n"
        "scale = [!! factor !!] * [!! season !!]\n"
        "picked = [!! selection picked !!]\n"
        "return np.asarray(area) * scale\n"
    )
    resp = client.post(
        "/api/packages/factory/build",
        data=json.dumps(draft),
        headers=_auth(token),
    )
    assert resp.status_code == 200, resp.get_data()[:300]
    with zipfile.ZipFile(io.BytesIO(resp.data), "r") as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["dependencies"]["python"] == {"numpy": "*", "shapely": "*"}


def _two_template_draft():
    """A draft for a package with two code templates, each with distinct source."""
    draft = _draft()
    draft["manifest"]["templates"] = [
        {
            "id": f"{name}-kind",
            "label": name.title(),
            "category": "computation",
            "engine": "python",
            "editor": "code",
            "hasCode": True,
            "hasWidgets": False,
            "hasGrammar": False,
            "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
            "source": f"sources/{name}-kind.py",
        }
        for name in ("foo", "bar")
    ]
    draft["sources"] = {
        "foo-kind": {"filename": "foo-kind.py", "code": "def run():\n    return 'foo-original'\n"},
        "bar-kind": {"filename": "bar-kind.py", "code": "def run():\n    return 'bar-original'\n"},
    }
    return draft


def test_factory_build_preserves_unedited_sources(client, user_and_token, tmp_curio):
    """Export must not blank the code of templates the user didn't edit.

    ``factory_install`` calls ``preserve_unedited_sources`` before building;
    ``factory_build`` historically did not. Save-As only carries the real body
    for the one canvas template - every sibling arrives as a STARTER_CODE
    placeholder - so Export shipped a zip whose other node kinds had lost their
    code, while Save preserved them. Importing such a zip elsewhere silently
    destroys work, which is the same failure
    ``test_factory.py::test_preserve_unedited_sources_restores_real_source_for_placeholder_kind``
    guards on the install path.
    """
    _, token = user_and_token
    original = _two_template_draft()
    install = client.post(
        "/api/packages/factory/install",
        data=json.dumps(original),
        headers=_auth(token),
    )
    assert install.status_code == 201

    # Save-As rebuild: foo is really edited, bar carries the placeholder.
    edited_foo = "def run():\n    return 'foo-edited'\n"
    rebuild = _two_template_draft()
    rebuild["sources"] = {
        "foo-kind": {"filename": "foo-kind.py", "code": edited_foo},
        "bar-kind": {"filename": "bar-kind.py", "code": _STARTER_CODE_SENTINEL},
    }
    resp = client.post(
        "/api/packages/factory/build",
        data=json.dumps(rebuild),
        headers=_auth(token),
    )
    assert resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp.data), "r") as zf:
        foo_body = zf.read("sources/foo-kind.py").decode("utf-8")
        bar_body = zf.read("sources/bar-kind.py").decode("utf-8")
    assert foo_body == edited_foo
    assert bar_body == "def run():\n    return 'bar-original'\n", (
        "Export blanked an unedited sibling template. factory_build must call "
        "preserve_unedited_sources like factory_install does."
    )


@pytest.mark.parametrize("route, answers", [("build", 200), ("install", 201)])
def test_a_node_saved_over_another_leaves_nothing_of_it(client, user_and_token, tmp_curio, route, answers):
    """The draft names the template that is the saved node (``saved``), for an
    export as for a save: a Data Pool saved over a code node holds neither its
    code nor its file, and the package's other node keeps its code."""
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    original = _two_template_draft()
    assert client.post(
        "/api/packages/factory/install", data=json.dumps(original), headers=_auth(token),
    ).status_code == 201

    save_as = _two_template_draft()
    pool, _other = save_as["manifest"]["templates"]
    pool.update(editor="none", hasCode=False, behavior="data-pool")
    del pool["source"]
    save_as["sources"] = {"bar-kind": {"filename": "bar-kind.py", "code": _STARTER_CODE_SENTINEL}}
    resp = client.post(
        f"/api/packages/factory/{route}",
        data=json.dumps({**save_as, "saved": "foo-kind", "replace": True}),
        headers=_auth(token),
    )
    assert resp.status_code == answers, resp.get_data()[:300]

    if route == "build":
        with zipfile.ZipFile(io.BytesIO(resp.data), "r") as zf:
            files = {name: zf.read(name).decode("utf-8") for name in zf.namelist()}
    else:
        root = package_dir(_user_dir_key(user), "ai.test.factory@1")
        files = {path.relative_to(root).as_posix(): path.read_text() for path in root.rglob("*") if path.is_file()}
    assert json.loads(files["manifest.json"])["templates"] == save_as["manifest"]["templates"]
    assert "sources/foo-kind.py" not in files
    assert files["sources/bar-kind.py"] == original["sources"]["bar-kind"]["code"]


def test_save_as_into_an_installed_package_keeps_everything_it_does_not_change(
    client, user_and_token, tmp_curio, monkeypatch,
):
    """#432: Save as package node into an existing package rebuilt it from the
    modal's draft, which models only a package's sources and a few manifest
    keys, and the installer then replaced the directory. README, LICENSE,
    ``scripts/``, ``backend/``, ``behaviorScript``, template keys like
    ``badge``, and every declared range were lost.

    The id is deliberately one the shared catalog does not hold: for a package
    that is also in the catalog, the next listing re-copies the catalog version
    over any saved change (#564), which would hide what this test checks.
    """
    from utk_curio.backend.app.packages.application import provisioning
    from utk_curio.backend.app.packages.domain import backend_contract as bc
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    # The package carries a backend, so its deps route to an overlay: keep pip off the network.
    monkeypatch.setattr(provisioning, "_overlay_import_failures", lambda *a, **k: {})
    monkeypatch.setattr(backend_runtime, "build_overlay", lambda *a, **k: {"libs": [], "bytes": 0})

    manifest = {
        "id": "ai.test.saveinto", "version": "1.0.0", "name": "Save into", "publisher": "Tests",
        "description": "d", "license": "MIT",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
        "permissions": [bc.PERMISSION_SERVER_CODE],
        "behaviorScript": "scripts/behaviors.js",
        "dependencies": {"packages": {}, "python": {"numpy": ">=1.24", "rasterio": ">=1.3"}, "js": {}},
        "templates": [{
            "id": "demo", "label": "Demo", "category": "computation", "engine": "python",
            "editor": "code", "hasCode": True, "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
            "source": "sources/demo.py", "badge": "NEW", "grammarId": "demo-grammar",
        }],
        "backend": {"entry": "backend/handler.py",
                    "handlers": [{"name": "count", "timeoutClass": "quick"}]},
    }
    base_files = {
        "sources/demo.py": "import numpy\nreturn input_0\n",
        "README.md": "# Save into\n",
        "LICENSE": "MIT License\n",
        "scripts/behaviors.js": "/* the package's own interface */\n",
        "backend/handler.py": "import rasterio\nHANDLERS = {}\n",
    }
    user, token = user_and_token
    assert _upload(client, token, _zip({"manifest.json": json.dumps(manifest), **base_files})).status_code == 201

    # What NodeSaveAsModal sends for an installed target: the modelled manifest
    # keys, the existing template with a placeholder body, the canvas node as a
    # new template, and no README or LICENSE text.
    modelled = {k: manifest[k] for k in (
        "id", "version", "name", "publisher", "description", "license",
        "compatibility", "permissions", "dependencies")}
    existing = {k: v for k, v in manifest["templates"][0].items() if k not in ("badge", "grammarId")}
    added = {**existing, "id": "added", "label": "Added", "source": "sources/added.py"}
    save_as = {
        "manifest": {**modelled, "templates": [existing, added]},
        "sources": {
            "demo": {"filename": "demo.py", "code": _STARTER_CODE_SENTINEL},
            "added": {"filename": "added.py", "code": "import shapely\nreturn input_0\n"},
        },
        "readme": "", "license_text": "", "replace": True,
    }
    resp = client.post("/api/packages/factory/install", data=json.dumps(save_as), headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)

    root = package_dir(_user_dir_key(user), "ai.test.saveinto@1")
    for rel, body in base_files.items():
        assert (root / rel).read_text() == body, f"{rel} did not survive the save"
    assert (root / "sources" / "added.py").read_text() == "import shapely\nreturn input_0\n"
    saved = json.loads((root / "manifest.json").read_text())
    assert saved["behaviorScript"] == "scripts/behaviors.js"
    assert saved["backend"] == manifest["backend"]
    by_id = {t["id"]: t for t in saved["templates"]}
    assert set(by_id) == {"demo", "added"}
    assert by_id["demo"]["badge"] == "NEW" and by_id["demo"]["grammarId"] == "demo-grammar"
    # Declared ranges stay; a name only the new node imports arrives at "*";
    # a name only a carried-forward file imports (backend/) is still declared.
    assert saved["dependencies"]["python"] == {"numpy": ">=1.24", "rasterio": ">=1.3", "shapely": "*"}


def test_factory_install_creates_package(client, user_and_token, tmp_curio):
    _, token = user_and_token
    resp = client.post(
        "/api/packages/factory/install",
        data=json.dumps(_draft()),
        headers=_auth(token),
    )
    assert resp.status_code == 201
    listing = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    assert "ai.test.factory" in {p["packageId"] for p in listing}


def test_factory_rejects_malformed_draft(client, user_and_token, tmp_curio):
    _, token = user_and_token
    bad = _draft()
    bad["manifest"]["id"] = "not valid"  # not reverse-DNS
    resp = client.post(
        "/api/packages/factory/build",
        data=json.dumps(bad),
        headers=_auth(token),
    )
    assert resp.status_code == 400


def test_factory_install_rejects_read_only_package(client, user_and_token, tmp_curio):
    """Read-only packages (built-in or curated) refuse factory-install writes."""
    _, token = user_and_token
    draft = _draft()
    draft["manifest"]["readOnly"] = True
    resp = client.post(
        "/api/packages/factory/install",
        data=json.dumps(draft),
        headers=_auth(token),
    )
    assert resp.status_code == 400
    assert "read-only" in resp.get_json()["error"]


def test_remove_package_rejects_curio_builtin(client, user_and_token, tmp_curio):
    """DELETE on a curio.builtin@<major> dir must be rejected before touching disk."""
    _, token = user_and_token
    resp = client.delete("/api/packages/curio.builtin@1", headers=_auth(token))
    assert resp.status_code == 400
    assert "built-in" in resp.get_json()["error"]


# ---------------------------------------------------------------------------
# PATCH /api/packages/<dir_name> — metadata editor backing endpoint
# ---------------------------------------------------------------------------

def _install_factory_demo(client, token):
    resp = client.post(
        "/api/packages/factory/install",
        data=json.dumps(_draft()),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)


def test_patch_package_metadata_round_trip(client, user_and_token, tmp_curio):
    """PATCH updates editable metadata, validates, and returns the new payload."""
    _, token = user_and_token
    _install_factory_demo(client, token)
    resp = client.patch(
        "/api/packages/ai.test.factory@1",
        data=json.dumps({
            "description": "Updated description from PATCH",
            "license": "Apache-2.0",
            "publisher": "Tests Updated",
            "permissions": ["filesystem.read"],
            "readme": "# Updated README\n",
        }),
        headers=_auth(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    pkg = body["package"]
    assert pkg["description"] == "Updated description from PATCH"
    assert pkg["license"] == "Apache-2.0"
    assert pkg["publisher"] == "Tests Updated"
    assert pkg["permissions"] == ["filesystem.read"]
    assert pkg["readme"] == "# Updated README\n"


def test_patch_package_metadata_omitted_readme_preserves_existing(client, user_and_token, tmp_curio):
    """Omitting `readme` leaves the on-disk README untouched."""
    _, token = user_and_token
    _install_factory_demo(client, token)
    client.patch(
        "/api/packages/ai.test.factory@1",
        data=json.dumps({"readme": "# original"}),
        headers=_auth(token),
    )
    # Subsequent PATCH without readme must not destroy the existing README.
    resp = client.patch(
        "/api/packages/ai.test.factory@1",
        data=json.dumps({"description": "still here"}),
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.get_json()["package"]["readme"] == "# original"


def test_patch_package_metadata_empty_readme_removes_file(client, user_and_token, tmp_curio):
    """Passing an empty `readme` unlinks the on-disk README."""
    _, token = user_and_token
    _install_factory_demo(client, token)
    client.patch(
        "/api/packages/ai.test.factory@1",
        data=json.dumps({"readme": "# something"}),
        headers=_auth(token),
    )
    resp = client.patch(
        "/api/packages/ai.test.factory@1",
        data=json.dumps({"readme": ""}),
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert "readme" not in resp.get_json()["package"]


def test_patch_package_metadata_rejects_disallowed_keys(client, user_and_token, tmp_curio):
    """PATCH refuses to mutate identity fields (id, version, kinds, dependencies, etc.)."""
    _, token = user_and_token
    _install_factory_demo(client, token)
    resp = client.patch(
        "/api/packages/ai.test.factory@1",
        data=json.dumps({"id": "ai.test.other"}),
        headers=_auth(token),
    )
    assert resp.status_code == 400
    assert "not editable" in resp.get_json()["error"]


def test_patch_package_metadata_rejects_readonly_builtin(client, user_and_token, tmp_curio):
    """Read-only packages (curio.builtin@1) return 403 — no defacement allowed."""
    from utk_curio.backend.app.packages import seed_dev_packages
    from utk_curio.backend.app.projects.services import _user_dir_key
    user, token = user_and_token
    # Auto-seeding fires for ``guest`` at app boot; this test uses a real user
    # so we must seed builtin into that user's store explicitly.
    seed_dev_packages(user_key=_user_dir_key(user))
    resp = client.patch(
        "/api/packages/curio.builtin@1",
        data=json.dumps({"description": "haha"}),
        headers=_auth(token),
    )
    assert resp.status_code == 403


def test_patch_package_metadata_404_for_missing(client, user_and_token, tmp_curio):
    _, token = user_and_token
    resp = client.patch(
        "/api/packages/ai.not.installed@1",
        data=json.dumps({"description": "x"}),
        headers=_auth(token),
    )
    assert resp.status_code == 404


PATCHED_README = "# Patched README\n"


def test_patched_metadata_and_readme_survive_export_and_reupload(
    client, user_and_token, tmp_curio
):
    """PATCH -> GET /archive -> DELETE -> POST /upload keeps every edited field.

    The last leg of authoring a package is editing its metadata, and the archive
    is how it leaves this machine. Those two are tested separately today: PATCH
    against the payload it returns, export against a package nobody edited. The
    join is what a user actually does, and it has a real seam in it - ``license``
    and ``permissions`` live in ``manifest.json`` while ``readme`` is a sibling
    file the PATCH writes only after the manifest revalidates, so the two halves
    travel independently and only one of them is in the manifest the exporter
    re-zips.

    The README comparison is byte-exact on purpose: ``write_text`` translates
    line endings by default, so without ``newline=""`` in the route a README
    authored on Windows would ship CRLF and the same edit would produce a
    different archive per author OS.

    Kept at the route layer because it is the cheapest place the whole join
    fits; ``test_package_metadata_roundtrip_e2e.py`` drives the same path
    through the two modals that produce this body.
    """
    _, token = user_and_token
    _install_factory_demo(client, token)

    patched = client.patch(
        "/api/packages/ai.test.factory@1",
        data=json.dumps({
            "publisher": "Publisher After Patch",
            "license": "Apache-2.0",
            "permissions": ["filesystem.read", "network.fetch"],
            "readme": PATCHED_README,
        }),
        headers=_auth(token),
    )
    assert patched.status_code == 200, patched.get_data(as_text=True)

    exported = client.get(
        "/api/packages/ai.test.factory@1/archive", headers=_auth(token)
    )
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.data), "r") as zf:
        names = set(zf.namelist())
        assert "README.md" in names, sorted(names)
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert zf.read("README.md").decode("utf-8") == PATCHED_README
    assert manifest["publisher"] == "Publisher After Patch"
    assert manifest["license"] == "Apache-2.0"
    assert manifest["permissions"] == ["filesystem.read", "network.fetch"]

    # Uninstall first: no UI path sets ``replace``, so a plain re-import is the
    # real shape of loading an exported package back in.
    removed = client.delete(
        "/api/packages/ai.test.factory@1", headers=_auth(token)
    )
    assert removed.status_code == 204

    reimported = client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(exported.data), "patched.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert reimported.status_code == 201, reimported.get_data(as_text=True)

    listing = client.get("/api/packages", headers=_auth(token)).get_json()["packages"]
    pkg = next(p for p in listing if p["dirName"] == "ai.test.factory@1")
    assert pkg["publisher"] == "Publisher After Patch"
    assert pkg["license"] == "Apache-2.0"
    assert pkg["permissions"] == ["filesystem.read", "network.fetch"]
    assert pkg["readme"] == PATCHED_README


# ---------------------------------------------------------------------------
# GET /api/packages/factory/capabilities + POST publish-catalog
# ---------------------------------------------------------------------------


def test_factory_capabilities_reflect_publish_env_switch(client, user_and_token, monkeypatch):
    from utk_curio.backend.app.packages.routes import common as routes_common

    _, token = user_and_token
    # Default — preserve prior behavior: publish is allowed.
    r1 = client.get("/api/packages/factory/capabilities", headers=_auth(token))
    assert r1.status_code == 200
    assert r1.get_json()["catalogPublish"] is True

    monkeypatch.setattr(routes_common, "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH", False)
    r_off = client.get("/api/packages/factory/capabilities", headers=_auth(token))
    assert r_off.status_code == 200
    assert r_off.get_json()["catalogPublish"] is False

    monkeypatch.setattr(routes_common, "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH", True)
    r2 = client.get("/api/packages/factory/capabilities", headers=_auth(token))
    assert r2.status_code == 200
    assert r2.get_json()["catalogPublish"] is True


def test_factory_publish_catalog_forbidden_when_env_off(client, user_and_token, monkeypatch):
    from utk_curio.backend.app.packages.routes import common as routes_common

    monkeypatch.setattr(routes_common, "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH", False)
    _, token = user_and_token
    resp = _publish(client, token, "ai.test.factory@1")
    assert resp.status_code == 403
    body = resp.get_json()
    assert "error" in body
    assert "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH" in body["error"]


def _install_draft(client, token, draft, *, replace=False) -> str:
    """Install *draft* into the caller's store, as Save As does; answers its dirName."""
    resp = client.post(
        "/api/packages/factory/install",
        data=json.dumps({**draft, "replace": replace}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["package"]["dirName"]


def _publish(client, token, dir_name, *, replace=False):
    """Publish the caller's installed copy of *dir_name*."""
    return client.post(
        "/api/packages/factory/publish-catalog",
        data=json.dumps({"dirName": dir_name, "replace": replace}),
        headers=_auth(token),
    )


def test_factory_publish_catalog_writes_to_stub_root(client, user_and_token, monkeypatch, tmp_path):
    """Publish redirects catalog root to ``tmp_path`` so we don't touch committed fixtures."""
    fake_root = tmp_path / "fixture_packages"
    fake_root.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: fake_root)

    draft = _draft()
    draft["manifest"]["id"] = "ai.test.catalog.pub"
    _, token = user_and_token
    dir_name = _install_draft(client, token, draft)

    resp = _publish(client, token, dir_name)
    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["package"]["packageId"] == "ai.test.catalog.pub"
    assert body["replacedExisting"] is False
    assert body["catalogDir"] == str(fake_root / "ai.test.catalog.pub@1")
    published = fake_root / "ai.test.catalog.pub@1"
    assert published.is_dir()
    assert (published / "manifest.json").is_file()

    dup = _publish(client, token, dir_name)
    assert dup.status_code == 400
    assert "already exists" in dup.get_json()["error"]

    bumped = copy.deepcopy(draft)
    bumped["manifest"]["version"] = "9.9.9"
    _install_draft(client, token, bumped, replace=True)
    rep = _publish(client, token, dir_name, replace=True)
    assert rep.status_code == 201
    rep_body = rep.get_json()
    assert rep_body["replacedExisting"] is True
    assert rep_body["package"]["version"] == "9.9.9"


def test_publish_needs_the_package_installed(client, user_and_token, monkeypatch, tmp_path):
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: tmp_path)
    _, token = user_and_token
    resp = _publish(client, token, "ai.test.nowhere@1")
    assert resp.status_code == 404, resp.get_data(as_text=True)
    assert not (tmp_path / "ai.test.nowhere@1").exists()


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in files.items():
            zf.writestr(name, body)
    return buf.getvalue()


def _shipped_files(root) -> dict[str, bytes]:
    """Every file of a package directory but the bookkeeping each copy writes for itself."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != "integrity.json" and not p.name.startswith(".")
    }


def test_publish_copies_the_installed_package_as_it_is(client, user_and_token, monkeypatch, tmp_path):
    """#433: publish used to rebuild the package from a draft of its listing row,
    which has no README, LICENSE or ``scripts/``, no ``behaviorScript``, and
    turned every declared range into ``*``. The catalog copy is now the store
    copy, byte for byte."""
    fake_root = tmp_path / "fixture_packages"
    fake_root.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: fake_root)
    manifest = {
        "id": "ai.test.rich", "version": "1.0.0", "name": "Rich", "publisher": "Tests",
        "description": "d", "license": "MIT",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": 1}, "permissions": [],
        "behaviorScript": "scripts/behaviors.js",
        "dependencies": {"packages": {}, "python": {"numpy": ">=1.24"}, "js": {}},
        "templates": [{
            "id": "demo", "label": "Demo", "category": "computation", "engine": "python",
            "editor": "code", "hasCode": True, "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
            "source": "sources/demo.py", "badge": "NEW",
        }],
    }
    archive = _zip({
        "manifest.json": json.dumps(manifest),
        "sources/demo.py": "import numpy\nreturn input_0\n",
        "README.md": "# Rich\n",
        "LICENSE": "MIT License\n",
        "scripts/behaviors.js": "/* the package's own interface */\n",
    })
    user, token = user_and_token
    assert _upload(client, token, archive).status_code == 201

    resp = _publish(client, token, "ai.test.rich@1")
    assert resp.status_code == 201, resp.get_data(as_text=True)

    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    store = _shipped_files(package_dir(_user_dir_key(user), "ai.test.rich@1"))
    catalog = _shipped_files(fake_root / "ai.test.rich@1")
    assert catalog == store
    assert {"README.md", "LICENSE", "scripts/behaviors.js"} <= set(catalog)
    published = json.loads(catalog["manifest.json"])
    assert published["dependencies"]["python"] == {"numpy": ">=1.24"}
    assert published["behaviorScript"] == "scripts/behaviors.js"
    assert published["templates"][0]["badge"] == "NEW"


def _make_user(db, username: str, token: str):
    from utk_curio.backend.app.users.models import User, UserSession

    u = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(u)
    db.session.flush()
    db.session.add(UserSession(user_id=u.id, token=token))
    db.session.commit()
    return u


def test_a_replace_publish_refuses_a_package_someone_else_published(
    client, db, user_and_token, monkeypatch, tmp_path,
):
    """Only the publisher may replace a catalog package, as only the publisher
    may remove it: the shared catalog is every user's, and a replace is a
    removal followed by a write."""
    fake_root = tmp_path / "fixture_packages"
    fake_root.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: fake_root)
    draft = _draft()
    draft["manifest"]["id"] = "ai.test.catalog.owned"
    _, alice = user_and_token
    dir_name = _install_draft(client, alice, draft)
    assert _publish(client, alice, dir_name).status_code == 201

    # Bob holds his own package under the same coordinate.
    _make_user(db, "bob", "bob-token")
    theirs = copy.deepcopy(draft)
    theirs["manifest"]["version"] = "9.9.9"
    _install_draft(client, "bob-token", theirs)
    resp = _publish(client, "bob-token", dir_name, replace=True)
    assert resp.status_code == 403, resp.get_data(as_text=True)
    assert "Only the account that published this package can replace it" in resp.get_json()["error"]
    published = json.loads((fake_root / "ai.test.catalog.owned@1" / "manifest.json").read_text())
    assert published["version"] == "1.0.0"

    # The publisher still may.
    mine = copy.deepcopy(draft)
    mine["manifest"]["version"] = "1.0.1"
    _install_draft(client, alice, mine, replace=True)
    assert _publish(client, alice, dir_name, replace=True).status_code == 201


def test_a_replace_publish_refuses_a_package_nobody_published(
    client, user_and_token, monkeypatch, tmp_path,
):
    """A package that shipped with the deployment has no publisher record, so
    nobody may replace it from the UI, as nobody may unpublish it."""
    fake_root = tmp_path / "fixture_packages"
    fake_root.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: fake_root)
    draft = _draft()
    draft["manifest"]["id"] = "ai.test.catalog.shipped"
    from utk_curio.backend.app.packages.builder.factory import build_package_archive

    catalog_dir.publish_package_archive_to_catalog_dir(
        build_package_archive(draft).archive, fake_root,
    )
    _, token = user_and_token
    bumped = copy.deepcopy(draft)
    bumped["manifest"]["version"] = "9.9.9"
    dir_name = _install_draft(client, token, bumped)
    resp = _publish(client, token, dir_name, replace=True)
    assert resp.status_code == 403, resp.get_data(as_text=True)


def test_unpublish_from_catalog_removes_fixture(client, user_and_token, monkeypatch, tmp_path):

    fake_root = tmp_path / "fixture_packages"
    fake_root.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: fake_root)

    draft = _draft()
    draft["manifest"]["id"] = "ai.test.catalog.unpub"
    _, token = user_and_token

    pub = _publish(client, token, _install_draft(client, token, draft))
    assert pub.status_code == 201
    published = fake_root / "ai.test.catalog.unpub@1"
    assert published.is_dir()

    ok = client.delete(
        "/api/packages/catalog/ai.test.catalog.unpub@1",
        headers=_auth(token),
    )
    assert ok.status_code == 204
    assert not published.exists()

    missing = client.delete(
        "/api/packages/catalog/ai.test.catalog.unpub@1",
        headers=_auth(token),
    )
    assert missing.status_code == 404


def test_unpublish_from_catalog_forbidden_when_env_off(client, user_and_token, monkeypatch):
    from utk_curio.backend.app.packages.routes import common as routes_common

    monkeypatch.setattr(routes_common, "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH", False)
    _, token = user_and_token
    resp = client.delete(
        "/api/packages/catalog/ai.test.catalog.unpub@1",
        headers=_auth(token),
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# POST /api/packages/resolve
# ---------------------------------------------------------------------------

def test_resolve_ok(client, user_and_token, tmp_curio):
    _, token = user_and_token
    client.post(
        "/api/packages/factory/install",
        data=json.dumps(_draft()),
        headers=_auth(token),
    )
    resp = client.post(
        "/api/packages/resolve",
        data=json.dumps({"packages": ["ai.test.factory@1"]}),
        headers=_auth(token),
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["conflicts"] == []
    assert body["lockfile"]["installedPackages"][0]["dirName"] == "ai.test.factory@1"
    # Source-driven dep detection pins to "*" (no version constraint); the
    # resolver carries that range through to the lockfile unchanged.
    assert "numpy" in body["lockfile"]["pythonDeps"]


def test_resolve_falls_back_to_catalog_for_uninstalled_package(
    client, user_and_token, tmp_curio,
):
    """The pre-install conflict probe in NodesHub posts both installed
    packages *and* the catalog candidate to ``/resolve``. The candidate has
    no manifest in the user's package store, so the route has to read it
    from the committed catalog fixture — otherwise the user can never
    get past the InstallDialog after uninstalling a package.
    """
    _, token = user_and_token
    # Catalog candidate that the user has not installed.
    resp = client.post(
        "/api/packages/resolve",
        data=json.dumps({"packages": ["curio.weather@1"]}),
        headers=_auth(token),
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["conflicts"] == []
    assert body["lockfile"]["installedPackages"][0]["dirName"] == "curio.weather@1"
    # Catalog manifest's deps came through.
    assert "rasterio" in body["lockfile"]["pythonDeps"]


def _upload_with_python_deps(client, token, make_archive, manifest_dict, package_id, deps):
    """Install a package whose manifest declares *deps* as written.

    The factory derives a package's Python deps from its imports, so it cannot
    pin a version range. An uploaded archive keeps the manifest's ranges.
    """
    manifest = manifest_dict(package_id=package_id, python_deps=deps)
    kind = f"{package_id.rsplit('.', 1)[-1]}-kind"
    manifest["templates"][0].update(
        id=kind, templateDir=f"starters/{kind}", defaultTemplate=f"starters/{kind}/Default.py",
    )
    archive = make_archive(
        manifest=manifest, sources={kind: {"Default.py": "def run():\n    return {}\n"}},
    )
    resp = client.post(
        "/api/packages/upload",
        data={"file": (io.BytesIO(archive), f"{package_id}.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)


def test_resolve_catalog_fallback_still_reports_conflicts(
    client, user_and_token, tmp_curio, make_archive, manifest_dict,
):
    """Installed package + catalog candidate with incompatible ranges must
    still surface as a 409: the override only changes *where* the
    candidate's manifest comes from, not the conflict semantics."""
    _, token = user_and_token

    # An installed package that conflicts with the Weather catalog candidate's
    # ``rasterio >=1.5.0``: ``^0.36`` means ``<1.0.0``.
    _upload_with_python_deps(
        client, token, make_archive, manifest_dict, "ai.test.rasterio0", {"rasterio": "^0.36"},
    )

    resp = client.post(
        "/api/packages/resolve",
        data=json.dumps({
            "packages": ["ai.test.rasterio0@1", "curio.weather@1"],
        }),
        headers=_auth(token),
    )
    assert resp.status_code == 409, resp.get_json()
    body = resp.get_json()
    assert any(c["package"] == "rasterio" for c in body["conflicts"])


def test_resolve_catalog_candidate_alongside_the_builtin_package(
    client, user_and_token, tmp_curio,
):
    """The install probe the UI actually sends: candidate **plus** builtin.

    This is the gap that let #154 ship. The test above resolves
    ``curio.weather@1`` on its own, but no real install ever looks like
    that - ``useNodeCatalogBrowse.onInstall`` posts every installed package plus
    the candidate, and ``curio.builtin@1`` is force-reseeded for every user, so
    it is always in that list.

    A shipped package once declared ``geopandas ^0.14`` (i.e. ``<1.0.0``) against builtin's
    ``>=1.1.3``. Disjoint, so the resolver correctly 409'd and the Install button
    stayed disabled - permanently, because builtin is ``readOnly`` and refuses to
    uninstall. Resolving the candidate alone could never see it.
    """
    _, token = user_and_token
    resp = client.post(
        "/api/packages/resolve",
        data=json.dumps({"packages": ["curio.builtin@1", "curio.weather@1"]}),
        headers=_auth(token),
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["conflicts"] == [], (
        "a shipped catalog package must be installable next to the mandatory "
        "built-in package; the install dialog's advice to 'uninstall one of the "
        "conflicting packages' is impossible to follow when one of them is "
        "curio.builtin@1"
    )
    # Each merged range is the stricter of the two: builtin's floor where the
    # candidate's is no higher, and the candidate's where it is
    # (``rasterio >=1.4`` in builtin). Neither loosens what gets
    # pip-installed.
    assert body["lockfile"]["pythonDeps"]["geopandas"] == ">=1.1.3"
    assert body["lockfile"]["pythonDeps"]["rasterio"] == ">=1.5.0"


def test_resolve_unknown_package_still_errors(client, user_and_token, tmp_curio):
    """A package that is neither installed nor in the catalog must still
    surface the precise 'is malformed' error so the wizard / probe gets
    a useful message — the catalog fallback only suppresses the false
    negative when the manifest *does* exist somewhere on disk."""
    _, token = user_and_token
    resp = client.post(
        "/api/packages/resolve",
        data=json.dumps({"packages": ["ai.not.there@1"]}),
        headers=_auth(token),
    )
    assert resp.status_code == 400
    assert "manifest.json" in resp.get_json()["error"]


def test_resolve_conflict_returns_409(
    client, user_and_token, tmp_curio, make_archive, manifest_dict,
):
    _, token = user_and_token
    _upload_with_python_deps(
        client, token, make_archive, manifest_dict, "ai.test.alpha", {"rasterio": "^1.3"},
    )
    _upload_with_python_deps(
        client, token, make_archive, manifest_dict, "ai.test.beta", {"rasterio": "^2.0"},
    )
    resp = client.post(
        "/api/packages/resolve",
        data=json.dumps({"packages": ["ai.test.alpha@1", "ai.test.beta@1"]}),
        headers=_auth(token),
    )
    assert resp.status_code == 409
    body = resp.get_json()
    assert any(c["package"] == "rasterio" for c in body["conflicts"])


# ---------------------------------------------------------------------------
# POST /api/packages/catalog/install with replace, the install behind the Node
# Catalog's Update.
#
# A plain install is a no-op once a copy exists in the user store, so Update
# installs with replace=true; without that, the catalog's files (including a
# rebuilt scripts/behaviors.js) never reach the running app.
# ---------------------------------------------------------------------------

def _write_catalog_package(root, manifest: dict, sources: dict[str, str]) -> str:
    """Materialise a package directory under *root*; returns its dirName."""
    dir_name = f"{manifest['id']}@{manifest['compatibility']['major']}"
    package_root = root / dir_name
    (package_root / "sources").mkdir(parents=True, exist_ok=True)
    (package_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    for name, body in sources.items():
        (package_root / "sources" / name).write_text(body, encoding="utf-8")
    return dir_name


@pytest.fixture()
def fake_catalog(tmp_path, monkeypatch):
    """Point the packages routes at a throwaway catalog directory.

    The real catalog is <repo_root>/packages/, which tests must not mutate.
    """
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: catalog)
    return catalog


def test_catalog_install_replace_picks_up_edited_sources(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """An install with replace overwrites the installed copy with the catalog's current bits."""
    _, token = user_and_token
    manifest = manifest_dict(package_id="ai.test.reload", major=1)
    manifest["templates"] = [
        {
            "id": "reload-kind",
            "label": "Reload kind",
            "category": "computation",
            "engine": "python",
            "editor": "code",
            "hasCode": True,
            "hasWidgets": False,
            "hasGrammar": False,
            "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
            "source": "sources/reload-kind.py",
        }
    ]
    dir_name = _write_catalog_package(
        fake_catalog, manifest, {"reload-kind.py": "return 'first'\n"}
    )

    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": dir_name}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.get_json()["replacedExisting"] is False

    file_url = f"/api/packages/{dir_name}/file/sources/reload-kind.py"
    body = client.get(file_url, headers=_auth(token)).get_data(as_text=True)
    assert "first" in body

    # Author edits the package on disk...
    (fake_catalog / dir_name / "sources" / "reload-kind.py").write_text(
        "return 'second'\n", encoding="utf-8"
    )

    # ...and a plain install does nothing, because a copy already exists.
    # This is why Update installs with replace.
    stale = client.get(file_url, headers=_auth(token)).get_data(as_text=True)
    assert "first" in stale

    # An install with replace takes the edited files.
    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": dir_name, "replace": True}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.get_json()["replacedExisting"] is True

    fresh = client.get(file_url, headers=_auth(token)).get_data(as_text=True)
    assert "second" in fresh
    assert "first" not in fresh


def test_catalog_install_without_replace_rejects_existing(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """The same coordinate cannot be installed twice without replace."""
    _, token = user_and_token
    manifest = manifest_dict(package_id="ai.test.twice", major=1)
    dir_name = _write_catalog_package(fake_catalog, manifest, {})

    first = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": dir_name}),
        headers=_auth(token),
    )
    assert first.status_code == 201, first.get_data(as_text=True)

    second = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": dir_name}),
        headers=_auth(token),
    )
    assert second.status_code == 400
    assert "already installed" in second.get_json()["error"].lower()


def test_catalog_install_replace_refreshes_behavior_bundle(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """A rebuilt scripts/behaviors.js reaches the user store on an install with replace.

    This is the custom-UI case: the frontend fetches the bundle from the
    *installed* copy, so the replace is what makes a rebuilt bundle live.
    """
    _, token = user_and_token
    manifest = manifest_dict(package_id="ai.test.uinode", major=1)
    manifest["behaviorScript"] = "scripts/behaviors.js"
    dir_name = f"{manifest['id']}@1"
    package_root = fake_catalog / dir_name
    (package_root / "scripts").mkdir(parents=True)
    (package_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    bundle = package_root / "scripts" / "behaviors.js"
    bundle.write_text("/* build 1 */\n", encoding="utf-8")

    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": dir_name}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)

    bundle_url = f"/api/packages/{dir_name}/file/scripts/behaviors.js"
    assert "build 1" in client.get(bundle_url, headers=_auth(token)).get_data(as_text=True)

    bundle.write_text("/* build 2 */\n", encoding="utf-8")
    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": dir_name, "replace": True}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)

    served = client.get(bundle_url, headers=_auth(token)).get_data(as_text=True)
    assert "build 2" in served


# ---------------------------------------------------------------------------
# A user's change to a package that is also in the catalog (#564).
#
# Every listing refreshes an installed copy from the catalog when the two
# differ, so that a fix shipped at an unchanged version reaches existing
# installs (#194). A difference the user made is not that, and refreshing it
# undid their change on the next listing, which Save As triggers itself.
# ---------------------------------------------------------------------------

_LISTINGS = [
    "/api/packages",
    "/api/packages/catalog",
    "/api/packages/defaults",
    "/api/packages/libraries",
]


def _code_template(template_id: str) -> dict:
    return {
        "id": template_id,
        "label": template_id.title(),
        "category": "computation",
        "engine": "python",
        "editor": "code",
        "hasCode": True,
        "hasWidgets": False,
        "hasGrammar": False,
        "inputPorts": [],
        "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
        "source": f"sources/{template_id}.py",
    }


def _shared_catalog_package(fake_catalog, manifest_dict) -> str:
    """``ai.test.shared@1`` in the catalog, holding one template, ``one``."""
    manifest = manifest_dict(package_id="ai.test.shared", major=1)
    manifest["templates"] = [_code_template("one")]
    return _write_catalog_package(fake_catalog, manifest, {"one.py": "return 'one'\n"})


def _install_from_catalog(client, token, dir_name, *, replace=False):
    resp = client.post(
        "/api/packages/catalog/install",
        data=json.dumps({"dirName": dir_name, "replace": replace}),
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)


def _save_as_into_shared(client, token) -> str:
    """Save as package node into ``ai.test.shared@1``, a new template ``two``,
    the draft the Save As modal sends."""
    draft = _draft()
    draft["manifest"]["id"] = "ai.test.shared"
    draft["manifest"]["templates"] = [_code_template("two")]
    draft["sources"] = {"two": {"filename": "two.py", "code": "def run():\n    return 'two'\n"}}
    return _install_draft(client, token, draft, replace=True)


def _store_manifest(user, dir_name) -> dict:
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    path = package_dir(_user_dir_key(user), dir_name) / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _store_templates(user, dir_name) -> list[str]:
    return sorted(t["id"] for t in _store_manifest(user, dir_name)["templates"])


def _move_the_catalog(fake_catalog, dir_name) -> None:
    """What an upgrade does: the catalog's files change, the coordinate does not."""
    (fake_catalog / dir_name / "sources" / "one.py").write_text(
        "return 'one, fixed'\n", encoding="utf-8",
    )


@pytest.mark.parametrize("listing", _LISTINGS)
def test_a_change_saved_into_a_catalog_package_survives_the_next_listing(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict, listing,
):
    """The issue's steps: add the package, Save As into it, list."""
    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)

    _save_as_into_shared(client, token)
    assert _store_templates(user, dir_name) == ["one", "two"]

    assert client.get(listing, headers=_auth(token)).status_code == 200
    assert _store_templates(user, dir_name) == ["one", "two"], (
        f"GET {listing} put the catalog's copy back over the user's save"
    )


def test_a_change_survives_even_after_the_catalog_moves(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """The user's copy is theirs now. A catalog change reaches it through
    Update, never underneath it."""
    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)
    _save_as_into_shared(client, token)

    _move_the_catalog(fake_catalog, dir_name)
    client.get("/api/packages", headers=_auth(token))

    assert _store_templates(user, dir_name) == ["one", "two"]


def test_an_upload_over_a_catalog_package_survives_the_next_listing(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)

    draft = _draft()
    draft["manifest"]["id"] = "ai.test.shared"
    draft["manifest"]["templates"] = [_code_template("two")]
    draft["sources"] = {"two": {"filename": "two.py", "code": "def run():\n    return 'two'\n"}}
    resp = client.post(
        "/api/packages/upload?replace=true",
        data={"file": (io.BytesIO(_archive_from_draft(draft)), "shared.curio.zip")},
        headers=_multipart_auth(token),
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)

    client.get("/api/packages", headers=_auth(token))

    assert _store_templates(user, dir_name) == ["two"]


def test_a_metadata_edit_to_a_catalog_package_survives_the_catalog_moving(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """Found while fixing #564: the PATCH rewrote ``manifest.json`` and left
    ``integrity.json`` quoting the old one, so the copy still read as the
    catalog's and the next catalog change replaced the edit."""
    from utk_curio.backend.app.packages.repositories.archive import _build_integrity
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)

    resp = client.patch(
        f"/api/packages/{dir_name}",
        data=json.dumps({"description": "My own notes"}),
        headers=_auth(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)

    _move_the_catalog(fake_catalog, dir_name)
    client.get("/api/packages", headers=_auth(token))

    assert _store_manifest(user, dir_name)["description"] == "My own notes"
    store = package_dir(_user_dir_key(user), dir_name)
    recorded = json.loads((store / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    assert recorded == _build_integrity(store), "integrity.json no longer describes the files"


def test_a_catalog_change_still_reaches_a_copy_nobody_changed(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """#194, through the routes: the guarantee the refresh exists for."""
    _, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)

    _move_the_catalog(fake_catalog, dir_name)
    client.get("/api/packages", headers=_auth(token))

    served = client.get(
        f"/api/packages/{dir_name}/file/sources/one.py", headers=_auth(token),
    ).get_data(as_text=True)
    assert "fixed" in served


def test_the_e2e_stale_probe_plants_what_an_upgrade_leaves(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """``test_package_refresh_e2e`` makes its copy stale through
    ``/api/testing/package-store``. What that plants has to be what an upgrade
    leaves, a catalog copy older than the catalog, or the e2e proves a branch
    users never take."""
    from utk_curio.backend.app.packages.repositories import seed_state
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)
    probe = {"username": user.username, "dirName": dir_name, "path": "sources/one.py"}

    stale = client.post("/api/testing/package-store", json={**probe, "action": "stale"}).get_json()
    assert stale["sha256"] != stale["catalog_sha256"]
    assert seed_state.load(_user_dir_key(user))[dir_name].catalog_copy is not None

    client.get("/api/packages", headers=_auth(token))

    after = client.post("/api/testing/package-store", json={**probe, "action": "hash"}).get_json()
    assert after["sha256"] == after["catalog_sha256"]


def test_update_puts_a_changed_copy_back_on_the_catalogs_track(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict,
):
    """Update (#434) is a catalog install with replace: it discards the user's
    change, and from then on catalog changes reach the copy again."""
    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)
    _save_as_into_shared(client, token)

    _install_from_catalog(client, token, dir_name, replace=True)
    assert _store_templates(user, dir_name) == ["one"]

    _move_the_catalog(fake_catalog, dir_name)
    client.get("/api/packages", headers=_auth(token))

    served = client.get(
        f"/api/packages/{dir_name}/file/sources/one.py", headers=_auth(token),
    ).get_data(as_text=True)
    assert "fixed" in served


# A copy with no origin on record: one from before #564, or one whose record
# was lost. Listing used to replace it whenever it differed from the catalog,
# which threw away the user's change (the audit of #570). It is now replaced
# only when it is provably an untouched earlier catalog copy.

def _seed_state_file(user):
    from utk_curio.backend.app.packages.repositories import seed_state
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    return user_packages_dir(_user_dir_key(user)) / seed_state.STATE_FILENAME


@pytest.mark.parametrize("listing", _LISTINGS)
@pytest.mark.parametrize("lost", ["corrupt", "deleted"])
def test_a_saved_change_survives_a_lost_seed_record(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict, listing, lost,
):
    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)
    _save_as_into_shared(client, token)

    state = _seed_state_file(user)
    if lost == "corrupt":
        state.write_text("{not valid json", encoding="utf-8")
    else:
        state.unlink()

    assert client.get(listing, headers=_auth(token)).status_code == 200
    assert _store_templates(user, dir_name) == ["one", "two"], (
        f"GET {listing} replaced the user's save once its record was {lost}"
    )


@pytest.mark.parametrize("listing", _LISTINGS)
def test_an_upload_survives_when_its_record_was_never_written(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict, monkeypatch, listing,
):
    """The install's record write is best-effort, so a failure leaves the
    user's copy with no origin on record."""
    from utk_curio.backend.app.packages.repositories import seed_state
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    draft = _draft()
    draft["manifest"]["id"] = "ai.test.shared"
    draft["manifest"]["templates"] = [_code_template("two")]
    draft["sources"] = {"two": {"filename": "two.py", "code": "def run():\n    return 'two'\n"}}

    def _disk_full(*_a, **_kw):
        raise OSError("No space left on device")

    with monkeypatch.context() as patched:
        patched.setattr(seed_state, "mark_installed", _disk_full)
        resp = client.post(
            "/api/packages/upload?replace=true",
            data={"file": (io.BytesIO(_archive_from_draft(draft)), "shared.curio.zip")},
            headers=_multipart_auth(token),
            content_type="multipart/form-data",
        )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert dir_name not in seed_state.load(_user_dir_key(user))

    assert client.get(listing, headers=_auth(token)).status_code == 200
    assert _store_templates(user, dir_name) == ["two"]


@pytest.mark.parametrize("listing", _LISTINGS)
def test_a_metadata_edit_from_before_the_record_survives_the_catalog_moving(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict, monkeypatch, listing,
):
    """Before #564 a metadata edit rewrote ``manifest.json`` and left
    ``integrity.json`` quoting the catalog's map, with no origin on record."""
    from utk_curio.backend.app.packages.repositories import seed_state
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)
    store = package_dir(_user_dir_key(user), dir_name)
    shipped = json.loads((store / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    known = {**seed_state.legacy_catalog_digests(), dir_name: frozenset({seed_state.copy_digest(shipped)})}
    monkeypatch.setattr(seed_state, "legacy_catalog_digests", lambda: known)

    manifest = _store_manifest(user, dir_name)
    manifest["description"] = "My own notes"
    (store / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    seed_state.clear(_user_dir_key(user), dir_name)

    _move_the_catalog(fake_catalog, dir_name)
    assert client.get(listing, headers=_auth(token)).status_code == 200

    assert _store_manifest(user, dir_name)["description"] == "My own notes"


def test_an_untouched_copy_from_before_the_record_still_follows_the_catalog(
    client, user_and_token, tmp_curio, fake_catalog, manifest_dict, monkeypatch,
):
    """#194 for the copies a release finds with no origin on record: one that
    is byte for byte an earlier catalog copy is refreshed."""
    from utk_curio.backend.app.packages.repositories import seed_state
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    dir_name = _shared_catalog_package(fake_catalog, manifest_dict)
    _install_from_catalog(client, token, dir_name)
    store = package_dir(_user_dir_key(user), dir_name)
    shipped = json.loads((store / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    known = {**seed_state.legacy_catalog_digests(), dir_name: frozenset({seed_state.copy_digest(shipped)})}
    monkeypatch.setattr(seed_state, "legacy_catalog_digests", lambda: known)
    seed_state.clear(_user_dir_key(user), dir_name)

    _move_the_catalog(fake_catalog, dir_name)
    client.get("/api/packages", headers=_auth(token))

    served = client.get(
        f"/api/packages/{dir_name}/file/sources/one.py", headers=_auth(token),
    ).get_data(as_text=True)
    assert "fixed" in served


# ---------------------------------------------------------------------------
# GET /api/packages/<dir>/archive for a package this account never installed
# ---------------------------------------------------------------------------

class TestExportFromTheCatalog:
    """The catalog page exports every row it lists (#275).

    ``export_package_archive`` read the user's store only, so "View details
    -> Export" on a catalog row the account had not added answered
    ``package X is not installed`` - true, and useless from a page whose whole
    point is that the package is right there. The route now falls back to the
    committed catalog copy.
    """

    #: In the shipped catalog, and in no store until an account adds it or a
    #: start with the examples seeds it, which no test here does.
    CATALOG_ONLY = "curio.weather@1"

    def test_catalog_only_package_exports_the_catalog_copy(self, client, user_and_token, tmp_curio):
        _, token = user_and_token
        r = client.get(f"/api/packages/{self.CATALOG_ONLY}/archive", headers=_auth(token))
        assert r.status_code == 200, r.get_json()
        assert r.mimetype == "application/zip"
        assert f'filename="{self.CATALOG_ONLY}.curio.zip"' in r.headers["Content-Disposition"]
        with zipfile.ZipFile(io.BytesIO(r.data)) as zf:
            names = zf.namelist()
            manifest = json.loads(zf.read("manifest.json"))
        assert manifest["id"] == "curio.weather"
        assert any(n.startswith("sources/") for n in names), names
        # The installer's own record never travels in an archive.
        assert "integrity.json" not in names

    def test_an_installed_copy_still_wins(self, client, user_and_token, tmp_curio):
        from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
        from utk_curio.backend.app.packages.repositories.store import package_dir
        from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        user_key = _user_dir_key(user)
        install_package_from_directory(user_key, catalog_root() / self.CATALOG_ONLY)
        # Change the installed copy so the two sources are distinguishable.
        readme = package_dir(user_key, self.CATALOG_ONLY) / "README.md"
        readme.write_text("installed copy", encoding="utf-8")

        r = client.get(f"/api/packages/{self.CATALOG_ONLY}/archive", headers=_auth(token))
        assert r.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r.data)) as zf:
            assert zf.read("README.md").decode("utf-8") == "installed copy"

    def test_a_package_in_neither_place_is_still_404(self, client, user_and_token, tmp_curio):
        _, token = user_and_token
        r = client.get("/api/packages/me.missing@1/archive", headers=_auth(token))
        assert r.status_code == 404
        assert "neither installed nor in the catalog" in r.get_json()["error"]

    def test_the_catalog_fallback_cannot_escape_the_catalog(self, client, user_and_token, tmp_curio):
        _, token = user_and_token
        # A dir name that fails the package grammar is refused before any path
        # is built, so the fallback never resolves a path for it. (A literal
        # ``../`` never reaches the route: the router rejects it first.)
        for bad in ("..@1", ".@1", "..%5C..%5Cetc@1"):
            r = client.get(f"/api/packages/{bad}/archive", headers=_auth(token))
            assert r.status_code == 404, (bad, r.status_code)
            assert "error" in (r.get_json() or {}), bad

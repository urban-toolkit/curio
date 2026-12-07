"""memo dev/91 commit 4 — the /api/packages/<dir>/backend/<handler> route's
status matrix (§6): auth, body shape, bounds, unknown targets, and the
handler-error passthrough (a well-formed ok:false reply is a 200 — the
envelope IS the diagnosis; only worker/contract failures are 5xx)."""

from __future__ import annotations

import io
import json

import pytest

from utk_curio.backend.app.packages.domain import backend_contract as bc

PKG = "ai.test.counter@1"


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _backend_manifest(manifest_dict) -> dict:
    m = manifest_dict(package_id="ai.test.counter")
    m["permissions"] = ["server-code"]
    m["backend"] = {
        "entry": "backend/handler.py",
        "handlers": [{"name": "word-count", "timeoutClass": "quick"},
                     {"name": "boom", "timeoutClass": "quick"}],
    }
    return m


_HANDLER = (
    "def _count(payload):\n"
    "    return {'words': len(str(payload.get('text', '')).split())}\n"
    "def _boom(payload):\n"
    "    raise RuntimeError('the handler exploded')\n"
    "HANDLERS = {'word-count': _count, 'boom': _boom}\n"
)


@pytest.fixture()
def installed_backend_pkg(client, user_and_token, tmp_curio, manifest_dict, make_archive):
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    with client.application.app_context():
        user_key = _user_dir_key(user)
    archive = make_archive(manifest=_backend_manifest(manifest_dict),
                           extra_files={"backend/handler.py": _HANDLER.encode()})
    install_package_from_archive(user_key, archive)
    backend_runtime.record_entry_pin(user_key, PKG)
    return user_key, token


class TestBackendRouteMatrix:
    def test_happy_path_computes(self, client, installed_backend_pkg):
        _, token = installed_backend_pkg
        r = client.post(f"/api/packages/{PKG}/backend/word-count",
                        json={"payload": {"text": "a b"}}, headers=_auth(token))
        assert r.status_code == 200, r.get_data(as_text=True)
        body = r.get_json()
        assert body["reply"]["ok"] is True and body["reply"]["result"] == {"words": 2}
        assert body["invocationId"] and body["entryDigest"]

    def test_handler_error_reply_is_a_200_with_the_envelope(self, client,
                                                            installed_backend_pkg):
        _, token = installed_backend_pkg
        r = client.post(f"/api/packages/{PKG}/backend/boom",
                        json={"payload": {}}, headers=_auth(token))
        assert r.status_code == 200
        reply = r.get_json()["reply"]
        assert reply["ok"] is False and reply["kind"] == "handler-error"
        assert "the handler exploded" in reply["error"]

    def test_auth_is_required(self, client, installed_backend_pkg):
        r = client.post(f"/api/packages/{PKG}/backend/word-count",
                        json={"payload": {}})
        assert r.status_code == 401

    def test_missing_payload_member_is_422(self, client, installed_backend_pkg):
        _, token = installed_backend_pkg
        for body in (None, [], {"text": "no payload key"}):
            r = client.post(f"/api/packages/{PKG}/backend/word-count",
                            data=json.dumps(body), headers=_auth(token))
            assert r.status_code == 422, body
            assert "payload" in r.get_json()["error"]

    def test_unknown_package_and_handler_404(self, client, installed_backend_pkg):
        _, token = installed_backend_pkg
        r = client.post("/api/packages/ai.test.ghost@1/backend/word-count",
                        json={"payload": {}}, headers=_auth(token))
        assert r.status_code == 404
        r2 = client.post(f"/api/packages/{PKG}/backend/ghost",
                         json={"payload": {}}, headers=_auth(token))
        assert r2.status_code == 404
        assert "word-count" in r2.get_json()["error"]  # names the declared set

    def test_oversized_payload_is_413_before_any_worker(self, client,
                                                        installed_backend_pkg):
        _, token = installed_backend_pkg
        blob = "x" * (bc.PAYLOAD_MAX_BYTES + 8192)
        r = client.post(f"/api/packages/{PKG}/backend/word-count",
                        data=json.dumps({"payload": blob}), headers=_auth(token))
        assert r.status_code == 413
        assert "request bound" in r.get_json()["error"]


class TestUninstallSweepsBackendResidue:
    """dev/97: DELETE /api/packages/<dir> sweeps overlay + data dir + pin;
    the invocation ledger survives (retention owns its expiry)."""

    def test_delete_route_sweeps(self, client, installed_backend_pkg, tmp_curio):
        from utk_curio.backend.app.packages.infrastructure import backend_runtime as rt

        user_key, token = installed_backend_pkg
        # Populate every backend home: an invocation (data via 'remember'
        # is not in this fixture's handlers — use the ledger via a run),
        # the pin (fixture), an overlay, and a data dir.
        r = client.post(f"/api/packages/{PKG}/backend/word-count",
                        json={"payload": {"text": "a"}}, headers=_auth(token))
        assert r.status_code == 200
        overlay = rt.overlay_dir_for(user_key, PKG)
        overlay.mkdir(parents=True, exist_ok=True)
        (overlay / "dep.py").write_text("X = 1\n", encoding="utf-8")
        data_dir = rt._data_dir(user_key, PKG)
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "note.txt").write_text("kept", encoding="utf-8")
        assert rt.pinned_entry_digest(user_key, PKG)

        resp = client.delete(f"/api/packages/{PKG}", headers=_auth(token))
        assert resp.status_code == 204

        assert not overlay.exists()
        assert not data_dir.exists()
        assert rt.pinned_entry_digest(user_key, PKG) is None
        ledger = rt._ledger_dir(user_key, PKG)
        assert ledger.is_dir() and list(ledger.glob("*.jsonl"))  # survives


#: What a hosted Curio answers for a package with a backend part.
_REFUSED = "does not run a package's server code"


def _account_key(client, user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    with client.application.app_context():
        return _user_dir_key(user)


def _counter_archive(manifest_dict, make_archive) -> bytes:
    return make_archive(manifest=_backend_manifest(manifest_dict),
                        extra_files={"backend/handler.py": _HANDLER.encode()})


def _upload(client, bearer, archive: bytes, *, replace: bool = False):
    return client.post(
        "/api/packages/upload" + ("?replace=true" if replace else ""),
        data={"file": (io.BytesIO(archive), "counter.curio.zip")},
        headers={"Authorization": f"Bearer {bearer}"},
        content_type="multipart/form-data",
    )


def _a_catalog_of_its_own(tmp_path, monkeypatch):
    """The shared catalog, empty, in the test's *tmp_path*."""
    from utk_curio.backend.app.packages.repositories import catalog_dir

    catalog = tmp_path / "catalog"
    catalog.mkdir()
    monkeypatch.setattr(catalog_dir, "catalog_root", lambda: catalog)
    return catalog


def _publish(client, bearer):
    """Publish the account's copy of the counter to the shared catalog."""
    return client.post("/api/packages/factory/publish-catalog",
                       json={"dirName": PKG}, headers=_auth(bearer))


class TestWhereNodeCodeRunsConfined:
    """Where node code runs confined as an execution account, Curio runs no
    package's server code: a package with a backend part is refused at its
    install, at a handler's call and at its publish, saying why, and no
    worker starts."""

    def test_a_zip_with_a_backend_part_is_refused_and_nothing_lands(
        self, client, user_and_token, tmp_curio, manifest_dict, make_archive, node_code_runs_as,
    ):
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user, bearer = user_and_token
        key = _account_key(client, user)
        archive = _counter_archive(manifest_dict, make_archive)
        node_code_runs_as(4242)

        r = _upload(client, bearer, archive)

        assert r.status_code == 400, r.get_data(as_text=True)
        assert _REFUSED in r.get_json()["error"]
        assert not package_dir(key, PKG).exists()

    def test_an_installed_packages_handler_is_refused_and_no_worker_starts(
        self, client, installed_backend_pkg, monkeypatch, node_code_runs_as,
    ):
        from utk_curio.backend.app.packages.infrastructure import backend_runtime

        bearer = installed_backend_pkg[1]
        workers = []
        real_run_worker = backend_runtime.run_worker

        def _recorded(*args, **kwargs):
            workers.append(args)
            return real_run_worker(*args, **kwargs)

        monkeypatch.setattr(backend_runtime, "run_worker", _recorded)
        node_code_runs_as(4242)

        r = client.post(f"/api/packages/{PKG}/backend/word-count",
                        json={"payload": {"text": "a b"}}, headers=_auth(bearer))

        assert r.status_code == 403, r.get_data(as_text=True)
        assert _REFUSED in r.get_json()["error"]
        assert workers == []

    def test_publishing_a_package_with_a_backend_part_is_refused_and_the_catalog_is_unchanged(
        self, client, installed_backend_pkg, tmp_path, monkeypatch, node_code_runs_as,
    ):
        from utk_curio.backend.app.packages.infrastructure import server_code

        bearer = installed_backend_pkg[1]
        catalog = _a_catalog_of_its_own(tmp_path, monkeypatch)
        node_code_runs_as(4242)

        r = _publish(client, bearer)

        assert r.status_code == 403, r.get_data(as_text=True)
        assert r.get_json()["error"] == server_code.REFUSAL
        assert list(catalog.iterdir()) == []


class TestALaunchWithNoExecutionAccount:
    """Fork isolation with no execution account, as on a person's own
    computer: a package with a backend part installs, its handlers run and
    it publishes."""

    def test_a_zip_with_a_backend_part_installs(
        self, client, user_and_token, tmp_curio, manifest_dict, make_archive, node_code_runs_as,
    ):
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user, bearer = user_and_token
        key = _account_key(client, user)
        archive = _counter_archive(manifest_dict, make_archive)
        node_code_runs_as(None)

        r = _upload(client, bearer, archive)

        assert r.status_code == 201, r.get_data(as_text=True)
        assert package_dir(key, PKG).is_dir()

    def test_an_installed_packages_handler_runs(self, client, installed_backend_pkg, node_code_runs_as):
        bearer = installed_backend_pkg[1]
        node_code_runs_as(None)

        r = client.post(f"/api/packages/{PKG}/backend/word-count",
                        json={"payload": {"text": "a b"}}, headers=_auth(bearer))

        assert r.status_code == 200, r.get_data(as_text=True)
        assert r.get_json()["reply"]["result"] == {"words": 2}

    def test_a_package_with_a_backend_part_publishes(
        self, client, installed_backend_pkg, tmp_path, monkeypatch, node_code_runs_as,
    ):
        bearer = installed_backend_pkg[1]
        catalog = _a_catalog_of_its_own(tmp_path, monkeypatch)
        node_code_runs_as(None)

        r = _publish(client, bearer)

        assert r.status_code == 201, r.get_data(as_text=True)
        assert (catalog / PKG / "backend" / "handler.py").is_file()


#: The counter's handler, changed: its count goes by another name.
_CHANGED_HANDLER = _HANDLER.replace("'words'", "'count'")


class TestTheEntryPinFollowsEachInstall:
    """Each install pins its backend entry as its files land: a handler's
    call checks its entry against that pin."""

    def test_after_an_upload_replaces_the_package_its_changed_handler_runs(
        self, client, installed_backend_pkg, manifest_dict, make_archive,
    ):
        from utk_curio.backend.app.packages.infrastructure import backend_runtime

        bearer = installed_backend_pkg[1]
        archive = make_archive(manifest=_backend_manifest(manifest_dict),
                               extra_files={"backend/handler.py": _CHANGED_HANDLER.encode()})
        uploaded = _upload(client, bearer, archive, replace=True)
        assert uploaded.status_code == 201, uploaded.get_data(as_text=True)

        r = client.post(f"/api/packages/{PKG}/backend/word-count",
                        json={"payload": {"text": "a b"}}, headers=_auth(bearer))

        assert r.status_code == 200, r.get_data(as_text=True)
        assert r.get_json()["reply"]["result"] == {"count": 2}
        assert r.get_json()["entryDigest"] == backend_runtime.entry_digest(_CHANGED_HANDLER.encode())

"""Tests for :mod:`utk_curio.backend.app.packages.builder.promotion` (dev/89 commit 7):
exact-digest promotion, stale protection, backup + rollback honesty, the
persisted journal (disconnect-safe idempotency), pip-at-Apply compensation,
project-lockfile update, and the activation confirmation order.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.packages.repositories import staging as build_staging
from utk_curio.backend.app.packages.builder.extension import installed_package_digest
from utk_curio.backend.app.packages.builder.models import parse_build_request
from utk_curio.backend.app.packages.builder.packager import assemble_archive
from utk_curio.backend.app.packages.builder.promotion import (
    PromotionError,
    confirm_nodes_created,
    confirm_registry_ready,
    load_journal,
    promote,
    rollback,
)
from utk_curio.backend.app.packages.repositories.store import package_dir


def _kind(template_id: str = "demo-kind") -> dict:
    return {
        "id": template_id, "label": "Demo", "category": "computation",
        "engine": "python", "editor": "code", "hasCode": True,
        "hasWidgets": False, "hasGrammar": False,
        "inputPorts": [], "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
        "templateDir": f"starters/{template_id}",
        "defaultTemplate": f"starters/{template_id}/Default.py",
    }


def _stage_build(manifest_dict, *, version="1.0.0", body="return input_0\n",
                 python_deps=None, user_key="guest") -> str:
    """Assemble + stage one valid built archive; returns its digest."""
    manifest = manifest_dict(kinds=[_kind()], version=version,
                             python_deps=python_deps)
    request = parse_build_request({
        "mode": "create", "target": "ai.test.demo@1", "manifest": manifest,
        "files": {"starters/demo-kind/Default.py": {"text": body}},
    })
    archive, _ = assemble_archive(request, request.files, None, {
        "python": python_deps or {}, "js": {}, "packages": {},
    })
    return build_staging.stage_artifact(user_key, archive)


class TestPromotedLibrariesActuallyImport:
    """The applied turn says "built and installed". pip is satisfied by
    metadata alone, so a wheel whose native extension cannot load makes that
    sentence true and useless - and this journal entry, which nothing asserted
    on until now, is the last place the failure is attached to the package that
    brought it in."""

    def test_a_library_that_installed_and_will_not_import_is_recorded(
        self, tmp_curio, manifest_dict, monkeypatch,
    ):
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
        digest = _stage_build(manifest_dict, python_deps={"rasterio": "*"})

        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert journal["importErrors"] == {"rasterio": "ImportError: DLL load failed"}
        # Reported, NOT rolled back: the package is sound and the repair is the
        # user's. The install has to stand or the report has nothing to be about.
        assert journal["status"] == "awaiting-activation"
        assert (package_dir("guest", "ai.test.demo@1") / "manifest.json").is_file()

    def test_a_working_library_leaves_the_journal_quiet(
        self, tmp_curio, manifest_dict, monkeypatch,
    ):
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "install_python_deps",
            lambda deps, on_line=None: pip_runner.InstallReport(
                installed=[], skipped=sorted(deps)),
        )
        monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {})
        digest = _stage_build(manifest_dict, python_deps={"rasterio": "*"})

        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert "importErrors" not in journal

    def test_a_backend_packages_deps_are_probed_where_they_were_installed(
        self, tmp_curio, manifest_dict, monkeypatch,
    ):
        """The probe used to sit inside the HOST branch.

        A backend-bearing package's deps go to the overlay, so that package was
        never probed at all - the one shape where the libraries are hardest to
        reach and the promotion said nothing about them.
        """
        from utk_curio.backend.app.packages.infrastructure import backend_runtime
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.app.packages.application import provisioning

        asked: list = []
        monkeypatch.setattr(
            provisioning, "_declared_import_failures",
            lambda uk, dn, m=None: asked.append(dn) or {"tinylib": "ImportError: boom"},
        )
        monkeypatch.setattr(
            backend_runtime, "dep_destinations", lambda m: ("overlay", "backend only"))
        monkeypatch.setattr(
            backend_runtime, "build_overlay",
            lambda uk, dn, deps, on_line=None: {"libs": [], "bytes": 1})

        def _never_host(deps, on_line=None):  # pragma: no cover
            raise AssertionError("host pip must not run for overlay-only routing")

        monkeypatch.setattr(pip_runner, "install_python_deps", _never_host)
        digest = _stage_build(manifest_dict, python_deps={"tinylib": "1.0"})

        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert asked == ["ai.test.demo@1"]
        assert journal["importErrors"] == {"tinylib": "ImportError: boom"}

    def test_a_probe_that_raises_does_not_fail_the_promotion(
        self, tmp_curio, manifest_dict, monkeypatch,
    ):
        """The package is installed by this point; a diagnostic's own crash must
        not undo it."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "install_python_deps",
            lambda deps, on_line=None: pip_runner.InstallReport(
                installed=[], skipped=sorted(deps)),
        )

        def _boom(deps):
            raise OSError("no interpreter")

        monkeypatch.setattr(pip_runner, "import_failures", _boom)
        digest = _stage_build(manifest_dict, python_deps={"rasterio": "*"})

        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert journal["status"] == "awaiting-activation"
        assert "importErrors" not in journal


class TestPromoteCreate:
    def test_happy_path_journal(self, tmp_curio, manifest_dict):
        digest = _stage_build(manifest_dict)
        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert journal["status"] == "awaiting-activation"
        steps = [s["step"] for s in journal["steps"]]
        assert steps == ["verified", "installed"]  # no backup for a fresh create
        assert journal["backupHeld"] is False
        target = package_dir("guest", "ai.test.demo@1")
        assert (target / "manifest.json").is_file()
        assert (target / "integrity.json").is_file()  # installer-generated

    def test_repeated_apply_returns_journal_not_reinstall(self, tmp_curio, manifest_dict):
        digest = _stage_build(manifest_dict)
        first = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        again = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert again == first
        assert [s["step"] for s in again["steps"]] == ["verified", "installed"]

    def test_create_collision_refused(self, tmp_curio, manifest_dict, install_package):
        install_package("guest")  # ai.test.demo@1 already installed
        digest = _stage_build(manifest_dict)
        with pytest.raises(PromotionError, match="already installed") as exc:
            promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert exc.value.status == 409

    def test_unstaged_artifact_refused(self, tmp_curio):
        with pytest.raises(PromotionError, match="staged artifact unavailable") as exc:
            promote("guest", target="ai.test.demo@1", artifact_digest="0" * 64)
        assert exc.value.status == 410

    def test_target_mismatch_refused(self, tmp_curio, manifest_dict):
        digest = _stage_build(manifest_dict)
        with pytest.raises(PromotionError, match="targets") as exc:
            promote("guest", target="ai.test.other@1", artifact_digest=digest)
        assert exc.value.status == 409
        assert not package_dir("guest", "ai.test.other@1").exists()


class TestPromoteExtend:
    def _install_base(self, install_package, manifest_dict) -> str:
        install_package(
            "guest", manifest=manifest_dict(kinds=[_kind()]),
            sources={"demo-kind": {"Default.py": "def run():\n    return 1\n"}})
        return installed_package_digest("guest", "ai.test.demo@1")

    def test_extend_replaces_with_backup(self, tmp_curio, manifest_dict,
                                         install_package):
        base_digest = self._install_base(install_package, manifest_dict)
        digest = _stage_build(manifest_dict, version="1.1.0", body="return 2\n")
        journal = promote("guest", target="ai.test.demo@1",
                          artifact_digest=digest, base_digest=base_digest)
        steps = [s["step"] for s in journal["steps"]]
        assert steps == ["verified", "backed-up", "installed"]
        assert journal["backupHeld"] is True and journal["priorDigest"] == base_digest
        body = (package_dir("guest", "ai.test.demo@1")
                / "starters" / "demo-kind" / "Default.py").read_text()
        assert body == "return 2\n"

    def test_stale_base_refused_untouched(self, tmp_curio, manifest_dict,
                                          install_package):
        self._install_base(install_package, manifest_dict)
        digest = _stage_build(manifest_dict, version="1.1.0", body="return 2\n")
        with pytest.raises(PromotionError, match="stale base") as exc:
            promote("guest", target="ai.test.demo@1",
                    artifact_digest=digest, base_digest="e" * 64)
        assert exc.value.status == 409
        body = (package_dir("guest", "ai.test.demo@1")
                / "starters" / "demo-kind" / "Default.py").read_text()
        assert "return 1" in body  # nothing was overwritten

    def test_rollback_restores_prior_package(self, tmp_curio, manifest_dict,
                                             install_package):
        base_digest = self._install_base(install_package, manifest_dict)
        digest = _stage_build(manifest_dict, version="1.1.0", body="return 2\n")
        promote("guest", target="ai.test.demo@1",
                artifact_digest=digest, base_digest=base_digest)
        journal = rollback("guest", digest, "registry activation failed")
        assert journal["status"] == "rolled-back"
        assert journal["rollback"]["reason"] == "registry activation failed"
        assert installed_package_digest("guest", "ai.test.demo@1") == base_digest

    def test_rollback_puts_back_where_the_prior_copy_came_from(
        self, tmp_curio, manifest_dict, install_package,
    ):
        """A restored catalog copy is still the catalog's copy (#564): the
        rollback reinstalls it from the backup, and an install from a backup
        would otherwise record it as the user's own and stop its refreshes."""
        import json

        from utk_curio.backend.app.packages.repositories import seed_state

        base_digest = self._install_base(install_package, manifest_dict)
        store = package_dir("guest", "ai.test.demo@1")
        recorded = seed_state.copy_digest(
            json.loads((store / "integrity.json").read_text(encoding="utf-8"))["sha256"])
        seed_state.mark_installed("guest", "ai.test.demo@1", catalog_copy=recorded)

        digest = _stage_build(manifest_dict, version="1.1.0", body="return 2\n")
        promote("guest", target="ai.test.demo@1",
                artifact_digest=digest, base_digest=base_digest)
        assert seed_state.load("guest")["ai.test.demo@1"].catalog_copy is None
        rollback("guest", digest, "registry activation failed")

        assert seed_state.load("guest")["ai.test.demo@1"].catalog_copy == recorded
        restored = json.loads((store / "integrity.json").read_text(encoding="utf-8"))["sha256"]
        assert seed_state.copy_digest(restored) == recorded, (
            "the restored copy does not match the digest put back with it"
        )

    def test_rollback_of_create_uninstalls(self, tmp_curio, manifest_dict):
        digest = _stage_build(manifest_dict)
        promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        journal = rollback("guest", digest, "activation failed")
        assert journal["status"] == "rolled-back"
        assert not package_dir("guest", "ai.test.demo@1").exists()


class TestPipAtApply:
    def test_pip_failure_compensates(self, tmp_curio, manifest_dict, monkeypatch,
                                     install_package):
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        base_digest = TestPromoteExtend()._install_base(install_package, manifest_dict)

        def _boom(deps):
            raise pip_runner.PipInstallError("no wheel for left-pad-py")

        monkeypatch.setattr(pip_runner, "install_python_deps", _boom)
        digest = _stage_build(manifest_dict, version="1.1.0", body="return 2\n",
                              python_deps={"left-pad-py": "^1.0.0"})
        with pytest.raises(PromotionError, match="restored") as exc:
            promote("guest", target="ai.test.demo@1",
                    artifact_digest=digest, base_digest=base_digest)
        assert exc.value.status == 502
        journal = load_journal("guest", digest)
        assert journal["status"] == "rolled-back"
        # The prior package is back, byte-identical.
        assert installed_package_digest("guest", "ai.test.demo@1") == base_digest

    def test_an_interpreter_whose_lock_cannot_be_taken_restores_the_prior_version(
        self, tmp_curio, manifest_dict, monkeypatch, install_package, pip_that_installs,
    ):
        """Without isolation, an Apply of a build over a prior version whose
        libraries go to this interpreter, with a folder where the lock's file
        of this interpreter belongs, in pip's own folder
        (``pip_runner._pip_state``): the lock pip's runs into it take cannot
        be taken (``pip_runner.install_python_deps``). 502, the prior version
        restored and the journal rolled back (``promotion._compensate``), and
        pip installs nothing. The installer is the real one
        (``pip_that_installs``), which takes the lock."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setenv("CURIO_ISOLATION", "off")
        base_digest = TestPromoteExtend()._install_base(install_package, manifest_dict)
        digest = _stage_build(manifest_dict, version="1.1.0", body="return 2\n",
                              python_deps={"left-pad-py": "^1.0.0"})
        (pip_runner._pip_state() / "interpreter.lock").mkdir()

        with pytest.raises(PromotionError) as exc:
            promote("guest", target="ai.test.demo@1",
                    artifact_digest=digest, base_digest=base_digest)

        assert exc.value.status == 502
        assert "restored: this interpreter's libraries could not be locked: " in str(exc.value), exc.value
        assert load_journal("guest", digest)["status"] == "rolled-back"
        assert installed_package_digest("guest", "ai.test.demo@1") == base_digest
        assert pip_that_installs == {}

    @pytest.mark.parametrize("in_its_place, could_not_be", [
        pytest.param("a file", "made", id="a-file"),
        pytest.param("a link to a folder", "emptied", id="a-link-to-a-folder"),
    ])
    def test_an_overlay_whose_folder_cannot_be_emptied_or_made_restores_the_prior_version(
        self, tmp_curio, manifest_dict, monkeypatch, install_package, in_its_place, could_not_be,
    ):
        """An Apply of a build with a backend part over a prior version, whose
        handlers' libraries go to the package's dependency overlay
        (``backend_runtime.build_overlay``), with a file, or a link to a folder
        elsewhere, where the overlay's folder belongs: the build can neither
        empty that folder nor make it. 502, the prior version restored and the
        journal rolled back (``promotion._compensate``), pip not run, and the
        folder the link names keeps its file."""
        from utk_curio.backend.app.packages.infrastructure import backend_runtime
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        ran = []
        monkeypatch.setattr(pip_runner, "install_python_deps_to_target",
                            lambda deps, target_dir, **kw: ran.append((dict(deps), target_dir)))
        install_package(
            "guest", manifest=manifest_dict(kinds=[_kind()], version="0.9.0"),
            sources={"demo-kind": {"Default.py": "def run():\n    return 1\n"}})
        base_digest = installed_package_digest("guest", "ai.test.demo@1")
        digest = _stage_backend_build(manifest_dict, entry_src="def handle(payload):\n    return {'ok': True}\n",
                                      python_deps={"tinylib": "1.0.0"})
        elsewhere = tmp_curio / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "kept.txt").write_text("kept\n", encoding="utf-8")
        overlay = backend_runtime.overlay_dir_for("guest", "ai.test.demo@1")
        overlay.parent.mkdir(parents=True, exist_ok=True)
        if in_its_place == "a file":
            overlay.write_text("not a folder\n", encoding="utf-8")
        else:
            overlay.symlink_to(elsewhere, target_is_directory=True)

        with pytest.raises(PromotionError) as exc:
            promote("guest", target="ai.test.demo@1",
                    artifact_digest=digest, base_digest=base_digest)

        assert exc.value.status == 502
        assert (f"restored: the folder of this package's dependency overlay could not be {could_not_be}: "
                in str(exc.value)), exc.value
        assert load_journal("guest", digest)["status"] == "rolled-back"
        assert installed_package_digest("guest", "ai.test.demo@1") == base_digest
        assert ran == []
        assert (elsewhere / "kept.txt").read_text(encoding="utf-8") == "kept\n"

    def test_after_a_failed_rebuild_the_next_provision_builds_the_prior_versions_overlay_again(
        self, tmp_curio, manifest_dict, monkeypatch,
    ):
        """A prior version with a backend part, whose Apply built its
        handlers' library ``tinylib`` into its dependency overlay, then an
        Apply of a build over it whose rebuild of that overlay fails in pip
        (``backend_runtime.build_overlay``, which empties it first): 502, and
        the prior version is put back without an overlay. The next provision
        of the prior version, as ``/workflow-deps/install`` runs it
        (``workflow_deps.install_workflow_deps``), builds it again."""
        from pathlib import Path

        from utk_curio.backend.app.packages.application import workflow_deps
        from utk_curio.backend.app.packages.infrastructure import backend_runtime
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        fails = [False]

        def _install(deps, target_dir, **kw):
            if fails[0]:
                raise pip_runner.PipInstallError("no wheel for tinylib")
            for name in deps:
                Path(target_dir, f"{name}.py").write_text("X = 1\n", encoding="utf-8")
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _install)
        monkeypatch.setattr(pip_runner, "import_failures_in", lambda deps, path, interpreter=None: {})
        entry = "def handle(payload):\n    return {'ok': True}\n"
        prior = _stage_backend_build(manifest_dict, entry_src=entry, python_deps={"tinylib": "1.0.0"})
        promote("guest", target="ai.test.demo@1", artifact_digest=prior)
        confirm_registry_ready("guest", prior)
        confirm_nodes_created("guest", prior)
        base_digest = installed_package_digest("guest", "ai.test.demo@1")
        overlay = backend_runtime.overlay_dir_for("guest", "ai.test.demo@1")
        assert (overlay / "tinylib.py").is_file(), "the prior version's Apply built no overlay"
        digest = _stage_backend_build(manifest_dict, entry_src=entry, python_deps={"tinylib": "1.0.0"},
                                      version="1.1.0")
        fails[0] = True

        with pytest.raises(PromotionError) as exc:
            promote("guest", target="ai.test.demo@1",
                    artifact_digest=digest, base_digest=base_digest)

        assert exc.value.status == 502
        assert "restored: no wheel for tinylib" in str(exc.value), exc.value
        assert load_journal("guest", digest)["status"] == "rolled-back"
        assert installed_package_digest("guest", "ai.test.demo@1") == base_digest
        assert not overlay.exists(), "the failed rebuild left an overlay"

        fails[0] = False
        provisioned = workflow_deps.install_workflow_deps("guest", ["ai.test.demo@1"])

        assert provisioned["installedPackages"] == ["ai.test.demo@1"]
        assert (overlay / "tinylib.py").is_file(), "the next provision of the prior version built no overlay"

    def test_an_apply_over_a_copy_takes_back_its_overlay_and_after_a_rollback_the_next_provision_builds_it(
        self, tmp_curio, manifest_dict, monkeypatch,
    ):
        """A prior version with a backend part, whose Apply built its
        handler's library ``ovl_dep`` into its dependency overlay, then an
        Apply of a build over it whose handler declares no library: that
        Apply's install takes back the prior version's overlay
        (``store_install.take_back_the_overlay_it_replaced``), so its handler
        imports nothing from it. Rolled back, the prior version has no
        overlay until its next provision, as ``/workflow-deps/install`` runs
        it, builds it again."""
        from pathlib import Path

        from utk_curio.backend.app.packages.application import workflow_deps
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler
        from utk_curio.backend.app.packages.infrastructure import backend_runtime
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        def _install(deps, target_dir, **kw):
            for name in deps:
                Path(target_dir, f"{name}.py").write_text("X = 1\n", encoding="utf-8")
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _install)
        monkeypatch.setattr(pip_runner, "import_failures_in", lambda deps, path, interpreter=None: {})
        prior = _stage_backend_build(
            manifest_dict, entry_src="def handle(payload):\n    import ovl_dep\n    return {'x': ovl_dep.X}\n",
            python_deps={"ovl_dep": "1.0"})
        promote("guest", target="ai.test.demo@1", artifact_digest=prior)
        confirm_registry_ready("guest", prior)
        confirm_nodes_created("guest", prior)
        base_digest = installed_package_digest("guest", "ai.test.demo@1")
        overlay = backend_runtime.overlay_dir_for("guest", "ai.test.demo@1")
        assert (overlay / "ovl_dep.py").is_file(), "the prior version's Apply built no overlay"
        digest = _stage_backend_build(
            manifest_dict, version="1.1.0",
            entry_src="def handle(payload):\n"
                      "    try:\n"
                      "        import ovl_dep\n"
                      "    except ImportError:\n"
                      "        return {'finds_ovl_dep': False}\n"
                      "    return {'finds_ovl_dep': True}\n")

        promote("guest", target="ai.test.demo@1", artifact_digest=digest, base_digest=base_digest)
        called = invoke_backend_handler("guest", "ai.test.demo@1", "word-count", {})

        assert called["reply"]["result"] == {"finds_ovl_dep": False}, (
            f"the Apply's handler, which declares no library, imported from the prior version's overlay: {called}")
        assert not overlay.exists(), "the Apply left the overlay of the version it replaced"

        journal = rollback("guest", digest, "registry activation failed")
        provisioned = workflow_deps.install_workflow_deps("guest", ["ai.test.demo@1"])
        called = invoke_backend_handler("guest", "ai.test.demo@1", "word-count", {})

        assert journal["status"] == "rolled-back", journal["rollback"]
        assert provisioned["installedPackages"] == ["ai.test.demo@1"]
        assert called["reply"]["result"] == {"x": 1}, called


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def project(client, user_and_token):
    _, token = user_and_token
    resp = client.post("/api/projects", json={
        "name": "promo-proj",
        "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}},
        "outputs": [],
    }, headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


class TestLockfileAndActivation:
    def test_lockfile_updated_after_install(self, tmp_curio, manifest_dict,
                                            user_and_token, project):
        from utk_curio.backend.app.projects import services as projects_services

        user, _ = user_and_token
        user_key = projects_services._user_dir_key(user)
        digest = _stage_build(manifest_dict, user_key=user_key)
        journal = promote(user_key, target="ai.test.demo@1",
                          artifact_digest=digest, project_id=project)
        assert "lockfile-updated" in [s["step"] for s in journal["steps"]]
        assert journal["lockfileAdded"] is True
        from utk_curio.backend.app.packages.application.project_packages import get_project_lockfile

        assert "ai.test.demo@1" in get_project_lockfile(user_key, project)

        # Rollback removes the entry this promotion added.
        rolled = rollback(user_key, digest, "activation failed")
        assert rolled["status"] == "rolled-back"
        assert "ai.test.demo@1" not in get_project_lockfile(user_key, project)

    def test_activation_confirmation_order(self, tmp_curio, manifest_dict):
        digest = _stage_build(manifest_dict)
        promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        with pytest.raises(PromotionError, match="registry refresh has not been confirmed"):
            confirm_nodes_created("guest", digest)
        confirm_registry_ready("guest", digest)
        journal = confirm_nodes_created("guest", digest)
        assert journal["status"] == "completed"
        assert [s["step"] for s in journal["steps"]] == [
            "verified", "installed", "registry-ready", "nodes-created"]
        # Completion drops the compensation surface: staged artifact discarded.
        assert not build_staging.has_artifact("guest", digest)

    def test_completed_promotion_cannot_roll_back(self, tmp_curio, manifest_dict):
        digest = _stage_build(manifest_dict)
        promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        confirm_registry_ready("guest", digest)
        confirm_nodes_created("guest", digest)
        with pytest.raises(PromotionError, match="already completed"):
            rollback("guest", digest, "too late")

    def test_confirm_without_journal_refused(self, tmp_curio):
        with pytest.raises(PromotionError, match="no promotion journal"):
            confirm_registry_ready("guest", "0" * 64)


class TestRestartHonesty:
    """dev/92 B-2: pip's InstallReport is KEPT at Apply — a lib that actually
    landed/changed in the shared interpreter becomes restartRecommended on
    the journal; skipped-only (idempotent) installs recommend nothing."""

    def _promote_with_pip(self, tmp_curio, manifest_dict, monkeypatch, *,
                          installed, skipped):
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "install_python_deps",
            lambda deps, on_line=None: pip_runner.InstallReport(
                installed=list(installed), skipped=list(skipped)),
        )
        digest = _stage_build(manifest_dict, python_deps={"torch": "2.4.0",
                                                          "shapely": "2.0.0"})
        return promote("guest", target="ai.test.demo@1", artifact_digest=digest)

    def test_actually_installed_libs_recommend_a_restart(
            self, tmp_curio, manifest_dict, monkeypatch):
        journal = self._promote_with_pip(
            tmp_curio, manifest_dict, monkeypatch,
            installed=["torch"], skipped=["shapely"])
        assert journal["restartRecommended"] == {"libs": ["torch"]}
        # The persisted journal carries it too (disconnect-safe).
        from utk_curio.backend.app.packages.builder.promotion import load_journal

        stored = load_journal("guest", journal["artifactDigest"])
        assert stored["restartRecommended"] == {"libs": ["torch"]}

    def test_skipped_only_install_stays_silent(
            self, tmp_curio, manifest_dict, monkeypatch):
        journal = self._promote_with_pip(
            tmp_curio, manifest_dict, monkeypatch,
            installed=[], skipped=["torch", "shapely"])
        assert "restartRecommended" not in journal

    def test_no_python_deps_stays_silent(self, tmp_curio, manifest_dict, monkeypatch):
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        def _never(deps, on_line=None):  # pragma: no cover — must not run
            raise AssertionError("pip must not be invoked without declared deps")

        monkeypatch.setattr(pip_runner, "install_python_deps", _never)
        digest = _stage_build(manifest_dict)
        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert "restartRecommended" not in journal


class TestApplyUnderIsolation:
    """Apply installs a built package's libraries where node code imports
    them. Under fork isolation that is the account's own tree, where every
    other install puts them (``provisioning.provision_python_deps``). The one
    interpreter is the image's and every account's: a pin installed there,
    as this build's ``torch==2.4.0``, moves torch under every account's nodes."""

    @pytest.fixture
    def installs(self, tmp_curio, monkeypatch):
        """Isolation on, and each pip install recorded with where it was asked
        to land. A library imports from the account's tree once it went
        there; the shared interpreter has none of them."""
        from pathlib import Path

        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        monkeypatch.setenv("CURIO_SHARED_DATA", "./.curio/data/")
        calls: list = []
        in_tree: set[str] = set()

        def _to_host(deps, on_line=None):
            calls.append(("host", dict(deps)))
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        def _to_target(deps, target_dir, on_line=None, in_front=False):
            calls.append(("target", dict(deps), str(target_dir)))
            in_tree.update(deps)
            for name in deps:
                Path(target_dir, f"{name}.py").write_text("", encoding="utf-8")
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        def _probe_tree(deps, path, interpreter=None):
            return {d: "not installed" for d in deps if d not in in_tree}

        def _probe_host(deps):
            return {d: f"No module named {d!r}" for d in deps}

        monkeypatch.setattr(pip_runner, "install_python_deps", _to_host)
        monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _to_target)
        monkeypatch.setattr(pip_runner, "import_failures_in", _probe_tree)
        monkeypatch.setattr(pip_runner, "import_failures", _probe_host)
        return calls

    def test_a_pinned_library_goes_into_the_accounts_own_tree(self, manifest_dict, installs):
        from utk_curio.backend.app.packages.infrastructure.backend_runtime import (
            user_node_overlay_dir,
        )

        digest = _stage_build(manifest_dict, python_deps={"torch": "2.4.0"})

        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert installs == [
            ("target", {"torch": "2.4.0"}, str(user_node_overlay_dir("guest"))),
        ], f"Apply installed outside the account's own tree: {installs}"
        # Nothing shared changed, so nothing asks for a restart.
        assert "restartRecommended" not in journal

    def test_the_probe_after_it_asks_the_accounts_own_tree(self, manifest_dict, installs):
        """Asking the shared interpreter about a library pip put in the
        account's tree reports a working install as one that will not import."""
        digest = _stage_build(manifest_dict, python_deps={"curio-apply-probe": "1.0"})

        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert "importErrors" not in journal, journal.get("importErrors")


def _stage_backend_build(manifest_dict, *, entry_src, python_deps=None,
                         warm_python_kind=False, user_key="guest", version="1.0.0") -> str:
    """A staged backend-bearing archive (dev/97 routing/probe tests)."""
    kinds = [{
        "id": "counter-kind", "label": "Counter", "category": "computation",
        "engine": "python", "editor": "none", "hasCode": False,
        "hasWidgets": False, "hasGrammar": False,
        "inputPorts": [], "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
        "backendHandler": "word-count",
    }]
    if warm_python_kind:
        kinds.append({
            "id": "warm-kind", "label": "Warm", "category": "computation",
            "engine": "python", "editor": "code", "hasCode": True,
            "hasWidgets": False, "hasGrammar": False,
            "inputPorts": [], "outputPorts": [],
        })
    manifest = manifest_dict(kinds=kinds, python_deps=python_deps, version=version)
    manifest["permissions"] = ["server-code"]
    manifest["backend"] = {"entry": "backend/handler.py",
                           "handlers": [{"name": "word-count",
                                         "timeoutClass": "quick"}]}
    request = parse_build_request({
        "mode": "create", "target": "ai.test.demo@1", "manifest": manifest,
        "files": {"backend/handler.py": {"text": entry_src}},
    })
    archive, _ = assemble_archive(request, request.files, None, {
        "python": python_deps or {}, "js": {}, "packages": {},
    })
    return build_staging.stage_artifact(user_key, archive)


class TestOverlayRoutingAndPostApplyProbe:
    """dev/97: ONE routing rule at Apply (overlay / host / both), the
    journal's overlay provenance, dev/92's restart signal narrowed to the
    HOST portion, and the post-Apply probe (REAL worker) gating activation
    with rollback compensation."""

    _OK_ENTRY = "def handle(payload):\n    return {'ok': True}\n"

    def test_backend_only_deps_go_overlay_only_no_restart(
            self, tmp_curio, manifest_dict, monkeypatch):
        from utk_curio.backend.app.packages.infrastructure import backend_runtime
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        calls = {}

        def _fake_overlay(user_key, dir_name, deps, on_line=None):
            calls["overlay"] = (dir_name, dict(deps))
            return {"libs": [f"{n}=={v}" for n, v in sorted(deps.items())],
                    "bytes": 1234}

        def _never_host(deps, on_line=None):  # pragma: no cover
            raise AssertionError("host pip must not run for overlay-only routing")

        monkeypatch.setattr(backend_runtime, "build_overlay", _fake_overlay)
        monkeypatch.setattr(pip_runner, "install_python_deps", _never_host)
        digest = _stage_backend_build(manifest_dict, entry_src=self._OK_ENTRY,
                                      python_deps={"tinylib": "1.0.0"})
        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert journal["status"] == "awaiting-activation"
        assert calls["overlay"] == ("ai.test.demo@1", {"tinylib": "1.0.0"})
        assert journal["overlay"]["libs"] == ["tinylib==1.0.0"]
        assert journal["overlay"]["bytes"] == 1234
        assert "shared interpreter is not touched" in journal["overlay"]["reason"]
        # dev/92 narrowed: overlay changes never split-brain fresh workers.
        assert "restartRecommended" not in journal

    def test_mixed_manifest_routes_both_restart_from_host_half(
            self, tmp_curio, manifest_dict, monkeypatch):
        from utk_curio.backend.app.packages.infrastructure import backend_runtime
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        calls = {"overlay": False, "host": False}
        monkeypatch.setattr(
            backend_runtime, "build_overlay",
            lambda uk, dn, deps, on_line=None: calls.__setitem__("overlay", True)
            or {"libs": ["tinylib==1.0.0"], "bytes": 10})
        monkeypatch.setattr(
            pip_runner, "install_python_deps",
            lambda deps, on_line=None: calls.__setitem__("host", True)
            or pip_runner.InstallReport(installed=["tinylib"], skipped=[]))
        digest = _stage_backend_build(manifest_dict, entry_src=self._OK_ENTRY,
                                      python_deps={"tinylib": "1.0.0"},
                                      warm_python_kind=True)
        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert calls == {"overlay": True, "host": True}
        assert journal["restartRecommended"] == {"libs": ["tinylib"]}
        assert "python node templates" in journal["overlay"]["reason"]

    def test_post_apply_probe_passes_a_healthy_backend(
            self, tmp_curio, manifest_dict):
        digest = _stage_backend_build(manifest_dict, entry_src=self._OK_ENTRY)
        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert journal["status"] == "awaiting-activation"

    def test_post_apply_probe_failure_rolls_back(self, tmp_curio, manifest_dict):
        digest = _stage_backend_build(
            manifest_dict, entry_src="import not_a_real_module\n" + self._OK_ENTRY)
        with pytest.raises(PromotionError) as exc:
            promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert exc.value.status == 422
        assert "failed its post-apply probe" in str(exc.value)
        assert "not_a_real_module" in str(exc.value)
        assert "restored" in str(exc.value)
        # The fresh create rolled back — nothing remains installed.
        assert not (package_dir("guest", "ai.test.demo@1")).exists()

    def test_overlay_reaches_the_post_apply_probe(self, tmp_curio, manifest_dict,
                                                  monkeypatch):
        # Module-level import of a dep that exists ONLY in the overlay: the
        # probe passes exactly because the overlay rides PYTHONPATH — the
        # shadowing edge exercised end to end with a real worker.
        from utk_curio.backend.app.packages.infrastructure import backend_runtime

        def _fake_overlay(user_key, dir_name, deps, on_line=None):
            overlay = backend_runtime.overlay_dir_for(user_key, dir_name)
            overlay.mkdir(parents=True, exist_ok=True)
            (overlay / "ovl_dep.py").write_text("X = 1\n", encoding="utf-8")
            return {"libs": ["ovl-dep==1.0"], "bytes": 8}

        monkeypatch.setattr(backend_runtime, "build_overlay", _fake_overlay)
        digest = _stage_backend_build(
            manifest_dict,
            entry_src="import ovl_dep\ndef handle(payload):\n"
                      "    return {'x': ovl_dep.X}\n",
            python_deps={"ovl-dep": "1.0"})
        journal = promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        assert journal["status"] == "awaiting-activation"
        assert journal["overlay"]["libs"] == ["ovl-dep==1.0"]


class TestARolledBackCreateLeavesNoBackendResidue:
    """A create rolled back takes with its package what its Apply and its
    handlers made: the dependency overlay the Apply built, the data folder
    its handler's call wrote and the pin of its entry
    (``promotion._rollback_locked``, ``backend_runtime.remove_backend_residue``),
    whether the Apply rolls it back itself, as when its post-apply probe
    fails, or a rollback comes after it."""

    _ENTRY = "import ovl_dep\ndef handle(payload):\n    return {'x': ovl_dep.X}\n"

    @pytest.fixture
    def overlay_build(self, monkeypatch):
        """The overlay's build, in place of pip's: a module ``ovl_dep`` in
        the package's dependency overlay."""
        from utk_curio.backend.app.packages.infrastructure import backend_runtime

        def _build(user_key, dir_name, deps, on_line=None):
            overlay = backend_runtime.overlay_dir_for(user_key, dir_name)
            overlay.mkdir(parents=True, exist_ok=True)
            (overlay / "ovl_dep.py").write_text("X = 1\n", encoding="utf-8")
            return {"libs": ["ovl-dep==1.0"], "bytes": 8}

        monkeypatch.setattr(backend_runtime, "build_overlay", _build)

    def test_a_create_whose_post_apply_probe_fails_leaves_no_overlay_or_pin(
            self, tmp_curio, manifest_dict, overlay_build):
        from utk_curio.backend.app.packages.infrastructure import backend_runtime

        digest = _stage_backend_build(manifest_dict, entry_src="import not_a_real_module\n" + self._ENTRY,
                                      python_deps={"ovl-dep": "1.0"})

        with pytest.raises(PromotionError) as exc:
            promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert exc.value.status == 422
        assert "restored" in str(exc.value), exc.value
        assert load_journal("guest", digest)["status"] == "rolled-back"
        assert not package_dir("guest", "ai.test.demo@1").exists()
        assert not backend_runtime.overlay_dir_for("guest", "ai.test.demo@1").exists(), (
            "the rolled-back create left the dependency overlay its Apply built")
        assert backend_runtime.pinned_entry_digest("guest", "ai.test.demo@1") is None, (
            "the rolled-back create left the pin of its entry")

    def test_a_create_rolled_back_after_its_handler_ran_leaves_no_overlay_data_folder_or_pin(
            self, tmp_curio, manifest_dict, overlay_build):
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler
        from utk_curio.backend.app.packages.infrastructure import backend_runtime

        digest = _stage_backend_build(manifest_dict, entry_src=self._ENTRY, python_deps={"ovl-dep": "1.0"})
        promote("guest", target="ai.test.demo@1", artifact_digest=digest)
        called = invoke_backend_handler("guest", "ai.test.demo@1", "word-count", {})
        assert called["reply"]["result"] == {"x": 1}, called
        data = backend_runtime._data_dir("guest", "ai.test.demo@1")
        assert data.is_dir(), "the handler's call made no data folder"

        journal = rollback("guest", digest, "registry activation failed")

        assert journal["status"] == "rolled-back", journal["rollback"]
        assert not package_dir("guest", "ai.test.demo@1").exists()
        assert not backend_runtime.overlay_dir_for("guest", "ai.test.demo@1").exists(), (
            "the rolled-back create left the dependency overlay its Apply built")
        assert not data.exists(), "the rolled-back create left the data folder its handler's call wrote"
        assert backend_runtime.pinned_entry_digest("guest", "ai.test.demo@1") is None, (
            "the rolled-back create left the pin of its entry")


class TestWhereNodeCodeRunsConfined:
    """Where node code runs confined as an execution account, Apply refuses a
    reviewed build with a backend part; a rollback still puts back the copy
    the store held."""

    _OK_ENTRY = "def handle(payload):\n    return {'ok': True}\n"

    def test_applying_a_backend_part_is_refused_and_nothing_lands(
            self, tmp_curio, manifest_dict, node_code_runs_as):
        digest = _stage_backend_build(manifest_dict, entry_src=self._OK_ENTRY)
        node_code_runs_as(4242)

        with pytest.raises(PromotionError) as exc:
            promote("guest", target="ai.test.demo@1", artifact_digest=digest)

        assert exc.value.status == 403
        assert "does not run a package's server code" in str(exc.value)
        assert not package_dir("guest", "ai.test.demo@1").exists()

    def test_a_rollback_puts_back_a_prior_copy_with_a_backend_part(
            self, tmp_curio, manifest_dict, make_archive, node_code_runs_as):
        from utk_curio.backend.app.packages.application.store_install import install_package_from_archive

        prior = manifest_dict(kinds=[_kind()])
        prior["permissions"] = ["server-code"]
        prior["backend"] = {"entry": "backend/handler.py",
                            "handlers": [{"name": "word-count", "timeoutClass": "quick"}]}
        install_package_from_archive("guest", make_archive(
            manifest=prior, sources={"demo-kind": {"Default.py": "def run():\n    return 1\n"}},
            extra_files={"backend/handler.py": self._OK_ENTRY.encode()},
        ))
        base_digest = installed_package_digest("guest", "ai.test.demo@1")
        digest = _stage_build(manifest_dict, version="1.1.0", body="return 2\n")
        promote("guest", target="ai.test.demo@1",
                artifact_digest=digest, base_digest=base_digest)
        node_code_runs_as(4242)

        journal = rollback("guest", digest, "registry activation failed")

        assert journal["status"] == "rolled-back", journal["rollback"]
        assert installed_package_digest("guest", "ai.test.demo@1") == base_digest


class TestTheEntryPinFollowsEachInstall:
    """Each install pins its backend entry as its files land, the copy a
    rollback puts back among them: a handler's call checks its entry against
    that pin."""

    _PRIOR = "def handle(payload):\n    return {'copy': 'prior'}\n"
    _DRAFT = "def handle(payload):\n    return {'copy': 'draft'}\n"

    def test_after_a_rollback_the_prior_copys_handler_runs_against_its_own_pin(
            self, tmp_curio, manifest_dict, make_archive):
        """A prior copy with a backend part, then Apply of a draft whose entry
        differs, then the rollback: the pin is the prior copy's entry again,
        and a call of its handler answers as a route answers 200."""
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler
        from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
        from utk_curio.backend.app.packages.infrastructure import backend_runtime

        prior = manifest_dict(kinds=[_kind()], version="0.9.0")
        prior["permissions"] = ["server-code"]
        prior["backend"] = {"entry": "backend/handler.py",
                            "handlers": [{"name": "word-count", "timeoutClass": "quick"}]}
        install_package_from_archive("guest", make_archive(
            manifest=prior, sources={"demo-kind": {"Default.py": "def run():\n    return 1\n"}},
            extra_files={"backend/handler.py": self._PRIOR.encode()},
        ))
        base_digest = installed_package_digest("guest", "ai.test.demo@1")
        digest = _stage_backend_build(manifest_dict, entry_src=self._DRAFT)
        promote("guest", target="ai.test.demo@1",
                artifact_digest=digest, base_digest=base_digest)

        journal = rollback("guest", digest, "registry activation failed")

        assert journal["status"] == "rolled-back", journal["rollback"]
        prior_entry = backend_runtime.entry_digest(self._PRIOR.encode())
        assert backend_runtime.pinned_entry_digest("guest", "ai.test.demo@1") == prior_entry
        called = invoke_backend_handler("guest", "ai.test.demo@1", "word-count", {})
        assert called["reply"]["result"] == {"copy": "prior"}
        assert called["entryDigest"] == prior_entry

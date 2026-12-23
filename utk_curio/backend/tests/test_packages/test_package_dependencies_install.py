"""Adding a package adds the packages its manifest names in ``dependencies.packages``.

The owner's rule (2026-10-20): each package a manifest names in
``dependencies.packages`` is added with it, at the version its entry allows,
then the packages those name in turn. A cycle adds each package once, a package
already in the account is kept as it is, and a package that needs one neither
the account nor the catalog holds refuses the whole add, naming both, with
nothing added. The dataflow's lockfile records each package, so a node of the
package is handed the modules of the packages it needs (``modules_for_node``).

Every path that adds a package is here: Add to project (a card dropped from a
drawer takes it after the Add review), Add to all projects, opening a dataflow
whose lockfile names the package, the examples' seeding and an import of an
archive. The Add review's probe, and the agents', resolve the packages a
package needs from the catalog.

A package another one needs then stays while that one does: Remove from
project and Remove from account name what needs it, and a removal nothing
refuses keeps the copy a package of the account needs.

The packages are this module's own, in a catalog of its own, so the rule is
pinned on them and on no package Curio ships. The last test reads the shipped
catalog and names no package in it.
"""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.packages import service as packages_services
from utk_curio.backend.app.packages.application import provisioning, store_install
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.infrastructure.pip_runner import PipInstallError, PipSpecError
from utk_curio.backend.app.packages.repositories import defaults as defaults_io
from utk_curio.backend.app.packages.repositories.store import package_dir, user_packages_dir
from utk_curio.backend.app.projects import services as projects_services
from utk_curio.backend.app.projects import storage as projects_storage

#: A package's library that does not install: pip's run fails, or pip does not
#: read the version its manifest asks for.
WHAT_PIP_DOES = pytest.mark.parametrize("failure", [PipInstallError, PipSpecError])


def _manifest(package_id: str, major: int, version: str, needs: dict, python: dict) -> dict:
    return {
        "id": package_id,
        "version": version,
        "name": package_id,
        "publisher": "Test",
        "description": "Test package",
        "license": "MIT",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": major},
        "permissions": [],
        "dependencies": {"packages": dict(needs), "python": dict(python), "js": {}},
        "createdAt": "2026-06-01T12:00:00Z",
        "templates": [{
            "id": "caller",
            "label": "Caller",
            "category": "computation",
            "engine": "python",
            "editor": "code",
            "hasCode": True,
            "hasWidgets": False,
            "hasGrammar": False,
            "inputPorts": [],
            "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
            "source": "sources/caller.py",
        }],
    }


def _publish(
    catalog: Path,
    package_id: str,
    *,
    major: int = 1,
    version: str = "1.0.0",
    needs: dict | None = None,
    python: dict | None = None,
    modules: dict | None = None,
    name: str | None = None,
) -> str:
    """Write the package ``<package_id>@<major>`` into *catalog*, a node and the
    modules given beside it in ``sources/``. Answers its dirName."""
    dir_name = f"{package_id}@{major}"
    root = catalog / dir_name
    (root / "sources").mkdir(parents=True, exist_ok=True)
    manifest = _manifest(package_id, major, version, needs or {}, python or {})
    (root / "manifest.json").write_text(json.dumps({**manifest, "name": name or package_id}), encoding="utf-8")
    (root / "sources" / "caller.py").write_text("return 1\n", encoding="utf-8")
    for relative, text in (modules or {}).items():
        (root / "sources" / relative).write_text(text, encoding="utf-8")
    return dir_name


def _helpers(name: str) -> dict:
    """A module of one function, named *name*."""
    return {f"{name}.py": f"def helped():\n    return {name!r}\n"}


@pytest.fixture()
def catalog(tmp_path, monkeypatch) -> Path:
    """A shared catalog holding this module's packages and nothing else."""
    root = tmp_path / "catalog"
    root.mkdir()
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(root))
    return root


def _new_dataflow(client, auth: dict, name: str) -> str:
    created = client.post(
        "/api/projects",
        json={"name": name, "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []},
        headers=auth,
    )
    assert created.status_code == 201, created.get_data(as_text=True)
    return created.get_json()["id"]


@pytest.fixture()
def account(catalog, client, user_and_token):
    """The test user: the account, its store key, its auth headers and one dataflow with no packages."""
    user, token = user_and_token
    auth = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    return SimpleNamespace(
        user=user,
        key=projects_services._user_dir_key(user),
        auth=auth,
        project=_new_dataflow(client, auth, "needs-packages"),
    )


def _store(user_key: str) -> set[str]:
    base = user_packages_dir(user_key)
    if not base.is_dir():
        return set()
    return {entry.name for entry in base.iterdir() if entry.is_dir() and PACKAGE_DIR_RE.match(entry.name)}


def _lockfile(user_key: str, project_id: str) -> list[str]:
    return projects_storage.read_spec(user_key, project_id)["dataflow"]["packages"]


def _sources(user_key: str, dir_name: str, *names: str) -> dict:
    return {"root": str(package_dir(user_key, dir_name) / "sources"), "names": list(names)}


def _manifest_version(user_key: str, dir_name: str) -> str:
    return json.loads((package_dir(user_key, dir_name) / "manifest.json").read_text(encoding="utf-8"))["version"]


# ---------------------------------------------------------------------------
# What an add brings
# ---------------------------------------------------------------------------

class TestAddingAPackageAddsThePackagesItNeeds:
    def test_the_package_it_needs_lands_in_the_store_and_the_lockfile_and_its_node_gets_that_packages_modules(
        self, catalog, account,
    ):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        result = packages_services.install_to_project(account.key, account.project, top)

        assert {base, top} <= _store(account.key), _store(account.key)
        assert _lockfile(account.key, account.project) == [base, top]
        assert result["packages"] == [base, top]
        assert packages_services.modules_for_node(account.key, "ai.test.top/caller", account.project) == (
            _sources(account.key, base, "base_helpers")
        )

    def test_the_packages_those_name_are_added_in_turn(self, catalog, account):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        mid = _publish(catalog, "ai.test.mid", needs={base: "*"}, modules=_helpers("mid_helpers"))
        top = _publish(catalog, "ai.test.top", needs={mid: "*"})

        packages_services.install_to_project(account.key, account.project, top)

        assert {base, mid, top} <= _store(account.key), _store(account.key)
        assert _lockfile(account.key, account.project) == [base, mid, top]
        assert packages_services.modules_for_node(account.key, "ai.test.top/caller", account.project) == [
            _sources(account.key, mid, "mid_helpers"),
            _sources(account.key, base, "base_helpers"),
        ]

    def test_a_cycle_adds_each_package_once(self, catalog, account):
        first = _publish(catalog, "ai.test.first", needs={"ai.test.second@1": "*"}, modules=_helpers("first_helpers"))
        second = _publish(catalog, "ai.test.second", needs={"ai.test.first@1": "*"}, modules=_helpers("second_helpers"))

        result = packages_services.install_to_project(account.key, account.project, first)

        assert {first, second} <= _store(account.key), _store(account.key)
        assert result["packages"] == [first, second]
        assert packages_services.modules_for_node(account.key, "ai.test.first/caller", account.project) == [
            _sources(account.key, first, "first_helpers"),
            _sources(account.key, second, "second_helpers"),
        ]

    def test_a_package_already_in_the_account_is_kept_as_it_is(self, catalog, account):
        base = _publish(catalog, "ai.test.base", version="1.0.0", modules=_helpers("base_helpers"))
        store_install.install_package_from_directory(account.key, catalog / base)
        # The catalog moves on; the account's copy is not replaced by an add.
        _publish(catalog, "ai.test.base", version="1.1.0", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        packages_services.install_to_project(account.key, account.project, top)

        assert _manifest_version(account.key, base) == "1.0.0"
        assert _lockfile(account.key, account.project) == [base, top]

    @pytest.mark.parametrize(("wanted", "added"), [
        ("^1.2", "ai.test.base@1"),
        ("*", "ai.test.base@2"),
    ])
    def test_an_entry_takes_the_highest_version_its_range_allows(self, catalog, account, wanted, added):
        _publish(catalog, "ai.test.base", major=1, version="1.3.0", modules=_helpers("base_helpers"))
        _publish(catalog, "ai.test.base", major=2, version="2.0.0", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={"ai.test.base": wanted})

        packages_services.install_to_project(account.key, account.project, top)

        assert {dn for dn in _store(account.key) if dn.startswith("ai.test.base@")} == {added}
        assert _lockfile(account.key, account.project) == sorted([added, top])

    def test_with_two_majors_in_the_account_a_bare_entry_takes_the_one_the_dataflow_records(self, catalog, account):
        base_1 = _publish(catalog, "ai.test.base", major=1, version="1.0.0", modules=_helpers("base_helpers"))
        base_2 = _publish(catalog, "ai.test.base", major=2, version="2.0.0", modules=_helpers("base_helpers"))
        for dir_name in (base_1, base_2):
            store_install.install_package_from_directory(account.key, catalog / dir_name)
        top = _publish(catalog, "ai.test.top", needs={"ai.test.base": "^1.0"})

        packages_services.install_to_project(account.key, account.project, top)

        assert _lockfile(account.key, account.project) == [base_1, top]
        # The node's package is found as a node's own is: the dataflow's
        # lockfile names the major when the account has several.
        assert packages_services.modules_for_node(account.key, "ai.test.top/caller", account.project) == (
            _sources(account.key, base_1, "base_helpers")
        )


# ---------------------------------------------------------------------------
# A package that cannot be had refuses the whole add
# ---------------------------------------------------------------------------

class TestAMissingPackageRefusesTheWholeAdd:
    def test_a_package_neither_the_account_nor_the_catalog_has_is_named_with_what_needs_it(self, catalog, account):
        top = _publish(catalog, "ai.test.top", needs={"ai.test.absent@1": "*"})

        with pytest.raises(packages_services.PackageServiceError) as refused:
            packages_services.install_to_project(account.key, account.project, top)

        assert "ai.test.absent@1" in str(refused.value) and top in str(refused.value), str(refused.value)
        assert top not in _store(account.key)
        assert _lockfile(account.key, account.project) == []

    def test_one_missing_further_down_refuses_it_too_and_adds_nothing(self, catalog, account):
        mid = _publish(catalog, "ai.test.mid", needs={"ai.test.absent@1": "*"}, modules=_helpers("mid_helpers"))
        top = _publish(catalog, "ai.test.top", needs={mid: "*"})

        with pytest.raises(packages_services.PackageServiceError) as refused:
            packages_services.install_to_project(account.key, account.project, top)

        assert "ai.test.absent@1" in str(refused.value) and mid in str(refused.value), str(refused.value)
        assert not {mid, top} & _store(account.key)
        assert _lockfile(account.key, account.project) == []

    def test_a_version_no_copy_has_refuses_it(self, catalog, account):
        base = _publish(catalog, "ai.test.base", version="1.0.0", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "^1.5"})

        with pytest.raises(packages_services.PackageServiceError) as refused:
            packages_services.install_to_project(account.key, account.project, top)

        assert base in str(refused.value) and top in str(refused.value), str(refused.value)
        assert not {base, top} & _store(account.key)
        assert _lockfile(account.key, account.project) == []

    @WHAT_PIP_DOES
    def test_a_failure_part_way_takes_back_the_packages_the_add_copied(self, catalog, account, monkeypatch, failure):
        """Main left the copy of one that declares a library pip cannot read."""
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})
        copied: list[str] = []
        copy = store_install.install_package_from_directory
        monkeypatch.setattr(
            store_install, "install_package_from_directory",
            lambda user_key, source, replace=False: copied.append(source.name) or copy(user_key, source, replace=replace),
        )
        provision = provisioning.provision_python_deps

        def _fails_for_top(user_key, dir_name, manifest):
            if dir_name == top:
                raise failure("no wheel for the test library")
            return provision(user_key, dir_name, manifest)

        monkeypatch.setattr(provisioning, "provision_python_deps", _fails_for_top)

        with pytest.raises(packages_services.PackageServiceError):
            packages_services.install_to_project(account.key, account.project, top)

        assert copied == [base, top]
        assert not {base, top} & _store(account.key)
        assert _lockfile(account.key, account.project) == []


# ---------------------------------------------------------------------------
# An install from the catalog: a catalog's Update, and the models a skill
# evaluation's account holds
# ---------------------------------------------------------------------------

def _from_catalog(client, account, dir_name: str, *, replace: bool = False):
    return client.post(
        "/api/packages/catalog/install", json={"dirName": dir_name, "replace": replace}, headers=account.auth,
    )


class TestAnInstallFromTheCatalogBringsThePackagesItNeeds:
    """``POST /api/packages/catalog/install`` brings the packages the catalog's
    copy names, as an add brings them; main copied the package alone, so an
    Update whose new version names a package left its nodes without it."""

    def test_the_package_it_needs_lands_in_the_store_with_it(self, catalog, account, client):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        mid = _publish(catalog, "ai.test.mid", needs={base: "*"}, modules=_helpers("mid_helpers"))
        top = _publish(catalog, "ai.test.top", needs={mid: "*"})

        installed = _from_catalog(client, account, top)

        assert installed.status_code == 201, installed.get_data(as_text=True)
        assert {base, mid, top} <= _store(account.key), _store(account.key)

    def test_its_answer_says_what_the_libraries_of_the_packages_it_brought_did(
        self, catalog, account, client, monkeypatch,
    ):
        """As an add's does: a library pip installed asks for the restart, and
        one that does not import is named, for the package brought as for
        the package itself."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "install_python_deps",
            lambda deps: pip_runner.InstallReport(installed=sorted(deps or {}), skipped=[]),
        )
        base = _publish(catalog, "ai.test.base", python={"curio-test-unimportable": "*"},
                        modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        installed = _from_catalog(client, account, top)

        assert installed.status_code == 201, installed.get_data(as_text=True)
        body = installed.get_json()
        assert "curio-test-unimportable" in body["restartRecommended"]["libs"], body
        assert "curio-test-unimportable" in body["importErrors"], body

    def test_an_update_brings_the_package_its_new_version_names(self, catalog, account, client):
        top = _publish(catalog, "ai.test.top", version="1.0.0")
        assert _from_catalog(client, account, top).status_code == 201
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        _publish(catalog, "ai.test.top", version="1.1.0", needs={base: "*"})

        updated = _from_catalog(client, account, top, replace=True)

        assert updated.status_code == 201, updated.get_data(as_text=True)
        assert _manifest_version(account.key, top) == "1.1.0"
        assert base in _store(account.key), _store(account.key)

    def test_a_package_that_cannot_be_had_refuses_it_and_nothing_lands(self, catalog, account, client):
        top = _publish(catalog, "ai.test.top", version="1.0.0")
        assert _from_catalog(client, account, top).status_code == 201
        _publish(catalog, "ai.test.top", version="1.1.0", needs={"ai.test.absent@1": "*"})
        fresh = _publish(catalog, "ai.test.fresh", needs={"ai.test.absent@1": "*"})

        for dir_name, replace in ((fresh, False), (top, True)):
            refused = _from_catalog(client, account, dir_name, replace=replace)
            assert refused.status_code == 409, refused.get_data(as_text=True)
            error = refused.get_json()["error"]
            assert "ai.test.absent@1" in error and dir_name in error, error

        assert fresh not in _store(account.key)
        assert _manifest_version(account.key, top) == "1.0.0"

    def test_when_its_own_copy_fails_the_packages_it_brought_are_taken_back(self, catalog, account, client):
        top = _publish(catalog, "ai.test.top", version="1.0.0")
        assert _from_catalog(client, account, top).status_code == 201
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        _publish(catalog, "ai.test.top", version="1.1.0", needs={base: "*"})

        # Without replace, the copy of a package the store holds is refused.
        refused = _from_catalog(client, account, top)

        assert refused.status_code == 400, refused.get_data(as_text=True)
        assert base not in _store(account.key), _store(account.key)
        assert _manifest_version(account.key, top) == "1.0.0"


# ---------------------------------------------------------------------------
# Every path that adds a package
# ---------------------------------------------------------------------------

class TestEveryPathThatAddsAPackage:
    def test_add_to_all_projects_adds_the_package_it_needs_to_the_defaults_and_every_dataflow(
        self, catalog, account, client,
    ):
        second = _new_dataflow(client, account.auth, "needs-packages-too")
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        packages_services.install_to_defaults(account.user, top)

        assert {base, top} <= _store(account.key), _store(account.key)
        assert {base, top} <= defaults_io.load_defaults(account.key)
        for project_id in (account.project, second):
            assert _lockfile(account.key, project_id) == [base, top]

    def test_opening_a_dataflow_whose_lockfile_names_the_package_adds_the_package_it_needs(
        self, catalog, account, client,
    ):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        installed = client.post(
            "/api/packages/workflow-deps/install", data=json.dumps({"packages": [top]}), headers=account.auth,
        )

        assert installed.status_code == 200, installed.get_data(as_text=True)
        assert installed.get_json()["installedPackages"] == [top]
        assert {base, top} <= _store(account.key), _store(account.key)

    def test_opening_it_with_the_package_and_not_the_one_it_needs_asks_for_the_package_and_brings_the_other(
        self, catalog, account, client,
    ):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})
        store_install.install_package_from_directory(account.key, catalog / top)

        check = client.post(
            "/api/packages/workflow-deps/check", data=json.dumps({"packages": [top]}), headers=account.auth,
        )
        assert check.status_code == 200, check.get_data(as_text=True)
        assert check.get_json()["packages"] == [top]

        installed = client.post(
            "/api/packages/workflow-deps/install", data=json.dumps({"packages": [top]}), headers=account.auth,
        )

        assert installed.status_code == 200, installed.get_data(as_text=True)
        assert base in _store(account.key)
        again = client.post(
            "/api/packages/workflow-deps/check", data=json.dumps({"packages": [top]}), headers=account.auth,
        )
        assert again.get_json()["packages"] == []

    def test_the_examples_seeding_brings_the_packages_their_packages_need(
        self, catalog, tmp_curio, tmp_path, monkeypatch,
    ):
        from utk_curio.backend.app.packages.application import seeding
        from utk_curio.backend.app.projects import shipped

        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})
        example = tmp_path / "examples" / "needs-a-package.json"
        example.parent.mkdir()
        example.write_text(
            json.dumps({"dataflow": {"nodes": [], "edges": [], "packages": [top]}}), encoding="utf-8",
        )
        monkeypatch.setattr(
            shipped, "shipped_dataflows",
            lambda root=None: [shipped.ShippedDataflow(key=example.stem, path=example, source=shipped.SOURCE_EXAMPLE)],
        )
        monkeypatch.setattr(seeding, "CURIO_SEED_EXAMPLES", True)

        assert seeding.example_dep_package_ids() == ("ai.test.base", "ai.test.top")
        seeding.seed_dev_packages(user_key="guest")
        assert {base, top} <= _store("guest"), _store("guest")


# ---------------------------------------------------------------------------
# The Add review's probe, and the agents' review
# ---------------------------------------------------------------------------

class TestTheReviewsResolveThePackagesAPackageNeeds:
    def test_the_add_reviews_probe_resolves_a_package_whose_needed_package_is_only_in_the_catalog(
        self, catalog, account, client,
    ):
        base = _publish(
            catalog, "ai.test.base", python={"curio-wheelhouse-base": "1.0.0"}, modules=_helpers("base_helpers"),
        )
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        probe = client.post("/api/packages/resolve", data=json.dumps({"packages": [top]}), headers=account.auth)

        assert probe.status_code == 200, probe.get_data(as_text=True)
        lockfile = probe.get_json()["lockfile"]
        assert [entry["dirName"] for entry in lockfile["installedPackages"]] == [base, top]
        # The libraries the add would install include the needed package's.
        assert "curio-wheelhouse-base" in lockfile["pythonDeps"]
        assert not {base, top} & _store(account.key)

    def test_the_add_reviews_probe_names_a_missing_package_and_what_needs_it(self, catalog, account, client):
        top = _publish(catalog, "ai.test.top", needs={"ai.test.absent@1": "*"})

        probe = client.post("/api/packages/resolve", data=json.dumps({"packages": [top]}), headers=account.auth)

        # Not 409: the review reads a 409 as its conflict report, and would
        # open with Add enabled.
        assert probe.status_code == 400, probe.get_data(as_text=True)
        error = probe.get_json()["error"]
        assert "ai.test.absent@1" in error and top in error, error

    def test_the_agents_review_resolves_it_too(self, catalog, account):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        report = packages_services.agent_resolve_report(account.key, [top])

        assert [package["dirName"] for package in report["packages"]] == [top]
        assert report["conflicts"] == []


def _an_add_still_opens(client, account, catalog: Path) -> None:
    """The Add review of a package that needs none opens, beside every package
    the account holds: the review resolves them all."""
    other = _publish(catalog, "ai.test.other")
    probe = client.post(
        "/api/packages/resolve", data=json.dumps({"packages": sorted({*_store(account.key), other})}),
        headers=account.auth,
    )
    assert probe.status_code == 200, probe.get_data(as_text=True)


# ---------------------------------------------------------------------------
# An import of an archive
# ---------------------------------------------------------------------------

def _import_from_a_file(client, account, catalog: Path, dir_name: str):
    """Import package of *dir_name*'s archive, which *catalog* then no longer
    holds: a package someone sent."""
    archive = store_install.export_package_archive(account.key, dir_name, catalog_root=catalog)
    shutil.rmtree(catalog / dir_name)
    return client.post(
        "/api/packages/upload", data={"file": (io.BytesIO(archive), f"{dir_name}.curio.zip")},
        headers={"Authorization": account.auth["Authorization"]}, content_type="multipart/form-data",
    )


class TestAnImportBringsThePackagesItNeeds:
    """Main put the archive's package in the account alone: its node lacked
    the modules it needs until something else brought them, and, when nothing
    could, the Add review refused every later add."""

    def test_the_catalogs_come_with_it(self, catalog, account, client, monkeypatch):
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "install_python_deps",
            lambda deps: pip_runner.InstallReport(installed=sorted(deps or {}), skipped=[]),
        )
        base = _publish(catalog, "ai.test.base", python={"curio-test-unimportable": "*"},
                        modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})

        imported = _import_from_a_file(client, account, catalog, top)

        assert imported.status_code == 201, imported.get_data(as_text=True)
        assert packages_services.modules_for_node(account.key, "ai.test.top/caller") == (
            _sources(account.key, base, "base_helpers")
        )
        # Its answer says what their libraries did, as an install's from the catalog does.
        body = imported.get_json()
        assert "curio-test-unimportable" in body["restartRecommended"]["libs"], body
        assert "curio-test-unimportable" in body["importErrors"], body

    def test_one_that_cannot_be_had_refuses_it_and_nothing_lands(self, catalog, account, client):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*", "ai.test.absent@1": "*"})

        refused = _import_from_a_file(client, account, catalog, top)

        assert refused.status_code == 409, refused.get_data(as_text=True)
        error = refused.get_json()["error"]
        assert "ai.test.absent@1" in error and top in error, error
        assert not {base, top} & _store(account.key)
        _an_add_still_opens(client, account, catalog)

    @WHAT_PIP_DOES
    def test_one_whose_libraries_do_not_install_is_named_and_the_package_stays(
        self, catalog, account, client, monkeypatch, failure,
    ):
        """As when the archive's own do not: its files are in, and adding it
        to a dataflow brings what is missing."""
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})
        provision = provisioning.provision_python_deps

        def _fails_for_base(user_key, dir_name, manifest):
            if dir_name == base:
                raise failure("no wheel for the test library")
            return provision(user_key, dir_name, manifest)

        with monkeypatch.context() as patch:
            patch.setattr(provisioning, "provision_python_deps", _fails_for_base)
            imported = _import_from_a_file(client, account, catalog, top)

        assert imported.status_code == 201, imported.get_data(as_text=True)
        assert "no wheel for the test library" in imported.get_json()["dependencyError"], imported.get_json()
        assert top in _store(account.key) and base not in _store(account.key), _store(account.key)

        added = packages_services.install_to_project(account.key, account.project, top)
        assert added["packages"] == [base, top]


# ---------------------------------------------------------------------------
# A package another one needs stays while that one does
# ---------------------------------------------------------------------------

def _remove_from_project(client, account, dir_name: str):
    """The drawer's Remove from project."""
    return client.delete(f"/api/packages/projects/{account.project}/{dir_name}", headers=account.auth)


def _remove_from_account(client, account, dir_name: str):
    """The catalog page's Remove from account."""
    return client.delete(f"/api/packages/{dir_name}?unusedOnly=true", headers=account.auth)


def _in_use(client, account) -> dict[str, bool]:
    """What the catalog page reads before it offers Remove from account: it
    offers it for a package that is not in use."""
    listed = client.get("/api/packages?usage=true", headers=account.auth)
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return {row["dirName"]: row["inUse"] for row in listed.get_json()["packages"]}


def _write_lockfile(account, dir_names: list[str]) -> None:
    spec = projects_storage.read_spec(account.key, account.project)
    spec["dataflow"]["packages"] = dir_names
    projects_storage.write_spec(account.key, account.project, spec)


class TestAPackageAnotherOneNeedsStays:
    """Main took it away: a node of the package that needs it lost its
    modules, and, when no catalog held the package, as none holds one made
    with Save as package node, the Add review refused every later add."""

    def test_remove_from_project_names_what_needs_it_and_changes_nothing(self, catalog, account, client):
        base = _publish(catalog, "ai.test.base", name="Base", modules=_helpers("base_helpers"))
        mid = _publish(catalog, "ai.test.mid", name="Middle", needs={base: "*"}, modules=_helpers("mid_helpers"))
        top = _publish(catalog, "ai.test.top", name="Top", needs={mid: "*"})
        packages_services.install_to_project(account.key, account.project, top)

        for dir_name, words in (
            (base, "Middle and Top need Base. Remove them from this project first."),
            (mid, "Top needs Middle. Remove Top from this project first."),
        ):
            refused = _remove_from_project(client, account, dir_name)
            assert refused.status_code == 409, refused.get_data(as_text=True)
            assert refused.get_json()["error"] == words
        assert {base, mid, top} <= _store(account.key), _store(account.key)
        assert _lockfile(account.key, account.project) == [base, mid, top]

        # Each goes once nothing needs it.
        for dir_name in (top, mid, base):
            removed = _remove_from_project(client, account, dir_name)
            assert removed.status_code == 200, removed.get_data(as_text=True)
            assert removed.get_json()["pruned"] == [dir_name]
        assert _lockfile(account.key, account.project) == []

    def test_after_a_remove_of_one_no_catalog_holds_an_add_still_opens(self, catalog, account, client):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})
        packages_services.install_to_project(account.key, account.project, top)
        shutil.rmtree(catalog / base)

        _remove_from_project(client, account, base)

        _an_add_still_opens(client, account, catalog)

    def test_it_names_only_what_the_project_has(self, catalog, account, client):
        """The middle one, which the project's drawer cannot remove, is left
        out, and what it needs in turn still counts."""
        base = _publish(catalog, "ai.test.base", name="Base", modules=_helpers("base_helpers"))
        mid = _publish(catalog, "ai.test.mid", name="Middle", needs={base: "*"}, modules=_helpers("mid_helpers"))
        top = _publish(catalog, "ai.test.top", name="Top", needs={mid: "*"})
        packages_services.install_to_project(account.key, account.project, top)
        _write_lockfile(account, [base, top])

        refused = _remove_from_project(client, account, base)

        assert refused.status_code == 409, refused.get_data(as_text=True)
        assert refused.get_json()["error"] == "Top needs Base. Remove Top from this project first."

    def test_with_two_majors_the_one_the_project_records_is_needed(self, catalog, account, client):
        base_1 = _publish(catalog, "ai.test.base", major=1, version="1.0.0", modules=_helpers("base_helpers"))
        base_2 = _publish(catalog, "ai.test.base", major=2, version="2.0.0", modules=_helpers("base_helpers"))
        for dir_name in (base_1, base_2):
            store_install.install_package_from_directory(account.key, catalog / dir_name)
        top = _publish(catalog, "ai.test.top", needs={"ai.test.base": "^1.0"})
        packages_services.install_to_project(account.key, account.project, top)

        refused = _remove_from_project(client, account, base_1)

        assert refused.status_code == 409, refused.get_data(as_text=True)
        assert _lockfile(account.key, account.project) == [base_1, top]

    def test_one_a_package_of_no_project_needs_leaves_the_project_and_stays_in_the_account(
        self, catalog, account, client,
    ):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})
        packages_services.install_to_store(account.key, top)
        packages_services.install_to_project(account.key, account.project, base)

        removed = _remove_from_project(client, account, base)

        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert (removed.get_json()["packages"], removed.get_json()["pruned"]) == ([], [])
        assert packages_services.modules_for_node(account.key, "ai.test.top/caller") == (
            _sources(account.key, base, "base_helpers")
        )

    @pytest.mark.parametrize("new_projects_get_top", [False, True])
    def test_new_projects_stop_getting_it_unless_they_get_what_needs_it(
        self, catalog, account, client, new_projects_get_top,
    ):
        base = _publish(catalog, "ai.test.base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", needs={base: "*"})
        packages_services.install_to_store(account.key, top)
        packages_services.install_to_project(account.key, account.project, base)
        defaults_io.save_defaults(account.key, {base, top} if new_projects_get_top else {base})

        removed = _remove_from_project(client, account, base)

        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert base in _store(account.key), _store(account.key)
        assert removed.get_json()["removedFromDefaults"] == ([] if new_projects_get_top else [base])
        assert defaults_io.load_defaults(account.key) == ({base, top} if new_projects_get_top else set())

    def test_remove_from_account_names_what_needs_it_and_the_page_does_not_offer_it(self, catalog, account, client):
        base = _publish(catalog, "ai.test.base", name="Base", modules=_helpers("base_helpers"))
        top = _publish(catalog, "ai.test.top", name="Top", needs={base: "*"})
        packages_services.install_to_store(account.key, top)

        in_use = _in_use(client, account)
        assert (in_use[base], in_use[top]) == (True, False)
        refused = _remove_from_account(client, account, base)
        assert refused.status_code == 409, refused.get_data(as_text=True)
        assert refused.get_json()["error"] == "Top needs Base. Remove Top from your account first."
        assert base in _store(account.key), _store(account.key)

        assert _remove_from_account(client, account, top).status_code == 204
        assert _in_use(client, account)[base] is False
        assert _remove_from_account(client, account, base).status_code == 204
        assert not {base, top} & _store(account.key)

    def test_two_majors_of_what_needs_it_are_named_once(self, catalog, account, client):
        base = _publish(catalog, "ai.test.base", name="Base", modules=_helpers("base_helpers"))
        for major in (1, 2):
            top = _publish(catalog, "ai.test.top", major=major, version=f"{major}.0.0", name="Top", needs={base: "*"})
            packages_services.install_to_store(account.key, top)

        refused = _remove_from_account(client, account, base)

        assert refused.status_code == 409, refused.get_data(as_text=True)
        assert refused.get_json()["error"] == "Top needs Base. Remove Top from your account first."

    def test_of_two_that_need_each_other_one_goes_then_the_other(self, catalog, account, client):
        """Neither could go first otherwise, and the two would stay for good."""
        first = _publish(catalog, "ai.test.first", needs={"ai.test.second@1": "*"}, modules=_helpers("first_helpers"))
        second = _publish(catalog, "ai.test.second", needs={"ai.test.first@1": "*"}, modules=_helpers("second_helpers"))
        packages_services.install_to_project(account.key, account.project, first)

        for dir_name in (first, second):
            removed = _remove_from_project(client, account, dir_name)
            assert removed.status_code == 200, removed.get_data(as_text=True)
            assert removed.get_json()["pruned"] == [dir_name]


def test_every_shipped_package_names_only_packages_the_shipped_catalog_holds():
    """An add of any shipped package, and the examples' seeding, finds every
    package it needs in the shipped catalog, at a version its entry allows."""
    from utk_curio.backend.app.packages.application.package_dependencies import PackageFolder
    from utk_curio.backend.app.packages.domain.package_closure import required_packages

    shipped = PackageFolder(Path(__file__).resolve().parents[4] / "packages").snapshot()
    assert len(shipped) > 5, sorted(shipped)
    for dir_name in shipped:
        assert set(required_packages([dir_name], {}, shipped)) <= set(shipped), dir_name

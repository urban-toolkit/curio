"""#468: a package's Python modules beside its templates.

- What counts as a module: an importable name in ``sources/`` that no
  template names as its ``source``.
- The one-name rule: an install is refused when another installed package
  ships a module of the same top-level name, naming both and the module.
- What a run of one of its nodes is handed: the package's ``sources/`` folder
  and its module names, for the sandbox to make importable.
- Save into a package and an agent's package draft do not declare the
  package's own modules as PyPI dependencies.
- A node saved into another package keeps the functions its code calls: the
  package it is saved into depends on its own.

New code is imported inside each test, so a checkout without it fails each
test on its own instead of the whole module at collection.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
from utk_curio.backend.app.packages.repositories.archive import InstallerError
from utk_curio.backend.app.packages.repositories.store import package_dir

#: The built-in package as it ships: its one module is the Spatial Join's.
BUILTIN_PACKAGE = Path(__file__).resolve().parents[4] / "packages" / "curio.builtin@1"

HEIGHTS = {
    "building_height/__init__.py": "",
    "building_height/convert_to_raster.py": "def convert_raster(value):\n    return value * 2\n",
}


def _manifest(package_id: str, major: int = 1, templates=("caller",)) -> dict:
    return {
        "id": package_id,
        "version": "1.0.0",
        "name": package_id,
        "publisher": "Test",
        "description": "Test package",
        "license": "MIT",
        "compatibility": {"curioRuntime": ">=0.5.0", "major": major},
        "permissions": [],
        "dependencies": {"packages": {}, "python": {}, "js": {}},
        "createdAt": "2026-06-01T12:00:00Z",
        "templates": [
            {
                "id": template_id,
                "label": template_id,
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
            for template_id in templates
        ],
    }


def _archive(package_id: str, *, major: int = 1, modules=None, templates=("caller",)) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(_manifest(package_id, major, templates)))
        for template_id in templates:
            zf.writestr(f"sources/{template_id}.py", "return 1\n")
        for relative, text in (modules or {}).items():
            zf.writestr(f"sources/{relative}", text)
    return buf.getvalue()


def _package_on_disk(root: Path, package_id: str, files: dict, templates=("caller",)):
    """A package directory written by hand, and its loaded manifest."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    package = root / f"{package_id}@1"
    (package / "sources").mkdir(parents=True)
    (package / "manifest.json").write_text(json.dumps(_manifest(package_id, 1, templates)), encoding="utf-8")
    for template_id in templates:
        (package / "sources" / f"{template_id}.py").write_text("return 1\n", encoding="utf-8")
    for relative, text in files.items():
        path = package / "sources" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return package, load_package_manifest(package)


# ---------------------------------------------------------------------------
# What counts as a module
# ---------------------------------------------------------------------------

class TestWhatCountsAsAModule:
    def test_importable_names_beside_the_templates_are_modules(self, tmp_path):
        from utk_curio.backend.app.packages.repositories.python_modules import module_names

        package, manifest = _package_on_disk(tmp_path, "ai.test.heights", {
            **HEIGHTS,
            "helpers.py": "X = 1\n",
            "not-a-name.py": "X = 1\n",
            "class.py": "X = 1\n",
            "notes/readme.txt": "no Python here\n",
        })
        assert module_names(package, manifest) == {"building_height", "helpers"}

    def test_a_template_source_is_not_a_module(self, tmp_path):
        """Two packages may each have a ``loader`` template, and a template
        named like a library must not hide that library."""
        from utk_curio.backend.app.packages.repositories.python_modules import module_names

        package, manifest = _package_on_disk(tmp_path, "ai.test.loaders", {}, templates=("loader", "osmnx"))
        assert module_names(package, manifest) == frozenset()

    def test_a_folder_of_template_sources_only_is_not_a_module(self, tmp_path):
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
        from utk_curio.backend.app.packages.repositories.python_modules import module_names

        package, _ = _package_on_disk(tmp_path, "ai.test.nested", {"nodes/helpers.py": "X = 1\n"})
        raw = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        raw["templates"][0]["source"] = "sources/nodes/caller.py"
        (package / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
        (package / "sources" / "caller.py").rename(package / "sources" / "nodes" / "caller.py")
        assert module_names(package, load_package_manifest(package)) == {"nodes"}
        (package / "sources" / "nodes" / "helpers.py").unlink()
        assert module_names(package, load_package_manifest(package)) == frozenset()

    def test_links_are_not_followed(self, tmp_path):
        from utk_curio.backend.app.packages.repositories.python_modules import module_names

        outside = tmp_path / "outside.py"
        outside.write_text("X = 1\n", encoding="utf-8")
        package, manifest = _package_on_disk(tmp_path / "store", "ai.test.links", {})
        (package / "sources" / "linked.py").symlink_to(outside)
        assert module_names(package, manifest) == frozenset()


# ---------------------------------------------------------------------------
# The one-name rule, at install
# ---------------------------------------------------------------------------

class TestTheInstallerRefusesAModuleNameInUse:
    def test_the_second_package_is_refused_naming_both_and_the_module(self, tmp_curio):
        install_package_from_archive("guest", _archive("ai.test.first", modules={"shared_mod.py": "X = 1\n"}))
        with pytest.raises(InstallerError) as caught:
            install_package_from_archive(
                "guest", _archive("ai.test.second", modules={"shared_mod/core.py": "X = 2\n"}),
            )
        message = str(caught.value)
        assert "ai.test.second@1" in message
        assert "ai.test.first@1" in message
        assert "'shared_mod'" in message
        assert not package_dir("guest", "ai.test.second@1").exists()
        assert package_dir("guest", "ai.test.first@1").is_dir()

    def test_the_upload_route_answers_with_the_reason(self, client, user_and_token, tmp_curio):
        _, token = user_and_token
        headers = {"Authorization": f"Bearer {token}"}
        for package_id, status in (("ai.test.first", 201), ("ai.test.second", 400)):
            resp = client.post(
                "/api/packages/upload",
                data={"file": (io.BytesIO(_archive(package_id, modules=HEIGHTS)), "p.curio.zip")},
                headers=headers,
                content_type="multipart/form-data",
            )
            assert resp.status_code == status, resp.get_data(as_text=True)
        error = resp.get_json()["error"]
        assert "'building_height'" in error and "ai.test.first@1" in error and "ai.test.second@1" in error

    def test_a_template_of_the_same_name_is_no_conflict(self, tmp_curio):
        install_package_from_archive("guest", _archive("ai.test.first", templates=("loader",)))
        install_package_from_archive("guest", _archive("ai.test.second", templates=("loader",)))
        assert package_dir("guest", "ai.test.second@1").is_dir()

    def test_two_majors_of_one_package_keep_their_module_names(self, tmp_curio):
        install_package_from_archive("guest", _archive("ai.test.first", modules=HEIGHTS))
        install_package_from_archive("guest", _archive("ai.test.first", major=2, modules=HEIGHTS))
        assert package_dir("guest", "ai.test.first@2").is_dir()

    def test_replacing_a_package_is_no_conflict_with_itself(self, tmp_curio):
        install_package_from_archive("guest", _archive("ai.test.first", modules=HEIGHTS))
        result = install_package_from_archive("guest", _archive("ai.test.first", modules=HEIGHTS), replace=True)
        assert result.replaced_existing is True

    def test_another_accounts_packages_do_not_count(self, tmp_curio):
        install_package_from_archive("guest", _archive("ai.test.first", modules=HEIGHTS))
        install_package_from_archive("7", _archive("ai.test.second", modules=HEIGHTS))
        assert package_dir("7", "ai.test.second@1").is_dir()


# ---------------------------------------------------------------------------
# A package with no node, at install
# ---------------------------------------------------------------------------

#: The words an install of a package with no template and no module is
#: refused with, the words main refuses every package with no template with.
NO_TEMPLATES = r"manifest\.json\.templates must be a non-empty list"


class TestAPackageWithNoNode:
    """A package that defines no template is a library, such as Segmentation:
    it installs when it ships a module (main refused it), and one that ships
    no module either is refused as main refuses it."""

    def test_a_package_of_modules_alone_installs(self, tmp_curio):
        result = install_package_from_archive("guest", _archive("ai.test.library", templates=(), modules=HEIGHTS))
        assert result.manifest.templates == []
        assert (package_dir("guest", "ai.test.library@1") / "sources" / "building_height" / "__init__.py").is_file()

    @pytest.mark.parametrize("modules", [
        None,
        {"notes/readme.txt": "no Python here\n"},
        {"not-a-name.py": "X = 1\n"},
    ], ids=["no-sources", "no-python", "not-a-name"])
    def test_one_with_no_module_either_is_refused_as_before(self, tmp_curio, modules):
        with pytest.raises(InstallerError, match=NO_TEMPLATES):
            install_package_from_archive("guest", _archive("ai.test.nothing", templates=(), modules=modules))
        assert not package_dir("guest", "ai.test.nothing@1").exists()

    def test_the_upload_route_installs_the_one_and_refuses_the_other(self, client, user_and_token, tmp_curio):
        _, token = user_and_token
        headers = {"Authorization": f"Bearer {token}"}

        def upload(package_id: str, modules):
            return client.post(
                "/api/packages/upload",
                data={"file": (io.BytesIO(_archive(package_id, templates=(), modules=modules)), "p.curio.zip")},
                headers=headers,
                content_type="multipart/form-data",
            )

        library = upload("ai.test.library", HEIGHTS)
        assert library.status_code == 201, library.get_data(as_text=True)
        package = library.get_json()["package"]
        assert (package["dirName"], package["templates"]) == ("ai.test.library@1", [])
        nothing = upload("ai.test.nothing", None)
        assert nothing.status_code == 400, nothing.get_data(as_text=True)
        assert re.search(NO_TEMPLATES, nothing.get_json()["error"]), nothing.get_json()


class TestArchivesCarryPythonPackages:
    def test_a_module_folder_may_hold_init_py(self, tmp_curio):
        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        assert (package_dir("guest", "ai.test.heights@1") / "sources" / "building_height" / "__init__.py").is_file()

    @pytest.mark.parametrize("member", [
        "sources/building_height/__pycache__/scale.cpython-312.pyc",
        "sources/__init__.py/scale.py",
        "sources/_private.py",
    ])
    def test_other_leading_underscores_are_still_refused(self, member):
        from utk_curio.backend.app.packages.repositories.archive import _safe_member_path

        with pytest.raises(InstallerError, match="unsafe segment"):
            _safe_member_path(member)


# ---------------------------------------------------------------------------
# What a run of one of the package's nodes is handed
# ---------------------------------------------------------------------------

class TestARunIsHandedItsPackagesModules:
    def test_a_node_of_the_package_gets_its_sources_folder_and_names(self, tmp_curio):
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_archive("guest", _archive("ai.test.heights", modules={**HEIGHTS, "helpers.py": "X = 1\n"}))
        expected = {
            "root": str(package_dir("guest", "ai.test.heights@1") / "sources"),
            "names": ["building_height", "helpers"],
        }
        assert modules_for_node("guest", "ai.test.heights/caller") == expected
        assert modules_for_node("guest", "ai.test.heights/caller@1") == expected

    @pytest.mark.parametrize("node_type", [
        "ai.test.absent/caller",
        "ai.test.heights/not-a-template",
        "ai.test.heights/caller@2",
        "ai.test.plain/caller",
        # A built-in node with no Python code: it imports nothing.
        "curio.builtin/js-computation",
        "curio.builtin/vis-vega",
        "curio.builtin/vis-simple",
        "curio.builtin/data-pool",
        "curio.builtin/autk-grammar",
        "curio.builtin/note",
        "curio.builtin/not-a-template",
    ])
    def test_nothing_for_every_other_node(self, tmp_curio, node_type):
        from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_directory("guest", BUILTIN_PACKAGE)
        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _archive("ai.test.plain"))
        assert modules_for_node("guest", node_type) is None

    @pytest.mark.parametrize("node_type", [
        "curio.builtin/python-computation",
        "curio.builtin/python-computation@1",
        "PYTHON_COMPUTATION",
        "curio.builtin/data-loading",
        "curio.builtin/data-export",
        "curio.builtin/data-summary",
        "curio.builtin/spatial-join",
        "curio.builtin/spatial-join@1",
        "curio.builtin/edit-features",
    ])
    def test_a_built_in_python_node_gets_the_built_in_packages_module(self, tmp_curio, node_type):
        """The Spatial Join's code imports ``spatial_join`` from the built-in
        package, and every built-in Python node can: a run of one is handed the
        package's ``sources/`` folder and its one module."""
        from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_directory("guest", BUILTIN_PACKAGE)
        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        assert modules_for_node("guest", node_type) == {
            "root": str(package_dir("guest", "curio.builtin@1") / "sources"),
            "names": ["spatial_join"],
        }

    def test_a_package_node_is_not_handed_the_built_in_packages_module(self, tmp_curio):
        """Only the built-in package's own Python nodes get its module: a
        package's node gets its own package's, as before."""
        from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_directory("guest", BUILTIN_PACKAGE)
        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        assert modules_for_node("guest", "ai.test.heights/caller") == {
            "root": str(package_dir("guest", "ai.test.heights@1") / "sources"),
            "names": ["building_height"],
        }

    def test_the_module_index_names_the_built_in_module_with_its_python_templates(self, tmp_curio):
        """The agents' grounding gate reads every module by name with the
        templates whose nodes import it (``module_index``): ``spatial_join``
        is the built-in package's, imported by its Python code templates."""
        from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
        from utk_curio.backend.app.packages.service import module_index

        install_package_from_directory("guest", BUILTIN_PACKAGE)
        entry = module_index("guest")["spatial_join"]
        assert (entry["package"], entry["added"]) == ("curio.builtin@1", True)
        assert sorted(t["id"] for t in entry["templates"]) == [
            "curio.builtin/data-export", "curio.builtin/data-loading", "curio.builtin/data-summary",
            "curio.builtin/edit-features", "curio.builtin/python-computation", "curio.builtin/spatial-join",
        ]

    def test_nothing_without_an_account(self, tmp_curio):
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        assert modules_for_node(None, "ai.test.heights/caller") is None

    def test_with_two_majors_the_dataflows_pin_wins_else_the_highest(self, tmp_curio, monkeypatch):
        from utk_curio.backend.app.packages.application import project_packages
        from utk_curio.backend.app.packages.service import modules_for_node

        for major in (1, 2):
            install_package_from_archive("guest", _archive("ai.test.heights", major=major, modules=HEIGHTS))
        monkeypatch.setattr(
            project_packages, "_lockfile_or_empty",
            lambda user_key, project_id: {"ai.test.heights@1"} if project_id == "pinned" else set(),
        )
        pinned = modules_for_node("guest", "ai.test.heights/caller", "pinned")
        assert pinned["root"] == str(package_dir("guest", "ai.test.heights@1") / "sources")
        unpinned = modules_for_node("guest", "ai.test.heights/caller", "other")
        assert unpinned["root"] == str(package_dir("guest", "ai.test.heights@2") / "sources")


# ---------------------------------------------------------------------------
# A package that depends on another hands its nodes that package's modules
# (step 21: a node made from a function in a read-only package's module)
# ---------------------------------------------------------------------------

LABELS = {"height_labels.py": "def label(value):\n    return f'{value} m'\n"}


def _dependent_archive(package_id: str, depends_on: dict, *, major: int = 1, modules=None) -> bytes:
    """A package whose manifest names *depends_on* in ``dependencies.packages``."""
    manifest = _manifest(package_id, major)
    manifest["dependencies"]["packages"] = depends_on
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("sources/caller.py", "return 1\n")
        for relative, text in (modules or {}).items():
            zf.writestr(f"sources/{relative}", text)
    return buf.getvalue()


def _sources_of(dir_name: str, *names: str) -> dict:
    return {"root": str(package_dir("guest", dir_name) / "sources"), "names": list(names)}


class TestADependentPackagesNodeGetsTheModulesItDependsOn:
    def test_a_package_without_modules_of_its_own_gets_its_dependencys(self, tmp_curio):
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive("ai.test.nodes", {"ai.test.heights@1": "*"}))
        assert modules_for_node("guest", "ai.test.nodes/caller") == _sources_of("ai.test.heights@1", "building_height")

    def test_its_own_modules_come_first(self, tmp_curio):
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.nodes", {"ai.test.heights": "^1.0.0"}, modules=LABELS,
        ))
        assert modules_for_node("guest", "ai.test.nodes/caller") == [
            _sources_of("ai.test.nodes@1", "height_labels"),
            _sources_of("ai.test.heights@1", "building_height"),
        ]

    def test_and_those_its_dependencies_depend_on(self, tmp_curio):
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.heights@1": "*"}, modules=LABELS,
        ))
        install_package_from_archive("guest", _dependent_archive("ai.test.nodes", {"ai.test.labels@1": "*"}))
        assert modules_for_node("guest", "ai.test.nodes/caller") == [
            _sources_of("ai.test.labels@1", "height_labels"),
            _sources_of("ai.test.heights@1", "building_height"),
        ]

    def test_but_the_header_lists_only_the_modules_of_the_packages_its_package_names(self, tmp_curio):
        """What the header above a node's code lists, and an agent writing it
        reads, stops at the packages the node's package names (owner, 11-22):
        a run is handed the modules of the packages those name in turn, the
        header none of them."""
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.heights@1": "*"}, modules=LABELS,
        ))
        install_package_from_archive("guest", _dependent_archive("ai.test.nodes", {"ai.test.labels@1": "*"}))
        listed = modules_for_node("guest", "ai.test.nodes/caller", direct_only=True)
        assert listed == _sources_of("ai.test.labels@1", "height_labels"), listed

    @pytest.mark.parametrize("depends_on", [
        {"ai.test.absent@1": "*"},
        {"ai.test.heights@3": "*"},
        # Two majors installed: a bare id names neither, as the resolver refuses it.
        {"ai.test.heights": "*"},
    ])
    def test_nothing_from_a_dependency_it_cannot_name(self, tmp_curio, depends_on):
        from utk_curio.backend.app.packages.service import modules_for_node

        for major in (1, 2):
            install_package_from_archive("guest", _archive("ai.test.heights", major=major, modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive("ai.test.nodes", depends_on))
        assert modules_for_node("guest", "ai.test.nodes/caller") is None

    def test_a_node_of_the_package_it_depends_on_gets_only_its_own(self, tmp_curio):
        from utk_curio.backend.app.packages.service import modules_for_node

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.nodes", {"ai.test.heights@1": "*"}, modules=LABELS,
        ))
        assert modules_for_node("guest", "ai.test.heights/caller") == _sources_of("ai.test.heights@1", "building_height")

    def test_saving_into_it_does_not_declare_the_dependencys_modules_as_libraries(self, tmp_curio):
        from utk_curio.backend.app.packages.application.factory_install import install_draft

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        manifest = _manifest("ai.test.nodes")
        manifest["dependencies"]["packages"] = {"ai.test.heights@1": "*"}
        built, _ = install_draft("guest", {
            "manifest": manifest,
            "sources": {"caller": {"filename": "caller.py", "code": (
                "import numpy\n"
                "from building_height.convert_to_raster import convert_raster\n"
                "return convert_raster(numpy.int64(21))\n"
            )}},
        }, replace=False)
        assert "numpy" in built.manifest.python_deps
        assert "building_height" not in built.manifest.python_deps
        assert built.manifest.package_deps == {"ai.test.heights@1": "*"}

    def test_the_package_builder_leaves_the_dependencys_modules_out_too(self):
        from utk_curio.backend.app.packages.builder.deps import merge_declared_and_detected

        request = TestAPackageDraftLeavesTheOwnModulesOut._request({
            "sources/caller.py": "import numpy\nfrom building_height.convert import convert\nreturn convert(input_0)\n",
        })
        python, _js, _findings = merge_declared_and_detected(request, (), frozenset({"building_height"}))
        assert sorted(python) == ["numpy"]


# ---------------------------------------------------------------------------
# Save into a package: its own modules are not PyPI dependencies
# ---------------------------------------------------------------------------

def test_saving_into_a_package_does_not_declare_its_modules_as_libraries(tmp_curio):
    from utk_curio.backend.app.packages.builder.factory import build_package_archive

    # A folder of modules without __init__.py is a namespace package.
    modules = {k: v for k, v in HEIGHTS.items() if not k.endswith("__init__.py")}
    install_package_from_archive("guest", _archive("ai.test.heights", modules=modules))
    draft = {
        "manifest": _manifest("ai.test.heights"),
        "sources": {"caller": {"filename": "caller.py", "code": (
            "import numpy\n"
            "from building_height.convert_to_raster import convert_raster\n"
            "return convert_raster(numpy.int64(21))\n"
        )}},
    }
    built = build_package_archive(draft, onto=package_dir("guest", "ai.test.heights@1"))
    assert "numpy" in built.manifest.python_deps
    assert "building_height" not in built.manifest.python_deps
    with zipfile.ZipFile(io.BytesIO(built.archive)) as zf:
        assert "sources/building_height/convert_to_raster.py" in zf.namelist()


def test_a_node_named_like_a_module_of_the_package_leaves_the_module_there(tmp_curio):
    """The package's nodes import it. Saved again, the node keeps the file it got."""
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.service import modules_for_node

    module = "def labels():\n    return ['oak']\n"
    install_package_from_archive("guest", _archive("ai.test.trees", modules={"labels.py": module}))
    for code in ("from labels import labels\nreturn len(labels())\n", "return 2\n"):
        built, _ = install_draft("guest", {
            "manifest": _manifest("ai.test.trees", templates=("caller", "labels")),
            "sources": {
                "caller": {"filename": "caller.py", "code": ""},
                "labels": {"filename": "labels.py", "code": code},
            },
            "saved": "labels",
        }, replace=True)
        sources = package_dir("guest", "ai.test.trees@1") / "sources"
        assert {path.name: path.read_text(encoding="utf-8") for path in sources.iterdir()} == {
            "caller.py": "return 1\n", "labels.py": module, "labels-2.py": code,
        }
        assert {t.template_id: t.source for t in built.manifest.templates} == {
            "caller": "sources/caller.py", "labels": "sources/labels-2.py",
        }
        assert built.manifest.python_deps == {}
        assert modules_for_node("guest", "ai.test.trees/caller") == _sources_of("ai.test.trees@1", "labels")


# ---------------------------------------------------------------------------
# Save as package node: a copy keeps the functions its code calls
# ---------------------------------------------------------------------------

#: The package the copies of these tests are saved into.
COPIES = "ai.test.copies"


def _add_shipped(*dir_names: str) -> None:
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    for dir_name in dir_names:
        install_package_from_directory("guest", BUILTIN_PACKAGE.parent / dir_name)


def _copy_of(dir_name: str, template_id: str, *, needs=None) -> dict:
    """What the page sends for a node of the shipped package *dir_name* saved
    into ``COPIES`` (the frontend's ``buildSaveAsInstallDraft``): its template,
    its code, and the package it is of. ``COPIES`` depends on *needs*
    already."""
    package = BUILTIN_PACKAGE.parent / dir_name
    shipped = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    template = next(t for t in shipped["templates"] if t["id"] == template_id)
    source = package / template["source"]
    return {
        "manifest": {
            **_manifest(COPIES), "templates": [template],
            "dependencies": {"packages": needs or {}, "python": {}, "js": {}},
        },
        "sources": {template_id: {"filename": source.name, "code": source.read_text(encoding="utf-8")}},
        "savedFrom": dir_name,
    }


def _saved_into(package_id: str, code: str, saved_from: str) -> dict:
    """The draft of a node of *saved_from* whose code is *code*, saved into
    the installed *package_id* over its one node."""
    return {
        "manifest": _manifest(package_id),
        "sources": {"caller": {"filename": "caller.py", "code": code}},
        "savedFrom": saved_from,
    }


class TestACopyKeepsTheFunctionsItsCodeCalls:
    def test_a_spatial_join_depends_on_its_package_and_is_handed_its_function(self, tmp_curio):
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.backend.app.packages.service import modules_for_node

        _add_shipped("curio.builtin@1")
        built, _ = install_draft("guest", _copy_of("curio.builtin@1", "spatial-join"), replace=False)
        assert built.manifest.package_deps == {"curio.builtin@1": "*"}
        # Its function's module is that package's, not a library to install.
        assert built.manifest.python_deps == {}
        assert modules_for_node("guest", f"{COPIES}/spatial-join") == _sources_of("curio.builtin@1", "spatial_join")

    def test_and_it_runs(self, tmp_curio, monkeypatch):
        from utk_curio.backend.app.execution import runner
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.sandbox.app.worker import _worker_init, execute_code
        from utk_curio.sandbox.util.db import init_db, release_connection
        from utk_curio.sandbox.util.package_modules import shape
        from utk_curio.sandbox.util.parsers import load_from_duckdb

        monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_curio / ".curio" / "data"))
        release_connection()
        init_db()
        try:
            _add_shipped("curio.builtin@1")
            draft = _copy_of("curio.builtin@1", "spatial-join")
            install_draft("guest", draft, replace=False)
            _worker_init()

            def exec_fn(endpoint, payload):
                assert endpoint == "/exec"
                return execute_code(
                    payload["code"], payload["file_path"], payload["nodeType"], payload["dataType"],
                    save_dataset=False, package_modules=shape(payload.get("package_modules")),
                    input_slots=payload.get("input_slots"),
                )

            (template,), node_type = draft["manifest"]["templates"], f"{COPIES}/spatial-join"
            values = {"operation": "within", "output": "counts"}
            python = "curio.builtin/python-computation"
            frame = "import geopandas as gpd\nfrom shapely.geometry import Point, box\nreturn gpd.GeoDataFrame({}, crs='EPSG:3857')\n"
            spec = {"dataflow": {
                "nodes": [
                    {"id": "stops", "type": python, "content": frame.format(
                        "{'stop': [1, 2, 3]}, geometry=[Point(1, 1), Point(2, 2), Point(9, 9)]")},
                    {"id": "zones", "type": python, "content": frame.format(
                        "{'zone': ['near', 'far']}, geometry=[box(0, 0, 5, 5), box(20, 20, 25, 25)]")},
                    {"id": "join", "type": node_type, "content": draft["sources"]["spatial-join"]["code"],
                     "metadata": {"widgets": [{**w, "value": values[w["name"]]} for w in template["widgets"]]}},
                ],
                "edges": [
                    {"id": "e0", "source": "stops", "target": "join", "sourceHandle": "out", "targetHandle": "in"},
                    {"id": "e1", "source": "zones", "target": "join", "sourceHandle": "out", "targetHandle": "in_1"},
                ],
            }}
            roster = {
                python: {"executable": True, "engine": "python"},
                node_type: {"executable": True, "engine": "python", "hasWidgets": True},
            }
            report = runner.run_through_node("guest", "p-copy", spec, "join", exec_fn=exec_fn, templates=roster)
            assert report["ok"] is True, report
            joined = load_from_duckdb(report["nodes"]["join"]["output"]["path"])
            assert dict(zip(joined["zone"], joined["point_count"])) == {"near": 2, "far": 0}
        finally:
            release_connection()

    def test_a_node_that_calls_no_function_of_its_package_depends_on_none(self, tmp_curio):
        from utk_curio.backend.app.packages.application.factory_install import install_draft

        _add_shipped("curio.builtin@1")
        built, _ = install_draft("guest", _copy_of("curio.builtin@1", "data-summary"), replace=False)
        assert built.manifest.package_deps == {}

    def test_a_function_its_package_has_from_another_comes_from_that_one(self, tmp_curio):
        """Mosaic Rasters calls ``scout_rasters``, which Media has from
        Rasterization: the copy needs nothing of Media."""
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.backend.app.packages.service import modules_for_node

        _add_shipped("curio.rasterization@1", "curio.media@1")
        built, _ = install_draft("guest", _copy_of("curio.media@1", "mosaic-rasters"), replace=False)
        assert built.manifest.package_deps == {"curio.rasterization@1": "*"}
        assert built.manifest.python_deps == {}
        assert modules_for_node("guest", f"{COPIES}/mosaic-rasters", direct_only=True) == _sources_of(
            "curio.rasterization@1", "scout_rasters",
        )

    def test_a_package_that_has_the_function_already_gains_no_other(self, tmp_curio):
        from utk_curio.backend.app.packages.application.factory_install import install_draft

        _add_shipped("curio.rasterization@1", "curio.media@1")
        needs = {"curio.rasterization@1": "*"}
        built, _ = install_draft("guest", _copy_of("curio.media@1", "mosaic-rasters", needs=needs), replace=False)
        assert built.manifest.package_deps == needs

    def test_a_node_saved_again_brings_its_packages_declarations_up_to_date(self, tmp_curio):
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

        _add_shipped("curio.builtin@1")
        install_draft("guest", _copy_of("curio.builtin@1", "spatial-join"), replace=False)
        copies = package_dir("guest", f"{COPIES}@1")
        manifest = json.loads((copies / "manifest.json").read_text(encoding="utf-8"))
        manifest["dependencies"] = {"packages": {}, "python": {"numpy": "*", "spatial_join": "*"}, "js": {}}
        (copies / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        assert load_package_manifest(copies).python_deps == {"numpy": "*", "spatial_join": "*"}

        built, _ = install_draft("guest", _copy_of("curio.builtin@1", "spatial-join"), replace=True)
        assert built.manifest.python_deps == {"numpy": "*"}
        assert built.manifest.package_deps == {"curio.builtin@1": "*"}

    def test_a_package_its_own_needs_is_refused_and_stays_as_it_was(self, tmp_curio):
        """Neither package could be added before the other."""
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.heights@1": "*"}, modules=LABELS,
        ))
        draft = _saved_into("ai.test.heights", "from height_labels import label\nreturn label(1)\n", "ai.test.labels@1")
        with pytest.raises(PackageServiceError) as refused:
            install_draft("guest", draft, replace=True)
        assert str(refused.value) == (
            "This node calls functions of ai.test.labels, which needs ai.test.heights, so it cannot be "
            "saved into ai.test.heights. Save it into a new package."
        )
        kept = package_dir("guest", "ai.test.heights@1")
        assert (kept / "sources" / "caller.py").read_text(encoding="utf-8") == "return 1\n"
        assert load_package_manifest(kept).package_deps == {}

    def test_and_refused_a_node_made_from_one_of_its_functions(self, tmp_curio):
        """New node from a Python function names the function's package itself,
        and says of no node that it was saved from it: main took it, and with
        two packages that need each other the Add review refused every later
        add."""
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.heights@1": "*"}, modules=LABELS,
        ))
        draft = _saved_into("ai.test.heights", "from height_labels import label\n\nreturn label(1)\n", "")
        del draft["savedFrom"]
        draft["manifest"]["dependencies"]["packages"] = {"ai.test.labels@1": "*"}
        with pytest.raises(PackageServiceError) as refused:
            install_draft("guest", draft, replace=True)
        assert str(refused.value) == (
            "This node calls functions of ai.test.labels, which needs ai.test.heights, so it cannot be "
            "saved into ai.test.heights. Save it into a new package."
        )
        assert load_package_manifest(package_dir("guest", "ai.test.heights@1")).package_deps == {}

    def test_and_refused_when_a_package_of_the_catalog_between_the_two_needs_it(self, tmp_curio, tmp_path, monkeypatch):
        """The account lacks that package, and the save would bring it."""
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError

        catalog = tmp_path / "catalog"
        between = _dependent_archive("ai.test.between", {"ai.test.heights@1": "*"})
        with zipfile.ZipFile(io.BytesIO(between)) as archive:
            archive.extractall(catalog / "ai.test.between@1")
        monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(catalog))
        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.between@1": "*"}, modules=LABELS,
        ))
        draft = _saved_into("ai.test.heights", "from height_labels import label\nreturn label(1)\n", "ai.test.labels@1")
        with pytest.raises(PackageServiceError, match="which needs ai.test.heights, so it cannot be saved into"):
            install_draft("guest", draft, replace=True)

    def test_one_that_needs_it_already_still_takes_a_node(self, tmp_curio):
        """The save adds no need, so it is not what stands in the way."""
        from utk_curio.backend.app.packages.application.factory_install import install_draft

        needs = {"ai.test.labels@1": "*"}
        install_package_from_archive("guest", _dependent_archive("ai.test.heights", needs, modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.heights@1": "*"}, modules=LABELS,
        ))
        code = "from height_labels import label\nreturn label(2)\n"
        draft = _saved_into("ai.test.heights", code, "ai.test.labels@1")
        draft["manifest"]["dependencies"]["packages"] = needs
        built, _ = install_draft("guest", draft, replace=True)
        assert built.manifest.package_deps == needs
        kept = package_dir("guest", "ai.test.heights@1")
        assert (kept / "sources" / "caller.py").read_text(encoding="utf-8") == code

    def test_but_takes_a_node_that_calls_only_its_functions(self, tmp_curio):
        from utk_curio.backend.app.packages.application.factory_install import install_draft

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.heights@1": "*"}, modules=LABELS,
        ))
        code = "from building_height.convert_to_raster import convert_raster\nreturn convert_raster(1)\n"
        built, _ = install_draft("guest", _saved_into("ai.test.heights", code, "ai.test.labels@1"), replace=True)
        assert (built.manifest.package_deps, built.manifest.python_deps) == ({}, {})

    def test_and_one_that_calls_only_a_third_packages(self, tmp_curio):
        """What the node's own package needs beside it does not count."""
        from utk_curio.backend.app.packages.application.factory_install import install_draft

        install_package_from_archive("guest", _archive("ai.test.heights", modules=HEIGHTS))
        install_package_from_archive("guest", _archive("ai.test.plain"))
        install_package_from_archive("guest", _dependent_archive(
            "ai.test.labels", {"ai.test.heights@1": "*", "ai.test.plain@1": "*"}, modules=LABELS,
        ))
        code = "from building_height.convert_to_raster import convert_raster\nreturn convert_raster(1)\n"
        built, _ = install_draft("guest", _saved_into("ai.test.plain", code, "ai.test.labels@1"), replace=True)
        assert built.manifest.package_deps == {"ai.test.heights@1": "*"}

    def test_a_copy_of_a_models_node_finds_them_without_that_model(self, tmp_curio):
        """Image Segmentation calls ``semantic_segmentation``, which each of its
        models has from the Segmentation package: the copy, a model package of
        its own, needs that package and not the model it came from."""
        from utk_curio.backend.app.packages.application.factory_install import install_draft
        from utk_curio.backend.app.packages.application.store_install import remove_package
        from utk_curio.backend.app.packages.service import modules_for_node

        _add_shipped("curio.segmentation@1", "model.curio.ddrnet23-slim@1")
        built, _ = install_draft("guest", _copy_of("model.curio.ddrnet23-slim@1", "image-segmentation"), replace=False)
        assert (built.manifest.kind, built.manifest.package_deps) == ("model", {"curio.segmentation@1": "*"})
        remove_package("guest", "model.curio.ddrnet23-slim@1")
        assert modules_for_node("guest", f"{COPIES}/image-segmentation") == _sources_of(
            "curio.segmentation@1", "semantic_segmentation",
        )

    @pytest.mark.parametrize("saved_from", ["ai.test.absent@1", "curio.builtin@7", "no package", ["curio.builtin@1"], None])
    def test_a_package_the_account_does_not_hold_is_not_named(self, tmp_curio, saved_from):
        from utk_curio.backend.app.packages.application.factory_install import install_draft

        _add_shipped("curio.builtin@1")
        draft = {**_copy_of("curio.builtin@1", "spatial-join"), "savedFrom": saved_from}
        built, _ = install_draft("guest", draft, replace=False)
        assert built.manifest.package_deps == {}

    def test_an_exported_copy_names_its_package_too(self, tmp_curio):
        from utk_curio.backend.app.packages.application.factory_install import build_draft_for_download

        _add_shipped("curio.builtin@1")
        built, cleanup = build_draft_for_download("guest", _copy_of("curio.builtin@1", "spatial-join"))
        try:
            with zipfile.ZipFile(built.path) as zf:
                exported = json.loads(zf.read("manifest.json"))
        finally:
            cleanup()
        assert exported["dependencies"] == {"packages": {"curio.builtin@1": "*"}, "python": {}, "js": {}}


class TestAPackageDraftLeavesTheOwnModulesOut:
    """An agent's package draft has every file it carries scanned. An import of
    the package's own module is no PyPI dependency there either: an install
    would otherwise fetch whatever PyPI package has that name."""

    @staticmethod
    def _request(files):
        from utk_curio.backend.app.packages.builder.models import parse_build_request

        return parse_build_request({
            "mode": "create",
            "target": "ai.test.heights@1",
            "manifest": {
                "id": "ai.test.heights", "compatibility": {"major": 1},
                "templates": [{"id": "caller", "source": "sources/caller.py"}],
            },
            "files": {path: {"text": text} for path, text in files.items()},
        })

    def test_a_module_the_draft_ships_is_not_a_dependency(self):
        from utk_curio.backend.app.packages.builder.deps import merge_declared_and_detected

        request = self._request({
            "sources/caller.py": "import numpy\nfrom scripts.convert import convert\nreturn convert(input_0)\n",
            "sources/scripts/convert.py": "import shapely\nimport scripts.scale\nfrom .scale import FACTOR\n",
            "sources/scripts/scale.py": "FACTOR = 2\n",
        })
        python, _js, findings = merge_declared_and_detected(request)
        assert sorted(python) == ["numpy", "shapely"]
        assert [f.message for f in findings if "scripts" in f.message] == []

    def test_a_module_the_extended_package_keeps_is_not_a_dependency(self):
        from utk_curio.backend.app.packages.builder.deps import merge_declared_and_detected

        request = self._request({"sources/caller.py": "from scripts.convert import convert\nreturn convert(input_0)\n"})
        python, _js, _findings = merge_declared_and_detected(request, ("sources/scripts/convert.py",))
        assert python == {}


# ---------------------------------------------------------------------------
# The shipped catalog keeps the rule the installer enforces
# ---------------------------------------------------------------------------

def test_no_two_shipped_packages_ship_a_module_of_the_same_name():
    """The seeder copies shipped packages without going through the installer,
    so the catalog itself has to keep the one-name rule. The committed catalog,
    named directly, as ``test_shipped_catalog.py`` names it."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.python_modules import module_names

    catalog = Path(__file__).resolve().parents[4] / "packages"
    owners: dict[str, str] = {}
    shipped = sorted(p for p in catalog.glob("*@*") if (p / "manifest.json").is_file())
    assert shipped, f"no packages under {catalog}; this test would be vacuous"
    for package in shipped:
        package_id = package.name.rsplit("@", 1)[0]
        for name in module_names(package, load_package_manifest(package)):
            owner = owners.setdefault(name, package_id)
            assert owner == package_id, f"{package.name} and {owner} both ship the module {name!r}"

"""Every committed package under ``packages/`` must load and serialize.

``test_builtin_package.py`` covers ``curio.builtin@1`` specifically. This walks
the whole shipped catalog, so a new entry is exercised the moment it is
committed rather than whenever someone remembers to add a test:
``curio.weather@1`` landed with no coverage at all.

The catalog is baked into the deploy image, so a manifest that fails to load
here is a package that silently vanishes from every user's Browse tab.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from utk_curio.backend.app.execution.code_references import references_as_names
from utk_curio.backend.app.packages.application.python_modules import dependency_module_names
from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
from utk_curio.backend.app.packages.domain.dependency_scanner import scan_python_imports
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.python_modules import module_names
from utk_curio.backend.app.packages.domain.versions import merge_python_deps
from utk_curio.backend.app.packages.schemas.responses import package_payload

# The COMMITTED catalog, named directly rather than through
# ``catalog_root()``: these assertions are about what the repository ships,
# and the runtime root is relocatable (``CURIO_PACKAGES_ROOT``) so a test
# session gets its own copy to publish into.
REAL_CATALOG = Path(__file__).resolve().parents[4] / "packages"
CATALOG = REAL_CATALOG
PACKAGE_DIRS = sorted(p for p in CATALOG.glob("*@*") if (p / "manifest.json").is_file())
IDS = [p.name for p in PACKAGE_DIRS]


def test_the_catalog_is_not_empty():
    # Guards the walk itself: a bad glob would turn every test below into a
    # vacuous pass.
    assert PACKAGE_DIRS, f"no packages discovered under {CATALOG}"


@pytest.mark.parametrize("package_root", PACKAGE_DIRS, ids=IDS)
def test_manifest_loads(package_root: Path):
    assert load_package_manifest(package_root) is not None


@pytest.mark.parametrize("package_root", PACKAGE_DIRS, ids=IDS)
def test_manifest_serializes_to_a_catalog_payload(package_root: Path):
    """A package adds a node to the palette, or it is modules alone, which
    the nodes of a shipped package that names it in ``dependencies.packages``
    import, as Segmentation's are DDRNet23-Slim's. One that does neither adds
    nothing; a model package always defines the node that runs its model."""
    manifest = load_package_manifest(package_root)
    payload = package_payload(manifest)
    assert payload["dirName"] == package_root.name
    if payload["templates"]:
        return
    assert manifest.kind != "model", "a model package defines the node that runs its model"
    assert module_names(package_root, manifest), "a package with no templates and no modules adds nothing"
    dependents = [other.name for other in PACKAGE_DIRS if package_root.name in _raw_package_deps(other)]
    assert dependents, (
        "a package of modules alone that no shipped package names in dependencies.packages adds nothing"
    )
    assert all(load_package_manifest(CATALOG / name).templates for name in dependents), dependents


@pytest.mark.parametrize("package_root", PACKAGE_DIRS, ids=IDS)
def test_the_listing_says_all_a_template_declares(package_root: Path):
    """The canvas draws a node, and Save as package node writes its copy, from
    what the listing says of its template: a key left out is missing from
    both. The one left out is what a dataflow is filed under, which the
    server alone reads."""
    raw = json.loads((package_root / "manifest.json").read_text(encoding="utf-8"))
    listed = {row["templateId"]: row for row in package_payload(load_package_manifest(package_root))["templates"]}
    for template in raw["templates"]:
        declared = {key: value for key, value in template.items() if key not in ("id", "dataflowCategories")}
        assert {key: listed[template["id"]].get(key) for key in declared} == declared, template["id"]


@pytest.mark.parametrize("package_root", PACKAGE_DIRS, ids=IDS)
def test_dir_name_matches_the_declared_id_and_major(package_root: Path):
    raw = json.loads((package_root / "manifest.json").read_text(encoding="utf-8"))
    expected = f"{raw['id']}@{raw['compatibility']['major']}"
    assert package_root.name == expected


@pytest.mark.parametrize("package_root", PACKAGE_DIRS, ids=IDS)
def test_declared_sources_and_behavior_bundle_exist(package_root: Path):
    """A template's ``source`` and the package's ``behaviorScript`` are paths.

    A missing bundle is the failure mode AUTHORING-NODES.md calls out: the node
    renders as an empty code editor with only a console warning.
    """
    raw = json.loads((package_root / "manifest.json").read_text(encoding="utf-8"))

    bundle = raw.get("behaviorScript")
    if bundle:
        assert (package_root / bundle).is_file(), f"missing behaviorScript {bundle}"

    for template in raw["templates"]:
        source = template.get("source")
        if source:
            assert (package_root / source).is_file(), (
                f"template {template['id']} declares a missing source {source}"
            )

# ---------------------------------------------------------------------------
# Co-installability with the mandatory built-in package (#154)
# ---------------------------------------------------------------------------
#
# ``curio.builtin@1`` is force-reseeded for every user and refuses to uninstall,
# so it is present in every ``/resolve`` probe. A shipped package whose Python
# ranges do not intersect builtin's is therefore not "conflicting", it is
# *uninstallable* - and the install dialog's only advice ("uninstall one of the
# conflicting packages") cannot be followed.
#
# ``ai.utk.uhvi@1`` shipped that way: ``geopandas ^0.14`` against builtin's
# ``>=1.1.3``. Generalized here so the next package with a stray upper bound
# fails in CI instead of in a user's install dialog.

BUILTIN_DIR = "curio.builtin@1"


def _raw_python_deps(package_root: Path) -> dict[str, str]:
    raw = json.loads((package_root / "manifest.json").read_text(encoding="utf-8"))
    return (raw.get("dependencies") or {}).get("python") or {}


def _raw_package_deps(package_root: Path) -> dict[str, str]:
    raw = json.loads((package_root / "manifest.json").read_text(encoding="utf-8"))
    return (raw.get("dependencies") or {}).get("packages") or {}


@pytest.mark.parametrize(
    "package_root",
    [p for p in PACKAGE_DIRS if p.name != BUILTIN_DIR],
    ids=[p.name for p in PACKAGE_DIRS if p.name != BUILTIN_DIR],
)
def test_python_deps_are_co_installable_with_the_builtin_package(package_root: Path):
    builtin = CATALOG / BUILTIN_DIR
    assert builtin.is_dir(), f"{BUILTIN_DIR} missing from {CATALOG}"

    _, conflicts = merge_python_deps([
        (BUILTIN_DIR, _raw_python_deps(builtin)),
        (package_root.name, _raw_python_deps(package_root)),
    ])
    assert not conflicts, (
        f"{package_root.name} cannot be installed alongside {BUILTIN_DIR}: "
        + ", ".join(
            c.package + " (" + " vs ".join(r for _, r in c.ranges) + ")"
            for c in conflicts
        )
        + ". Relax this package's range - the built-in package is mandatory and "
        "read-only, so the user has no way to resolve this themselves."
    )


def test_the_whole_shipped_catalog_resolves_together():
    """Not just pairwise: installing everything at once must also resolve.

    Two packages can each be fine against builtin and still disagree with each
    other (uhvi's rasterio floor vs curio.weather's, for instance).
    """
    _, conflicts = merge_python_deps(
        [(p.name, _raw_python_deps(p)) for p in PACKAGE_DIRS]
    )
    assert not conflicts, (
        "the shipped catalog cannot be fully installed: "
        + ", ".join(c.package for c in conflicts)
    )


def test_each_shipped_dataflow_lists_the_packages_its_packages_need():
    """Adding a package to a dataflow adds the packages it names in
    ``dependencies.packages`` to its lockfile too
    (``project_packages.install_to_project``), and a dataflow keeps the
    packages its lockfile lists: each shipped dataflow lists every package a
    package it lists needs, such as Rasterization beside Media or Deep Umbra,
    Media beside SAM 3, and Segmentation beside DDRNet23-Slim."""
    needs = {p.name: sorted(_raw_package_deps(p)) for p in PACKAGE_DIRS}
    assert needs["curio.media@1"] == needs["model.scout.deep-umbra@1"] == ["curio.rasterization@1"], needs
    assert needs["model.curio.sam3@1"] == ["curio.media@1"], needs
    assert needs["model.curio.ddrnet23-slim@1"] == ["curio.segmentation@1"], needs
    examples = CATALOG.parent / "docs" / "examples"
    read, missing = 0, []
    for path in sorted(examples.rglob("*.json")):
        if any(part in path.parts for part in ("prompts", "expected_outputs")):
            continue
        spec = json.loads(path.read_text(encoding="utf-8"))
        dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
        if not isinstance(dataflow, dict):
            continue
        read += 1
        listed = [p for p in dataflow.get("packages") or [] if isinstance(p, str)]
        missing += [
            f"{path.relative_to(examples).as_posix()} lists {package}, which needs {needed}"
            for package in listed for needed in needs.get(package, []) if needed not in listed
        ]
    assert read >= 50, read
    assert missing == [], missing


# ---------------------------------------------------------------------------
# The manifest declares what the sources import
# ---------------------------------------------------------------------------
#
# An agent's package draft and Save into a package scan a package's code for its
# imports (``references_as_names``, then ``scan_python_imports``) and add each
# library the manifest does not declare at ``*``. So a shipped package declares
# every library its sources import, those ``curio.builtin@1`` also declares
# included: ``curio.weather@1`` left ``geopandas`` and ``pandas`` to the
# built-in package, and a Save into it added both unpinned.
#
# Both scans leave out the package's own modules and the modules of the
# packages its ``dependencies.packages`` names, which the account's store
# resolves (``python_modules.dependency_module_names``): Deep Umbra and Media import
# Rasterization's ``scout_rasters`` and name ``curio.rasterization@1``. The check below leaves
# out the same modules through the same function, in a store holding every
# shipped package.

GUEST = "guest"
DEEP_UMBRA_DIR = "model.scout.deep-umbra@1"
RASTERIZATION_DIR = "curio.rasterization@1"
RASTER_MODULE = "scout_rasters"


@pytest.fixture(scope="module")
def shipped_store(tmp_path_factory):
    """A guest store of the module's own holding every shipped package, each
    installed from the catalog as a user installs one
    (``install_package_from_directory``): the store a Save resolves a
    manifest's ``dependencies.packages`` in."""
    root = tmp_path_factory.mktemp("shipped-store")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("CURIO_LAUNCH_CWD", str(root))
        for package_root in PACKAGE_DIRS:
            install_package_from_directory(GUEST, package_root)
        yield GUEST


#: A child that loads the module at its argument by its path, as
#: ``test_segmentation_package``'s session child loads ``semantic_segmentation``
#: from the package's sources.
LOAD_BY_PATH = (
    "import importlib.util, sys\n"
    "spec = importlib.util.spec_from_file_location('probe', sys.argv[1])\n"
    "spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
)


def test_a_child_python_started_with_the_tests_environment_writes_no_bytecode(tmp_path):
    """A child Python a test starts with the tests' environment writes no
    ``__pycache__`` beside a module it loads. In a shipped package's sources
    that folder is an archive member the installer refuses, so
    ``shipped_store`` failed every test of this module that a part ran after
    such a child: main's run 44087383940, unit part 4, refused
    ``sources/__pycache__/semantic_segmentation.cpython-312.pyc`` ("archive
    member has unsafe segment '__pycache__'")."""
    module = tmp_path / "sources" / "probe.py"
    module.parent.mkdir()
    module.write_text("VALUE = 1\n", encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-c", LOAD_BY_PATH, str(module)],
        env=dict(os.environ), capture_output=True, text=True, timeout=120,
    )
    assert run.returncode == 0, f"the child exited {run.returncode}:\n{run.stderr[-2000:]}"
    cache = module.parent / "__pycache__"
    written = sorted(p.name for p in cache.iterdir()) if cache.exists() else []
    assert not written, (
        f"a child Python started with the tests' environment wrote bytecode beside the module it loaded: {written}"
    )


def _libraries_imported_by(source: str, own_modules: frozenset[str]) -> list[str]:
    """The libraries *source* imports, named as the builder names them: its
    module-level imports, scanned as the builder scans them, and the imports
    at the top of each of its functions, through the same scanner."""
    code = references_as_names(source)
    tree = ast.parse(code)
    found = set(scan_python_imports(code, own_modules))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = ast.unparse(ast.Module(body=node.body, type_ignores=[]))
            found.update(scan_python_imports(body, own_modules))
    return sorted(found)


def _undeclared_libraries(package_root: Path, user_key: str) -> dict[str, list[str]]:
    """Each library a ``.py`` file under ``sources/`` imports that is not in
    ``dependencies.python``, with the files that import it. The package's own
    modules are no library, nor are those of the packages its
    ``dependencies.packages`` names, resolved in *user_key*'s store as a Save
    resolves them (``dependency_module_names``)."""
    own_modules = module_names(package_root, load_package_manifest(package_root))
    provided = own_modules | dependency_module_names(user_key, _raw_package_deps(package_root))
    declared = set(_raw_python_deps(package_root))
    undeclared: dict[str, list[str]] = {}
    for source in sorted((package_root / "sources").rglob("*.py")):
        where = source.relative_to(package_root).as_posix()
        for library in _libraries_imported_by(source.read_text(encoding="utf-8"), provided):
            if library not in declared:
                undeclared.setdefault(library, []).append(where)
    return undeclared


@pytest.mark.parametrize("package_root", PACKAGE_DIRS, ids=IDS)
def test_the_manifest_declares_every_library_the_sources_import(package_root: Path, shipped_store: str):
    """Every library a ``.py`` file under ``sources/`` imports, at module level
    or in a function, is in ``dependencies.python`` under the name the scanner
    gives it, the name a Save merges by. The scanner leaves out the standard
    library, Curio's own modules, the package's own modules and the modules of
    the packages it names in ``dependencies.packages``. A source that does not
    parse fails here, since the scanner would read nothing in it."""
    undeclared = _undeclared_libraries(package_root, shipped_store)
    assert not undeclared, (
        f"{package_root.name} imports libraries its manifest does not declare: "
        + "; ".join(f"{library} ({', '.join(files)})" for library, files in sorted(undeclared.items()))
    )


def test_a_module_of_a_package_the_manifest_does_not_name_is_an_undeclared_library(tmp_path, shipped_store):
    """Another package's module is left out only when the manifest names that
    package in ``dependencies.packages``. Deep Umbra's node imports
    Rasterization's ``scout_rasters`` and names ``curio.rasterization@1``. A
    copy of Deep Umbra that does not name Rasterization imports
    ``scout_rasters`` undeclared, though the store holds Rasterization. With
    Rasterization named, a library its sources import that
    ``dependencies.python`` leaves out is still undeclared."""
    assert RASTER_MODULE in dependency_module_names(shipped_store, {RASTERIZATION_DIR: "*"})
    copy = tmp_path / DEEP_UMBRA_DIR
    shutil.copytree(CATALOG / DEEP_UMBRA_DIR, copy, ignore=shutil.ignore_patterns("models"))
    manifest_path = copy / "manifest.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert raw["dependencies"]["packages"] == {RASTERIZATION_DIR: "*"}, raw["dependencies"]
    undeclared = _undeclared_libraries(copy, shipped_store)
    assert undeclared == {}, undeclared

    raw["dependencies"]["packages"] = {}
    manifest_path.write_text(json.dumps(raw), encoding="utf-8")
    undeclared = _undeclared_libraries(copy, shipped_store)
    assert undeclared == {RASTER_MODULE: ["sources/deep_umbra/node_outputs.py"]}, undeclared

    raw["dependencies"]["packages"] = {RASTERIZATION_DIR: "*"}
    del raw["dependencies"]["python"]["pyproj"]
    manifest_path.write_text(json.dumps(raw), encoding="utf-8")
    undeclared = _undeclared_libraries(copy, shipped_store)
    assert undeclared == {"pyproj": ["sources/deep_umbra/node_outputs.py"]}, undeclared


@pytest.mark.parametrize("package_root", PACKAGE_DIRS, ids=IDS)
def test_sources_do_not_read_the_examples_data_directory(package_root: Path):
    """A shipped node template must not depend on ``docs/``.

    ``MANIFEST.in`` ships of ``docs/examples/data/`` only the files the shipped
    dataflows read, so a source that reads another file there works on a repo
    checkout and silently breaks in every pip install. ``curio.weather@1``'s three
    loader templates did exactly that until the Data Catalog migration; they now
    resolve their inputs with ``curio_data_path("<id>")``.

    This is the check that catches migrating an example's nodes but forgetting
    the package whose templates those nodes were copied from.
    """
    offenders = []
    for source in sorted(package_root.glob("sources/*.py")):
        if "docs/examples/data" in source.read_text(encoding="utf-8"):
            offenders.append(source.name)
    assert not offenders, (
        f"{package_root.name}: {offenders} read from docs/examples/data; "
        f'resolve the file through curio_data_path("<id>") instead'
    )


# ---------------------------------------------------------------------------
# ai.utk.uhvi@1 loader defaults (#585)
# ---------------------------------------------------------------------------

UHVI_DIR = CATALOG / "ai.utk.uhvi@1"


def _dataset_widget(source: Path) -> dict:
    """The one dataset widget *source* references (#662).

    The widget lives in the manifest's template ``widgets``; *source* names
    it with one ``[!! name !!]`` reference.
    """
    manifest = json.loads((source.parent.parent / "manifest.json").read_text(encoding="utf-8"))
    rel = f"sources/{source.name}"
    (template,) = [t for t in manifest["templates"] if t.get("source") == rel]
    (widget,) = [w for w in template.get("widgets", []) if w.get("type") == "dataset"]
    refs = re.findall(r"\[!!\s*(\w+)\s*!!\]", source.read_text(encoding="utf-8"))
    assert refs == [widget["name"]], (source.name, refs)
    return widget


def test_uhvi_loaders_read_the_dataset_their_widget_holds_as_the_readme_says():
    """The raster and zones loaders each read the Data Catalog dataset their
    one widget holds, empty until a dataset or a file is dropped on the node,
    so they name no file of their own. The README gives UHVI Loader's code
    and names no file path."""
    raster = _dataset_widget(UHVI_DIR / "sources" / "uhvi-load.py")
    zones = _dataset_widget(UHVI_DIR / "sources" / "uhvi-zones.py")
    assert (raster["default"], zones["default"]) == ("", ""), (raster, zones)

    readme = (UHVI_DIR / "README.md").read_text(encoding="utf-8")
    code = f"return curio_load_data([!! {raster['name']} !!])"
    assert f"`{code}`" in readme, f"README.md does not give UHVI Loader's code, {code}"
    assert not re.search(r"\.(tif|tiff|shp|geojson)\b", readme), "README.md names a file for a loader"

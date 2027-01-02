"""The modules a package ships, handed to the sandbox when one of its nodes runs
(#468), or a node of a package that depends on it (``dependencies.packages``).
The built-in package's modules (``spatial_join``, the Spatial Join's) are
handed to every built-in Python node.

Application layer of the packages package. What counts as a module is
``domain/python_modules.py``; the install-time refusal of a name two packages
ship is ``store_install.refuse_a_module_name_in_use``, which is also why the
modules of a package and of the packages it depends on never share a name.
:func:`module_index` lists every module by name, with the package that ships
it and the nodes a run hands it to, for the agents' grounding gate and for a
failed run's missing module (``missing_import``).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import AbstractSet

from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.domain.package_id import BUILTIN_PACKAGE_ID, PACKAGE_DIR_RE
from utk_curio.backend.app.packages.domain.spec_packages import dir_name_from_node_type
from utk_curio.backend.app.packages.domain.versions import parse_version
from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.repositories import catalog_dir as packages_catalog_dir
from utk_curio.backend.app.packages.repositories import grammars as packages_grammars
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.python_modules import (
    SOURCES_DIR,
    module_names,
)
from utk_curio.backend.app.packages.repositories.store import package_dir
from utk_curio.backend.app.packages.application import (
    package_dependencies as packages_dependencies,
    project_packages as packages_project_packages,
    store_reads as packages_store_reads,
    templates as packages_templates,
)

log = logging.getLogger(__name__)


#: At most this many packages, the node's own and those it depends on, hand
#: their modules to one run.
MAX_MODULE_PACKAGES = 16


def _dataflow_pins(user_key: str, project_id: str | None, majors_by_pkg: dict[str, list[int]]) -> set[str]:
    """The dataflow's lockfile, read only when it can decide something: when
    some package has several majors installed. Read before the store lock is
    taken, since reading it takes that lock."""
    if not project_id or all(len(majors) < 2 for majors in majors_by_pkg.values()):
        return set()
    return packages_project_packages._lockfile_or_empty(user_key, project_id)


def _installed_dir_for(
    node_type: str, package_id: str, majors_by_pkg: dict[str, list[int]], pins: AbstractSet[str],
) -> str | None:
    """The installed ``<packageId>@<major>`` a node of *node_type* comes from.

    A versioned type names its major. An unversioned one, which is how a
    dataflow stores it, takes the only major installed, else the one the
    dataflow's lockfile pins (*pins*, :func:`_dataflow_pins`), else the highest.
    """
    majors = majors_by_pkg.get(package_id) or []
    named = dir_name_from_node_type(node_type)
    if named is not None:
        return named if int(named.rsplit("@", 1)[1]) in majors else None
    return _dir_for_package(package_id, majors_by_pkg, pins)


def _dir_for_package(package_id: str, majors_by_pkg: dict[str, list[int]], pins: AbstractSet[str]) -> str | None:
    """The installed ``<packageId>@<major>`` an unversioned node type of
    *package_id* comes from: the only major installed, else the one the
    dataflow's lockfile pins, else the highest."""
    majors = majors_by_pkg.get(package_id) or []
    if not majors:
        return None
    pinned = packages_dependencies.pinned_major(package_id, pins) if len(majors) > 1 else None
    if pinned is not None:
        return f"{package_id}@{pinned}"
    return f"{package_id}@{max(majors)}"


def _module_sources(
    user_key: str, dir_name: str, manifest, majors_by_pkg: dict[str, list[int]],
    pins: AbstractSet[str] = frozenset(), *, direct_only: bool = False,
) -> list[dict]:
    """The modules of the package at *dir_name* and of every package it
    depends on, transitively: one ``{"root", "names"}`` per package that
    ships any, its own first. With *direct_only*, only those of the packages
    its own manifest names, not the packages those name in turn. Called under
    the store lock."""
    sources: list[dict] = []
    seen = {dir_name}
    queue = [(dir_name, manifest, 0)]
    while queue:
        current, current_manifest, depth = queue.pop(0)
        root = package_dir(user_key, current)
        names = module_names(root, current_manifest)
        if names:
            sources.append({"root": str(root / SOURCES_DIR), "names": sorted(names)})
        if direct_only and depth:
            continue
        for dependency in packages_dependencies.dependency_dirs(current_manifest.package_deps, majors_by_pkg, pins):
            if dependency in seen or len(seen) >= MAX_MODULE_PACKAGES:
                continue
            seen.add(dependency)
            try:
                queue.append((dependency, load_package_manifest(package_dir(user_key, dependency)), depth + 1))
            except ManifestError:
                continue
    return sources


def dependency_modules(user_key: str, package_deps: object) -> dict[str, str]:
    """The modules the packages in *package_deps* (a draft's
    ``dependencies.packages``) and their own dependencies ship, by name, each
    with the installed ``<packageId>@<major>`` that ships it."""
    if not isinstance(package_deps, dict) or not package_deps:
        return {}
    majors_by_pkg = packages_store_reads._installed_majors_by_pkg(user_key)
    modules: dict[str, str] = {}
    with package_seed_lock(user_key, shared=True):
        for dir_name in packages_dependencies.dependency_dirs(package_deps, majors_by_pkg):
            try:
                manifest = load_package_manifest(package_dir(user_key, dir_name))
            except ManifestError:
                continue
            for source in _module_sources(user_key, dir_name, manifest, majors_by_pkg):
                modules.update(dict.fromkeys(source["names"], Path(source["root"]).parent.name))
    return modules


def importable_modules(
    user_key: str, dir_name: str, manifest, majors_by_pkg: dict[str, list[int]],
) -> dict[str, dict[str, str]]:
    """The modules a node of the package at *dir_name* can import, by name:
    the ``<packageId>@<major>`` that ships each and that package's name
    (``{"package", "name"}``), its own and those of the packages it depends
    on (:func:`_module_sources`). Called under the store lock."""
    manifests = {dir_name: manifest}
    modules: dict[str, dict[str, str]] = {}
    for source in _module_sources(user_key, dir_name, manifest, majors_by_pkg):
        shipper = _shipper(Path(source["root"]).parent, manifests)
        for name in source["names"]:
            modules.setdefault(name, {"package": shipper["package"], "name": shipper["name"]})
    return modules


def dependency_module_names(user_key: str, package_deps: object) -> frozenset[str]:
    """The names of :func:`dependency_modules`: a template of the dependent
    package imports them, so nobody installs them with pip."""
    return frozenset(dependency_modules(user_key, package_deps))


def _node_dir_name(user_key: str | None, node_type: object, project_id: str | None) -> str | None:
    """The installed ``<packageId>@<major>`` of *user_key*'s store a node of
    *node_type* comes from, as :func:`modules_for_node` finds it; None for a
    built-in node and for a package the store does not hold."""
    if not user_key or not isinstance(node_type, str):
        return None
    package_id, _, template_id = packages_templates.canonical_template_id(node_type).partition("/")
    if not template_id or package_id == BUILTIN_PACKAGE_ID:
        return None
    majors_by_pkg = packages_store_reads._installed_majors_by_pkg(user_key)
    return _installed_dir_for(node_type, package_id, majors_by_pkg, _dataflow_pins(user_key, project_id, majors_by_pkg))


def _store_of_node(user_key: str | None, node_type: object, project_id: str | None, owners) -> str | None:
    """The store whose copy of its package a node of *node_type* runs with:
    the dataflow owner's (*owners*, ``project_packages.OwnersPackages``) when
    the dataflow uses the package her store holds for the node, else
    *user_key*'s."""
    if owners is None:
        return user_key
    try:
        if owners.uses(_node_dir_name(owners.store_key, node_type, project_id)):
            return owners.store_key
    except Exception as exc:  # noqa: BLE001 - the run's own store still answers
        log.warning("Could not read the packages dataflow %s uses for a run of %s: %s", project_id, node_type, exc)
    return user_key


def package_of_node(user_key: str | None, node_type: object, project_id: str | None = None, *, owners=None) -> dict:
    """``{"package": <id>, "version"}`` of the package whose node a run is of,
    its copy as :func:`modules_for_node` finds it. Empty texts for a built-in
    node, and for a package that cannot be read: this never raises."""
    user_key = _store_of_node(user_key, node_type, project_id, owners)
    try:
        dir_name = _node_dir_name(user_key, node_type, project_id)
        if dir_name is not None:
            with package_seed_lock(user_key, shared=True):
                manifest = load_package_manifest(package_dir(user_key, dir_name))
            return {"package": manifest.package_id, "version": str(manifest.version)}
    except Exception as exc:  # noqa: BLE001 - resolution must never fail the execution
        log.warning("Could not tell the package of %s for a run: %s", node_type, exc)
    return {"package": "", "version": ""}


def package_a_link_lacks(user_key: str | None, node_type: object, owners) -> dict | None:
    """The package a node of *node_type* is of, when the dataflow uses it from
    its owner's store (*owners*, ``project_packages.OwnersPackages``) and a
    run of *user_key*'s, who has the dataflow's link alone, finds no copy of it
    in their own: ``{"package", "kind", "name", "version"}`` (:func:`_shipper`)
    with ``inCatalog``, whether the shared catalog holds it at its major. None
    for any other node."""
    if _node_dir_name(user_key, node_type, None) is not None:
        return None
    dir_name = _node_dir_name(owners.store_key, node_type, owners.project_id)
    if not owners.uses(dir_name):
        return None
    with package_seed_lock(owners.store_key, shared=True):
        package = _shipper(package_dir(owners.store_key, dir_name), {})
    return {**package, "inCatalog": dir_name in packages_dependencies.catalog()}


def modules_for_node(
    user_key: str | None, node_type: object, project_id: str | None = None, *, owners=None,
    direct_only: bool = False,
) -> dict | list | None:
    """What a node of *node_type* may import, for the sandbox.

    ``{"root": <the package's sources folder>, "names": [...]}`` when the
    node's package, in *user_key*'s store, ships modules. A package that
    depends on other packages (``dependencies.packages``) also hands its node
    theirs, and those of the packages they depend on in turn: then each
    package that ships modules is one such source, and there may be a list of
    them, its own first. A built-in node gets the built-in package's modules
    when it holds Python code (:func:`_python_code`), as the Spatial Join's
    code imports ``spatial_join``. ``None`` when there is none. Never raises:
    a node whose modules could not be resolved still runs, and its import
    fails with Python's own message naming the module.

    With *direct_only*, only the modules of the node's own package and of the
    packages it names, not the packages those name in turn: what the header
    above the node's code lists (``function_nodes``), where a run is still
    handed them all.

    With *owners* (``project_packages.OwnersPackages``), the run is one of an
    editor the owner of the dataflow *project_id* invited: a node of a package
    the dataflow uses gets what her own run hands it, from her store, and any
    other node what *user_key*'s store holds for it.
    """
    user_key = _store_of_node(user_key, node_type, project_id, owners)
    if not user_key or not isinstance(node_type, str):
        return None
    package_id, _, template_id = packages_templates.canonical_template_id(node_type).partition("/")
    if not template_id:
        return None
    try:
        majors_by_pkg = packages_store_reads._installed_majors_by_pkg(user_key)
        pins = _dataflow_pins(user_key, project_id, majors_by_pkg)
        dir_name = _installed_dir_for(node_type, package_id, majors_by_pkg, pins)
        if dir_name is None:
            return None
        with package_seed_lock(user_key, shared=True):
            manifest = load_package_manifest(package_dir(user_key, dir_name))
            template = next((t for t in manifest.templates if t.template_id == template_id), None)
            if template is None or (package_id == BUILTIN_PACKAGE_ID and not _python_code(template)):
                return None
            sources = _module_sources(user_key, dir_name, manifest, majors_by_pkg, pins, direct_only=direct_only)
    except Exception as exc:  # noqa: BLE001 - resolution must never fail the execution
        log.warning("Could not resolve the modules of %s for a run: %s", node_type, exc)
        return None
    if not sources:
        return None
    return sources[0] if len(sources) == 1 else sources


def node_template(user_key: str | None, node_type: object, project_id: str | None = None, *, owners=None):
    """The template a node of *node_type* is made from, as the store a run of
    the node reads holds it (:func:`modules_for_node`'s, with *owners* as
    there), a built-in node's too: its ``engine`` says the language of the
    node's code. None when that store holds no such template. Never raises."""
    user_key = _store_of_node(user_key, node_type, project_id, owners)
    if not user_key or not isinstance(node_type, str):
        return None
    package_id, _, template_id = packages_templates.canonical_template_id(node_type).partition("/")
    if not template_id:
        return None
    try:
        majors_by_pkg = packages_store_reads._installed_majors_by_pkg(user_key)
        pins = _dataflow_pins(user_key, project_id, majors_by_pkg)
        dir_name = _installed_dir_for(node_type, package_id, majors_by_pkg, pins)
        if dir_name is None:
            return None
        with package_seed_lock(user_key, shared=True):
            manifest = load_package_manifest(package_dir(user_key, dir_name))
    except Exception as exc:  # noqa: BLE001 - a node whose template cannot be read lists nothing
        log.warning("Could not read the template of %s: %s", node_type, exc)
        return None
    return next((template for template in manifest.templates if template.template_id == template_id), None)


def document_rules_for_node(
    user_key: str | None, node_type: object, project_id: str | None = None, *, owners=None,
) -> dict | None:
    """The rules of the document a node of *node_type* holds, for the sandbox,
    when a function of its package takes it (``domain/grammars.py``): a JSON
    Schema, from the copy of the package :func:`modules_for_node` takes the
    function from, with *owners* as there. None for any other node. Rules that
    cannot be read, which an install refuses, are ``{}``, which every document
    fits: the function still says what it cannot take. Never raises."""
    if packages_templates.canonical_template_id(node_type).startswith(f"{BUILTIN_PACKAGE_ID}/"):
        return None
    user_key = _store_of_node(user_key, node_type, project_id, owners)
    template = node_template(user_key, node_type, project_id)
    if template is None or template.document_run is None:
        return None
    try:
        dir_name = _node_dir_name(user_key, node_type, project_id)
        with package_seed_lock(user_key, shared=True):
            root = package_dir(user_key, dir_name)
            return packages_grammars.rules(root, load_package_manifest(root).grammars[template.grammar_id])
    except Exception as exc:  # noqa: BLE001 - resolution must never fail the execution
        log.warning("Could not read the rules of the document of %s for a run: %s", node_type, exc)
        return {}


def _python_code(template) -> bool:
    """Whether the nodes of *template* hold Python code: the nodes that can import a module."""
    return (
        template.engine == "python"
        and packages_templates.template_content_kind(template) == packages_templates.CONTENT_KIND_CODE
    )


def _python_code_templates(manifest) -> list[dict]:
    """``{"id", "label"}`` of each template of *manifest* whose nodes hold
    Python code (:func:`_python_code`)."""
    return [
        {"id": f"{manifest.package_id}/{template.template_id}", "label": template.label or template.template_id}
        for template in manifest.templates
        if _python_code(template)
    ]


def _shipper(folder: Path, manifests: dict) -> dict:
    """``{"package", "kind", "name", "version"}`` of the package in *folder*,
    which ships modules: its ``<packageId>@<major>``, its kind (``node`` or
    ``model``), the name its catalog lists it by and its version. Its manifest
    is read from *manifests*, by ``<packageId>@<major>``, else from *folder*,
    and kept there."""
    manifest = manifests.get(folder.name)
    if manifest is None:
        try:
            manifest = manifests[folder.name] = load_package_manifest(folder)
        except ManifestError:
            return {"package": folder.name, "kind": "node", "name": folder.name.rsplit("@", 1)[0], "version": None}
    return {"package": folder.name, "kind": manifest.kind, "name": manifest.name, "version": manifest.version}


def _release(dir_name: str, version: object) -> tuple | None:
    """``(major, (major, minor, patch))`` of the copy of a package installed
    as *dir_name* whose manifest says *version*: what orders two copies of
    one package. None when either does not read."""
    try:
        return int(dir_name.rsplit("@", 1)[1]), parse_version(str(version))
    except (IndexError, ValueError):
        return None


def _newer(entry: dict, held) -> bool:
    """Whether the copy of a package that *entry*, a catalog module's,
    names is newer than every copy of that package in *held*, the
    :func:`_release` of each copy a run's stores hold: of the same major at
    a later version, or of a later major. A store copy that does not read
    is older than any."""
    mine = _release(entry["package"], entry["version"])
    known = [release for release in held or () if release is not None]
    return mine is not None and all(mine > release for release in known)


def _store_modules(
    user_key: str, project_id: str | None, majors_by_pkg: dict[str, list[int]],
    only: AbstractSet[str] | None = None, releases: dict[str, list] | None = None,
) -> dict[str, dict]:
    """:func:`module_index` for the packages of *user_key*'s store: each
    package as an unversioned node type finds it, with the modules a run
    hands its nodes (:func:`_module_sources`). With *only*, the packages of
    those ``<packageId>@<major>`` alone. *releases*, when given, gets the
    :func:`_release` of each of those packages, by its id."""
    pins = _dataflow_pins(user_key, project_id, majors_by_pkg)
    index: dict[str, dict] = {}
    with package_seed_lock(user_key, shared=True):
        held = []
        for package_id in sorted(majors_by_pkg):
            dir_name = _dir_for_package(package_id, majors_by_pkg, pins)
            if dir_name is None:
                continue
            if only is not None and dir_name not in only:
                continue
            try:
                held.append((dir_name, load_package_manifest(package_dir(user_key, dir_name))))
            except ManifestError:
                continue
        manifests = dict(held)
        for dir_name, manifest in held:
            if releases is not None:
                releases.setdefault(manifest.package_id, []).append(_release(dir_name, manifest.version))
            templates = _python_code_templates(manifest)
            for source in _module_sources(user_key, dir_name, manifest, majors_by_pkg, pins):
                shipper = _shipper(Path(source["root"]).parent, manifests)
                for name in source["names"]:
                    entry = index.setdefault(name, {**shipper, "added": True, "templates": []})
                    entry["templates"].extend(t for t in templates if t not in entry["templates"])
    return index


#: ``_catalog_modules``'s last reading, keyed by the catalog folder and its
#: modification time, so a package published into it is read again.
_CATALOG_MODULES: dict[tuple[str, int], dict[str, dict]] = {}


def _catalog_modules() -> dict[str, dict]:
    """:func:`module_index` for the packages of the catalog, each with its
    own templates; the highest major of a package names a module first."""
    root = packages_catalog_dir.catalog_root()
    try:
        key = (str(root), root.stat().st_mtime_ns)
    except OSError:
        return {}
    cached = _CATALOG_MODULES.get(key)
    if cached is not None:
        return cached
    index: dict[str, dict] = {}
    for folder in sorted((f for f in root.iterdir() if f.is_dir() and PACKAGE_DIR_RE.match(f.name)), reverse=True):
        try:
            manifest = load_package_manifest(folder)
        except (ManifestError, OSError, ValueError):
            continue
        for name in module_names(folder, manifest):
            index.setdefault(name, {
                "package": folder.name, "kind": manifest.kind, "name": manifest.name, "version": manifest.version,
                "added": False, "templates": _python_code_templates(manifest),
            })
    _CATALOG_MODULES.clear()
    _CATALOG_MODULES[key] = index
    return index


def module_index(user_key: str | None, project_id: str | None = None, *, owners=None) -> dict[str, dict]:
    """Every module a package ships, by its name: ``{"package", "kind",
    "name", "version", "added", "templates"}``, and ``"another_version"`` and
    ``"newer"`` for a module of the catalog's copy of a package the store
    holds, which the store's copy does not ship.

    *package* is the ``<packageId>@<major>`` that ships it, *kind*, *name* and
    *version* that package's kind (``node`` or ``model``), the name its
    catalog lists it by and its version, and *added* says whether *user_key*'s
    store holds it. *templates* are the templates whose nodes import it,
    ``{"id", "label"}`` each: for a package of the store, as
    :func:`modules_for_node` hands modules to a run, the Python code templates
    of that package and of every package that depends on it; for a package
    of the catalog, its own. A module of the catalog's copy of a package the
    store holds is listed whatever version the store holds, with
    *another_version*, and *newer* says whether the catalog's copy is newer
    than the store's: of the same major at a later version, or of a later
    major. The built-in package's modules are its Python nodes'. Never
    raises: what cannot be read adds nothing.

    With *owners* (``project_packages.OwnersPackages``), the index is that of
    a run of an editor the owner of the dataflow *project_id* invited, as
    :func:`modules_for_node` hands such a run its modules: those of the
    packages the dataflow uses, from her store, then those of the editor's,
    *user_key*'s, then the catalog's. Her other packages add nothing."""
    index: dict[str, dict] = {}
    installed: set[str] = set()
    releases: dict[str, list] = {}
    if owners is not None:
        try:
            used = owners.used
            index = _store_modules(
                owners.store_key, project_id,
                packages_store_reads._installed_majors_by_pkg(owners.store_key), only=used, releases=releases,
            )
            installed = {dir_name.rsplit("@", 1)[0] for dir_name in used}
        except Exception as exc:  # noqa: BLE001 - the dataflow's packages add nothing then
            log.warning("Could not read the modules of the packages dataflow %s uses: %s", project_id, exc)
    if user_key:
        try:
            majors_by_pkg = packages_store_reads._installed_majors_by_pkg(user_key)
            installed |= set(majors_by_pkg)
            for name, entry in _store_modules(user_key, project_id, majors_by_pkg, releases=releases).items():
                index.setdefault(name, entry)
        except Exception as exc:  # noqa: BLE001 - an unreadable store ships no module
            log.warning("Could not read the modules of %s's packages: %s", user_key, exc)
    try:
        catalog = _catalog_modules()
    except Exception as exc:  # noqa: BLE001 - an unreadable catalog ships no module
        log.warning("Could not read the modules of the catalog's packages: %s", exc)
        catalog = {}
    for name, entry in catalog.items():
        if name in index:
            continue
        package_id = entry["package"].rsplit("@", 1)[0]
        index[name] = {**entry, "templates": list(entry["templates"])}
        if package_id in installed:
            index[name].update(another_version=True, newer=_newer(entry, releases.get(package_id)))
    return index

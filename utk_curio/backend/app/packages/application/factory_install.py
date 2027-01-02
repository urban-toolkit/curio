"""The package build pipeline's install paths for a draft: build it (Save-As preserving the unedited sources on disk), refuse a read-only target, and install the built archive into the user store.

Application layer of the packages package (memo dev/143, B2-b): lifted out of ``routes.py`` so handlers
parse, call and serialize and carry no rules; every function keeps its body.

A new package whose node loads a model the account holds is built as a model
package of its own, a copy of that model (:func:`model_source_for_draft`). A
node saved outside its package keeps the functions its code calls
(:func:`depending_on_the_packages_it_calls`). A node of someone else's
dataflow can need a package only its owner has
(:func:`owners_packages_it_needs`): the shared catalog's copy comes with the
save, and a save that the catalog cannot serve is refused
(:func:`refuse_what_only_the_owner_has`). A node whose document only its own
package reads is saved into no other
(:func:`refuse_a_document_of_another_package`).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable

from utk_curio.backend.app.datasets.domain.code_refs import model_ids_in_code
from utk_curio.backend.app.execution.code_references import references_as_names
from utk_curio.backend.app.packages.application import (
    model_packages as packages_model_packages,
    package_dependencies as packages_dependencies,
    package_skills as packages_package_skills,
    provisioning as packages_provisioning,
    python_modules as packages_python_modules,
    store_install as packages_store_install,
    store_reads as packages_store_reads,
)
from utk_curio.backend.app.packages.domain.dependency_scanner import scan_imports_for_filename
from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.domain.grammars import CURIOS as CURIOS_GRAMMARS
from utk_curio.backend.app.packages.builder.factory import (
    BuiltArchive,
    ModelSource,
    build_package_archive_to,
    preserve_unedited_sources,
)
from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE, PackageIdError
from utk_curio.backend.app.packages.repositories import catalog_dir as packages_catalog_dir
from utk_curio.backend.app.packages.repositories.archive import InstallResult
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.python_modules import module_names
from utk_curio.backend.app.packages.repositories.store import package_dir
from utk_curio.backend.app.projects.editor_requests import names_said

READ_ONLY_DRAFT_MESSAGE = "this package is read-only - save changes as a new package"


@dataclass(frozen=True)
class OwnersPackage:
    """A package that a node saved from someone else's dataflow needs, as the
    canvas of whoever saves it was listed it from the owner's store
    (``catalog.dataflow_package_payloads``)."""

    #: Its ``<packageId>@<major>``, and its name.
    dir_name: str
    name: str
    #: Its modules that the node's code imports.
    modules: frozenset[str] = frozenset()
    #: Whether it is a model the node loads.
    is_model: bool = False
    #: Where Curio downloads that model's weights from, for one that does not
    #: hold them.
    weights_from: str | None = None


def installed_dir_for_draft(user_key: str, manifest_raw) -> "Path | None":
    """The user's installed directory for a draft's coordinate, if any.

    Save-As rebuilds a whole package from one draft, so both the build and the
    install path need to know whether they are rewriting something that already
    exists on disk - that is what makes source preservation possible.
    """
    if not isinstance(manifest_raw, dict):
        return None
    package_id_raw = manifest_raw.get("id")
    major_raw = (manifest_raw.get("compatibility") or {}).get("major")
    if not isinstance(package_id_raw, str) or not isinstance(major_raw, int):
        return None
    try:
        candidate = package_dir(user_key, f"{package_id_raw}@{major_raw}")
    except PackageIdError:
        return None
    return candidate if candidate.is_dir() else None


def _packages_named(draft: object) -> dict:
    """The packages a draft's manifest names in ``dependencies.packages``."""
    manifest_raw = draft.get("manifest") if isinstance(draft, dict) else None
    deps = manifest_raw.get("dependencies") if isinstance(manifest_raw, dict) else None
    package_deps = deps.get("packages") if isinstance(deps, dict) else None
    return package_deps if isinstance(package_deps, dict) else {}


def _is_named(dir_name: str, package_deps: Iterable[str]) -> bool:
    """Whether *package_deps*, a manifest's ``dependencies.packages``, names
    the package *dir_name*, with its major or without."""
    return bool({dir_name, dir_name.rsplit("@", 1)[0]} & {str(key).strip() for key in package_deps})


def _naming(draft: dict, dir_names: Iterable[str]) -> dict:
    """*draft*, with each of *dir_names* among its ``dependencies.packages``."""
    manifest = draft["manifest"]
    dependencies = {
        **(manifest.get("dependencies") or {}),
        "packages": {**_packages_named(draft), **dict.fromkeys(dir_names, "*")},
    }
    return {**draft, "manifest": {**manifest, "dependencies": dependencies}}


def _owners_packages_listed(draft: dict, field: str) -> dict[str, OwnersPackage]:
    """The packages *field* of a draft names, ``ownersModules`` by the name of
    a module each ships and ``ownersModels`` by a model's id. An entry without
    a ``<packageId>@<major>`` and a name is left out."""
    entries = draft.get(field)
    listed: dict[str, OwnersPackage] = {}
    for key, entry in entries.items() if isinstance(entries, dict) else ():
        dir_name, name, weights_from = (
            entry.get(part) if isinstance(entry, dict) else None for part in ("package", "name", "weightsFrom")
        )
        if isinstance(dir_name, str) and PACKAGE_DIR_RE.match(dir_name) and isinstance(name, str) and name.strip():
            listed[key] = OwnersPackage(dir_name, name, weights_from=weights_from if isinstance(weights_from, str) else None)
    return listed


def imported_modules_for_draft(user_key: str, draft: dict) -> frozenset[str]:
    """The modules the packages a draft depends on ship (``dependencies.packages``,
    resolved in *user_key*'s store): its templates import them, nobody pip-installs them.
    Those of a package that store lacks are the ones the draft's
    ``ownersModules`` names."""
    named = _packages_named(draft)
    return packages_python_modules.dependency_module_names(user_key, named) | frozenset(
        module for module, package in _owners_packages_listed(draft, "ownersModules").items()
        if _is_named(package.dir_name, named)
    )


def _imported_of(names: Iterable[str], source: object) -> list[str]:
    """The modules of *names* that *source*, a draft's ``{"filename", "code"}``,
    imports, its imports read as the builder reads them."""
    if not isinstance(source, dict):
        return []
    filename, code = source.get("filename"), source.get("code")
    if not isinstance(filename, str) or not isinstance(code, str):
        return []
    text = references_as_names(code)
    imports = scan_imports_for_filename(filename, text)
    return [name for name in names if scan_imports_for_filename(filename, text, frozenset({name})) != imports]


def _modules_it_has(user_key: str, draft: dict) -> dict[str, str]:
    """The modules the node *draft* saves can import with no other package
    named, each with the package that ships it: those of the installed package
    it is saved into, and of the packages the draft names."""
    manifest = draft["manifest"]
    target = f"{manifest.get('id')}@{(manifest.get('compatibility') or {}).get('major')}"
    return packages_python_modules.dependency_modules(user_key, {**_packages_named(draft), target: "*"})


def depending_on_the_packages_it_calls(user_key: str, draft: dict) -> dict:
    """*draft*, with the packages whose functions its node's code calls among
    its ``dependencies.packages``: of the modules a node of its package
    (``savedFrom``, ``<packageId>@<major>``) may import, those its code does
    import, each with the package that ships it.

    A node's logic is in its package's functions: a Spatial Join's code calls
    ``spatial_join``, which its own package ships, and a Mosaic Rasters'
    ``scout_rasters``, which Media has from Rasterization. Saved into another
    package, the copy is handed them through that dependency, as a node made
    from a Python function is, and none of their names is taken for a library
    to install.
    """
    saved_from, manifest, sources = draft.get("savedFrom"), draft.get("manifest"), draft.get("sources")
    if not isinstance(saved_from, str) or not isinstance(manifest, dict) or not isinstance(sources, dict):
        return draft
    already = _modules_it_has(user_key, draft)
    there = {
        name: dir_name
        for name, dir_name in packages_python_modules.dependency_modules(user_key, {saved_from: "*"}).items()
        if name not in already
    }
    called = sorted({there[name] for source in sources.values() for name in _imported_of(there, source)})
    return _naming(draft, called) if called else draft


def owners_packages_it_needs(user_key: str, draft: dict, existing_dir: Path | None) -> list[OwnersPackage]:
    """The packages that the node *draft* saves needs of those its dataflow's
    owner has, and that neither the draft nor *existing_dir*, the installed
    package it is saved into, names yet: each that ships a function its code
    calls, of the modules a node of its package can import on that dataflow
    (``ownersModules``) but those the copy has (:func:`_modules_it_has`), and
    each model it loads that *user_key*'s store lacks (``ownersModels``). A
    node of a package the account has a copy of calls that copy's functions
    (:func:`depending_on_the_packages_it_calls`). None for a draft that lists
    nothing of an owner's, as one of the account's own dataflow does not."""
    modules = _owners_packages_listed(draft, "ownersModules")
    models = _owners_packages_listed(draft, "ownersModels")
    sources, saved, saved_from = draft.get("sources"), draft.get("saved"), draft.get("savedFrom")
    if not (modules or models) or not isinstance(draft.get("manifest"), dict) or not isinstance(sources, dict):
        return []
    if not isinstance(saved_from, str) or packages_store_reads._is_installed_in_user_store(user_key, saved_from):
        modules = {}
    already = _modules_it_has(user_key, draft)
    modules = {name: package for name, package in modules.items() if name not in already}
    # A draft laid over an installed package holds that package's other
    # templates too, whose needs their own saves named.
    its_sources = [sources[saved]] if isinstance(saved, str) and saved in sources else list(sources.values())
    code = "\n".join(
        source["code"] for source in its_sources if isinstance(source, dict) and isinstance(source.get("code"), str)
    )

    needed: dict[str, OwnersPackage] = {}
    for module in sorted({name for source in its_sources for name in _imported_of(modules, source)}):
        package = needed.get(modules[module].dir_name, modules[module])
        needed[package.dir_name] = replace(package, modules=package.modules | {module})
    for model_id in model_ids_in_code(code):
        if model_id in models and packages_model_packages.find_model_package(user_key, model_id) is None:
            model = models[model_id]
            package = needed.get(model.dir_name, model)
            needed[model.dir_name] = replace(package, is_model=True, weights_from=model.weights_from)

    installed = packages_store_reads._read_manifest(user_key, existing_dir.name) if existing_dir is not None else None
    named = {*_packages_named(draft), *(getattr(installed, "package_deps", None) or {})}
    return [package for package in needed.values() if not _is_named(package.dir_name, named)]


def _in_the_catalog(package: OwnersPackage) -> bool:
    """Whether the shared catalog holds *package*, at its major, with what the
    node needs of it: the modules its code imports, and the model it loads."""
    manifest = packages_dependencies.catalog().get(package.dir_name)
    if manifest is None or (package.is_model and manifest.model is None):
        return False
    return package.modules <= module_names(packages_catalog_dir.catalog_root() / package.dir_name, manifest)


def _only_the_owner_has(packages: list[OwnersPackage]) -> PackageServiceError:
    """The refusal of a save whose node needs *packages*. Its sentences, all
    of them written here, say what the node does with the packages, and how to
    get them: the owner's Export, and the import on the page of the catalog
    each is in. ``errorParts`` is the same text cut at the names it holds:
    every second part is a name, which the dialog sets in bold."""
    functions = [package.name for package in packages if not package.is_model]
    models = [package.name for package in packages if package.is_model]
    asked = " and ".join(
        f"the {kind}{'s' if len(names) > 1 else ''}" for kind, names in (("package", functions), ("model", models)) if names
    )
    if functions and models:
        does, imported = "needs", "both" if len(packages) == 2 else "them all"
    else:
        does, page = ("loads", "Model") if models else ("calls functions of", "Node")
        imported = f"{'it' if len(packages) == 1 else 'them'} on the {page} Catalog page"
    # A NUL stands at each end of a name, where the text is cut.
    names = names_said([f"\0{name}\0" for name in (*functions, *models)])
    parts = (
        f"This node {does} {names}, which only this dataflow's owner has, so a copy would not run. "
        f"Ask them to export {asked} for you, import {imported}, then save again."
    ).split("\0")
    return PackageServiceError("".join(parts), packages_dependencies.REFUSED_STATUS, errorParts=parts)


def refuse_what_only_the_owner_has(user_key: str, lacked: list[OwnersPackage]) -> None:
    """Refuse a save, before it writes anything, whose node needs one of
    *lacked*, which *user_key*'s store does not hold, that the shared catalog
    does not hold either: its copy would not run. One the catalog holds comes
    with the save (``store_install.install_what_it_needs``), with the packages
    it needs in turn, which have to be there too
    (``package_dependencies.packages_to_add`` refuses one that is not)."""
    hers = [package for package in lacked if not _in_the_catalog(package)]
    refuse_models_curio_downloads(hers)
    if hers:
        raise _only_the_owner_has(hers)
    for package in lacked:
        packages_dependencies.packages_to_add(user_key, package.dir_name)


def refuse_models_curio_downloads(packages: Iterable[OwnersPackage]) -> None:
    """Refuse the save of a node that loads one of *packages* whose weights
    Curio downloads, as a save of its owner's is refused
    (``model_packages.refuse_fetched_weights``). The catalog's copy says where
    the weights come from, or, for a model only the owner has, what the canvas
    was listed of it."""
    for package in packages:
        if not package.is_model:
            continue
        manifest = packages_dependencies.catalog().get(package.dir_name)
        if manifest is not None:
            packages_model_packages.refuse_fetched_weights(manifest, packages_model_packages.NODE_REFUSED)
        elif package.weights_from:
            raise packages_model_packages.fetched_weights_refusal(
                packages_model_packages.NODE_REFUSED, package.name, package.weights_from)


def refuse_a_need_both_ways(
    user_key: str, draft: dict, existing_dir: Path | None, brought: Iterable[str] = (),
) -> None:
    """Refuse a draft saved into the installed package *existing_dir* whose
    node calls functions of a package that needs that one: neither could then
    be added before the other, and the Add review, which resolves every
    package of the account, would refuse every later add. A package the
    installed copy names already is no new need. *brought* are the packages
    the save would add from the shared catalog."""
    named = _packages_named(draft)
    if existing_dir is None or not named:
        return
    target = existing_dir.name
    store = packages_store_reads._locked_store_index(user_key)
    majors = packages_store_reads._installed_majors_by_pkg(user_key)
    held = {target, *packages_dependencies.dependency_dirs(getattr(store.get(target), "package_deps", None), majors)}
    for dir_name in [*packages_dependencies.dependency_dirs(named, majors), *brought]:
        if dir_name not in held and packages_dependencies.needs_back(user_key, dir_name, target):
            its_name = packages_package_skills.package_name(user_key, dir_name)
            target_name = packages_package_skills.package_name(user_key, target)
            raise PackageServiceError(
                f"This node calls functions of {its_name}, which needs {target_name}, so it cannot be "
                f"saved into {target_name}. Save it into a new package."
            )


def refuse_a_document_of_another_package(user_key: str, draft: dict, existing_dir: Path | None) -> None:
    """Refuse a draft that saves a node into a package that does not bring
    the grammar of the node's document (``domain/grammars.py``): its rules and
    the function that takes it are another package's, whose node it stays."""
    manifest = draft.get("manifest")
    saved_from, templates = draft.get("savedFrom"), manifest.get("templates") if isinstance(manifest, dict) else None
    if not isinstance(saved_from, str) or not isinstance(templates, list):
        return
    installed = packages_store_reads._read_manifest(user_key, existing_dir.name) if existing_dir is not None else None
    known = {*CURIOS_GRAMMARS, *(getattr(installed, "grammars", None) or {})}
    for template in templates:
        grammar = template.get("grammarId") if isinstance(template, dict) else None
        if isinstance(grammar, str) and template.get("behavior") == "code" and grammar not in known:
            owner = packages_package_skills.package_name(user_key, saved_from)
            raise PackageServiceError(
                f"This node's document is written in the words of {owner}, whose functions read it, so it cannot be "
                f"saved into another package. Duplicate the node to have the document twice."
            )


def refuse_read_only_draft(user_key: str, manifest_raw: object) -> None:
    """Refuse a draft whose manifest says ``readOnly`` — or whose installed target does.

    Defense-in-depth: a forged draft can omit readOnly, so the installed package at the
    target coordinate is checked too. Catches any attempt to overwrite a read-only
    package that's already installed (e.g. curio.builtin). An unreadable installed
    manifest is left for the install path to surface with a more specific error.
    """
    if not isinstance(manifest_raw, dict):
        return
    if manifest_raw.get("readOnly") is True:
        raise PackageServiceError(READ_ONLY_DRAFT_MESSAGE)
    package_id_raw = manifest_raw.get("id")
    major_raw = (manifest_raw.get("compatibility") or {}).get("major")
    if isinstance(package_id_raw, str) and isinstance(major_raw, int):
        try:
            installed_dir = package_dir(user_key, f"{package_id_raw}@{major_raw}")
        except PackageIdError:
            installed_dir = None
        if installed_dir is not None and installed_dir.is_dir():
            try:
                if load_package_manifest(installed_dir).read_only:
                    raise PackageServiceError(READ_ONLY_DRAFT_MESSAGE)
            except ManifestError:
                pass  # Let the install path surface a more specific error.


def model_source_for_draft(user_key: str, draft: dict, existing_dir: Path | None) -> ModelSource | None:
    """The model a new package's one node loads, which the package then
    copies, with what the model's package declares in ``dataflowCategories``:
    Save as package node of a node that loads a model makes a model package
    of its own. The first model the node's code names
    (``curio_load_model("<id>")``) that the account's store holds is the one.

    None, and a node package as before, for a draft saved into an installed
    package, a draft of more than one node or of a declared kind, and a node
    that names no model the account holds. Raises ``ModelWeightsUnavailable``
    when the model's weights cannot be had (a pip install's left-out weight
    whose download fails)."""
    manifest = draft.get("manifest") if isinstance(draft, dict) else None
    templates = manifest.get("templates") if isinstance(manifest, dict) else None
    if existing_dir is not None or not isinstance(templates, list) or len(templates) != 1 or "kind" in manifest:
        return None
    codes = [
        entry["code"] for entry in (draft.get("sources") or {}).values()
        if isinstance(entry, dict) and isinstance(entry.get("code"), str)
    ]
    for model_id in model_ids_in_code("\n".join(codes)):
        copy = packages_model_packages.model_copy(user_key, model_id)
        if copy is not None:
            raw, files = copy
            python = (raw.get("dependencies") or {}).get("python") or {}
            declared = raw.get("dataflowCategories")
            return ModelSource(
                model_id=model_id, block=raw["model"], python=dict(python), files=files,
                dataflow_categories=dict(declared) if isinstance(declared, dict) else {},
            )
    return None


def _build_into(user_key: str, draft: dict, folder: Path, *, to_install: bool = False) -> BuiltArchive:
    """Validate a draft and write its ``.curio.zip`` into *folder*: a model
    package's weights never sit in memory.

    Same preservation the install path does: a Save-As draft over an existing
    package carries real source only for the edited template, so building
    without this ships placeholder bodies for every sibling - an exported
    archive that silently destroys code when imported elsewhere.

    The archive names the packages a node of someone else's dataflow needs of
    its owner's. One built *to_install* is refused when only the owner has
    such a package, and says which of them the shared catalog adds with it.
    """
    existing_dir = installed_dir_for_draft(user_key, draft.get("manifest"))
    refuse_a_document_of_another_package(user_key, draft, existing_dir)
    draft = depending_on_the_packages_it_calls(user_key, preserve_unedited_sources(draft, existing_dir))
    hers = owners_packages_it_needs(user_key, draft, existing_dir)
    lacked = [
        package for package in hers
        if not packages_store_reads._is_installed_in_user_store(user_key, package.dir_name)
    ]
    if hers:
        draft = _naming(draft, [package.dir_name for package in hers])
    if existing_dir is None:
        refuse_models_curio_downloads(lacked)
    if to_install:
        refuse_what_only_the_owner_has(user_key, lacked)
    refuse_a_need_both_ways(user_key, draft, existing_dir, [package.dir_name for package in lacked])
    built = build_package_archive_to(
        folder / "draft.curio.zip", draft, onto=existing_dir,
        imported_modules=imported_modules_for_draft(user_key, draft),
        model=model_source_for_draft(user_key, draft, existing_dir),
    )
    return replace(built, brought={package.dir_name: package.name for package in lacked}) if to_install else built


def build_draft_for_download(user_key: str, draft: dict) -> tuple[BuiltArchive, Callable[[], None]]:
    """A draft's ``.curio.zip`` written to a file in a folder of its own
    (``store_install.download_folder``), and the call that removes that
    folder, which the route makes as soon as its response holds the file
    open, and again when the response ends."""
    folder, cleanup = packages_store_install.download_folder(user_key)
    done = False
    try:
        built = _build_into(user_key, draft, folder)
        done = True
        return built, cleanup
    finally:
        if not done:
            cleanup()


def install_draft(user_key: str, draft: dict, *, replace: bool) -> tuple[BuiltArchive, InstallResult]:
    """Build a draft and install it into the user store in one shot (the wizard's "Save and install").

    Save-As over an existing package only carries real source bytes for the
    template the user actively edited; every other template comes through
    with the STARTER_CODE placeholder. Read the unedited templates' real
    source from disk before the rebuild so we don't clobber them, and build
    onto the installed package so what the draft does not model survives.
    A new package whose node loads a model is that model's copy
    (:func:`model_source_for_draft`). A node of someone else's dataflow that
    needs a package only its owner has is refused before anything is written
    (:func:`refuse_what_only_the_owner_has`).
    FactoryError / InstallerError propagate for the route to answer.
    """
    packages_provisioning.assert_may_install()
    refuse_read_only_draft(user_key, draft.get("manifest"))
    with packages_store_install.staging_scratch(user_key) as folder:
        built = _build_into(user_key, draft, folder, to_install=True)
        with open(built.path, "rb") as stream:
            result = packages_store_install.install_package_from_archive(user_key, stream, replace=replace)
    return built, result

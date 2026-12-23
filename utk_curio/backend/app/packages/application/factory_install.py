"""The package build pipeline's install paths for a draft: build it (Save-As preserving the unedited sources on disk), refuse a read-only target, and install the built archive into the user store.

Application layer of the packages package (memo dev/143, B2-b): lifted out of ``routes.py`` so handlers
parse, call and serialize and carry no rules; every function keeps its body.

A new package whose node loads a model the account holds is built as a model
package of its own, a copy of that model (:func:`model_source_for_draft`). A
node saved outside its package keeps the functions its code calls
(:func:`depending_on_the_packages_it_calls`).
"""

from __future__ import annotations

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
from utk_curio.backend.app.packages.builder.factory import (
    BuiltArchive,
    ModelSource,
    build_package_archive_to,
    preserve_unedited_sources,
)
from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.domain.package_id import PackageIdError
from utk_curio.backend.app.packages.repositories.archive import InstallResult
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.store import package_dir

READ_ONLY_DRAFT_MESSAGE = "this package is read-only - save changes as a new package"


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


def imported_modules_for_draft(user_key: str, draft: dict) -> frozenset[str]:
    """The modules the packages a draft depends on ship (``dependencies.packages``,
    resolved in *user_key*'s store): its templates import them, nobody pip-installs them."""
    return packages_python_modules.dependency_module_names(user_key, _packages_named(draft))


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
    dependencies = manifest.get("dependencies") or {}
    named = dependencies.get("packages") or {}
    target = f"{manifest.get('id')}@{(manifest.get('compatibility') or {}).get('major')}"
    already = packages_python_modules.dependency_modules(user_key, {**named, target: "*"})
    there = {
        name: dir_name
        for name, dir_name in packages_python_modules.dependency_modules(user_key, {saved_from: "*"}).items()
        if name not in already
    }
    called = sorted({there[name] for source in sources.values() for name in _imported_of(there, source)})
    if not called:
        return draft
    dependencies = {**dependencies, "packages": {**named, **dict.fromkeys(called, "*")}}
    return {**draft, "manifest": {**manifest, "dependencies": dependencies}}


def refuse_a_need_both_ways(user_key: str, draft: dict, existing_dir: Path | None) -> None:
    """Refuse a draft saved into the installed package *existing_dir* whose
    node calls functions of a package that needs that one: neither could then
    be added before the other, and the Add review, which resolves every
    package of the account, would refuse every later add. A package the
    installed copy names already is no new need."""
    named = _packages_named(draft)
    if existing_dir is None or not named:
        return
    target = existing_dir.name
    store = packages_store_reads._locked_store_index(user_key)
    majors = packages_store_reads._installed_majors_by_pkg(user_key)
    held = packages_dependencies.dependency_dirs(getattr(store.get(target), "package_deps", None), majors)
    needs = packages_dependencies.needs_of_each(store)
    for dir_name in packages_dependencies.dependency_dirs(named, majors):
        if dir_name not in held and target in needs.get(dir_name, ()):
            its_name = packages_package_skills.package_name(user_key, dir_name)
            target_name = packages_package_skills.package_name(user_key, target)
            raise PackageServiceError(
                f"This node calls functions of {its_name}, which needs {target_name}, so it cannot be "
                f"saved into {target_name}. Save it into a new package."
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


def _build_into(user_key: str, draft: dict, folder: Path) -> BuiltArchive:
    """Validate a draft and write its ``.curio.zip`` into *folder*: a model
    package's weights never sit in memory.

    Same preservation the install path does: a Save-As draft over an existing
    package carries real source only for the edited template, so building
    without this ships placeholder bodies for every sibling - an exported
    archive that silently destroys code when imported elsewhere.
    """
    existing_dir = installed_dir_for_draft(user_key, draft.get("manifest"))
    draft = depending_on_the_packages_it_calls(user_key, preserve_unedited_sources(draft, existing_dir))
    refuse_a_need_both_ways(user_key, draft, existing_dir)
    return build_package_archive_to(
        folder / "draft.curio.zip", draft, onto=existing_dir,
        imported_modules=imported_modules_for_draft(user_key, draft),
        model=model_source_for_draft(user_key, draft, existing_dir),
    )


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
    (:func:`model_source_for_draft`).
    FactoryError / InstallerError propagate for the route to answer.
    """
    packages_provisioning.assert_may_install()
    refuse_read_only_draft(user_key, draft.get("manifest"))
    with packages_store_install.staging_scratch(user_key) as folder:
        built = _build_into(user_key, draft, folder)
        with open(built.path, "rb") as stream:
            result = packages_store_install.install_package_from_archive(user_key, stream, replace=replace)
    return built, result

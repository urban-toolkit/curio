"""A dataflow's declared package dependencies on load: which are not ready (missing from the store, a declared library gone, or installed-but-unimportable), and installing them into the store — libraries follow the package. And the packages a copy of another account's dataflow brings.

Application layer of the packages package (memo dev/143, B2-b): lifted out of ``routes.py`` so handlers
parse, call and serialize and carry no rules; every function keeps its body.
"""

from __future__ import annotations

import logging

from utk_curio.backend.app.packages.application import (
    package_dependencies as packages_dependencies,
    project_packages as packages_project_packages,
    provisioning as packages_provisioning,
    prune as packages_prune,
    store_install as packages_store_install,
    store_reads as packages_store_reads,
)
from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.infrastructure import (
    backend_runtime as packages_backend_runtime,
    pip_runner as packages_pip_runner,
)
from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.repositories.store import list_user_packages, user_packages_dir

log = logging.getLogger(__name__)


def check_workflow_deps(user_key: str, packages: list) -> dict:
    """Report which of a dataflow's declared packages aren't ready.

    *packages* is the loaded spec's ``dataflow.packages`` lockfile. A package is
    "needed" if it isn't in the user's store, OR it is but some of its declared
    python deps aren't actually installed (e.g. a lib was pip-uninstalled out
    from under it), each looked for where its install put it
    (``provisioning.missing_libraries``), OR a package it needs
    (``dependencies.packages``) is not in the store: installing it brings that
    package. One that neither the store nor the shared catalog has is left out,
    since nothing can install it. While the catalog's folder is missing or
    cannot be read it stays in, and its install says why it failed. A dep of
    node code that is installed at a satisfying version and still does not
    import is reported apart from ``packages`` as ``broken``, because
    reinstalling does not fix that.
    Returns ``{"packages": [...], "broken": [...]}``.
    """
    wanted = [
        dn for dn in packages if isinstance(dn, str) and PACKAGE_DIR_RE.match(dn)
    ]
    # Read only for a package the store lacks, or one that needs such a package.
    catalog = packages_dependencies.catalog()
    # Store membership + declared deps in ONE seed-lock hold (memo dev/99);
    # the pip presence probes run after release.
    with package_seed_lock(user_key, shared=True):
        in_store = {p.name for p in list_user_packages(user_key)}
        declared = {
            dn: packages_prune._read_python_deps(user_key, dn)
            for dn in wanted if dn in in_store
        }
        destinations = {dn: _destination(user_key, dn) for dn in declared}
        store = packages_dependencies.PackageFolder(user_packages_dir(user_key))
        lacking = {
            dn for dn in declared
            if packages_dependencies.lacks_a_package(dn, store, catalog, in_store)
        }
    need: set[str] = set(lacking)
    # (package, dep) for every dep pip already considers done. Version-satisfied
    # but unimportable is a different problem with a different remedy, so those
    # are probed - and reported, not reinstalled.
    probe: list[tuple[str, str]] = []
    finds = packages_provisioning.node_code_finds(user_key)
    for dir_name in wanted:
        if dir_name not in in_store:
            if not catalog.lacks(dir_name):
                need.add(dir_name)
            continue
        # Installed in the store - flag only if a declared dep went missing.
        missing = packages_provisioning.missing_libraries(
            user_key, dir_name, declared[dir_name], destinations[dir_name], finds)
        if missing:
            need.add(dir_name)
        # The probe asks where node code imports from, which holds nothing
        # that only a package's handlers import.
        if destinations[dir_name] != "overlay":
            probe += [(dir_name, dep) for dep in declared[dir_name] if dep not in missing]

    # ONE probe for the whole request: each dep otherwise pays its own
    # interpreter start, which cost 4.7s for a package's three libraries on
    # the first load of a dataflow that declares it.
    failures = packages_provisioning.failures_in_node_code(
        user_key, packages_pip_runner.import_failures({dep for _, dep in probe}))
    broken = [
        {"package": pkg, "dep": dep, "error": failures[dep]}
        for pkg, dep in probe
        if dep in failures
    ]
    return {
        "packages": sorted(need),
        "broken": broken,
    }


def _destination(user_key: str, dir_name: str) -> str:
    """Where an install puts the python libraries of *user_key*'s package
    *dir_name* (``backend_runtime.dep_destinations``): where node code
    imports from, when its manifest does not read."""
    manifest = packages_store_reads._read_manifest(user_key, dir_name)
    return "host" if manifest is None else packages_backend_runtime.dep_destinations(manifest)[0]


def add_shared_packages(user_key: str, project_id: str) -> None:
    """Put in the store of the account *user_key* each package its dataflow
    *project_id*, a copy it just made of another account's, uses, and the
    store lacks, that the shared catalog holds: its files alone, with those of
    the packages it needs. The page then installs their libraries
    (:func:`check_workflow_deps`). A package the account may not install, or
    the catalog lacks, is left out, as it is when the copy is opened."""
    for dir_name in sorted(packages_project_packages.get_project_lockfile(user_key, project_id)):
        if not PACKAGE_DIR_RE.match(dir_name) or packages_store_reads._is_installed_in_user_store(user_key, dir_name):
            continue
        try:
            packages_store_install._ensure_user_store_install(user_key, dir_name, libraries=False)
        except PackageServiceError as refused:
            log.info("The package %s of the copy %s was not added: %s", dir_name, project_id, refused)


def install_workflow_deps(user_key: str, pkg_dirs: list[str]) -> dict:
    """Install the catalog packages a dataflow declares it depends on, each via
    :func:`store_install.install_to_store` (copy if missing + pip-install its
    declared python deps). Returns ``{"installedPackages": [...], "importErrors":
    {lib: reason}}``; a package that fails raises :class:`PackageServiceError`
    naming it, with the failure's own status.
    """
    installed_packages: list[str] = []
    import_errors: dict[str, str] = {}
    for dir_name in pkg_dirs:
        try:
            outcome = packages_store_install.install_to_store(user_key, dir_name)
        except PackageServiceError as exc:
            raise PackageServiceError(f"failed to install {dir_name}: {exc}", exc.status) from exc
        installed_packages.append(dir_name)
        import_errors.update(outcome.import_errors)
    return {
        "installedPackages": installed_packages,
        "importErrors": import_errors,
    }

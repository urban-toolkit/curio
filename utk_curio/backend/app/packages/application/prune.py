"""The prune sweep: drop user-store copies (and defaults entries, and the python libraries only they asked for) for packages no project references.

Application layer of the packages package (memo dev/143, B2): cut from ``services.py``
by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``packages_<module>.name``) so a test that patches the owner is seen by
every caller, and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Iterable

from utk_curio.backend.app.projects import (
    repositories as projects_repo,
    storage as projects_storage,
)
from utk_curio.backend.app.projects.usage import dataflow_usage
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.datasets.domain.code_refs import model_ids_in_code
from utk_curio.backend.app.packages.domain.spec_packages import (
    model_ref_packages,
    package_usage_in_spec,
    project_packages,
)
from utk_curio.backend.app.packages.repositories import defaults as defaults_io
from utk_curio.backend.app.packages.infrastructure import backend_runtime as packages_backend_runtime
from utk_curio.backend.app.packages.application import libraries as packages_libraries
from utk_curio.backend.app.packages.application import package_dependencies as packages_dependencies
from utk_curio.backend.app.packages.application import seeding as packages_seeding
from utk_curio.backend.app.packages.application import store_reads as packages_store_reads
from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.application.seeding import BUILTIN_PACKAGE_ID
from utk_curio.backend.app.packages.application.store_install import uninstall_package

log = logging.getLogger(__name__)


def prune_unreferenced_packages(
    user_key: str, candidate_dirs: Iterable[str],
) -> dict[str, set[str]]:
    """Delete user-store copies (and defaults entries) for unreferenced candidates.

    For each candidate dirName:
      - Skip if it's the builtin (never prunable), or one the dataflows
        Curio ships use (:func:`_used_by_curios`).
      - Scan all of the user's projects' lockfiles.
      - If no project references it, delete from user store AND remove from
        defaults. (Defaults exists explicitly to keep something seeded into
        new projects — if nothing actually uses it, the seed has no future
        purpose.)
      - But one that a package staying in the store needs
        (``package_dependencies.needed_by``) keeps its copy and its
        libraries, whose modules that package's nodes import, and its
        defaults entry while the defaults hold a package that needs it.

    Then the libraries only the pruned packages asked for leave from where
    their install put them, and the account's tree gives way to the image
    (``libraries.take_back_after_a_removal``).

    Each candidate's dependency overlay is held from before its files go
    (``backend_runtime.holding_the_overlay``): when its lock cannot be taken,
    the package stays whole, with its defaults entry and its libraries, and
    is left out of ``pruned``, for a later removal (``test_user_node_envs.py``'s
    ``TestAnOverlayWhoseLockCannotBeTaken``). Where node code imports the
    candidates' libraries from is held from before the first package changes
    until they are taken back (``libraries.holding_for_a_take_back``): when
    its lock cannot be taken, each candidate with libraries there stays
    whole, with its defaults entry and its libraries, and is left out of
    ``pruned``, for a later removal (``TestARemovalWhoseLibrariesCannotBeLocked``),
    and each with none is pruned all the same, with nothing to take back
    after it (``test_left_behind.py``'s ``TestAPruneWhoseHoldCannotBeTaken``).
    A candidate whose manifest does not read may have any libraries there,
    so it stays whole too, with its defaults entry, and is left out of
    ``pruned`` (``test_left_behind.py``'s
    ``TestAPruneOfAPackageWhoseLibrariesDoNotRead``).

    Returns ``{"pruned": <dirs>, "removedFromDefaults": <dirs>}``.
    """
    candidates = {
        d for d in candidate_dirs
        if isinstance(d, str)
        and PACKAGE_DIR_RE.match(d)
        and not d.startswith(f"{BUILTIN_PACKAGE_ID}@")
    }
    if not candidates:
        return {"pruned": set(), "removedFromDefaults": set()}

    referenced = packages_in_use(user_key, candidates) | _used_by_curios(candidates)

    unreferenced = candidates - referenced
    needs = packages_dependencies.needs_of_each(packages_store_reads._locked_store_index(user_key))
    needed: list[str] = []
    pruned: set[str] = set()
    removed_from_defaults: set[str] = set()
    # Each package's libraries, read BEFORE its files go, for the hold below
    # and the sweep after the loop. One whose libraries do not read may have
    # any, so it stays whole for a later removal.
    pruned_libraries: dict[str, set[str]] = {}
    for dn in sorted(unreferenced):
        try:
            pruned_libraries[dn] = packages_libraries.node_libraries_of(user_key, dn, strict=True)
        except Exception as exc:  # noqa: BLE001 - keep prune resilient
            log.warning("prune: the libraries of %s could not be read, and it stays: %s", dn, exc)
    unreferenced = {dn for dn in unreferenced if dn in pruned_libraries}
    with contextlib.ExitStack() as held:
        took_the_hold = True
        try:
            held.enter_context(packages_libraries.holding_for_a_take_back(
                user_key, ", ".join(sorted(unreferenced)), set().union(*pruned_libraries.values())))
        except PackageServiceError as exc:
            # Held before the first package changes: each with libraries stays
            # whole for a later removal, and each with none needs no hold.
            log.warning("prune: %s", exc)
            took_the_hold = False
            unreferenced = {dn for dn in unreferenced if not pruned_libraries[dn]}
        current_defaults = defaults_io.load_defaults(user_key)
        new_defaults = set(current_defaults)
        for dn in packages_dependencies.needers_first(unreferenced, needs):
            if packages_dependencies.needed_by(dn, needs):
                needed.append(dn)
                continue
            try:
                # Held before the package changes: when its lock cannot be
                # taken, the package stays whole for a later removal.
                with packages_backend_runtime.holding_the_overlay(user_key, dn):
                    if uninstall_package(user_key, dn):
                        pruned.add(dn)
                        # dev/97: the sweep dev/91 §6.7 promised: overlay, data
                        # dir and pin go with the package; the audit ledger survives.
                        packages_backend_runtime.remove_backend_residue(user_key, dn)
            except Exception as exc:  # noqa: BLE001
                log.warning("prune: uninstall of %s failed: %s", dn, exc)
                continue
            needs.pop(dn, None)
            if dn in new_defaults:
                new_defaults.discard(dn)
                removed_from_defaults.add(dn)
        for dn in needed:
            if dn in new_defaults and not new_defaults.intersection(packages_dependencies.needed_by(dn, needs)):
                new_defaults.discard(dn)
                removed_from_defaults.add(dn)
        if removed_from_defaults:
            defaults_io.save_defaults(user_key, new_defaults)

        if pruned and took_the_hold:
            packages_libraries.take_back_after_a_removal(
                user_key, set().union(*(pruned_libraries[dn] for dn in pruned)),
            )
    return {"pruned": pruned, "removedFromDefaults": removed_from_defaults}


def _used_by_curios(candidates: set[str]) -> set[str]:
    """Those of *candidates* the dataflows Curio ships use, on a Curio that has
    them: an account runs their nodes with its own copies of the packages
    (``seeding._plan_seed``)."""
    if not packages_seeding.CURIO_SEED_EXAMPLES:
        return set()
    used = set(packages_seeding.example_dep_package_ids())
    return {dn for dn in candidates if dn.split("@", 1)[0] in used}


def dataflow_packages(spec, installed_majors) -> set[str]:
    """The package dirNames the dataflow *spec* uses: its lockfile, with the
    backfill from its canvas nodes (``project_packages``), and the model
    packages its nodes are bound to (``metadata.modelRefs``,
    ``model_ref_packages``), each read against *installed_majors*, the majors
    its owner's store holds.

    The one rule for "a dataflow uses this package": :func:`packages_in_use`
    holds it for each of an account's dataflows, and a run of an editor the
    dataflow's owner invited reads these from the owner's store
    (``project_packages.OwnersPackages``).
    """
    return project_packages(spec, installed_majors) | model_ref_packages(spec, installed_majors, model_ids_in_code)


def packages_in_use(user_key: str, candidates: Iterable[str] | None = None) -> set[str]:
    """The package dirNames this user's projects use, each project's by
    :func:`dataflow_packages`. With *candidates*, the scan stops once every
    one of them has been found.

    The prune above keeps what it returns, and Remove from account refuses it.
    """
    user_id = _user_id(user_key)
    wanted = set(candidates) if candidates is not None else None
    referenced: set[str] = set()
    installed_majors = packages_store_reads._installed_majors_by_pkg(user_key)
    for project in projects_repo.list_for_user(user_id):
        spec = projects_storage.read_spec(user_key, project.id)
        if spec is None:
            continue
        referenced.update(dataflow_packages(spec, installed_majors))
        if wanted is not None and wanted.issubset(referenced):
            break  # short-circuit: every candidate has at least one reference
    return referenced


def package_usage(user_key: str, dir_name: str) -> list[dict]:
    """The account's dataflows that use the package *dir_name*, one row each
    (``package_usage_in_spec``), through the scan the Data Catalog's usage
    read makes (``projects.usage.dataflow_usage``). ``codeOnly`` marks a
    dataflow whose nodes name the model in their code alone, which keeps
    nothing: the Model Catalog's Remove names it."""
    if not PACKAGE_DIR_RE.match(dir_name):
        raise PackageServiceError(f"invalid dirName: {dir_name!r}")
    installed_majors = packages_store_reads._installed_majors_by_pkg(user_key)
    return dataflow_usage(
        _user_id(user_key),
        user_key,
        lambda spec, _project_id: package_usage_in_spec(spec, dir_name, installed_majors, model_ids_in_code),
    )


def _user_id(user_key: str) -> int:
    """The DB id of *user_key*'s account, whose projects a scan enumerates:
    the on-disk segment is the numeric id, or ``guest`` for the shared guest
    user."""
    from utk_curio.backend.app.users.services import _shared_guest_user

    if user_key == "guest":
        return _shared_guest_user().id
    if user_key.isdigit():
        return int(user_key)
    raise PackageServiceError(f"invalid user_key {user_key!r}")


def _read_python_deps(user_key: str, dir_name: str) -> dict[str, str]:
    """Read the installed package's ``manifest.dependencies.python`` map."""
    m = packages_store_reads._read_manifest(user_key, dir_name)
    return dict(m.python_deps or {}) if m is not None else {}

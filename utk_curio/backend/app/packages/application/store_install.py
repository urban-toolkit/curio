"""Install into the per-user package store: copy from the catalog, provision its libraries, report the outcome. (``install`` never stands alone — this is the STORE install; ``project_packages`` and ``defaults_install`` are the other two.)

Application layer of the packages package (memo dev/143, B2): cut from ``services.py``
by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``packages_<module>.name``) so a test that patches the owner is seen by
every caller, and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import IO, Callable, Iterator

from utk_curio.backend.app.common import safe_archive
from utk_curio.backend.app.common.safe_paths import is_within
from utk_curio.backend.app.packages.domain.manifest import ManifestError, PackageManifest
from utk_curio.backend.app.packages.domain.package_id import BUILTIN_PACKAGE_ID, PACKAGE_DIR_RE, PackageIdError
from utk_curio.backend.app.packages.repositories import (
    catalog_dir as packages_catalog_dir,
    python_modules as packages_python_modules,
    seed_state,
)
from utk_curio.backend.app.packages.repositories.archive import (
    InstallerError,
    InstallResult,
    load_package_manifest_from_dir,
    zip_package_tree_to,
    _build_integrity,
    _extract_into,
    _touch_manifest_for_install_recency,
)
from utk_curio.backend.app.packages.repositories.manifests import (
    load_package_manifest,
    merge_missing_manifest_created_at,
)
from utk_curio.backend.app.packages.repositories.store import (
    package_dir,
    user_package_staging_dir,
    user_packages_dir,
)
from utk_curio.backend.app.packages.infrastructure import backend_runtime as packages_backend_runtime
from utk_curio.backend.app.packages.infrastructure import pip_runner as packages_pip_runner
from utk_curio.backend.app.packages.infrastructure import server_code as packages_server_code
from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.infrastructure.pip_runner import PipInstallError, PipSpecError
from utk_curio.backend.app.packages.application import (
    libraries as packages_libraries,
    model_packages as packages_model_packages,
    package_dependencies as packages_dependencies,
    provisioning as packages_provisioning,
    store_reads as packages_store_reads,
)
from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.application.provisioning import InstallOutcome

log = logging.getLogger(__name__)


#: What :func:`remove_package` raises, with 503, when the lock of the
#: package's dependency overlay cannot be taken
#: (``backend_runtime.holding_the_overlay``): it takes that lock before it
#: changes the package, so the package stays as it was, for a later removal.
PACKAGE_NOT_REMOVED = "{dir_name} was not removed: the folder of its dependency overlay could not be locked: {error}"


_STAGING_PREFIX = "stage-"


# A staging dir younger than this is assumed to belong to a live install and is
# never swept, whatever the caller passed as ``keep``. ``keep`` only protects the
# sweeper's *own* directory, which is no help against a sweeper that is not
# installing anything: ``seed_dev_packages`` runs on every ``GET
# /api/packages`` (see ``routes.py``), and the drawer's import flow fires that
# listing from ``refreshPackageRegistry`` while the upload it just posted is
# still extracting. The sweep then deletes the extraction mid-flight and the
# install fails with ENOENT on a file it had already written. Age is the right
# discriminator because an orphan is by definition one nothing is writing to;
# anything genuinely abandoned is still collected on the next sweep after this
# window.
_STAGING_ORPHAN_MIN_AGE_S = 600.0


def _is_recent(entry: "Path", now: float) -> bool:
    """True when *entry* was touched inside the live-install window."""
    try:
        return (now - entry.stat().st_mtime) < _STAGING_ORPHAN_MIN_AGE_S
    except OSError:
        # Vanished under us, or unreadable. Either way, leave it alone.
        return True


def _purge_stale_staging(user_key: str, keep: "Path | None" = None) -> None:
    """Remove any orphaned staging directories for ``user_key``.

    Two guards keep a live install safe, and both are needed:

    * *keep* is the caller's own in-flight staging directory, which must never be
      swept: Flask serves requests concurrently, so a second install starting
      while the first is mid-extract would otherwise delete the first's tree out
      from under it (surfacing as ``WinError 2`` from the manifest-validation
      copytree on a file that had just been written).
    * Age (``_STAGING_ORPHAN_MIN_AGE_S``) covers everyone *else*'s in-flight
      directory, which ``keep`` cannot: a sweeper that is not installing has no
      ``keep`` to pass. The seeder is exactly that case.

    Two sources need sweeping:

    * The current staging location ``<user>/.package-staging/stage-*/`` —
      anything left there is from a crashed install (SIGKILL / power
      loss / Werkzeug reload before our atomic move completed).
    * The legacy location ``<user>/packages/.staging-*/`` from builds
      that staged inside the package store. This is the directory the
      watchdog reloader was finding mid-install; the sweep migrates
      stragglers off before they can trigger another reload cycle.

    Best-effort; never raises.
    """
    staging_base = user_package_staging_dir(user_key)
    keep_resolved = keep.resolve() if keep is not None else None
    now = time.time()
    if staging_base.is_dir():
        for entry in staging_base.iterdir():
            if not entry.is_dir():
                continue
            if _is_recent(entry, now):
                # Someone else's live install (see _STAGING_ORPHAN_MIN_AGE_S).
                continue
            if not entry.name.startswith(_STAGING_PREFIX):
                # Only sweep what this module created. A concurrent install's
                # validate copy also lives here (see
                # load_package_manifest_from_dir) and deleting it mid-copy is
                # exactly the race this guard exists to prevent.
                continue
            if keep_resolved is not None and entry.resolve() == keep_resolved:
                continue
            try:
                shutil.rmtree(entry, ignore_errors=True)
            except Exception:  # noqa: BLE001 — cleanup must never crash install
                log.warning("Failed to purge stale staging dir %s", entry, exc_info=True)

    legacy_base = user_packages_dir(user_key)
    if legacy_base.is_dir():
        for entry in legacy_base.iterdir():
            if not entry.is_dir():
                continue
            if not entry.name.startswith(".staging-") and not entry.name.startswith(".stage-"):
                continue
            if _is_recent(entry, now):
                continue
            try:
                shutil.rmtree(entry, ignore_errors=True)
            except Exception:  # noqa: BLE001
                log.warning("Failed to purge legacy staging dir %s", entry, exc_info=True)


def refuse_a_module_name_in_use(user_key: str, package_root: Path, manifest) -> None:
    """Raise :class:`InstallerError` when the package at *package_root* ships a
    Python module another package in *user_key*'s store ships, naming both
    packages and the module (#468).

    The package's own other majors are not another package: a node runs with
    its own package's modules only, so two majors of one package can keep the
    same module names. Called by :func:`install_package_from_archive` under the
    store lock, over the unlocked store walk (``store_reads._store_index``).
    """
    names = packages_python_modules.module_names(package_root, manifest)
    if not names:
        return
    for dir_name, other in packages_store_reads._store_index(user_key).items():
        if dir_name.rsplit("@", 1)[0] == manifest.package_id or isinstance(other, Exception):
            continue
        shared = sorted(names & packages_python_modules.module_names(package_dir(user_key, dir_name), other))
        if shared:
            raise InstallerError(
                f"package {manifest.dir_name} ships the Python module {shared[0]!r}, which the "
                f"installed package {dir_name} also ships. Two installed packages cannot ship "
                f"a module of the same name: rename the module in one of them, or remove "
                f"{dir_name} first."
            )


def install_package_from_archive(
    user_key: str,
    archive: bytes | IO[bytes],
    *,
    replace: bool = False,
    from_catalog: bool = False,
    take_back: bool = True,
    putting_back: bool = False,
    check_needs: bool = False,
) -> InstallResult:
    """Install (or replace) a ``.curio.zip`` archive for *user_key*.

    Steps:

    1. Open the bytes as a ZipFile (memory-only, no disk roundtrip).
    2. Extract everything into a tmp dir under the per-user package store
       — never the final destination. This means a half-broken archive
       can't leave a corrupted package on disk.
    3. Load + validate the manifest from the tmp dir.
    4. Cross-check the manifest's ``<packageId>@<major>`` against the
       final destination directory name; refuse if a package at that
       coordinate is already installed unless ``replace=True``.
    5. Compute SHA-256 integrity of every shipped file and write
       ``integrity.json`` inside the package root.
    6. Atomically move the tmp dir to the final destination.
    7. Pin the backend entry, or clear an old pin for a copy with none
       (``backend_runtime.record_entry_pin``).
    8. Take back a replaced copy's dependency overlay (:func:`take_back_the_overlay_it_replaced`), held as
       :func:`hold_the_overlay_for_its_new_copy` says, then its libraries (:func:`take_back_what_it_replaced`).

    Parameters
    ----------
    user_key:
        Either ``"guest"`` or a numeric user id (validated by the
        storage layer's :func:`user_packages_dir`).
    archive:
        The raw zip bytes, or an open binary stream. The stream is
        rewound to 0 before reading.
    replace:
        When ``True``, an existing ``<packageId>@<major>`` directory for
        *user_key* is removed first. Default ``False`` — repeat installs
        of the same coordinate raise.
    from_catalog:
        ``True`` when the archive is the shared catalog's copy, which keeps
        the store copy on the catalog's refresh track (#194). Everything
        else is the user's own content, and the seeder leaves it alone (#564).
    take_back:
        Whether the libraries of a copy it replaces are taken back at once
        (:func:`take_back_what_it_replaced`): all but an applied build. Its
        dependency overlay goes either way.
    putting_back:
        ``True`` for a rollback's backup, the copy the store held: it goes
        back with a backend part even where this Curio refuses new ones.
    check_needs:
        ``True`` for Import package: a package it needs that neither the store nor the catalog has
        refuses it (409) before anything lands (``package_dependencies.packages_to_add``).

    Returns
    -------
    InstallResult
        ``manifest`` (the validated :class:`PackageManifest`),
        ``integrity`` (the ``{relative_path: sha256_hex}`` map),
        ``replaced_existing`` (whether *replace* actually displaced an
        existing package), and ``replaced_libraries`` (that copy's).

    Raises
    ------
    InstallerError
        Archive is malformed, paths are unsafe, manifest is invalid,
        size cap exceeded, destination already exists and
        ``replace=False``, or the package has a backend part where this
        Curio runs no package's server code (:func:`_staged_manifest`).
    """
    with contextlib.ExitStack() as overlay_held, _open_archive(archive) as zf:
        # Stage extraction in a tmp dir **outside** the user's package
        # store. Writing ``.py`` templates into ``<user>/packages/`` would
        # trigger Werkzeug's watchdog reloader mid-install and kill the
        # response before the atomic move completes (which is exactly
        # the "Failed to fetch" install bug this layout fixes). The
        # sibling ``.package-staging/`` directory is on the same
        # filesystem so :func:`os.replace` still moves atomically.
        user_packages_dir(user_key).mkdir(parents=True, exist_ok=True)
        staging_base = user_package_staging_dir(user_key)
        staging_base.mkdir(parents=True, exist_ok=True)
        # Claim our own staging dir BEFORE sweeping, then exclude it: the sweep
        # is indiscriminate, and a concurrent install must not delete a tree that
        # is still being extracted.
        staging_root = Path(tempfile.mkdtemp(prefix=_STAGING_PREFIX, dir=str(staging_base)))
        _purge_stale_staging(user_key, keep=staging_root)
        try:
            _extract_into(zf, staging_root)
            manifest = _staged_manifest(staging_root, putting_back=putting_back, from_catalog=from_catalog)

            dir_name = manifest.dir_name
            if not PACKAGE_DIR_RE.match(dir_name):
                raise InstallerError(f"manifest derives malformed package dir name {dir_name!r}")
            if check_needs:
                packages_dependencies.packages_to_add(user_key, dir_name, manifest=manifest)

            final_dest = package_dir(user_key, dir_name)
            merge_missing_manifest_created_at(staging_root)
            integrity = _build_integrity(staging_root)
            (staging_root / "integrity.json").write_text(
                json.dumps({"sha256": integrity}, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            if replace and packages_backend_runtime.builds_an_overlay(manifest):
                hold_the_overlay_for_its_new_copy(overlay_held, user_key, dir_name)
            # Replace and record under the store lock (memo dev/99), the one
            # the seeder swaps under: a reader never sees the package missing
            # between the rmtree and the move, and a seeding pass cannot decide
            # to refresh the old copy and then swap it in over this one.
            with package_seed_lock(user_key):
                refuse_a_module_name_in_use(user_key, staging_root, manifest)
                replaced_libraries = _out_of_the_way(user_key, dir_name, final_dest, replace=replace)
                staging_root.replace(final_dest)
                _touch_manifest_for_install_recency(final_dest)
                merged_manifest = load_package_manifest(final_dest)
                # An explicit (re)install supersedes any prior uninstall
                # tombstone the dev seeder might otherwise honour, and says where
                # this copy came from: the seeder refreshes a catalog copy nobody
                # has changed, and never the user's own content (#564).
                try:
                    seed_state.mark_installed(
                        user_key, dir_name,
                        catalog_copy=seed_state.copy_digest(integrity) if from_catalog else None,
                    )
                except Exception:  # noqa: BLE001: bookkeeping is best-effort
                    log.exception("Failed to record the install of %s/%s", user_key, dir_name)

            result = InstallResult(
                manifest=merged_manifest,
                integrity=integrity,
                replaced_existing=replaced_libraries is not None,
                replaced_libraries=replaced_libraries or frozenset(),
            )
        except Exception:
            shutil.rmtree(staging_root, ignore_errors=True)
            raise
        # Every install pins its backend entry here (step 7) once its files land, the copy a rollback puts
        # back among them: a handler's call checks its entry against the pin (memo dev/91).
        packages_backend_runtime.record_entry_pin(user_key, result.manifest.dir_name)
        if result.replaced_existing:  # once the store lock, a leaf the take-backs take, is let go
            take_back_the_overlay_it_replaced(user_key, result.manifest.dir_name)
    # Once the overlay is let go: where node code imports from comes before it in the locks' order.
    if result.replaced_existing and take_back:
        take_back_what_it_replaced(user_key, result.replaced_libraries)
    return result


def _open_archive(archive: bytes | IO[bytes]) -> zipfile.ZipFile:
    """Step 1 of :func:`install_package_from_archive`: *archive*, its bytes or
    a stream, opened as a zip from its start once its list of members takes
    at most ``safe_archive.MAX_ZIP_DIRECTORY_BYTES``
    (``safe_archive.open_zip``), else refused in its words."""
    if isinstance(archive, (bytes, bytearray)):
        stream: IO[bytes] = io.BytesIO(archive)
    else:
        stream = archive
        with contextlib.suppress(AttributeError, OSError):
            stream.seek(0)

    try:
        return safe_archive.open_zip(stream)
    except safe_archive.ArchiveRefused as exc:
        raise InstallerError(str(exc)) from exc
    except zipfile.BadZipFile as exc:
        raise InstallerError(f"archive is not a valid zip: {exc}") from exc


#: Why an install refuses a model package whose ``fetch`` names the URL each
#: file downloads from, which only a package Curio ships may name.
FETCH_BY_URL_REFUSED = (
    "{name} names the URLs its model's weights download from, which only a model package Curio ships "
    "may do, so it cannot be added to an account's packages"
)


def _staged_manifest(staged: Path, *, putting_back: bool, from_catalog: bool):
    """The manifest of the package extracted into *staged*. Raises
    :class:`InstallerError` for one that does not load; but for a copy put
    back, for one with a backend part where this Curio runs no package's
    server code (``server_code.refusal_for``); and but for a copy of the
    catalog's (*from_catalog*) or one put back, for a model package whose
    ``fetch`` names the URL each file downloads from (``model_fetch.py``'s
    URL form, :data:`FETCH_BY_URL_REFUSED`), which only a package Curio
    ships may name. Every install path comes here, so each refuses such a
    package before anything lands in the store."""
    try:
        manifest = load_package_manifest_from_dir(staged)
    except ManifestError as exc:
        raise InstallerError(str(exc)) from exc
    refusal = None if putting_back else packages_server_code.refusal_for(manifest)
    if refusal:
        raise InstallerError(refusal)
    fetch = manifest.model.fetch if manifest.model is not None else None
    if fetch is not None and fetch.by_url and not (from_catalog or putting_back):
        raise InstallerError(FETCH_BY_URL_REFUSED.format(name=manifest.name or manifest.dir_name))
    return manifest


def _out_of_the_way(user_key: str, dir_name: str, final_dest: Path, *, replace: bool) -> frozenset[str] | None:
    """Take the copy of *dir_name* at *final_dest* out of the way of its
    install, under the store lock, when *replace* lets it: an
    ``InstallerError`` otherwise. Answers what that copy's install put where
    node code imports from (``libraries.node_libraries_of``), read before its
    files go, or None when the store held no copy."""
    if not final_dest.exists():
        return None
    if not replace:
        raise InstallerError(f"package {dir_name} already installed; pass replace=True to overwrite")
    libraries = frozenset(packages_libraries.node_libraries_of(user_key, dir_name))
    shutil.rmtree(final_dest)
    return libraries


def take_back_what_it_replaced(user_key: str, libraries) -> None:
    """After an install replaced a copy of a package in *user_key*'s store,
    or the seeder's refresh did (``seeding.seed_dev_packages``), what a
    removal of that copy gets: an install over a copy is a removal of it as
    much as an add of the new one, whichever path replaced it (an Update,
    Import package with replace, the wizard's Save and install, a model
    downloaded again, an applied build's rollback). *libraries*, those the
    copy's install put where node code imports from
    (``InstallResult.replaced_libraries``), are taken back when nothing asks
    for them now, and the account's tree gives way to the image
    (``libraries.take_back_after_a_removal``), before the caller installs the
    new version's. An applied build installs with ``take_back=False`` and
    calls this once it can no longer roll back
    (``builder/promotion.confirm_nodes_created``). The copy is replaced
    already and the install stands, so a failure is logged: libraries whose
    lock cannot be taken, or whose uninstall fails, go into the record of
    what take-backs left, and the next start takes them back
    (``libraries.take_back_what_was_left``, ``test_left_behind.py``)."""
    try:
        packages_libraries.take_back_after_a_removal(user_key, libraries)
    except Exception:  # noqa: BLE001 - the new copy is in place, and its install must stand
        log.warning("Could not take back the libraries %s of a copy an install replaced for %s",
                    sorted(libraries), user_key, exc_info=True)


def take_back_the_overlay_it_replaced(user_key: str, dir_name: str) -> None:
    """After an install replaced the copy of *dir_name* in *user_key*'s
    store, or the seeder's refresh did (``seeding.seed_dev_packages``), take
    back the dependency overlay that copy's install built
    (``backend_runtime.take_back_overlay``), before the new version's
    provision builds its own. A version whose handlers declare no libraries
    builds none (``provisioning.provision_python_deps``), and its handlers
    imported from the overlay of the version it replaced
    (``test_user_node_envs.py``'s ``TestAnInstallOverACopyTakesBackItsOverlay``).

    Every install over a copy takes it back at once, whatever path made
    it: an Update, Import package with replace, the wizard's Save and
    install, a model downloaded again, an applied build, whose own
    provision then builds the new version's, and its rollback's put-back,
    after which the version put back has no overlay until its next
    provision builds it again, as after a failed rebuild
    (``backend_runtime.build_overlay``). Where the new copy's provision
    builds an overlay, the install holds it from before the swap until this
    take-back (:func:`hold_the_overlay_for_its_new_copy`), so this
    take-back never removes what that provision builds.

    An overlay whose lock cannot be taken, or that cannot be removed, stays
    in the record of what take-backs left: no handler's call imports from
    it, a provision of the package builds it again, and the next start
    takes it back (``backend_runtime.built_overlay``,
    ``libraries.take_back_what_was_left``). The copy is replaced already and
    the install stands, so a failure is logged."""
    try:
        packages_backend_runtime.take_back_overlay(user_key, dir_name)
    except Exception:  # noqa: BLE001 - the new copy is in place, and its install must stand
        log.warning("Could not take back the dependency overlay of the copy of %s an install replaced for %s",
                    dir_name, user_key, exc_info=True)


def hold_the_overlay_for_its_new_copy(held: contextlib.ExitStack, user_key: str, dir_name: str) -> None:
    """Hold, in *held*, the dependency overlay of the account *user_key*'s
    package *dir_name* as a build of it holds it (``pip_runner.holding_tree``),
    for a copy of the package that goes in place of the store's and whose
    provision builds an overlay (``backend_runtime.builds_an_overlay``): an
    install over a copy (:func:`install_package_from_archive`) and the
    seeder's refresh (``seeding.seed_dev_packages``) hold it from before the
    swap until the take-back of the overlay the replaced copy's install
    built (:func:`take_back_the_overlay_it_replaced`). A provision of the new
    copy from another request once it is in place, which holds the overlay
    from its check through its build (``provisioning.provision_python_deps``),
    then checks and builds after that take-back, which does not remove what
    it builds (``test_user_node_envs.py``'s
    ``TestAnOverlayAProvisionOfTheNewCopyBuilds``).
    A new copy whose provision builds no overlay needs no hold: no build of
    it comes, and the take-back removes only what the replaced copy's
    builds made.

    The hold comes before the store lock in the locks' order, and after
    where node code imports from, so the take-back of the replaced copy's
    libraries (:func:`take_back_what_it_replaced`) comes once it is let go.
    It is taken whether an overlay is there or not, making its lock's file,
    which the new copy's provision makes anyway. When its lock cannot be
    taken (an ``OSError``, as one where the lock's file opens), which is
    logged, the copy goes in place without it: the take-back after the swap
    meets the same lock, and the overlay stays in the record of what
    take-backs left
    (``test_an_update_whose_hold_cannot_be_taken_lands_and_leaves_the_old_overlay_in_the_record``)."""
    overlay = packages_backend_runtime.overlay_dir_for(user_key, dir_name)
    try:
        held.enter_context(packages_pip_runner.holding_tree(overlay))
    except OSError:
        log.warning("Could not hold the dependency overlay of %s for account %s before its copy is replaced: its "
                    "take-back tries again", dir_name, user_key, exc_info=True)


def uninstall_package(user_key: str, dir_name: str) -> bool:
    """Remove ``<user>/packages/<dir_name>``. Returns ``True`` if anything was deleted.

    Also drops a tombstone in the per-user seed-state file so the dev
    seeder (see :mod:`.seed`) does not resurrect this package on the next
    backend hot-reload — that "uninstall isn't sticky" bug is the
    regression this side-effect exists to prevent.
    """
    target = package_dir(user_key, dir_name)
    with package_seed_lock(user_key):  # memo dev/99: the seeder's lock
        if not target.exists():
            return False
        shutil.rmtree(target)
        try:
            seed_state.mark_uninstalled(user_key, dir_name)
        except Exception:  # noqa: BLE001: never block uninstall on bookkeeping
            log.exception("Failed to record uninstall tombstone for %s/%s", user_key, dir_name)
    return True


def take_back_copy(user_key: str, dir_name: str) -> bool:
    """Remove ``<user>/packages/<dir_name>``, a copy an add made that is the
    add's to take back, with its backend residue and its seed record. Unlike
    :func:`uninstall_package` it leaves no tombstone: nobody uninstalled the
    package, so the seeder may copy it in again when the examples come to
    need it. Returns ``True`` if anything was deleted.

    The package's dependency overlay is held from before the copy goes
    (``backend_runtime.holding_the_overlay``): when its lock cannot be taken,
    the ``OSError`` goes on before the copy changes, and the take-off of a
    guest package keeps it in its record for a later start
    (``guest_packages._take_off``, ``test_user_node_envs.py``'s
    ``TestAnOverlayWhoseLockCannotBeTaken``)."""
    target = package_dir(user_key, dir_name)
    with packages_backend_runtime.holding_the_overlay(user_key, dir_name):
        with package_seed_lock(user_key):  # memo dev/99: the seeder's lock
            removed = target.exists()
            if removed:
                shutil.rmtree(target)
            seed_state.clear(user_key, dir_name)
        packages_backend_runtime.remove_backend_residue(user_key, dir_name)
    return removed


def install_package_from_directory(
    user_key: str,
    source_dir: Path,
    *,
    replace: bool = False,
) -> InstallResult:
    """Install a package from a directory on disk (committed catalog entry).

    ``POST /api/packages/catalog/install`` copies from
    ``<repo_root>/packages/<packageId>@<major>/`` into the user's package
    store by re-zipping and reusing :func:`install_package_from_archive` — same
    validation and integrity hashing as sideload. No separate download
    service is required until a hosted registry exists.

    The implementation funnels through :func:`install_package_from_archive`
    so the manifest validator, size caps, and integrity-hash writer are
    all the same code path the sideload uses. The archive is written to disk
    and read from there, never held in memory.

    A model package's copy leaves out its ``models/``: shipped weights are
    read where they ship (``model_packages``), never copied into a store.
    """
    if not source_dir.is_dir():
        raise InstallerError(f"catalog source {source_dir} is not a directory")
    with staging_scratch(user_key) as scratch:
        zipped = zip_package_tree_to(
            source_dir, scratch / "package.curio.zip",
            leave_out_weights=packages_model_packages.is_model_package(source_dir),
        )
        with open(zipped, "rb") as stream:
            return install_package_from_archive(user_key, stream, replace=replace, from_catalog=True)


def _new_staging_folder(user_key: str) -> Path:
    """A new folder for one archive on its way in or out. It is under the
    user's ``.package-staging/``, on the store's file system and named as an
    install's staging is, so a crash leaves nothing the next install's sweep
    (:func:`_purge_stale_staging`) does not remove."""
    base = user_package_staging_dir(user_key)
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=_STAGING_PREFIX, dir=str(base)))


@contextlib.contextmanager
def staging_scratch(user_key: str) -> Iterator[Path]:
    """:func:`_new_staging_folder`, removed afterwards."""
    folder = _new_staging_folder(user_key)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def download_folder(user_key: str) -> tuple[Path, Callable[[], None]]:
    """:func:`_new_staging_folder`, for an archive a download sends, and the
    call that removes it and what it holds. That call may be made again: a
    download makes it as soon as its response holds the archive open, and
    again when the response ends (``sent_files.folder_removed_once_open``)."""
    folder = _new_staging_folder(user_key)

    def remove() -> None:
        shutil.rmtree(folder, ignore_errors=True)

    return folder, remove


def _export_source(user_key: str, dir_name: str, catalog_root: Path | None) -> Path:
    target = package_dir(user_key, dir_name)
    if target.is_dir():
        return target
    if catalog_root is not None:
        base = catalog_root.resolve()
        candidate = (base / dir_name).resolve()
        if is_within(candidate, base) and (candidate / "manifest.json").is_file():
            return candidate
        raise InstallerError(f"package {dir_name} is neither installed nor in the catalog")
    raise InstallerError(f"package {dir_name} is not installed")


def export_package_archive_to(
    user_key: str,
    dir_name: str,
    target: Path,
    *,
    catalog_root: Path | None = None,
) -> Path:
    """Repackage a package back into a deterministic ``.curio.zip``, written
    to *target*, file by file. Returns *target*.

    Useful for the factory ("Export package" button) and for migrating an
    installed package from one user to another. The archive layout matches
    the one :func:`install_package_from_archive` accepts, so a round-trip
    install -> export -> install is lossless.

    The user's own store copy is preferred. When the account has never
    installed the package but it is in the committed catalog (*catalog_root*),
    the catalog copy is exported instead: the Node Catalog page offers "View
    details -> Export" on every row it lists, and a row the user had not added
    answered ``package X is not installed`` - true, and useless from a page
    whose whole point is that the package is right there (#275).

    A model package goes out with its weights: a user's copy of a shipped one
    holds none, so they come from where they ship, downloaded first on a pip
    install (``model_packages.export_weights_folder``, which raises
    :class:`~.model_packages.ModelWeightsUnavailable`).
    """
    source = _export_source(user_key, dir_name, catalog_root)
    weights = packages_model_packages.export_weights_folder(source)
    return zip_package_tree_to(source, target, weights_dir=weights)


def export_package_archive(
    user_key: str,
    dir_name: str,
    *,
    catalog_root: Path | None = None,
) -> bytes:
    """:func:`export_package_archive_to`'s archive, as bytes."""
    with tempfile.TemporaryDirectory(prefix="curio-export-") as folder:
        return export_package_archive_to(
            user_key, dir_name, Path(folder) / "package.curio.zip", catalog_root=catalog_root,
        ).read_bytes()


def _ensure_user_store_install(user_key: str, dir_name: str, *, libraries: bool = True) -> InstallOutcome:
    """Copy *dir_name* from the shared catalog when it is missing, with each
    package it needs (``dependencies.packages``, and theirs in turn) that the
    store lacks, install the python deps each declares, and report whether
    they import. Without *libraries* nothing is installed or probed: the
    copies land as an add makes them, and their libraries are the launcher's,
    as a guest package's are (``guest_packages``).

    The pip step runs synchronously inside the request — heavy installs like
    ``torch`` can take many minutes (see :mod:`.pip_runner`). The Install button
    stays in its busy state for the whole duration. If pip fails the catalog
    copy is rolled back so a retry can re-attempt cleanly.

    Already-installed is answered, not skipped: the caller's real question is
    "can the user use this package now", and a package that has sat in the store
    for a week can have had its library broken under it since. For a host-routed
    package that costs one memo lookup after the first probe in the process; a
    backend-bearing one re-probes its overlay, which is deliberately unmemoised
    (see :func:`_declared_import_failures`).

    Every package it needs is resolved before anything is copied
    (``package_dependencies.packages_to_add``), so a package that neither the
    store nor the catalog holds at a version its entry allows refuses the whole
    add, naming both. A package the store holds is kept as it is, and one
    already installed still brings the packages it needs that the store lacks.
    The packages it needs land first; when one fails, every copy this call made
    is taken back (:func:`_copy_from_catalog`). ``InstallOutcome.packages`` is
    the package with every package it needs, for the caller's lockfile.
    """
    copy_it = not packages_store_reads._is_installed_in_user_store(user_key, dir_name)
    if copy_it:
        # Before the copy, not in provision_python_deps: a refusal there leaves
        # the files in the store, and the next call takes the other branch (#451).
        packages_provisioning.assert_may_install()
        _catalog_copy(dir_name)
    needed = packages_dependencies.packages_to_add(user_key, dir_name)
    missing = [
        other for other in needed
        if other != dir_name and not packages_store_reads._is_installed_in_user_store(user_key, other)
    ]
    if missing and not copy_it:
        packages_provisioning.assert_may_install()
    added = _copy_from_catalog(user_key, missing + ([dir_name] if copy_it else []), libraries=libraries)
    import_errors = dict(added.import_errors)
    if not copy_it and libraries:
        import_errors.update(packages_provisioning._declared_import_failures(user_key, dir_name))
    return InstallOutcome(
        copied=copy_it,
        installed=added.installed,
        import_errors=import_errors,
        packages=tuple(needed),
    )


def _catalog_copy(dir_name: str) -> Path:
    """The shared catalog's copy of *dir_name*; a 404 when it has none."""
    src = packages_catalog_dir.catalog_root() / dir_name
    if not src.is_dir():
        raise PackageServiceError(
            f"catalog has no package {dir_name}", 404,
        )
    return src


def _copy_from_catalog(user_key: str, dir_names: list[str], *, libraries: bool = True) -> InstallOutcome:
    """Copy each of *dir_names* from the shared catalog, in order, and install
    the python deps each declares, unless *libraries* is false. When one
    fails, every copy this call made is taken back before the failure is
    raised: an add lands whole or not at all. ``installed`` and
    ``import_errors`` are every copy's."""
    copied: list[str] = []
    installed: set[str] = set()
    import_errors: dict[str, str] = {}
    try:
        for dir_name in dir_names:
            outcome = _copy_one_from_catalog(user_key, dir_name, libraries=libraries)
            copied.append(dir_name)
            installed.update(outcome.installed)
            import_errors.update(outcome.import_errors)
    except Exception:
        for dir_name in reversed(copied):
            _take_back(user_key, dir_name, libraries=libraries)
        raise
    return InstallOutcome(copied=bool(copied), installed=sorted(installed), import_errors=import_errors)


def _copy_one_from_catalog(user_key: str, dir_name: str, *, libraries: bool = True) -> InstallOutcome:
    """Copy *dir_name* from the shared catalog and install the python deps its
    manifest declares, unless *libraries* is false; when pip fails, or one is
    declared in a way it does not read, the copy is taken back."""
    src = _catalog_copy(dir_name)
    try:
        result = install_package_from_directory(user_key, src, replace=False)
    except InstallerError as exc:
        raise PackageServiceError(str(exc)) from exc

    if not libraries:
        return InstallOutcome()
    try:
        return packages_provisioning.provision_python_deps(user_key, dir_name, result.manifest)
    except (PipInstallError, PipSpecError, packages_backend_runtime.BackendRuntimeError) as exc:
        # Roll the just-installed files back so the user-store doesn't show a
        # package that's unusable. Best-effort: log + continue on cleanup
        # failure (the original error is the one we surface).
        #
        # Reserved for pip actually failing. A library that installed and
        # cannot be imported never reaches here — undoing the install over an
        # environment problem the user has to fix anyway would only take away
        # the package that named the problem.
        _take_back(user_key, dir_name)
        raise PackageServiceError(
            f"package files installed but its dependencies failed: {exc}",
        ) from exc


def _take_back(user_key: str, dir_name: str, *, libraries: bool = True) -> None:
    """Remove a copy an install made, with its backend residue and its seed
    record. Best-effort: a cleanup failure is logged, and the failure that
    asked for the cleanup is the one the caller raises. An overlay whose
    lock cannot be taken stays, and the pin and the seed record still go
    (``backend_runtime.remove_backend_residue``, ``test_user_node_envs.py``'s
    ``TestAnOverlayWhoseLockCannotBeTaken``). Where that overlay is one the
    add built for a package it copied before the one that failed, it stays
    after the package's copy goes, in the record of what take-backs left
    (``backend_runtime.take_back_overlay``): no handler's call imports from
    it, a retry of the add builds it again and one that fails again takes
    it back (``TestAnOverlayAnAddsTakeBackLeft``), and the next start takes
    back one no retry came for (``test_left_behind.py``).

    With *libraries*, when the add installed the copy's libraries, the copy
    then gets what a removal gets: the libraries its install put where node
    code imports from, read before its files go, are taken back when nothing
    asks for them now, or written into that record when they cannot be
    (``libraries.take_back_after_a_removal``, ``test_left_behind.py``'s
    ``TestAnAddsTakeBackOfItsCopies``)."""
    its_libraries = packages_libraries.node_libraries_of(user_key, dir_name) if libraries else set()
    try:
        shutil.rmtree(package_dir(user_key, dir_name), ignore_errors=True)
        packages_backend_runtime.remove_backend_residue(user_key, dir_name)
        seed_state.clear(user_key, dir_name)
    except Exception:  # noqa: BLE001
        log.warning("Failed to roll back %s after dep failure", dir_name, exc_info=True)
    if its_libraries:
        try:
            packages_libraries.take_back_after_a_removal(user_key, its_libraries)
        except Exception:  # noqa: BLE001 - the copy is gone, and the failure that asked for this is the one raised
            log.warning("Could not take back the libraries of %s after its add failed", dir_name, exc_info=True)


def install_to_store(user_key: str, dir_name: str) -> InstallOutcome:
    """Install *dir_name* into the user's package store (+ its python deps),
    without touching any project lockfile.

    Used by the workflow-deps auto-install: a freshly loaded/imported
    dataflow has no project to scope a lockfile to, but installing the
    owning package into the store is enough to make it show as installed
    (catalog drawer / libraries menu key off the store) and to provision
    its libraries + nodes. Raises :class:`PackageServiceError` on failure
    (catalog miss, pip failure); ``InstallOutcome.copied`` says whether a copy
    was performed, and ``.import_errors`` whether the libraries actually work.

    If the package is already in the store, its declared python deps are
    re-ensured (idempotent pip run) — this repairs the case where a lib was
    pip-uninstalled out from under an installed package. The repair routes by
    the same rule the original install did, so a backend-bearing package's
    overlay is rebuilt rather than its deps being quietly redirected at the
    host interpreter its handlers never import from. The packages it needs
    (``dependencies.packages``) that the store lacks are copied in too, as an
    add copies them (:func:`_ensure_user_store_install`).
    """
    packages_provisioning.assert_may_install()

    if not PACKAGE_DIR_RE.match(dir_name):
        raise PackageServiceError(f"invalid dirName: {dir_name!r}")
    if not packages_store_reads._is_installed_in_user_store(user_key, dir_name):
        return _ensure_user_store_install(user_key, dir_name)
    # Already in the store — repair any declared dep that isn't present.
    manifest = packages_store_reads._read_manifest(user_key, dir_name)
    if manifest is None:
        return InstallOutcome()
    needed = packages_dependencies.packages_to_add(user_key, dir_name)

    try:
        repaired = packages_provisioning.provision_python_deps(user_key, dir_name, manifest)
    except (PipInstallError, packages_backend_runtime.BackendRuntimeError) as exc:
        raise PackageServiceError(f"pip install failed: {exc}", 502) from exc
    brought = _copy_the_missing(user_key, dir_name, needed)
    return InstallOutcome(
        installed=sorted({*repaired.installed, *brought.installed}),
        import_errors={**brought.import_errors, **repaired.import_errors},
        packages=tuple(needed),
    )


def _the_missing(user_key: str, dir_name: str, needed: list[str]) -> list[str]:
    """Each of *needed*, the packages *dir_name* needs, but *dir_name* and
    those the store holds."""
    return [
        other for other in needed
        if other != dir_name and not packages_store_reads._is_installed_in_user_store(user_key, other)
    ]


def _copy_the_missing(user_key: str, dir_name: str, needed: list[str]) -> InstallOutcome:
    """:func:`_copy_from_catalog` of :func:`_the_missing`."""
    return _copy_from_catalog(user_key, _the_missing(user_key, dir_name, needed))


def bring_needed_packages(user_key: str, dir_name: str, *, its_catalog_copy: bool = False) -> InstallOutcome:
    """Copy from the shared catalog each package *dir_name*, which the store
    holds, needs (``dependencies.packages``, and theirs in turn) that the
    store lacks, with the python deps each declares, those it needs first, as
    ``install_to_store`` brings them: what an imported package or a model
    downloaded from the Discovery Catalog needs, its node's code importing
    their modules (:func:`install_what_it_needs`). With *its_catalog_copy*,
    what the catalog's copy of *dir_name* needs, which the store need not
    hold and which is not copied itself. A package neither the
    store nor the catalog holds at a version its entry allows refuses the
    whole step (a ``PackageServiceError``, 409); when one copy fails, every
    copy this call made is taken back. ``packages`` is *dir_name* with every
    package it needs."""
    packages_provisioning.assert_may_install()
    needed = packages_dependencies.packages_to_add(user_key, dir_name, its_catalog_copy=its_catalog_copy)
    brought = _copy_the_missing(user_key, dir_name, needed)
    return InstallOutcome(
        copied=brought.copied,
        installed=brought.installed,
        import_errors=brought.import_errors,
        packages=tuple(needed),
    )


def install_what_it_needs(user_key: str, manifest: PackageManifest) -> dict:
    """Install what the package *manifest*, whose files an install just put
    in the store, needs: each package it names in ``dependencies.packages``
    that the store lacks, from the shared catalog, with that package's
    libraries (:func:`bring_needed_packages`), then the libraries it declares.
    Reported, not raised, since its files are in
    (``provisioning.provision_declared_deps``): a package that cannot be had
    is the report's ``dependencyError``."""
    dir_name = manifest.dir_name
    try:
        brought = bring_needed_packages(user_key, dir_name)
    except PackageServiceError as exc:
        report = packages_provisioning.provision_declared_deps(user_key, dir_name, manifest)
        return {**report, "dependencyError": str(exc)}
    report = packages_provisioning.provision_declared_deps(user_key, dir_name, manifest)
    return packages_provisioning.with_brought(report, brought)


def install_from_catalog(user_key: str, dir_name: str, *, replace: bool) -> tuple[InstallResult, InstallOutcome]:
    """Install a catalog package by its on-disk directory name, for its one
    caller, the catalog route ``POST /api/packages/catalog/install``: the
    Node and Model Catalogs' Update sends it with ``replace``, and a skill
    evaluation's worker sends it without, over HTTP, for each model the
    evaluation's account is to hold (``skill_eval_worker._hold_models``).
    Copies ``<repo_root>/packages/<dir_name>/`` into the user's store through the same
    validator, size caps and integrity writer the sideload uses;
    ``InstallerError`` propagates. A missing catalog entry is a
    :class:`PackageServiceError` 404.

    The packages the catalog's copy names in ``dependencies.packages``, and
    theirs in turn, that the store lacks land first, with the python deps each
    declares, as an add brings them: an Update whose new version names a
    package anew brings it. They are resolved from that copy before anything
    is copied, so a package neither the store nor the catalog holds at a
    version its entry allows refuses the install (409) and nothing lands. When
    one of their copies fails, every copy this call made is taken back
    (:func:`_copy_from_catalog`), and so they are when the package's own copy
    fails. Answers the package's install and what the packages brought for it
    did (their libraries, for ``provisioning.with_brought``).

    An Update, which replaces the store's copy, is a removal of the version
    it replaced as much as an add of the new one, as every install over a
    copy is: the libraries the replaced version's install put where node
    code imports from are taken back when nothing asks for them now, and a
    copy in the account's tree that the new version's ranges let the image's
    win over goes at once, not at the next start
    (:func:`install_package_from_archive`, *take_back*). The dependency
    overlay the replaced version's install built goes too
    (:func:`take_back_the_overlay_it_replaced`). The caller installs the new
    version's libraries after, and builds its overlay, none for handlers
    that declare no libraries."""
    packages_provisioning.assert_may_install()
    src = packages_catalog_dir.catalog_root() / dir_name
    if not src.is_dir():
        raise PackageServiceError(f"catalog has no package {dir_name}", 404)
    needed = packages_dependencies.packages_to_add(user_key, dir_name, its_catalog_copy=True)
    missing = _the_missing(user_key, dir_name, needed)
    brought = _copy_from_catalog(user_key, missing)
    try:
        result = install_package_from_directory(user_key, src, replace=replace)
    except Exception:
        for other in reversed(missing):
            _take_back(user_key, other)
        raise
    return result, brought


def remove_package(user_key: str, dir_name: str) -> None:
    """Uninstall *dir_name* from the user store with its backend residue
    (dev/97: overlay, data dir, pin — the invocation ledger survives). The
    builtin is refused; a package that is not installed is a 404;
    ``PackageIdError`` propagates for a malformed name. The libraries its
    install put where node code imports from leave from there when nothing
    asks for them now and Curio put them there, as a removal from the
    package's last dataflow takes them back, and a copy in the account's tree
    that only the package needed, in front of an image library that meets
    every range left, goes too, as the next start would take it
    (``libraries.take_back_after_a_removal``).

    The package's dependency overlay is held from before its files go
    (``backend_runtime.holding_the_overlay``): when its lock cannot be
    taken, a 503 (:data:`PACKAGE_NOT_REMOVED`) says so, and the package, its
    residue and its libraries stay for a later removal, which takes back
    those libraries (``test_user_node_envs.py``'s
    ``TestAnOverlayWhoseLockCannotBeTaken``). So is where node code imports
    the package's libraries from, when it has libraries, until they are
    taken back (``libraries.holding_for_a_take_back``): when that lock
    cannot be taken, a 503 (``libraries.NOT_REMOVED``) says so, and the
    package and its libraries stay for a later removal, which takes them
    back (``TestARemovalWhoseLibrariesCannotBeLocked``). A package the store
    does not hold answers 404 before either lock is taken, and leaves no
    lock file of its overlay (``TestRemovingAPackageTheStoreDoesNotHold``),
    and neither does the removal of a package that has no overlay
    (``TestARemovalOfAPackageWithNoOverlay``)."""
    if dir_name.startswith(f"{BUILTIN_PACKAGE_ID}@"):
        raise PackageServiceError(f"{BUILTIN_PACKAGE_ID} is built-in and cannot be uninstalled", 400)
    # Read before its files go.
    its_libraries = packages_libraries.node_libraries_of(user_key, dir_name)
    if not package_dir(user_key, dir_name).exists():
        raise PackageServiceError("package not installed", 404)
    with packages_libraries.holding_for_a_take_back(user_key, dir_name, its_libraries):
        with contextlib.ExitStack() as held:
            hold = packages_backend_runtime.holding_the_overlay(user_key, dir_name)
            try:
                held.enter_context(hold)
            except OSError as exc:
                raise PackageServiceError(PACKAGE_NOT_REMOVED.format(dir_name=dir_name, error=exc), 503) from exc
            if not uninstall_package(user_key, dir_name):
                raise PackageServiceError("package not installed", 404)
            packages_backend_runtime.remove_backend_residue(user_key, dir_name)
        packages_libraries.take_back_after_a_removal(user_key, its_libraries)


def archive_file_for_download(user_key: str, dir_name: str) -> tuple[Path, Callable[[], None]]:
    """The archive a download answers with, written to a file in a folder of
    its own (:func:`download_folder`): the user's store copy, else the
    committed catalog copy (the catalog page exports every row it lists,
    #275). Returns the file and the call that removes its folder, which the
    route makes as soon as its response holds the file open. A package in
    neither place, or a malformed name, is a 404: to the caller it is not
    there. A model package's weights that cannot be had is a 502 saying why."""
    folder, cleanup = download_folder(user_key)
    try:
        path = export_package_archive_to(
            user_key, dir_name, folder / "package.curio.zip",
            catalog_root=packages_catalog_dir.catalog_root(),
        )
    except (InstallerError, PackageIdError) as exc:
        cleanup()
        raise PackageServiceError(str(exc), 404) from exc
    except BaseException:
        cleanup()
        raise
    return path, cleanup

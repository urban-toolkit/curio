"""Dependency provisioning for an installed package: pip-install what the manifest declares, route it host/overlay by the runtime's single rule, and report whether it imports.

Application layer of the packages package (memo dev/143, B2): cut from ``services.py``
by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``packages_<module>.name``) so a test that patches the owner is seen by
every caller, and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextlib
import logging
import sys
from dataclasses import (
    dataclass,
    field,
)

from flask import g, has_request_context

from utk_curio.backend.app.users.capabilities import package_install_refusal
from utk_curio.backend.app.packages.infrastructure import (
    backend_runtime as packages_backend_runtime,
    pip_runner as packages_pip_runner,
    server_code as packages_server_code,
)
from utk_curio.backend.app.packages.infrastructure.pip_runner import (
    PipInstallError,
    PipSpecError,
)
from utk_curio.backend.app.packages.infrastructure.target_locks import target_lock
from utk_curio.backend.app.packages.application import store_reads as packages_store_reads
from utk_curio.backend.app.packages.domain.errors import PackageServiceError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class InstallOutcome:
    """What an install actually accomplished — every field a separate question.

    ``copied``        — were the package's files copied into the user store.
    ``installed``     — HOST distribution names pip installed or changed (the
                        dev/92 restart signal; overlay writes never split-brain
                        a running worker, so they stay out of it).
    ``import_errors`` — ``{distribution: reason}`` for a declared library that
                        pip counts as satisfied and that cannot in fact be
                        imported.

    ``packages`` is the package and every package it needs
    (``dependencies.packages``), those it needs first: what a dataflow that
    adds it records in its lockfile. It is empty when the step did not resolve
    them.

    ``import_errors`` exists because pip exiting 0 is not the library working. A
    wheel whose native extension cannot load records a perfectly good version,
    so ``_is_satisfied`` says yes, pip reports "already satisfied" and changes
    nothing, and every layer above reads that as success — until a node runs
    and raises. Answering it HERE, at the one seam every install path funnels
    through, is what stops the next route from having to remember to ask.
    """

    copied: bool = False
    installed: list[str] = field(default_factory=list)
    import_errors: dict[str, str] = field(default_factory=dict)
    packages: tuple[str, ...] = ()


def _import_failures_or_silence(deps, overlay_dir=None, account=None) -> dict[str, str]:
    """The import probe with its own failure demoted to silence.

    A probe is a diagnostic. The install it reports on already happened, so
    letting the diagnostic's own crash fail the request would be the tail
    wagging the dog — and would turn an environment without subprocesses into
    an environment without installs.

    The probe of *overlay_dir* is for *account*, the storage key of the
    account whose overlay it is (``pip_runner.for_account``).
    """
    if not deps:
        return {}
    try:
        if overlay_dir is not None:
            with packages_pip_runner.for_account(account):
                return packages_pip_runner.import_failures_in(deps, str(overlay_dir))
        return packages_pip_runner.import_failures(deps)
    except Exception:  # noqa: BLE001 — a probe failure must not fail the install
        log.warning("import probe failed for %s", sorted(deps), exc_info=True)
        return {}


def _declared_import_failures(
    user_key: str, dir_name: str, manifest=None,
) -> dict[str, str]:
    """``{distribution: reason}`` for *dir_name*'s declared python deps that
    cannot be imported — asked in whichever environment they were installed to.

    Routed by the SAME rule that decided where they went
    (:func:`backend_runtime.dep_destinations`), because the two answers have to
    agree: probing the host for an overlay-only dep would report every one of
    them "not installed", which is a fabricated failure, and probing only the
    host for a backend-bearing package would vouch for libraries nobody checked.

    An overlay that was never built is REPORTED, not probed: reaching that
    branch means the manifest declares these deps and routes them to an overlay,
    so a missing directory is precisely the state in which the package's
    handlers cannot import them. Probing it would report the same thing less
    clearly; staying quiet would be a clean bill of health nobody earned.

    Empty when nothing is declared: the probe costs a subprocess and ~19s of
    cold imports for the twelve builtin data-ops libraries, so it is never run
    speculatively. Repeat HOST probes within a process are memoised per
    ``(distribution, version)`` by :mod:`.pip_runner`; the OVERLAY probe is not
    — ``build_overlay`` wipes and rebuilds, so a repair can land without a
    version moving and a memo would answer from before it. A backend-bearing
    package therefore re-pays the subprocess on every call that reaches here.
    """
    if manifest is None:
        manifest = packages_store_reads._read_manifest(user_key, dir_name)
    if manifest is None:
        return {}
    deps = dict(manifest.python_deps or {})
    if not deps:
        return {}

    destination, _reason = packages_backend_runtime.dep_destinations(manifest)
    failures: dict[str, str] = {}
    # No handler imports the overlay where this Curio runs no package's
    # server code, so it is not asked about there.
    if destination in ("overlay", "both") and packages_server_code.runs_here():
        # An overlay a removal's take-back left is no copy's: not built.
        overlay = packages_backend_runtime.built_overlay(user_key, dir_name)
        if overlay is not None:
            failures.update(_import_failures_or_silence(deps, overlay_dir=overlay, account=user_key))
        else:
            # An overlay that was never built is a REPORTABLE failure, not a
            # silence. Reaching here means the manifest routes these deps to an
            # overlay and declares them, so a missing directory is exactly the
            # state where the package's handlers cannot import what they need -
            # the thing this seam exists to name. It happens: an offline
            # sideload builds the overlay, pip fails, and ``build_overlay``
            # rmtree's the half-build on the way out.
            #
            # Saying nothing here was the earlier choice, on the grounds that a
            # directory nothing wrote to has nothing to answer for. That is the
            # wrong way round: it is a clean bill of health nobody earned, on
            # the one shape where the libraries are hardest to reach.
            failures.update({
                name: f"{name} is not installed (this package's dependency "
                      f"overlay has not been built)"
                for name in sorted(deps)
            })
    if destination in ("host", "both"):
        # Host last, deliberately: for a "both" package a broken host copy is
        # the one the user can repair with a plain pip, so it is the reason
        # worth surfacing when both environments are broken.
        failures.update(_node_import_failures(user_key, deps))
    return failures


def _node_import_failures(user_key: str, deps) -> dict[str, str]:
    """*deps*' verdict where *user_key*'s node code imports them from: the
    shared interpreter, and under fork isolation the account's own tree in
    front of it, where :func:`provision_user_node_deps` installs what the
    shared interpreter lacks (#332). Asking only the shared interpreter about
    a library in the account's tree reports a working one as not installed.

    The shared interpreter is asked first, since its verdicts are memoised;
    only the libraries it fails go to the account's tree, whose probe is a
    subprocess every time (:func:`failures_in_node_code`)."""
    return failures_in_node_code(user_key, _import_failures_or_silence(deps))


def failures_in_node_code(user_key: str, failures: dict[str, str]) -> dict[str, str]:
    """Those of *failures*, the shared interpreter's verdict on some
    libraries, that *user_key*'s node code meets too: under fork isolation
    the account's own tree is in front of that interpreter, and its verdict
    on them is the one that counts."""
    if (failures and packages_backend_runtime.per_user_node_envs()
            and packages_backend_runtime.user_node_overlay_dir(user_key).is_dir()):
        return node_overlay_import_failures(user_key, sorted(failures))
    return failures


def _found_with(tree):
    """``finds(name, spec)``: whether code that imports from the shared
    interpreter, with the folder *tree* in front of it when there is one,
    finds the library *name* at a version the range *spec* accepts. The
    folder is read once, here, for every library asked about."""
    in_tree = {} if tree is None else packages_pip_runner.tree_versions(tree)

    def finds(name: str, spec: str) -> bool:
        version = packages_pip_runner.version_in_front(name, None, in_tree)
        return version is not None and packages_pip_runner.accepts(name, spec, version)

    return finds


def node_code_finds(user_key: str):
    """:func:`_found_with` for *user_key*'s node code, which under fork
    isolation has the account's own tree in front, as
    :func:`_node_import_failures` asks whether it imports."""
    return _found_with(packages_backend_runtime.user_node_overlay_dir(user_key)
                       if packages_backend_runtime.per_user_node_envs() else None)


def missing_libraries(user_key: str, dir_name: str, py_deps: dict, destination: str, finds) -> set[str]:
    """The names of *py_deps*, the python libraries the package *dir_name*
    declares, that are not there where its install put them, which
    *destination* says (:func:`backend_runtime.dep_destinations`): all of
    them while the overlay its handlers import from is not built, else each
    one the handlers do not find with it, as after an install that was cut
    short; and each one its nodes' code does not find (*finds*,
    :func:`node_code_finds`).

    An overlay is not asked about where this Curio runs no package's server
    code, as no install builds one there."""
    missing: set[str] = set()
    if destination in ("overlay", "both") and packages_server_code.runs_here():
        overlay = packages_backend_runtime.built_overlay(user_key, dir_name)
        handlers_find = overlay and _found_with(overlay)
        missing.update(name for name, spec in py_deps.items() if not (handlers_find and handlers_find(name, spec)))
    if destination in ("host", "both"):
        missing.update(name for name, spec in py_deps.items() if not finds(name, spec))
    return missing


def _overlay_import_failures(user_key: str, dir_name: str, deps):
    """The overlay's verdict on *deps*, or ``None`` when there is no overlay.

    ``None`` and ``{}`` are different answers and the caller needs both: nothing
    built yet (so build it) versus built and working (so leave it alone). A
    rebuild costs a full ``pip install --target`` and wipes first, so a working
    overlay must not be rebuilt just because someone asked again.

    Returned rather than reduced to a bool because the caller needs this exact
    verdict anyway — asking twice means two subprocesses of cold imports for one
    install, and the overlay probe is deliberately unmemoised.

    A probe that cannot run answers ``{}``: the overlay is left alone, and the
    diagnostic's own failure does not turn into destructive action.

    An overlay a removal's take-back left (``repositories/left_behind.py``)
    answers ``None`` too: it is no copy's, so it is built again
    (``backend_runtime.built_overlay``).
    """
    overlay = packages_backend_runtime.built_overlay(user_key, dir_name)
    if overlay is None:
        return None
    return _import_failures_or_silence(deps, overlay_dir=overlay, account=user_key)


#: ``target_locks`` name for a user's node overlay. An install and a delete
#: both rewrite one tree, so they take the same lock rather than racing.
NODE_OVERLAY_LOCK = "_node-overlay"


@contextlib.contextmanager
def holding_the_tree(overlay):
    """Hold *overlay*, an account's node libraries, as pip's runs into it
    hold it (``pip_runner.holding_tree``), for an install into it:
    :func:`provision_user_node_deps` and ``libraries.install_user_library``.

    An ``OSError`` of taking its lock, as one where the lock's file opens
    (``file_locks.interprocess_lock``), fails the install as pip failing
    does, ``PipInstallError``, which says why (``test_user_node_envs.py``'s
    ``TestALibraryFolderWhoseLockCannotBeTaken``). What the block it holds
    raises goes on as it is."""
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(packages_pip_runner.holding_tree(overlay))
        except OSError as exc:
            raise PipInstallError(f"the folder of this account's libraries could not be locked: {exc}") from exc
        yield


def provision_user_node_deps(
    user_key: str, py_deps: dict, failures: dict,
) -> list[str]:
    """Install *py_deps* into *user_key*'s node overlay; report what broke.

    Where every install of node libraries goes under fork isolation: a
    package's (:func:`provision_python_deps`) and an applied build's
    (``builder/promotion.py``). The shared interpreter is the image's and
    every account's, and nothing one account installs may move it.

    Incremental, unlike the per-package handler overlay: that one is derived
    state rebuilt from one manifest, so wiping it is cheap and correct. This
    tree is the sum of everything a user has installed, and wiping it to add
    one library would re-run pip over their whole environment - and leave them
    with nothing at all if that run failed offline.

    So the probe and the versions decide the work: only names that cannot
    already be imported from the tree, names imported at a version their
    range does not accept, and every name whose check could not run or gave
    no answer, are handed to pip, which installs into the tree only what
    neither the tree nor the image holds at an accepted version
    (``pip_runner.install_python_deps_to_target`` *in_front*). That is also
    what keeps a re-install of an already-satisfied package from making pip
    rewrite a tree it is happy with.

    The probe and the versions are read holding the tree, as a removal's
    give-way reads it (``libraries.give_way_to_the_image``): the lock its
    changes take in this process (``target_locks``), then the one pip's runs
    into it take across processes (``pip_runner.holding_tree``). Read before
    them, an add racing a removal, in this process or another, could find a
    copy there that the removal then took out, install nothing, and leave
    its package's nodes the image's copy, outside its range.

    pip's runs and the checks are for *user_key* (``pip_runner.for_account``).
    A check before the install that cannot run hands pip every library, and
    one that gives no answer for a library hands pip that library
    (:func:`_failures_before_an_install`).

    A tree that cannot be made (``backend_runtime.make_user_node_overlay_dir``),
    or whose lock cannot be taken (:func:`holding_the_tree`), fails the
    install as pip failing does, ``PipInstallError``, and each caller answers
    as it does for a failed pip run: the catalog's add, a build's apply and
    an owner's Apply take back what they did, a repair of a package the
    store holds (``store_install.install_to_store``) answers 502, the
    libraries dialog, which makes and holds the tree itself
    (``libraries.install_user_library``), answers 502, and the paths that
    keep a package's files (:func:`provision_declared_deps`: an upload, the
    catalog route's install and Update, the wizard's Save and install, a
    model's download) report it as ``dependencyError``.
    ``test_user_node_envs.py``'s ``TestALibraryFolderThatCannotBeMade`` and
    ``TestALibraryFolderWhoseLockCannotBeTaken`` show the catalog's add, a
    build's apply and the dialog for both, a repair for a lock that cannot
    be taken, and an upload for a tree that cannot be made; the owner's
    Apply and the other paths that keep a package's files are from reading
    the code.
    """
    try:
        overlay = packages_backend_runtime.make_user_node_overlay_dir(user_key)
    except OSError as exc:
        raise PipInstallError(f"the folder of this account's libraries could not be made: {exc}") from exc
    installed: list[str] = []
    with packages_pip_runner.for_account(user_key):
        with target_lock(user_key, NODE_OVERLAY_LOCK):
            with holding_the_tree(overlay):
                before = _failures_before_an_install(user_key, py_deps)
                outside = set(packages_pip_runner.outside_their_ranges_in_front(py_deps, str(overlay)))
                missing = {name: spec for name, spec in py_deps.items() if name in before or name in outside}
                if missing:
                    report = packages_pip_runner.install_python_deps_to_target(missing, str(overlay), in_front=True)
                    installed = sorted(report.installed)
        failures.update(node_overlay_import_failures(user_key, py_deps))
    return installed


def _failures_before_an_install(user_key: str, deps) -> dict[str, str]:
    """The user's node overlay's verdict on *deps* before an install into
    it, which decides what pip is handed (:func:`provision_user_node_deps`).

    A check that cannot run, as one whose folder is refused
    (``pip_runner._pip_folder``) or whose probe cannot start or does not end
    in its time, hands pip every library, and a library whose own probe
    gives no answer, as one whose start as the account is refused before it
    runs, is handed to pip (``pip_runner.checks_must_answer``): pip itself
    leaves out what the tree or the image already holds at a version the
    range accepts, and raises ``PipInstallError`` when it cannot run either.
    Read as no failure, as the check after an install reads it, either would
    install nothing and report nothing.
    """
    try:
        with packages_pip_runner.checks_must_answer():
            return _node_overlay_verdict(user_key, deps)
    except Exception as exc:  # noqa: BLE001 - pip decides instead, and says when it cannot run
        log.warning("node overlay check before an install failed for %s", sorted(deps), exc_info=True)
        return dict.fromkeys(deps, f"its check could not run: {exc}")


def node_overlay_import_failures(user_key: str, deps) -> dict[str, str]:
    """The user's node overlay's verdict on *deps*, ``{}`` when its check
    cannot run: a probe failure must not fail the install it reports on.

    Probed with THIS process's interpreter, not ``sandbox_interpreter()``: the
    consumer of a node overlay is the sandbox, which the launcher starts with
    the interpreter the backend is running under. ``CURIO_BACKEND_SANDBOX_PYTHON``
    pins the handler-worker interpreter, and following it here would answer for
    one that never imports this tree.
    """
    try:
        return _node_overlay_verdict(user_key, deps)
    except Exception:  # noqa: BLE001 - a probe failure must not fail the install
        log.warning("node overlay probe failed for %s", sorted(deps), exc_info=True)
        return {}


def _node_overlay_verdict(user_key: str, deps) -> dict[str, str]:
    """:func:`node_overlay_import_failures`, raising what its check raises."""
    if not deps:
        return {}
    overlay = packages_backend_runtime.user_node_overlay_dir(user_key)
    if not overlay.is_dir():
        return {name: "not installed" for name in deps}
    with packages_pip_runner.for_account(user_key):
        return packages_pip_runner.import_failures_in(deps, str(overlay), sys.executable)


def assert_may_install() -> None:
    """Refuse the caller if this instance must not install packages for them (#332).

    Called before anything lands in the store: by every use case that copies a
    package in (:func:`_ensure_user_store_install`, ``install_to_store``,
    ``install_from_catalog``, ``install_draft``, ``promote``) and by the upload
    route, and again by :func:`provision_declared_deps`. Not from
    :func:`provision_python_deps`: by then the files are installed, so a refusal
    there leaves the package behind for the next request to find (#451).

    The caller comes from the request context rather than a parameter, because
    the functions here take a ``user_key`` string and the predicate needs the
    account. Outside a request there is no user, which is the launcher
    installing manifests at boot, and ``package_install_refusal(None)`` passes
    that deliberately.
    """
    user = getattr(g, "user", None) if has_request_context() else None
    refusal = package_install_refusal(user)
    if refusal:
        raise PackageServiceError(refusal, 403)


def provision_python_deps(user_key: str, dir_name: str, manifest) -> InstallOutcome:
    """pip-install *manifest*'s declared python deps, then check they IMPORT.

    The ONE dependency step. Routing is
    :func:`backend_runtime.dep_destinations`'s single rule — overlay for
    backend-bearing packages, host when warm-sandbox python templates coexist —
    and the probe follows the deps to wherever they landed.

    Raises :class:`~.pip_runner.PipInstallError` /
    :class:`~.backend_runtime.BackendRuntimeError` on a real pip failure; the
    caller decides whether that rolls anything back. A library that installed
    and cannot be imported is NOT a failure here: the package installed fine,
    the environment is broken, and the repair (a matching GDAL, a conda-forge
    build) is the user's. Report, do not undo.

    A package's dependency overlay is held from the check of it through its
    build, as a build holds it
    (``backend_runtime.holding_the_overlay_to_build``), and let go before
    where node code imports from, which comes before it in the locks'
    order. An install over a copy holds it from before the swap until it
    takes back the replaced copy's overlay
    (``store_install.hold_the_overlay_for_its_new_copy``), so a provision of
    the new copy in between checks once that take-back is done and builds
    the overlay it removed, rather than finding the replaced copy's and
    building none (``test_user_node_envs.py``'s
    ``TestAnOverlayAProvisionOfTheNewCopyBuilds``). An ``OSError`` of taking
    its lock fails the provision as it fails a build,
    :class:`~.pip_runner.PipInstallError`.
    """
    py_deps = dict(manifest.python_deps or {})
    if not py_deps:
        return InstallOutcome()

    destination, _reason = packages_backend_runtime.dep_destinations(manifest)
    host_installed: list[str] = []
    failures: dict[str, str] = {}
    # The handlers' own libraries, which only they import: neither installed
    # nor checked where this Curio runs no package's server code.
    if destination in ("overlay", "both") and packages_server_code.runs_here():
        # Build only when there is something to build. ``build_overlay`` is
        # wipe-and-rebuild by design — right for a first build or a repair, and
        # wrong as the answer to "someone asked again", as a repair of a
        # package the store holds does (``store_install.install_to_store``):
        # rebuilding there deletes a working overlay and re-runs pip over
        # the network. Offline that is not merely slow: the wipe happens first,
        # so a failed rebuild leaves the package with no overlay at all.
        # The check and the build hold the overlay as a build does, and let it
        # go before where node code imports from, which comes first in the
        # locks' order: a check outside the hold could find the overlay of a
        # copy an install is replacing, which that install then takes back.
        with packages_backend_runtime.holding_the_overlay_to_build(user_key, dir_name):
            verdict = _overlay_import_failures(user_key, dir_name, py_deps)
            if verdict is None or verdict:
                packages_backend_runtime.build_overlay(user_key, dir_name, py_deps)
                verdict = _overlay_import_failures(user_key, dir_name, py_deps) or {}
        failures.update(verdict)
    if destination in ("host", "both"):
        # "host" names the environment NODE code runs in, and #332 moved where
        # that is. Under fork isolation a node runs in a forked child that
        # can be given its own sys.path, so the deps go to the calling user's
        # own tree and stop being importable by everybody. Without isolation
        # there is one warm worker with one sys.modules and nothing to scope
        # into, so this stays the shared interpreter exactly as before.
        if packages_backend_runtime.per_user_node_envs():
            host_installed = provision_user_node_deps(user_key, py_deps, failures)
        else:
            pip_report = packages_pip_runner.install_python_deps(py_deps)
            host_installed = sorted(pip_report.installed)
            # Host last, deliberately: for a "both" package a broken host copy
            # is the one the user can repair with a plain pip, so it is the
            # reason worth surfacing when both environments are broken.
            failures.update(_import_failures_or_silence(py_deps))
    # Deliberately NOT _declared_import_failures: it would route and probe all
    # over again, and the overlay half is unmemoised, so a healthy overlay paid
    # two full cold-import subprocesses for one install.
    return InstallOutcome(installed=host_installed, import_errors=failures)


def provision_declared_deps(user_key: str, dir_name: str, manifest) -> dict:
    """Install a just-installed package's declared python deps and report, for
    the paths where the package FILES land first and cannot be taken back.

    A sideloaded ``.curio.zip``, the wizard's "Save and install" and "Reload
    from catalog" all wrote the package before anything looked at its
    dependencies — and until this existed, nothing ever did. The sharpest case
    is the wizard: :func:`factory._apply_detected_dependencies` DERIVES
    ``dependencies.python`` from the node's source, so a node body containing
    ``import rasterio`` produced a rasterio declaration that no pip run
    installed and no probe questioned, and the package reported clean until it
    ran.

    A pip failure here is reported, not raised. The files are installed either
    way, so a 502 would describe neither outcome, and discarding a package the
    user just authored or uploaded to punish an unreachable index is a worse
    answer than saying which library did not arrive.

    Returns the additive response fields — ``importErrors`` always,
    ``dependencyError`` when pip itself failed, ``restartRecommended`` when pip
    changed a shared library under the running server.
    """
    assert_may_install()

    try:
        outcome = provision_python_deps(user_key, dir_name, manifest)
    # PipSpecError is NOT a PipInstallError, and a manifest is not a form field:
    # a declaration pip's grammar rejects (``">= 1.26"``, a private module the
    # factory derived from a node body) used to escape as a 500 AFTER the
    # package files were written. The files are installed either way on these
    # paths, so the honest answer is the same one a failed pip gets - name the
    # declaration that could not be satisfied and let the 201 stand.
    except (PipInstallError, PipSpecError,
            packages_backend_runtime.BackendRuntimeError) as exc:
        log.warning("dependency install failed for %s: %s", dir_name, exc)
        return {
            "dependencyError": str(exc),
            # Still worth probing: pip can fail on one dep having installed the
            # rest, and naming the ones that are actually unusable is more use
            # than pip's tail alone.
            "importErrors": _declared_import_failures(user_key, dir_name, manifest),
        }
    fields: dict = {"importErrors": outcome.import_errors}
    if outcome.installed:
        fields["restartRecommended"] = {"libs": outcome.installed}
    return fields


def with_brought(report: dict, brought: InstallOutcome) -> dict:
    """*report*, the fields :func:`provision_declared_deps` answers for a
    package, with what the packages copied in for it did (*brought*): a
    library of theirs that does not import joins ``importErrors``, and one
    their pip runs installed joins ``restartRecommended``."""
    if brought.import_errors:
        report["importErrors"] = {**brought.import_errors, **(report.get("importErrors") or {})}
    if brought.installed:
        libs = sorted({*brought.installed, *((report.get("restartRecommended") or {}).get("libs") or [])})
        report["restartRecommended"] = {"libs": libs}
    return report

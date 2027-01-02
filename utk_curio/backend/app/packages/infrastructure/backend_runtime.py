"""The package backend sandbox runtime (memo dev/91 §3) — on-demand,
process-isolated execution of installed packages' declared handlers.

One invocation = one short-lived worker: the installed entry is
verify-on-read (digest-pinned at promote), copied with its ``backend/``
siblings into a fresh :mod:`build_workspace` (read-only ``input/``,
scrubbed from-scratch env, rlimits, process-group kill, capped output),
where the Curio-owned :mod:`backend_harness` speaks ``curio.pkgbackend.v1``
(:mod:`backend_contract` — the single spelling). The host process NEVER
imports the package's code. Nothing is resident: an exact-digest promote is
the whole upgrade story, and rollback is the promotion journal's (dev/91's
deliberate narrowing of Follow-up B).

The §0.1 Option-3 seam: the worker interpreter is a parameter
(``CURIO_BACKEND_SANDBOX_PYTHON``, default ``sys.executable``), and
``overlay_dir`` reserves the per-package ``pip --target`` overlay slot —
future dependency isolation is new parameter values, never a redesign.

Every invocation appends one audit row (sizes and outcomes, NEVER payload
contents) to the per-package day-file ledger under
``.curio/users/<key>/package-backend-ledger/<dir_name>/`` — append-only,
kept until an operator prunes it; nothing expires it automatically.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from dataclasses import dataclass
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from utk_curio.backend.app.common import shared_budgets
from utk_curio.backend.app.common.file_locks import exclusive_lock
from utk_curio.backend.app.packages.domain import backend_contract as bc
from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.repositories import left_behind
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.store import (
    is_within,
    package_dir,
    user_packages_dir,
)
from utk_curio.backend.app.packages.infrastructure import pip_runner
from utk_curio.backend.app.packages.infrastructure.pip_runner import sandbox_interpreter
from utk_curio.backend.app.packages.infrastructure.target_locks import target_lock
from utk_curio.backend.app.packages.infrastructure.workspace import (
    create_workspace,
    destroy_workspace,
    LIMITS_BY_TIMEOUT_CLASS,
    populate_inputs,
    run_worker,
    WorkerLimits,
    WorkerResult,
)

log = logging.getLogger(__name__)

#: Concurrency bound (memo dev/91 §3.3): the sandbox never multiplies load
#: unboundedly. Waiters past the slot wait are refused loudly (503).
#:
#: Two was a single-user number: on a multi-user instance the third person to
#: run a package node gets a 503 after ten seconds, however idle the host is.
#: Sized to the machine instead, with the same cap-and-refuse behaviour, and
#: overridable with CURIO_PACKAGE_WORKERS for an operator who has measured
#: their own workload. The machine's, so a start of several backend processes
#: has that many in all (``common/shared_budgets.py``): a dataflow's handlers
#: run in the process that owns it.


def _default_worker_slots() -> int:
    try:
        configured = int(os.environ.get("CURIO_PACKAGE_WORKERS", ""))
    except (TypeError, ValueError):
        configured = 0
    if configured > 0:
        return configured
    cores = os.cpu_count() or 2
    return max(2, min(cores // 2, 8))


MAX_CONCURRENT_WORKERS = _default_worker_slots()
_SLOT_WAIT_SECONDS = 10.0
_worker_slots = shared_budgets.Semaphore("package-workers", MAX_CONCURRENT_WORKERS)

#: The persistent per-package data dir's byte cap (memo dev/91 §6.7): an
#: over-cap dir refuses the NEXT invocation until the handler (or an
#: uninstall) clears it.
DATA_DIR_MAX_BYTES = 64 * 1024 * 1024

#: Bounds on the backend/ tree copied into a workspace — installer caps are
#: wider; these keep a single invocation's input assembly cheap.
_BACKEND_TREE_MAX_FILES = 64
_BACKEND_TREE_MAX_BYTES = 8 * 1024 * 1024

_LEDGER_DIRNAME = "package-backend-ledger"
_DATA_DIRNAME = "package-backend-data"
# dev/97: the per-package dependency overlay (§0.1 Option 2 delivered) —
# built at Apply via pip --target (wipe-before-build), handed to workers on
# PYTHONPATH, swept at uninstall. Derived state: rebuilt from the manifest
# at every promote, never edited in place.
_OVERLAY_DIRNAME = "package-backend-overlays"
# #332: the per-USER node-library tree. Sibling to the isolation supervisor's
# ``exec-scratch/``, and named for the same reason - it lives beside the store
# rather than under the 0700 user tree, because an isolated node child must be
# able to read it. ``isolation.supervisor`` spells this too; the two are pinned
# together by test.
_USER_NODE_OVERLAY_SUBDIR = "exec-overlays"
#: How :func:`make_user_node_overlay_dir` opens a folder it made, to set its
#: mode: the folder itself, never a link in its place, as ``exec_folders``
#: opens a folder.
_MADE_FOLDER = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0))

#: dev/92 B-3 — the crash-loop quarantine breaker. Counted per
#: (user, package, handler): only INFRASTRUCTURE failures count
#: (worker timeout/kill/nonzero-exit, missing or contract-violating reply);
#: a well-formed ``handler-error`` reply is the handler working as designed
#: and never trips it. Held by the start: a server restart clears the
#: breaker, which is the correct semantic anyway; the ledger keeps history.
#: A start of several backend processes holds one breaker per key for all of
#: them (``common/shared_budgets.py``), since an account's dataflows run its
#: handlers in several: a crash loop stops after the same failures in all.
QUARANTINE_THRESHOLD = 3
QUARANTINE_SECONDS = 120.0
_now = time.monotonic  # test seam (injectable clock)
_breaker_guard = threading.Lock()
_breakers: dict[str, dict[str, Any]] = {}
_SHARED_BREAKERS = shared_budgets.State("package-breakers")


def reset_breakers() -> None:
    """Test seam: drop all quarantine state."""
    with _breaker_guard:
        _breakers.clear()
        _SHARED_BREAKERS.clear()


@contextlib.contextmanager
def _breaker_table():
    """The breakers, by key, held: this process's own, or in a start of
    several processes the start's."""
    with _breaker_guard:
        if not shared_budgets.across_processes():
            yield _breakers
            return
        with _SHARED_BREAKERS.held() as table:
            yield table


def _breaker_name(key: tuple[str, str, str]) -> str:
    """*key*, (user, package, handler), as the breakers' table names it."""
    return "\n".join(key)


def _breaker_check(key: tuple[str, str, str], pin: str) -> float | None:
    """Remaining quarantine seconds for *key*, or None when invocable.

    A changed entry pin (reinstall/promote) resets the breaker immediately —
    new code deserves a fresh start. An expired cooldown goes HALF-OPEN: the
    call proceeds, the consecutive counter is kept, and one more
    infrastructure failure re-quarantines at once."""
    name = _breaker_name(key)
    with _breaker_table() as breakers:
        state = breakers.get(name)
        if state is None:
            return None
        if state.get("pin") != pin:
            del breakers[name]
            return None
        remaining = state.get("until", 0.0) - _now()
        return remaining if remaining > 0 else None


def _breaker_record(key: tuple[str, str, str], pin: str, *,
                    infrastructure_failure: bool) -> None:
    name = _breaker_name(key)
    with _breaker_table() as breakers:
        if not infrastructure_failure:
            breakers.pop(name, None)
            return
        state = breakers.get(name)
        if state is None or state.get("pin") != pin:
            state = {"pin": pin, "consecutive": 0, "until": 0.0}
            breakers[name] = state
        state["consecutive"] += 1
        if state["consecutive"] >= QUARANTINE_THRESHOLD:
            state["until"] = _now() + QUARANTINE_SECONDS


class BackendRuntimeError(ValueError):
    """An invocation refusal/failure with an HTTP-ish status. Messages are
    sanitized (worker tails come pre-sanitized from the workspace) and name
    the fix where one exists (the dev/90 A4 refusal rule)."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def entry_digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _user_root(user_key: str) -> Path:
    return user_packages_dir(user_key).parent


def _data_dir(user_key: str, dir_name: str) -> Path:
    return _user_root(user_key) / _DATA_DIRNAME / dir_name


def _ledger_dir(user_key: str, dir_name: str) -> Path:
    return _user_root(user_key) / _LEDGER_DIRNAME / dir_name


def overlay_dir_for(user_key: str, dir_name: str) -> Path:
    """dev/97: the package's dependency-overlay home (existence = the
    package has isolated handler deps; invocation auto-resolves it)."""
    return _user_root(user_key) / _OVERLAY_DIRNAME / dir_name


def built_overlay(user_key: str, dir_name: str) -> Path | None:
    """The dependency overlay of the account *user_key*'s package *dir_name*
    when it is there and no take-back left it, else None: an overlay a
    removal could not take back (``repositories/left_behind.py``) is no
    copy's, so a handler's call does not import from it
    (:func:`_read_installed_backend`), and a provision of the package builds
    it again (``provisioning._overlay_import_failures``). While the record
    cannot be read, which is logged, it names no overlay here: an overlay
    that is there is answered, one a take-back left among them."""
    overlay = overlay_dir_for(user_key, dir_name)
    if not overlay.is_dir() or left_behind.overlay_left(user_key, dir_name):
        return None
    return overlay


#: dev/97: overlay size cap — handler overlays are for small pure-Python
#: deps; torch-scale trees fail the promote honestly (operator-tunable).
OVERLAY_MAX_MB_ENV = "CURIO_BACKEND_OVERLAY_MAX_MB"
OVERLAY_DEFAULT_MAX_MB = 512


def overlay_max_bytes() -> int:
    raw = (os.environ.get(OVERLAY_MAX_MB_ENV) or "").strip()
    try:
        mb = int(raw) if raw else OVERLAY_DEFAULT_MAX_MB
    except ValueError:
        mb = OVERLAY_DEFAULT_MAX_MB
    return max(1, mb) * 1024 * 1024


def per_user_node_envs() -> bool:
    """Whether node dependencies are scoped to the user who asked for them.

    True exactly when node execution is isolated. A forked child can be handed
    its own ``sys.path`` after the fork; the warm in-process worker cannot - it
    is one process with one ``sys.modules``, so whoever imports a library first
    makes it importable by everybody, whatever the path says.

    Reads the mode the LAUNCHER resolved (``main.set_environment_variables``),
    not the raw request: ``auto`` is a question, and ``fork`` on a platform
    that cannot fork is a local launch quietly degrading to ``off``. Answering
    from the unresolved value would scope a package's deps into a per-user tree
    on an instance that is in fact still sharing one interpreter, and its nodes
    would stop finding their libraries.
    """
    return (os.environ.get("CURIO_ISOLATION") or "").strip().lower() == "fork"


def node_overlays_dir() -> Path:
    """``exec-overlays``, beside the shared data folder: the folder that holds
    every account's node libraries (:func:`user_node_overlay_dir`)."""
    return shared_data_dir().parent / _USER_NODE_OVERLAY_SUBDIR


def user_node_overlay_dir(user_key: str) -> Path:
    """#332: the user's own node-library tree - their half of ``"host"``.

    Beside the artifact store, NOT under ``.curio/users/<key>/`` where the
    per-package handler overlays live. The user store is 0700 root-owned so a
    node cannot reach another user's datasets and projects
    (``isolation.hardening.SENSITIVE_PATHS``); handlers read overlays there
    because the backend process is not setuid, and a node child is. So this
    follows ``isolation.supervisor.user_work_dir``'s reasoning and its
    location, one directory over.

    Unlike the work directory it is never node code's: the backend owns it,
    makes what pip installed for the account its own as it moves it in
    (``pip_runner._install_into``), and the child only reads it. An import
    path the child could write to would let node code put a module there
    that shadows a later import.
    """
    return node_overlays_dir() / "users" / str(user_key)


def make_user_node_overlay_dir(user_key: str) -> Path:
    """:func:`user_node_overlay_dir`, made where it is not there, with each
    folder above it that is not there either, ``0755`` whatever the creation
    mask, where it leaves the server the read of the folders it makes: every
    account's runs read the libraries, and only the server writes them or the
    folders that hold them. A folder that is there keeps its mode. Each
    folder it made is given its mode through a descriptor of that folder,
    opened without following a link: a link put in its place before its mode
    is set raises ``OSError``, and what it leads to keeps its mode."""
    overlay = user_node_overlay_dir(user_key)
    missing = []
    folder = overlay
    while not folder.is_dir() and folder.parent != folder:
        missing.append(folder)
        folder = folder.parent
    for made in reversed(missing):
        try:
            os.mkdir(made, 0o700)
        except FileExistsError:
            continue  # made by another start or request: it keeps its mode
        fd = os.open(made, _MADE_FOLDER)
        try:
            os.fchmod(fd, 0o755)
        finally:
            os.close(fd)
    return overlay


def shared_data_dir() -> Path:
    """The sandbox's shared data folder, ``CURIO_SHARED_DATA`` from the
    launch folder, resolved: beside it are the accounts' node libraries
    (:func:`user_node_overlay_dir`) and ``exec-scratch``, where pip installs
    as the account it runs as (``pip_runner._install_into``)."""
    launch_dir = Path(os.environ.get("CURIO_LAUNCH_CWD", os.getcwd())).resolve()
    shared_data = os.environ.get("CURIO_SHARED_DATA", "./.curio/data/")
    return (launch_dir / shared_data).resolve()


def _dep_route(has_backend: bool, has_warm_python: bool) -> tuple[str, str]:
    """dev/97: THE routing rule, one core with two manifest adapters below —
    ``"overlay"`` for a backend-bearing package (handlers are the consumer;
    workers see PYTHONPATH), ``"both"`` when the same manifest ALSO carries a
    python-engine ``hasCode`` template, or one whose document a function of the
    package takes (its node code runs in the warm sandbox, which cannot see
    overlays), ``"host"`` when there is no backend.
    Derived — no new schema key; ``dependencies.python`` stays the one
    declaration."""
    if not has_backend:
        return "host", "no backend surface — deps serve the warm sandbox"
    if has_warm_python:
        return "both", (
            "backend handlers use the isolated overlay; the package's python "
            "node templates also need the shared interpreter"
        )
    return "overlay", (
        "backend handlers only — the shared interpreter is not touched"
    )


def dep_destinations(manifest) -> tuple[str, str]:
    """The routing rule over a TYPED ``PackageManifest``."""
    return _dep_route(
        manifest.backend is not None,
        any(t.engine == "python" and (t.has_code or t.document_run) for t in manifest.templates),
    )


def dep_destinations_raw(manifest: Mapping[str, Any]) -> tuple[str, str]:
    """The routing rule over a RAW draft-manifest dict (the dev/96 card
    composer's input) — same core, so the card can never disagree with the
    promote (the A15 one-spelling rule)."""
    templates = manifest.get("templates") or []
    grammars = manifest.get("grammars")
    brought = list(grammars) if isinstance(grammars, Mapping) else []
    return _dep_route(
        bool(manifest.get("backend")),
        any(isinstance(t, dict) and t.get("engine") == "python"
            and (bool(t.get("hasCode")) or t.get("grammarId") in brought) for t in templates),
    )


def builds_an_overlay(manifest) -> bool:
    """Whether a provision of the copy the TYPED *manifest* describes may
    build its package a dependency overlay: it declares libraries, and they
    go to an overlay (:func:`dep_destinations`). A provision builds none for
    a copy that declares none (``provisioning.provision_python_deps``)."""
    return bool(manifest.python_deps) and dep_destinations(manifest)[0] in ("overlay", "both")


@contextlib.contextmanager
def holding_the_overlay_to_build(user_key: str, dir_name: str):
    """Hold the dependency overlay of the account *user_key*'s package
    *dir_name* as a pip run into it does (``pip_runner.holding_tree``), for
    its build (:func:`build_overlay`) and for a provision of the package
    from its check of the overlay through that build
    (``provisioning.provision_python_deps``). A thread that holds it already
    holds it on. An ``OSError`` of taking its lock, as one where the lock's
    file opens (``file_locks.interprocess_lock``), fails as pip failing
    does, :class:`~.pip_runner.PipInstallError`, which says why. What the
    block it holds raises goes on as it is."""
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(pip_runner.holding_tree(overlay_dir_for(user_key, dir_name)))
        except OSError as exc:
            raise pip_runner.PipInstallError(
                f"the folder of this package's dependency overlay could not be locked: {exc}") from exc
        yield


def build_overlay(user_key: str, dir_name: str, deps: dict,
                  on_line=None) -> dict[str, Any]:
    """dev/97: wipe-and-rebuild the package's dependency overlay via the ONE
    pip primitive. Returns ``{"libs": [specs], "bytes": n}``; raises
    :class:`~.pip_runner.PipInstallError` on pip failure and
    :class:`BackendRuntimeError` (507) when the built overlay exceeds the
    operator cap — the caller compensates (promotion rollback). The overlay
    is derived state: never edited in place, a crashed write cannot go stale
    because the next build wipes first.

    Holds the overlay's tree from the wipe to the size check, as a pip run
    into it does (:func:`holding_the_overlay_to_build`): another build of
    it, or its removal, on another thread or in another backend process,
    waits rather than wiping the tree while pip writes it. An ``OSError`` of
    taking that lock, as one where the lock's file opens
    (``file_locks.interprocess_lock``), fails the build as pip failing does,
    :class:`~.pip_runner.PipInstallError`, which says why: a store install
    then takes back its copy (``test_user_node_envs.py``'s
    ``TestAnOverlayWhoseLockCannotBeTaken``). So does an ``OSError`` of
    emptying the overlay's folder or of making it, as where a file or a link
    to a folder stands in its place: an Apply then puts back the version it
    replaced and rolls back its journal (``test_build_promotion.py``'s
    ``TestPipAtApply``, with a file and with a link), and a store install
    with a file there takes back its copy (``test_user_node_envs.py``'s
    ``TestAnOverlayFolderThatCannotBeMade``). What the rest of the build
    raises goes on as it is.

    A rebuild empties the overlay first, and one whose pip run fails leaves
    none. Each install over a copy takes back that copy's overlay
    (``store_install.take_back_the_overlay_it_replaced``), a rollback's
    put-back among them, so an Apply puts back the version it replaced
    without an overlay, and the next provision of that version builds it
    again (``store_install.install_to_store``, which
    ``workflow_deps.install_workflow_deps`` runs for each package;
    ``test_build_promotion.py``'s
    ``test_after_a_failed_rebuild_the_next_provision_builds_the_prior_versions_overlay_again``
    and ``test_an_apply_over_a_copy_takes_back_its_overlay_and_after_a_rollback_the_next_provision_builds_it``)."""
    with holding_the_overlay_to_build(user_key, dir_name):
        return _build_overlay(user_key, dir_name, deps, on_line)


def _build_overlay(user_key: str, dir_name: str, deps: dict, on_line) -> dict[str, Any]:
    """:func:`build_overlay`, holding the overlay's tree. An overlay a
    take-back left (``repositories/left_behind.py``) goes with the rest of
    what the folder held, and its entry leaves the record before the folder
    is made anew: a record that cannot be read, before the folder is
    emptied, or written fails the build, which says why, since a handler's
    call would not import from an overlay the record still names
    (:func:`built_overlay`)."""
    import shutil

    overlay = overlay_dir_for(user_key, dir_name)
    try:
        left = left_behind.overlay_left(user_key, dir_name, strict=True)
    except OSError as exc:
        raise pip_runner.PipInstallError(
            f"the record of what take-backs left could not be read: {exc}") from exc
    try:
        if overlay.is_dir():
            shutil.rmtree(overlay)
    except OSError as exc:
        raise pip_runner.PipInstallError(
            f"the folder of this package's dependency overlay could not be emptied: {exc}") from exc
    try:
        left_behind.forget_overlay(left)
    except OSError as exc:
        raise pip_runner.PipInstallError(
            f"the record of what take-backs left could not be written: {exc}") from exc
    try:
        overlay.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise pip_runner.PipInstallError(
            f"the folder of this package's dependency overlay could not be made: {exc}") from exc
    try:
        with pip_runner.for_account(user_key):
            report = pip_runner.install_python_deps_to_target(
                deps, str(overlay), on_line=on_line)
    except pip_runner.PipInstallError:
        shutil.rmtree(overlay, ignore_errors=True)  # never leave a half-build
        raise
    size = _dir_size_bytes(overlay)
    cap = overlay_max_bytes()
    if size > cap:
        shutil.rmtree(overlay, ignore_errors=True)
        raise BackendRuntimeError(
            f"the built dependency overlay is {size // (1024 * 1024)} MiB — over "
            f"the {cap // (1024 * 1024)} MiB cap ({OVERLAY_MAX_MB_ENV}); "
            "torch-scale dependencies do not fit a handler overlay", 507,
        )
    return {"libs": list(report.installed), "bytes": size}


def holding_the_overlay(user_key: str, dir_name: str) -> contextlib.AbstractContextManager:
    """Hold the dependency overlay of the account *user_key*'s package
    *dir_name* as a build of it holds it (:func:`build_overlay`), for a
    removal of the package that takes it before its first change:
    ``store_install.remove_package``, ``store_install.take_back_copy`` and
    ``prune.prune_unreferenced_packages``. An ``OSError`` of taking its lock,
    as one where the lock's file opens (``file_locks.interprocess_lock``),
    goes on as it is, and the removal stops before it changes the package
    (``test_user_node_envs.py``'s ``TestAnOverlayWhoseLockCannotBeTaken``).
    A thread that holds it already holds it on (``pip_runner.holding_tree``),
    as :func:`remove_backend_residue` does inside such a removal. Of a
    package that has no overlay, whose lock no build ever took, it holds
    nothing (:func:`_no_overlay_to_hold`). A malformed *dir_name* raises
    ``PackageIdError`` (``store.package_dir``) before the lock is taken."""
    package_dir(user_key, dir_name)
    overlay = overlay_dir_for(user_key, dir_name)
    if _no_overlay_to_hold(overlay):
        return contextlib.nullcontext()
    return pip_runner.holding_tree(overlay)


def _no_overlay_to_hold(overlay: Path) -> bool:
    """Whether a removal finds nothing to hold of the dependency overlay
    *overlay*: nothing stands where it belongs, and no lock's file of it is
    in pip's folder (``pip_runner.tree_lock_file_is_there``). The removal
    then takes no lock, so it makes no lock's file for an overlay that never
    was (``test_user_node_envs.py``'s ``TestARemovalOfAPackageWithNoOverlay``).

    The lock's file is asked, not only the folder, since a build holds the
    lock where no folder stands: a first build from before it makes the
    folder, and a rebuild from its wipe until it makes the folder again
    (:func:`_build_overlay`). A build opens the lock's file before it does
    anything else, and nothing in Curio removes that file, so with neither
    there no build holds the lock or waits for it, and one that begins later
    comes after the removal, as it would once the removal let its hold go
    (``test_package_backend_two_writers.py``'s
    ``test_a_removal_waits_for_a_first_build_that_has_made_no_folder_yet``)."""
    return not os.path.lexists(overlay) and not pip_runner.tree_lock_file_is_there(overlay)


def _forget_the_left_overlay(left: left_behind.Left) -> None:
    """Take *left*, an overlay's entry as ``left_behind.overlay_left`` read
    it, out of the record once the overlay is gone; a record that cannot be
    written keeps it, which is logged, and the next start takes it back."""
    try:
        left_behind.forget_overlay(left)
    except OSError:
        log.warning("backend residue: could not take %s out of the record of what take-backs left",
                    sorted(left), exc_info=True)


def take_back_overlay(user_key: str, dir_name: str) -> bool:
    """Remove the dependency overlay of the account *user_key*'s package
    *dir_name*, holding its tree as a pip run into it does
    (``pip_runner.holding_tree``), so it is never removed while a build of it
    writes it. Answers whether it removed a folder.

    When that lock cannot be taken (an ``OSError``, as one where the lock's
    file opens), or the folder cannot be removed, an overlay that is there
    stays, and goes into the record of what take-backs left
    (``repositories/left_behind.py``): the next start takes it back
    (``libraries.take_back_what_was_left``), and until then no handler's call
    imports from it and a provision of the package builds it again
    (:func:`built_overlay`). An overlay it removes, or finds gone, leaves the
    record (``test_user_node_envs.py``'s ``TestAnOverlayAnAddsTakeBackLeft``).
    Where it finds nothing to hold (:func:`_no_overlay_to_hold`), it takes
    no lock, and the overlay's entry leaves the record. A record that cannot
    be read, which is logged, names no entry here: the overlay goes all the
    same, and an entry the record holds for it stays there until the next
    build of the overlay (:func:`_build_overlay`) or the next start takes it
    out (``test_left_behind.py``'s ``TestARecordThatDoesNotRead``)."""
    import shutil

    overlay = overlay_dir_for(user_key, dir_name)
    if _no_overlay_to_hold(overlay):
        _forget_the_left_overlay(left_behind.overlay_left(user_key, dir_name))
        return False
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(pip_runner.holding_tree(overlay))
        except OSError:
            log.warning("backend residue: could not lock %s, which stays for the next start", overlay, exc_info=True)
            if overlay.is_dir():
                try:
                    left_behind.note_overlay(user_key, dir_name)
                except OSError:
                    log.warning("backend residue: could not record %s, which stays", overlay, exc_info=True)
            return False
        left = left_behind.overlay_left(user_key, dir_name)
        removed = overlay.is_dir()
        if removed:
            try:
                shutil.rmtree(overlay)
            except OSError:
                log.warning("backend residue: could not remove %s, which stays for the next start",
                            overlay, exc_info=True)
                try:
                    left_behind.note_overlay(user_key, dir_name)
                except OSError:
                    log.warning("backend residue: could not record %s, which stays", overlay, exc_info=True)
                return False
        _forget_the_left_overlay(left)
    return removed


def remove_backend_residue(user_key: str, dir_name: str) -> dict[str, bool]:
    """dev/97: the uninstall sweep dev/91 §6.7 promised — overlay, data dir,
    and pin entry go; the invocation LEDGER deliberately survives (append-only
    audit history outlives an uninstall). Best-effort
    per item, loud on failure, returns what was actually removed.

    The overlay goes by :func:`take_back_overlay`: when its lock cannot be
    taken or it cannot be removed, it stays, in the record of what
    take-backs left, for the next start, and the data dir and the pin go on
    as the other items do: a store add's take-back
    (``store_install._take_back``) then clears the package's seed record too
    (``test_user_node_envs.py``'s ``TestAnOverlayWhoseLockCannotBeTaken``).
    A package's removal from the account (``store_install.remove_package``),
    the prune (``prune.prune_unreferenced_packages``) and a guest package's
    take-off (``store_install.take_back_copy``) take the lock before they
    change the package (:func:`holding_the_overlay`), and their call here
    holds it on."""
    import shutil

    removed = {"overlay": False, "dataDir": False, "pin": False}

    def _remove(key: str, path: Path) -> None:
        if path.is_dir():
            try:
                shutil.rmtree(path)
                removed[key] = True
            except OSError:
                log.warning("backend residue: could not remove %s", path, exc_info=True)

    removed["overlay"] = take_back_overlay(user_key, dir_name)
    _remove("dataDir", _data_dir(user_key, dir_name))
    pins_path = _pins_path(user_key)
    try:
        with _pins_held(user_key):
            try:
                pins = json.loads(pins_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pins = None
            if isinstance(pins, dict) and dir_name in pins:
                pins.pop(dir_name)
                _write_pins(pins_path, pins)
                removed["pin"] = True
    except OSError:
        log.warning("backend residue: could not rewrite %s", pins_path, exc_info=True)
    return removed


def _dir_size_bytes(path: Path) -> int:
    total = 0
    if not path.is_dir():
        return 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                continue
    return total


def _append_ledger(user_key: str, dir_name: str, row: Mapping[str, Any]) -> None:
    """Best-effort append-only audit row — auditing must never take an
    invocation down, but a write failure is logged loudly."""
    try:
        day_dir = _ledger_dir(user_key, dir_name)
        day_dir.mkdir(parents=True, exist_ok=True)
        day_file = day_dir / (datetime.now(timezone.utc).strftime("%Y-%m-%d") + ".jsonl")
        with open(day_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(row), ensure_ascii=False) + "\n")
    except OSError:
        log.warning("package-backend ledger append failed for %s/%s",
                    user_key, dir_name, exc_info=True)


_PINS_FILENAME = "package-backend-pins.json"


def _pins_path(user_key: str) -> Path:
    return _user_root(user_key) / _PINS_FILENAME


@contextlib.contextmanager
def _pins_held(user_key: str):
    """Hold the account's pins while they are read and written, across threads
    and backend processes. Two installs at once each wrote the pins they had
    read with their own, and the later one dropped the other's: that package's
    entry was then no longer checked at its runs. The lock file is beside the
    pins, in the account's own store, where no node reaches it."""
    path = _pins_path(user_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(path.with_name(f".{path.name}.lock"), namespace="package-backend-pins", key=str(user_key)):
        yield


def _write_pins(path: Path, pins: dict) -> None:
    """Write *pins* whole, through a file of its own: a reader of them
    (:func:`pinned_entry_digest`) sees the old pins or these, never part."""
    part = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        part.write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def record_entry_pin(user_key: str, dir_name: str) -> str | None:
    """Pin the installed package's backend entry digest (memo dev/91 §3.1) —
    called by every install once its files land
    (``store_install.install_package_from_archive``) and by a seed pass for
    each copy it puts in place (``seeding._seed_locked``), so invocation-time
    verify-on-read has a truth to check. Returns the recorded digest, or
    None (and clears any stale pin) when the package declares no backend.

    Reads the package's manifest and its entry's bytes, and imports or runs
    nothing of the package. Reads and writes the account's pins holding them
    (:func:`_pins_held`)."""
    try:
        pkg_path = package_dir(user_key, dir_name)
        manifest = load_package_manifest(pkg_path)
    except Exception:  # noqa: BLE001 — pinning never breaks an install
        log.warning("backend pin: could not read %s/%s", user_key, dir_name, exc_info=True)
        return None
    try:
        with _pins_held(user_key):
            return _pin(user_key, dir_name, pkg_path, manifest)
    except OSError:
        log.warning("backend pin: could not pin %s/%s", user_key, dir_name, exc_info=True)
        return None


def _pin(user_key: str, dir_name: str, pkg_path: Path, manifest) -> str | None:
    """:func:`record_entry_pin`, holding the account's pins."""
    pins_path = _pins_path(user_key)
    try:
        pins = json.loads(pins_path.read_text(encoding="utf-8"))
        if not isinstance(pins, dict):
            pins = {}
    except (OSError, ValueError):
        pins = {}
    digest: str | None = None
    if manifest.backend is None:
        pins.pop(dir_name, None)  # a backend-less reinstall clears stale pins
    else:
        entry_path = (pkg_path / manifest.backend.entry).resolve()
        if not is_within(entry_path, pkg_path.resolve()) or not entry_path.is_file():
            log.warning("backend pin: %s missing declared entry %s",
                        dir_name, manifest.backend.entry)
            return None
        digest = entry_digest(entry_path.read_bytes())
        pins[dir_name] = digest
    try:
        _write_pins(pins_path, pins)
    except OSError:
        log.warning("backend pin: could not persist %s", pins_path, exc_info=True)
        return None
    return digest


def pinned_entry_digest(user_key: str, dir_name: str) -> str | None:
    """The promote/install-time pin for verify-on-read; None = unpinned
    (a hand-placed dev package — invocation still digests and records)."""
    try:
        pins = json.loads(_pins_path(user_key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = pins.get(dir_name) if isinstance(pins, dict) else None
    return value if isinstance(value, str) and value else None


def _harness_files() -> dict[str, bytes]:
    """The Curio-owned files every worker gets: harness + the ONE contract
    module (copied fresh per invocation — never taken from the package)."""
    here = Path(__file__).resolve().parent
    return {
        bc.HARNESS_FILENAME: (here / "backend_harness.py").read_bytes(),
        "backend_contract.py": Path(bc.__file__).resolve().read_bytes(),
    }


def invoke_from_files(
    files: Mapping[str, bytes],
    entry_rel: str,
    handler: str,
    payload: Any,
    *,
    net_allowed: bool,
    limits: WorkerLimits,
    data_dir: Path | None = None,
    overlay_dir: Path | None = None,
    cancel: threading.Event | None = None,
    build_id: str = "pkgbackend",
) -> tuple[dict[str, Any] | None, WorkerResult]:
    """Run ONE harness invocation over an explicit file map.

    The shared engine under both consumers: :func:`invoke_handler` (installed
    packages) and the build pipeline's probing phase (draft files — memo
    dev/91 §3, commit 3). Returns ``(reply_envelope_or_None, worker_result)``
    — the reply is ``None`` when the worker died without writing one; envelope
    validation errors raise :class:`~.backend_contract.BackendContractError`.
    """
    request = bc.build_request(handler, payload)  # BackendContractError → caller
    workspace = create_workspace(build_id)
    try:
        inputs: dict[str, bytes] = dict(_harness_files())
        inputs.update(files)
        inputs[bc.REQUEST_FILENAME] = request
        populate_inputs(workspace, inputs)
        extra_env = {
            "CURIO_PKG_ENTRY": entry_rel,
            "CURIO_PKG_NET_ALLOWED": "1" if net_allowed else "0",
        }
        if data_dir is not None:
            data_dir.mkdir(parents=True, exist_ok=True)
            extra_env[bc.DATA_DIR_ENV] = str(data_dir)
        if overlay_dir is not None:
            # The reserved §0.1 Option-2 slot: a per-package pip --target
            # overlay rides PYTHONPATH — parameter values, not a redesign.
            extra_env["PYTHONPATH"] = str(overlay_dir)
        result = run_worker(
            workspace,
            [sandbox_interpreter(), str(workspace.input_dir / bc.HARNESS_FILENAME)],
            limits=limits,
            cancel=cancel,
            extra_env=extra_env,
        )
        reply_path = workspace.output_dir / bc.REPLY_FILENAME
        if not reply_path.is_file():
            return None, result
        envelope = bc.parse_reply(reply_path.read_bytes())
        return envelope, result
    finally:
        destroy_workspace(workspace)


def _backend_tree(pkg_path: Path) -> dict[str, bytes]:
    """The package's ``backend/`` files as workspace inputs, bounds-checked."""
    base = (pkg_path / "backend").resolve()
    files: dict[str, bytes] = {}
    total = 0
    if not base.is_dir():
        return files
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        if not is_within(p.resolve(), base):
            raise BackendRuntimeError(
                "the package's backend/ tree escapes its directory — reinstall the package",
                409,
            )
        data = p.read_bytes()
        total += len(data)
        files[f"backend/{p.relative_to(base).as_posix()}"] = data
        if len(files) > _BACKEND_TREE_MAX_FILES or total > _BACKEND_TREE_MAX_BYTES:
            raise BackendRuntimeError(
                "the package's backend/ tree exceeds the invocation bounds "
                f"({_BACKEND_TREE_MAX_FILES} files / "
                f"{_BACKEND_TREE_MAX_BYTES // (1024 * 1024)} MiB)",
                502,
            )
    return files


@dataclass(frozen=True)
class _Invocation:
    """What the READ phase learned about the installed package, taken under
    the per-target lock and consumed by the worker phase outside it."""

    backend: Any
    timeout_class: str
    digest: str
    data_dir: Path
    data_bytes: int
    files: dict[str, bytes]
    net_allowed: bool
    overlay_dir: Path | None


def invoke_handler(
    user_key: str,
    dir_name: str,
    handler: str,
    payload: Any,
    *,
    expected_entry_digest: str | None = None,
    limits: WorkerLimits | None = None,
    overlay_dir: Path | None = None,
    cancel: threading.Event | None = None,
    package_key: str | None = None,
) -> dict[str, Any]:
    """Invoke one declared handler of an installed package — the ONLY way
    package server code runs (memo dev/91 §8.1).

    Returns ``{"reply": <curio.pkgbackend.v1 envelope>, "invocationId",
    "durationMs", "limitsApplied", "entryDigest", "workerStatus"}``. Raises
    :class:`BackendRuntimeError` with the memo's status matrix: 404 unknown
    package/backend/handler, 409 digest drift, 413/422 payload bounds,
    503 no worker slot, 507 data dir over cap, 502 worker/contract failure.

    *package_key* is the store the package is read from, *user_key*'s when
    None: the dataflow owner's, for an editor she invited calling a package
    her dataflow uses (``application/backend_invoke.py``). The package and its
    library overlay are then read from her store, read-only, while the data
    dir, the ledger and the breaker stay *user_key*'s.

    Four steps (memo dev/143 B3): the READ phase under the target lock, the
    quarantine gate, the worker slot, then the worker run whose outcome the
    ledger and the breaker record however it ends.
    """
    invocation_id = uuid.uuid4().hex
    # dev/92 B-1: the whole READ phase — manifest, pin verify, entry/tree
    # copies into memory — runs under the SAME per-target lock promotes hold,
    # so an invocation never observes the installer's non-atomic rmtree+move
    # window or a files-vs-pin mismatch. Microseconds of hold time; the
    # sandbox worker always runs OUTSIDE the lock.
    with target_lock(package_key or user_key, dir_name):
        inv = _read_installed_backend(
            user_key, dir_name, handler, expected_entry_digest, overlay_dir, package_key=package_key,
        )
    worker_limits = limits or LIMITS_BY_TIMEOUT_CLASS.get(
        inv.timeout_class, LIMITS_BY_TIMEOUT_CLASS["standard"]
    )
    breaker_key = (user_key, dir_name, handler)
    _refuse_if_quarantined(user_key, dir_name, handler, inv.digest, invocation_id, breaker_key)
    _acquire_worker_slot()
    started = time.monotonic()
    row: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "invocationId": invocation_id,
        "handler": handler,
        "entryDigest": inv.digest,
        "payloadBytes": None,
        "resultBytes": None,
        "dataDirBytes": inv.data_bytes,
    }
    try:
        return _run_invocation(inv, handler, payload, worker_limits, cancel, invocation_id, row)
    except bc.BackendContractError as exc:
        # parse_reply on the worker's reply file — raw bytes never pass.
        row["status"] = "bad-reply"
        row["error"] = str(exc)
        raise BackendRuntimeError(f"the backend reply violated the contract: {exc}", 502) from exc
    finally:
        _settle_invocation(user_key, dir_name, breaker_key, inv.digest, row, started)


def _read_installed_backend(
    user_key: str, dir_name: str, handler: str,
    expected_entry_digest: str | None, overlay_dir: Path | None,
    *, package_key: str | None = None,
) -> _Invocation:
    """The READ phase: the manifest, the declared handler, the pinned entry, the
    data-dir cap, the backend tree and the overlay, every refusal with its
    status. The package and its overlay are read from *package_key*'s store,
    *user_key*'s when None; the data dir is *user_key*'s."""
    source_key = package_key or user_key
    try:
        pkg_path = package_dir(source_key, dir_name)
    except Exception as exc:  # PackageIdError/PathTraversalError — bad name
        raise BackendRuntimeError(f"invalid package directory name: {exc}", 404) from exc
    if not pkg_path.is_dir():
        raise BackendRuntimeError(f"package {dir_name!r} is not installed", 404)
    try:
        manifest = load_package_manifest(pkg_path)
    except ManifestError as exc:
        raise BackendRuntimeError(
            f"package {dir_name!r} has an unreadable manifest — reinstall it ({exc})", 409
        ) from exc
    backend = manifest.backend
    if backend is None:
        raise BackendRuntimeError(
            f"package {dir_name!r} declares no backend surface", 404
        )
    timeout_class = backend.timeout_class_for(handler)
    if timeout_class is None:
        raise BackendRuntimeError(
            f"handler {handler!r} is not declared by {dir_name!r} "
            f"(declared: {backend.handler_names})", 404,
        )

    entry_path = (pkg_path / backend.entry).resolve()
    if not is_within(entry_path, pkg_path.resolve()) or not entry_path.is_file():
        raise BackendRuntimeError(
            f"the backend entry {backend.entry!r} is missing from the installed "
            "package — reinstall it", 409,
        )
    entry_bytes = entry_path.read_bytes()
    digest = entry_digest(entry_bytes)
    if expected_entry_digest and digest != expected_entry_digest:
        raise BackendRuntimeError(
            "the backend entry changed on disk since install (digest mismatch) — "
            "reinstall the package before invoking it", 409,
        )

    data_dir = _data_dir(user_key, dir_name)
    data_bytes = _dir_size_bytes(data_dir)
    if data_bytes > DATA_DIR_MAX_BYTES:
        raise BackendRuntimeError(
            f"the package's persistent data dir holds {data_bytes} bytes — over "
            f"the {DATA_DIR_MAX_BYTES // (1024 * 1024)} MiB cap; the handler (or an "
            "uninstall) must clear it before the next invocation", 507,
        )

    files = _backend_tree(pkg_path)
    net_allowed = bc.PERMISSION_SERVER_NETWORK in manifest.permissions
    # dev/97: auto-resolve the package's dependency overlay INSIDE the
    # B-1 lock (a promote wiping/rebuilding it holds the same lock, so an
    # invocation never sees a half-built overlay), nor one a take-back left
    # (built_overlay). The explicit parameter stays the test seam and always
    # wins.
    if overlay_dir is None:
        overlay_dir = built_overlay(source_key, dir_name)
    return _Invocation(
        backend=backend, timeout_class=timeout_class, digest=digest,
        data_dir=data_dir, data_bytes=data_bytes, files=files,
        net_allowed=net_allowed, overlay_dir=overlay_dir,
    )


def _refuse_if_quarantined(
    user_key: str, dir_name: str, handler: str, digest: str,
    invocation_id: str, breaker_key: tuple[str, str, str],
) -> None:
    # dev/92 B-3: the quarantine breaker gates BEFORE any slot or worker is
    # spent — a crash-looping handler stops burning wall-clock per click. The
    # check runs after pin verification so a reinstall's new digest resets it.
    remaining = _breaker_check(breaker_key, digest)
    if remaining is None:
        return
    wait_s = int(remaining) + 1
    _append_ledger(user_key, dir_name, {
        "ts": datetime.now(timezone.utc).isoformat(),
        "invocationId": invocation_id,
        "handler": handler,
        "entryDigest": digest,
        "status": "quarantined",
        "cooldownRemainingSeconds": wait_s,
    })
    raise BackendRuntimeError(
        f"handler {handler!r} is quarantined after "
        f"{QUARANTINE_THRESHOLD} consecutive worker failures — retries "
        f"resume in {wait_s}s; a reinstall clears it immediately", 503,
    )


def _acquire_worker_slot() -> None:
    if not _worker_slots.acquire(timeout=_SLOT_WAIT_SECONDS):
        raise BackendRuntimeError(
            "no backend worker slot became available — the sandbox runs at most "
            f"{MAX_CONCURRENT_WORKERS} workers; retry shortly", 503,
        )


def _run_invocation(
    inv: _Invocation, handler: str, payload: Any, worker_limits: WorkerLimits,
    cancel: threading.Event | None, invocation_id: str, row: dict[str, Any],
) -> dict[str, Any]:
    """The worker phase: one harness invocation, its outcome classified into
    the ledger *row* — refused (413/422), worker-<status>, no-reply, or the
    reply's own verdict — and the result payload on success."""
    try:
        row["payloadBytes"] = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        pass  # build_request refuses it below with the honest 422
    try:
        envelope, result = invoke_from_files(
            inv.files, inv.backend.entry, handler, payload,
            net_allowed=inv.net_allowed, limits=worker_limits,
            data_dir=inv.data_dir, overlay_dir=inv.overlay_dir, cancel=cancel,
            build_id=f"pkgbackend-{invocation_id[:8]}",
        )
    except bc.BackendContractError as exc:
        status = 413 if "bound" in str(exc) else 422
        row.update(status="refused", error=str(exc))
        raise BackendRuntimeError(str(exc), status) from exc
    row["workerStatus"] = result.status
    row["durationMs"] = int(result.duration_seconds * 1000)
    row["limitsApplied"] = list(result.limits_applied)
    if result.status != "ok":
        row["status"] = "worker-" + result.status
        detail = result.stderr_tail or result.stdout_tail
        raise BackendRuntimeError(
            f"the backend worker did not complete ({result.status})"
            + (f": {detail}" if detail else ""), 502,
        )
    if envelope is None:
        row["status"] = "no-reply"
        detail = result.stderr_tail or result.stdout_tail
        raise BackendRuntimeError(
            "the backend worker exited without a reply envelope"
            + (f": {detail}" if detail else ""), 502,
        )
    row["status"] = "ok" if envelope["ok"] else f"reply-{envelope.get('kind')}"
    row["resultBytes"] = len(json.dumps(envelope, ensure_ascii=False).encode("utf-8"))
    return {
        "reply": envelope,
        "invocationId": invocation_id,
        "durationMs": row["durationMs"],
        "limitsApplied": row["limitsApplied"],
        "entryDigest": inv.digest,
        "workerStatus": result.status,
    }


def _settle_invocation(
    user_key: str, dir_name: str, breaker_key: tuple[str, str, str], digest: str,
    row: dict[str, Any], started: float,
) -> None:
    """However the worker phase ended: release the slot, feed the breaker, write the ledger."""
    _worker_slots.release()
    row.setdefault("durationMs", int((time.monotonic() - started) * 1000))
    # dev/92 B-3: ONE classification, two consumers — the ledger's status
    # taxonomy drives the breaker. Infrastructure failures count; ok and
    # well-formed reply-* envelopes reset; a refused payload (413/422)
    # says nothing about the worker and touches neither.
    status_val = row.get("status")
    if isinstance(status_val, str) and status_val != "refused":
        _breaker_record(breaker_key, digest, infrastructure_failure=(
            status_val.startswith("worker-")
            or status_val in ("no-reply", "bad-reply")))
    _append_ledger(user_key, dir_name, row)

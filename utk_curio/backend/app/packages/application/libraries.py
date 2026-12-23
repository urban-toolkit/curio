"""Per-user "Installed libraries" list.

The `/api/libraries` surface backs the "Installed libraries" menu (formerly
"Python packages"). Two distinct populations live here:

- **Standalone**: libraries the user added directly through the modal -
  things like ``numpy`` or ``scikit-learn==1.4.0`` that aren't tied to any
  installed node package. Persisted globally per user (one file per user),
  so the same set is available across every project. Stored as a JSON
  file at ``.curio/users/<user_key>/installed-libraries.json`` with shape::

      { "version": 1, "python": ["numpy", ...], "js": [...] }

- **Package-derived**: libraries declared by an installed node package's
  ``manifest.dependencies.{python,js}``. These are *read-only* from the
  modal's perspective - they get installed automatically by the catalog
  flow (see ``pip_runner.py``) and taken back by a package's removal
  (:func:`take_back_after_a_removal`).
  We surface them in the list so the user knows what's on their machine
  and why.

A corrupt or missing file is treated as an empty list (matches the
defaults/seed-state convention - startup is never blockable by a bad JSON).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.repositories import left_behind
from utk_curio.backend.app.packages.repositories.store import (
    _user_key_segment,
    _users_base,
    list_user_packages,
    package_dir,
)
from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.infrastructure import (
    backend_runtime as packages_backend_runtime,
    pip_runner as packages_pip_runner,
)
from utk_curio.backend.app.packages.infrastructure.target_locks import target_lock
from utk_curio.backend.app.packages.application import (
    provisioning as packages_provisioning,
    store_reads as packages_store_reads,
)
from utk_curio.backend.app.packages.infrastructure.pip_runner import PipInstallError, PipSpecError
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.domain.errors import PackageServiceError

log = logging.getLogger(__name__)

_FILENAME = "installed-libraries.json"
_SCHEMA_VERSION = 1
_KINDS = ("python", "js")


@dataclass(frozen=True)
class LibraryEntry:
    name: str
    spec: str  # PEP 440 / npm-ish spec, or "" for "latest"
    kind: str  # "python" or "js"
    source: str  # "standalone" or "<packageId>@<major>"
    # Whether the library is actually present at the declared spec where the
    # package's install puts it (``provisioning.missing_libraries``). ``None``
    # for ``js`` (no runtime check). A package can
    # *declare* a dep that was never installed (or was later pip-uninstalled),
    # so the modal must distinguish "declared" from "actually installed".
    installed: bool | None = None


@dataclass(frozen=True)
class LibraryList:
    standalone: dict[str, list[str]] = field(default_factory=dict)
    """``{"python": [...], "js": [...]}`` - bare spec strings as written
    by the user (``"numpy"``, ``"scikit-learn==1.4.0"``)."""
    from_packages: list[LibraryEntry] = field(default_factory=list)
    """Flat list with attribution; one entry per (package, library)."""


def _path(user_key: str) -> Path:
    return _users_base() / _user_key_segment(user_key) / _FILENAME


def _read_raw(user_key: str) -> dict:
    """The account's own list, kind-keyed, empty when there is none. Raises
    ``OSError`` when it is there and does not read, and ``ValueError`` when
    it does not parse as a list: a take-back cannot decide then, since it
    may name any library (:func:`not_asked_for`), and a give-way takes
    nothing out (:func:`give_way_to_the_image`)."""
    p = _path(user_key)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"python": [], "js": []}
    if not isinstance(raw, dict):
        raise ValueError(f"{p} does not hold a list of libraries")
    return {
        kind: [s for s in (raw.get(kind) or []) if isinstance(s, str) and s.strip()]
        for kind in _KINDS
    }


def _load_raw(user_key: str) -> dict:
    """:func:`_read_raw` as the dialog reads it: a list that does not read
    or parse reads as empty."""
    try:
        return _read_raw(user_key)
    except (OSError, ValueError):
        log.warning("Corrupt %s for %s - treating as empty", _FILENAME, user_key)
        return {"python": [], "js": []}


def _save_raw(user_key: str, data: dict) -> None:
    p = _path(user_key)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": _SCHEMA_VERSION,
        **{kind: sorted(set(data.get(kind) or [])) for kind in _KINDS},
    }
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def list_standalone(user_key: str) -> dict[str, list[str]]:
    """Return the user's standalone library list, kind-keyed."""
    return _load_raw(user_key)


def add_library(user_key: str, kind: str, spec: str) -> dict[str, list[str]]:
    """Add *spec* to the user's standalone list under *kind*; idempotent."""
    if kind not in _KINDS:
        raise ValueError(f"unknown kind {kind!r}; expected one of {_KINDS}")
    spec = (spec or "").strip()
    if not spec:
        raise ValueError("library spec must be non-empty")
    current = _load_raw(user_key)
    if spec not in current[kind]:
        current[kind].append(spec)
        _save_raw(user_key, current)
    return current


def remove_library(user_key: str, kind: str, spec: str) -> dict[str, list[str]]:
    """Drop *spec* from the user's standalone list; idempotent."""
    if kind not in _KINDS:
        raise ValueError(f"unknown kind {kind!r}; expected one of {_KINDS}")
    spec = (spec or "").strip()
    current = _load_raw(user_key)
    if spec in current[kind]:
        current[kind].remove(spec)
        _save_raw(user_key, current)
    return current


def _canonical(name: str) -> str:
    """PEP 503 normalisation: ``Scikit_Learn`` and ``scikit-learn`` are one."""
    return re.sub(r"[-_.]+", "-", name).lower()


def listed_by_others(user_key: str, kind: str, name: str, name_of) -> bool:
    """True if any user other than *user_key* lists *name* under *kind*.

    Every user's list is bookkeeping over ONE interpreter, so dropping an entry
    from yours must not uninstall what someone else asked for (#309).
    *name_of* maps a stored spec (``"scikit-learn==1.4.0"``) to its name.
    """
    base = _users_base()
    if not base.is_dir():
        return False
    wanted = _canonical(name)
    for entry in base.iterdir():
        if entry.name == user_key or not (entry / _FILENAME).is_file():
            continue
        try:
            other = _user_key_segment(entry.name)
        except ValueError:
            continue
        if any(_canonical(name_of(s)) == wanted for s in _load_raw(other)[kind]):
            return True
    return False


def package_derived(user_key: str) -> list[LibraryEntry]:
    """Read every installed package's manifest and collect their
    declared python + js deps. One entry per ``(package, lib)`` pair -
    no de-dup across packages so the user sees which package brought
    each library in.
    """
    # Snapshot the declarations under the seed lock (memo dev/99); the
    # presence probes below are importlib-metadata work, not store reads, and
    # run after release so the hold stays bounded to local manifest I/O.
    declared: list[tuple[str, dict[str, str], dict[str, str], str]] = []
    with package_seed_lock(user_key, shared=True):
        for package_path in list_user_packages(user_key):
            try:
                m = load_package_manifest(package_path)
            except ManifestError:
                continue
            declared.append((
                package_path.name, dict(m.python_deps or {}), dict(m.js_deps or {}),
                packages_backend_runtime.dep_destinations(m)[0],
            ))

    out: list[LibraryEntry] = []
    finds = packages_provisioning.node_code_finds(user_key)
    for source, python_deps, js_deps, destination in declared:
        missing = packages_provisioning.missing_libraries(user_key, source, python_deps, destination, finds)
        for name, spec in python_deps.items():
            # A package can declare a dep that isn't actually present (never
            # installed, or pip-uninstalled later) - surface real state.
            out.append(LibraryEntry(
                name=name, spec=spec, kind="python", source=source,
                installed=name not in missing,
            ))
        for name, spec in js_deps.items():
            out.append(LibraryEntry(name=name, spec=spec, kind="js", source=source))
    return out


def aggregate(user_key: str) -> LibraryList:
    """One-shot read of everything the modal needs to render."""
    return LibraryList(
        standalone=_load_raw(user_key),
        from_packages=package_derived(user_key),
    )


def split_lib_spec(spec: str) -> tuple[str, str]:
    """Split ``"name<spec>"`` into ``(name, "<spec>")``. The version part
    may be empty for bare names. Recognises PEP 440 comparators + the
    npm-ish ``@version`` separator (kept verbatim so the user's exact
    string round-trips through storage)."""
    s = spec.strip()
    for sep_start, _ in [(i, c) for i, c in enumerate(s) if c in "=<>~!"]:
        return s[:sep_start], s[sep_start:]
    if "@" in s and not s.startswith("@"):
        i = s.index("@")
        return s[:i], s[i + 1:]
    return s, ""


def any_package_declares(user_key: str, lib_name: str, kind: str) -> bool:
    """True if any installed package's manifest declares *lib_name* under
    ``dependencies.<kind>``. Used to gate pip uninstall on standalone
    remove - if a package needs the lib, we keep it on disk."""
    with package_seed_lock(user_key, shared=True):  # memo dev/99: one consistent walk
        for package_path in list_user_packages(user_key):
            try:
                m = load_package_manifest(package_path)
            except ManifestError:
                continue
            deps = (m.python_deps if kind == "python" else m.js_deps) or {}
            if lib_name in deps:
                return True
    return False


def install_user_library(user_key: str, name: str, version: str):
    """Install one standalone library for *user_key*, wherever their nodes
    import from.

    The libraries dialog's half of the #332 split, and the same rule
    :func:`provisioning.provision_python_deps` follows: the calling user's own
    tree under isolation, the shared interpreter without it. Raises what pip
    raises - the route turns a bad requirement into a 400 and a failed install
    into a 502. A tree that cannot be made, or whose lock cannot be taken
    (``provisioning.holding_the_tree``), is a failed install too.
    """
    deps = {name: version}
    if not packages_backend_runtime.per_user_node_envs():
        return packages_pip_runner.install_python_deps(deps)
    try:
        overlay = packages_backend_runtime.make_user_node_overlay_dir(user_key)
    except OSError as exc:
        raise PipInstallError(f"the folder of this account's libraries could not be made: {exc}") from exc
    with target_lock(user_key, packages_provisioning.NODE_OVERLAY_LOCK), \
            packages_pip_runner.for_account(user_key), \
            packages_provisioning.holding_the_tree(overlay):
        # In front of the image's libraries, which win where they meet the
        # version asked: only what the image lacks goes into the tree.
        return packages_pip_runner.install_python_deps_to_target(deps, str(overlay), in_front=True)


def uninstall_user_library(user_key: str, name: str):
    """Remove one standalone library from wherever *user_key*'s nodes import it.

    The mirror of :func:`install_user_library`, and it has to be: under
    isolation the library lives in that user's own overlay, so running
    ``pip uninstall`` against the shared interpreter would both fail to remove
    their copy and risk removing a host-level package something else needs.
    """
    return uninstall_user_libraries(user_key, [name])


def uninstall_user_libraries(user_key: str, names):
    """:func:`uninstall_user_library` for several libraries at once: one pip
    run, or one walk of the user's tree, holding where they are imported
    from (:func:`_holding_where_nodes_import`).

    A removal takes its libraries back through this
    (:func:`take_back_after_a_removal`), inside the hold it decided in, so
    they leave from where their install put them. For an account with no
    tree of its own under per-user node environments it holds nothing
    (:func:`_no_libraries_there`).
    """
    names = list(names)
    if _no_libraries_there(user_key):
        # Nothing was ever installed for this user; saying so beats raising.
        return packages_pip_runner.UninstallReport(removed=[], kept=names)
    with _holding_where_nodes_import(user_key) as tree:
        if tree is None:
            return packages_pip_runner.uninstall_python_deps(names)
        if not tree.is_dir():
            # Nothing was ever installed for this user; saying so beats raising.
            return packages_pip_runner.UninstallReport(removed=[], kept=names)
        return packages_pip_runner.uninstall_python_deps_from_target(names, str(tree))


#: The accounts whose node libraries each thread holds now
#: (:func:`_holding_where_nodes_import`).
_holding = threading.local()


@contextlib.contextmanager
def _holding_where_nodes_import(user_key: str):
    """Hold where *user_key*'s node code imports its libraries from, as an
    add holds it to decide what to put there. Under per-user node
    environments that is the account's own tree: the lock its changes take
    in this process (``target_locks``), then the one pip's runs into it take
    across processes (``pip_runner.holding_tree``), in that order, as
    ``provisioning.provision_user_node_deps`` takes them. Without them it is
    this interpreter: the lock pip's runs into it take, inside which
    ``pip_runner.install_python_deps`` decides what to install
    (``pip_runner.holding_the_interpreter``). Yields the tree, or None for
    the interpreter. A thread that holds it already holds it on."""
    tree = (packages_backend_runtime.user_node_overlay_dir(user_key)
            if packages_backend_runtime.per_user_node_envs() else None)
    held = getattr(_holding, "accounts", None)
    if held is None:
        held = _holding.accounts = set()
    if user_key in held:
        yield tree
        return
    with contextlib.ExitStack() as stack:
        if tree is None:
            stack.enter_context(packages_pip_runner.holding_the_interpreter())
        else:
            stack.enter_context(target_lock(user_key, packages_provisioning.NODE_OVERLAY_LOCK))
            stack.enter_context(packages_pip_runner.holding_tree(tree))
        held.add(user_key)
        try:
            yield tree
        finally:
            held.discard(user_key)


def _no_libraries_there(user_key: str) -> bool:
    """Whether *user_key*'s node code imports from a tree of its own that is
    not there: under per-user node environments, an account none of whose
    libraries was ever installed. A take-back there has nothing to take back
    and takes no lock, so it makes no lock's file in pip's folder
    (``pip_runner.holding_tree``)."""
    return (packages_backend_runtime.per_user_node_envs()
            and not packages_backend_runtime.user_node_overlay_dir(user_key).is_dir())


#: What a removal raises, with 503, when it cannot hold where node code
#: imports from before what it removes leaves (:func:`holding_for_a_take_back`).
NOT_REMOVED = "{what} was not removed: {where} could not be locked: {error}"


@contextlib.contextmanager
def holding_for_a_take_back(user_key: str, what: str, libraries):
    """Hold where *user_key*'s node code imports from
    (:func:`_holding_where_nodes_import`) for a removal of *what* that takes
    back *libraries* after it (:func:`take_back_after_a_removal`), from
    before *what* leaves: the take-back then holds it on, as a thread that
    holds it already does. With no *libraries*, or under per-user node
    environments for an account with no tree of its own
    (:func:`_no_libraries_there`), it takes no lock.

    An ``OSError`` of taking its lock, as one where the lock's file opens
    (``file_locks.interprocess_lock``), raises a ``PackageServiceError``
    with 503 (:data:`NOT_REMOVED`) before *what* leaves, and *what* stays,
    with its libraries, for a later removal, which takes them back: Remove
    from account (``store_install.remove_package``) and a library's Remove
    in Installed libraries (:func:`remove_standalone_library`) answer it, a
    prune leaves its packages out (``prune.prune_unreferenced_packages``),
    and a start's take-off keeps a guest package's copy for a later start
    (``guest_packages._take_off``), as ``test_user_node_envs.py``'s
    ``TestARemovalWhoseLibrariesCannotBeLocked`` shows for each."""
    if not libraries or _no_libraries_there(user_key):
        yield
        return
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(_holding_where_nodes_import(user_key))
        except OSError as exc:
            where = ("the folder of this account's libraries" if packages_backend_runtime.per_user_node_envs()
                     else "this interpreter's libraries")
            raise PackageServiceError(NOT_REMOVED.format(what=what, where=where, error=exc), 503) from exc
        yield


class Undecided(Exception):
    """A take-back could not tell which libraries nothing asks for: a
    package of an account's store, or an account's own list, is there and
    cannot be read (:func:`not_asked_for`), or, without isolation, the record
    of what Curio's pip installed cannot be read or locked
    (``pip_runner.installed_here``). It takes nothing back then
    (:func:`take_back_after_a_removal`)."""


def names_to_take_back(user_key: str, names) -> list[str]:
    """The libraries among *names* that may leave where *user_key*'s nodes
    import them from, sorted: those nothing asks for any more, which Curio
    put there. Every removal takes back only these
    (:func:`take_back_after_a_removal`), the dialog's Remove among them.
    Raises :class:`Undecided` when it cannot tell.

    Under fork isolation that is the account's own tree, which no other
    account imports from and only Curio's pip writes, so only the account's
    own packages and list count. A library the install found the image held
    at an accepted version, such as its torch, was never copied into it, and
    the shared interpreter is not touched.

    Without isolation it is the one interpreter Curio runs on and every
    account's nodes import from. A library leaves it only when this server's
    own pip installed it there (``pip_runner.installed_here``) and no
    account's packages or list asks for it: what the interpreter held before
    (requirements, the image's torch, the shipped catalog's libraries, the
    user's own, and one the dialog found already installed) stays, whoever
    declared or listed it."""
    isolated = packages_backend_runtime.per_user_node_envs()
    kept = not_asked_for([user_key] if isolated else accounts(), names)
    if isolated or not kept:
        return kept
    try:
        return packages_pip_runner.installed_here(kept)
    except OSError as exc:
        raise Undecided(f"the record of what Curio's pip installed does not read: {exc}") from exc


def give_way_to_the_image(user_key: str) -> list[str]:
    """Take out of *user_key*'s own node libraries each copy of a library the
    account's packages declare that hides the image's copy where the image's
    meets every range they declare it at, and that the tree's other libraries
    need at no other version: an earlier start or add put it there, and in
    front of the image's it gave the account another torch than the image's
    CUDA one. A library the account's own list names stays, as the account's
    own choice, and every one stays when a package of the account's cannot be
    read, or when that list cannot, since it may name any library: a warning
    says so for the list, and the next give-way, a removal's or a start's,
    decides once it reads (``test_left_behind.py``'s
    ``TestAGiveWayWhileTheOwnListDoesNotRead``). Its own requirements stay
    in the tree, as ``pip uninstall`` leaves them. The names taken out,
    sorted.

    A copy whose RECORD does not read stays whole in the tree, in front of
    the image's (``pip_runner.uninstall_python_deps_from_target``): it is not
    among the names taken out, a warning names it, and the next give-way, a
    removal's or a start's, finds it in the tree again and takes it out once
    its RECORD reads. The tree keeps it for that: the record of what
    take-backs left gets no entry, since a package asks for the library, and
    a take-back takes out only what nothing asks for (``test_left_behind.py``'s
    ``test_a_give_way_leaves_a_copy_whose_record_does_not_read_and_says_so``).
    A copy with no RECORD at all, which ``pip uninstall`` refuses too, loses
    its metadata alone (``pip_runner._remove_one_distribution``): its files
    stay in front of the image's, so it is not among the names taken out
    either, and a warning names it (``test_left_behind.py``'s
    ``test_a_give_way_names_a_copy_with_no_record_as_not_taken_out``).

    A lock owner (memo dev/99): the account's store is walked under its seed
    lock, as :func:`not_asked_for` walks it, and the lock covers the walk
    alone, never the removal after it. The walk comes once the tree's own
    locks are held, in the locks' order (an Apply's or a rollback's lock of
    its package, then where node code imports from, then a package's
    overlay, then the seed lock, then the pins' lock, the one lock taken
    under the seed lock), as an add and a removal's take-back hold them
    (:func:`_holding_where_nodes_import`), which a removal that holds them
    already holds on: a removal's give-way can wait for the tree behind
    another pip run, and a package an add put into the store meanwhile,
    before its own pip run, has to count."""
    if not packages_backend_runtime.per_user_node_envs():
        return []
    overlay = packages_backend_runtime.user_node_overlay_dir(user_key)
    if not overlay.is_dir():
        return []
    with _holding_where_nodes_import(user_key):
        declared: dict[str, list[str]] = {}
        with package_seed_lock(user_key, shared=True):  # memo dev/99: one consistent walk
            for package_path in list_user_packages(user_key):
                try:
                    manifest = load_package_manifest(package_path)
                except (ManifestError, OSError):
                    return []
                for name, spec in (manifest.python_deps or {}).items():
                    # By PEP 503 name: two packages may spell one library apart.
                    declared.setdefault(_canonical(name), []).append(spec)
        if not declared:
            return []
        try:
            listed = _read_raw(user_key)["python"]
        except (OSError, ValueError) as exc:
            log.warning("Left account %s's node libraries as they are: its own list of libraries does not read, "
                        "and it may name any of them: %s", user_key, exc)
            return []
        own = [split_lib_spec(spec)[0] for spec in listed]
        names = packages_pip_runner.copies_this_interpreter_meets(declared, str(overlay), keep=own)
        if not names:
            return []
        report = packages_pip_runner.uninstall_python_deps_from_target(names, str(overlay))
    if report.unread:
        log.warning("Left %s in account %s's node libraries, in front of the image's copies: the list of their "
                    "files could not be read, and the next give-way tries again", report.unread, user_key)
    files_stay = [name for name in names if name not in report.removed and name not in report.unread]
    if files_stay:
        log.warning("Left the files of %s in account %s's node libraries, in front of the image's copies: with no "
                    "list of their files, only their metadata went", files_stay, user_key)
    names = [name for name in names if name in report.removed]
    if names:
        log.info("Took %s out of account %s's node libraries: the image's copies meet every range", names, user_key)
    return names


def give_way_after_a_removal(user_key: str) -> list[str]:
    """:func:`give_way_to_the_image` after a removal: of a package, from its
    last dataflow, from the account, or by a start's take-off of a guest
    package, of the copy an install over it replaced, of a copy a failed add
    made, or of a library in Installed libraries, each after the take-back
    of its libraries (:func:`take_back_after_a_removal`).
    A library another package of the account's still asks for stays, and its
    copy in the account's tree, which the removed package or list entry put
    there, goes where the image's copy meets every range left, as the next
    start would take it. The removal is done already, so a failure is logged
    and the next start gives way instead. The names taken out, sorted."""
    try:
        return give_way_to_the_image(user_key)
    except (PipInstallError, OSError) as exc:
        log.warning("Account %s's node libraries could not give way to the image after a removal: %s",
                    user_key, exc)
        return []


def node_libraries_of(user_key: str, dir_name: str, *, strict: bool = False) -> set[str]:
    """The libraries the install of *dir_name*, in *user_key*'s store, put
    where node code imports from: those its manifest declares, when they go
    there (``backend_runtime.dep_destinations``, ``host`` or ``both``). A
    package whose libraries go to its own overlay alone loses them with its
    backend residue, and none of them is anywhere else. Empty when the store
    holds no copy of it that reads; with *strict*, only when it holds no
    copy, and a copy whose manifest does not read raises (``ValueError``,
    ``OSError``), since its libraries may be any
    (``prune.prune_unreferenced_packages``). Read before the package's files
    go, for :func:`take_back_after_a_removal`."""
    if strict:
        folder = package_dir(user_key, dir_name)
        if not folder.is_dir():
            return set()
        manifest = load_package_manifest(folder)
    else:
        manifest = packages_store_reads._read_manifest(user_key, dir_name)
        if manifest is None:
            return set()
    destination, _reason = packages_backend_runtime.dep_destinations(manifest)
    if destination not in ("host", "both"):
        return set()
    return set(manifest.python_deps or {})


def take_back_after_a_removal(user_key: str, libraries) -> list[str]:
    """After packages, or a library of the account's own list, left
    *user_key*'s account, take back *libraries*, those their installs put
    where node code imports from (:func:`node_libraries_of`), that nothing
    asks for now and Curio put there (:func:`names_to_take_back`), from where
    their install put them (:func:`uninstall_user_libraries`), then give way
    to the image (:func:`give_way_after_a_removal`): a library another
    package still asks for stays, and its copy in the account's tree goes
    where the image's meets every range left, as the next start would take
    it.

    The take-back decides and uninstalls in one hold of where node code
    imports from (:func:`_holding_where_nodes_import`), the hold an add
    decides what to install in. Decided before it, an add landing between
    the decision and the uninstall found a copy there, installed nothing,
    and the uninstall then took that copy out.

    What a removal gets: Remove from project on a package's last dataflow
    (``prune.py``), Remove from account (``store_install.remove_package``),
    each install over a store copy, for the copy it replaced
    (``store_install.install_package_from_archive``: an Update, Import
    package with replace, the wizard's Save and install, a model downloaded
    again, an applied build's rollback), an applied build once it can no
    longer roll back (``builder/promotion.confirm_nodes_created``), the
    seeder's refresh of a catalog copy nobody changed
    (``seeding.seed_dev_packages``), a guest package a start takes off
    (``guest_packages``), a failed add's take-back of each copy it made
    (``store_install._take_back``), and a library's Remove in
    Installed libraries (:func:`remove_standalone_library`). Remove from
    account, the prune, the take-off of a guest package and Installed
    libraries' Remove take this hold before the package or the library
    leaves (:func:`holding_for_a_take_back`), and the take-back holds it on.
    An install over a copy, an applied build once it can no longer roll back,
    the seeder's refresh and a failed add's take-back do not.

    The removal is done already, so a take-back whose lock cannot be taken,
    that cannot tell what nothing asks for (:class:`Undecided`), or whose
    uninstall fails, is logged, and its libraries stay, written
    into the record of what take-backs left (``repositories/left_behind.py``)
    by where node code imports from: the account's tree, or this
    interpreter. The entries it read stay in the record too. The next
    take-back there, a removal's or the next start's
    (:func:`take_back_what_was_left`), decides on them with its own, in its
    hold, and takes what it decided on out of the record: a library
    something asks for by then stays, and its entry goes
    (``test_left_behind.py``). A library the uninstall finds in the
    account's tree with a RECORD it cannot read stays as it was, and so does
    its entry, for the next take-back there (:func:`_keep_what_stayed_unread`,
    ``test_left_behind.py``'s ``TestALibraryWhoseRecordCannotBeRead``). One
    found with no RECORD, which ``pip uninstall`` refuses too, loses its
    metadata alone, and its entry goes: with no list of its files nothing
    can take more of it, and with its metadata gone no later take-back finds
    it (``pip_runner._remove_one_distribution``). Under per-user node
    environments an account with no tree of its own has no libraries where
    its node code imports from: the take-back takes no lock, and its entries
    leave the record (:func:`_no_libraries_there`).
    The names taken back, sorted."""
    in_tree = packages_backend_runtime.per_user_node_envs()
    if _no_libraries_there(user_key):
        _forget_libraries_left(left_behind.libraries_left(user_key, in_tree=True), in_tree=True)
        return []
    libraries = set(libraries or ())
    names: list[str] = []
    if libraries or left_behind.libraries_left(user_key, in_tree=in_tree):
        unread: list[str] = []
        try:
            with _holding_where_nodes_import(user_key):
                left = left_behind.libraries_left(user_key, in_tree=in_tree)
                names = names_to_take_back(user_key, libraries | {name for _account, name in left})
                if names:
                    unread = uninstall_user_libraries(user_key, names).unread
        except (PipInstallError, PipSpecError, OSError, Undecided) as exc:
            log.warning("Account %s's libraries %s could not be taken back after a removal, and stay "
                        "for the next start: %s", user_key, names or sorted(libraries), exc)
            try:
                left_behind.note_libraries(user_key, libraries, in_tree=in_tree)
            except OSError:
                log.warning("Account %s's libraries %s could not be recorded, and stay", user_key,
                            sorted(libraries), exc_info=True)
            names = []
        else:
            if unread:
                _keep_what_stayed_unread(user_key, libraries & set(unread), unread, in_tree=in_tree)
            _forget_libraries_left({key: seq for key, seq in left.items() if key[1] not in unread}, in_tree=in_tree)
            names = [name for name in names if name not in unread]
    give_way_after_a_removal(user_key)
    return names


def _keep_what_stayed_unread(user_key: str, own, unread, *, in_tree: bool) -> None:
    """The take-back found *unread* in *user_key*'s tree with a RECORD it
    could not read, and left each as it was
    (``pip_runner.uninstall_python_deps_from_target``): their entries stay
    in the record, and *own*, those of them the removal itself brought, are
    written into it, so the next take-back there, which finds them again,
    takes them out once their RECORD reads. A record that cannot be written
    is logged, and they stay."""
    log.warning("Account %s's libraries %s stay where node code imports from: the list of their files could "
                "not be read, and the next take-back there tries again", user_key, sorted(unread))
    try:
        left_behind.note_libraries(user_key, own, in_tree=in_tree)
    except OSError:
        log.warning("Account %s's libraries %s could not be recorded, and stay", user_key, sorted(own),
                    exc_info=True)


def _forget_libraries_left(left: left_behind.Left, *, in_tree: bool) -> None:
    """Take *left*, the record's entries a take-back decided on, out of the
    record; one that cannot be written keeps them, which is logged, and the
    next take-back there decides on them again."""
    try:
        left_behind.forget_libraries(left, in_tree=in_tree)
    except OSError:
        log.warning("Could not take %s out of the record of what take-backs left", sorted(left), exc_info=True)


def take_back_what_was_left() -> None:
    """At a start, in the home process's startup work, take back what a
    take-back left (``repositories/left_behind.py``): the libraries left
    where node code imports from now, each account's tree under per-user
    node environments or this interpreter without them, by
    :func:`take_back_after_a_removal` with no libraries of its own, and the
    dependency overlay of each package whose removal left it
    (``backend_runtime.take_back_overlay``). Libraries left at the other
    place wait for a start that imports from there. What cannot be taken
    back stays in the record for the next start, and a failure is logged:
    it never stops the start."""
    in_tree = packages_backend_runtime.per_user_node_envs()
    for user_key in left_behind.accounts_with_libraries_left(in_tree=in_tree):
        try:
            take_back_after_a_removal(user_key, ())
        except Exception:  # noqa: BLE001 - the start goes on, and the record keeps what stays
            log.warning("Could not take back the libraries a take-back left for account %s", user_key,
                        exc_info=True)
    for user_key, dir_name in sorted(left_behind.overlays_left()):
        try:
            packages_backend_runtime.take_back_overlay(user_key, dir_name)
        except Exception:  # noqa: BLE001 - the start goes on, and the record keeps what stays
            log.warning("Could not take back the overlay of %s a take-back left for account %s", dir_name,
                        user_key, exc_info=True)


def accounts() -> list[str]:
    """The key of each account with a folder of its own under the users' base."""
    base = _users_base()
    if not base.is_dir():
        return []
    keys: list[str] = []
    for entry in sorted(base.iterdir()):
        if not entry.is_dir():
            continue
        try:
            keys.append(_user_key_segment(entry.name))
        except ValueError:
            continue  # a folder no account is keyed by
    return keys


def not_asked_for(user_keys, names) -> list[str]:
    """The names among *names* that none of the accounts *user_keys* asks
    for, sorted: no package in their stores declares one, and none is on
    their own lists (this dialog's). Raises :class:`Undecided` when a
    package of theirs, or one of their lists, is there and cannot be read,
    since it may ask for any of them.

    A lock owner (memo dev/99): each account's store is walked under that
    account's seed lock, one account at a time. A package replaced in place is
    missing from the store between the installer's rmtree and its move, which
    run under the same lock, and a walk inside that window would give up a
    library the package declares. The lock covers the walk alone, never the
    uninstall a caller runs after it (``locks.package_seed_lock`` is a leaf).
    """
    asked: set[str] = set()
    for user_key in user_keys:
        with package_seed_lock(user_key, shared=True):  # memo dev/99: one consistent walk
            for package_path in list_user_packages(user_key):
                try:
                    m = load_package_manifest(package_path)
                except (ValueError, OSError) as exc:
                    raise Undecided(f"a package of account {user_key} does not read: {exc}") from exc
                asked.update(_canonical(lib) for lib in (m.python_deps or {}))
        try:
            own = _read_raw(user_key)["python"]
        except (ValueError, OSError) as exc:
            raise Undecided(f"account {user_key}'s own list of libraries does not read: {exc}") from exc
        asked.update(_canonical(split_lib_spec(spec)[0]) for spec in own)
    return sorted({name for name in names if _canonical(name) not in asked})


def user_library_import_failure(user_key: str, name: str):
    """Why *name* cannot be imported by *user_key*'s nodes, or None.

    pip exiting 0 does not mean the library works, and asking the wrong
    environment is its own way of being wrong: under isolation the host
    interpreter has never heard of a library that installed perfectly well into
    the user's tree, and reporting that as a broken install would be a
    fabricated failure.
    """
    if packages_backend_runtime.per_user_node_envs():
        return packages_provisioning.node_overlay_import_failures(user_key, [name]).get(name)
    return packages_pip_runner.import_failures([name]).get(name)


def add_standalone_library(user_key: str, kind: str, spec: str) -> dict:
    """Append a standalone library to the user's list and pip-install it.

    ``spec`` is a pip-install argv entry (``numpy``, ``scikit-learn==1.4.0``);
    the pip_runner re-canonicalizes the version. ``PipSpecError`` /
    ``PipInstallError`` propagate for the route to answer. pip exiting 0 does
    not mean the library works, and "skipped" means only that the metadata was
    already satisfied - a wheel whose native extension cannot load reports a
    good version, so pip declines to do anything and this used to answer
    "Already installed" for a library that raises ImportError the moment a node
    touches it. ``importError`` says so instead.
    """
    name, version = split_lib_spec(spec)
    report = install_user_library(user_key, name, version)
    add_library(user_key, kind, spec)
    import_error = user_library_import_failure(user_key, name)
    return {
        "standalone": list_standalone(user_key),
        # ``skipped`` is non-empty when pip found the requirement already
        # satisfied - the frontend reads this to show "Already installed"
        # instead of "Installed" so the user knows nothing was downloaded.
        "installed": list(report.installed),
        "skipped": list(report.skipped),
        # Present only when the library cannot actually be imported. The
        # frontend must treat this as a failure however the two lists read.
        "importError": import_error,
    }


def remove_standalone_library(user_key: str, kind: str, spec: str) -> dict:
    """Drop a standalone library and take it back, as a package's removal
    takes its libraries back (:func:`take_back_after_a_removal`): it is
    uninstalled only when nothing else still asks for it, a package or a
    list, and only when Curio put it there. Under per-user node environments
    only the account's own packages and list count: another user's list
    describes another user's tree, so asking it would refuse to remove a
    library from yours because someone else installed it in theirs. Without
    them, one interpreter serves every account, so every account's packages
    and lists count (#309), and a library this server's pip did not install,
    such as one the dialog found already installed, stays. A library a
    package still asks for stays, and under per-user node environments its
    copy in the account's tree goes where the image's meets every range left
    (:func:`give_way_after_a_removal`).

    Where node code imports from is held from before the library leaves the
    list (:func:`holding_for_a_take_back`): when its lock cannot be taken, a
    503 says so, and the library stays on the list and where it is, for a
    later Remove, which takes it back (``test_user_node_envs.py``'s
    ``TestARemovalWhoseLibrariesCannotBeLocked``)."""
    name, _ = split_lib_spec(spec)
    # A malformed name escaped the pip error below and read as a 500 before
    # #309; the route maps PipSpecError to a 400.
    packages_pip_runner.validate_python_requirement(name)
    with holding_for_a_take_back(user_key, spec, [name]):
        # Off the list first: the list is one of what asks for the library.
        remove_library(user_key, kind, spec)
        take_back_after_a_removal(user_key, [name])
    return {"standalone": list_standalone(user_key)}

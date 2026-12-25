"""A project's package set — the lockfile inside ``spec.trill.json`` (memo dev/101): read with backfill, the ONE writer, install into / uninstall from a project.

Application layer of the packages package (memo dev/143, B2): cut from ``services.py``
by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``packages_<module>.name``) so a test that patches the owner is seen by
every caller, and import order between siblings cannot matter.
"""

from __future__ import annotations

import logging
from typing import Callable, Iterable

from utk_curio.backend.app.collaboration import dataflow_docs, owner_calls, owner_uses
from utk_curio.backend.app.datasets.domain.code_refs import model_ids_in_code
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.domain.spec_packages import (
    named_in_lockfile,
    project_packages,
    referencing_nodes,
    set_project_packages,
)
from utk_curio.backend.app.packages.application import (
    model_packages as packages_model_packages,
    package_dependencies as packages_dependencies,
    prune as packages_prune,
    store_install as packages_store_install,
    store_reads as packages_store_reads,
)
from utk_curio.backend.app.packages.repositories import defaults as defaults_io
from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.application.seeding import BUILTIN_PACKAGE_ID

log = logging.getLogger(__name__)


class OwnersPackages:
    """The packages of a dataflow's owner that a run of an editor she invited
    reads from her store, *store_key*: those the dataflow *project_id* uses
    (``prune.dataflow_packages``) that she put in it herself
    (``collaboration.owner_uses``), read from its spec there the first time
    the run asks. Nothing of them is copied into the editor's store, and her
    other packages are not read, nor one only an editor's change named.

    A run hands this to ``python_modules.modules_for_node`` and
    ``model_packages.resolve_model_dirs`` (*owners*), which resolve a package
    or a model the dataflow uses from her store, as her own run does, and any
    other from the editor's."""

    def __init__(self, store_key: str, project_id: str):
        self.store_key = store_key
        self.project_id = project_id
        self._used: frozenset[str] | None = None

    @property
    def used(self) -> frozenset[str]:
        """The dirNames of the packages the dataflow uses that its owner put in it."""
        if self._used is None:
            spec = projects_storage.read_spec(self.store_key, self.project_id)
            majors = packages_store_reads._installed_majors_by_pkg(self.store_key)
            hers = owner_uses.recorded(self.store_key, self.project_id)
            self._used = frozenset(
                dir_name for dir_name in packages_prune.dataflow_packages(spec, majors) if hers.package(dir_name)
            )
        return self._used

    def uses(self, dir_name: str | None) -> bool:
        """Whether the dataflow uses the package *dir_name*."""
        return dir_name is not None and dir_name in self.used


class RunsPackages:
    """What a run of the dataflow *project_id*, which the account *store_key*
    stores, can use of the packages and models of a store, as the agents'
    reads list it: the listings, the code check and the resolution of a run's
    agents read it here, so they agree with what the run loads.

    The owner's own run uses her store, read as before. A run of an editor
    she invited, whose store is *editor_key*, uses the packages and models of
    hers the dataflow uses (:class:`OwnersPackages`), from her store, her copy
    in place of his, and his own, from his, as his runs read them
    (``python_modules.modules_for_node``, ``model_packages.resolve_model_dirs``):
    nothing else of hers. The packages Curio ships are listed beside either,
    as for any account (``agent_reads``).

    The run is the owner's when *editor_key* is None or her own key, and
    outside a dataflow."""

    def __init__(self, store_key: str, project_id: str | None = None, editor_key: str | None = None):
        self.store_key = store_key
        self.project_id = project_id
        self.editor_key = editor_key if project_id and editor_key and editor_key != store_key else None
        self._used: frozenset[str] | None = None
        self._index: dict[str, object] | None = None
        self._stores: dict[str, str] = {}

    @property
    def editor(self) -> bool:
        """Whether the run is an editor's."""
        return self.editor_key is not None

    def _hers(self) -> frozenset[str]:
        """The dirNames of the owner's packages the dataflow uses, for an
        editor's run; none when they cannot be read, as his runs then read
        nothing of hers."""
        if self._used is None:
            try:
                self._used = OwnersPackages(self.store_key, self.project_id).used
            except Exception as exc:  # noqa: BLE001 - his runs read nothing of hers then either
                log.warning("Could not read what dataflow %s uses of its owner's packages: %s", self.project_id, exc)
                self._used = frozenset()
        return self._used

    def index(self) -> dict[str, object]:
        """``dirName -> manifest``, or the exception that stopped it being
        read (``store_reads._store_index``), of each package the run can use
        from a store: for the owner's run her store, in one locked walk; for
        an editor's, his store and the packages of hers the dataflow uses,
        each store walked under its own lock, one after the other, since the
        seed lock is a leaf."""
        if self._index is None:
            if not self.editor:
                self._index = packages_store_reads._locked_store_index(self.store_key)
            else:
                used = self._hers()
                his = packages_store_reads._locked_store_index(self.editor_key)
                hers = {
                    dir_name: manifest
                    for dir_name, manifest in packages_store_reads._locked_store_index(self.store_key).items()
                    if dir_name in used
                } if used else {}
                self._stores = {**dict.fromkeys(his, self.editor_key), **dict.fromkeys(hers, self.store_key)}
                self._index = {**his, **hers}
        return self._index

    def store_of(self, dir_name: str) -> str | None:
        """The store whose copy of *dir_name* :meth:`index` holds, or None
        for a package it does not hold."""
        if dir_name not in self.index():
            return None
        return self._stores.get(dir_name, self.store_key)

    def models(self) -> list:
        """The model packages the run loads (``model_packages.ListedModelPackage``):
        for the owner's run those her store holds; for an editor's, those of
        hers the dataflow uses, then his own, a folder both hold listed once,
        as hers."""
        if not self.editor:
            return packages_model_packages.held_model_packages(self.store_key)
        used = self._hers()
        hers = [
            held for held in packages_model_packages.held_model_packages(self.store_key) if held.folder.name in used
        ] if used else []
        named = {held.folder.name for held in hers}
        return hers + [
            held for held in packages_model_packages.held_model_packages(self.editor_key)
            if held.folder.name not in named
        ]


def get_project_lockfile(user_key: str, project_id: str) -> set[str]:
    """Read the project's declared package dirNames (with backfill for legacy specs)."""
    spec = projects_storage.read_spec(user_key, project_id)
    if spec is None:
        raise PackageServiceError(f"project {project_id} has no spec", 404)
    return project_packages(spec, packages_store_reads._installed_majors_by_pkg(user_key))


def _lockfile_or_empty(user_key: str, project_id: str) -> set[str]:
    """The project's declared package dirNames, or empty when the project has
    no readable lockfile. A genuine (non-``PackageServiceError``) fault still
    propagates — the callers that swallow everything do so deliberately."""
    try:
        return set(get_project_lockfile(user_key, project_id))
    except PackageServiceError:
        return set()


def _write_lockfile(user_key: str, project_id: str, dirs: Iterable[str], *, added: Iterable[str] = ()) -> dict:
    """Write *dirs* as the lockfile of the dataflow *project_id*, *added* the
    packages among them the write adds as its own.

    A lockfile that names no package reads as the packages of the dataflow's
    nodes (``spec_packages.project_packages``), and the callers write that
    reading out whole, so each package this write names that the lockfile did
    not name itself, other than those *added*, is one it read as already:
    written down, no one's choice of it. The write says so
    (``dataflow_docs.write``'s *backfilled*), and none of them goes on the
    owner's record of what the dataflow uses (``collaboration.owner_uses``),
    where a package an invited editor's node counted in would reach his runs
    (:class:`OwnersPackages`)."""
    # Hold the per-project spec lock across the read-modify-write so a concurrent
    # dataset mutation (replace_dataflow_datasets) or project save can't
    # clobber the package lockfile (or vice versa). The lockfile is written
    # through the dataflow's doc, its one writer, so a tab in its room gets it.
    with projects_storage.spec_write_lock(user_key, project_id):
        spec = dataflow_docs.live(user_key, project_id)
        if spec is None:
            raise PackageServiceError(f"project {project_id} has no spec", 404)
        backfilled = set(dirs) - named_in_lockfile(spec) - set(added)
        set_project_packages(spec, dirs)
        dataflow_docs.write(user_key, project_id, spec, dataflow_docs.person(user_key, "packages"),
                            backfilled=backfilled)
        return spec


def _add_to_lockfile(user_key: str, project_id: str, added: set[str]) -> tuple[set[str], bool]:
    """Add the packages *added* to the lockfile of the dataflow *project_id*:
    the packages it names then, backfill included (:func:`get_project_lockfile`),
    and whether this wrote it.

    It is written unless the lockfile names each of them itself
    (``spec_packages.named_in_lockfile``). A lockfile that names no package
    reads as the packages of the dataflow's nodes, so a node an invited editor
    put on the canvas counts its package in before the dataflow's owner adds
    it. Her add is her change all the same: written as hers, the lockfile puts
    the package in her record of what the dataflow uses
    (``collaboration.owner_uses``), and an editor's runs read her copy
    (:class:`OwnersPackages`). Only what she adds: the other packages the
    lockfile is written to name, as it read, go on no one's record
    (:func:`_write_lockfile`). A lockfile that names them already, by an
    editor's change or by such a write, is not written, and her add puts
    them on her record all the same (``owner_uses.packages_put_in``)."""
    current = get_project_lockfile(user_key, project_id)
    if added <= named_in_lockfile(projects_storage.read_spec(user_key, project_id)):
        owner_uses.packages_put_in(user_key, project_id, added)
        return current, False
    current |= added
    _write_lockfile(user_key, project_id, current, added=added)
    return current, True


@owner_calls.operation("packages.add", error=PackageServiceError)
def add_to_lockfile(user_key: str, project_id: str, added: list[str]) -> bool:
    """Add the packages *added* to the lockfile of the dataflow *project_id*,
    as :func:`_add_to_lockfile` does: whether this wrote it. The operation
    ``packages.add``, which the dataflow's owner makes for a request that adds
    a package to all of an account's projects, whichever backend process it
    reached (``collaboration/owner_calls.py``)."""
    _current, wrote = _add_to_lockfile(user_key, project_id, set(added))
    return wrote


@owner_calls.operation("packages.detach", error=PackageServiceError)
def detach_from_project(user_key: str, project_id: str, dir_name: str) -> bool:
    """Drop *dir_name* from the lockfile of the dataflow *project_id*:
    whether it named it. The operation ``packages.detach``, which the
    dataflow's owner makes for a package's removal from the account
    (:func:`detach_from_all_projects`)."""
    current = get_project_lockfile(user_key, project_id)
    if dir_name not in current:
        return False
    _write_lockfile(user_key, project_id, current - {dir_name})
    return True


def install_to_project(
    user_key: str, project_id: str, dir_name: str, *, lands_on: Callable[[str], str] | None = None,
) -> dict:
    """Add *dir_name* to *project_id*'s lockfile; install to user store if missing.

    The packages it needs (``dependencies.packages``, and theirs in turn) are
    installed with it and go in the lockfile beside it: the dataflow then uses
    each (``prune.packages_in_use``), and a node of the package finds their
    modules at the major the lockfile names (``python_modules``).

    *lands_on*, given *project_id*, names the dataflow whose lockfile the add
    writes, asked once the store holds the package: a hosted guest's own copy
    of the dataflow, made then (``routes/common.project_write``), so an
    install the store refuses makes no copy.

    Returns ``{"packages": [...], "addedToUserStore": bool, "importErrors":
    {lib: reason}}``, plus ``restartRecommended`` when pip actually changed a
    shared library under the running server.
    """
    if not PACKAGE_DIR_RE.match(dir_name):
        raise PackageServiceError(f"invalid dirName: {dir_name!r}")

    outcome = packages_store_install._ensure_user_store_install(user_key, dir_name)
    # dev/92 B-2: additive restart-honesty field — present exactly when pip
    # actually changed shared libraries under the running server.
    extra: dict = {}
    if outcome.installed:
        extra["restartRecommended"] = {"libs": outcome.installed}
    # The package arrived and one of its libraries does not work. pip counts
    # matching metadata as satisfaction, so this reads as a clean install right
    # up until a node touches the library; the response is the last place the
    # failure is still attached to the package that brought it in. Always
    # present, empty included — an absent key is how an OLD backend answers, and
    # "nothing is broken" is a different statement from "nobody looked".
    extra["importErrors"] = outcome.import_errors

    target = lands_on(project_id) if lands_on is not None else project_id
    current, _wrote = _add_to_lockfile(user_key, target, {dir_name, *outcome.packages})
    return {
        "packages": sorted(current),
        "addedToUserStore": outcome.copied,
        **extra,
    }


def detach_from_all_projects(user_key: str, dir_name: str) -> list[str]:
    """Drop *dir_name* from every one of this user's project lockfiles.

    A lockfile entry is a reference Curio manages, not something the user
    typed, so removing the package it names is Curio's job too. Left behind,
    every dataflow that had ever installed the package would go on listing it:
    opening one would install again a package the shared catalog has
    (``workflow_deps.check_workflow_deps``), and one the catalog lacks too
    would stay on its list with nothing to install it from.

    Best-effort per project: a spec that cannot be read or written is skipped
    rather than failing the uninstall, since the package is already gone from
    the store by the time this runs. Returns the project ids it changed.

    Each lockfile is written by the backend process that owns its dataflow
    (:func:`detach_from_project`): the request names no dataflow.
    """
    detached: list[str] = []
    for project_id in projects_storage.list_project_ids(user_key):
        try:
            current = get_project_lockfile(user_key, project_id)
        except Exception:  # noqa: BLE001 - an unreadable spec is not this call's problem
            continue
        if dir_name not in current:
            continue
        try:
            if not owner_calls.run(detach_from_project, user_key, project_id, dir_name=dir_name):
                continue
        except Exception:  # noqa: BLE001 - same
            continue
        detached.append(project_id)
    return detached


def remove_unused_package(user_key: str, dir_name: str) -> None:
    """Remove from account, on the catalog pages: *dir_name* leaves the user's
    store, with its backend residue and its defaults entry, while no project
    uses it, and is refused with a 409 while one does. "Uses" is the prune's
    rule (``packages_in_use``), so a package the account added to all
    projects before it had a dataflow, in the defaults and in no lockfile,
    leaves too, and new projects stop asking for it. It is refused too while
    another package of the account needs it, by name
    (``package_dependencies.refuse_while_needed``)."""
    if dir_name in packages_prune.packages_in_use(user_key, {dir_name}):
        raise PackageServiceError(
            f"a dataflow uses {dir_name}: remove it from that dataflow first", 409,
        )
    packages_dependencies.refuse_while_needed(user_key, dir_name, "your account")
    packages_store_install.remove_package(user_key, dir_name)
    defaults_io.remove_from_defaults(user_key, dir_name)


def uninstall_from_project(
    user_key: str, project_id: str, dir_name: str, *, reads: tuple[str, str] | None = None,
    lands_on: Callable[[str], str] | None = None, prunes: bool = True,
) -> dict:
    """Drop *dir_name* from *project_id*'s lockfile and run the prune sweep.
    Refused, 409, while a node on the canvas uses it or another package of
    the lockfile needs it (``package_dependencies.refuse_while_needed``).

    *reads*, ``(store key, id)``, is the dataflow the caller works on, whose
    canvas and lockfile are read: *project_id* in the caller's store, or for a
    hosted guest their own copy of it, once there is one, else the dataflow in
    its owner's (``routes/common.project_read``). *lands_on*, given
    *project_id*, names the dataflow whose lockfile the
    removal writes, asked once the removal is allowed and changes the
    lockfile, as :func:`install_to_project` asks it. Without *prunes* the
    store and its defaults stay as they are: a hosted guest's store is every
    guest's (``routes/common.prunes_the_store``).

    Returns ``{"packages": [...], "pruned": [...], "removedFromDefaults": [...]}``.
    """
    if not PACKAGE_DIR_RE.match(dir_name):
        raise PackageServiceError(f"invalid dirName: {dir_name!r}")
    if dir_name.startswith(f"{BUILTIN_PACKAGE_ID}@"):
        raise PackageServiceError(
            f"{BUILTIN_PACKAGE_ID} is built-in and cannot be uninstalled",
        )

    # memo dev/101: refuse while canvas nodes still use the package. The
    # backfill in ``project_packages`` would re-derive it from those nodes on
    # the next read, so a "successful" uninstall here was a permanent no-op
    # that reported success — the drawer showed the package installed again
    # on every reload with no explanation. Name the count instead.
    read_key, read_id = reads or (user_key, project_id)
    spec = projects_storage.read_spec(read_key, read_id)
    # A node type or a model ref that names no major means the account's copy
    # of the package. With none there, it means the one being removed.
    majors = packages_store_reads._installed_majors_by_pkg(user_key)
    package_id, _, major = dir_name.partition("@")
    majors.setdefault(package_id, [int(major)])
    users = referencing_nodes(spec, dir_name, majors, model_ids_in_code)
    if users:
        one = len(users) == 1
        raise PackageServiceError(
            f"{len(users)} node{'' if one else 's'} on this canvas use{'s' if one else ''} {dir_name}. "
            f"Delete {'it' if one else 'them'} first.",
            409,
        )

    current = get_project_lockfile(read_key, read_id)
    if dir_name in current:
        # An add puts a package's needs in the lockfile beside it: each stays
        # while the lockfile names what needs it.
        packages_dependencies.refuse_while_needed(user_key, dir_name, "this project", current)
        current.discard(dir_name)
        _write_lockfile(user_key, lands_on(project_id) if lands_on is not None else project_id, current)

    if not prunes:
        return {"packages": sorted(current), "pruned": [], "removedFromDefaults": []}
    prune = packages_prune.prune_unreferenced_packages(user_key, {dir_name})
    return {
        "packages": sorted(current),
        "pruned": sorted(prune["pruned"]),
        "removedFromDefaults": sorted(prune["removedFromDefaults"]),
    }

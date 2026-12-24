"""The packages an add brings, read from the user's store and the shared catalog: the one closure (``domain/package_closure.required_packages``) every path that adds a package asks. And the packages those of a store need there (:func:`needs_of_each`), which the catalog pages' removals, the prune and the guests' packages ask before one goes.

Application layer of the packages package. It reaches nothing above the store
reads, so the store installer, the seeder, the resolver, the dataflow check
and the prune all import it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import AbstractSet, Iterable, Iterator

from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.domain.manifest import ManifestError, PackageManifest
from utk_curio.backend.app.packages.domain.package_closure import UnmetPackageDependency, required_packages
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.repositories import catalog_dir as packages_catalog_dir
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.application import store_reads as packages_store_reads

log = logging.getLogger(__name__)

#: What an add answers when a package it needs cannot be had.
REFUSED_STATUS = 409


class PackageFolder(Mapping):
    """The packages in one folder, ``dirName -> manifest``, each manifest read the
    first time it is asked for. A folder whose manifest does not read is not
    there. Listing it reads every manifest; looking one up reads only that one."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._names: list[str] | None = None
        self._read: dict[str, PackageManifest | None] = {}

    def _listed(self) -> list[str]:
        if self._names is None:
            self._names = sorted(
                entry.name for entry in self._root.iterdir()
                if entry.is_dir() and PACKAGE_DIR_RE.match(entry.name)
            ) if self._root.is_dir() else []
        return self._names

    def lacks(self, dir_name: str) -> bool:
        """Whether the folder can be read and holds no folder *dir_name*. False
        for one whose manifest does not read, and while the folder is missing
        or refuses its listing, which says nothing of what it holds."""
        try:
            return self._root.is_dir() and dir_name not in self._listed()
        except OSError:
            return False

    def __getitem__(self, dir_name: str) -> PackageManifest:
        if dir_name not in self._read:
            manifest = None
            if dir_name in self._listed():
                try:
                    manifest = load_package_manifest(self._root / dir_name)
                except (ManifestError, OSError):
                    manifest = None
            self._read[dir_name] = manifest
        manifest = self._read[dir_name]
        if manifest is None:
            raise KeyError(dir_name)
        return manifest

    def __iter__(self) -> Iterator[str]:
        return iter([dir_name for dir_name in self._listed() if dir_name in self])

    def __len__(self) -> int:
        return len(list(iter(self)))

    def snapshot(self) -> dict[str, PackageManifest]:
        """Every package that reads, read now."""
        return {dir_name: self[dir_name] for dir_name in self}


def catalog() -> PackageFolder:
    """The shared catalog (``catalog_root()``), read as it is asked."""
    return PackageFolder(packages_catalog_dir.catalog_root())


def readable(index: Mapping[str, object]) -> dict[str, PackageManifest]:
    """A store index (``store_reads._store_index``) without the packages that do not read."""
    return {dir_name: manifest for dir_name, manifest in index.items() if isinstance(manifest, PackageManifest)}


def packages_to_add(
    user_key: str, dir_name: str, *, its_catalog_copy: bool = False, manifest: PackageManifest | None = None,
) -> list[str]:
    """*dir_name* and every package it needs, those it needs first, read from
    *user_key*'s store and the shared catalog. With *its_catalog_copy*, the
    entries of *dir_name* itself are read from the catalog's copy, which an
    install from the catalog puts in the store in place of the store's (the
    Node Catalog's Update), and with *manifest* from that one, which an
    import is about to put there. A package it needs that neither holds at a
    version its entry allows refuses the add: a :class:`PackageServiceError`
    (409) naming that package and what needs it."""
    copies = catalog()
    store = readable(packages_store_reads._locked_store_index(user_key))
    if its_catalog_copy:
        store.pop(dir_name, None)
    if manifest is not None:
        store[dir_name] = manifest
    try:
        return required_packages([dir_name], store, copies)
    except UnmetPackageDependency as exc:
        raise PackageServiceError(str(exc), REFUSED_STATUS) from exc


def lacks_a_package(
    dir_name: str,
    store: Mapping[str, PackageManifest],
    copies: Mapping[str, PackageManifest],
    in_store: set[str],
) -> bool:
    """Whether *dir_name*, which the store holds, needs a package the store does
    not hold. Adding it again brings that package. One that cannot be had
    counts too, so the add says why."""
    try:
        needed = required_packages([dir_name], store, copies)
    except UnmetPackageDependency:
        return True
    return any(other not in in_store for other in needed)


def catalog_packages_to_add(dir_names: Iterable[str]) -> list[str]:
    """*dir_names* and every package they need, from the shared catalog alone, in
    order and each once: what the examples' seeding adds for the packages the
    shipped dataflows declare. A package whose needs cannot be had keeps only
    itself, and the reason is logged."""
    copies = catalog()
    out: list[str] = []
    for dir_name in dir_names:
        try:
            brought = required_packages([dir_name], {}, copies)
        except UnmetPackageDependency as exc:
            log.warning("Seeding %s without the packages it needs: %s", dir_name, exc)
            brought = [dir_name]
        out += [other for other in brought if other not in out]
    return out


def pinned_major(package_id: str, pins: AbstractSet[str]) -> int | None:
    """The major of *package_id* the dataflow's lockfile names, the highest
    when it names several."""
    majors = [int(dir_name.rsplit("@", 1)[1]) for dir_name in pins if dir_name.rsplit("@", 1)[0] == package_id]
    return max(majors) if majors else None


def dependency_dirs(
    package_deps: object, majors_by_pkg: dict[str, list[int]], pins: AbstractSet[str] = frozenset(),
) -> list[str]:
    """The installed ``<packageId>@<major>`` of each ``dependencies.packages``
    entry, read as the resolver reads them (``resolution``): ``<id>@<major>``
    names a major, a bare id the only major installed. With several majors
    installed, a bare id takes the one the dataflow's lockfile pins (*pins*),
    as a node's own package is found (``python_modules._installed_dir_for``);
    an add writes it there. An entry that names no installed package, or a
    bare id with several majors installed and none pinned, is left out."""
    out: list[str] = []
    for key in package_deps or {}:
        package_id, at, major = str(key).strip().partition("@")
        majors = majors_by_pkg.get(package_id.strip()) or []
        if at:
            if major.strip().isdigit() and int(major) in majors:
                out.append(f"{package_id.strip()}@{int(major)}")
        elif len(majors) == 1:
            out.append(f"{package_id.strip()}@{majors[0]}")
        else:
            pinned = pinned_major(package_id.strip(), pins)
            if pinned in majors:
                out.append(f"{package_id.strip()}@{pinned}")
    return out


def needs_of_each(store: Mapping[str, object], pins: AbstractSet[str] = frozenset()) -> dict[str, set[str]]:
    """Each package of *store*, a store index (``store_reads._store_index``),
    with the packages there it needs: those its ``dependencies.packages``
    names, found as a run of its node finds them (:func:`dependency_dirs`,
    *pins* the packages of its dataflow), and those they name in turn. A
    package that does not read needs none."""
    majors: dict[str, list[int]] = {}
    for dir_name in store:
        package_id, _, major = dir_name.rpartition("@")
        majors.setdefault(package_id, []).append(int(major))
    named = {
        dir_name: dependency_dirs(manifest.package_deps, majors, pins)
        for dir_name, manifest in readable(store).items()
    }
    needs: dict[str, set[str]] = {}
    for dir_name in store:
        needed: set[str] = set()
        ahead = list(named.get(dir_name, ()))
        while ahead:
            other = ahead.pop()
            if other not in needed:
                needed.add(other)
                ahead += named.get(other, ())
        needs[dir_name] = needed - {dir_name}
    return needs


def needed_by(dir_name: str, needs: Mapping[str, set[str]]) -> list[str]:
    """The packages that need *dir_name* (*needs*, :func:`needs_of_each`): it
    stays while one of them does. Of two that need each other neither counts,
    so either can go first, and then the other."""
    its_own = needs.get(dir_name, set())
    return sorted(other for other, needed in needs.items() if dir_name in needed and other not in its_own)


def needs_back(user_key: str, needed: str, dir_name: str) -> bool:
    """Whether the package *needed* of *user_key*'s store needs *dir_name*,
    what the store lacks of its needs read from the shared catalog, as an add
    brings it (:func:`packages_to_add`). When one of them is nowhere to be
    had, the store's copies alone say."""
    try:
        return dir_name in packages_to_add(user_key, needed)
    except PackageServiceError:
        needs = needs_of_each(packages_store_reads._locked_store_index(user_key))
        return dir_name in needs.get(needed, ())


def needers_first(dir_names: Iterable[str], needs: Mapping[str, set[str]]) -> list[str]:
    """*dir_names* in the order they can go: a package before those it needs.
    It needs what each of them needs too, so it has the most."""
    return sorted(dir_names, key=lambda dir_name: (-len(needs.get(dir_name, ())), dir_name))


def refuse_while_needed(user_key: str, dir_name: str, place: str, among: AbstractSet[str] | None = None) -> None:
    """Refuse the removal of *dir_name* from *place*, as a person knows it
    ("your account", or "this project", whose packages are *among*), while
    another package there needs it: a :class:`PackageServiceError` (409) that
    names each one, for its node would lose the modules it imports."""
    store = packages_store_reads._locked_store_index(user_key)
    # Two majors of one package have one name.
    needers = list(dict.fromkeys(
        getattr(store[other], "name", None) or other
        for other in needed_by(dir_name, needs_of_each(store, among or frozenset()))
        if among is None or other in among
    ))
    if not needers:
        return
    name = getattr(store.get(dir_name), "name", None) or dir_name
    *others, last = needers
    raise PackageServiceError(
        f"{', '.join(others)} and {last} need {name}. Remove them from {place} first." if others
        else f"{last} needs {name}. Remove {last} from {place} first.",
        REFUSED_STATUS,
    )

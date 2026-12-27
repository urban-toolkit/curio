"""The tools for agents of the packages a dataflow uses, and of a package that ships with Curio.

Application layer of the packages package. A package defines tools in its
manifest (``domain/tools.py``) and tells an agent of each in its ``tools.md``
(``repositories/tools.py``). The agents feature makes each run's map of tools
from them (``agents/application/run_tools.py``):

* :func:`dataflow_tools`, those of the packages a dataflow uses, each from the
  copy a run of the package's nodes takes its modules from
  (``python_modules``): the account's own, at the major such a run finds. A
  package the account's store does not hold gives none, as its nodes do not
  run there either.
* :func:`shipped_tools`, those of a package an agent's manifest names, from
  the package as it ships with Curio (``repositories/shipped_packages.py``),
  whose functions run in any account's dataflow: it needs no other package,
  and no library but those the built-in package brings every account.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from utk_curio.backend.app.agents.domain.tool_pages import ToolText
from utk_curio.backend.app.packages.application import python_modules as packages_python_modules
from utk_curio.backend.app.packages.application import store_reads as packages_store_reads
from utk_curio.backend.app.packages.domain.manifest import PackageManifest
from utk_curio.backend.app.packages.domain.package_id import BUILTIN_PACKAGE_ID
from utk_curio.backend.app.packages.domain.spec_packages import project_packages
from utk_curio.backend.app.packages.domain.tools import ToolManifest
from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.infrastructure.pip_runner import _canonical_dist_name
from utk_curio.backend.app.packages.repositories import shipped_packages
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.store import package_dir
from utk_curio.backend.app.packages.repositories.tools import TOOLS_FILE, page_texts

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PackageTools:
    """The tools one copy of a package defines, read once for a run."""

    manifest: PackageManifest
    #: The copy's folder, whose ``sources/`` hold the functions.
    root: Path
    #: The account whose store holds the copy; None for the one that ships
    #: with Curio.
    store_key: str | None
    #: What its ``tools.md`` says of each tool, by the tool's id, and the texts
    #: several of them share (``tool_pages.SHARED_PARAMETERS``).
    texts: Mapping[str, ToolText]

    @property
    def tools(self) -> tuple[ToolManifest, ...]:
        """The tools the page tells of, in the manifest's order."""
        return tuple(tool for tool in self.manifest.tools if tool.tool_id in self.texts)


def dataflow_tools(user_key: str | None, spec) -> list[PackageTools]:
    """The tools of each package the dataflow *spec*, which the account
    *user_key* stores, uses, in the order of the packages' ids. Never raises:
    a package that cannot be read gives none, and the cause is logged."""
    if not user_key:
        return []
    found: list[PackageTools] = []
    try:
        majors = packages_store_reads._installed_majors_by_pkg(user_key)
        used = project_packages(spec, majors)
        dirs = [packages_python_modules._dir_for_package(package_id, majors, used)
                for package_id in sorted({dir_name.rsplit("@", 1)[0] for dir_name in used})]
        if not any(dirs):
            return []
        with package_seed_lock(user_key, shared=True):
            for dir_name in filter(None, dirs):
                tools = _read(package_dir(user_key, dir_name), user_key)
                if tools is not None:
                    found.append(tools)
    except Exception as exc:  # noqa: BLE001 - an unreadable store holds no package
        log.warning("Could not read the tools of the packages in %s's store: %s", user_key, exc)
    return found


def shipped_tools(package_id: str) -> PackageTools | None:
    """The tools of the package *package_id* as it ships with Curio; None for
    one that does not ship, defines none, or needs what not every account
    has. Never raises."""
    try:
        root = shipped_packages.folder_of(package_id)
        found = _read(root, None) if root is not None else None
        needs = _needs_beyond_the_builtin(found.manifest) if found is not None else []
    except Exception as exc:  # noqa: BLE001 - a package that cannot be read gives no tool
        log.warning("Could not read the tools of the shipped package %s: %s", package_id, exc)
        return None
    if needs:
        log.warning("No agent holds a tool of the shipped package %s its manifest names: the package needs %s, "
                    "which not every account has", package_id, ", ".join(needs))
        return None
    return found


def _read(root: Path, store_key: str | None) -> PackageTools | None:
    """The tools of the package at *root*; None for one that defines none,
    and, logged, for one that cannot be read."""
    if not (root / TOOLS_FILE).is_file():
        return None
    try:
        found = PackageTools(load_package_manifest(root), root, store_key, page_texts(root))
    except (OSError, ValueError) as exc:  # a ManifestError or an AgentTextError among them
        log.warning("Runs go without the tools of the package %s, which cannot be read: %s", root.name, exc)
        return None
    return found if found.tools else None


def _needs_beyond_the_builtin(manifest: PackageManifest) -> list[str]:
    """What the package *manifest* defines needs that the built-in package
    does not bring to every account: the other packages it names, and the
    Python libraries the built-in's manifest does not declare."""
    builtin = shipped_packages.folder_of(BUILTIN_PACKAGE_ID)
    brought = load_package_manifest(builtin).python_deps if builtin is not None else {}
    held = {_canonical_dist_name(name) for name in brought}
    return [*manifest.package_deps, *(name for name in manifest.python_deps if _canonical_dist_name(name) not in held)]

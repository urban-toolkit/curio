"""The two package listings the catalog surfaces render: what this user has installed (``GET /api/packages``) and the shared catalog with its family index and collision report (``GET /api/packages/catalog``).

Application layer of the packages package (memo dev/143, B2-b): lifted out of ``routes.py`` so handlers
parse, call and serialize and carry no rules; every function keeps its body.
"""

from __future__ import annotations

import json
import logging

from utk_curio.backend.app.agents.domain import skills as skill_format
from utk_curio.backend.app.packages.domain.catalog_family import (
    CatalogReleaseTriple,
    catalog_release_collision_groups,
    families_summary,
)
from utk_curio.backend.app.packages.application import package_dependencies as packages_dependencies
from utk_curio.backend.app.packages.application import prune as packages_prune
from utk_curio.backend.app.packages.application import python_modules as packages_python_modules
from utk_curio.backend.app.packages.application import store_reads as packages_store_reads
from utk_curio.backend.app.packages.application import templates as packages_templates
from utk_curio.backend.app.packages.application.model_packages import fetched_from, weights_on_first_use
from utk_curio.backend.app.packages.domain.manifest import ManifestError, PackageManifest
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.repositories import (
    catalog_dir as packages_catalog_dir,
    publisher_record,
)
from utk_curio.backend.app.packages.repositories import grammars as packages_grammars
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.python_modules import module_names
from utk_curio.backend.app.packages.repositories.skills import skill_folders
from utk_curio.backend.app.packages.repositories.store import list_user_packages
from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.schemas.responses import package_payload

log = logging.getLogger(__name__)


def _skill_rows(folder) -> list[dict]:
    """``{name, description}`` of each skill the package in *folder* ships for
    Curio's agents, by name. One that cannot be read is left out, as runs go
    without it."""
    rows = []
    for skill_folder in skill_folders(folder):
        try:
            skill = skill_format.parse(skill_folder)
        except (OSError, ValueError) as exc:  # a SkillError, or a file that is not UTF-8
            log.warning("The skill in %s cannot be read, so its package's listing leaves it out: %s", skill_folder, exc)
            continue
        rows.append({"name": skill.name, "description": skill.description})
    return rows


def _listing_payload(manifest: PackageManifest, folder) -> dict:
    """*manifest*'s payload as a listing shows it, read from its *folder*: the
    modules it ships, its skills for Curio's agents, and for a model package
    whether its weights download on first use."""
    payload = package_payload(manifest, package_mtime_path=folder)
    payload["modules"] = sorted(module_names(folder, manifest))
    payload["skills"] = _skill_rows(folder)
    if manifest.model is not None:
        payload["model"]["downloadsOnFirstUse"] = weights_on_first_use(manifest, folder)
    return payload


def _with_its_grammars(payload: dict, manifest: PackageManifest, folder) -> dict:
    """*payload* with ``grammars``, for a package that brings some: by id, the
    function that takes a document of each (``run``) and its rules, by which
    the page's editor suggests and checks, as JSON text, which keeps the order
    their author gave the names. A grammar whose rules cannot be read, which
    an install refuses, is left without them."""
    grammars = {}
    for grammar in manifest.grammars.values():
        grammars[grammar.grammar_id] = {"run": grammar.run}
        try:
            rules = packages_grammars.rules(folder, grammar)
            grammars[grammar.grammar_id]["rules"] = json.dumps(rules, ensure_ascii=False, separators=(",", ":"))
        except (packages_grammars.GrammarsError, OSError) as exc:
            log.warning("The editor goes without the rules of %s's grammar %s: %s", folder, grammar.grammar_id, exc)
    return {**payload, "grammars": grammars} if grammars else payload


def _with_catalog_flags(payload: dict) -> dict:
    """*payload* with each template flag (``TEMPLATE_FLAGS``) the catalog's copy
    of a template declares set on it, as ``templates.template_flags`` reads
    flags: the account's copy of a package can be older than the catalog's,
    so either declaring one is enough. The canvas reads them off this listing."""
    for template in payload.get("templates") or []:
        for key in packages_templates.template_flags(template.get("id")):
            template[key] = True
    return payload


def installed_package_payloads(user_key: str, kind: str | None = None, *, usage: bool = False) -> list[dict]:
    """Every readable package in the user's store as a payload, newest ``createdAt`` first;
    only the packages of *kind* (``node`` or ``model``) when it is given. A
    template's flags include those the catalog's copy declares
    (:func:`_with_catalog_flags`). With *usage*, each payload says ``inUse``:
    whether one of the user's dataflows uses it (``prune.packages_in_use``),
    which reads every project's spec, or another package of the store, of
    either kind, needs it (``package_dependencies.needed_by``): what refuses
    Remove from account."""
    out: list[dict] = []
    store: dict[str, PackageManifest] = {}
    # Enumeration + manifests + mtimes under ONE seed-lock hold (memo dev/99):
    # the payloads are detached dicts, so nothing live leaves the lock.
    with package_seed_lock(user_key, shared=True):
        for package_path in list_user_packages(user_key):
            try:
                manifest = load_package_manifest(package_path)
            except ManifestError as exc:
                log.warning("Skipping malformed package %s: %s", package_path.name, exc)
                continue
            store[package_path.name] = manifest
            if kind is not None and manifest.kind != kind:
                continue
            out.append(_with_catalog_flags(_with_its_grammars(_listing_payload(manifest, package_path), manifest, package_path)))
    # Newest ``manifest.createdAt`` first - canonical authoring time / ordering.
    out.sort(
        key=lambda p: (-int(p.get("createdAtMs") or 0), p.get("dirName") or ""),
    )
    if usage:
        in_use = packages_prune.packages_in_use(user_key)
        needs = packages_dependencies.needs_of_each(store)
        for payload in out:
            dir_name = payload["dirName"]
            payload["inUse"] = dir_name in in_use or bool(packages_dependencies.needed_by(dir_name, needs))
    return out


def dataflow_package_payloads(owners) -> list[dict]:
    """The packages a dataflow uses, as its owner's store holds them
    (*owners*, ``project_packages.OwnersPackages``), in the shape of
    :func:`installed_package_payloads` and in its order, each ``readOnly``.
    A canvas of the dataflow that is not its owner's, an invited editor's or
    a watcher's, draws the nodes of a package it does not hold from these.
    Manifests, and the rules of the grammars they bring, only: nothing is
    copied or written. ``importableModules`` names
    the modules a node of the package can import, each with the package that
    ships it (``python_modules.importable_modules``): a node saved from such a
    canvas names that package among its needs (``factory_install``).
    ``inCatalog`` says whether the shared catalog holds the package at its
    major: a watcher's node that needs the package says so, and where to add
    it. ``weightsFrom``, on a model whose weights Curio downloads, says where
    they come from (``model_packages.fetched_from``), as the refusal of a
    saved node that loads it does.

    A lock owner, as :func:`installed_package_payloads` is: the enumeration
    and the manifests are read under one hold of the owner's store's seed
    lock, so a seed or an install there is never seen halfway."""
    # Read before the store's lock, which each of the two reads takes.
    used = owners.used
    majors_by_pkg = packages_store_reads._installed_majors_by_pkg(owners.store_key)
    copies = packages_dependencies.catalog()
    out: list[dict] = []
    with package_seed_lock(owners.store_key, shared=True):
        for package_path in list_user_packages(owners.store_key):
            if package_path.name not in used:
                continue
            try:
                manifest = load_package_manifest(package_path)
            except ManifestError as exc:
                log.warning("Skipping malformed package %s: %s", package_path.name, exc)
                continue
            payload = _with_catalog_flags(_with_its_grammars(_listing_payload(manifest, package_path), manifest, package_path))
            # The manifest's, and nothing else of the folder but the rules its nodes' editors read.
            payload.pop("readme", None)
            payload["readOnly"] = True
            payload["importableModules"] = packages_python_modules.importable_modules(
                owners.store_key, package_path.name, manifest, majors_by_pkg,
            )
            payload["inCatalog"] = package_path.name in copies
            if (weights_from := fetched_from(manifest)) is not None:
                payload["weightsFrom"] = weights_from
            out.append(payload)
    out.sort(
        key=lambda p: (-int(p.get("createdAtMs") or 0), p.get("dirName") or ""),
    )
    return out


def catalog_listing(user_key: str, kind: str | None = None) -> dict:
    """The catalog scan from ``<repo_root>/packages/``: ``{"packages", "families", "catalogCollisions"}``.

    Items share the shape of :func:`installed_package_payloads` (the catalog UI can
    render either feed identically), plus ``installed`` (is it in this user's store)
    and ``publishable`` (may THIS user withdraw it — the same question as "is this the
    user's own package"). Only the packages of *kind* when it is given.
    """
    with package_seed_lock(user_key, shared=True):  # memo dev/99: no transient "not installed"
        installed_coords = {p.name for p in list_user_packages(user_key)}

    root = packages_catalog_dir.catalog_root()
    if not root.is_dir():
        return {"packages": [], "families": [], "catalogCollisions": []}

    out: list[dict] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or not PACKAGE_DIR_RE.match(entry.name):
            continue
        try:
            manifest = load_package_manifest(entry)
        except ManifestError as exc:
            log.warning("Skipping malformed fixture %s: %s", entry.name, exc)
            continue
        if kind is not None and manifest.kind != kind:
            continue
        payload = _listing_payload(manifest, entry)
        payload["installed"] = manifest.dir_name in installed_coords
        # Whether THIS user may withdraw it, which is the same question as
        # "is this the user's own package". The agent catalog has carried a
        # `publishable` flag from the start; packages had nothing, so the UI
        # fell back to `readOnly !== true` and offered Unpublish on everything.
        payload["publishable"] = publisher_record.is_publisher(
            root, manifest.dir_name, user_key,
        )
        out.append(payload)

    out.sort(
        key=lambda p: (-int(p.get("createdAtMs") or 0), p.get("dirName") or ""),
    )

    triples: list[tuple[str, CatalogReleaseTriple]] = []
    for p in out:
        fk = p["familyKey"]
        if not isinstance(fk, str):
            continue
        ch = p.get("channel")
        ver = p.get("version")
        if not isinstance(ch, str) or not isinstance(ver, str):
            continue
        dn = p["dirName"]
        if not isinstance(dn, str):
            continue
        triples.append((dn, CatalogReleaseTriple(fk, ch, ver)))

    return {
        "packages": out,
        "families": families_summary(out),
        "catalogCollisions": catalog_release_collision_groups(triples),
    }

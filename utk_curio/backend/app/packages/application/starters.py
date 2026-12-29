"""Walker that produces ``Starter`` objects for every installed package template.

A starter is the optional starter source-code body associated with a package
template (the renamed-from-``kind`` concept). Each template manifest may carry
an optional ``source`` field — a package-relative path to a single starter
file (any extension: ``.py``, ``.js``, ``.vl.json``, etc.). When present, the
file content becomes one ``Starter`` entry keyed on the package's canonical
template id ``<packageId>/<templateId>@<major>``, named for the file.

A model package's template without ``source``, an onnx model's, opens with
the cell Curio writes for it, whatever its type
(``model_packages.model_default_cell``), named for the template's id. Other templates without ``source`` (e.g. the
Data Pool or Python Computation built-ins) contribute no starter, and the
editor opens empty.

A template whose starter is a node's whole content (``starterIsContent``)
gives it to a node an agent's plan creates too: :func:`content_starters`. Any
template that comes with working code gives it to a node an agent's
``node.create`` makes with no content: :func:`working_starter`.
Every template's declared widgets go to such a node: :func:`declared_widgets`.
The shipped catalog's starters, read the same way with no account's store,
are :func:`catalog_starters`.
"""

from __future__ import annotations

import logging
import uuid
from functools import lru_cache
from pathlib import Path
from typing import AbstractSet, Iterable

from utk_curio.backend.app.common.safe_paths import is_within, validate_component
from utk_curio.backend.app.execution.code_references import normalize_widgets
from utk_curio.backend.app.packages.application import (
    project_packages as packages_project_packages,
    store_reads as packages_store_reads,
    templates as packages_templates,
)
from utk_curio.backend.app.packages.application.model_packages import model_default_cell
from utk_curio.backend.app.packages.builder.factory import _looks_like_placeholder_source
from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.domain.manifest import ManifestError, PackageManifest, TemplateManifest
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.repositories import catalog_dir as packages_catalog_dir
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.store import (
    list_user_packages,
    package_asset_path,
    package_dir,
)

log = logging.getLogger(__name__)

#: The language a starter is written in, by its file's extension: what a
#: fenced block of it names.
STARTER_LANGUAGES = {".py": "python", ".js": "javascript", ".mjs": "javascript", ".json": "json"}


def _starter_object(canonical_id: str, name: str, code: str) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "type": canonical_id,
        "name": name,
        "description": "",
        "accessLevel": "ANY",
        "code": code,
        "custom": False,
    }


def generate_package_starters(
    user_key: str, *, owners: packages_project_packages.OwnersPackages | None = None,
) -> list[dict]:
    """Return ``Starter`` objects for every installed package of *user_key*.

    At most one starter per template: the template's optional ``source`` file,
    or, for a model package's template without one, its model's default cell.

    With *owners*, the packages a dataflow uses of its owner's, who invited
    *user_key* to edit it (``node_exec.owners_packages_for``), those
    *user_key* has no copy of give theirs too, from her store. A package the
    account holds gives its own copy's.

    The whole read of a store (enumeration, manifests, source files) is one
    snapshot under its per-user seed lock (memo dev/99): the returned starters
    carry the code as text, so nothing here outlives the lock as a live path.
    """
    with package_seed_lock(user_key, shared=True):
        out = _generate_unlocked(user_key)
    if owners is not None:
        try:
            out += _owners_starters(user_key, owners)
        except Exception as exc:  # noqa: BLE001 - the account's own starters still answer
            log.warning("Could not read the starters of the packages dataflow %s uses: %s", owners.project_id, exc)
    return out


def _owners_starters(user_key: str, owners: packages_project_packages.OwnersPackages) -> list[dict]:
    """The starters of the packages in *owners* that *user_key* has no copy
    of. What the dataflow uses and what the account holds are read before the
    owner's store is locked: each takes a store's lock."""
    lacked = {
        dir_name for dir_name in owners.used
        if not packages_store_reads._is_installed_in_user_store(user_key, dir_name)
    }
    if not lacked:
        return []
    with package_seed_lock(owners.store_key, shared=True):
        return _generate_unlocked(owners.store_key, only=lacked)


def _generate_unlocked(user_key: str, only: AbstractSet[str] | None = None) -> list[dict]:
    """The starters of *user_key*'s packages, or of those in *only*, their
    ``<packageId>@<major>``. Called under the store's lock."""
    out: list[dict] = []
    for package_path in list_user_packages(user_key):
        if only is not None and package_path.name not in only:
            continue
        try:
            manifest = load_package_manifest(package_path)
        except ManifestError as exc:
            log.warning("Skipping malformed package %s: %s", package_path.name, exc)
            continue

        for template in manifest.templates:
            if not template.source:
                if manifest.kind == "model" and manifest.model is not None:
                    out.append(_starter_object(
                        manifest.canonical_for(template.template_id), template.template_id,
                        model_default_cell(manifest, package_path),
                    ))
                continue
            read = _read_source(user_key, package_path.name, template)
            if read is None:
                continue
            name, code = read
            out.append(_starter_object(manifest.canonical_for(template.template_id), name, code))
    return out


def _read_source(user_key: str, dir_name: str, template: TemplateManifest) -> tuple[str, str] | None:
    """``(name, text)`` of *template*'s ``source`` file in the installed
    package *dir_name*: the name the starters feed lists it under, the file's
    stem with ``_`` read as a space. None when the path is unsafe, missing or
    unreadable."""
    parts = [p for p in (template.source or "").replace("\\", "/").split("/") if p]
    try:
        entry = package_asset_path(user_key, dir_name, *parts, field="source")
    except (ValueError, PermissionError) as exc:
        log.warning(
            "Package %s template %s has unsafe source %r: %s",
            dir_name, template.template_id, template.source, exc,
        )
        return None
    if not entry.is_file():
        return None
    try:
        code = entry.read_text(encoding="utf-8")
    except OSError as exc:
        log.warning("Cannot read %s: %s", entry, exc)
        return None
    return entry.stem.replace("_", " "), code


def template_starter(user_key: str, project_id: str, node_type: object) -> tuple[str | None, str]:
    """The starter of the template *node_type* names, as the starters feed
    reads it, and the language it is written in (:data:`STARTER_LANGUAGES`,
    ``""`` for another file): its ``source`` file's text, or, for a model
    package's template without one, the cell Curio writes for its model.
    ``(None, "")`` when the template has none, or the project cannot use it.

    The template resolves as :func:`content_starters` resolves it, to the
    first package in the project's scope that holds it, in one snapshot under
    the per-user seed lock."""
    scope = packages_project_packages._lockfile_or_empty(user_key, project_id)  # project-spec I/O: outside
    with package_seed_lock(user_key, shared=True):
        dir_name, manifest, template = _in_the_project(user_key, scope, node_type)
        if template is None:
            return None, ""
        if template.source:
            read = _read_source(user_key, dir_name, template)
            suffix = "." + template.source.rsplit(".", 1)[-1].lower() if "." in template.source else ""
            return (read[1], STARTER_LANGUAGES.get(suffix, "")) if read is not None else (None, "")
        if manifest.kind == "model" and manifest.model is not None:
            return model_default_cell(manifest, package_dir(user_key, dir_name)), "python"
        return None, ""


def _in_the_project(user_key: str, scope, node_type: object) -> tuple:
    """``(folder, manifest, template)`` of the template *node_type* names, in
    the first package of *scope*, the project's, that holds it, or three
    Nones. Called under the store's lock."""
    wanted = packages_templates.canonical_template_id(node_type)
    store = packages_store_reads._store_index(user_key)
    for dir_name, manifest in packages_templates._in_scope(scope, store) if wanted else ():
        for template in () if isinstance(manifest, Exception) else manifest.templates:
            if f"{manifest.package_id}/{template.template_id}" == wanted:
                return dir_name, manifest, template
    return None, None, None


def _only_a_place_to_start(code: str) -> bool:
    """Whether *code*, a template's ``source``, is only a place to start
    writing: nothing but comments, or what the package builder opens a new
    template with (``factory._STARTER_CODE_SENTINEL``): ``return arg``, for a
    template saved while node code read its input as ``arg``."""
    lines = {line.strip() for line in code.splitlines()}
    written = {line for line in lines if line and not line.startswith(("#", "//"))}
    return _looks_like_placeholder_source(code) or written <= {"return arg"}


def working_starter(user_key: str, project_id: str, node_type: object) -> dict | None:
    """What a node of the template *node_type* names starts with when an
    agent's ``node.create`` gives it no content: ``{"content", "widgets"}``,
    the text of its ``source`` file and the template's widgets, as one dropped
    from the palette does. None when the template comes with no working code:
    it names no ``source``, as Python Computation, or an onnx model's, whose
    cell Curio writes is a skeleton to fill in (``domain/default_cells.py``),
    or its source is :func:`_only_a_place_to_start`.

    The template resolves as :func:`template_starter` resolves it."""
    scope = packages_project_packages._lockfile_or_empty(user_key, project_id)  # project-spec I/O: outside
    with package_seed_lock(user_key, shared=True):
        dir_name, _manifest, template = _in_the_project(user_key, scope, node_type)
        read = _read_source(user_key, dir_name, template) if template is not None and template.source else None
    if read is None or _only_a_place_to_start(read[1]):
        return None
    return {"content": read[1], "widgets": [dict(w) for w in normalize_widgets(template.widgets)]}


def catalog_starters() -> dict[str, str]:
    """The starter of each template of the shipped catalog (``catalog_root``)
    that has one, by canonical template id, as :func:`template_starter` reads
    a project's: its ``source`` file's text, or, for a model package's
    template without one, the cell Curio writes for its model. A package, a
    source or a model that cannot be read gives none, and of two versions of
    a package the first folder's. Read once per catalog folder and its
    modification time."""
    root = packages_catalog_dir.catalog_root()
    try:
        stamp = root.stat().st_mtime_ns
    except OSError:
        return {}
    return dict(_catalog_starters_in(str(root), stamp))


@lru_cache(maxsize=4)
def _catalog_starters_in(root: str, _stamp: int) -> tuple[tuple[str, str], ...]:
    """:func:`catalog_starters` of the catalog folder *root*."""
    found: dict[str, str] = {}
    for folder in sorted(Path(root).iterdir()):
        if not PACKAGE_DIR_RE.match(folder.name) or not folder.is_dir():
            continue
        try:
            manifest = load_package_manifest(folder)
        except (ManifestError, OSError, ValueError) as exc:
            log.warning("Catalog package %s has no readable manifest, so no starters: %s", folder.name, exc)
            continue
        for template in manifest.templates:
            canonical = f"{manifest.package_id}/{template.template_id}"
            if canonical not in found:
                code = _catalog_starter(folder, manifest, template)
                if code is not None:
                    found[canonical] = code
    return tuple(found.items())


def _catalog_starter(folder: Path, manifest: PackageManifest, template: TemplateManifest) -> str | None:
    """The starter of *template*, of the catalog package *folder* holds, or
    None: its ``source`` file's text, each segment of its path checked as a
    store package's is (``package_asset_path``), or a model's cell."""
    if template.source:
        parts = [p for p in template.source.replace("\\", "/").split("/") if p]
        try:
            for part in parts:
                validate_component(part, field="source")
        except (ValueError, PermissionError) as exc:
            log.warning("Catalog package %s template %s has unsafe source %r: %s",
                        folder.name, template.template_id, template.source, exc)
            return None
        entry = folder.joinpath(*parts).resolve()
        if not is_within(entry, folder.resolve()) or not entry.is_file():
            return None
        try:
            return entry.read_text(encoding="utf-8")
        except OSError as exc:
            log.warning("Cannot read %s: %s", entry, exc)
            return None
    if manifest.kind == "model" and manifest.model is not None:
        try:
            return model_default_cell(manifest, folder)
        except Exception as exc:  # noqa: BLE001 - a model whose graph cannot be read gives no starter
            log.warning("Catalog model %s has no cell to start with: %s", folder.name, exc)
    return None


def content_starters(user_key: str, project_id: str, node_types: Iterable[object]) -> dict[str, dict]:
    """What a node of each of *node_types* starts with when an agent's plan
    creates it, for the templates whose starter is a node's whole content
    (``starterIsContent``): ``{"content", "widgets"}`` by canonical template
    id, the ``source`` file's text and the template's widgets. A node of any
    other template is created empty and Solve writes its content; one whose
    source cannot be read is left out too.

    A template resolves as :func:`templates.available_templates` resolves it,
    to the first package in the project's scope that holds it. One snapshot
    under the per-user seed lock, the source files included (memo dev/99).
    """
    wanted = {packages_templates.canonical_template_id(t) for t in node_types} - {""}
    if not wanted:
        return {}
    scope = packages_project_packages._lockfile_or_empty(user_key, project_id)  # project-spec I/O: outside
    out: dict[str, dict] = {}
    seen: set[str] = set()
    with package_seed_lock(user_key, shared=True):
        store = packages_store_reads._store_index(user_key)
        for dir_name, manifest in packages_templates._in_scope(scope, store):
            if isinstance(manifest, Exception):
                continue
            for template in manifest.templates:
                canonical = f"{manifest.package_id}/{template.template_id}"
                if canonical in seen:
                    continue
                seen.add(canonical)
                if canonical not in wanted or not template.starter_is_content:
                    continue
                read = _read_source(user_key, dir_name, template)
                if read is not None:
                    out[canonical] = {
                        "content": read[1],
                        "widgets": [dict(w) for w in normalize_widgets(template.widgets)],
                    }
    return out


def declared_widgets(user_key: str, project_id: str, node_types: Iterable[object]) -> dict[str, list[dict]]:
    """The widgets a node of each of *node_types* starts with, by canonical
    template id: those its template declares (``widgets``), as a freshly
    dropped node gets them on the canvas. The roster tells agents these names
    (``templates._template_entry``), so a node an agent creates holds them too,
    whatever writes its content. A template that declares none is left out.

    A template resolves as :func:`content_starters` resolves it, under the
    same per-user seed lock.
    """
    wanted = {packages_templates.canonical_template_id(t) for t in node_types} - {""}
    if not wanted:
        return {}
    scope = packages_project_packages._lockfile_or_empty(user_key, project_id)  # project-spec I/O: outside
    out: dict[str, list[dict]] = {}
    seen: set[str] = set()
    with package_seed_lock(user_key, shared=True):
        store = packages_store_reads._store_index(user_key)
        for _dir_name, manifest in packages_templates._in_scope(scope, store):
            if isinstance(manifest, Exception):
                continue
            for template in manifest.templates:
                canonical = f"{manifest.package_id}/{template.template_id}"
                if canonical in seen:
                    continue
                seen.add(canonical)
                widgets = [dict(w) for w in normalize_widgets(template.widgets)]
                if canonical in wanted and widgets:
                    out[canonical] = widgets
    return out

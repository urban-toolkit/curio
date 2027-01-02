"""Node-factory builder: turn a wizard draft into a ``.curio.zip`` archive.

The Node Factory wizard posts a single JSON draft to the backend. This
module materialises that draft into a self-contained zip whose layout
matches what :mod:`utk_curio.backend.app.packages.repositories.archive` will accept.

A draft looks like::

    {
      "manifest": {                  # full manifest schema, validated below
        "id": "me.heat-index",
        "version": "1.0.0",
        "name": "Heat Index",
        "publisher": "Curio",
        "description": "...",
        "license": "MIT",
        "compatibility": { "major": 1, "curioRuntime": ">=0.5.0" },
        "dependencies": { "packages": {}, "python": {...}, "js": {} },
        "permissions": ["filesystem.read"],
        "templates": [
          {
            "id": "heat-load",
            "label": "Heat Loader",
            "category": "data",
            "engine": "python",
            "editor": "code",
            "behavior": "code",
            "iconRef": "fa-solid:upload",
            "inputPorts": [],
            "outputPorts": [{"types": ["RASTER"], "cardinality": "1"}],
            "source": "sources/heat-load.py",
            ...
          }
        ]
      },
      "sources": {
        "heat-load": { "filename": "heat-load.py", "code": "import rasterio\n..." }
      },
      "saved": "heat-load",   # optional; the template that is all of a node just
                              # saved, in a draft laid over an installed package
      "savedFrom": "me.heat-index@1",  # optional; the other package that node is of,
                              # whose functions its code may call
                              # (application/factory_install.py)
      "ownersModules": {      # optional; for a node of someone else's dataflow,
                              # the modules a node of that package can import
                              # there, each with the package that ships it
        "heat_grid": { "package": "me.heat-index@1", "name": "Heat Index" }
      },
      "ownersModels": {       # optional; and the owner's models its code loads,
                              # by the id it names each by, with who serves the
                              # weights of one that Curio downloads
        "ai.utk.trees": { "package": "ai.utk.trees@1", "name": "Trees", "weightsFrom": "..." }
      },
      "readme": "...",        # optional; goes to README.md
      "license_text": "..."   # optional; goes to LICENSE
    }

The builder:

* validates the manifest through :class:`PackageManifest` (the same code
  path the installer uses) so the artifact can only be created if it
  would also install,
* lays out each template's optional starter under ``sources/<filename>``
  (POSIX paths, validated against the storage-layer safe-segment rules),
* refuses any source filename that is not a single safe segment, and
* writes a deterministic ZIP — entries sorted, stable mtime — so two
  identical drafts always produce byte-identical archives.

A new package whose node loads a model (Save as package node of such a node)
is built as a model package of its own (:class:`ModelSource`): it copies the
model's weights and ``model`` block, declares the model's libraries, and its
node names the new package's id. Its archive is written to a file
(:func:`build_package_archive_to`), since weights may reach 2 GiB.
"""

from __future__ import annotations

import io
import json
import logging
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Iterable

from utk_curio.backend.app.common.record_clock import utc_now
from utk_curio.backend.app.execution.code_references import references_as_names
from utk_curio.backend.app.packages.domain.dependency_scanner import (
    scan_imports_for_filename,
)
from utk_curio.backend.app.packages.domain.manifest import (
    ManifestError,
    PackageManifest,
)
from utk_curio.backend.app.packages.domain.package_id import TEMPLATE_ID_RE
import tempfile
from utk_curio.backend.app.packages.repositories.archive import is_non_content_filename
from utk_curio.backend.app.packages.repositories.grammars import GRAMMARS_DIR, refusal as grammars_refusal
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.tools import TOOLS_FILE, refusal as tools_refusal
from utk_curio.backend.app.packages.domain.python_modules import SOURCES_DIR, module_names_in

log = logging.getLogger(__name__)


# Each ``sources`` filename must be a single safe segment with an
# extension (e.g. ``heat-load.py``, ``chart.vl.json``, ``hook.js``).
# We do not allow nested paths — each template ships at most one starter,
# laid out at ``sources/<filename>`` in the archive.
_SOURCE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}\.[A-Za-z0-9]+$")

# Sentinel body the frontend uses for placeholder source code (kept in sync
# with ``STARTER_CODE`` in
# ``utk_curio/frontend/urban-workflows/src/services/packages/factoryDraft.ts``).
# When the Save-As flow targets an existing installed package, the draft
# carries this body for every template the user did not actively edit; the
# install route swaps it back to the real on-disk source so the rebuild does
# not clobber unedited templates.
_STARTER_CODE_SENTINEL = (
    "# `input_0` holds what the edge on input circle 0 delivers (input_1, input_2,\n"
    "# ... for more circles). Return the value to send downstream.\n"
    "return input_0\n"
)


def _looks_like_placeholder_source(body: str) -> bool:
    """True when *body* is empty or matches the well-known starter sentinel."""
    if not body or not body.strip():
        return True
    return body == _STARTER_CODE_SENTINEL


def preserve_unedited_sources(
    draft: dict[str, Any],
    existing_package_dir: Path | None,
) -> dict[str, Any]:
    """Return *draft* with placeholder source bodies replaced by on-disk bodies.

    The Save-As flow (``NodeSaveAsModal`` →
    ``POST /api/packages/factory/install``) rebuilds the **entire** installed
    package directory from one draft. The frontend only has the real edited
    source for the canvas node being saved; for every other template in the
    target package, it sends a ``STARTER_CODE`` placeholder because
    ``schemas.responses.package_payload`` does not surface source bodies.

    Without this preservation step, the rebuild would write placeholders over
    every unedited template, silently destroying real code (issue tracked in
    docs/NODE-CATALOG.md). This helper consults
    ``<existing_package_dir>/sources/<filename>`` for each draft template
    whose body is empty or matches the sentinel, substitutes the on-disk
    body, and returns a shallow-copied draft suitable for the builder.

    No-op when *existing_package_dir* is ``None`` or does not exist
    (fresh install — the draft body wins). Templates whose draft body is a
    real edit are also left untouched, and so is the one the draft names as
    ``saved``: its body is the node's own, starter code included.
    """
    if existing_package_dir is None or not existing_package_dir.is_dir():
        return draft
    sources = draft.get("sources")
    if not isinstance(sources, dict) or not sources:
        return draft

    sources_dir = existing_package_dir / "sources"
    if not sources_dir.is_dir():
        return draft

    merged_sources: dict[str, Any] = {}
    for template_id, entry in sources.items():
        if template_id == draft.get("saved") or not isinstance(entry, dict):
            merged_sources[template_id] = entry
            continue
        filename = entry.get("filename")
        body = entry.get("code")
        if not isinstance(filename, str) or not isinstance(body, str):
            merged_sources[template_id] = entry
            continue
        if not _looks_like_placeholder_source(body):
            merged_sources[template_id] = entry
            continue
        on_disk = sources_dir / filename
        try:
            existing = on_disk.read_text(encoding="utf-8") if on_disk.is_file() else None
        except OSError as exc:
            log.warning(
                "preserve_unedited_sources: cannot read %s: %s", on_disk, exc,
            )
            existing = None
        if existing is None:
            merged_sources[template_id] = entry
            continue
        merged_sources[template_id] = {**entry, "code": existing}

    out = dict(draft)
    out["sources"] = merged_sources
    return out


# What a draft says of a node only where the node has it (``toApiPayload`` in
# the frontend's ``services/packages/factoryDraft.ts``). A node saved in a
# template's place has none of what its draft leaves out of these; any other key
# left out is the package's own, such as a badge, and stays.
_OF_A_NODE = frozenset({
    "source", "widgets", "loadsDataset", "dataIconRefs", "summary", "opensOnControls", "starterIsContent",
    "behavior", "grammarId", "bidirectional", "view", "containerStyle", "hasProvenance",
    "backendHandler",
})


@dataclass(frozen=True)
class _InstalledBase:
    """What a Save As draft is laid over: the target package as installed."""
    files: dict[str, bytes]  # every content file but manifest.json, by package-relative path
    declared: dict[str, dict[str, str]]  # its declared python / js ranges


def _leave_the_packages_own_files(
    templates: list[dict], sources: dict[str, Any], files: Iterable[str], of_its_templates: set[str], saved: Any,
) -> None:
    """Give another file name, in *templates* and in *sources*, to a template
    whose source would be written over a file of the package's own: one of
    *files* that no template it has installed names (*of_its_templates*), such
    as a module its nodes import. A node called Labels, saved into a package
    that ships ``labels.py``, is ``labels-2.py``. So is the node just saved
    (*saved*), when it has code and another template names its file too: the
    other's code stays. Names are compared in lower case, as some disks do."""
    own = {path.lower() for path in files} - {path.lower() for path in of_its_templates}
    taken = own | {str(template.get("source")).lower() for template in templates}
    for template in templates:
        source = template.get("source")
        if not isinstance(source, str):
            continue
        others = own
        if template["id"] == saved and saved in sources:
            others = own | {str(other.get("source")).lower() for other in templates if other is not template}
        if source.lower() not in others:
            continue
        stem, _, ending = source.rpartition(".")
        n = 2
        while f"{stem}-{n}.{ending}".lower() in taken:
            n += 1
        template["source"] = f"{stem}-{n}.{ending}"
        taken.add(template["source"].lower())
        entry = sources.get(template["id"])
        if isinstance(entry, dict):
            sources[template["id"]] = {**entry, "filename": template["source"].rsplit("/", 1)[-1]}


def _onto_installed_package(
    draft: dict[str, Any], installed_dir: Path | None,
) -> tuple[dict[str, Any], _InstalledBase | None]:
    """Lay a Save As draft over the installed package it is saved into (#432).

    The draft models a package's sources and the manifest keys the canvas can
    edit, nothing else, so a rebuild from it alone loses README, LICENSE,
    ``scripts/``, ``backend/``, ``behaviorScript`` and every template key it
    does not model. The installed manifest is the base here: the draft's keys
    win, a template merges with its installed namesake by id, and an installed
    template the draft does not name is kept. The template the draft names as
    ``saved`` is all of the node just saved: what it leaves out of
    ``_OF_A_NODE`` is gone from the package, so a Data Pool saved over a chart
    is no chart. Every installed file is carried forward byte-identical, the
    same rule :mod:`.extension` applies to agent-built extensions, but a
    template's source the draft writes and one no template names any more
    (:func:`_leave_the_packages_own_files`).
    """
    if installed_dir is None or not (installed_dir / "manifest.json").is_file():
        return draft, None
    manifest = draft.get("manifest")
    try:
        base = json.loads((installed_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return draft, None
    if not isinstance(manifest, dict) or not isinstance(base, dict):
        return draft, None

    def by_id(templates: Any) -> dict[str, dict]:
        return {
            t["id"]: t for t in templates or []
            if isinstance(t, dict) and isinstance(t.get("id"), str)
        }

    def sources_of(templates: Iterable[dict]) -> set[str]:
        return {t["source"] for t in templates if isinstance(t.get("source"), str)}

    def onto_its_namesake(template: dict) -> dict:
        installed = base_templates.get(template["id"], {})
        if template["id"] == draft.get("saved"):
            installed = {key: value for key, value in installed.items() if key not in _OF_A_NODE}
        return {**installed, **template}

    base_templates = by_id(base.get("templates") or base.get("kinds"))
    draft_templates = by_id(manifest.get("templates") or manifest.get("kinds"))
    templates = [onto_its_namesake(t) for t in draft_templates.values()]
    templates += [t for tid, t in base_templates.items() if tid not in draft_templates]
    merged = {**base, **manifest, "templates": templates}
    merged.pop("kinds", None)

    files: dict[str, bytes] = {}
    for entry in sorted(installed_dir.rglob("*")):
        if not entry.is_file() or is_non_content_filename(entry.name):
            continue
        rel = entry.relative_to(installed_dir).as_posix()
        if rel != "manifest.json":
            files[rel] = entry.read_bytes()
    of_its_templates = sources_of(base_templates.values())
    for unnamed in of_its_templates - sources_of(templates):
        files.pop(unnamed, None)
    sources = dict(draft.get("sources") or {})
    _leave_the_packages_own_files(templates, sources, files, of_its_templates, draft.get("saved"))

    # An installed template the draft does not name keeps its source, which
    # the source validator needs to find among the draft's sources.
    for t in templates:
        source = t.get("source")
        if t["id"] in sources or not isinstance(source, str):
            continue
        body = files.get(source)
        if body is not None:
            sources[t["id"]] = {"filename": source.rsplit("/", 1)[-1], "code": body.decode("utf-8")}

    deps = base.get("dependencies") or {}
    declared = {kind: dict(deps.get(kind) or {}) for kind in ("python", "js")}
    out = dict(draft)
    out["manifest"] = merged
    out["sources"] = sources
    return out, _InstalledBase(files=files, declared=declared)

# Deterministic mtime for every zip entry. Pinned to 2024-01-01 UTC so
# two byte-identical drafts produce byte-identical archives — useful for
# integrity hashing and CDN caches.
_FIXED_DATE = (2024, 1, 1, 0, 0, 0)


class FactoryError(ValueError):
    """Raised when a draft fails validation."""


@dataclass(frozen=True)
class BuildResult:
    manifest: PackageManifest
    archive: bytes
    filename: str  # suggested download name


@dataclass(frozen=True)
class ModelSource:
    """The model a new package's node loads, which the package then carries:
    Save as package node of a node that loads a model makes a model package
    of its own, a copy of that model."""

    #: The id the node's code names the model by.
    model_id: str
    #: The model's manifest ``model`` block, copied as it is.
    block: dict
    #: The libraries the model's package declares (``dependencies.python``):
    #: the model's runtime, at its package's range, which the node's code may
    #: not import itself (a module of its package does).
    python: dict = field(default_factory=dict)
    #: Its files to copy, by package-relative path: the weights under
    #: ``models/``, and the weights' license file.
    files: dict = field(default_factory=dict)
    #: What the model's package declares in ``dataflowCategories``, which the
    #: copy declares too: what a dataflow that uses the model is filed under.
    dataflow_categories: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BuiltArchive:
    """An archive :func:`build_package_archive_to` wrote to a file."""

    manifest: PackageManifest
    filename: str  # suggested download name
    path: Path
    #: The id of the model the package copied (:class:`ModelSource`), if any.
    copied_model: str | None = None
    #: The packages the shared catalog adds with the package's install, for a
    #: node of someone else's dataflow (``application/factory_install.py``):
    #: each one's name, by its ``<packageId>@<major>``.
    brought: dict[str, str] = field(default_factory=dict)


def rename_model_calls(code: str, from_id: str, to_id: str) -> str:
    """*code* with every literal ``curio_load_model("<from_id>")`` naming
    *to_id* instead, in each call's own quotes (``renameModelCalls`` in the
    frontend's ``services/packages/modelCode.ts``)."""
    call = re.compile(r"(curio_load_model\(\s*([\"']))" + re.escape(from_id) + r"(\2\s*\))")
    return call.sub(lambda m: f"{m.group(1)}{to_id}{m.group(3)}", code)


def _declared_together(*declarations: object) -> dict[str, list[str]]:
    """The ``dataflowCategories`` *declarations* make together, the first's
    names first, cleaned as a manifest's are (``clean_dataflow_categories``):
    each name once ignoring case, its first spelling kept. A value that is
    not a declaration adds nothing."""
    from utk_curio.backend.app.packages.domain.dataflow_categories import (
        FIELD,
        SECTIONS,
        clean_dataflow_categories,
        declared_dataflow_categories,
    )

    names: dict[str, list[str]] = {section: [] for section in SECTIONS}
    for declared in declarations:
        for section, values in declared_dataflow_categories({FIELD: declared}).items():
            names[section] += values
    return clean_dataflow_categories({key: value for key, value in names.items() if value}, where=FIELD) or {}


def _as_model_package(
    draft: dict[str, Any], model: ModelSource,
) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """*draft* as the model package of :class:`ModelSource` *model*: its
    manifest says ``kind: model`` with the model's block and declares what the
    model's package declares in ``dataflowCategories``, beside what the draft
    declares, and its sources name the package's own id where they named the
    model's. Returns the draft and the libraries it declares beside what its
    sources import."""
    manifest = dict(draft.get("manifest") or {})
    manifest["kind"] = "model"
    manifest["model"] = json.loads(json.dumps(model.block))
    declared = _declared_together(manifest.get("dataflowCategories"), model.dataflow_categories)
    if declared:
        manifest["dataflowCategories"] = declared
    new_id = str(manifest.get("id") or "")
    sources = {
        template_id: (
            {**entry, "code": rename_model_calls(entry["code"], model.model_id, new_id)}
            if isinstance(entry, dict) and isinstance(entry.get("code"), str) else entry
        )
        for template_id, entry in (draft.get("sources") or {}).items()
    }
    return {**draft, "manifest": manifest, "sources": sources}, {"python": dict(model.python), "js": {}}


def _validate_sources(
    manifest: PackageManifest, sources: dict[str, dict[str, str]]
) -> dict[str, dict[str, str]]:
    """Ensure every template's ``sources`` entry is well-formed and referenceable.

    Each entry is ``{"filename": "...", "code": "..."}`` — one starter
    per template. If a template manifest declares ``source: "sources/<X>"``,
    the entry under ``sources[template_id]`` must provide a matching
    ``filename``.

    Returns a copy with stable iteration order. Unknown template ids fail
    fast.
    """
    valid_kinds = {k.template_id for k in manifest.templates}
    out: dict[str, dict[str, str]] = {}
    for template_id, entry in sources.items():
        if template_id not in valid_kinds:
            raise FactoryError(
                f"sources references unknown template id {template_id!r}; valid: "
                f"{sorted(valid_kinds)}"
            )
        if not TEMPLATE_ID_RE.match(template_id):
            raise FactoryError(f"sources key {template_id!r} is not a valid template id")
        if not isinstance(entry, dict):
            raise FactoryError(
                f"sources[{template_id!r}] must be an object "
                f'{{"filename": "...", "code": "..."}}, got {type(entry).__name__}'
            )
        filename = entry.get("filename")
        code = entry.get("code")
        if not isinstance(filename, str) or not _SOURCE_FILENAME_RE.match(filename):
            raise FactoryError(
                f"sources[{template_id!r}].filename {filename!r} must be a single safe "
                f"segment with an extension"
            )
        if not isinstance(code, str):
            raise FactoryError(
                f"sources[{template_id!r}].code must be a string"
            )
        out[template_id] = {"filename": filename, "code": code}

    # Cross-check manifest `source` references.
    for template in manifest.templates:
        if not template.source:
            continue
        expected = template.source.rsplit("/", 1)[-1]
        entry = out.get(template.template_id)
        if entry is None or entry.get("filename") != expected:
            raise FactoryError(
                f"kind {template.template_id!r} source references "
                f"{template.source!r} but sources[{template.template_id!r}] "
                f"does not provide filename {expected!r}"
            )
    return out


def _detect_dependencies_from_sources(
    sources: dict[str, dict[str, str]], own_modules: frozenset[str] = frozenset(),
) -> dict[str, dict[str, str]]:
    """Scan every source body for top-level imports; return manifest-shaped deps.

    Replaces the manual Python/JS dependency entry that used to live in the
    Node Factory wizard. Each detected name is pinned to ``"*"`` — version
    pinning is a follow-up enhancement (no UI for it today since the wizard
    is gone). Inter-package (``packages``) deps are not source-derivable and
    must come from the draft. *own_modules* are left out, as the draft
    dependency review (``builder/deps.py``) leaves them out (#468). Each
    ``[!! ... !!]`` reference is read as a plain name, as that review reads
    it (#707).
    """
    py: set[str] = set()
    js: set[str] = set()
    for entry in sources.values():
        if not isinstance(entry, dict):
            continue
        filename = entry.get("filename")
        code = entry.get("code")
        if not isinstance(filename, str) or not isinstance(code, str):
            continue
        py_hits, js_hits = scan_imports_for_filename(filename, references_as_names(code), own_modules)
        py.update(py_hits)
        js.update(js_hits)
    return {
        "python": {name: "*" for name in sorted(py)},
        "js": {name: "*" for name in sorted(js)},
    }


def _apply_detected_dependencies(
    manifest_raw: dict[str, Any],
    sources: dict[str, dict[str, str]],
    declared: dict[str, dict[str, str]] | None = None,
    own_modules: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Overwrite manifest ``dependencies.python`` / ``.js`` with source-derived deps.

    *declared* is what the package being saved into already declares: every
    name in it stays, with its range, because the scan sees only the draft's
    sources and not the files carried forward with it (``backend/``, sources
    no template names). *own_modules* are that package's own modules, and
    those of the packages it depends on, which its templates import and nobody
    installs: one declared as a library is dropped. ``dependencies.packages``
    (inter-package deps) is preserved verbatim: it cannot be derived from
    source. The mutation happens on a shallow copy.
    """
    detected = _detect_dependencies_from_sources(sources, own_modules)
    for kind, ranges in (declared or {}).items():
        libraries = {name: wanted for name, wanted in ranges.items() if name not in own_modules}
        detected[kind] = dict(sorted({**detected[kind], **libraries}.items()))
    out = dict(manifest_raw)
    existing_deps = dict(out.get("dependencies") or {})
    existing_deps["python"] = detected["python"]
    existing_deps["js"] = detected["js"]
    if "packages" not in existing_deps:
        existing_deps["packages"] = {}
    out["dependencies"] = existing_deps
    return out


def _stamp_manifest_created_at_when_absent(raw: dict[str, Any]) -> dict[str, Any]:
    """Shallow-copy *raw* and set ``createdAt`` to UTC ISO if missing / blank."""
    merged = dict(raw)
    cv = merged.get("createdAt")
    if isinstance(cv, str) and cv.strip():
        return merged
    merged["createdAt"] = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
    return merged


def _validate_manifest_dict(raw: dict[str, Any]) -> PackageManifest:
    """Round-trip the manifest dict through the on-disk validator.

    We don't have a "validate dict" entry point yet — the on-disk loader
    in :mod:`utk_curio.backend.app.packages.repositories.manifests` reads from a temp file.
    Reusing it (vs duplicating validation logic here) keeps the
    factory artifact 1:1 with the install path: anything the factory
    produces will install, and anything that won't install fails here.
    """
    package_id = raw.get("id")
    major = (raw.get("compatibility") or {}).get("major")
    if not isinstance(package_id, str) or not isinstance(major, int):
        raise FactoryError(
            "manifest must declare string 'id' and integer "
            "'compatibility.major'"
        )

    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / f"{package_id}@{major}"
        root.mkdir()
        (root / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
        try:
            return load_package_manifest(root)
        except ManifestError as exc:
            raise FactoryError(str(exc)) from exc


def _add_entry(zf: zipfile.ZipFile, name: str, body: bytes) -> None:
    info = zipfile.ZipInfo(filename=name, date_time=_FIXED_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(info, body)


def _add_file_entry(zf: zipfile.ZipFile, name: str, path: Path) -> None:
    """*path* as the entry *name*, copied in chunks rather than read whole,
    stored rather than deflated: weights do not compress."""
    info = zipfile.ZipInfo(filename=name, date_time=_FIXED_DATE)
    info.compress_type = zipfile.ZIP_STORED
    with path.open("rb") as source, zf.open(info, "w", force_zip64=True) as target:
        shutil.copyfileobj(source, target, 1024 * 1024)


@dataclass(frozen=True)
class _Prepared:
    """A validated draft, ready to be written as an archive."""

    manifest: PackageManifest
    manifest_authoring: dict[str, Any]
    sources: dict[str, dict[str, str]]
    readme: Any
    license_text: Any
    base: _InstalledBase | None
    model: ModelSource | None

    @property
    def filename(self) -> str:
        return f"{self.manifest.dir_name}-{self.manifest.version}.curio.zip"


def _refuse_unusable_tools_and_grammars(prepared: _Prepared) -> None:
    """Refuse a draft whose files do not hold the tools and the grammars its
    manifest names, as an install of it would (``tools.refusal``,
    ``grammars.refusal``): the ``tools.md``, the rules and the modules the
    package it is saved into carries forward, beside the sources the draft
    writes."""
    files = dict(prepared.base.files) if prepared.base else {}
    if not prepared.manifest.tools and TOOLS_FILE not in files and not prepared.manifest.grammars:
        return
    files.update({f"{SOURCES_DIR}/{entry['filename']}": entry["code"].encode("utf-8")
                  for entry in prepared.sources.values()})
    with tempfile.TemporaryDirectory() as td:
        for name, body in files.items():
            if name == TOOLS_FILE or name.startswith((f"{SOURCES_DIR}/", f"{GRAMMARS_DIR}/")):
                path = Path(td) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
        reason = tools_refusal(Path(td), prepared.manifest) or grammars_refusal(Path(td), prepared.manifest)
    if reason is not None:
        raise FactoryError(reason)


def _prepare(
    draft: dict[str, Any], onto: Path | None, imported_modules: frozenset[str], model: ModelSource | None,
) -> _Prepared:
    """Lay *draft* over the package it is saved into, make it *model*'s model
    package when given, derive its dependencies and validate it as the
    installer would (see :func:`build_package_archive`)."""
    if not isinstance(draft, dict):
        raise FactoryError("draft must be an object")
    draft, base = _onto_installed_package(draft, onto)
    declared = base.declared if base else None
    if model is not None:
        draft, declared = _as_model_package(draft, model)
    manifest_raw = draft.get("manifest")
    if not isinstance(manifest_raw, dict):
        raise FactoryError("draft.manifest is required and must be an object")
    sources = draft.get("sources") or {}
    if not isinstance(sources, dict):
        raise FactoryError("draft.sources must be an object of {templateId: {file: code}}")

    # Sources land *before* manifest validation so we can derive the
    # ``dependencies.python``/``.js`` fields from the actual imports and have
    # the validator see the final shape. ``packages`` (inter-package deps) is
    # not source-derivable and stays as the draft provided it.
    manifest_with_deps = _apply_detected_dependencies(
        dict(manifest_raw), sources, declared,
        # The modules the package being saved into carries forward (#468),
        # and those of the packages it depends on.
        module_names_in(base.files if base else (), [
            t.get("source") for t in manifest_raw.get("templates") or [] if isinstance(t, dict)
        ]) | frozenset(imported_modules),
    )
    manifest_authoring = _stamp_manifest_created_at_when_absent(manifest_with_deps)
    manifest = _validate_manifest_dict(manifest_authoring)
    prepared = _Prepared(
        manifest=manifest,
        manifest_authoring=manifest_authoring,
        sources=_validate_sources(manifest, sources),
        readme=draft.get("readme"),
        license_text=draft.get("license_text") or draft.get("licenseText"),
        base=base,
        model=model,
    )
    _refuse_unusable_tools_and_grammars(prepared)
    return prepared


def _write_archive(handle: IO[bytes], prepared: _Prepared) -> None:
    """Write *prepared* as a deterministic ``.curio.zip`` to *handle*."""
    written: set[str] = {"manifest.json"}
    with zipfile.ZipFile(handle, mode="w", allowZip64=True) as zf:
        # 1. manifest.json — canonical ``createdAt`` may be stamped here if absent.
        _add_entry(
            zf, "manifest.json",
            json.dumps(prepared.manifest_authoring, indent=2, sort_keys=True).encode("utf-8"),
        )

        # 2. sources/<filename>: one starter per template, in the order of their
        # ids, and a file two templates name once.
        starters: dict[str, str] = {}
        for template_id in sorted(prepared.sources):
            entry = prepared.sources[template_id]
            starters[f"sources/{entry['filename']}"] = entry["code"]
        for arcname, code in starters.items():
            _add_entry(zf, arcname, code.encode("utf-8"))
            written.add(arcname)

        # 3. README.md / LICENSE — optional.
        readme, license_text = prepared.readme, prepared.license_text
        if isinstance(readme, str) and readme.strip():
            _add_entry(zf, "README.md", readme.encode("utf-8"))
            written.add("README.md")
        if isinstance(license_text, str) and license_text.strip():
            _add_entry(zf, "LICENSE", license_text.encode("utf-8"))
            written.add("LICENSE")

        # 4. Everything else the package being saved into already had.
        for arcname, body in sorted((prepared.base.files if prepared.base else {}).items()):
            if arcname not in written:
                _add_entry(zf, arcname, body)
                written.add(arcname)

        # 5. The weights of the model the package copies, and their license.
        for arcname, path in sorted((prepared.model.files if prepared.model else {}).items()):
            if arcname not in written:
                _add_file_entry(zf, arcname, Path(path))


def build_package_archive(
    draft: dict[str, Any], *, onto: Path | None = None,
    imported_modules: frozenset[str] = frozenset(),
    model: ModelSource | None = None,
) -> BuildResult:
    """Build a deterministic ``.curio.zip`` zip from *draft*.

    Returns the manifest, the raw zip bytes, and a suggested filename
    of the form ``<packageId>@<major>-<version>.curio.zip``.

    *onto* is the installed directory of the package a Save As writes into:
    the draft is laid over it (:func:`_onto_installed_package`), so the
    archive is that package with the draft's changes, not the draft alone.

    *imported_modules* are the modules of the packages the draft depends on
    (``dependencies.packages``): its templates import them as they import the
    package's own, so neither becomes a detected Python dependency.

    *model* makes the package a model package, a copy of the model its node
    loads (:class:`ModelSource`); :func:`build_package_archive_to` writes one
    to a file instead of memory.

    The function only reads *onto*; it never writes outside a temporary
    directory used by the manifest validator.
    """
    prepared = _prepare(draft, onto, imported_modules, model)
    buf = io.BytesIO()
    _write_archive(buf, prepared)
    return BuildResult(manifest=prepared.manifest, archive=buf.getvalue(), filename=prepared.filename)


def build_package_archive_to(
    target: Path, draft: dict[str, Any], *, onto: Path | None = None,
    imported_modules: frozenset[str] = frozenset(),
    model: ModelSource | None = None,
) -> BuiltArchive:
    """:func:`build_package_archive`, written to the file *target*: a model
    package's weights are copied into it in chunks, never held in memory."""
    prepared = _prepare(draft, onto, imported_modules, model)
    with open(target, "wb") as handle:
        _write_archive(handle, prepared)
    return BuiltArchive(
        manifest=prepared.manifest, filename=prepared.filename, path=Path(target),
        copied_model=model.model_id if model else None,
    )

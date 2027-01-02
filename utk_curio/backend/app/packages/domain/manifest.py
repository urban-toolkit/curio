"""Package-manifest contract and validator (pure; the file read is ``repositories/manifests.py``).

Implements the supported subset of the v2 manifest schema (canonical
spec: ``docs/schemas/node-package.v4.json``). This is what the palette,
installer, and resolver consume.

User-facing overview: ``docs/NODE-CATALOG.md``.
"""

from __future__ import annotations

import re
from dataclasses import (
    dataclass,
    field,
    replace,
)
from datetime import (
    datetime,
    timezone,
)
from pathlib import Path

from utk_curio.backend.app.packages.domain import backend_contract
from utk_curio.backend.app.packages.domain.dataflow_categories import (
    FIELD as DATAFLOW_CATEGORIES,
    DataflowCategoriesError,
    clean_dataflow_categories,
)
from utk_curio.backend.app.packages.domain.model_block import (
    CELL_RUNTIME,
    KINDS,
    MODELS_DIR,
    ModelBlock,
    ModelBlockError,
    parse_model_block,
)
from utk_curio.backend.app.packages.domain.download_on_first_use import (
    FIELD as DOWNLOAD_ON_FIRST_USE,
    DownloadOnFirstUseError,
    clean_download_on_first_use,
)
from utk_curio.backend.app.packages.domain.grammars import (
    CURIOS as CURIOS_GRAMMARS,
    FIELD as GRAMMARS,
    GrammarManifest,
    GrammarsError,
    parse_grammars,
)
from utk_curio.backend.app.packages.domain.package_channel import normalize_distribution_channel
from utk_curio.backend.app.packages.domain.package_id import (
    PACKAGE_DIR_RE,
    PackageId,
    TEMPLATE_ID_RE,
)
from utk_curio.backend.app.packages.domain.tools import (
    FIELD as TOOLS,
    ToolManifest,
    ToolsError,
    parse_tools,
)


#: The manifest's own ``version`` (the schema's ``version`` pattern): semver,
#: with pre-release or build metadata. A dependency range is looser
#: (``domain/versions.py``).
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")


class ManifestError(ValueError):
    """Raised when a package manifest is malformed or violates the supported schema."""


@dataclass(frozen=True)
class BackendHandlerManifest:
    """One declared server-side handler (memo dev/91): a named entry point
    the sandbox may invoke, with its worker-limit tier."""

    name: str
    timeout_class: str = backend_contract.DEFAULT_TIMEOUT_CLASS


@dataclass(frozen=True)
class BackendManifest:
    """The package's optional server-side surface (memo dev/91 §2): one
    entry file under ``backend/`` exposing ``def handle(payload)``, plus the
    explicit list of handler names the sandbox will accept. Undeclared
    handlers are unroutable by construction."""

    entry: str
    handlers: list[BackendHandlerManifest] = field(default_factory=list)

    @property
    def handler_names(self) -> list[str]:
        return [h.name for h in self.handlers]

    def timeout_class_for(self, handler: str) -> str | None:
        for h in self.handlers:
            if h.name == handler:
                return h.timeout_class
        return None


def _parse_backend(raw: object, *, where: str, permissions: list[str]) -> BackendManifest | None:
    """Parse the optional ``backend`` object. Every refusal names the fix
    (the dev/90 A4/A5 lesson)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ManifestError(f"{where}.backend must be an object")
    entry = raw.get("entry")
    if not isinstance(entry, str) or not entry.strip():
        raise ManifestError(
            f"{where}.backend.entry must be a package-relative path like 'backend/handler.py'"
        )
    entry = entry.strip()
    parts = entry.split("/")
    if (
        parts[0] != "backend"
        or len(parts) < 2
        or not entry.endswith(".py")
        or any(p in ("", ".", "..") for p in parts)
    ):
        raise ManifestError(
            f"{where}.backend.entry must be a '.py' file under 'backend/' "
            f"(e.g. 'backend/handler.py'), got {entry!r}"
        )
    handlers_raw = raw.get("handlers")
    if not isinstance(handlers_raw, list) or not handlers_raw:
        raise ManifestError(
            f"{where}.backend.handlers must be a non-empty list of "
            "{{\"name\": ..., \"timeoutClass\"?: ...}} objects"
        )
    handlers: list[BackendHandlerManifest] = []
    seen: set[str] = set()
    for i, h in enumerate(handlers_raw):
        h_where = f"{where}.backend.handlers[{i}]"
        if not isinstance(h, dict):
            raise ManifestError(f"{h_where} must be an object")
        name = h.get("name")
        if not isinstance(name, str) or not backend_contract.HANDLER_NAME_RE.match(name):
            raise ManifestError(
                f"{h_where}.name must match {backend_contract.HANDLER_NAME_RE.pattern}"
            )
        if name in seen:
            raise ManifestError(f"{h_where}.name {name!r} is declared twice")
        seen.add(name)
        timeout_class = h.get("timeoutClass", backend_contract.DEFAULT_TIMEOUT_CLASS)
        if timeout_class not in backend_contract.TIMEOUT_CLASSES:
            raise ManifestError(
                f"{h_where}.timeoutClass must be one of "
                f"{backend_contract.TIMEOUT_CLASSES}, got {timeout_class!r}"
            )
        handlers.append(BackendHandlerManifest(name=name, timeout_class=timeout_class))
    if backend_contract.PERMISSION_SERVER_CODE not in permissions:
        raise ManifestError(
            f"{where}: a package declaring 'backend' must list the "
            f"{backend_contract.PERMISSION_SERVER_CODE!r} permission — the install "
            "review surfaces server-side code to the user before Apply (memo dev/91 §5)"
        )
    return BackendManifest(entry=entry, handlers=handlers)


def _parse_dataflow_categories(raw: object, *, where: str) -> dict[str, list[str]] | None:
    """The optional ``dataflowCategories`` of a package or a template, cleaned
    (``domain/dataflow_categories.py``); a wrong type is refused."""
    try:
        return clean_dataflow_categories(raw, where=f"{where}.{DATAFLOW_CATEGORIES}")
    except DataflowCategoriesError as exc:
        raise ManifestError(str(exc)) from exc


#: A path a template's ``view.keyFields`` names into the node's document: each
#: step after a ``/``, ``*`` standing for each item of a list.
VIEW_KEY_FIELDS_RE = re.compile(r"(?:/[^/]+)+")

# The most characters of a template's ``summary``, which a node at 35% zoom has room for.
MAX_SUMMARY = 80


def _parse_view(raw: dict, *, where: str) -> tuple[str, ...] | None:
    """A template's ``view``, the view its node draws: the paths into the
    node's document its ``keyFields`` names (none when it names none), or
    None when the template declares no view. Any other shape is refused."""
    if "view" not in raw:
        return None
    view = raw["view"]
    if not isinstance(view, dict):
        raise ManifestError(f"{where}.view must be an object when present")
    others = sorted(str(key) for key in view if key != "keyFields")
    if others:
        raise ManifestError(f"{where}.view holds {', '.join(others)}, where it holds keyFields alone")
    paths = view.get("keyFields", [])
    if not (isinstance(paths, list) and len(set(map(str, paths))) == len(paths) and all(
            isinstance(path, str) and VIEW_KEY_FIELDS_RE.fullmatch(path) for path in paths)):
        raise ManifestError(f"{where}.view.keyFields must be a list of different paths into the node's document, "
                            "such as /params/*/select/fields")
    return tuple(paths)


def _parse_created_at_from_manifest(raw: object, *, where: str) -> tuple[str | None, int]:
    """Parse optional top-level ``createdAt`` ISO 8601 instant.

    Returns ``(canonical_iso_with_Z, epoch_ms)`` or ``(None, 0)`` when omitted/blank.
    Naive timestamps are interpreted as UTC.
    """
    if raw is None:
        return None, 0
    if isinstance(raw, (int, float, bool)):
        raise ManifestError(
            f"{where}.createdAt must be an ISO 8601 instant string when present "
            f"(got {type(raw).__name__})"
        )
    if not isinstance(raw, str):
        raise ManifestError(f"{where}.createdAt must be a string ISO 8601 instant")
    s = raw.strip()
    if not s:
        return None, 0

    iso_in = s
    try:
        if iso_in.endswith("Z") or iso_in.endswith("z"):
            base = iso_in[:-1]
            dt = datetime.fromisoformat(base).replace(tzinfo=timezone.utc)
        else:
            dt = datetime.fromisoformat(iso_in)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise ManifestError(f"{where}.createdAt is not valid ISO 8601: {s!r}") from exc

    utc = dt
    frac = utc.microsecond
    canon_body = utc.strftime("%Y-%m-%dT%H:%M:%S")
    if frac:
        canon_body += "." + f"{frac:06d}".rstrip("0")
    canon = canon_body + "Z"
    return canon, int(utc.timestamp() * 1000)


@dataclass(frozen=True)
class PackageLineageCoord:
    """A package coordinate ``packageId`` + ``major`` (same as on-disk directory semantics)."""

    package_id: str
    major: int


@dataclass(frozen=True)
class PackageLineage:
    """Fork provenance: immediate parent and stable family anchor."""

    forked_from: PackageLineageCoord
    root: PackageLineageCoord


def _parse_lineage_coord(raw: object, *, where: str) -> PackageLineageCoord:
    if not isinstance(raw, dict):
        raise ManifestError(f"{where}: expected object, got {type(raw).__name__}")
    package_id = raw.get("packageId")
    major = raw.get("major")
    if not isinstance(package_id, str):
        raise ManifestError(f"{where}.packageId must be a string")
    if not isinstance(major, int) or major < 0:
        raise ManifestError(f"{where}.major must be a non-negative int")
    dir_name = f"{package_id}@{major}"
    if not PACKAGE_DIR_RE.match(dir_name):
        raise ManifestError(
            f"{where}: invalid coordinate {dir_name!r}; expected '<packageId>@<major>' "
            f"matching package directory rules"
        )
    return PackageLineageCoord(package_id=package_id, major=major)


def _parse_lineage(
    raw_lineage: object,
    *,
    where_prefix: str,
    self_package_id: str,
    self_major: int,
) -> PackageLineage | None:
    if raw_lineage is None:
        return None
    if not isinstance(raw_lineage, dict):
        raise ManifestError(f"{where_prefix}.lineage must be an object")
    fork_raw = raw_lineage.get("forkedFrom")
    if fork_raw is None:
        raise ManifestError(f"{where_prefix}.lineage.forkedFrom is required")
    forked_from = _parse_lineage_coord(fork_raw, where=f"{where_prefix}.lineage.forkedFrom")
    root_raw = raw_lineage.get("root")
    if root_raw is None:
        root = forked_from
    else:
        root = _parse_lineage_coord(root_raw, where=f"{where_prefix}.lineage.root")

    self_coord = PackageLineageCoord(package_id=self_package_id, major=self_major)
    if forked_from == self_coord:
        raise ManifestError(f"{where_prefix}.lineage.forkedFrom must differ from this package")
    if root == self_coord:
        raise ManifestError(f"{where_prefix}.lineage.root must differ from this package")

    return PackageLineage(forked_from=forked_from, root=root)


def parse_cardinality(cardinality: str) -> tuple[int, int | None]:
    """``(min, max)`` for a schema cardinality string (dev/67-3, DEC-051).

    ``"1"`` → (1, 1); ``"2"`` → (2, 2); ``"n"`` → (0, None);
    ``"[1,n]"`` → (1, None); ``"[0,2]"`` → (0, 2). ``max is None`` means
    unbounded. Unparseable strings fail OPEN to (0, None) — the schema owns
    the grammar; this parser never refuses a manifest.
    """
    text = (cardinality or "").strip()
    if text == "n":
        return 0, None
    if text.isdigit():
        n = int(text)
        return n, n
    if text.startswith("[") and text.endswith("]") and "," in text:
        lo_raw, hi_raw = text[1:-1].split(",", 1)
        lo_raw, hi_raw = lo_raw.strip(), hi_raw.strip()
        if lo_raw.isdigit() and (hi_raw == "n" or hi_raw.isdigit()):
            return int(lo_raw), (None if hi_raw == "n" else int(hi_raw))
    return 0, None


@dataclass(frozen=True)
class PortDef:
    types: list[str]
    cardinality: str = "1"

    @classmethod
    def from_json(cls, raw: object, *, where: str) -> "PortDef":
        if not isinstance(raw, dict):
            raise ManifestError(f"{where}: expected object, got {type(raw).__name__}")
        types = raw.get("types")
        if not isinstance(types, list) or not all(isinstance(t, str) for t in types):
            raise ManifestError(f"{where}.types must be a list of strings")
        card = raw.get("cardinality", "1")
        if not isinstance(card, str):
            raise ManifestError(f"{where}.cardinality must be a string")
        return cls(types=list(types), cardinality=card)


@dataclass(frozen=True)
class TemplateManifest:
    template_id: str
    label: str
    category: str
    engine: str  # 'python' | 'javascript'
    description: str
    icon: str | None  # legacy free-form icon string (rare; iconRef preferred)
    icon_ref: str | None  # "<source>:<icon-id>" key for the frontend iconRegistry
    behavior: str | None  # key into the frontend behaviorRegistry (e.g. "code", "vega")
    palette_order: int | None
    input_ports: list[PortDef]
    output_ports: list[PortDef]
    editor: str  # 'code' | 'widgets' | 'grammar' | 'none'
    has_code: bool
    has_widgets: bool
    has_grammar: bool
    grammar_id: str | None  # the grammar of its document: Curio's ("vega-lite") or one of its package's ``grammars``
    badge: str | None  # palette card badge label (e.g. "VEGA", "AUTK", "PACKAGE")
    source: str | None  # package-relative path to one optional starter file
    bidirectional: bool  # adds the third "in/out" handle for interaction-loop templates
    container_style: dict | None  # {"nodeWidth": int?, "nodeHeight": int?, "noContent": bool?, "disablePlay": bool?}
    has_provenance: bool | None  # explicit override for the provenance editor tab (defaults to true client-side)
    widget_dir: str | None
    # ``dataflowCategories``: the tags and data types a dataflow with a node
    # of this template shows on the Projects rail, ``{"tags", "dataTypes"}``
    # with each list that holds a value (``domain/dataflow_categories.py``).
    dataflow_categories: dict[str, list[str]] | None = None
    # memo dev/91: name of a declared backend handler this template's Run
    # invokes through the package backend sandbox (validated against the
    # package's ``backend.handlers`` in ``load_package_manifest``).
    backend_handler: str | None = None
    # #662: the widgets a freshly dropped node of this template starts with,
    # in the node's ``metadata.widgets`` shape; its ``source`` references them.
    widgets: list | None = None
    # ``starterIsContent``: the ``source`` starter is a node's whole content,
    # set through its widgets. A node an agent's plan creates starts with it
    # and the plan's widgets, and Solve does not write it
    # (``application/starters.py`` ``content_starters``).
    starter_is_content: bool = False
    # ``loadsDataset``: a node of this template loads a dataset into the
    # dataflow. An agent whose node target requires the flag attaches to it,
    # and Solve finds the node a source before it writes its code.
    loads_dataset: bool = False
    # ``opensOnControls``: a node of this template shows only its controls on
    # its Widgets tab (Data Loading's Data, Data Export's File name and
    # Download), with no tags, edits, new widgets or selections, and opens
    # there while its code or its spec reads one of its widgets; its code stays
    # on the Code tab, its spec on the Grammar tab.
    opens_on_controls: bool = False
    # ``view``: a node of this template draws a view the agents see
    # (``view.picture``), and these are the paths into the node's document
    # where a selection of it names the fields it is keyed by (``keyFields``).
    # None when the template declares no view.
    view: tuple[str, ...] | None = None
    # The function a document of this template is the argument of as its node
    # runs, ``<module>:<name>``: its grammar is one its package brings
    # (``domain/grammars.py``). None for every other template.
    document_run: str | None = None
    # ``dataIconRefs``: the icon of each type of data a node of this template
    # can load, named as ``icon_ref`` names the template's. None when it names none.
    data_icon_refs: dict[str, str] | None = None
    # ``summary``: what a node of this template does, in a few words, which it
    # shows on a zoomed-out canvas. None when it says none.
    summary: str | None = None

    @classmethod
    def from_json(cls, raw: object, *, where: str) -> "TemplateManifest":
        if not isinstance(raw, dict):
            raise ManifestError(f"{where}: expected object")
        template_id = raw.get("id")
        if not isinstance(template_id, str) or not TEMPLATE_ID_RE.match(template_id):
            raise ManifestError(
                f"{where}.id must match {TEMPLATE_ID_RE.pattern}, got {template_id!r}"
            )
        engine = raw.get("engine", "python")
        if engine not in ("python", "javascript"):
            raise ManifestError(f"{where}.engine must be 'python' or 'javascript'")
        editor = raw.get("editor", "code")
        if editor not in ("code", "widgets", "grammar", "none"):
            raise ManifestError(f"{where}.editor must be one of code|widgets|grammar|none")
        in_ports_raw = raw.get("inputPorts", [])
        out_ports_raw = raw.get("outputPorts", [])
        if not isinstance(in_ports_raw, list) or not isinstance(out_ports_raw, list):
            raise ManifestError(f"{where}.inputPorts/outputPorts must be lists")
        behavior_raw = raw.get("behavior")
        if behavior_raw is not None and not (isinstance(behavior_raw, str) and behavior_raw):
            raise ManifestError(f"{where}.behavior must be a non-empty string when present")
        palette_order_raw = raw.get("paletteOrder")
        if palette_order_raw is not None and not isinstance(palette_order_raw, int):
            raise ManifestError(f"{where}.paletteOrder must be an integer when present")
        container_style_raw = raw.get("containerStyle")
        if container_style_raw is not None and not isinstance(container_style_raw, dict):
            raise ManifestError(f"{where}.containerStyle must be an object when present")
        has_provenance_raw = raw.get("hasProvenance")
        if has_provenance_raw is not None and not isinstance(has_provenance_raw, bool):
            raise ManifestError(f"{where}.hasProvenance must be a boolean when present")
        backend_handler_raw = raw.get("backendHandler")
        if backend_handler_raw is not None and not (
            isinstance(backend_handler_raw, str)
            and backend_contract.HANDLER_NAME_RE.match(backend_handler_raw)
        ):
            raise ManifestError(
                f"{where}.backendHandler must match "
                f"{backend_contract.HANDLER_NAME_RE.pattern} when present"
            )
        widgets_raw = raw.get("widgets")
        # Each widget gets the Widgets tab's check (its name, type, options
        # and default) where the manifest is read, ``repositories/manifests.py``:
        # the rule is the Widgets tab's, in another feature, which the domain
        # does not import.
        if widgets_raw is not None and not (
            isinstance(widgets_raw, list)
            and all(
                isinstance(w, dict) and isinstance(w.get("name"), str) and isinstance(w.get("type"), str)
                for w in widgets_raw
            )
        ):
            raise ManifestError(f"{where}.widgets must be a list of objects, each with a name and a type")
        source_raw = raw.get("source") if isinstance(raw.get("source"), str) else None
        starter_is_content_raw = raw.get("starterIsContent", False)
        if not isinstance(starter_is_content_raw, bool):
            raise ManifestError(f"{where}.starterIsContent must be a boolean when present")
        if "starterIsContent" in raw and not source_raw:
            raise ManifestError(f"{where}.starterIsContent needs a source: the starter it says is the content")
        loads_dataset_raw = raw.get("loadsDataset", False)
        if not isinstance(loads_dataset_raw, bool):
            raise ManifestError(f"{where}.loadsDataset must be a boolean when present")
        opens_on_controls_raw = raw.get("opensOnControls", False)
        if not isinstance(opens_on_controls_raw, bool):
            raise ManifestError(f"{where}.opensOnControls must be a boolean when present")
        data_icon_refs_raw = raw.get("dataIconRefs")
        if data_icon_refs_raw is not None and not (
            isinstance(data_icon_refs_raw, dict)
            and all(isinstance(ref, str) and ref for ref in data_icon_refs_raw.values())
        ):
            raise ManifestError(f"{where}.dataIconRefs must name an icon for each type of data when present")
        summary_raw = raw.get("summary")
        if summary_raw is not None and not (isinstance(summary_raw, str) and len(summary_raw) <= MAX_SUMMARY):
            raise ManifestError(f"{where}.summary must be a text of at most {MAX_SUMMARY} characters when present")
        dataflow_categories = _parse_dataflow_categories(raw.get(DATAFLOW_CATEGORIES), where=where)
        view = _parse_view(raw, where=where)
        return cls(
            template_id=template_id,
            label=str(raw.get("label", template_id)),
            category=str(raw.get("category", "computation")),
            engine=engine,
            description=str(raw.get("description", "")),
            icon=raw.get("icon") if isinstance(raw.get("icon"), str) else None,
            icon_ref=raw.get("iconRef") if isinstance(raw.get("iconRef"), str) else None,
            behavior=behavior_raw,
            palette_order=palette_order_raw,
            input_ports=[PortDef.from_json(p, where=f"{where}.inputPorts[{i}]")
                         for i, p in enumerate(in_ports_raw)],
            output_ports=[PortDef.from_json(p, where=f"{where}.outputPorts[{i}]")
                          for i, p in enumerate(out_ports_raw)],
            editor=editor,
            has_code=bool(raw.get("hasCode", editor == "code")),
            has_widgets=bool(raw.get("hasWidgets", False)),
            has_grammar=bool(raw.get("hasGrammar", editor == "grammar")),
            grammar_id=raw.get("grammarId") if isinstance(raw.get("grammarId"), str) else None,
            badge=raw.get("badge") if isinstance(raw.get("badge"), str) else None,
            source=source_raw,
            bidirectional=bool(raw.get("bidirectional", False)),
            container_style=container_style_raw,
            has_provenance=has_provenance_raw,
            widget_dir=raw.get("widgetDir") if isinstance(raw.get("widgetDir"), str) else None,
            dataflow_categories=dataflow_categories,
            backend_handler=backend_handler_raw,
            widgets=widgets_raw,
            starter_is_content=starter_is_content_raw,
            loads_dataset=loads_dataset_raw,
            opens_on_controls=opens_on_controls_raw,
            view=view,
            data_icon_refs=data_icon_refs_raw,
            summary=(summary_raw or "").strip() or None,
        )


@dataclass(frozen=True)
class PackageManifest:
    package_id: str
    major: int
    version: str
    name: str
    publisher: str
    description: str
    license: str | None
    templates: list[TemplateManifest] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    python_deps: dict[str, str] = field(default_factory=dict)
    js_deps: dict[str, str] = field(default_factory=dict)
    package_deps: dict[str, str] = field(default_factory=dict)
    lineage: PackageLineage | None = None
    channel: str = "stable"  # ``distribution.channel``; default stable — on catalog payloads
    read_only: bool = False
    created_at_iso: str | None = None
    created_at_ms: int = 0
    # Optional path (relative to package dir) of a pre-built JS bundle that
    # registers this package's behavior hooks against `window.curio` at
    # load time. When set, the frontend injects a <script src=...> for it
    # before building descriptors. See docs/EXTENDING.md §5 for the
    # contract package authors follow.
    behavior_script: str | None = None
    # memo dev/91: the optional server-side surface — one entry file under
    # backend/ plus declared handlers, executed ONLY by the package backend
    # sandbox (never imported into the host process).
    backend: BackendManifest | None = None
    # ``downloadOnFirstUse``: a shipped model package's weights that the pip
    # package leaves out, by their paths under models/; a pip install
    # downloads them the first time a node loads the model
    # (``domain/download_on_first_use.py``).
    download_on_first_use: tuple[str, ...] = ()
    # ``node``, or ``model`` for a package that ships weights under models/
    # and says how to run them in ``model`` (domain/model_block.py).
    kind: str = "node"
    model: ModelBlock | None = None
    # ``dataflowCategories`` at the top of the manifest: what a dataflow with
    # any node of this package, or that loads its model, shows on the
    # Projects rail (``domain/dataflow_categories.py``).
    dataflow_categories: dict[str, list[str]] | None = None
    # ``tools``: what the package defines for the agents on a dataflow that
    # uses it to call (``domain/tools.py``), in the manifest's order.
    tools: tuple[ToolManifest, ...] = ()
    # ``grammars``: the documents in words of its own that its nodes hold and
    # run (``domain/grammars.py``), by id.
    grammars: dict[str, GrammarManifest] = field(default_factory=dict)

    @property
    def dir_name(self) -> str:
        return f"{self.package_id}@{self.major}"

    def canonical_for(self, template_id: str) -> str:
        return f"{self.package_id}/{template_id}@{self.major}"


def package_manifest_from_dict(raw: object, *, manifest_path: Path, dir_name: str) -> PackageManifest:
    """Validate the supported subset of an already-read ``manifest.json`` object.

    ``manifest_path`` names the file in every refusal; ``dir_name`` is the
    on-disk ``<packageId>@<major>`` the manifest must agree with (the directory
    is authoritative for which package is being loaded). The read itself is
    :func:`~..repositories.manifests.load_package_manifest` (memo dev/143 B2:
    the file read left the domain).
    """
    if not isinstance(raw, dict):
        raise ManifestError(f"{manifest_path}: top-level must be an object")

    package_id = raw.get("id")
    if not isinstance(package_id, str) or not PACKAGE_DIR_RE.match(f"{package_id}@0"):
        raise ManifestError(f"{manifest_path}.id is missing or malformed")

    compatibility = raw.get("compatibility") or {}
    if not isinstance(compatibility, dict):
        raise ManifestError(f"{manifest_path}.compatibility must be an object")
    major = compatibility.get("major")
    if not isinstance(major, int) or major < 0:
        raise ManifestError(f"{manifest_path}.compatibility.major must be a non-negative int")

    expected_dir = f"{package_id}@{major}"
    if dir_name != expected_dir:
        raise ManifestError(
            f"directory name {dir_name!r} does not match "
            f"manifest id/major {expected_dir!r}"
        )
    # Belt-and-braces — also confirm the dir name still parses cleanly.
    PackageId.parse_dir(dir_name)

    version = raw.get("version")
    if not isinstance(version, str) or not version:
        raise ManifestError(f"{manifest_path}.version must be a non-empty string")
    if not VERSION_RE.match(version):
        raise ManifestError(
            f"{manifest_path}.version {version!r} must be semver: MAJOR.MINOR.PATCH, "
            f"optionally with -pre-release or +build"
        )

    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ManifestError(f"{manifest_path}.name must be a non-empty string")
    publisher = raw.get("publisher")
    if not isinstance(publisher, str):
        raise ManifestError(f"{manifest_path}.publisher must be a string")

    # A package of modules alone may define no node: the packages that name it
    # in ``dependencies.packages`` import its modules, and the loader, which
    # reads its folder, refuses one with no module either
    # (``repositories/manifests.py``). A model package's node is what runs its
    # model, so it defines at least one.
    templates_raw = raw.get("templates")
    if not isinstance(templates_raw, list) or (not templates_raw and raw.get("kind") == "model"):
        raise ManifestError(f"{manifest_path}.templates must be a non-empty list")
    templates = [
        TemplateManifest.from_json(t, where=f"{manifest_path}.templates[{i}]")
        for i, t in enumerate(templates_raw)
    ]

    deps = raw.get("dependencies") or {}
    if not isinstance(deps, dict):
        raise ManifestError(f"{manifest_path}.dependencies must be an object")
    python_deps = deps.get("python") or {}
    js_deps = deps.get("js") or {}
    package_deps = deps.get("packages") or {}
    for label, val in (("python", python_deps), ("js", js_deps), ("packages", package_deps)):
        if not isinstance(val, dict):
            raise ManifestError(f"{manifest_path}.dependencies.{label} must be an object")

    perms = raw.get("permissions") or []
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        raise ManifestError(f"{manifest_path}.permissions must be a list of strings")

    lineage = _parse_lineage(
        raw.get("lineage"),
        where_prefix=str(manifest_path),
        self_package_id=package_id,
        self_major=major,
    )

    read_only_raw = raw.get("readOnly")
    if read_only_raw is not None and not isinstance(read_only_raw, bool):
        raise ManifestError(f"{manifest_path}.readOnly must be a boolean")
    read_only = bool(read_only_raw)

    distribution = raw.get("distribution") or {}
    if not isinstance(distribution, dict):
        raise ManifestError(f"{manifest_path}.distribution must be an object")
    channel = normalize_distribution_channel(distribution.get("channel"))

    created_at_iso, created_at_ms = _parse_created_at_from_manifest(
        raw.get("createdAt"), where=f"{manifest_path}"
    )

    behavior_script_raw = raw.get("behaviorScript")
    if behavior_script_raw is not None and not isinstance(behavior_script_raw, str):
        raise ManifestError(f"{manifest_path}.behaviorScript must be a string when present")
    behavior_script = (
        behavior_script_raw.strip() if isinstance(behavior_script_raw, str) else None
    ) or None

    backend = _parse_backend(
        raw.get("backend"), where=str(manifest_path), permissions=list(perms)
    )
    # Cross-check (memo dev/91): a template's backendHandler must name a
    # declared handler — the mismatch cannot survive load, let alone build.
    declared_handlers = set(backend.handler_names) if backend else set()
    for t in templates:
        if t.backend_handler is None:
            continue
        if backend is None:
            raise ManifestError(
                f"{manifest_path}.templates[{t.template_id!r}].backendHandler "
                f"requires a top-level 'backend' declaration"
            )
        if t.backend_handler not in declared_handlers:
            raise ManifestError(
                f"{manifest_path}.templates[{t.template_id!r}].backendHandler "
                f"{t.backend_handler!r} is not declared in backend.handlers "
                f"({sorted(declared_handlers)})"
            )

    kind, model = _parse_kind_and_model(raw, where=str(manifest_path))
    _refuse_templates_curio_writes(templates, model, where=str(manifest_path))
    dataflow_categories = _parse_dataflow_categories(raw.get(DATAFLOW_CATEGORIES), where=str(manifest_path))
    try:
        tools = parse_tools(raw.get(TOOLS), templates=[t.template_id for t in templates])
        grammars = parse_grammars(raw.get(GRAMMARS))
    except (ToolsError, GrammarsError) as exc:
        raise ManifestError(f"{manifest_path}.{exc}") from exc
    templates = [
        _with_its_grammar(template, grammars, draws=behavior_script is not None,
                          where=f"{manifest_path}.templates[{template.template_id!r}]")
        for template in templates
    ]

    return PackageManifest(
        package_id=package_id,
        major=major,
        version=version,
        name=name,
        publisher=publisher,
        description=str(raw.get("description", "")),
        license=raw.get("license") if isinstance(raw.get("license"), str) else None,
        templates=templates,
        permissions=list(perms),
        python_deps=dict(python_deps),
        js_deps=dict(js_deps),
        package_deps=dict(package_deps),
        lineage=lineage,
        channel=channel,
        read_only=read_only,
        created_at_iso=created_at_iso,
        created_at_ms=created_at_ms,
        behavior_script=behavior_script,
        backend=backend,
        download_on_first_use=_parse_download_on_first_use(raw, model, kind, where=str(manifest_path)),
        kind=kind,
        model=model,
        dataflow_categories=dataflow_categories,
        tools=tools,
        grammars=grammars,
    )


def _with_its_grammar(
    template: TemplateManifest, grammars: dict[str, GrammarManifest], *, draws: bool, where: str,
) -> TemplateManifest:
    """*template* with the function its documents are given to, when its
    grammar is one of its package's *grammars*. Such a node runs as a Python
    code node does, so its template says so. In a package that brings
    grammars, a name that is neither Curio's nor one of theirs is refused, but
    where the package has an interface of its own (*draws*, its
    ``behaviorScript``), which may read it. In one that brings none, nothing
    reads the name."""
    if template.grammar_id is None or template.grammar_id in CURIOS_GRAMMARS:
        return template
    grammar = grammars.get(template.grammar_id)
    if grammar is None:
        if draws or not grammars:
            return template
        known = ", ".join((*CURIOS_GRAMMARS, *grammars))
        raise ManifestError(f"{where}.grammarId {template.grammar_id!r} is no grammar of Curio's and none of this "
                            f"package's {GRAMMARS}: it knows {known}")
    wanted = {"editor": "grammar", "behavior": "code", "engine": "python", "hasGrammar": True, "hasCode": False,
              "backendHandler": None}
    given = {"editor": template.editor, "behavior": template.behavior, "engine": template.engine,
             "hasGrammar": template.has_grammar, "hasCode": template.has_code, "backendHandler": template.backend_handler}
    for name, value in wanted.items():
        if given[name] != value:
            must = "be left out" if value is None else f"be {str(value).lower() if isinstance(value, bool) else value}"
            raise ManifestError(f"{where}.{name} must {must}: {grammar.run} takes the document of its nodes")
    return replace(template, document_run=grammar.run)


def _parse_kind_and_model(raw: dict, *, where: str) -> tuple[str, ModelBlock | None]:
    """``kind`` (``node`` when absent) and the ``model`` block a model
    package must declare and a node package may not."""
    kind = raw.get("kind", "node")
    if kind not in KINDS:
        raise ManifestError(f"{where}.kind must be one of {list(KINDS)}, got {kind!r}")
    block = raw.get("model")
    if kind == "node":
        if block is not None:
            raise ManifestError(
                f"{where}.model: only a model package (kind 'model') has a model block"
            )
        return kind, None
    if block is None:
        raise ManifestError(
            f"{where}: a model package declares its model in a 'model' block "
            "(type, runtime, entry under models/, license)"
        )
    try:
        return kind, parse_model_block(block)
    except ModelBlockError as exc:
        raise ManifestError(f"{where}.model: {exc}") from exc


def _refuse_templates_curio_writes(templates, model: ModelBlock | None, *, where: str) -> None:
    """A template that names no ``source`` opens with the cell Curio writes,
    an onnxruntime session on the model's ``.onnx`` file
    (``default_cells.run_skeleton``), whatever the model's type. A model on
    another runtime cannot open in it, so each of its templates names its
    ``source``: its node is the code its package ships."""
    if model is None or model.runtime == CELL_RUNTIME:
        return
    for template in templates:
        if not template.source:
            raise ManifestError(
                f"{where}.templates[{template.template_id!r}]: a {model.runtime} model's node runs the code its "
                "package ships: Curio's cell opens an .onnx file, so the template names its source "
                "(sources/<file>.py)"
            )


def _parse_download_on_first_use(raw: dict, model: ModelBlock | None, kind: str, *, where: str) -> tuple[str, ...]:
    """The optional ``downloadOnFirstUse`` (``domain/download_on_first_use.py``).
    Only a model package names one, and only paths under ``models/``: the
    weights a node's first ``curio_load_model`` downloads on a pip install. A
    package whose weights come from ``model.fetch`` names none: they are in
    neither git nor the pip package, and download from there."""
    field = f"{where}.{DOWNLOAD_ON_FIRST_USE}"
    try:
        paths = clean_download_on_first_use(raw.get(DOWNLOAD_ON_FIRST_USE), where=field)
    except DownloadOnFirstUseError as exc:
        raise ManifestError(str(exc)) from exc
    if paths and kind != "model":
        raise ManifestError(
            f"{field}: only a model package (kind 'model') names files to download on first use, "
            f"its weights under {MODELS_DIR}/"
        )
    if paths and model is not None and model.fetch is not None:
        raise ManifestError(
            f"{field}: a package whose weights come from model.fetch names none to download on first use"
        )
    for path in paths:
        if path.split("/")[0] != MODELS_DIR or "/" not in path:
            raise ManifestError(f"{field} names {path!r}: a model package names only its weights, under {MODELS_DIR}/")
    return paths


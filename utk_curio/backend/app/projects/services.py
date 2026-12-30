"""Business logic for project save / load / list / delete."""
from __future__ import annotations

import dataclasses
import logging
import math
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

from sqlalchemy.exc import OperationalError

from utk_curio.backend.extensions import database_not_written_now, db
from utk_curio.backend.app.collaboration import dataflow_docs, owner_calls
from utk_curio.backend.app.projects import concurrency
from utk_curio.backend.app.projects import repositories as repo
from utk_curio.backend.app.projects import scenarios
from utk_curio.backend.app.projects import storage
from utk_curio.backend.app.projects import visitor_copies
from utk_curio.backend.app.projects.shipped import shipped_dataflows
from utk_curio.backend.app.projects.schemas import (
    OWNER_CURIO,
    OWNER_YOU,
    OutputRef,
    ProjectCreate,
    ProjectDetail,
    ProjectSummary,
    ProjectUpdate,
    _slugify,
)
from utk_curio.backend.config import (
    CURIO_SHARED_GUEST_USERNAME,
)


class ProjectError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class RowNotWrittenNow(OperationalError):
    """SQLite refusing the write of a dataflow's row, its updated date, for
    no room or an input or output error (``extensions.database_not_written_now``),
    after the dataflow's list of its datasets is written
    (:func:`mutate_dataflow_datasets`): the list is written, the row is not.
    It is the error SQLAlchemy raised, with its statement, parameters and
    SQLite's error, so a caller that does not ask for it meets what it met
    before; the Data Catalog's add answers it with 503 in words
    (``mutations._row_written_now``)."""


def shipped_dataflow_paths() -> Dict[str, Path]:
    """Every dataflow Curio ships, by its key (``shipped.shipped_dataflows``),
    for a feature that reads the files themselves. Empty when this install
    has no shipped dataflows."""
    return {s.key: s.path for s in shipped_dataflows()}


# "Sink" nodes, which never produce a new dataset. A chart consumes a dataframe
# to render and passes its INPUT straight through as its output, so a computed
# dataset ref keyed on it is always a duplicate of the upstream producer's
# output (same file, different node id), pruned on save. A Data Export's output
# is the name of the file it wrote, which is no dataset either. A node is one
# when its template declares one of these behaviors, and a built-in node of a
# type no template declares a behavior for is one by its id.
_SINK_BEHAVIORS = frozenset({"vega", "simple-vis", "data-export"})
_SINK_NODE_TYPES = frozenset({
    "curio.builtin/vis-vega",
    "curio.builtin/vis-simple",
    "curio.builtin/data-export",
})


def _is_sink_node_type(node_type, packages=None) -> bool:
    """Whether a node of *node_type* is a sink, as the canvas's
    ``isNonProducingNodeType`` reads it: its template declares a chart's or a
    Data Export's behavior (``_SINK_BEHAVIORS``) or draws with the Vega-Lite grammar
    (``template_grammars``). A type whose template declares no behavior is a
    sink when it is in ``_SINK_NODE_TYPES``, tolerant of the versioned form
    palette-dragged nodes carry (``curio.builtin/vis-vega@1``) (#169).
    *packages* (a ``TemplateGrammars``) reads the manifests,
    ``TemplateGrammars.for_account()`` when None."""
    from utk_curio.backend.app.projects.template_grammars import (
        TemplateGrammars,
        declares_behavior,
        draws_with_vega_lite,
    )

    packages = packages or TemplateGrammars.for_account()
    return (declares_behavior(node_type, _SINK_BEHAVIORS, _SINK_NODE_TYPES, packages)
            or draws_with_vega_lite(node_type, packages))


def _ensure_dataflow_identity(spec: Optional[dict], name: Optional[str]) -> bool:
    """Fill in the dataflow identity fields a spec arrived without.

    ``dataflow.name`` / ``task`` / ``timestamp`` / ``provenance_id`` are required
    by ``docs/schemas/trill.v1.json`` and the canvas writer always emits all four,
    but ``write_spec`` persists whatever it is handed. A non-canvas client - a
    script, an agent, an e2e stub - could therefore save a spec that no longer
    describes itself, and a missing ``name`` is not cosmetic: TrillGenerator
    interpolates it into every provenance version key, which is where the
    ``undefined_1787609706100`` keys in older projects came from.

    Only absent fields are filled; a backfill never overwrites. Deriving the
    spec's name from elsewhere was #148, where seeding turned ``Vega-Lite
    chained transforms`` into ``Vega lite chained transforms`` (the seeder now
    names an example's row from its spec, ``_name_from_spec`` in
    projects/seed.py). Naming a new dataflow after the row it is made under is
    the create's own step (:func:`save_project`, through
    :func:`_sync_dataflow_name`). Returns True when anything changed.
    """
    if not isinstance(spec, dict):
        return False
    dataflow = spec.get("dataflow")
    if not isinstance(dataflow, dict):
        return False
    changed = False
    if not isinstance(dataflow.get("name"), str) and isinstance(name, str) and name:
        dataflow["name"] = name
        changed = True
    if not isinstance(dataflow.get("task"), str):
        dataflow["task"] = ""
        changed = True
    stamp = dataflow.get("timestamp")
    # ``not isinstance(stamp, bool)`` because Python counts True as an int while
    # JSON Schema does not, so a bool would survive here and still fail the schema.
    if not (isinstance(stamp, int) and not isinstance(stamp, bool)):
        # Epoch milliseconds, matching Date.now() in TrillGenerator. The server
        # stamping the save time is the same fact the client would have stamped.
        dataflow["timestamp"] = int(time.time() * 1000)
        changed = True
    if not isinstance(dataflow.get("provenance_id"), str):
        # The writer's own convention: provenance_id is a copy of the name.
        fallback = dataflow.get("name")
        if isinstance(fallback, str) and fallback:
            dataflow["provenance_id"] = fallback
            changed = True
    return changed


def _sync_dataflow_name(spec: Optional[dict], name: Optional[str]) -> bool:
    """Mirror an explicit rename into the spec's ``dataflow.name`` (#230).

    The project row's ``name`` and ``spec.dataflow.name`` are two copies of one
    fact: the Projects list renders the row, the canvas title renders the spec. A
    rename reaching only one of them leaves the app showing two different names
    for the same dataflow - whichever direction the rename came from. The canvas
    side was fixed in the client; this is the other direction, because a name-only
    PUT (what the Projects list's rename sends) never enters the spec block at all.

    Unlike :func:`_ensure_dataflow_identity` - a backfill that must never overwrite
    a spec's own name (#148) - this runs ONLY when the caller named the
    dataflow: a save that explicitly sent ``name``, i.e. actually asked for a
    rename, and a create (:func:`save_project`), which always names the row it
    makes, so a copy opens under its own name and not the one it was copied
    from.

    ``provenance_id`` is deliberately left alone: already-recorded provenance
    versions are keyed on the old name, and rewriting it here would orphan them.

    Returns True when the spec changed.
    """
    if not isinstance(spec, dict) or not isinstance(name, str) or not name:
        return False
    dataflow = spec.get("dataflow")
    if not isinstance(dataflow, dict):
        return False
    if dataflow.get("name") == name:
        return False
    dataflow["name"] = name
    return True


def _prune_sink_node_dataset_refs(spec: Optional[dict], user_key: Optional[str] = None) -> Optional[dict]:
    """Drop ``dataflow.datasets`` refs whose producer is a visualization/sink node,
    as the account of *user_key* holds its packages.

    Returns *spec* unchanged when there's nothing to prune; otherwise a new spec
    dict with the offending refs removed. Only the REF is removed — the
    account-store folder is kept (#174): account-level datasets are shared
    across dataflows and this runs on every save/ref write, so deleting here
    destroyed shared assets (``duplicate_project`` copies refs verbatim, so an
    inherited sink ref pointed at the ORIGINAL project's dir). Folder removal is
    exclusively ``delete_dataset``'s job; ``_auto_install_computed_outputs``
    prevents new sink dirs from being created in the first place.
    """
    if not isinstance(spec, dict):
        return spec
    dataflow = spec.get("dataflow")
    if not isinstance(dataflow, dict):
        return spec
    refs = dataflow.get("datasets")
    if not isinstance(refs, list) or not refs:
        return spec

    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    node_types: Dict[str, Optional[str]] = {}
    for node in dataflow.get("nodes") or []:
        if isinstance(node, dict) and node.get("id"):
            node_types[node["id"]] = node.get("type")

    packages = TemplateGrammars.for_account(user_key)
    kept: List[dict] = []
    pruned: List[dict] = []
    for ref in refs:
        producer = ref.get("producerNodeId") if isinstance(ref, dict) else None
        if producer and _is_sink_node_type(node_types.get(producer), packages):
            pruned.append(ref)
        else:
            kept.append(ref)

    if not pruned:
        return spec

    new_spec = dict(spec)
    new_spec["dataflow"] = {**dataflow, "datasets": kept}
    return new_spec


def _drop_live_output_refs(spec: Optional[dict]) -> None:
    """Drop the ``dataflow.datasets`` refs of a new dataflow's *spec* that name
    a live output: by its URI (``curio://outputs/<id>``), or by a ``path`` in
    the store's folder or an account's result. A create keeps the refs its
    client sent, and such a ref would read the output it names whichever
    account made it. Nothing in Curio writes one: a node's output joins a
    dataflow as a dataset of the account's Data Catalog."""
    from utk_curio.backend.app.common.safe_paths import is_within
    from utk_curio.sandbox.util import results

    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    refs = dataflow.get("datasets") if isinstance(dataflow, dict) else None
    if not isinstance(refs, list):
        return
    store = storage._shared_data_dir()

    def names_a_live_output(ref) -> bool:
        if not isinstance(ref, dict):
            return False
        if str(ref.get("uri") or "").startswith("curio://outputs/"):
            return True
        path = ref.get("path")
        if not isinstance(path, str) or not path:
            return False
        try:
            return is_within(Path(path), store) or results.session_of(Path(path).resolve()) is not None
        except (OSError, ValueError):  # no file to read either
            return True

    dataflow["datasets"] = [ref for ref in refs if not names_a_live_output(ref)]


def _is_shared_guest(user) -> bool:
    return bool(user and user.is_guest and user.username == CURIO_SHARED_GUEST_USERNAME)


def _user_dir_key(user) -> str:
    return storage._GUEST_KEY if _is_shared_guest(user) else str(user.id)


def _owner_user_dir_key(project) -> str:
    """Resolve the on-disk user key for a project's owner."""
    from utk_curio.backend.app.users.models import User as UserModel

    owner = db.session.get(UserModel, project.user_id)
    if owner and owner.is_guest and owner.username == CURIO_SHARED_GUEST_USERNAME:
        return storage._GUEST_KEY
    return str(project.user_id)


def _owner_named(user, project) -> Optional[str]:
    """Whose *project* is to *user*, as every answer names it
    (``ProjectSummary.owner``): ``curio``, one of the dataflows Curio ships
    (``capabilities.is_curio``), or ``you``. ``None`` for another account's."""
    from utk_curio.backend.app.users.capabilities import is_curio

    if is_curio(project.owner):
        return OWNER_CURIO
    return OWNER_YOU if user is not None and project.user_id == user.id else None


def _opened_as_own(user, project_id: str):
    """The row of the dataflow *project_id*, which *user* opens as their own:
    one they own, or, for a hosted guest, one every guest opens
    (``visitor_copies.every_guest_opens``), Curio's among them, whose changes
    go to a copy of the guest's. Not found for anyone else, an account that
    opens one of Curio's among them, which opens it by its link
    (:func:`load_shared_project`)."""
    from utk_curio.backend.app.projects.models import Project

    try:
        return repo.get_for_user(project_id, user.id)
    except repo.NotFoundError:
        project = db.session.get(Project, project_id) if visitor_copies.copies_for(user) else None
        if not visitor_copies.every_guest_opens(project):
            raise
        return project


#: What a guest who may not save is told, the words the page shows when its
#: File > Save or Save a copy is refused (``useWorkflowOperations.ts``).
GUEST_SAVE_REFUSAL = "Guest users cannot save projects"


def _assert_guest_can_save(user, *, cleanup: bool = False) -> None:
    """Refuse a guest's save: a hosted one's (``capabilities.is_hosted_guest``,
    the page's ``isHostedGuest``), and any guest's but the shared one. Without
    ``--deploy`` the shared guest is the one local user and saves.

    *cleanup* is a write Curio makes for another of the account's actions, a
    removed dataset's bindings cleared out of the dataflows that held it
    (``datasets/repositories/installed.py``). A hosted guest's account makes
    those as its dataset actions do: the rule refuses the saves a tab sends."""
    from utk_curio.backend.app.users.capabilities import is_hosted_guest

    if (user.is_guest and not _is_shared_guest(user)) or (is_hosted_guest(user) and not cleanup):
        raise ProjectError(GUEST_SAVE_REFUSAL, 403)


def _humanize_node_type(node_type: Optional[str]) -> Optional[str]:
    """Friendly fallback title from a node type slug, without its version, e.g.
    ``curio.builtin/autk-grammar@1`` → ``Autk Grammar``. Returns ``None`` when
    no type is available."""
    from utk_curio.backend.app.execution.node_names import humanize_node_type

    return humanize_node_type(node_type) or None


def _computed_output_title(
    ref: OutputRef, dataflow: Optional[dict], labels: Optional[dict] = None,
) -> Optional[str]:
    """Resolve the friendly title for a save-time computed output, never the raw
    generated filename:

      1. the producing node's client-resolved display label (``ref.node_name``);
      2. else the name the node's canvas header shows, by the canvas's own rule
         (``execution/node_names.py``): its title, else its template's
         label from *labels* (``node_names.template_labels``), else its type in
         words without the version (#775);
      3. ``None`` for a node the spec does not hold: the installer then derives
         a filename-based title, which the frontend renders as ``dirName`` via
         ``datasetDisplayTitle``.
    """
    from utk_curio.backend.app.execution.node_names import saved_node_label

    explicit = (getattr(ref, "node_name", None) or "").strip()
    if explicit:
        return explicit

    nodes = dataflow.get("nodes") if isinstance(dataflow, dict) else None
    for node in nodes or []:
        if not isinstance(node, dict) or node.get("id") != ref.node_id:
            continue
        return saved_node_label(node, labels) or None
    return None


def _labels_for_unnamed(user_key: str, project_id: str, refs) -> Optional[dict]:
    """The project's template labels when an output ref arrives without a
    ``node_name`` (anything but the canvas sends one), else ``None``. Read
    before the spec lock: the package store has a lock of its own."""
    from utk_curio.backend.app.execution.node_names import template_labels

    if all((getattr(ref, "node_name", None) or "").strip() for ref in refs or []):
        return None
    return template_labels(user_key, project_id)


def _computed_node_type(ref: OutputRef, dataflow: Optional[dict]) -> Optional[str]:
    """The producing node's type slug for lineage: the client-attached
    ``ref.node_type`` if present, else resolved from the spec node."""
    explicit = (getattr(ref, "node_type", None) or "").strip()
    if explicit:
        return explicit
    nodes = dataflow.get("nodes") if isinstance(dataflow, dict) else None
    for node in nodes or []:
        if isinstance(node, dict) and node.get("id") == ref.node_id:
            data = node.get("data") if isinstance(node.get("data"), dict) else {}
            return node.get("type") or data.get("nodeType")
    return None


#: What a save tells of an output it sent that it could not keep.
OUTPUT_NOT_FOUND = "output artifact not found at save time"


def _auto_install_computed_outputs(
    user_key: str,
    output_refs: List[OutputRef],
    spec: Optional[dict],
    failures: Optional[list] = None,
    *,
    dataflow_id: Optional[str] = None,
    dataflow_name: Optional[str] = None,
    labels: Optional[dict] = None,
    on_record: frozenset = frozenset(),
    readable: Optional[frozenset] = None,
    made_on: Optional[str] = None,
) -> Optional[dict]:
    """Save each newly computed output to the account-level user store as
    ``computed.<dataflowId>.<nodeId>@1/`` with its producer/upstream lineage,
    titled by :func:`_computed_output_title` (*labels* are the project's
    template labels, :func:`_labels_for_unnamed`).

    A node in *on_record* has the output it sends already on record
    (:func:`_on_record`), the one its dataset holds: that dataset is kept,
    retitled when its title or lineage changed
    (``installer.keep_recorded_output``), with no source to find again.

    Any other output is installed from the store, when it is in *readable*
    (:func:`_readable_sent_outputs`) or *readable* is None; one that is not
    fails as one that is gone does. *made_on* is the dataflow a Save a copy
    copies, whose runs made them (``bundle.install_node_output``).

    Computed outputs are account-level assets by default: this NO LONGER
    installs them into the project (no ``dataflow.datasets`` ref is written).
    Attaching one to a project is now an explicit user action (Data Catalog
    ``Install``). The spec is therefore returned unchanged — the return type is
    kept (``Optional[dict]``) for call-site compatibility.

    Errors for individual files are swallowed (and logged) so a single bad
    output never blocks the whole save. When *failures* is provided, each output
    that could NOT be saved appends ``{"node_id", "filename", "reason"}`` so the
    caller can surface the silently-skipped dataset to the client.
    """
    if not output_refs or not spec:
        return spec

    def _record_failure(node_id, filename, reason):
        if failures is not None:
            failures.append({"node_id": node_id, "filename": filename, "reason": reason})

    # Defensive: both call sites pass the project id, but persisting without it
    # would mint legacy un-namespaced ``computed.<node>`` dirs (#166).
    if not dataflow_id:
        for ref in output_refs:
            _record_failure(
                ref.node_id, ref.filename,
                "computed persistence requires a dataflow id",
            )
        return spec

    from utk_curio.backend.app.datasets.install.bundle import install_node_output
    from utk_curio.backend.app.datasets.install.installer import keep_recorded_output
    from utk_curio.backend.app.datasets.application.export import resolve_upstream_inputs
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    if not isinstance(dataflow, dict):
        return spec

    node_types: Dict[str, Optional[str]] = {
        node["id"]: node.get("type")
        for node in dataflow.get("nodes") or []
        if isinstance(node, dict) and node.get("id")
    }
    packages = TemplateGrammars.for_account(user_key)

    for ref in output_refs:
        filename = ref.filename
        node_id = ref.node_id
        data_type = getattr(ref, "data_type", None)

        # Sink/visualization nodes pass their input through — persisting their
        # output would create a duplicate of the upstream producer's dataset
        # that the ref prune then has to clean up. Never create it (#174).
        if _is_sink_node_type(node_types.get(node_id), packages):
            continue

        # A node that LOADS an installed dataset (a Data Catalog palette node)
        # already has a durable source: the dataset it reads. Its output ref is
        # kept, so a reload restores it through ``_installed_file_for_node``,
        # but installing it would mint a second copy of a file the account
        # already holds, titled after this node. Keep the ref, skip the copy.
        if storage.installed_dataset_file_for_node(user_key, spec, node_id, dataflow_id) is not None:
            continue

        try:
            title = _computed_output_title(ref, dataflow, labels)
            node_type = _computed_node_type(ref, dataflow)
            upstream_inputs = resolve_upstream_inputs(spec, node_id)
            result = keep_recorded_output(
                user_key,
                node_id=node_id,
                dataflow_id=dataflow_id,
                title=title,
                node_type=node_type,
                dataflow_name=dataflow_name,
                upstream_inputs=upstream_inputs,
            ) if node_id in on_record else None
            if result is None and (readable is None or filename in readable):
                result = install_node_output(
                    user_key,
                    node_id=node_id,
                    path_ref=filename,
                    data_type=data_type,
                    node_name=title,
                    dataflow_id=dataflow_id,
                    made_on=made_on,
                    node_type=node_type,
                    dataflow_name=dataflow_name,
                    upstream_inputs=upstream_inputs,
                )
        except Exception as exc:  # noqa: BLE001 – best-effort; don't block save
            # Swallowed so one bad output never blocks the whole save, but log it
            # AND record it so a silently-dropped dataset is surfaced to the user
            # instead of invisible.
            logger.exception(
                "Save of computed output failed for node %s (file %r); "
                "this dataset will not be persisted",
                node_id,
                filename,
            )
            _record_failure(node_id, filename, str(exc) or "install failed")
            continue
        if result is None:
            # The producing node ran, but its output artifact wasn't found in
            # shared storage at save time (or the bundle was empty) — the most
            # common "Run All didn't generate all datasets" cause. Surface it.
            _record_failure(node_id, filename, OUTPUT_NOT_FOUND)
            continue

        # Saved to the account store only. Intentionally NO project-ref write:
        # the dataset lives in the user's Data Catalog and is installed into a
        # project only by an explicit user action.

    return spec


def _readable_sent_outputs(user, refs, sign_in: Optional[str], copied: Optional[str] = None) -> Optional[frozenset]:
    """The outputs among *refs* the saving account may read, for a save a
    request sent: *sign_in* is its caller's. The request names them, so only
    what the account reads anyway is installed (``runs/kept.readable_by``),
    and, for a Save a copy, a result of the dataflow *copied*, which whoever
    opens it reads (``kept.dataflow_entry``). None, any output, for a save
    the backend makes itself.

    Asked before the save takes its spec lock or writes its row, since it
    waits on the sandbox."""
    if sign_in is None or not refs:
        return None
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept

    names = {str(ref.filename) for ref in refs if ref.filename}
    readable = kept.readable_by(getattr(user, "id", None), sign_in, names)
    project = db.session.get(Project, copied) if copied else None
    if project is not None:
        member = kept.reader_of(user, project)
        readable |= {name for name in names - readable if kept.dataflow_entry(project.id, name, member) is not None}
    return frozenset(readable)


def _extract_graph_preview(spec: Optional[dict], lookup) -> Optional[dict]:
    """The plain-box graph a project's thumbnail draws: each node's id, type,
    the ``category`` its template declares (None for a type no manifest
    holds), position and size, and each edge's ends.

    *lookup* (``categories.ManifestLookup``) reads the manifests: the
    account's copies and the catalog's, as the project's tags are read.
    """
    from utk_curio.backend.app.projects.categories import template_categories

    if not spec:
        return None
    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    if not dataflow:
        return None
    raw_nodes = dataflow.get("nodes") or []
    raw_edges = dataflow.get("edges") or []
    categories = template_categories(spec, lookup)
    nodes = [
        {
            "id": n.get("id", ""),
            "type": n.get("type", ""),
            "category": categories.get(n["type"]) if isinstance(n.get("type"), str) else None,
            "x": n.get("x", 0),
            "y": n.get("y", 0),
            "w": n.get("width"),
            "h": n.get("height"),
        }
        for n in raw_nodes
        if isinstance(n, dict)
    ]
    edges = [
        {"source": e.get("source", ""), "target": e.get("target", "")}
        for e in raw_edges
        if isinstance(e, dict)
    ]
    return {"nodes": nodes, "edges": edges}


def _categories(user, project_id: str, spec, *, sources=None, lookup=None) -> dict:
    """``categories`` for one project: its source, which only one Curio ships
    has, and what its spec says.

    *sources* and *lookup* let a listing compute the shipped-id map and read
    each package and dataset manifest once for every row. The lookup reads
    the account's copies of the manifests and the catalog's; with no user,
    the catalog's alone.
    """
    from utk_curio.backend.app.projects.categories import ManifestLookup, categories_for
    from utk_curio.backend.app.projects.seed import shipped_sources

    if sources is None:
        sources = shipped_sources()
    if lookup is None:
        lookup = ManifestLookup(_user_dir_key(user) if user is not None else None)
    return categories_for(spec, sources.get(project_id), lookup)


def _normalize_spec_categories(spec) -> None:
    """Clean ``dataflow.categories`` in place; an empty one is dropped."""
    from utk_curio.backend.app.projects.categories import normalize_hand

    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    if not isinstance(dataflow, dict) or "categories" not in dataflow:
        return
    hand = normalize_hand(dataflow["categories"])
    if hand:
        dataflow["categories"] = hand
    else:
        del dataflow["categories"]


def _carry_hand_categories(new_spec, old_spec) -> None:
    """A spec written without ``dataflow.categories`` keeps the on-disk ones.

    Five writers emit specs (see ``docs/schemas/trill.v1.json``) and only the
    canvas knows this field, so an agent's graph edit must not clear what the
    user set. A spec that carries the key is authoritative: the canvas always
    writes it, and an empty one clears them.
    """
    new_df = new_spec.get("dataflow") if isinstance(new_spec, dict) else None
    old_df = old_spec.get("dataflow") if isinstance(old_spec, dict) else None
    if not isinstance(new_df, dict) or not isinstance(old_df, dict):
        return
    if "categories" not in new_df and "categories" in old_df:
        new_df["categories"] = old_df["categories"]


def _carry_auto_run(new_spec, old_spec) -> None:
    """A spec written without ``dataflow.autoRun`` (#845) keeps the on-disk
    value, as the categories are kept: only the canvas writes it."""
    new_df = new_spec.get("dataflow") if isinstance(new_spec, dict) else None
    old_df = old_spec.get("dataflow") if isinstance(old_spec, dict) else None
    if not isinstance(new_df, dict) or not isinstance(old_df, dict):
        return
    if "autoRun" not in new_df and "autoRun" in old_df:
        new_df["autoRun"] = old_df["autoRun"]


def _spec_written_at(p):
    """When the dataflow *p*'s ``spec.trill.json`` was last written, as a
    Unix time, read where its storage keeps it: its owner's folder of the
    row's id (``storage.project_dir``), as every reader and writer of the spec
    finds it. ``None`` when there is no such file."""
    try:
        return (storage.project_dir(_owner_user_dir_key(p), str(p.id)) / storage.SPEC_FILE).stat().st_mtime
    except (OSError, TypeError, ValueError, AttributeError):
        return None


def updated_at_of(p) -> str:
    """When the dataflow *p* last changed: its row's time, or the last write
    of its spec when that is later, or its open doc's last change when the
    spec does not have it yet. A change reaches the spec through the
    dataflow's doc, which writes no row and writes the spec a moment later,
    and an open writes no spec unless the spec is behind its doc. Given in the
    row's own form."""
    stamp = getattr(p, "updated_at", None)
    written = _spec_written_at(p)
    unwritten = dataflow_docs.unwritten_change_at(str(getattr(p, "id", "")))
    if unwritten is not None and (written is None or unwritten > written):
        written = unwritten
    if written is not None:
        at = datetime.fromtimestamp(written, tz=timezone.utc)
        if stamp is not None and stamp.tzinfo is None:
            at = at.replace(tzinfo=None)
        if stamp is None or at > stamp:
            stamp = at
    return stamp.isoformat() if stamp else ""


def _last_opened(p, owner: Optional[str]) -> Optional[str]:
    """When whoever asks last opened the dataflow *p*: its row's, which its
    owner's opens write. ``None`` for one of Curio's (*owner*), whose own
    account's opens are no one's who asks."""
    return p.last_opened_at.isoformat() if p.last_opened_at and owner != OWNER_CURIO else None


def _to_summary(
    p, graph_preview=None, spec_revision=None, owner=OWNER_YOU, categories=None, scenario_list=None,
) -> ProjectSummary:
    """*spec_revision* keeps one meaning for the field across the API (memo
    dev/124): how many times the spec has been written, background writes
    included. ``None`` falls back to the column. *owner* says whose it is to
    whoever asks (:func:`_owner_named`)."""
    return ProjectSummary(
        id=p.id,
        name=p.name,
        slug=p.slug,
        description=p.description,
        thumbnail_accent=p.thumbnail_accent or "peach",
        spec_revision=spec_revision if spec_revision is not None else p.spec_revision,
        last_opened_at=_last_opened(p, owner),
        created_at=p.created_at.isoformat() if p.created_at else "",
        updated_at=updated_at_of(p),
        graph_preview=graph_preview,
        owner=owner,
        categories=categories or {},
        scenarios=scenario_list or [],
    )


def _to_detail(
    p, spec=None, outputs=None, dataset_install_warnings=None, spec_revision=None,
    categories=None, files_not_copied=None, owner=OWNER_YOU,
) -> ProjectDetail:
    """*spec_revision* is the project's write counter (memo dev/124) — the
    number a client holds as its basis, which counts every write rather than
    only client saves. ``None`` falls back to the database column, for a
    caller that has no user key to read the counter with. *files_not_copied*
    says which files could not be copied and why: a copy's outputs, or a
    dataset an open or a create copies into the store. *owner* says whose it
    is to whoever asks (:func:`_owner_named`)."""
    return ProjectDetail(
        id=p.id,
        name=p.name,
        slug=p.slug,
        description=p.description,
        thumbnail_accent=p.thumbnail_accent or "peach",
        spec_revision=spec_revision if spec_revision is not None else p.spec_revision,
        last_opened_at=_last_opened(p, owner),
        created_at=p.created_at.isoformat() if p.created_at else "",
        updated_at=updated_at_of(p),
        owner=owner,
        folder_path=p.folder_path,
        spec=spec,
        outputs=outputs or [],
        dataset_install_warnings=dataset_install_warnings or [],
        categories=categories or {},
        scenarios=scenarios.scenario_summaries(spec),
        files_not_copied=files_not_copied,
    )


def _said_together(words) -> Optional[str]:
    """One answer's ``files_not_copied`` from the words of each copy that
    could not be made: each said once, in order, or ``None`` when every
    copy was made."""
    said: List[str] = []
    for each in words:
        if each and each not in said:
            said.append(each)
    return " ".join(said) or None


def _output_ref_dict(ref: OutputRef) -> dict:
    entry = {"node_id": ref.node_id, "filename": ref.filename}
    if ref.data_type:
        entry["data_type"] = ref.data_type
    if ref.stale:
        entry["stale"] = True
    return entry


def _output_refs_from_manifest(manifest: Optional[dict]) -> List[OutputRef]:
    if not manifest:
        return []
    return [
        OutputRef(
            node_id=o["node_id"],
            filename=o["filename"],
            data_type=o.get("data_type"),
        )
        for o in manifest.get("outputs", [])
    ]


def _persisted_output_refs(
    user_key: str,
    project_id: str,
    output_refs: List[OutputRef],
    spec: Optional[dict],
) -> List[OutputRef]:
    """Filter *output_refs* to those a reload can durably restore, logging drops.

    Thin wrapper over :func:`storage.persisted_output_refs` that logs every
    dropped ref. A drop means an output the client sent was not durably
    persisted (auto-install failed/returned None, or its dataset was pruned as a
    sink-node duplicate). We omit it from the manifest so the manifest never
    claims an output that would silently vanish on reload, and log it loudly so
    the dropped dataset is diagnosable instead of invisible (issue #144).
    """
    persisted = storage.persisted_output_refs(user_key, project_id, output_refs, spec=spec)
    if len(persisted) != len(output_refs):
        kept = {(r.node_id, r.filename) for r in persisted}
        for ref in output_refs:
            if (ref.node_id, ref.filename) not in kept:
                logger.warning(
                    "Output %r from node %s was not durably persisted (no "
                    "installed dataset or legacy copy); omitting it from the "
                    "project manifest so it isn't recorded as a phantom that "
                    "vanishes on reload.",
                    ref.filename,
                    ref.node_id,
                )
    return persisted


#: An artifact id, and a node's parquet output, begin with the sandbox's clock
#: in milliseconds (``sandbox/util/parsers.py::_make_id``).
_ARTIFACT_TIME_RE = re.compile(r"^(\d{13})_[0-9a-f]{8}(?:[._]|$)")


def _produced_at(filename: str) -> str:
    """When an output was made, as the server knows it: the artifact id's own
    timestamp, else now. Never the browser's clock."""
    match = _ARTIFACT_TIME_RE.match(filename or "")
    if match:
        moment = datetime.fromtimestamp(int(match.group(1)) / 1000, tz=timezone.utc)
    else:
        moment = datetime.now(timezone.utc)
    return moment.isoformat(timespec="milliseconds")


def _is_newer(stamp: Optional[str], than: Optional[str]) -> bool:
    """Whether *stamp* is later than *than*; a missing stamp is the oldest."""
    if not stamp:
        return False
    if not than:
        return True
    try:
        return datetime.fromisoformat(stamp) > datetime.fromisoformat(than)
    except ValueError:
        return False


def _manifest_entries(manifest: Optional[dict]) -> Dict[str, dict]:
    return {
        o["node_id"]: o
        for o in (manifest or {}).get("outputs", [])
        if isinstance(o, dict) and o.get("node_id") and o.get("filename")
    }


def _kept_when_unsent(
    before: Optional[dict], after: Optional[dict], user_key: Optional[str] = None,
) -> Callable[[str], bool]:
    """Which recorded outputs a save keeps when it does not name them, as the
    account of *user_key* holds its packages.

    A save names the outputs its canvas holds, while a run on the server
    records each output as it makes it: the save that ends a run, or one from
    a tab that never saw the run, can leave out an output the run has just
    recorded. That output stays while its node is in the saved dataflow
    (*after*) with the code it had before the save (*before*), and while the
    node's output is one the dataflow records
    (``save_policy.records_output_on_save``: its Save toggle, or a pinned tile
    or a scenario reading it). The output of a node the save deletes, edits or
    turns Save off for goes.
    """
    from utk_curio.backend.app.execution.runtime_journal import normalized_code_sha256
    from utk_curio.backend.app.execution.save_policy import (
        records_output_on_save,
        saved_source_node_ids,
    )
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    def nodes(spec: Optional[dict]) -> Dict[str, dict]:
        dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
        listed = dataflow.get("nodes") if isinstance(dataflow, dict) else None
        return {n["id"]: n for n in listed or [] if isinstance(n, dict) and n.get("id")}

    def code(node: dict) -> str:
        return normalized_code_sha256(str(node.get("content") or ""))

    now, then = nodes(after), nodes(before)
    packages = TemplateGrammars.for_account(user_key)
    sources = saved_source_node_ids(after, packages)

    def kept(node_id: str) -> bool:
        node, earlier = now.get(node_id), then.get(node_id)
        if node is None or earlier is None or code(node) != code(earlier):
            return False
        return records_output_on_save(node, None, sources, packages)

    return kept


def _on_record(refs: List[OutputRef], manifest: Optional[dict]) -> frozenset:
    """The nodes among *refs* whose output the manifest already records under
    the same name: the output their computed dataset holds
    (``_auto_install_computed_outputs`` keeps it)."""
    entries = _manifest_entries(manifest)
    return frozenset(
        ref.node_id for ref in refs
        if (entries.get(ref.node_id) or {}).get("filename") == ref.filename
    )


def _last_ran(user, project, refs) -> Dict[str, str]:
    """When a run of *project*'s owner or of an editor last made each output
    *refs* name, or reused it, by its name (``KeptStepOutput.used_at``). A run
    that goes back to a setting gets the output made with it before, whose
    artifact is older than an output recorded since. One that no such run
    keeps is not in it, and a dashboard viewer's run dates none. Asked before
    a save takes its spec lock, as :func:`_readable_sent_outputs` is."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.service import _iso

    member = kept.reader_of(user, project)
    entries = {ref.filename: kept.dataflow_entry(project.id, ref.filename, member) for ref in refs or ()}
    return {name: _iso(entry.used_at) for name, entry in entries.items() if entry is not None}


def _merge_outputs(
    incoming: List[OutputRef],
    manifest: Optional[dict],
    *,
    keep_unsent: Callable[[str], bool],
    last_ran: Dict[str, str],
) -> tuple[List[OutputRef], List[OutputRef], Dict[str, Optional[str]]]:
    """Merge *incoming* output refs into the manifest's, node by node.

    For a node in both, the newer output wins by ``produced_at``, so a tab that
    never saw a run on the server cannot put back the older output it holds.
    An output is as new as the last run that made it or reused it (*last_ran*,
    :func:`_last_ran`), one on record too, or, when no run keeps it, as its
    artifact (:func:`_produced_at`). Returns the merged refs, the incoming refs that won
    (the only ones to install, so an older output never overwrites a newer
    installed copy), and each node's ``produced_at``. The manifest's output for
    a node *incoming* does not name stays when *keep_unsent* says so for that
    node: every one when a run records one node, and those
    :func:`_kept_when_unsent` keeps when a save names the outputs its canvas
    holds.
    """
    existing = _manifest_entries(manifest)
    merged: List[OutputRef] = []
    to_install: List[OutputRef] = []
    stamps: Dict[str, Optional[str]] = {}
    sent = set()
    for ref in incoming:
        sent.add(ref.node_id)
        prior = existing.get(ref.node_id)
        recorded = prior.get("produced_at") if prior is not None else None
        stamp = last_ran.get(ref.filename)
        if prior is not None and prior["filename"] == ref.filename:
            stamp = stamp if _is_newer(stamp, recorded) else recorded
        else:
            stamp = stamp or _produced_at(ref.filename)
            if _is_newer(recorded, stamp):
                merged.append(OutputRef(
                    node_id=ref.node_id, filename=prior["filename"],
                    data_type=prior.get("data_type"),
                ))
                stamps[ref.node_id] = recorded
                continue
        merged.append(ref)
        to_install.append(ref)
        stamps[ref.node_id] = stamp
    for node_id, prior in existing.items():
        if node_id in sent or not keep_unsent(node_id):
            continue
        merged.append(OutputRef(
            node_id=node_id, filename=prior["filename"],
            data_type=prior.get("data_type"),
        ))
        stamps[node_id] = prior.get("produced_at")
    return merged, to_install, stamps


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------

def _seed_dataset_defaults(user, ukey: str, project_id: str, spec: dict) -> tuple[dict, list[str]]:
    """Install the user's "in all projects" datasets into a brand-new project.

    The dataset half of "adds it to all your projects, present and future". The
    present half is an eager walk at the moment the user adds the dataset
    (``CatalogMutations.install_dataset_to_defaults``); this is the future half,
    and the only thing that puts a defaulted dataset into a project created
    afterwards - loading an existing project never consults defaults.

    Best-effort by design. A default can go stale (the dataset was deleted from
    the account, a computed output's producer node is gone), and a stale entry
    must degrade to "that dataset is missing from the new project", never to
    "the project could not be created".

    Returns the spec to carry forward: re-read from disk when anything was
    installed, since the installer writes refs through its own repository;
    and the words of each dataset whose files could not be copied, which the
    create's answer says (``files_not_copied``), as a copy's does.

    Each install is made by the backend process that owns the new dataflow
    (``collaboration/owner_calls.py``), which the create's need not be.
    """
    from utk_curio.backend.app.datasets import defaults as dataset_defaults
    from utk_curio.backend.app.datasets.install import carry

    try:
        wanted = dataset_defaults.load_dataset_defaults(ukey)
    except Exception:  # noqa: BLE001 - a bad defaults file is not fatal
        return spec, []
    if not wanted:
        return spec, []

    from utk_curio.backend.app.datasets.application import owner_operations as dataset_operations

    installed_any = False
    not_copied: List[str] = []
    for dataset_id in sorted(wanted):
        try:
            owner_calls.run(dataset_operations.install, ukey, project_id, user_id=user.id, dataset_id=dataset_id)
            installed_any = True
        except Exception as exc:  # noqa: BLE001
            words = carry.not_copied_words(exc)
            if words:
                not_copied.append(words)
            logger.warning(
                "seed dataset default %s into project %s failed: %s",
                dataset_id, project_id, exc,
            )
    if not installed_any:
        return spec, not_copied
    return storage.read_spec(ukey, project_id) or spec, not_copied


def seed_default_agents(user) -> None:
    """Add the agents Curio adds to every account that *user*'s account does
    not have yet, in its imports and in every dataflow it has
    (``agents.service.seed_default_agents``). Never raises."""
    from utk_curio.backend.app.agents.service import seed_default_agents as seed_agents

    seed_agents(_user_dir_key(user), user)


def agents_for_new_dataflows(user) -> list:
    """The agents a dataflow *user*'s account makes starts with: its imports
    with their closures, the agents Curio adds by default among them, which
    are added to the account first (``agents.service.agents_for_new_dataflows``).
    Adding those takes the spec lock of every dataflow the account has, so a
    caller asks before it holds any lock or uncommitted write (#909).
    Best-effort: a dataflow is never refused for its agents."""
    try:
        from utk_curio.backend.app.agents.service import agents_for_new_dataflows as agents_for

        return agents_for(_user_dir_key(user), user=user)
    except Exception:  # noqa: BLE001 - never block a dataflow on its agents
        logger.warning("The agents of a new dataflow could not be read", exc_info=True)
        return []


def seed_spec_with_agents(spec, agents: list):
    """*spec*, a dataflow not written yet, with *agents*
    (:func:`agents_for_new_dataflows`) in its lockfile beside those it lists,
    so it is made with them in its first write
    (``agents.service.seed_spec_with_imported_agents``)."""
    from utk_curio.backend.app.agents.service import seed_spec_with_imported_agents

    return seed_spec_with_imported_agents(spec, agents)


def _saved_outputs_to_copy(data: ProjectCreate) -> tuple:
    """``(the copied dataflow's id and its owner's key, {node id: output
    name})``: the outputs the dataflow *data* copies (``copy_of``) saved,
    which *data* sends for the same nodes of its spec; ``(None, {})`` when it
    copies none, or one that is gone.

    Anyone who may open a dataflow may read its saved outputs, as
    :func:`load_shared_project` hands them to any caller, so it may be any
    account's. A name it did not save for that node is not one of them: it is
    installed as any save installs a name, if its caller may read it. Which
    outputs are copied is settled again under the copied dataflow's spec lock
    (:func:`_copy_saved_outputs`)."""
    if not data.copy_of or not data.outputs:
        return None, {}
    from utk_curio.backend.app.projects.models import Project

    project = db.session.get(Project, data.copy_of)
    if project is None:
        return None, {}
    owner_key = _owner_user_dir_key(project)
    # Read before any spec lock, which would make a folder for a project that
    # has none.
    if storage.read_spec(owner_key, project.id) is None:
        return None, {}
    saved = {
        entry["node_id"]: entry["filename"]
        for entry in (storage.read_manifest(owner_key, project.id) or {}).get("outputs") or []
        if isinstance(entry, dict) and entry.get("node_id") and entry.get("filename")
    }
    dataflow = data.spec.get("dataflow") if isinstance(data.spec, dict) else None
    nodes = {
        node.get("id") for node in (dataflow.get("nodes") if isinstance(dataflow, dict) else None) or []
        if isinstance(node, dict)
    }
    to_copy = {
        ref.node_id: ref.filename for ref in data.outputs
        if ref.node_id in nodes and saved.get(ref.node_id) == ref.filename
    }
    return ((project.id, owner_key) if to_copy else None), to_copy


def _history_to_copy(user, data: ProjectCreate) -> Optional[tuple]:
    """``(owner's key, dataflow id)`` of the dataflow *data* copies (``copy_of``,
    Save a copy), when *user* may read its history: its owner, or an editor
    the owner invited. A watcher's copy starts its own."""
    if not data.copy_of:
        return None
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project

    project = db.session.get(Project, data.copy_of)
    if project is None or access.room_role(user, project) not in access.EDIT_ROLES:
        return None
    return _owner_user_dir_key(project), project.id


def _new_dataflow_spec(ukey: str, data: ProjectCreate, agents: list) -> None:
    """*data*'s spec as a new dataflow is made with, set in place, with
    *agents* (:func:`agents_for_new_dataflows`, asked before anything is
    written): an account's create and a hosted guest's alike
    (:func:`save_project`)."""
    from utk_curio.backend.app.packages.service import seed_spec_with_defaults

    # New project: merge per-user defaults into the spec's lockfile so the
    # package palette starts populated. Caller can override by passing a
    # spec that already declares packages.
    data.spec = seed_spec_with_defaults(ukey, data.spec)
    # And the account's agents beside any the spec lists, so its agents palette
    # starts populated too, in the same first write.
    data.spec = seed_spec_with_agents(data.spec, agents)
    # A spec that does not name itself is a spec the canvas reloads with an
    # undefined workflow name; fill what the client left out (never overwrite).
    _ensure_dataflow_identity(data.spec, data.name)
    # Then the dataflow takes the name its row is made under, before its doc
    # is built from it. The canvas titles a dataflow with the spec's name and
    # the Projects page lists the row's, so a create whose spec names another
    # (Duplicate's "X (copy)", Save a copy, a notebook named after its file)
    # opened under the name it was copied from until a save renamed it.
    _sync_dataflow_name(data.spec, data.name)
    _normalize_spec_categories(data.spec)
    scenarios.normalize_spec_scenarios(data.spec)
    _drop_live_output_refs(data.spec)


def _visitors_create(user, data: ProjectCreate, *, sign_in: Optional[str], history_from) -> Optional[str]:
    """The sign-in of the hosted guest whose create *data* is File > New: a
    dataflow of its own, which copies no dataflow (``copy_of``) and carries
    no history (*history_from*). ``None`` for anyone else, for Save a copy
    and Duplicate, which are saves a hosted guest may not make, and with no
    sign-in."""
    if not visitor_copies.copies_for(user) or data.copy_of or history_from is not None:
        return None
    return sign_in or visitor_copies.current_sign_in()


def _create_for_visitor(user, data: ProjectCreate, sign_in: str) -> ProjectDetail:
    """A hosted guest's File > New: a dataflow of its own, kept until the
    server starts again (``visitor_copies.new_dataflow``), made from *data*
    as an account's create makes one, with the account's packages and
    agents in its first write, and answered as a create is. It has no row,
    so only its guest's gallery lists it. The outputs the create sends are
    not installed, and the account's default datasets are not added: the
    guests' store and its Data Catalog are every guest's."""
    from utk_curio.backend.app.packages.service import ensure_user_packages_initialized

    ukey = _user_dir_key(user)
    ensure_user_packages_initialized(ukey)
    # Asked before anything is written, as an account's create asks: adding
    # the defaults takes the spec lock of each dataflow the account has (#909).
    agents = agents_for_new_dataflows(user)
    _new_dataflow_spec(ukey, data, agents)
    own = visitor_copies.new_dataflow(user, data.spec, sign_in=sign_in)
    if own is None:
        raise ProjectError(GUEST_SAVE_REFUSAL, 403)
    return _kept_detail(user, own, sign_in=sign_in)


def _kept_row(user, own: str, *, sign_in: Optional[str] = None):
    """``(row, spec)``: the hosted guest's own new dataflow *own* as a
    dataflow's row reads (``visitor_copies.new_row``), and its spec as a
    canvas opens it. ``None`` for anything else."""
    row = visitor_copies.own_new(user, own, sign_in=sign_in)
    spec = visitor_copies.spec_of(own) if row is not None else None
    if spec is None:
        return None
    return visitor_copies.new_row(row, spec), spec


def _kept_summary(user, row, spec, *, sources=None, lookup=None) -> ProjectSummary:
    """A hosted guest's own new dataflow, *row* with its spec *spec*
    (:func:`_kept_row`), as the gallery lists a dataflow, marked as kept for
    the visit."""
    import dataclasses

    from utk_curio.backend.app.projects.categories import ManifestLookup

    ukey = _user_dir_key(user)
    summary = _to_summary(
        row, graph_preview=_extract_graph_preview(spec, lookup or ManifestLookup(ukey)),
        spec_revision=storage.spec_revision(ukey, row.id),
        categories=_categories(user, row.id, spec, sources=sources, lookup=lookup),
        scenario_list=scenarios.scenario_summaries(spec),
    )
    return dataclasses.replace(summary, kept_for_visit=True)


def _kept_detail(user, own: str, *, sign_in: Optional[str] = None, outputs=None) -> ProjectDetail:
    """The hosted guest's own new dataflow *own* as a load, a create and a
    PUT answer with a dataflow, marked as kept for the visit, with
    *outputs*. Another visitor's, or none, is not found."""
    import dataclasses

    found = _kept_row(user, own, sign_in=sign_in)
    if found is None:
        raise repo.NotFoundError(f"Project {own} not found")
    row, spec = found
    detail = _to_detail(
        row, spec=spec, outputs=outputs,
        spec_revision=storage.spec_revision(_user_dir_key(user), own),
        categories=_categories(user, own, spec),
    )
    return dataclasses.replace(detail, kept_for_visit=True)


def _kept_summaries(user, *, sources=None, lookup=None) -> List[ProjectSummary]:
    """The hosted guest's own new dataflows, newest first, as the gallery
    lists them (``visitor_copies.new_dataflows``). None for anyone else."""
    summaries = []
    for own in visitor_copies.new_dataflows(user):
        found = _kept_row(user, own)
        if found is not None:
            summaries.append(_kept_summary(user, *found, sources=sources, lookup=lookup))
    return summaries


def save_project(user, data: ProjectCreate, *, sign_in: Optional[str] = None,
                 history_from: Optional[tuple] = None, guests=None) -> ProjectDetail:
    """Create a dataflow from *data*. *sign_in*: the caller's, for a save a
    request sent (:func:`_readable_sent_outputs`). *guests*: the hosted
    guest's own copy of the dataflow *data* copies that *data* holds
    (``visitor_copies.Copy``), whose datasets and results come in place of
    that one's (:func:`keep_guest_copy`).

    A node whose output is the one the dataflow *data* copies saved gets that
    saved output, copied from its owner's Data Catalog
    (:func:`_saved_outputs_to_copy`, :func:`_copy_saved_outputs`); any other
    output, a result the copied dataflow shows among them, whoever ran it, is
    installed as a save installs one. Before the saved outputs come the
    packages and the datasets the copied one lists
    (:func:`_bring_what_it_lists`), and after them a record of each result it
    shows *user*, and of each *data* names that their own page computed
    (:func:`_bring_results`).

    The new dataflow keeps the history it carries, imported when its doc
    first opens, or, copying a dataflow whose history *user* may read
    (*history_from*, ``(owner's key, dataflow id)``, or the one Save a copy
    names), that dataflow's history (``history.copy_history``).

    A hosted guest's create is its File > New, a dataflow of its own with
    no row (:func:`_create_for_visitor`); its Save a copy and Duplicate are
    refused, as its other saves are (:func:`_assert_guest_can_save`)."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.packages.service import ensure_user_packages_initialized

    # A hosted guest's File > New is a dataflow of its own, kept for its visit.
    visitor = _visitors_create(user, data, sign_in=sign_in, history_from=history_from)
    if visitor is not None:
        return _create_for_visitor(user, data, visitor)
    _assert_guest_can_save(user)
    history_from = history_from or _history_to_copy(user, data)
    copied_from, to_copy = _saved_outputs_to_copy(data)
    sent = [ref for ref in data.outputs if to_copy.get(ref.node_id) != ref.filename]
    readable = _readable_sent_outputs(user, sent, sign_in, copied=data.copy_of)

    ukey = _user_dir_key(user)
    # First-time real users have no per-user package store yet; seed builtin
    # so the new dataflow's palette isn't empty.
    ensure_user_packages_initialized(ukey)
    # And the agents it is made with: the account's, the ones every account
    # has by default among them. Asked before this request writes anything:
    # adding those defaults installs them into each dataflow the account has,
    # under that dataflow's spec lock, which no thread may wait for holding an
    # uncommitted write (#909).
    agents = agents_for_new_dataflows(user)

    project = repo.upsert_project(
        user_id=user.id,
        name=data.name,
        folder_path="",
        description=data.description,
        thumbnail_accent=data.thumbnail_accent,
    )
    project_id = project.id
    # The folder its dataflow is written to, which the row's own id names. No
    # save rewrites the row after its create, so the create writes it right.
    project.folder_path = str(storage.project_dir(ukey, project_id))

    _new_dataflow_spec(ukey, data, agents)

    actor = dataflow_docs.person(ukey, "create")
    created = dataflow_docs.create(ukey, project_id, data.spec, actor)
    if history_from is not None:
        # Before anything below opens the copy's doc, whose first open would
        # give it points of its own.
        history.copy_history(history_from[0], history_from[1], ukey, project_id)
    # The new row is committed once its spec is on disk (a listing drops a row
    # without one), and before anything below asks for a spec lock: seeding
    # the account's default datasets installs them under one, and no thread
    # may wait for it holding an uncommitted write (#909, ``spec_write_lock``).
    db.session.commit()
    output_refs = sent
    install_warnings: list = []
    effective_spec = _auto_install_computed_outputs(
        ukey, output_refs, data.spec, install_warnings,
        dataflow_id=project_id, dataflow_name=data.name,
        labels=_labels_for_unnamed(ukey, project_id, output_refs),
        readable=readable, made_on=data.copy_of,
    ) or data.spec
    # Drop dataset refs keyed on visualization/sink nodes (passthrough duplicates).
    effective_spec = _prune_sink_node_dataset_refs(effective_spec, ukey)
    if effective_spec is not data.spec:
        # The history the create put on record is not written twice. Written
        # by the backend process that owns the new dataflow, which a create
        # made where the request landed need not be.
        owner_calls.run(
            _write_created, ukey, project_id, spec=_without_history(effective_spec), created=dict(created),
            actor=dataclasses.asdict(actor),
        )
    # The dataset twin of `seed_spec_with_defaults` above: ids the user put in
    # "all projects" are installed into this brand-new project. Done HERE, after
    # the spec is on disk, and by calling the ordinary install path rather than
    # by writing refs directly - the ref shape has three variants and a
    # materialization step behind it, and a second copy of that would drift from
    # the real install within a release. Best-effort: a stale default must never
    # stop a project from being created.
    effective_spec, defaults_not_copied = _seed_dataset_defaults(user, ukey, project_id, effective_spec)
    # The answer carries the spec as it is on disk.
    effective_spec = storage.read_spec(ukey, project_id) or effective_spec

    # Record only outputs the reload path can restore from a durable source
    # (installed dataset / legacy copy). Writing the raw client list would let a
    # swallowed install error leave a phantom that vanishes on reload (#144).
    persisted_refs = _persisted_output_refs(ukey, project_id, output_refs, effective_spec)
    storage.write_manifest(ukey, project_id, project.spec_revision, persisted_refs,
        name=data.name,
        description=data.description,
        thumbnail_accent=data.thumbnail_accent or "peach",
        produced_at={ref.node_id: _produced_at(ref.filename) for ref in persisted_refs},
    )

    db.session.commit()
    # Copied once the new dataflow is committed: a copy waits for the copied
    # dataflow's spec lock, and none is waited for holding a write (#909).
    copied: List[OutputRef] = []
    not_copied: list = [*defaults_not_copied]
    if data.copy_of:
        not_copied += _bring_what_it_lists(ukey, data.copy_of, project_id, guests=guests)
    if copied_from is not None:
        from utk_curio.backend.app.datasets.install.carry import FilesNotCopied

        source_id, source_key = copied_from
        reason = OUTPUT_NOT_FOUND
        try:
            copied = _copy_saved_outputs(
                source_key, source_id, target_key=ukey, target_id=project_id, target_name=data.name, only=to_copy,
            )
        except FilesNotCopied as refused:
            # The files the outputs need could not be copied: no output came,
            # and the copy's answer says why once, for the toast it shows.
            reason = str(refused)
            not_copied.append(reason)
        except Exception:  # noqa: BLE001 - as an install, a copy never blocks the create
            logger.exception("The saved outputs of %s could not be copied into %s", source_id, project_id)
        brought = {ref.node_id for ref in copied}
        install_warnings.extend(
            {"node_id": node_id, "filename": filename, "reason": reason}
            for node_id, filename in to_copy.items() if node_id not in brought
        )
    if data.copy_of:
        not_copied += _bring_results(
            user, data.copy_of, project_id, persisted_refs + copied, sent={ref.node_id for ref in persisted_refs},
            tab=data.results, sign_in=sign_in, guests=guests,
        )
    return _to_detail(project, spec=effective_spec, outputs=persisted_refs + copied,
                      dataset_install_warnings=install_warnings,
                      spec_revision=storage.spec_revision(ukey, project_id),
                      categories=_categories(user, project_id, effective_spec),
                      files_not_copied=_said_together(not_copied))


@owner_calls.operation("projects.write-created")
def _write_created(ukey: str, project_id: str, *, spec: dict, created: dict, actor: dict) -> None:
    """The write a create follows with (:func:`save_project`): *spec* over
    *created*, the dataflow as the create wrote it, by *actor*. The
    operation ``projects.write-created``, which the new dataflow's owner makes
    when the create was made in another backend process
    (``collaboration/owner_calls.py``)."""
    dataflow_docs.put(
        ukey, project_id, spec, over=dataflow_docs.Live(created, user_key=ukey, project_id=project_id),
        actor=dataflow_docs.Actor(**actor),
    )


def _project_to_save(user, project_id: str, *, cleanup: bool = False):
    """The project *user* may save, or the refusal a save gets: a guest who
    may not save is refused (403, :func:`_assert_guest_can_save`, with its
    *cleanup*), and a project is saved by its owner alone (``NotFoundError``
    for anyone else, its editors included)."""
    _assert_guest_can_save(user, cleanup=cleanup)
    return repo.get_for_user(project_id, user.id)


def may_save(user, project_id: str) -> bool:
    """Whether *user* may save *project_id*, by the gate :func:`update_project`
    applies first. Yes or no, and nothing about the project besides: a
    dashboard page served with its data asks it before it offers the layout
    controls, whose Save layout is that save."""
    try:
        _project_to_save(user, project_id)
    except (ProjectError, repo.NotFoundError):
        return False
    return True


def _carry_history(ukey: str, project_id: str, data: ProjectUpdate, spec) -> None:
    """Take the earlier history's sections out of a save, out of its spec
    (*spec*, which is *data*'s) and its ``history``: the dataflow's history is
    its points (``collaboration/history.py``). Before the dataflow has points,
    what the save carries goes on record (``storage.write_history``) for its
    doc's first open to import; once it has them, the sections are not read."""
    from utk_curio.backend.app.collaboration import history

    carried: dict = {}
    if data.spec is not None and isinstance(spec, dict):
        for key in storage.HISTORY_KEYS:
            if key in spec:
                carried[key] = spec.pop(key)
    if data.history is not None:
        carried.update(data.history)
    if not carried:
        return
    if history.has_points(ukey, project_id):
        logger.info("dataflow %s: a save carried history sections its points already hold; they are not read",
                    project_id)
        return
    storage.write_history(ukey, project_id, carried)


def update_project(
    user, project_id: str, data: ProjectUpdate, *, sign_in: Optional[str] = None,
    cleanup: bool = False,
) -> ProjectDetail:
    """Save *data* over *project_id*. *sign_in*: the caller's, for a save a
    request sent (:func:`_readable_sent_outputs`). *cleanup*: a write for
    another of the account's actions, not a save (:func:`_assert_guest_can_save`)."""
    project = _project_to_save(user, project_id, cleanup=cleanup)
    ukey = _user_dir_key(user)
    readable = _readable_sent_outputs(user, data.outputs, sign_in)
    if data.spec is None:
        # A save that sends no dataflow (a tab bound to the dataflow's doc
        # saves its outputs, the Projects page a name): the doc's changes are
        # written first, so the save answers with the dataflow as it is.
        dataflow_docs.flush(project_id)

    # Serialize the spec read-modify-write so a concurrent dataset mutation
    # (replace_dataflow_datasets) or Run All can't clobber freshly-installed
    # refs. Read existing_spec INSIDE the lock so we merge/preserve against
    # the dataflow as it is now (its doc's over the file). The project row is
    # written inside it too, and only once the outputs are installed: the
    # lock comes before any database write (#909, see ``spec_write_lock``).
    install_warnings: list = []
    labels = _labels_for_unnamed(ukey, project_id, data.outputs) if data.outputs is not None else None
    last_ran = _last_ran(user, project, data.outputs)
    actor = dataflow_docs.person(ukey, "save")
    with storage.spec_write_lock(ukey, project_id):
        existing_spec = dataflow_docs.live(ukey, project_id)
        effective_spec = data.spec if data.spec is not None else existing_spec
        # The history is the server's (``collaboration/history.py``). What a
        # save still carries of the earlier history's sections goes on record
        # for the dataflow's first open to import, before this save opens its
        # doc; once the dataflow has its points, it is theirs and is not read.
        _carry_history(ukey, project_id, data, effective_spec)
        spec_dirty = False
        backfilled: set[str] = set()
        # The canvas save (TrillGenerator) does not serialize the backend-owned
        # agent sections, so carry dataflow.agents / agentAttachments forward
        # from the on-disk spec — otherwise a client save wipes installed agents
        # and attachments. No-op on an outputs-only update (effective is existing).
        if data.spec is not None:
            # A save may not delete what the client never saw (memo dev/124).
            # This is where the canvas's whole-spec PUT meets whatever the
            # backend wrote since the client loaded — an agent apply, a Solve
            # wave, an install — and the check runs on the bytes the write
            # would replace, under the lock that performs it.
            try:
                concurrency.assert_save_keeps_server_work(
                    existing_spec or {}, effective_spec or {},
                    base_revision=data.base_revision,
                    current_revision=storage.spec_revision(ukey, project_id),
                )
            except concurrency.SaveWouldLoseWork as refusal:
                raise ProjectError(str(refusal), 409) from refusal
            from utk_curio.backend.app.agents.repositories.project_agents import preserve_agent_state
            from utk_curio.backend.app.agents.application.attachments import prune_orphaned_attachments
            from utk_curio.backend.app.agents.repositories.sessions import delete_sessions_of
            from utk_curio.backend.app.datasets.application.ref_ownership import (
                preserve_dataset_refs,
            )
            preserve_agent_state(effective_spec, existing_spec)
            # ``dataflow.packages`` is backend-owned on update too (memo
            # dev/101): the client's mirror of the lockfile could overwrite
            # what a promotion or the drawer had just written. The on-disk
            # effective lockfile (backfill included) is what survives.
            from utk_curio.backend.app.packages.application.store_reads import _installed_majors_by_pkg
            from utk_curio.backend.app.packages.service import backfilled_packages, preserve_project_packages
            majors = _installed_majors_by_pkg(ukey)
            preserve_project_packages(effective_spec, existing_spec, majors)
            # A lockfile that names no package reads as the packages of the
            # dataflow's nodes, an invited editor's node's among them, and the
            # save names them in it as it read: no one's choice of them, so
            # the save puts none of them on the owner's record of what the
            # dataflow uses (``collaboration/owner_uses.py``).
            backfilled = backfilled_packages(existing_spec, majors)
            # ``dataflow.datasets`` is backend-owned on update (dev/81 Fix 2):
            # the on-disk section overwrites whatever the client sent, so a
            # stale client mirror can neither resurrect an uninstalled ref nor
            # drop a fresh install. (The client-sent section still seeds
            # ``create()`` — Save a copy / trill import.)
            preserve_dataset_refs(effective_spec, existing_spec)
            _carry_hand_categories(effective_spec, existing_spec)
            _normalize_spec_categories(effective_spec)
            _carry_auto_run(effective_spec, existing_spec)
            scenarios.carry_scenarios(effective_spec, existing_spec)
            scenarios.normalize_spec_scenarios(effective_spec)
            # Same identity backfill as on create: an update may be the first
            # time a spec written elsewhere reaches disk.
            if _ensure_dataflow_identity(effective_spec, data.name or project.name):
                spec_dirty = True
            # Drop attachments whose target node/edge was deleted on the canvas
            # (the carried-forward list is pruned against the new node set).
            pruned = prune_orphaned_attachments(effective_spec)
            if pruned:
                spec_dirty = True
                # A transcript lives exactly as long as its attachment.
                delete_sessions_of(ukey, project_id, pruned)
        # Read under the lock: a run on the server records outputs under it too.
        existing_manifest = storage.read_manifest(ukey, project_id)
        if data.outputs is not None:
            # A node's newer output already on record (a run on the server
            # while this tab was open) wins over the one sent, and only the
            # winners are installed. One on record that the save leaves out
            # stays unless the save deleted its node, changed its code or
            # turned its Save off.
            output_refs, refs_to_install, produced_at = _merge_outputs(
                list(data.outputs), existing_manifest,
                keep_unsent=_kept_when_unsent(existing_spec, effective_spec, ukey), last_ran=last_ran,
            )
            # Install into users/<user>/datasets/ and register lean refs in the spec.
            updated_spec = _auto_install_computed_outputs(
                ukey, refs_to_install, effective_spec, install_warnings,
                dataflow_id=project_id, dataflow_name=(data.name or project.name),
                labels=labels, on_record=_on_record(refs_to_install, existing_manifest),
                readable=readable,
            )
            if updated_spec is not None and updated_spec is not effective_spec:
                effective_spec = updated_spec
                spec_dirty = True
        else:
            output_refs = _output_refs_from_manifest(existing_manifest)
            produced_at = {
                node_id: entry.get("produced_at")
                for node_id, entry in _manifest_entries(existing_manifest).items()
            }

        # NOTE: dataset refs are created ONLY by an explicit install through the
        # dataset endpoints; on a client save the carry-forward above
        # (``preserve_dataset_refs``) is the sole way refs survive. It cannot
        # resurrect an uninstalled ref, because uninstall removes the ref from
        # the very on-disk section being carried. The old
        # ``_preserve_persisted_computed_refs`` step re-added refs whenever the
        # account-store dir existed, which — now that uninstall keeps that dir —
        # would resurrect an explicitly uninstalled ref. It is intentionally gone.

        # Prune dataset refs keyed on visualization/sink nodes — their output is a
        # passthrough of their input, so the ref just duplicates the upstream
        # producer's dataset. Runs AFTER preserve so carried-forward stale refs
        # are cleaned too; may dirty the spec even on an outputs-only update.
        pruned_spec = _prune_sink_node_dataset_refs(effective_spec, ukey)
        if pruned_spec is not effective_spec:
            effective_spec = pruned_spec
            # A save of the history alone writes no spec: the doc holds it.
            spec_dirty = spec_dirty or data.history is None

        # The row just before the spec is written, so its write transaction
        # stays short: it bumps ``spec_revision`` and holds SQLite's write lock
        # until the commit below.
        project = repo.upsert_project(
            user_id=user.id,
            name=data.name or project.name,
            folder_path=str(storage.project_dir(ukey, project_id)),
            description=data.description if data.description is not None else project.description,
            thumbnail_accent=data.thumbnail_accent or project.thumbnail_accent,
            project_id=project_id,
        )

        # A rename renames the dataflow, not just the DB row (#230): the canvas
        # title reads ``spec.dataflow.name``. Deliberately OUTSIDE the
        # ``data.spec is not None`` block, so a name-only PUT - what the Projects
        # list's rename sends - reaches the spec too. ``project.name`` rather than
        # ``data.name`` so the spec matches what the row actually holds.
        if data.name and _sync_dataflow_name(effective_spec, project.name):
            spec_dirty = True

        # A categories-only PUT - the Projects page's "Edit categories" -
        # writes into the on-disk spec, under the same lock as any save.
        if data.categories is not None:
            dataflow = (
                effective_spec.get("dataflow") if isinstance(effective_spec, dict) else None
            )
            if isinstance(dataflow, dict):
                dataflow["categories"] = data.categories
                _normalize_spec_categories(effective_spec)
                spec_dirty = True

        if data.spec is not None or spec_dirty:
            # The whole-dataflow PUT, the one write that is not a writer's
            # change: its transaction makes the doc match the PUT, from the
            # dataflow read above, after the loss rule.
            dataflow_docs.put(ukey, project_id, effective_spec, over=existing_spec, actor=actor,
                              backfilled=backfilled)

        # Record only outputs the reload path can restore from a durable source so a
        # swallowed install error can't leave a phantom manifest entry (#144).
        # Still under the lock, so a run recording an output cannot land between
        # the read above and this write.
        persisted_refs = _persisted_output_refs(ukey, project_id, output_refs, effective_spec)
        storage.write_manifest(ukey, project_id, project.spec_revision, persisted_refs,
            name=project.name,
            description=project.description,
            thumbnail_accent=project.thumbnail_accent or "peach",
            produced_at=produced_at,
        )
        # A save answers with the dataflow as it is, without the history, as a
        # load serves it.
        answered = _without_history(effective_spec if data.spec is not None else storage.read_spec(ukey, project_id))

    db.session.commit()
    return _to_detail(project, spec=answered, outputs=persisted_refs,
                      dataset_install_warnings=install_warnings,
                      spec_revision=storage.spec_revision(ukey, project_id),
                      categories=_categories(user, project_id, answered))


def record_node_outputs(
    user, project_id: str, outputs: List[OutputRef], warnings: Optional[list] = None,
    *, sign_in: Optional[str] = None, canvas: bool = False,
) -> List[OutputRef]:
    """Record outputs, without a save: those a run on the server produced,
    node by node, or those a canvas holds (*canvas*), which its tab sends after
    a run, a pin or a scenario, since no tab saves the dataflow.

    Each output is installed in the account's Data Catalog and replaces its
    node's entry in the manifest. A newer output already on record for a node
    is kept (:func:`_merge_outputs`). After a run's record
    every other node's entry stays; after a canvas's, one stays while its node
    is in the dataflow and its output is one the dataflow records
    (:func:`_kept_when_unsent`). Nothing else is written:
    not the dataflow, and not the project's revision. *sign_in*: the caller's,
    for outputs a request names, so one another account's run made is not
    installed (:func:`_readable_sent_outputs`). Returns the refs the manifest
    now records; an output that could not be installed is added to
    *warnings*, as a save's ``dataset_install_warnings`` lists it.
    """
    _assert_guest_can_save(user)
    project = repo.get_for_user(project_id, user.id)
    ukey = _user_dir_key(user)
    install_warnings: list = warnings if warnings is not None else []
    labels = _labels_for_unnamed(ukey, project_id, outputs)
    readable = _readable_sent_outputs(user, outputs, sign_in)
    last_ran = _last_ran(user, project, outputs)
    with storage.spec_write_lock(ukey, project_id):
        # The dataflow as it is now, its open doc's over the file.
        spec = dataflow_docs.live(ukey, project_id)
        manifest = storage.read_manifest(ukey, project_id)
        output_refs, refs_to_install, produced_at = _merge_outputs(
            list(outputs), manifest,
            keep_unsent=_kept_when_unsent(spec, spec, ukey) if canvas else (lambda _node_id: True),
            last_ran=last_ran,
        )
        _auto_install_computed_outputs(
            ukey, refs_to_install, spec, install_warnings,
            dataflow_id=project_id, dataflow_name=project.name, labels=labels,
            on_record=_on_record(refs_to_install, manifest), readable=readable,
        )
        persisted_refs = _persisted_output_refs(ukey, project_id, output_refs, spec)
        storage.write_manifest(ukey, project_id, project.spec_revision, persisted_refs,
            name=project.name,
            description=project.description,
            thumbnail_accent=project.thumbnail_accent or "peach",
            produced_at=produced_at,
        )
    return persisted_refs


#: A tile's place and size on the dashboard page, as a node holds them, each
#: pair written whole (the schema's ``dependentRequired``).
_TILE_FIELDS = (("dashboardX", "dashboardY"), ("dashboardWidth", "dashboardHeight"))


def _tile_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def invalid_tile_pair(tile: dict) -> Optional[tuple]:
    """The first pair of a tile's place and size (``dashboardX`` and
    ``dashboardY``, ``dashboardWidth`` and ``dashboardHeight``) that *tile*
    gives in part, or not as two numbers; None when each pair is given whole
    or not at all. Save layout and the View Analyst's dashboard.write both
    ask it."""
    for pair in _TILE_FIELDS:
        given = [name for name in pair if name in tile]
        if given and (len(given) < len(pair) or not all(_tile_number(tile[name]) for name in pair)):
            return pair
    return None


def save_dashboard_layout(user, project_id: str, tiles) -> dict:
    """The dashboard's Save layout: where each tile sits and how large it is,
    written into the dataflow's doc as the owner's change, and nothing else.

    *tiles* maps a node id to its tile's ``dashboardX`` and ``dashboardY``,
    and ``dashboardWidth`` and ``dashboardHeight``, each pair given whole or
    not at all. A node the dataflow no longer holds is left out. The values a
    viewer tried on the page never reach the dataflow, nor does anything else
    the page holds. Saved by the dataflow's owner alone, as a save is."""
    if not isinstance(tiles, dict):
        raise ProjectError("'tiles' must map node ids to their places", 400)
    for node_id, tile in tiles.items():
        if not isinstance(node_id, str) or not isinstance(tile, dict):
            raise ProjectError("'tiles' must map node ids to their places", 400)
        pair = invalid_tile_pair(tile)
        if pair is not None:
            raise ProjectError(f"a tile's {' and '.join(pair)} are two numbers, given together", 400)
    _project_to_save(user, project_id)
    ukey = _user_dir_key(user)
    with dataflow_docs.writing(ukey, project_id, dataflow_docs.person(ukey, "layout")) as spec:
        nodes = ((spec or {}).get("dataflow") or {}).get("nodes") or []
        for node in nodes:
            tile = tiles.get(node.get("id")) if isinstance(node, dict) else None
            if not tile:
                continue
            for pair in _TILE_FIELDS:
                if pair[0] in tile:
                    for name in pair:
                        node[name] = tile[name]
    if spec is None:
        raise ProjectError("Project not found", 404)
    return {"saved": True}


def forget_saved_output(user, project_id: str, node_id: str) -> bool:
    """Drop *node_id*'s saved output from the manifest of *user*'s dataflow
    *project_id*, and forget what the runs of that node kept
    (``runs/kept.forget_node``): deleting the output's dataset from the Data
    Catalog deletes the dataflow's result, so the node opens with none until it
    runs again. Whether the manifest named one; a dataflow *user* does not own
    is left as it is."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept

    project = db.session.get(Project, project_id)
    if project is None or project.user_id != getattr(user, "id", None):
        return False
    ukey = _user_dir_key(user)
    with storage.spec_write_lock(ukey, project_id):
        dropped = storage.drop_outputs(ukey, project_id, [node_id])
    # After the spec lock: a thread holding a database write may not wait for
    # it (#909).
    kept.forget_node(project_id, node_id)
    return dropped


def mutate_dataflow_datasets(user, project_id: str, mutate, *, cleanup: bool = False) -> Optional[dict]:
    """The dataset endpoints' writer for ``spec.dataflow.datasets`` (dev/81/82).

    Atomic read-modify-write: *mutate* receives the current refs under the
    per-project spec lock and returns the list to persist (``None`` = no
    change, nothing written). Bumps the project row's timestamp exactly like
    :func:`update_project` — but only when something actually changed — so
    install/uninstall/publish keep affecting "Recent" ordering without no-op
    mutations churning it. Deliberately NOT a round-trip through
    :func:`update_project`: that path carries the on-disk section forward on
    every client save, which would immediately undo the very refs being
    written here. Skips the manifest rewrite — the manifest carries
    outputs/name/description only. Returns the resulting spec, or ``None``
    when the project has no spec on disk. The row is written after the
    list: where SQLite refuses it for no room or an input or output error,
    the list stays written and :class:`RowNotWrittenNow` is raised.

    A hosted guest's change is made to their own copy of the dataflow
    (``visitor_copies.py``), made on this first write, and writes no row: the
    dataflow and its row stay as every other guest opens them, and nothing is
    written where the copy cannot be made. *cleanup* is
    a write for another of the account's actions, a deleted dataset's refs
    cleared out of every dataflow that held it, which writes the dataflow
    itself, as :func:`update_project`'s *cleanup* does. The guest's agents
    name their copy by its id (the Dataset Finder's Apply): that write is the
    copy's, by the request's sign-in alone.
    """
    ukey = _user_dir_key(user)
    if visitor_copies.own_copy_source(user, project_id) is not None:
        mutated = storage.mutate_dataflow_datasets(ukey, project_id, mutate)
        return mutated[0] if mutated is not None else None
    project = repo.get_for_user(project_id, user.id) if cleanup else _opened_as_own(user, project_id)
    if not cleanup and visitor_copies.copies_for(user):
        own = visitor_copies.own_copy(user, project, make=True)
        mutated = storage.mutate_dataflow_datasets(ukey, own.id, mutate) if own is not None else None
        return mutated[0] if mutated is not None else None
    result = storage.mutate_dataflow_datasets(ukey, project_id, mutate)
    if result is None:
        return None
    spec, changed = result
    if changed:
        try:
            repo.upsert_project(
                user_id=user.id,
                name=project.name,
                folder_path=str(storage.project_dir(ukey, project_id)),
                description=project.description,
                thumbnail_accent=project.thumbnail_accent,
                project_id=project_id,
            )
            db.session.commit()
        except OperationalError as exc:
            if database_not_written_now(exc) is None:
                raise
            # The list is written and the row is not: the row's write is
            # rolled back, and the caller is told which write it was.
            db.session.rollback()
            raise RowNotWrittenNow(exc.statement, exc.params, exc.orig) from exc
    return spec


def replace_dataflow_datasets(user, project_id: str, refs: list) -> Optional[dict]:
    """Whole-list variant of :func:`mutate_dataflow_datasets` (dev/81 Fix 2)."""
    return mutate_dataflow_datasets(user, project_id, lambda _current: refs)


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------

def _without_history(spec):
    """*spec* as a load serves it: without the history sections. The history
    is the server's, which the Provenance drawer reads from its own routes
    (:func:`project_history`), for the owner and the editors alone."""
    if not isinstance(spec, dict):
        return spec
    return {key: value for key, value in spec.items() if key not in storage.HISTORY_KEYS}


def _with_effective_packages(spec, ukey: str, project_id: str):
    """Serve the backend's EFFECTIVE lockfile in ``dataflow.packages`` (memo dev/101).

    The frontend seeds its palette/registry mirror from the raw list it loads,
    while every backend reader goes through ``get_project_lockfile`` (backfill
    included). Two readers of one file gave two answers — a palette showing
    zero packages while the drawer showed one. Normalising on read gives the
    client the list the backend acts on. Only a list that is already present
    is rewritten: a spec without the key stays without it, and a failure to
    compute the lockfile degrades to the raw list — a load never 500s here.
    """
    dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
    if not isinstance(dataflow, dict) or not isinstance(dataflow.get("packages"), list):
        return spec
    from utk_curio.backend.app.packages.service import (
        PackageServiceError,
        get_project_lockfile,
    )

    try:
        effective = sorted(get_project_lockfile(ukey, project_id))
    except PackageServiceError:
        return spec
    if effective != dataflow["packages"]:
        dataflow["packages"] = effective
    return spec


def _saved_outputs(
    ukey: str, project_id: str,
) -> tuple[Optional[dict], List[OutputRef], List[OutputRef]]:
    """The spec, the saved outputs a reader can read in place
    (``storage.readable_saved_outputs``), and those the manifest lists that
    have no file left, all read under the project's spec lock. Nothing is
    copied: every reader reads a saved output from its owner's store
    (``storage.saved_output_file``).

    A save writes the spec, the manifest and each new output it installs under
    that lock. A load that read the manifest without the lock could meet a
    save halfway, the spec of one and the outputs of another (#941). The lock
    comes before any database write (#909), and nothing here writes to the
    database. The spec is the dataflow as it is now, its open doc's over the
    file (``dataflow_docs.read``), never a file a second behind the doc.
    """
    with storage.spec_write_lock(ukey, project_id):
        spec = dataflow_docs.read(ukey, project_id)
        listed = _output_refs_from_manifest(storage.read_manifest(ukey, project_id))
        readable = storage.readable_saved_outputs(ukey, project_id, listed, spec=spec)
    missing = [ref for ref in listed if ref not in readable]
    return spec, readable, missing


def _left_with(user, project, ukey: str, spec, readable: list, *, kept_on: Optional[str] = None) -> list:
    """The outputs *project* opens with on the canvas of *user*, None for no
    one signed in: each node a run ran showing its last result, whoever ran
    it, one something changed since marked so (``runs/reopen.py``, which
    *kept_on* names a hosted guest's copy to), else *readable*, its saved
    outputs."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.reopen import last_results

    try:
        return last_results(
            project.owner, ukey, project.id, spec, readable, member=kept.reader_of(user, project), kept_on=kept_on,
            stale=True,
        )
    except Exception:  # noqa: BLE001 - a dataflow always opens, with its saved outputs at least
        logger.exception("could not find the kept results of dataflow %s", project.id)
        return readable


def load_project(user, project_id: str, *, last_results: bool = False) -> dict:
    """The owner's dataflow, its spec and the outputs it opens with: its saved
    outputs, or, with *last_results*, each node's last result
    (:func:`_left_with`). A hosted guest opens a dataflow every guest opens,
    Curio's, as their own (:func:`_opened_as_own`): once they have a copy of it
    (``visitor_copies.py``), that copy, with the results their plays kept on
    it. They open their own new dataflow too (:func:`_load_kept`); another
    visitor's is not found.

    ``copy_id`` is, for a hosted guest on a dataflow every guest opens, the id
    of the guest's own copy of it, made or not yet, which nothing here makes
    (``visitor_copies.own_copy_id``): the id the guest's canvas names in its
    requests and its room's socket from then on, and the guest's dashboard in
    its requests, so they reach the process the copy belongs to. ``None`` for
    anyone else and for a new dataflow.

    ``owner`` is ``curio`` for one of Curio's, and left out for any other."""
    from utk_curio.backend.app.datasets.seed import (
        ensure_dataflow_datasets_installed,
    )
    from utk_curio.backend.app.packages.service import ensure_user_packages_initialized

    if visitor_copies.own_new(user, project_id) is not None:
        return _load_kept(user, project_id, last_results=last_results)
    project = _opened_as_own(user, project_id)

    # The dataflow and its saved outputs are its owner's, and what the reader
    # needs beside them is in the reader's store: one and the same, but for a
    # hosted guest on one of Curio's.
    ukey, reader_key = _owner_user_dir_key(project), _user_dir_key(user)
    # Defense in depth: a user who has projects from before the builtin-seed
    # fix still needs builtin in their store to render the palette.
    ensure_user_packages_initialized(reader_key)
    # Same argument for datasets: a user opening a copy of an example needs the
    # datasets its ``dataflow.datasets`` refs name copied into their own store,
    # or the Data palette renders dirName-titled placeholders instead of real
    # rows. Scoped to this spec's refs, so opening a project never copies data it
    # does not use.
    # Before the outputs are restored: one a node reads from such a dataset is
    # restored from it. One whose files could not be copied is left out, and
    # the answer says why (``files_not_copied``), as a copy's does.
    not_copied = ensure_dataflow_datasets_installed(reader_key, storage.read_spec(ukey, project_id))
    spec, readable, _missing = _saved_outputs(ukey, project_id)
    spec = _without_history(_with_effective_packages(spec, ukey, project_id))

    # After the spec lock: a thread holding a database write may not wait for
    # it (#909).
    if project.user_id == user.id:
        repo.touch_last_opened(project_id, user.id)
    db.session.commit()
    copy = visitor_copies.own_copy(user, project)
    own = visitor_copies.spec_of(copy.id) if copy is not None else None
    opened = own if own is not None else spec
    shown = readable
    if last_results and own is not None:
        # The copy's results, planned and keyed as the guest's plays key them:
        # as the guests' account's, whose the copy is.
        shown = _left_with(user, copy, reader_key, opened, readable, kept_on=copy.id)
    elif last_results:
        shown = _left_with(user, project, ukey, opened, readable)
    elif own is not None:
        # A dashboard that loads its own data (no ``results=last``) shows a
        # hosted guest's copy with the saved outputs that hold for it, as the
        # page built for them does (:func:`_as_the_visitors_copy`).
        from utk_curio.backend.app.runs.viewer import made_as_saved

        holding = made_as_saved(ukey, project_id, spec, own)
        shown = [ref for ref in readable if ref.node_id in holding]
    owner = _owner_named(user, project)
    detail = _for_its_reader(_to_detail(
        project, spec=spec, outputs=readable,
        spec_revision=storage.spec_revision(ukey, project_id),
        categories=_categories(user, project_id, opened),
        files_not_copied=_said_together(not_copied), owner=owner,
    ), user, project)
    return {
        "project": visitor_copies.with_spec(detail, own) if own is not None else detail,
        "spec": opened,
        "outputs": [_output_ref_dict(r) for r in shown],
        "copy_id": visitor_copies.own_copy_id(user, project),
        **_curios(owner),
    }


def _curios(owner: Optional[str]) -> dict:
    """What a load's answer adds for one of Curio's dataflows, by *owner*
    (:func:`_owner_named`): ``{"owner": "curio"}``, and nothing for another."""
    return {"owner": owner} if owner == OWNER_CURIO else {}


def _for_its_reader(detail: ProjectDetail, user, project) -> ProjectDetail:
    """*detail* of *project* as *user* reads it: the folder its files are in is
    named to its owner alone, as a link's reader is not told it."""
    return detail if project.user_id == user.id else dataclasses.replace(detail, folder_path="")


def _load_kept(user, own: str, *, last_results: bool) -> dict:
    """A hosted guest's own new dataflow *own* as its canvas opens it
    (:func:`load_project`): as it is now, with no saved output, and with
    *last_results* the results its plays kept on it (``runs/reopen.py``)."""
    from utk_curio.backend.app.packages.service import ensure_user_packages_initialized

    ukey = _user_dir_key(user)
    ensure_user_packages_initialized(ukey)
    detail = _kept_detail(user, own)
    shown = _left_with(user, visitor_copies.own_new(user, own), ukey, detail.spec, []) if last_results else []
    # Its page names its own id, which copies no dataflow.
    return {"project": detail, "spec": detail.spec, "outputs": [_output_ref_dict(r) for r in shown], "copy_id": None}


# ---------------------------------------------------------------------------
# Shared (public-by-URL) load — no ownership check
# ---------------------------------------------------------------------------

def _opened_by_link(project_id: str):
    """The dataflow anyone who opens its link reads, and its owner's storage
    key: not found once its row or its spec is gone. A deleted project's row
    is gone: deletion is a hard delete since Archive was removed (#261)."""
    from utk_curio.backend.app.projects.models import Project

    project = db.session.get(Project, project_id)
    if project is None:
        raise repo.NotFoundError(f"Project {project_id} not found")

    ukey = _owner_user_dir_key(project)
    # Asked before the spec lock, which would make a folder for a project
    # that has none.
    if storage.read_spec(ukey, project_id) is None:
        raise repo.NotFoundError(f"Project {project_id} not found")
    return project, ukey


def load_shared_project(project_id: str, *, user=None, last_results: bool = False) -> dict:
    """Load a project for any caller, regardless of ownership.

    Used by the unauthenticated ``GET /api/projects/<id>/shared`` route to
    power link-based sharing (:func:`_opened_by_link`). With *last_results*
    it opens as the owner's does, each node showing its last result, whoever
    ran it (:func:`_left_with`); *user*, signed in, sees what their own saved
    keys made too.

    ``missing_outputs`` are the saved outputs the manifest lists that have no
    file left to read (``_saved_outputs``): a dashboard that needs one says to
    try again rather than draw its tile empty. ``owner`` is ``curio`` for one
    of Curio's dataflows, and left out for any other.
    """
    project, ukey = _opened_by_link(project_id)
    spec, readable, missing = _saved_outputs(ukey, project_id)
    if spec is None:
        raise repo.NotFoundError(f"Project {project_id} not found")

    # Rule 9 (DEC-032, memo dev/12): the shared surface must carry no
    # agent-private data — strip the backend-owned agent sections (install
    # lockfile, attachments incl. intents/titles/session ids, project
    # defaults) from the served copy. The on-disk spec is untouched.
    from utk_curio.backend.app.agents.repositories.project_agents import strip_agent_state
    spec = strip_agent_state(spec)
    spec = _without_history(_with_effective_packages(spec, ukey, project_id))

    # Whoever opens a link is told no more of its owner than that it is Curio's.
    owner = _owner_named(None, project)
    detail = _to_detail(
        project, spec=spec, outputs=readable,
        spec_revision=storage.spec_revision(ukey, project_id),
        categories=_categories(project.owner, project_id, spec), owner=owner,
    )
    # Don't leak server filesystem layout to shared-link visitors.
    detail.folder_path = ""
    shown = _left_with(user, project, ukey, spec, readable) if last_results else readable

    return {
        "project": detail,
        "spec": spec,
        "outputs": [_output_ref_dict(r) for r in shown],
        "missing_outputs": [_output_ref_dict(r) for r in missing],
        **_curios(owner),
    }


def saved_output_of(project_id: str, name: str) -> Optional[storage.SavedOutputFile]:
    """Where the saved output *name* of *project_id* is read: the file its
    owner's store holds (``storage.saved_output_file``). None for a project
    that is gone or a name it has not saved.

    Anyone who may open the project may read its saved outputs, as
    ``load_shared_project`` hands them to any caller.
    """
    from utk_curio.backend.app.projects.models import Project

    project = db.session.get(Project, project_id)
    if project is None:
        return None
    return storage.saved_output_file(_owner_user_dir_key(project), project_id, name)


# ---------------------------------------------------------------------------
# Standalone dashboard
# ---------------------------------------------------------------------------

def _saved_output_params(filename: str, saved_path_of) -> dict:
    """What a dashboard's reader asks the sandbox by: *filename*, the file the
    dataflow's owner's store holds for it, when *saved_path_of* names one, and
    a session of its own, so the saved output's file is read
    (``output_reads.read_alone``)."""
    from utk_curio.backend.app.projects.output_reads import read_alone

    params = {"fileName": filename, "sessionId": read_alone()}
    saved = saved_path_of(filename)
    if saved is not None:
        params["savedPath"] = str(saved)
    return params


def _no_saved_path(filename: str) -> None:
    return None


def _dashboard_envelope_reader(saved_path_of=_no_saved_path, *, account):
    """Read one saved output as the wire envelope ``/get`` would return.

    Goes to the sandbox rather than parsing the file here, so an embedded page
    carries byte-for-byte what a fetching page would have received. Reproducing
    the parsing would be a second implementation of the wire format, and the
    two would drift the first time either changed.

    *saved_path_of* names the file the dataflow's owner's store holds for a
    saved output (:func:`saved_output_of`), and each read is made under a
    session of its own (:func:`_saved_output_params`), so the sandbox reads
    that file in place, with nothing copied. That is what lets a dashboard be
    assembled for anyone other than the person who ran the dataflow.

    Each read is made for *account*, the dataflow's owner's, as a dashboard's
    runs run as hers (``runs/viewer.page_reader``), whoever opens it.
    """
    from utk_curio.backend.app.api.routes import _sandbox_call, SANDBOX_GET_TIMEOUT

    def read(filename: str) -> dict:
        resp = _sandbox_call(
            "get", "/get",
            label="/get (dashboard)", timeout=SANDBOX_GET_TIMEOUT,
            params=_saved_output_params(filename, saved_path_of), account=account,
        )
        if isinstance(resp, tuple):  # transport failure, already a Flask tuple
            raise KeyError(filename)
        resp.raise_for_status()
        return resp.json()

    return read


def _dashboard_raster_reader(saved_path_of=_no_saved_path, *, account):
    """Ask the sandbox for one raster the way the editor's Autark map asks
    ``GET /raster``: by name, ``part`` for its place in a tuple, for no more
    than a map loads (``RASTER_MAX_CELLS``, ``RASTER_MAX_SIDE``), so a larger
    raster is the 413 with its size the editor gets and is never written out.

    Read from the saved output's own file, as in
    :func:`_dashboard_envelope_reader`. Returns what the
    sandbox answered: ``{"status": 200, "meta", "geotiff"}`` with the
    ``X-Curio-Raster`` description, or ``{"status", "meta", "message"}`` for a
    refusal. A sandbox that cannot be asked raises ``KeyError``. Each read is
    made for *account*, the dataflow's owner's, as there.
    """
    import json

    from utk_curio.backend.app.api.routes import SANDBOX_RASTER_TIMEOUT, _sandbox_call
    from utk_curio.backend.app.projects.dashboard_payload import RASTER_MAX_CELLS, RASTER_MAX_SIDE
    from utk_curio.sandbox.util.rasters import RASTER_META_HEADER

    def read(filename: str, part: Optional[int]) -> dict:
        params = {
            **_saved_output_params(filename, saved_path_of),
            "maxCells": RASTER_MAX_CELLS,
            "maxSide": RASTER_MAX_SIDE,
        }
        if part is not None:
            params["part"] = part
        resp = _sandbox_call(
            "get", "/raster",
            label="/raster (dashboard)", timeout=SANDBOX_RASTER_TIMEOUT,
            params=params, account=account,
        )
        if isinstance(resp, tuple):  # transport failure, already a Flask tuple
            raise KeyError(filename)
        try:
            if resp.status_code == 200:
                header = resp.headers.get(RASTER_META_HEADER)
                return {
                    "status": 200,
                    "meta": json.loads(header) if header else None,
                    "geotiff": resp.content,
                }
            try:
                body = resp.json()
            except ValueError:
                body = None
            body = body if isinstance(body, dict) else {}
            return {
                "status": resp.status_code,
                "meta": body.get("meta"),
                "message": body.get("message") or f"HTTP {resp.status_code}",
            }
        finally:
            resp.close()

    return read


def _dashboard_registry(project_id: str) -> dict:
    """The node descriptors and starter bodies a tile needs to render at all.

    Not an optimisation. Curio's bundle ships node *implementations* but not node
    *descriptors*: the only thing that calls ``registerNode`` is the package
    loader, fed by ``GET /api/packages``, and ``curio.builtin`` is a real package
    in the owner's store rather than a bundle constant. A page without this
    renders every tile as "Loading node...", data or no data.

    Read from the project OWNER's store, because that is whose packages the
    dataflow was authored against, and a visitor holding a link may have no
    store of their own. A hosted guest's own copy is the guests' account's
    (:func:`_page_row`).
    """
    from utk_curio.backend.app.packages.application import catalog as packages_catalog
    from utk_curio.backend.app.packages.application import starters as packages_starters
    from utk_curio.backend.app.packages.application import seeding as packages_seeding

    project = _page_row(project_id)
    if project is None:
        return {"packages": [], "starters": []}
    ukey = _owner_user_dir_key(project)
    packages_seeding.ensure_user_seeded(ukey)
    packages = packages_catalog.installed_package_payloads(ukey)
    return {
        "packages": packages,
        "starters": packages_starters.generate_package_starters(ukey),
        # A package can ship its node's behaviour as a script the page fetches
        # and runs. Builtins have none, so an ordinary dashboard carries nothing
        # here; a tile from a package that does would otherwise fall back to a
        # generic editor, which on a published page looks like a broken tile.
        "behaviorScripts": _dashboard_behavior_scripts(ukey, packages),
    }


def _dashboard_behavior_scripts(user_key: str, packages: List[dict]) -> dict:
    """``{"<packageId>@<major>": "<script text>"}`` for packages that ship one."""
    from utk_curio.backend.app.packages.application import package_files

    out: dict = {}
    for package in packages:
        script = package.get("behaviorScript")
        dir_name = package.get("dirName")
        if not script or not dir_name:
            continue
        try:
            raw, _mime = package_files.package_file(user_key, dir_name, script)
            text = raw.decode("utf-8")
        except Exception:
            # A package whose script cannot be read is the same as one that has
            # none: the node falls back to the generic editor. Better than
            # refusing to build the whole page over one tile.
            continue
        if text:
            out[f"{package.get('packageId')}@{package.get('major')}"] = text
    return out


def _dashboard_row(project_id: str):
    """The row of the dataflow whose dashboard is asked for, or, for the
    hosted guest who asks, their own new dataflow read as one
    (``visitor_copies.dashboard_new``). None for anything else."""
    from utk_curio.backend.app.projects.models import Project

    project = db.session.get(Project, project_id)
    return project if project is not None else visitor_copies.dashboard_new(project_id)


def _page_row(project_id: str):
    """The row of the dataflow the dashboard of *project_id* shows the visitor
    who asks, whose owner's packages say what its nodes are: a hosted guest's
    own copy, once they have one (``visitor_copies.dashboard_copy``), which is
    the guests' account's, else :func:`_dashboard_row`'s."""
    own = visitor_copies.dashboard_copy(project_id)
    row = visitor_copies.as_row(own) if own is not None else None
    return row if row is not None else _dashboard_row(project_id)


def _visitors_new_dataflow(project_id: str) -> Optional[dict]:
    """The hosted guest's own new dataflow *project_id* as its dashboard shows
    it to that guest alone (``visitor_copies.dashboard_new``), in the shape
    :func:`load_shared_project` answers: as it is now, with no saved output,
    so the page runs what its tiles show. None for anything else."""
    from utk_curio.backend.app.agents.repositories.project_agents import strip_agent_state

    own = visitor_copies.dashboard_new(project_id)
    spec = visitor_copies.spec_of(project_id) if own is not None else None
    if spec is None:
        return None
    return {
        "project": visitor_copies.new_row(own, spec),
        "spec": strip_agent_state(spec),
        "outputs": [],
        "missing_outputs": [],
    }


def _as_the_visitors_copy(project_id: str, loaded: dict) -> dict:
    """*loaded*, the dataflow as anyone who opens its link reads it
    (:func:`load_shared_project`), as the dashboard of the visitor who asks
    shows it. A hosted guest who has their own copy of the dataflow
    (``visitor_copies.dashboard_copy``) gets the copy's spec and name, with
    the dataflow's saved outputs that hold for the copy alone
    (``runs/viewer.made_as_saved``): one the copy's change reaches was made
    by code the copy no longer holds, and the page runs that node instead.
    Their nodes are ``holding``, which only a copy's answer has. Anyone else
    gets *loaded* itself."""
    from utk_curio.backend.app.agents.repositories.project_agents import strip_agent_state
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs.viewer import made_as_saved

    own = visitor_copies.dashboard_copy(project_id)
    spec = visitor_copies.spec_of(own) if own is not None else None
    project = db.session.get(Project, project_id) if spec is not None else None
    if project is None:
        return loaded
    # The copy as a link serves a dataflow, compared with the dataflow served so.
    shown = strip_agent_state(spec)
    holding = made_as_saved(_owner_user_dir_key(project), project_id, loaded["spec"], shown)

    def held(refs) -> list:
        return [ref for ref in refs if ref.get("node_id") in holding]

    return {
        **loaded,
        "project": visitor_copies.with_spec(loaded["project"], spec),
        "spec": shown,
        "outputs": held(loaded["outputs"]),
        "missing_outputs": held(loaded.get("missing_outputs", ())),
        "holding": holding,
    }


def dashboard_as_shown(project_id: str) -> dict:
    """The dataflow *project_id* as its dashboard shows it to the visitor who
    asks, in the shape :func:`load_shared_project` answers: a hosted guest's
    own new dataflow (:func:`_visitors_new_dataflow`), a guest's own copy
    (:func:`_as_the_visitors_copy`), or the dataflow as its link opens it.
    Raises :class:`NotFoundError` for one that is not there."""
    return _visitors_new_dataflow(project_id) or _as_the_visitors_copy(project_id, load_shared_project(project_id))


def build_standalone_dashboard(
    project_id: str,
    *,
    limit_bytes: Optional[int] = None,
    fetch_envelope=None,
    fetch_raster=None,
    registry=None,
) -> dict:
    """Everything the page at ``/dashboard/<id>`` needs, with nothing left to
    fetch but the map tiles its maps show.

    Built on the shared-project load rather than the owner's, because a
    dashboard is opened by whoever holds the link and the two must see the same
    thing. Raises :class:`DashboardTooLargeError` when the rows, and the
    GeoTIFFs of the rasters an Autark map loads, would not fit in a page; the
    caller turns that into a message naming the heavy tiles. Raises
    :class:`DashboardOutputUnreadableError` when a tile needs a saved output
    that could not be read, one the load found no file of included, or a
    raster of one the sandbox could not be asked for.

    Each saved output is read in place, from the file its owner's store
    holds, named just before the read (:func:`saved_output_of`).

    A hosted guest who has their own copy of the dataflow gets the copy's
    page (:func:`_as_the_visitors_copy`), built for their sign-in alone, and
    the page of their own new dataflow is theirs alone too
    (:func:`_visitors_new_dataflow`): for anyone else it is not found.

    ``copy_id`` is, for a hosted guest on a dataflow every guest opens, the
    id of the guest's own copy of it, made or not yet, as the dataflow's load
    answers it (:func:`load_project`, ``visitor_copies.dashboard_copy_id``):
    the page names it in every request from then on, so its viewer runs reach
    the process the copy belongs to. ``None`` for anyone else and for a new
    dataflow.
    """
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.backend.app.projects.dashboard_payload import (
        DEFAULT_PAYLOAD_LIMIT_BYTES,
        build_dashboard_payload,
    )
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    loaded = dashboard_as_shown(project_id)
    detail = loaded["project"]
    # The dataflow's saved outputs are read for its owner's account, a hosted
    # guest's copy's among them, as the dashboard's own steps run
    # (``runs/viewer_routes._reader_of``). A dataflow of no row names no
    # owner: its outputs are read for no account, as its viewer's outputs
    # are then (``runs/viewer.page_reader``). And the page's nodes are what
    # the packages of its own dataflow's owner declare (:func:`_page_row`).
    project, page = _dashboard_row(project_id), _page_row(project_id)
    owner_key = _owner_user_dir_key(project) if project is not None else None
    reader = read_account(owner_key, dataflow_id=project_id, viewers_step=True)

    def saved_path_of(filename: str):
        saved = saved_output_of(project_id, filename)
        return saved.path if saved is not None else None

    payload = build_dashboard_payload(
        spec=loaded["spec"],
        output_refs=loaded["outputs"],
        missing_refs=loaded.get("missing_outputs", ()),
        fetch_envelope=fetch_envelope or _dashboard_envelope_reader(saved_path_of, account=reader),
        fetch_raster=fetch_raster or _dashboard_raster_reader(saved_path_of, account=reader),
        meta={
            "projectId": project_id,
            "name": getattr(detail, "name", None),
            "generatedAt": datetime.now(timezone.utc).isoformat(),
        },
        limit_bytes=limit_bytes if limit_bytes is not None else DEFAULT_PAYLOAD_LIMIT_BYTES,
        packages=TemplateGrammars.for_account(_owner_user_dir_key(page) if page is not None else None),
    )
    body = payload.to_dict()
    body["registry"] = registry if registry is not None else _dashboard_registry(project_id)
    body["copy_id"] = visitor_copies.dashboard_copy_id(project_id)
    return body


#: The most files one ask for a dashboard's media links names
#: (:func:`dashboard_media_links`): a page of cards asks for its own.
MAX_DASHBOARD_MEDIA_FILES = 500

_NO_TILE_READS_IT = "No tile of this dashboard reads that output."


def dashboard_media_links(project_id: str, file_name: str, files, *, visitor: Optional[str] = None) -> list:
    """Signed links to the files of *files* (``{datasetId, fileId, kept}``)
    that the rows of *file_name*, an output a pinned tile of *project_id*'s
    dashboard reads, name: ``[(dataset_id, file_id, kept, token)]``, a file
    the rows do not name left out. Anyone who opens the dashboard may ask,
    signed in or not, as for its payload (:func:`build_standalone_dashboard`):
    the media route needs a sign-in and reads the caller's own collections,
    so a tile's images and videos reach its viewers through these alone.

    *file_name* is a saved output the page carries (one of a node
    ``dashboard_source_node_ids`` gives, as the payload chooses them, a hosted
    guest's copy's among them), or an output a run of the dashboard kept for
    such a node that every page reads (``viewer.dashboard_output`` with no
    token): one built on what a page sent (``private_to``) could name any of
    the owner's files, so it has none. Its rows are read as the page reads
    them, and every media URL in them counts (``collections.media_refs``).
    Each link reads its file as the account whose output it is does
    (:class:`CardOutput`), the dataflow's owner, or the guests' for what a
    run of a hosted guest's own copy made, through the
    dataflow (``media.sign``), one a run derived in that run's own folder
    (``kept``), an editor's among them, and, for a hosted guest who asks, as
    that visitor (*visitor*). Raises
    :class:`NotFoundError` for anything else, and :class:`ProjectError` when
    the output cannot be read now."""
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.sandbox.util.collections import media_refs

    output = card_output(project_id, file_name)
    if output.private:
        raise repo.NotFoundError(_NO_TILE_READS_IT)
    named = media_refs(_card_output_rows(output))
    links = []
    for asked in files:
        ref = (asked["datasetId"], asked["fileId"], asked.get("kept") or None)
        if ref in named:
            token = media.sign(
                output.owner_id, output.owner, ref[0], ref[1], project_id, visitor=visitor, kept=ref[2],
            )
            links.append((*ref, token))
    return links


@dataclasses.dataclass(frozen=True)
class CardOutput:
    """The output *file_name* of the node *node_id*, which a tile pinned to
    *project_id*'s dashboard reads (:func:`card_output`): *owner* is the
    storage key of the account whose output it is and *owner_id* that
    account's id, the dataflow's owner's, or the guests' for one a run of a
    hosted guest's own copy made (:func:`on_a_card`),
    and *entry* what a run of the dashboard kept (``runs/kept.py``), or None
    for one of the dataflow's saved outputs."""

    project_id: str
    file_name: str
    node_id: str
    owner: str
    owner_id: int
    entry: object = None

    @property
    def private(self) -> bool:
        """Whether it is one page's own, built on what that page sent."""
        return self.entry is not None and self.entry.private_to is not None


def card_output(project_id: str, file_name: str, *, token: Optional[str] = None) -> CardOutput:
    """Which output *file_name* is on *project_id*'s dashboard as the visitor
    who asks sees it, when a pinned tile reads it, none of it read: a saved
    output the page carries, of a node ``dashboard_source_node_ids`` gives as
    the payload chooses them, a hosted guest's copy's among them; or what a
    run of the dashboard kept for such a node, for every page, or for the
    page that follows its run with *token* alone (``viewer.dashboard_output``).
    Raises :class:`NotFoundError` for anything else."""
    from utk_curio.backend.app.projects.dashboard_payload import dashboard_source_node_ids
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.app.runs.service import RunError

    project = _dashboard_row(project_id)
    if project is None or not file_name:
        raise repo.NotFoundError("No such output on this dashboard.")
    loaded = dashboard_as_shown(project_id)
    packages = TemplateGrammars.for_account(_owner_user_dir_key(_page_row(project_id)))
    tiles_read = dashboard_source_node_ids(loaded["spec"], packages)
    entry = None
    saved = next((ref for ref in loaded["outputs"] if ref.get("filename") == file_name), None)
    if saved is None:
        try:
            entry = viewer.dashboard_output(project_id, file_name, token)
        except RunError as exc:
            raise repo.NotFoundError("No such output on this dashboard.") from exc
    node_id = saved.get("node_id") if entry is None else entry.node_id
    if node_id not in tiles_read:
        raise repo.NotFoundError(_NO_TILE_READS_IT)
    return on_a_card(project, file_name, node_id, entry)


def on_a_card(project, file_name: str, node_id: str, entry=None) -> CardOutput:
    """The output *file_name* of *node_id* that a tile of *project*'s dashboard
    reads, with whose it is: the account that owns the dataflow a run kept
    *entry* on, a hosted guest's own copy among them, which is the guests'
    account's and never that of the dataflow it copies, else the owner of
    *project*, who saved it. What a guest's own code wrote in its rows so
    opens the files the guests' account may read, and no other's. Raises
    :class:`NotFoundError` for one kept on a copy that is gone."""
    row = project
    if entry is not None and entry.project_id != project.id:
        row = visitor_copies.as_row(entry.project_id)
        if row is None:
            raise repo.NotFoundError("No such output on this dashboard.")
    return CardOutput(project.id, file_name, node_id, _owner_user_dir_key(row), row.user_id, entry)


def _card_output_rows(output: CardOutput) -> dict:
    """*output* as ``/get`` sends it: a saved output from its file, or one
    kept for the dashboard, read as its output routes read it, each for the
    account ``output_reads.card_reader`` names."""
    from utk_curio.backend.app.projects.output_reads import card_reader
    from utk_curio.backend.app.runs import kept

    reader = card_reader(output)
    if output.entry is not None:
        return _kept_output_envelope(
            output.file_name, output.entry.session_id, account=reader, owners=kept.read_owners(output.entry),
        )

    def saved_path_of(filename: str):
        found = saved_output_of(output.project_id, filename)
        return found.path if found is not None else None

    try:
        return _dashboard_envelope_reader(saved_path_of, account=reader)(output.file_name)
    except Exception as exc:  # noqa: BLE001 - the page asks again
        raise ProjectError("This output could not be read; try again in a moment.", 503) from exc


def _kept_output_envelope(file_name: str, session_id: str, *, account, owners=()) -> dict:
    """The kept output *file_name* as ``/get`` sends it, read in the session
    that made it for *account* and *owners*, as the dashboard's output routes
    read it (``runs/viewer_routes._reader_of``)."""
    from utk_curio.backend.app.api.routes import SANDBOX_GET_TIMEOUT, _sandbox_call

    resp = _sandbox_call(
        "get", "/get", label="/get (dashboard media)", timeout=SANDBOX_GET_TIMEOUT,
        params={"fileName": file_name, "sessionId": session_id}, account=account, owners=owners,
    )
    if isinstance(resp, tuple):  # transport failure, already a Flask tuple
        raise ProjectError("This output could not be read; try again in a moment.", 503)
    try:
        if resp.status_code != 200:
            raise ProjectError("This output could not be read; try again in a moment.", 503)
        return resp.json()
    finally:
        resp.close()


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------

def list_projects(user, sort: str = "last_opened") -> List[ProjectSummary]:
    """*user*'s gallery: the account's own dataflows and Curio's
    (``projects/seed.py``), which it lists and copies none of, each saying
    whose it is (``ProjectSummary.owner``). By recent activity the account's
    own come first, then Curio's as a fresh gallery has them, its test
    dataflows last; by name or by date, all together
    (``repositories.list_with_curios``). A hosted guest's own new dataflows
    lead it (:func:`_kept_summaries`)."""
    from utk_curio.backend.app.projects.categories import ManifestLookup
    # Imported here rather than at module scope: ``seed`` imports this module
    # for ``_user_dir_key``.
    from utk_curio.backend.app.projects.seed import SOURCE_TEST, shipped_sources
    from utk_curio.backend.app.users.repositories import curio_account

    curio = curio_account()
    projects = repo.list_with_curios(user.id, curio.id if curio is not None else None, sort=sort)
    # Once for the whole listing: the map is read off ``docs/examples/``, and
    # says of each of Curio's rows below where it came from.
    sources = shipped_sources()
    if sort not in ("name", "created"):
        projects.sort(key=lambda p: p.user_id != user.id and sources.get(p.id) == SOURCE_TEST)
    # The two accounts that own a row: the folder of each, and how a row names it.
    owners = {user.id: (_user_dir_key(user), OWNER_YOU)}
    if curio is not None:
        owners[curio.id] = _user_dir_key(curio), OWNER_CURIO
    # Each owner's packages and datasets, their manifests read once.
    lookups = {ukey: ManifestLookup(ukey) for ukey, _owner in owners.values()}
    # A hosted guest's own new dataflows, which have no rows, come first.
    summaries = _kept_summaries(user, sources=sources, lookup=lookups[_user_dir_key(user)])
    sign_in = visitor_copies.current_sign_in() if visitor_copies.copies_for(user) else None
    dropped_stale_row = False
    for p in projects:
        ukey, owner = owners[p.user_id]
        spec = storage.read_spec(ukey, p.id)
        if spec is None:
            # Spec file is gone — remove the stale DB row so the list stays
            # in sync with the filesystem (files are the source of truth). One
            # of Curio's is only left out: the next start puts it back.
            if owner != OWNER_CURIO:
                repo.delete_project_row(p.id, user.id)
                dropped_stale_row = True
            continue
        summary = _to_summary(
            p, graph_preview=_extract_graph_preview(spec, lookups[ukey]),
            spec_revision=storage.spec_revision(ukey, p.id),
            owner=owner,
            categories=_categories(user, p.id, spec, sources=sources, lookup=lookups[ukey]),
            scenario_list=scenarios.scenario_summaries(spec),
        )
        # A hosted guest's card of a dataflow every guest opens is named as
        # the guest named its own copy of it (``visitor_copies.rename``).
        named = visitor_copies.copy_name(user, p.id, sign_in=sign_in) if sign_in else None
        summaries.append(dataclasses.replace(summary, name=named) if named else summary)
    if dropped_stale_row:
        db.session.commit()
    return summaries


# ---------------------------------------------------------------------------
# Rename
# ---------------------------------------------------------------------------

def rename_project(user, project_id: str, new_name: str) -> ProjectSummary:
    project = repo.get_for_user(project_id, user.id)
    project.name = new_name
    project.slug = repo._unique_slug(user.id, _slugify(new_name), exclude_id=project_id)
    db.session.commit()
    return _to_summary(
        project, spec_revision=storage.spec_revision(_user_dir_key(user), project_id)
    )


def _renames_only(data: ProjectUpdate) -> bool:
    """Whether the PUT *data* names the dataflow and changes nothing else, as
    the canvas title's rename sends it."""
    return (
        isinstance(data.name, str) and bool(data.name.strip())
        and data.spec is None and data.outputs is None and data.description is None
        and data.thumbnail_accent is None and data.categories is None and data.history is None
    )


def rename_for_visitor(user, project_id: str, data: ProjectUpdate) -> Optional[ProjectDetail]:
    """A hosted guest's rename of a dataflow every guest opens: their own
    copy's name (``visitor_copies.rename``), answered with the dataflow as
    their canvas opens it. The row, which every guest's gallery lists, keeps
    its name. ``None`` for any other PUT, and for anyone else, whose save
    :func:`update_project` makes or refuses."""
    if not _renames_only(data):
        return None
    spec = visitor_copies.rename(user, project_id, data.name.strip())
    if spec is None:
        return None
    project = _opened_as_own(user, project_id)
    ukey = _owner_user_dir_key(project)
    detail = _to_detail(
        project, spec=spec, outputs=_output_refs_from_manifest(storage.read_manifest(ukey, project_id)),
        spec_revision=storage.spec_revision(ukey, project_id),
        categories=_categories(user, project_id, spec), owner=_owner_named(user, project),
    )
    return visitor_copies.with_spec(_for_its_reader(detail, user, project), spec)


def update_for_visitor(user, project_id: str, data: ProjectUpdate) -> Optional[ProjectDetail]:
    """A hosted guest's PUT of a dataflow it works on: its own new
    dataflow's name or categories (:func:`_change_kept`), or the name of its
    own copy of a dataflow every guest opens (:func:`rename_for_visitor`). A
    dataflow with no row that is not the guest's own is not found
    (``NotFoundError``), before anything refuses it. ``None`` for anyone
    else, and for any other PUT, which :func:`update_project` makes or
    refuses."""
    from utk_curio.backend.app.projects.models import Project

    if not visitor_copies.copies_for(user):
        return None
    if visitor_copies.own_new(user, project_id) is not None:
        return _change_kept(user, project_id, data)
    if db.session.get(Project, project_id) is None:
        raise repo.NotFoundError(f"Project {project_id} not found")
    return rename_for_visitor(user, project_id, data)


def _change_kept(user, own: str, data: ProjectUpdate) -> ProjectDetail:
    """A hosted guest's PUT of its own new dataflow *own*: its name (the
    canvas title's rename, the gallery's), its categories (the gallery's
    Edit categories), or both, written as an account's PUT writes them, into
    its doc. Anything else a PUT sends is a save, which a hosted guest may
    not make (:data:`GUEST_SAVE_REFUSAL`)."""
    name = data.name.strip() if isinstance(data.name, str) else ""
    saves = (
        data.spec is not None or data.outputs is not None or data.description is not None
        or data.thumbnail_accent is not None or data.history is not None
    )
    if saves or not (name or data.categories is not None):
        raise ProjectError(GUEST_SAVE_REFUSAL, 403)
    ukey = _user_dir_key(user)
    actor = dataflow_docs.person(ukey, "rename" if name else "categories")
    with dataflow_docs.writing(ukey, own, actor) as spec:
        dataflow = spec.get("dataflow") if isinstance(spec, dict) else None
        if isinstance(dataflow, dict):
            if name:
                _sync_dataflow_name(spec, name)
            if data.categories is not None:
                dataflow["categories"] = data.categories
                _normalize_spec_categories(spec)
    return _kept_detail(user, own)


#: What anyone but the owner and the editors the owner invited is told who
#: would rename the dataflow.
RENAME_WATCHER_REFUSAL = "Only the owner and the editors the owner invited rename this dataflow."


def rename_shared_dataflow(user, project_id: str, name) -> dict:
    """A rename an invited editor made on the canvas: the project row's name,
    which the owner's Projects page lists, and the dataflow's, as the owner's
    name-only PUT writes both (:func:`update_project`), which the owner's tab
    sends. Anyone but the owner and the editors is refused."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project

    new_name = name.strip() if isinstance(name, str) else ""
    if not new_name:
        raise ProjectError("'name' must name the dataflow", 400)
    project = db.session.get(Project, project_id)
    if project is None:
        raise repo.NotFoundError(f"Project {project_id} not found")
    if access.room_role(user, project) not in access.EDIT_ROLES:
        raise ProjectError(access.watcher_refusal(project, RENAME_WATCHER_REFUSAL), 403)
    # The dataflow's name, through its one writer, before the row: the lock
    # before any database write (#909).
    with dataflow_docs.writing(_owner_user_dir_key(project), project_id,
                               dataflow_docs.person(user.id, "rename")) as spec:
        if spec is None:
            raise repo.NotFoundError(f"Project {project_id} not found")
        _sync_dataflow_name(spec, new_name)
    project.name = new_name
    project.slug = repo._unique_slug(project.user_id, _slugify(new_name), exclude_id=project_id)
    db.session.commit()
    return {"id": project_id, "name": project.name}


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------

#: What a hosted guest is told who would delete a dataflow every guest opens.
GUEST_DELETE_REFUSAL = "Guest users cannot delete dataflows"


def delete_project(user, project_id: str) -> None:
    """Delete a project outright — the row and its on-disk tree.

    There is no soft variant. Archiving used to be the ``purge=False`` half of
    this and was removed (#261): it never cleared, so it was a second permanent
    state that merely read as the cautious one. The confirm dialog is what
    makes deletion deliberate.

    Its owner alone deletes it: one Curio ships is not found for anyone else
    (``projects/seed.py``), and a hosted guest, whose account is every
    guest's, deletes none of what that account owns.
    """
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.users.capabilities import is_hosted_guest

    repo.get_for_user(project_id, user.id)  # 404s before anything is touched
    if is_hosted_guest(user):
        raise ProjectError(GUEST_DELETE_REFUSAL, 403)
    # The row's delete takes its kept outputs; what their runs derived goes
    # with them, each from the media folder its run derived in (an invited
    # editor's from his), read while the row still says whose it is. Its saved
    # outputs stay in the Data Catalog, and so do the folders they record.
    media = kept.dataflow_media(project_id)
    storage.delete_tree(_user_dir_key(user), project_id)
    repo.delete_project_row(project_id, user.id)
    db.session.commit()
    kept.forget_kept_media(media)


# ---------------------------------------------------------------------------
# Guest reconciliation
# ---------------------------------------------------------------------------

def reconcile_guest_projects(user) -> int:
    """Re-import guest projects from the filesystem that are missing from the DB.

    Called at server startup so a DB wipe doesn't orphan existing project files.
    Without ``--deploy``, where the guest is the one local user, it also
    migrates projects from orphaned numeric user directories (created before
    the guest-key change) into the guest directory. On a Curio with accounts
    such a directory is an account's, whose dataflows are no guest's.
    Returns the number of projects re-imported.
    """
    from utk_curio.backend import config
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.users.models import User as UserModel
    from utk_curio.common.backend_processes import made_from_a_name

    ukey = _user_dir_key(user)
    users_base = storage._users_base()

    # Migrate projects from orphaned numeric user dirs into the guest dir.
    # A numeric dir is "orphaned" when no User row with that id exists anymore
    # (e.g. after a DB wipe). We move the project subdirectories so the main
    # reconcile pass below can find and import them. A dataflow Curio ships,
    # Curio's or the copy each account was given, stays: the start puts
    # Curio's back.
    guest_projects_dir = users_base / ukey / "projects"
    if users_base.exists() and config.CURIO_NO_AUTH:
        for user_dir in users_base.iterdir():
            if not user_dir.is_dir() or not user_dir.name.isdigit():
                continue
            if db.session.get(UserModel, int(user_dir.name)) is not None:
                continue  # user still exists — leave their files alone
            old_projects = user_dir / "projects"
            if not old_projects.exists():
                continue
            guest_projects_dir.mkdir(parents=True, exist_ok=True)
            for proj_entry in old_projects.iterdir():
                dest = guest_projects_dir / proj_entry.name
                if not dest.exists() and not made_from_a_name(proj_entry.name):
                    try:
                        shutil.move(str(proj_entry), str(dest))
                    except Exception:
                        logger.exception(
                            "Failed to migrate project %s from %s",
                            proj_entry.name, user_dir.name,
                        )

    projects_dir = users_base / ukey / "projects"
    if not projects_dir.exists():
        return 0

    imported = 0
    for entry in projects_dir.iterdir():
        if not entry.is_dir():
            continue
        if (entry / visitor_copies.VISITOR_FILE).is_file():
            # A hosted guest's copy or new dataflow, which no row lists: one
            # the start could not drop stays until the next start drops it.
            continue
        project_id = entry.name
        try:
            with db.session.begin_nested():  # savepoint: one failure won't abort the rest
                if db.session.get(Project, project_id):
                    continue
                manifest = storage.read_manifest(ukey, project_id)
                if not manifest:
                    continue
                if storage.read_spec(ukey, project_id) is None:
                    continue

                name = manifest.get("name") or "Recovered Project"
                description = manifest.get("description")
                thumbnail_accent = manifest.get("thumbnail_accent") or "peach"
                spec_revision = manifest.get("spec_revision", 1)
                slug = repo._unique_slug(user.id, _slugify(name))
                project = Project(
                    id=project_id,
                    user_id=user.id,
                    name=name,
                    slug=slug,
                    description=description,
                    folder_path=str(entry),
                    thumbnail_accent=thumbnail_accent,
                    spec_revision=spec_revision,
                )
                db.session.add(project)
                imported += 1
        except Exception:
            logger.exception("Failed to reconcile project %s", project_id)

    if imported:
        db.session.commit()
    return imported


# ---------------------------------------------------------------------------
# Duplicate
# ---------------------------------------------------------------------------

def duplicate_project(user, project_id: str) -> ProjectDetail:
    """A copy of *project_id* under a new id, with every saved output its
    source can still read (:func:`_copy_saved_outputs`) and each result it
    shows (:func:`_bring_results`). Where their files cannot be copied, the
    copy has none of them, and its answer says why (``files_not_copied``), as
    Save a copy's does. *project_id* is *user*'s own, or one of Curio's
    (:func:`_copy_of_curios`): another account's is not found."""
    from utk_curio.backend.app.datasets.install.carry import FilesNotCopied
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.users.capabilities import is_curio

    src = db.session.get(Project, project_id)
    if src is not None and src.user_id != user.id and is_curio(src.owner):
        return _copy_of_curios(user, src)
    src = repo.get_for_user(project_id, user.id)
    ukey = _user_dir_key(user)
    spec = storage.read_spec(ukey, project_id)

    new_name = f"{src.name} (copy)"
    create_data = ProjectCreate(
        name=new_name,
        spec=spec or {},
        outputs=[],
        description=src.description,
        thumbnail_accent=src.thumbnail_accent or "peach",
    )
    created = save_project(user, create_data, history_from=(ukey, project_id))
    not_copied = [created.files_not_copied, *_bring_what_it_lists(ukey, project_id, created.id)]
    copied: List[OutputRef] = []
    try:
        copied = _copy_saved_outputs(ukey, project_id, target_key=ukey, target_id=created.id, target_name=new_name)
    except FilesNotCopied as refused:
        not_copied.append(str(refused))
    not_copied += _bring_results(user, project_id, created.id, copied)
    return dataclasses.replace(created, outputs=copied, files_not_copied=_said_together(not_copied))


def _copy_of_curios(user, src) -> ProjectDetail:
    """A copy of *src*, one of Curio's dataflows, in *user*'s account: what
    File > Save a copy makes of the dataflow its link opens
    (:func:`save_project`'s ``copy_of``), its saved outputs and its results
    with it. A hosted guest, who saves none, is refused before anything is
    made."""
    _assert_guest_can_save(user)
    shared = load_shared_project(src.id)
    return save_project(user, ProjectCreate(
        name=f"{src.name} (copy)",
        spec=shared["spec"],
        outputs=[OutputRef(**ref) for ref in shared["outputs"]],
        description=src.description,
        thumbnail_accent=src.thumbnail_accent or "peach",
        copy_of=src.id,
    ))


#: What a request that hands over a hosted guest's copy is told when its token
#: is no live sign-in of theirs, whatever is wrong with it.
GUEST_COPY_REFUSAL = "This guest sign-in has ended, so its changes cannot be copied to an account."


def keep_guest_copy(user, project_id: str, guest_token) -> ProjectDetail:
    """What the hosted guest signed in as *guest_token* made of *project_id*, a
    dataflow every guest opens, as a dataflow of *user*'s account: their own
    copy of it (``visitor_copies.py``) as it is now, under the name they gave
    it, with its history, the datasets they added and the results it shows; or
    a copy of the dataflow itself, for a guest who changed nothing
    (:func:`_copy_of_curios`). What somebody brings along who makes an account
    while they are a guest.

    The guest's own live sign-in alone hands it over, which nobody but their
    browser holds. Any other token is refused in the same words, whatever is
    wrong with it, and no token is logged or answered."""
    from utk_curio.backend.app.agents.repositories.project_agents import strip_agent_state
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs.viewer import made_as_saved

    _assert_guest_can_save(user)
    guest = visitor_copies.signed_in_as(guest_token)
    if guest is None:
        raise ProjectError(GUEST_COPY_REFUSAL, 403)
    source = db.session.get(Project, project_id)
    if not visitor_copies.every_guest_opens(source):
        raise repo.NotFoundError(f"Project {project_id} not found")
    copy = visitor_copies.own_copy(guest, source, sign_in=guest_token)
    spec = visitor_copies.spec_of(copy.id) if copy is not None else None
    if spec is None:
        return _copy_of_curios(user, source)
    source_key = _owner_user_dir_key(source)
    shipped, saved, _missing = _saved_outputs(source_key, source.id)
    holding = made_as_saved(source_key, source.id, shipped, spec)
    named, was = ((each.get("dataflow") or {}).get("name") for each in (spec, shipped or {}))
    renamed = isinstance(named, str) and named.strip() and named != was
    with visitor_copies.taking_over(guest_token):
        return save_project(user, ProjectCreate(
            name=named if renamed else f"{source.name} (copy)",
            spec=strip_agent_state(spec),
            outputs=[ref for ref in saved if ref.node_id in holding],
            description=source.description,
            thumbnail_accent=source.thumbnail_accent or "peach",
            copy_of=source.id,
        ), history_from=(_owner_user_dir_key(copy), copy.id), guests=copy)


def _bring_what_it_lists(ukey: str, source_id: str, copy_id: str, *, guests=None) -> List[str]:
    """Bring into the account *ukey* what *copy_id*, the copy it just made of
    the dataflow *source_id* of another account, or of *guests*, a hosted
    guest's own copy of that one, lists: the packages the
    shared catalog holds (``packages.service.add_shared_packages``), then each
    dataset *source_id*'s owner put in it (``installed.listed_by_the_owner``)
    that the copy names, with the files Curio had downloaded of a collection
    (``editor_requests.copy_for_a_copy``), and the shared catalog's. Before
    the copy gets its results, whose keys hold the packages of the account and
    the file of each dataset. Best effort, as the copy is made by then: the
    words of each dataset whose files could not be copied, or that the account
    has in another version. A copy the owner made lists what the account has
    already. Either copy first gets its record of what its owner put in it
    (``owner_uses.copied``)."""
    from utk_curio.backend.app.collaboration import owner_uses
    from utk_curio.backend.app.datasets.application.editor_requests import copy_for_a_copy
    from utk_curio.backend.app.datasets.install.carry import FilesNotCopied
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner
    from utk_curio.backend.app.datasets.seed import ensure_dataflow_datasets_installed
    from utk_curio.backend.app.packages.service import add_shared_packages
    from utk_curio.backend.app.projects.models import Project

    source = guests or db.session.get(Project, source_id)
    source_id = source.id if source is not None else source_id
    owner_key = _owner_user_dir_key(source) if source is not None else ukey
    try:
        owner_uses.copied(ukey, copy_id, owner_key, source_id)
    except Exception:  # noqa: BLE001 - it is then recorded as a dataflow made anew is
        logger.exception("What the owner of %s put in it could not be recorded on its copy %s", source_id, copy_id)
    if owner_key == ukey:
        return []
    refused: List[str] = []
    try:
        add_shared_packages(ukey, copy_id)
    except Exception:  # noqa: BLE001 - the copy then says which package it misses
        logger.exception("The packages of %s could not be brought into its copy %s", source_id, copy_id)
    try:
        spec = storage.read_spec(ukey, copy_id)
        listed = listed_by_the_owner(owner_key, source_id) & listed_by_the_owner(owner_key, source_id, spec=spec)
        for dataset_id in sorted(listed):
            try:
                refused += filter(None, [copy_for_a_copy(owner_key, ukey, dataset_id)])
            except FilesNotCopied as error:
                logger.warning("The dataset %s of %s could not be copied", dataset_id, source_id, exc_info=True)
                refused.append(str(error))
        refused += ensure_dataflow_datasets_installed(ukey, spec)
    except Exception:  # noqa: BLE001 - the copy then says which dataset it misses
        logger.exception("The datasets of %s could not be brought into its copy %s", source_id, copy_id)
    return refused


def _bring_results(user, source_id: str, copy_id: str, saved: List[OutputRef], *, sent=frozenset(),
                   tab=(), sign_in: Optional[str] = None, guests=None) -> List[str]:
    """Give *copy_id*, the copy *user* just made of the dataflow *source_id*,
    a record of its own of each result that one shows them
    (``reopen.copy_results``), once its saved outputs *saved* are recorded,
    those of the nodes *sent* named by its request; and one of each of *tab*,
    the results the page that asked, signed in as *sign_in*, computed for
    itself. Of *guests*, a hosted guest's own copy of that dataflow, which
    *user* takes over, come those it shows: its own, and the dataflow's. What
    each result holds is copied into *user*'s account, and the
    files its rows name, in the runs' folders of the members whose runs made
    it, come there too (``carry.bring``). Best effort, as the copy is made by
    then: the words of each result left out as its files could not be
    copied, or of what stopped them all, a sandbox that does not answer among
    it."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import kept, reopen

    refused: List[str] = []
    ukey, name = _user_dir_key(user), "the dataflow"
    try:
        dataflow = db.session.get(Project, source_id)
        if dataflow is None:
            return refused
        source, name = guests or dataflow, dataflow.name
        members = [key for each in dict.fromkeys((source.id, source_id)) for key in kept.members_keys(each)]
        left: list = []

        def bring(runs) -> bool:
            # A result names the folders of those it was made from too.
            if any(each <= runs for each in left):
                return False
            try:
                carry.bring(members, ukey, [], name=name, runs=runs)
            except carry.FilesNotCopied as error:
                left.append(runs)
                refused.append(str(error))
                return False
            return True

        if not reopen.copy_results(
            user, source, copy_id, storage.read_spec(ukey, copy_id) or {}, saved,
            sent=sent, tab=tab if sign_in else (), sign_in=sign_in, bring=bring,
            copier=kept.OWNER_ONLY if guests is not None else None,
        ):
            refused.append(carry.files_not_copied(name))
    except Exception as error:  # noqa: BLE001 - the copy then makes them again
        logger.exception("The results of %s could not be brought into its copy %s", source_id, copy_id)
        db.session.rollback()
        refused.append(carry.files_not_copied(name, error))
    return refused


def _copy_saved_outputs(
    source_key: str, source_id: str, *, target_key: str, target_id: str, target_name: str,
    only: Optional[Dict[str, str]] = None,
) -> List[OutputRef]:
    """Give *target_id*, the account *target_key*'s copy of *source_id*'s
    dataflow, which the account *source_key* owns (the same account or
    another), the saved outputs *source_id* records, and return those
    recorded. *only*, ``{node id: output name}``, keeps those of its nodes
    whose saved output is still that one.

    A node's computed dataset is copied as a scenario drop copies one: its
    folder, from the source account's store into the target's, with its files
    linked, its manifest naming the copy's node and dataflow
    (``datasets/install/copy.py``). An output read from an installed dataset
    is the copy's too when the copy's account holds that dataset, since the
    copy's spec names it. Neither is installed again from the sandbox's
    artifacts, which may be gone, and an output with no file left stays out.
    Each project is read or written under its own spec lock, one at a time
    (#941). Into another account, what the copied datasets' rows need beyond
    their tables comes too (``carry.bring``): the runs' folders
    they name, copied into its media folder under the same names, each file
    its own, the collections they name under their own ids, and each row's
    ``path`` pointed at its copy of the file, before any output is recorded.
    Where the outputs' files cannot be copied, their folders or what their
    rows need, a full disk among the reasons, none of the datasets placed
    stays and no output is recorded: it raises ``carry.FilesNotCopied``,
    whose words name the copied dataflow and say why.
    """
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.install import copy as dataset_copy
    from utk_curio.backend.app.datasets.install.installer import InstallerError, computed_dataset_id

    staged = []
    entries: Dict[str, dict] = {}
    placed_folders: list = []
    try:
        with storage.spec_write_lock(source_key, source_id):
            spec = storage.read_spec(source_key, source_id)
            manifest = storage.read_manifest(source_key, source_id) or {}
            name = manifest.get("name") or "the dataflow"
            refs = _output_refs_from_manifest(manifest)
            if only is not None:
                refs = [ref for ref in refs if only.get(ref.node_id) == ref.filename]
            for ref in storage.readable_saved_outputs(source_key, source_id, refs, spec=spec):
                computed = f"{computed_dataset_id(ref.node_id, source_id)}@1"
                if (dataset_dir(source_key, computed) / "manifest.json").is_file():
                    try:
                        staged.append(dataset_copy.stage_computed_copy(
                            source_key, computed, target_key=target_key, node_id=ref.node_id,
                            dataflow_id=target_id, dataflow_name=target_name, name=name,
                        ))
                    except InstallerError as exc:
                        logger.warning(
                            "Saved output %s of node %s in %s could not be copied into %s: %s",
                            ref.filename, ref.node_id, source_id, target_id, exc,
                        )
                        continue
                entries[ref.node_id] = next(
                    entry for entry in manifest.get("outputs") or []
                    if isinstance(entry, dict) and entry.get("node_id") == ref.node_id
                )
        if not entries:
            return []
        with storage.spec_write_lock(target_key, target_id):
            try:
                while staged:
                    copy = staged.pop(0)
                    placed_folders.append(dataset_copy.place_staged_copy(target_key, copy, name=name).dest)
                carry.bring([source_key], target_key, placed_folders, name=name)
            except Exception:
                # Whatever stopped the copy: none of the datasets placed stays.
                dataset_copy.forget_placed(target_key, placed_folders)
                raise
            refs = [
                OutputRef(node_id=node, filename=entry["filename"], data_type=entry.get("data_type"))
                for node, entry in entries.items()
            ]
            restored = storage.readable_saved_outputs(
                target_key, target_id, refs, spec=storage.read_spec(target_key, target_id),
            )
            storage.record_outputs(target_key, target_id, [entries[ref.node_id] for ref in restored])
    finally:
        for copy in staged:
            dataset_copy.discard_staged_copy(copy)
    return restored


# ---------------------------------------------------------------------------
# The dataflow's history (``collaboration/history.py``)
# ---------------------------------------------------------------------------

#: What anyone but the owner and the editors the owner invited is told.
HISTORY_WATCHER_REFUSAL = "Only the owner and the editors the owner invited see this dataflow's history."
#: What anyone but the owner is told who would clear it.
HISTORY_CLEAR_REFUSAL = "Only the owner can clear this dataflow's history."


def _history_of(user, project_id: str, *, clears: bool = False, make: bool = False):
    """The dataflow whose history *user* reads or changes, its owner's
    storage key and *user*'s role in it: the owner's and invited editors'
    alone, and clearing it the owner's (``access.room_role``). A watcher is
    refused, as is anyone for a dataflow that is gone.

    A hosted guest's history of a dataflow every guest opens is its own copy's
    (``visitor_copies.py``), whose room it owns: a change to it makes the copy
    when there is none (*make*), and a read of a copy not made yet is ``None``
    for the dataflow, which has none of its own yet. The history of a hosted
    guest's own new dataflow is that dataflow's, whose room it owns. Any
    other dataflow's history a hosted guest only watches."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project

    project = db.session.get(Project, project_id)
    if project is None:
        if visitor_copies.own_new(user, project_id) is not None:
            return project_id, _user_dir_key(user), access.OWNER
        raise repo.NotFoundError(f"Project {project_id} not found")
    if visitor_copies.copies_for(user) and visitor_copies.every_guest_opens(project):
        copy = visitor_copies.own_copy(user, project, make=make)
        return (copy.id if copy is not None else None), _user_dir_key(user), access.OWNER
    role = access.room_role(user, project)
    if role not in access.EDIT_ROLES:
        raise ProjectError(access.watcher_refusal(project, HISTORY_WATCHER_REFUSAL), 403)
    if clears and role != access.OWNER:
        raise ProjectError(HISTORY_CLEAR_REFUSAL, 403)
    return project_id, _owner_user_dir_key(project), role


def _history_to_change(user, project_id: str) -> tuple[str, str]:
    """The dataflow whose history *user* changes, and its owner's storage
    key (:func:`_history_of`): a hosted guest's own copy, made now when there
    is none."""
    own, ukey, _role = _history_of(user, project_id, make=True)
    if own is None:
        raise ProjectError("This dataflow's history could not be started.", 409)
    return own, ukey


def _history_person(user) -> dict:
    """*user* as a point of the history names a person."""
    return {"kind": "person", "account": str(user.id), "name": user.name or user.username}


def _history_names(ukey: str, rows: list) -> None:
    """Name who made each of *rows* (versions or entries, each with a ``by``)
    as the drawer lists them: a person by their name, an agent by its own
    and the account that asked it. An agent's version with no name of its
    own is named so."""
    from utk_curio.backend.app.agents import service as agents_service
    from utk_curio.backend.app.users.models import User as UserModel

    accounts: dict = {}
    agents: dict = {}

    def account_name(account) -> Optional[str]:
        if account not in accounts:
            user = db.session.get(UserModel, int(account)) if str(account).isdigit() else None
            accounts[account] = (user.name or user.username) if user is not None else None
        return accounts[account]

    def agent_name(coord: str) -> str:
        if coord not in agents:
            try:
                bundle = agents_service.read_definition_bundle_anywhere(ukey, coord)
            except Exception:  # noqa: BLE001 - an agent no catalog holds is named by its coordinate
                bundle = None
            manifest = (bundle or {}).get("manifest") if isinstance(bundle, dict) else None
            agents[coord] = (manifest or {}).get("name") or coord
        return agents[coord]

    for row in rows:
        by = row.get("by")
        if not isinstance(by, dict):
            continue
        named = dict(by)
        if not named.get("name") and named.get("account") is not None:
            named["name"] = account_name(named["account"])
        if named.get("agent"):
            named["agentName"] = agent_name(str(named["agent"]))
            if "preview" in row and not row.get("what"):
                row["what"] = history_author(named)
            if "preview" not in row and row.get("kind") == "edit" and not row.get("label"):
                row["label"] = named["agentName"]
        row["by"] = named


def history_author(by: dict) -> Optional[str]:
    """Who made a version or an entry, its ``by`` named by
    :func:`_history_names`, as the drawer names them: a person by their name,
    an agent by its own and the account that asked it ("Node Builder, asked
    by Ana")."""
    agent, asked = by.get("agentName"), by.get("name")
    if not agent:
        return asked or None
    return f"{agent}, asked by {asked}" if asked else agent


def _history_errors(change: Callable[[], dict]) -> dict:
    """*change*'s answer, its refusal a :class:`ProjectError`."""
    from utk_curio.backend.app.collaboration import history

    try:
        return change()
    except history.HistoryError as exc:
        raise ProjectError(str(exc), exc.status) from exc


def project_history(user, project_id: str) -> dict:
    """The dataflow's versions as its Provenance drawer lists them, the one on
    the canvas, and whether *user* may clear the history (its owner)."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects import access

    own, ukey, role = _history_of(user, project_id)
    if own is None:
        return {"versions": [], "head": None, "kept": False, "canClear": False}
    listed = history.versions(ukey, own)
    _history_names(ukey, listed["versions"])
    return {**listed, "kept": history.has_points(ukey, own), "canClear": role == access.OWNER}


def node_entries(ukey: str, project_id: str, node_id: str, *, code: Optional[str] = None) -> dict:
    """The node's runs and edits as its Provenance drawer lists them, each
    with its code and named after who made it, and the one its next entry
    descends from: what the drawer and the agents' node.history.read read."""
    from utk_curio.backend.app.collaboration import history

    listed = history.entries(ukey, project_id, node_id, code=code)
    _history_names(ukey, listed["entries"])
    return listed


def node_history(user, project_id: str, node_id: str) -> dict:
    """The node's runs and edits as its Provenance drawer lists them
    (:func:`node_entries`), to *user*."""
    own, ukey, _role = _history_of(user, project_id)
    if own is None:
        return {"entries": [], "current": None}
    spec = dataflow_docs.read(ukey, own) or {}
    node = next((n for n in (spec.get("dataflow") or {}).get("nodes") or []
                 if isinstance(n, dict) and n.get("id") == node_id), None)
    code = node.get("content") if isinstance(node, dict) and isinstance(node.get("content"), str) else None
    return node_entries(ukey, own, node_id, code=code)


def record_run(user, project_id: str, node_id: str, body: dict) -> dict:
    """A run of the node on *user*'s tab, as its entry and its point. A page
    sends one for each view it draws, so it makes no copy for a hosted guest
    who has none: they changed nothing and computed nothing yet, and it is
    recorded nowhere, as their nodes' outcomes are (``/nodeRuntime``)."""
    from utk_curio.backend.app.collaboration import history

    own, ukey, _role = _history_of(user, project_id)
    if own is None:
        return {}
    code = body.get("code") if isinstance(body.get("code"), str) else ""
    inputs = body.get("inputs") if isinstance(body.get("inputs"), list) else []
    outputs = body.get("outputs") if isinstance(body.get("outputs"), list) else []
    return _history_errors(lambda: history.note_run(
        ukey, own, _history_person(user), node_id, inputs=inputs, outputs=outputs,
        start_time=str(body.get("startTime") or ""), end_time=str(body.get("endTime") or ""), code=code,
    ))


def record_edit(user, project_id: str, node_id: str, body: dict) -> dict:
    """An edit *user* made in the node's body (a Map Editor's), named by its
    ``label``, which made the ``code`` it names."""
    from utk_curio.backend.app.collaboration import history

    own, ukey = _history_to_change(user, project_id)
    code = body.get("code") if isinstance(body.get("code"), str) else None
    return _history_errors(lambda: history.note_edit(
        ukey, own, _history_person(user), node_id, str(body.get("label") or "").strip() or "Edit", code=code,
    ))


def dataflow_categories(project_id: str, *, user=None) -> dict:
    """The dataflow's categories as it is now (its source, and what its nodes
    make of it), which the canvas title shows, read as a load serves them
    (:func:`load_project`). No tab saves the dataflow, whose answer carried
    them: every tab of it asks again as it changes, the owner's, an invited
    editor's and a watcher's, as anyone who opens its link reads it
    (:func:`_opened_by_link`). A hosted guest's canvas (*user*) shows those
    of its own copy, once it has one (``visitor_copies.py``), and those of
    its own new dataflow, which no one else opens."""
    if user is not None and visitor_copies.own_new(user, project_id) is not None:
        return _categories(user, project_id, visitor_copies.spec_of(project_id))
    project, _ukey = _opened_by_link(project_id)
    ukey, shown = visitor_copies.worked_on(user, project)
    spec = _without_history(_with_effective_packages(dataflow_docs.read(ukey, shown), ukey, shown))
    return _categories(project.owner, project_id, spec)


def record_saved(user, project_id: str) -> dict:
    """File > Save: a version named Saved, with the dataflow's file written
    first, so what reads the file (the Scenario Catalog among them) has every
    change the server holds, as a save wrote it. Answered with the dataflow's
    categories as it is now (its source, and what its nodes make of it), which
    the canvas title shows, as a save's answer carried them."""
    from utk_curio.backend.app.collaboration import history

    if visitor_copies.copies_for(user):
        raise ProjectError(GUEST_SAVE_REFUSAL, 403)
    _own, ukey, _role = _history_of(user, project_id)
    dataflow_docs.flush(project_id)
    answer = _history_errors(lambda: history.saved(ukey, project_id, _history_person(user)))
    return {**answer, "categories": dataflow_categories(project_id)}


def put_back_version(user, project_id: str, point_id: str) -> dict:
    """Put the version back on the canvas, for every tab."""
    from utk_curio.backend.app.collaboration import history

    own, ukey = _history_to_change(user, project_id)
    return _history_errors(lambda: history.put_back(ukey, own, point_id, _history_person(user)))


def write_node_code(user, project_id: str, node_id: str, body: dict) -> dict:
    """Put code back in the node (a put-back, the Map Editor's Undo or Redo)
    only if the node still holds the code it began from."""
    from utk_curio.backend.app.collaboration import history

    own, ukey = _history_to_change(user, project_id)
    expect, code = body.get("from"), body.get("code")
    if not isinstance(expect, str) or not isinstance(code, str):
        raise ProjectError("Send the code the node holds (from) and the code to put back (code).", 400)
    label = str(body.get("label") or "").strip() or "Code put back"
    return _history_errors(lambda: history.write_code(
        ukey, own, _history_person(user), node_id, expect=expect, code=code, label=label,
    ))


def change_dataflow(user, project_id: str, body: dict) -> dict:
    """A program's change (``changes.py``): what it wants (``to``) in place of
    what it read (``from``), made on the dataflow as it is now, all of it or
    none, as one version named ``label``. The names in the texts it leaves
    alone follow the connections it takes out (``followed_names.py``). Answers
    with the dataflow then."""
    from utk_curio.backend.app.collaboration import doc_mapping, history
    from utk_curio.backend.app.projects import changes, followed_names
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.common.autk_data_compiler import AutkCompileError

    own, ukey = _history_to_change(user, project_id)
    label = str(body.get("label") or "").strip() or "Changed by a program"
    # Before the lock, which reading the saved outputs takes.
    rewires = changes.rewires(body.get("from"), body.get("to"))
    kinds = followed_names.output_kinds(user, ukey, own, dataflow_docs.read(ukey, own)) if rewires else {}

    def made() -> dict:
        with storage.spec_write_lock(ukey, own), history.holding(ukey, own):
            live = dataflow_docs.live(ukey, own)
            flow = changes.landed(body.get("from"), body.get("to"), live.get("dataflow") or {})
            try:
                followed_names.follow(live.get("dataflow") or {}, flow, lambda: kinds, packages=TemplateGrammars.for_account(ukey))
            except AutkCompileError as exc:
                raise history.HistoryError(f"Nothing was changed. {exc}", 503) from exc
            dataflow_docs.put(ukey, own, {**live, "dataflow": flow}, over=live,
                              actor=dataflow_docs.person(_user_dir_key(user), "change"),
                              point={"kind": history.EDIT, "what": label, "by": _history_person(user)})
            return {"dataflow": doc_mapping.owned(dataflow_docs.live(ukey, own)["dataflow"])}

    return _history_errors(made)


def clear_history(user, project_id: str, point_id: str) -> dict:
    """The owner clears the history before the version *point_id*: a hosted
    guest, its own copy's."""
    from utk_curio.backend.app.collaboration import history

    own, ukey, _role = _history_of(user, project_id, clears=True)
    if own is None:
        raise repo.NotFoundError(f"Version {point_id} not found")
    return _history_errors(lambda: history.clear_before(ukey, own, point_id))

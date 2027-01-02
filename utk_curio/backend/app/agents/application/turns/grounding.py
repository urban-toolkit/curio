"""Grounding context and gates for generated content: catalog refs, session evidence, source resolvers, dataset paths, secrets, egress budgets, remedies.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextvars
import functools
import logging
import re
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from typing import Callable

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.repositories import project_agents
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import catalog as agents_catalog
from utk_curio.backend.app.agents.application import dataset_resolution as agents_dataset_resolution
from utk_curio.backend.app.agents.application.proposals import acquire as agents_acquire
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.solve import budgets as agents_budgets
from utk_curio.backend.app.agents.application.turns import roster as agents_roster
from utk_curio.backend.app.agents.domain import content as agents_content
from utk_curio.backend.app.agents.domain import document_validation
from utk_curio.backend.app.agents.domain.counts import count_label
from utk_curio.backend.app.datasets.domain.code_refs import collection_ids_in_code, dataset_ids_in_code
from utk_curio.backend.app.datasets.domain.constants import is_layer_group_id, layer_group_kind
from utk_curio.backend.app.datasets.domain.layer_group import group_base_title, ids_read, layer_group_formats
from utk_curio.backend.app.datasets.domain.provenance import catalog_item_is_computed_provenance
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.execution import document_call, workflow_spec
from utk_curio.backend.app.execution.code_references import (
    effective_value, is_picked, normalize_widgets, picked_choices, resolve_references, waits_for_data,
)
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.agents.domain import agent_text

log = logging.getLogger(__name__)


def _dataset_path_topup(
    project_id: str, user_obj, mapping: dict, ids: list, formats: dict | None = None,
    unavailable: dict | None = None, failed: dict | None = None, *, by: str | None = None,
) -> dict:
    """Resolve dataset ids *mapping* does not have, as *user_obj*.

    A Solve's job holds no request context, so it looks a dataset's path up
    as the acting user, which it holds from its start, when a round's code
    reads it (dev/132, which closed dev/131 F4: a dataset that appeared
    DURING the session, the user importing the file a portal row's steps
    described or installing one from the catalog, had no path inside the
    running job). Nothing is looked up before a round reads it: on a pip
    install a lookup downloads a shipped dataset the pip package leaves out.
    Each path is kept in *mapping*, so an id costs one lookup per session.
    *formats*, when given, is filled with how each id it resolves is read,
    and *unavailable* with why each id whose download failed could not be
    had (``resolve_execution_paths``).

    *failed*, when given, is the Solve's own record of the downloads that
    failed in its run (``left_out_files.keeping``), which the lookup runs
    in, under *by*, the node whose round it is: a file whose download failed
    is not downloaded again, the lookup giving the first failure's reason to
    *unavailable* at once, until the file is in place, saved by hand where
    that reason says, which the lookup then reads; a download that fails now
    joins the record.
    """
    missing = [i for i in ids if i and i not in mapping]
    if not missing or user_obj is None:
        return mapping
    problems: dict | None = None if unavailable is None else {}
    try:
        from utk_curio.backend.app.datasets.application.catalog_service import (
            DatasetCatalogService,
        )
        from utk_curio.backend.app.datasets.infrastructure import left_out_files

        read_as = {} if formats is None else {"formats": formats}
        if problems is not None:
            read_as["unavailable"] = problems
        with left_out_files.keeping(failed, by=by):
            resolved = DatasetCatalogService(user_obj).resolve_execution_paths(
                missing, dataflow_id=project_id, **read_as
            ) or {}
    except Exception:  # noqa: BLE001 — an unresolvable id fails loudly IN the sandbox
        log.warning("Could not top up catalog paths for project %s", project_id,
                    exc_info=True)
        return mapping
    for dataset_id, path in resolved.items():
        mapping[str(dataset_id)] = path
    if unavailable is not None:
        for dataset_id, reason in (problems or {}).items():
            unavailable.setdefault(dataset_id, reason)
    return mapping


def _dataset_ids_in(codes: list) -> list[str]:
    """Every Data Catalog id these codes reference, through
    ``curio_data_path("<id>")`` or ``curio_load_collection("<id>")``: the ids
    Play maps (``code_refs.dataset_ids_in_code``), since a collection's loader
    reads its index through the same path map (#597)."""
    out: list[str] = []
    for code in codes:
        for dataset_id in dataset_ids_in_code(code):
            if dataset_id not in out:
                out.append(dataset_id)
    return out


def _session_dataset_paths(
    project_id: str, user_obj, mapping: dict, codes: list, formats: dict | None = None,
    unavailable: dict | None = None, *, failed: dict | None = None, by: str | None = None,
) -> dict:
    """The paths *codes* need: those *mapping*, the Solve's, holds, and the
    others looked up now (:func:`_dataset_path_topup`), when a round's code
    reads them, and kept there.

    With *formats*, a layer group the codes name gets its layers' paths, and
    *formats* its entry and its layers' (``layer_group_formats``), so
    ``curio_load_data("<group id>")`` runs as on Play. A group's id has no
    path to keep, so it is resolved again for each run; every other dataset
    is read by its path alone, as before. *unavailable*, when given, gets
    why each id whose file failed to download could not be had, which the
    run reports for the node that reads it (``runner.run_through_node``),
    and *failed*, the Solve's record of its failed downloads, keeps those
    for its run, under *by*, the node whose round it is, so no later round
    downloads one again until its file is in place."""
    ids = _dataset_ids_in(codes)
    found: dict | None = None if formats is None else {}
    if ids:
        _dataset_path_topup(project_id, user_obj, mapping, ids, found, unavailable, failed, by=by)
    if formats is None:
        return _filter_dataset_paths(mapping, codes)
    groups = layer_group_formats(ids, found)
    formats.update(groups)
    return _filter_dataset_paths(mapping, codes, groups)


def _filter_dataset_paths(mapping: dict, codes: list, formats: dict | None = None) -> dict:
    """The subset of a precomputed mapping that *codes* reference, with the
    layers of each layer group they name whose entry *formats* holds. Pure,
    so a worker thread can call it."""
    if not mapping:
        return {}
    out: dict = {}
    for code in codes:
        for dataset_id in ids_read(dataset_ids_in_code(code), formats or {}):
            if dataset_id in mapping:
                out[dataset_id] = mapping[dataset_id]
    return out


def _exec_dataset_paths(
    project_id: str, *codes: str, formats: dict | None = None, unavailable: dict | None = None,
    user=None,
) -> dict:
    """dev/115: the ``{datasetId: absolutePath}`` mapping the sandbox needs for
    every ``curio_data_path("<id>")`` and ``curio_load_collection("<id>")`` call
    in *codes* — resolved the way ``/processPythonCode`` resolves it
    (``resolve_execution_paths``, contained paths only). Fail-open to ``{}``:
    an unmapped id raises a clear per-id error inside the sandbox, which the
    correction loop then sees. Looked up as *user*, the account a request
    took, for a lookup on a thread that holds no request (validate-node's
    and a Run node's, on the thread their run runs on, where a download says
    how far it has come), else as the request's (``g.user``); a Solve's
    rounds keep their paths for the Solve instead (:func:`_session_dataset_paths`).
    *formats*, when given, gets the entries of the layer groups the
    codes name and of their layers, as :func:`_session_dataset_paths` gives
    them, and *unavailable* why each id whose file failed to download could
    not be had, which the run reports for the node that reads it."""
    ids = _dataset_ids_in(list(codes))[:32]
    if not ids:
        return {}
    try:
        from flask import g, has_request_context

        from utk_curio.backend.app.datasets.application.catalog_service import (
            DatasetCatalogService,
        )

        if user is None:
            user = getattr(g, "user", None) if has_request_context() else None
        found: dict = {}
        read_as = {} if formats is None else {"formats": found}
        if unavailable is not None:
            read_as["unavailable"] = unavailable
        resolved = DatasetCatalogService(user).resolve_execution_paths(
            ids, dataflow_id=project_id, **read_as
        )
        if formats is not None:
            formats.update(layer_group_formats(ids, found))
        return dict(resolved or {})
    except Exception:  # resolution must never fail a validation run
        log.warning(
            "Could not resolve dataset paths for a validation run (project %s)",
            project_id, exc_info=True,
        )
        return {}


def _collections_key(user_key: str, user=None) -> str:
    """The key a run's collections are looked up under: that of *user*, the
    account that asked (``node_exec.exec_user_key``), as Play's and an
    agent's Run node's, so what the run derives goes to that account's media
    folder and the dataflow's collections are read from the store that holds
    them; *user_key*, the dataflow's store, for a run no account asked for."""
    from utk_curio.backend.app.execution.node_exec import exec_user_key

    return exec_user_key(user) or user_key


def _solve_collections(catalog_ids: dict) -> dict:
    """The collections a Solve starts from: ``{datasetId: None}`` for each of
    *catalog_ids*, a Solve's grounding base's, which say each dataset's
    format, that is no collection, so a run that names it looks nothing up
    (:func:`_collection_topup`). A collection is looked up only when a
    round's code reads it (:func:`_session_collections`): a lookup of one of
    a bucket this deployment mounts mounts its bucket
    (``exec_collections.resolve_collections``)."""
    return {str(i): None for i, ref in (catalog_ids or {}).items() if getattr(ref, "format", "") != "collection"}


def _collection_topup(project_id: str, user_key: str, user_obj, mapping: dict, ids: list) -> dict:
    """The collections twin of :func:`_dataset_path_topup`: look up, as
    *user_obj* under its key, the ids *mapping* holds no answer for, each
    collection the first time a round's code reads it, one added while the
    Solve runs among them, and keep each answer in it, None for an id that
    is no collection the account reads. It runs on the thread that starts a
    run's attempt, which a Solve gives the app's context and the asker's
    sign-in. A miss is kept too, unlike a dataset path's: every
    ``curio_load_data`` id may name a collection, so an id costs one lookup
    per session, not one per attempt."""
    missing = [i for i in ids if i and i not in mapping]
    if not missing:
        return mapping
    try:
        from utk_curio.backend.app.discovery.application.exec_collections import resolve_collections

        found = resolve_collections(missing, _collections_key(user_key, user_obj), user=user_obj, dataflow_id=project_id)
    except Exception:  # noqa: BLE001 - an unresolved collection fails loudly IN the sandbox
        log.warning("Could not top up the collections of project %s", project_id, exc_info=True)
        return mapping
    for dataset_id in missing:
        mapping[dataset_id] = found.get(dataset_id)
    return mapping


def _session_collections(
    project_id: str, user_key: str, user_obj, mapping: dict, codes: list,
) -> tuple[dict, str | None]:
    """The collections twin of :func:`_session_dataset_paths`: ``(collections,
    media_dir)`` for a run's attempt. The collections *codes* read come from
    the Solve's mapping, which starts with the ids that are no collection
    (:func:`_solve_collections`), each looked up the first time a round's
    code reads it (:func:`_collection_topup`); *media_dir* is the media
    folder of the account that asked. The ids are those
    ``resolve_spec_collections`` finds in the same codes, within the same
    cap."""
    from utk_curio.backend.app.discovery.application.exec_collections import media_dir_for

    ids = collection_ids_in_code("\n".join(str(code or "") for code in codes))
    if ids:
        _collection_topup(project_id, user_key, user_obj, mapping, ids)
    found = {dataset_id: mapping[dataset_id] for dataset_id in ids if mapping.get(dataset_id)}
    return found, media_dir_for(_collections_key(user_key, user_obj))


def _exec_collections(project_id: str, user_key: str, *codes: str) -> tuple[dict, str | None]:
    """The collections twin of :func:`_exec_dataset_paths`: ``(collections,
    media_dir)`` for *codes*, looked up as the request's account under its
    key (:func:`_collections_key`). Needs the request context, which a
    validate-node stream holds where each attempt starts; the thread the
    attempt runs on is handed them."""
    from utk_curio.backend.app.discovery.application.exec_collections import resolve_exec_collections

    user = agents_askers.person()
    return resolve_exec_collections(
        "\n".join(str(code or "") for code in codes), _collections_key(user_key, user),
        user=user, dataflow_id=project_id,
    )


def _ungrounded_remedy(attachment_id: str | None = None, *, name: str | None = None) -> str:
    """The ONE sentence an ``ungrounded-source`` failure ends with (dev/126).

    Discovery is initiated at the node, so the sentence names the agent that
    finds the node's datasets: *name*, as its manifest gives it, or the shipped
    card that declares ``dataset.discover``; and with *attachment_id*, the
    node's own attachment of it."""
    finder = name or agents_spec_reads._shipped_name_declaring("dataset.discover") or "an agent that finds datasets"
    if attachment_id:
        return f"; open {finder} on this node to pick a source, or give the path"
    return f"; resolve the source with {finder} (attach it to this node) or give the path"


def _source_missing_remedy(remedy: dict | None) -> str:
    """The sentence a ``source-missing`` failure ends with (dev/116), written
    to be appended as it is (:func:`_then_sentence`): it starts with a capital
    and ends with its full stop."""
    if isinstance(remedy, dict) and remedy.get("kind") == "connection-key" and remedy.get("host"):
        return f"Add a connection key for {remedy['host']} (API Settings, API keys), then Solve again."
    if isinstance(remedy, dict) and remedy.get("kind") == "use-connection-key" and remedy.get("host"):
        name = f' "{remedy["name"]}"' if remedy.get("name") else ""
        return f"A connection key{name} is saved for {remedy['host']}. Solve again so the builder uses it."
    return "Provide what it names (a key, a path or a URL), then Solve again."


def _then_sentence(text: str, sentence: str) -> str:
    """*text*, then *sentence*: *text* ends its own sentence first, with a
    full stop unless it already has one."""
    text = text.rstrip()
    if not text:
        return sentence
    return f"{text}{'' if text.endswith(('.', '!', '?', '…')) else '.'} {sentence}"


class UnavailableRows(list):
    """The Data Catalog rows a read that failed gives
    (:func:`_catalog_rows_for_discovery`): none, told apart from a listing
    that holds no dataset (:func:`rows_unavailable`)."""


def rows_unavailable(rows) -> bool:
    """Whether *rows*, Data Catalog rows a Dataset Finder is shown, are the
    rows of a read that failed (:class:`UnavailableRows`), so a later read
    may give them; a listing that holds no dataset was read."""
    return isinstance(rows, UnavailableRows)


def _catalog_rows_for_discovery(user_key: str, project_id: str, *, user=None) -> list[dict]:
    """The project's Data Catalog rows, resolved WHILE A REQUEST CONTEXT EXISTS,
    as the request's account lists them, or as *user* when given: the
    dataflow's owner, whose datasets an editor's pick asks her to add.

    dev/126, learned from dev/123's field finding: ``catalog.search`` rides the
    request context (the datasets domain is user-object keyed), and a detached
    Solve job has none — so the rows are listed at the entry point and handed
    to the discovery delegate. Empty on failure (:class:`UnavailableRows`):
    the delegate is then TOLD the catalog was unavailable rather than left to
    imagine it.

    Every row of the listing: the delegate is shown the first of them
    (``delegates._dataset_discover_inputs``), and its candidates, like a
    selection, are checked against all of them (:func:`_grounded_catalog_rows`).
    """
    try:
        return tools._catalog_listing_rows(user_key, project_id, {}, user=user)
    except Exception:  # noqa: BLE001
        log.warning("Data Catalog listing unavailable for project %s", project_id,
                    exc_info=True)
        return UnavailableRows()


def _node_grounded_literal(node: dict, ctx, *, extra_texts=()) -> str | None:
    """The literal that ALREADY grounds this node's source, or None (dev/126).

    Deliberately narrow. Only human-authored text counts — the node's own goal,
    the dataflow's mission and the user's message — never the node's current
    content: a path the model wrote is what the DEC-072 gate exists to refuse,
    and letting it stand in here would ground a node on its own hallucination.
    A batch's grounding context is shared by every target node, so the scan is
    over THIS node's texts rather than over the context's own path set.
    """
    if ctx is None:
        return None
    texts = [str(node.get("goal") or ""), *[str(t or "") for t in extra_texts]]
    joined = " ".join(texts)
    for path in sorted(source_grounding.user_paths(texts)):
        return path
    for dataset_id in sorted(getattr(ctx, "catalog_ids", None) or {}):
        if dataset_id and dataset_id in joined:
            return f'curio_data_path("{dataset_id}")'
    for url in sorted(getattr(ctx, "verified_urls", None) or {}):
        if url and url in joined:
            return url
    if source_grounding.synthetic_requested(texts):
        return "synthetic data (the goal asks for it)"
    return None


def _project_grounded_literal(ctx) -> str | None:
    """Project-wide grounding: the Data Catalog the content child is handed.

    dev/126: the catalog IS a grounded source (``DEC-072``) — the child gets
    its rows and the gate accepts the row it loads — so a project that holds
    datasets grounds a FIRST attempt without a review gate. It is not evidence
    about this node, so it ranks below a pending candidates card, and when the
    catalog turns out not to cover the node the ROUND says so and discovery is
    initiated on that evidence instead of on a guess.

    Only for a node with no Dataset Finder of its own: the listing holds every
    dataset Curio ships, so a node with one is grounded by what may be its
    own source alone (:func:`_dataflow_grounded_literal`).
    """
    catalog = getattr(ctx, "catalog_ids", None) or {}
    if catalog:
        return f"the project's Data Catalog ({count_label(len(catalog), 'dataset')})"
    return None


def _first_attempt_literals(
    spec: dict | None, node: dict, ctx, *, user_key: str, extra_texts=(),
) -> tuple[str | None, str | None]:
    """``(grounded literal, project literal)``: what grounds a first attempt
    at *node*, in the two ranks ``dataset_resolution.node_source_state``
    reads. The first outranks candidates that await the user: what the
    node's own words name (:func:`_node_grounded_literal`) and, for a node
    with a Dataset Finder of its own, the source the user gave the node
    itself (:func:`_node_own_source`). The second ranks below them: for such
    a node, what may be its source in its dataflow and in the chat that asked
    (:func:`_dataflow_grounded_literal`); a node with nothing of either asks
    its Finder before any round. Any other node is grounded by the Data
    Catalog its builder is handed (:func:`_project_grounded_literal`), and
    discovery, which gives it a Finder, starts once its rounds are refused
    for its source.

    A data-loading node that names datasets of which the asker's listing
    holds none (``GroundingContext.named_itself``, or, for a node that names
    none itself, the choices of its widget an input picks for,
    :func:`_names_none_held`) is grounded by neither rank: nothing it does
    not name stands in for what it names, so its Finder is asked before any
    round, with or without one of its own, and the user's pick on its card,
    or a change of what the node names, is the way on."""
    if _names_none_held(ctx):
        return None, None
    literal = _node_grounded_literal(node, ctx, extra_texts=extra_texts)
    node_id = str(node.get("id") or "")
    finder = agents_dataset_resolution.finder_attachment(spec, node_id, user_key=user_key)
    if finder is None:
        return literal, _project_grounded_literal(ctx)
    since = agents_dataset_resolution.held_while_waiting(finder.get(agents_dataset_resolution.RECORD_KEY))
    return literal or _node_own_source(node, ctx, since=since), _dataflow_grounded_literal(node, ctx)


def planned_sources(user_key: str, project_id: str, spec: dict, nodes: list) -> list[tuple[dict, str | None]]:
    """Each data-loading node of *nodes*, which a plan just added to *spec*,
    with what settles its source before its first attempt, as a Solve, which
    reads no chat, finds it (:func:`_first_attempt_literals`); None when
    nothing does, so its Dataset Finder is asked for one."""
    templates = agents_roster._roster_templates(user_key, project_id)
    loaders = {str(node["id"]): node for node in nodes if source_grounding.loads_dataset(node.get("type"), templates)}
    if not loaders:
        return []
    base = _solve_grounding_base(user_key, project_id, spec, loaders, list(loaders))
    task = str((spec.get("dataflow") or {}).get("task") or "")
    found = []
    for node in loaders.values():
        goal = str(node.get("goal") or "")
        ctx = _grounding_context(
            user_key, project_id, {}, node_type=node.get("type"), base=base, extra_texts=(goal, task),
            is_data_loading=True, request_texts=(goal,), names_of=_names_unless_picked(spec, node, user_key=user_key),
        )
        own, other = _first_attempt_literals(spec, node, ctx, user_key=user_key, extra_texts=(task,))
        found.append((node, own or other))
    return found


def _what_it_loads(ctx) -> frozenset:
    """The datasets #1673's rule reads of the node of the grounding context
    *ctx*: those it names itself (``GroundingContext.named_itself``); for a
    node that names none itself, the choices of its widget an input picks
    for (``GroundingContext.named``), one of which it loads. Those choices
    count for nothing beside an id the node names itself: one the listing
    holds hides no id the node names, and one it does not adds none."""
    return getattr(ctx, "named_itself", None) or getattr(ctx, "named", None) or frozenset()


def _names_none_held(ctx) -> bool:
    """Whether the node of the round's grounding context *ctx* loads
    datasets (:func:`_what_it_loads`) of which its listing holds none, as
    for a mistyped id, or for an editor the dataflow owner's dataset that it
    does not list."""
    named = _what_it_loads(ctx)
    return bool(named) and not source_grounding.named_dataset_ids(sorted(named), getattr(ctx, "catalog_ids", None) or {})


def unlisted_named(ctx) -> list[str]:
    """The ids a loader's Dataset Finder is told its listing holds no dataset
    by (``delegates.named_not_listed``): the datasets the loader of the
    grounding context *ctx* loads (:func:`_what_it_loads`), when the listing
    *ctx* was read with holds none of them (:func:`_names_none_held`); none
    else, and none when the listing could not be read
    (``GroundingContext.catalog_read``): nothing then tells what it holds.
    The one reading of them, for the ask a build or a Solve makes of the
    Finder (``dataset_resolution.initiate``), and through
    :func:`unlisted_for` for a chat's ask of it and for its own chat."""
    if not getattr(ctx, "catalog_read", True):
        return []
    return sorted(_what_it_loads(ctx)) if _names_none_held(ctx) else []


#: :func:`unlisted_for`'s *items* when its caller read no listing: it reads one.
_UNREAD = object()


def unlisted_for(user_key: str, project_id: str, node_id: object, *, asker=None, items=_UNREAD) -> list[str]:
    """:func:`unlisted_named` of the node *node_id*, read as a build's round
    of it is (:func:`_grounding_context`): a data-loading node, tied to what
    it names unless the user's pick resolved its source
    (:func:`_names_unless_picked`, :func:`_tie_to_what_it_names`), against
    the Data Catalog listing of *asker*, else of the request's account, the
    dataflow's datasets as it lists them (:func:`_catalog_listing_items`):
    *items*, when the caller read it already (None: it could not be read),
    else read here. None for no such node, or when the listing cannot be
    read: then nothing is said of it."""
    if not isinstance(node_id, str) or not node_id:
        return []
    spec = dataflow_docs.read(user_key, project_id) or {}
    node = next((n for n in (spec.get("dataflow") or {}).get("nodes") or []
                 if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None or not source_grounding.loads_dataset(node.get("type"), agents_roster._roster_templates(
            user_key, project_id)):
        return []
    if items is _UNREAD:
        items = _catalog_listing_items(project_id, user=asker)
    ctx = source_grounding.GroundingContext(
        catalog_ids=_catalog_grounding_refs(project_id, items or [])[1], catalog_read=items is not None,
    )
    return unlisted_named(_tie_to_what_it_names(ctx, _names_unless_picked(spec, node, user_key=user_key)))


def datasets_named_by(node: dict | None, catalog_ids: dict | None, *,
                      choices: bool = False) -> tuple[set[str], set[str]]:
    """The Data Catalog datasets *node* names, ``(held, unheld)`` by the
    listing *catalog_ids* (``GroundingContext.catalog_ids``): what it names in
    its own words (``source_grounding.dataset_ids_named_by``: the ids its
    dataset widgets hold, and the ids its goal writes as Curio gives them to
    an account's datasets and layer groups), and any id of the listing its
    goal writes (``source_grounding.named_dataset_ids``), a dataset Curio
    ships among them. *held* are ids of the listing as it gives them;
    *unheld*, the ids the node names that the listing does not hold, as the
    node writes them. With *choices*, the choices of a widget an input picks
    for too, which tie the node though it names none of them.

    *catalog_ids* is the asker's own listing, and nothing else is read, so a
    dataset the asker's runs cannot read, one of the dataflow owner's that
    the dataflow does not list among them, is unheld exactly as an id that
    exists nowhere is. A title names nothing here: one no listing of the
    asker's holds cannot be told from other words, and one it holds may be a
    shipped dataset's that an ordinary goal says in passing ("Chicago
    community area boundaries"). A title grounds a first attempt
    (:func:`_dataflow_grounded_literal`) and ties a loader whose Finder found
    nothing (:func:`datasets_tied_to`), and holds no round to its dataset."""
    node = node if isinstance(node, dict) else {}
    catalog = catalog_ids or {}
    own = source_grounding.dataset_ids_named_by(node, choices=choices)
    held = source_grounding.named_dataset_ids([str(node.get("goal") or ""), *sorted(own)], catalog)
    unheld = {dataset_id for dataset_id in own if not source_grounding.named_dataset_ids([dataset_id], catalog)}
    return held, unheld


def _named_ids(node: dict | None, catalog_ids: dict | None, *, choices: bool = False) -> set[str]:
    """Every dataset *node* names (:func:`datasets_named_by`), held by the
    listing *catalog_ids* or not, with *choices* the choices of a widget an
    input picks for too; none for no node."""
    if not isinstance(node, dict):
        return set()
    held, unheld = datasets_named_by(node, catalog_ids, choices=choices)
    return held | unheld


def _names_unless_picked(spec: dict | None, node: dict | None, *, user_key: str) -> dict | None:
    """What a build's round of *node* is tied by, as :func:`_grounding_context`'s
    *names_of*: *node*, whose named datasets tie it, unless the user's pick
    of a dataset of the Data Catalog resolved its source
    (``dataset_resolution.confirmed_source`` in *spec*), which is its source
    then, whatever the node names: None. A pick of a URL, which is no
    dataset of the Data Catalog, leaves the node named, so the tie of its
    pick still holds no dataset of its dataflow in the URL's place, as none
    stood in for what it named. A pick that waits for its download or
    install leaves the node named; it waits either way. The one test of a
    build's verified rounds and of a Solve's unverified write."""
    node_id = str((node or {}).get("id") or "")
    confirmed = agents_dataset_resolution.confirmed_source(spec, node_id, user_key=user_key) if node_id else None
    if source_grounding.confirmed_dataset_ids(confirmed):
        return None
    return node


def _node_own_source(node: dict, ctx, *, since: dict | None = None) -> str | None:
    """The source the user gave *node* itself, or None: the code it holds,
    when the gate grounds it on a source (Solve this node runs that code as
    its first round), or a Data Catalog dataset one of its dataset widgets
    holds. A person who answers a candidates card by giving the node its
    source on the node waits on the card no longer.

    While the node waits on a card, *since* is what the node held when the
    card was offered or the pick that waits was made
    (``dataset_resolution.held_while_waiting``), and only what came after
    it counts: code that changed since, or a dataset its widgets did not
    hold then, as every wait compares them (``dataset_resolution.held_since``,
    its code as its language reads it: a comment typed into Python is no
    change). What the node held before
    is what its rounds were refused with, so it answers no card: counted, it
    would close the card and run the same rounds again on every Resume. A
    record that kept nothing counts nothing."""
    if ctx is None:
        return None
    changed = None if since is None else agents_dataset_resolution.held_since(since, node, engine=ctx.code_engine)
    content = str(node.get("content") or "")
    if content.strip() and ctx.code_engine and (changed is None or changed.code):
        verdict = source_grounding.check_grounding(content, ctx.code_engine, ctx)
        # A path the node's own code reads, which only the dataflow grounds, is
        # no source the user gave it: it would ground itself.
        if verdict.ok and verdict.source and not any(
                ref["kind"] == source_grounding.DATAFLOW_PATH for ref in verdict.source["refs"]):
            return f"the source its code reads ({verdict.source.get('label') or 'grounded'})"
    catalog = getattr(ctx, "catalog_ids", None) or {}
    newer = None if changed is None else changed.datasets
    held = next((dataset_id for dataset_id in _dataset_widget_ids(node)
                 if dataset_id in catalog and (newer is None or dataset_id in newer)), None)
    return f'curio_data_path("{held}") in its dataset widget' if held is not None else None


def _dataflow_grounded_literal(node: dict, ctx) -> str | None:
    """What may be the source of *node*, a data-loading node with a Dataset
    Finder of its own, besides what its words name and the source the user
    gave the node itself (:func:`_first_attempt_literals`); None when nothing
    may be, and then its Finder is asked before its builder. The Data Catalog
    listing holds every dataset Curio ships, so it says nothing about this
    node. What does, in this order:

    - a dataset of its dataflow (Add to project), which its builder is handed
      with the dataflow's block (``dataflow_block.datasets_in``);
    - a dataset the user or Curio put in the Data Catalog whose title its
      goal names, the title's words together and in order
      (:func:`_named_by_title`);
    - values the user typed in this conversation that its goal gives as
      data, each after a label of its own (:func:`_typed_data`), which its
      code may write inline;
    - a path the user typed in the chat that asked, which the round's
      source check reads as well, when its goal or title names the file
      (:func:`_said_in_the_chat`). A Solve and Solve this node read no chat:
      their grounding base holds no message of the user's
      (:func:`_grounding_context`);
    - a saved connection key whose host its goal names, which its code may
      fetch with;
    - a URL its goal names, which the gate probes when the code fetches it.

    Each is tied to this one node by its goal or title, but a dataset of its
    dataflow, which stays a source although the node's goal may be about
    other data: the person who added it to the dataflow said what the
    dataflow loads, and its builder is handed it."""
    if ctx is None:
        return None
    catalog = getattr(ctx, "catalog_ids", None) or {}
    installed = [ref for _dataset_id, ref in sorted(catalog.items()) if getattr(ref, "installed", False)]
    if installed:
        return "the dataflow's datasets (" + ", ".join(repr(ref.title) for ref in installed[:3]) + ")"
    goal = str(node.get("goal") or "")
    named = _named_by_title(goal, catalog)
    if named is not None:
        return f"the Data Catalog's {named.title!r}"
    typed = _typed_data(ctx.user_messages, goal)
    if typed:
        return "values the user typed, which its goal gives (" + ", ".join(str(n) for n in typed[:6]) + ")"
    said = _said_in_the_chat(node, ctx)
    if said is not None:
        return said
    key = next((ref for ref in (ctx.secrets or {}).values() if ref.host and ref.host.lower() in goal.lower()), None)
    if key is not None:
        return f"the connection key {key.name!r} for {key.host}"
    return next(iter(sorted(source_grounding.url_literals(goal))), None)


def _said_in_the_chat(node: dict, ctx) -> str | None:
    """A path the user typed in the chat that asked (``ctx.user_messages``),
    which the round's source check reads there too, when *node*'s goal or
    title names its file (:func:`_names_the_file`); None for none.

    Nothing else that chat holds says which loader it is for. A request for
    synthetic data there grounds a loader only when its own goal asks for it
    (:func:`_node_grounded_literal`). A URL a candidates card there verified
    is a candidate: while its card stands, the node waits for its pick,
    which outranks this rank, and once the card is closed (its Finder's chat
    cleared, a skip) the user never picked the URL, so its Finder is asked
    again."""
    named_by = (str(node.get("goal") or ""), str(node.get("title") or ""))
    for path in sorted(source_grounding.user_paths(tuple(ctx.user_messages or ()))):
        if _names_the_file(path, named_by):
            return f"{path}, a path the user typed"
    return None


def _names_the_file(path: str, texts) -> bool:
    """Whether one of *texts* names the file *path* points at: the words of
    its name before the extension, together and in order ("CPL branches" for
    ``/data/cpl_branches.csv``), unless they are generic words alone, as in
    ``data.csv`` (:func:`_title_words`)."""
    stem = _title_words(re.split(r"[\\/]", path.rstrip("\\/"))[-1].split(".", 1)[0])
    if not stem or set(stem) <= _GENERIC_TITLE_WORDS:
        return False
    return any(_holds_in_order(_title_words(text), stem) for text in texts)


#: A number as a sentence writes it: its digits, grouped by commas or not,
#: its decimals, and a minus sign written before it.
_WRITTEN_NUMBER = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
#: A value written after its label: "Loop 2450", "Pilsen: 1,500".
_LABELED_NUMBER_RE = re.compile(rf"(?<!\w)([^\W\d_]+)(?:\s*[:=]\s*|\s+)({_WRITTEN_NUMBER})(?!\w)")
#: The words a number follows to say when, how many or which, not whose value
#: it is: "in 2023", "since 2019", "top 10", "the 311", "load 5".
_NOT_A_LABEL = frozenset({
    "a", "an", "the", "and", "or", "in", "of", "on", "at", "by", "to", "from", "for", "since", "until",
    "till", "through", "before", "after", "during", "between", "within", "over", "under", "about",
    "around", "near", "than", "per", "top", "first", "last", "next", "past", "year", "years",
    "load", "get", "read", "fetch", "import", "show", "list", "map", "find", "keep", "take", "use", "pick",
    "select",
})


def _typed_data(messages, goal: str) -> list[Decimal]:
    """The values the user typed in *messages* that *goal* gives as data,
    least first, or none. Only a value written after a label of its own is
    data, and only two or more of them: "Loop 2450, Pilsen 1500, Hyde Park
    1700". A label written before several numbers, in the user's messages
    or the goal, names ids or settings ("ward 1 and ward 2", "route 9 and
    route 66"), and a number with no label says how many, which or when:
    three zip codes, the hours of a day, "the 3 largest parks within 5 km".
    A year is one of the values as a label's own ("Loop 1925, Pilsen
    1910")."""
    said: set[tuple[str, Decimal]] = set()
    for message in messages or ():
        said |= _labeled_numbers(message)
    given = _labeled_numbers(goal)
    values_of: dict[str, set[Decimal]] = {}
    for label, number in said | given:
        values_of.setdefault(label, set()).add(number)
    values = sorted(number for label, number in said & given if len(values_of[label]) == 1)
    return values if len(values) >= 2 else []


def _labeled_numbers(text: object) -> set[tuple[str, Decimal]]:
    """The numbers *text* writes after a label, ``(label lowercased, value)``."""
    return {
        (label.lower(), Decimal(number.replace(",", "")))
        for label, number in _LABELED_NUMBER_RE.findall(str(text or ""))
        if label.lower() not in _NOT_A_LABEL
    }


def _dataset_widget_ids(node: dict) -> list[str]:
    """The Data Catalog ids the dataset widgets of *node* hold: each one's
    value, and each choice of one an input picks."""
    widgets = ((node or {}).get("metadata") or {}).get("widgets")
    ids: list[str] = []
    for widget in normalize_widgets(widgets):
        if widget.get("type") != "dataset":
            continue
        held = list(picked_choices(widget).values()) if is_picked(widget) else [effective_value(widget)]
        ids.extend(value for value in held if isinstance(value, str) and value.strip())
    return ids


def _named_by_title(goal: str, catalog_ids: dict):
    """The first dataset of *catalog_ids*, by id, whose title *goal* names
    (:func:`_title_named`). None when it names none."""
    said = _title_words(goal)
    for dataset_id in sorted(catalog_ids or {}):
        ref = catalog_ids[dataset_id]
        if _title_named(said, ref):
            return ref
    return None


def _title_named(said: list[str], ref) -> bool:
    """Whether *said*, the title words of a text (:func:`_title_words`),
    name the title of *ref*, a dataset of the Data Catalog: the title's words
    together and in order, each in the singular. Only a dataset the user or
    Curio put in the Data Catalog is named: the listing also holds every
    saved node output of the account, of any dataflow, titled after its node,
    which says nothing of this text (``CatalogRef.computed``). A title of
    generic words alone, such as "Data" or "Load", names nothing."""
    if getattr(ref, "computed", False):
        return False
    words = _title_words(getattr(ref, "title", "") or "")
    return bool(words) and not set(words) <= _GENERIC_TITLE_WORDS and _holds_in_order(said, words)


def datasets_tied_to(node: dict | None, ctx, *, texts=()):
    """For a data-loading node whose Dataset Finder, asked before its first
    round, found nothing to pick, or whose source the user picked, whether a
    dataset of the Data Catalog listing (a ``CatalogRef``) is tied to it, so
    that its rounds may build it
    from that dataset (``GroundingContext.tied``), by the ties its first
    attempt reads (:func:`_first_attempt_literals`): a dataset of its
    dataflow (Add to project); one its goal or *texts* (the dataflow's task)
    name by its id or by its title (:func:`_title_named`); one the user
    picked for it or asked for (*ctx*'s ``requested_dataset_ids``, which a
    confirmed pick joins as the rounds start); or one its dataset widget or
    the code it holds names. The listing holds every dataset Curio ships,
    which says nothing about the node: on dev, the 100-year loader's Finder
    found nothing (its card was voided) and its Node Builder, handed the
    whole listing, built it from a shipped dataset nobody picked.

    A data-loading node a build writes that names datasets, while the user
    has picked no source for it (*ctx*'s ``named``, :func:`datasets_named_by`),
    is tied to those alone, and to what the user asked for: no dataset of its
    dataflow, of the task or of its code stands in for one it names, so a
    loader whose named datasets no listing of the asker's holds is tied to
    nothing its rounds may load."""
    node = node if isinstance(node, dict) else {}
    named_in = " ".join([str(node.get("goal") or ""), *(str(text or "") for text in texts)])
    said = _title_words(named_in)
    held = set(_dataset_widget_ids(node)) | set(dataset_ids_in_code(str(node.get("content") or "")))
    named = getattr(ctx, "named", None) or frozenset()

    def tied(ref) -> bool:
        dataset_id = str(getattr(ref, "dataset_id", "") or "")
        if named:
            return dataset_id in named or dataset_id in (getattr(ctx, "requested_dataset_ids", None) or set())
        return bool(
            getattr(ref, "installed", False)
            or dataset_id in held
            or dataset_id in (getattr(ctx, "requested_dataset_ids", None) or set())
            or (dataset_id and dataset_id in named_in)
            or _title_named(said, ref)
        )

    return tied


def _tied_to(node: dict | None, ctx, *, texts=()) -> bool:
    """Whether a dataset of the Data Catalog listing in *ctx* is tied to
    *node* (:func:`datasets_tied_to`, as ``VerifiedRounds._tie_to_the_node``
    ties them, the dataflow's task among *texts*): the one dataset a loader
    whose Dataset Finder found nothing usable may load."""
    tied = datasets_tied_to(node, ctx, texts=texts)
    return any(tied(ref) for ref in (getattr(ctx, "catalog_ids", None) or {}).values())


def _another_source_in(ctx) -> bool:
    """Whether the round's grounding context *ctx* holds a source the round's
    source check accepts beside a dataset of the Data Catalog, by the check's
    own reading: made-up data the user asked for (``synthetic_requested``,
    in the chat that asked among the user's texts), a path the user typed
    (``user_paths``), a URL verified in that chat or by this run
    (``verified_urls``), a number the user typed in the chat that asked,
    which inline data may write as the user's own
    (``source_grounding.typed_values``, the rule of ``added_values``), or a
    saved connection key (``secrets``). A goal that names a dataset no
    listing holds is none of them: the check refuses a read of it. Nor is a
    path another node reads (``dataflow_paths``), which says nothing of this
    one's source."""
    return bool(
        getattr(ctx, "synthetic_requested", False)
        or getattr(ctx, "user_paths", None)
        or getattr(ctx, "verified_urls", None)
        or source_grounding.typed_values(ctx, getattr(ctx, "code_engine", None))
        or getattr(ctx, "secrets", None)
    )


def _nothing_tied_to(node: dict | None, ctx, *, texts=()) -> bool:
    """Whether no round of *node*, a loader whose Dataset Finder, asked
    before its first round, found nothing usable, could pass the round's
    source check (``source_grounding.check_grounding``): no dataset is tied
    to it (:func:`_tied_to`) and *ctx* holds no other source the check
    accepts (:func:`_another_source_in`). Then it spends no round
    (``dataset_resolution.wait_for_another_search``). False with no
    grounding context, which ties nothing: its rounds run."""
    return _rounds_at_most(node, ctx, texts=texts) == 0


def _rounds_at_most(node: dict | None, ctx, *, texts=()) -> int | None:
    """How many rounds *node*, a loader whose Dataset Finder, asked before
    its first round, found nothing usable, may spend: its whole budget
    (None) when a dataset is tied to it, or with no grounding context; a
    few, ``budgets.FOUND_NOTHING_MAX_ATTEMPTS``, when only another source
    the check accepts is in reach (:func:`_another_source_in`), which is
    often none of this loader's; none (0) when nothing is, and it waits for
    another search. A loader that names datasets none of which is tied to it
    (*ctx*'s ``named``) gets none either: no other source stands in for what
    it names."""
    if ctx is None or _tied_to(node, ctx, texts=texts):
        return None
    if getattr(ctx, "named", None):
        return 0
    return agents_budgets.FOUND_NOTHING_MAX_ATTEMPTS if _another_source_in(ctx) else 0


def nothing_stands_in_said(ctx, finder: str) -> str:
    """Why a loader that names datasets none of which is tied to it ran no
    round while its Dataset Finder could not run (*finder*, why that run
    failed, as ``dataset_resolution.initiate`` says it): nothing else stands
    in for what it names. The same words, by the ids the node names, for an
    id that exists nowhere and, for an invited editor, for a dataset of the
    owner's that the dataflow does not list."""
    named = ", ".join(repr(dataset_id) for dataset_id in sorted(getattr(ctx, "named", None) or ()))
    return (f"this loader names {named}, which the Data Catalog does not hold, and nothing else stands in "
            f"for what it names, so no round ran; {finder}")


def _rounds_since_found_nothing(spec: dict | None, node: dict, ctx, *, user_key: str, project_id: str,
                                texts=()) -> int | None:
    """:func:`_rounds_at_most` of *node*, a loader that waits for another
    search since its Dataset Finder found nothing usable, as what came since
    gives it: its whole budget for a dataset the dataflow lists
    (``dataset_resolution.listed_of``) that it did not list then
    (``dataset_resolution.search_ended``), which is tied to it, or one tied to
    it since (the dataflow's task names its title, or the chat asked for it by
    its id); a few for another source the check accepts, such as made-up data
    asked for in the chat; none while nothing came. While the dataflow has
    editors, a ref an editor's tab wrote into its doc is nothing that came.
    A loader that names datasets (*ctx*'s ``named``) none of which its
    listing holds gets none: a dataset listed since stands in for nothing it
    names, and one it names, once listed, grounds it before any wait."""
    if getattr(ctx, "named", None):
        return _rounds_at_most(node, ctx, texts=texts)
    finder = agents_dataset_resolution.finder_attachment(spec, str(node.get("id") or ""), user_key=user_key)
    listed = agents_dataset_resolution.listed_of(user_key, project_id, spec)
    if agents_dataset_resolution.search_ended(finder, listed, spec=spec):
        return None
    return _rounds_at_most(node, ctx, texts=texts)


def _found_nothing_rounds(state: dict, offer: str | None, at_most: int | None) -> dict:
    """The resolver's answer for a loader whose Finder found nothing usable
    and whose rounds run: no card to wait on, the card its record named
    (*offer*), and at most *at_most* rounds when only another source than a
    tied dataset is in reach (``roundsAtMost``, ``VerifiedRounds``)."""
    return {"state": "unresolved", "detail": state["detail"], "attachmentId": state.get("attachmentId"),
            "discovery": "no-candidates", "offer": offer,
            **({"roundsAtMost": at_most} if at_most else {})}


def _waits_on_the_user(user_key: str, project_id: str, spec: dict | None, node: dict, state: dict,
                       asker_id: str | None) -> dict:
    """The resolver's answer for *node*, whose candidates (or a reviewed
    install) already await the user (*state*): say so without spending a
    model call on a second identical card. What the source waits on is the
    record's (``source_wait``). Candidates another chat asked for come to
    the chat of *asker_id* too, the same card, so it waits for the pick as
    well (``dataset_resolution.ask_again``), and a chat that reaches a node
    waiting for another search gets its next card too (``join_the_search``)."""
    record = agents_dataset_resolution.source_record(spec, str(node.get("id") or ""), user_key=user_key)
    wait = agents_dataset_resolution.source_wait(record) or (
        agents_dataset_resolution.WAITS_FOR_PICK
        if state["state"] == agents_dataset_resolution.STATE_CANDIDATES_PENDING
        else agents_dataset_resolution.WAITS_FOR_INSTALL
    )
    if wait == agents_dataset_resolution.WAITS_FOR_PICK and asker_id:
        agents_dataset_resolution.ask_again(user_key, project_id, node, asker_id)
    elif wait == agents_dataset_resolution.WAITS_FOR_SEARCH and asker_id:
        agents_dataset_resolution.join_the_search(user_key, project_id, node, asker_id)
    return {"state": "awaiting", "detail": state["detail"], "attachmentId": state["attachmentId"], "wait": wait}


def _holds_in_order(said: list[str], words: list[str]) -> bool:
    """Whether *said* holds *words* together and in order."""
    return any(said[start:start + len(words)] == words for start in range(len(said) - len(words) + 1))


def _title_words(text: str) -> list[str]:
    """The words a title is named by, in order: the runs of letters and
    digits of *text*, lowercased, short ones too ("LA Parks" is no
    "Chicago parks"), with no possessive "'s", each in the singular
    (:func:`_word_stem`)."""
    text = re.sub(r"['’]s\b", "", str(text or "").lower())
    return [_word_stem(word) for word in re.findall(r"[^\W_]+", text)]


def _word_stem(word: str) -> str:
    """*word*, a lowercased word, as its singular and its plural both read:
    "-ies" is "-y" ("boundaries", "boundary"), "-es" and "-s" go ("branches",
    "branch"; "areas", "area"), and so does a last "e" of a word that has
    none of them ("houses" and "house" are "hous"). A word that ends in "ss",
    "us" or "is" is no plural ("address", "census", "analysis")."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    if len(word) > 3 and word.endswith("e"):
        return word[:-1]
    return word


#: The words of a title that says nothing of its dataset when it has no
#: other: "Data", "Untitled dataset", "Export", the verbs a node's title
#: starts with ("Load", "Show"), and the short words between them.
_GENERIC_TITLE_WORDS = frozenset(_word_stem(word) for word in (
    "the", "data", "dataset", "table", "file", "export", "import", "upload", "download", "sample",
    "example", "test", "untitled", "new", "copy", "output", "result", "layer", "sheet", "map", "list",
    "record", "row", "value", "info", "information", "csv", "json", "geojson",
    "load", "get", "read", "fetch", "show", "a", "an", "of", "and", "for", "my", "our", "all",
))


def _source_resolver(
    user_key: str,
    project_id: str,
    *,
    coord: str,
    attachment_id: str | None,
    execution_id: str,
    config: ProviderConfig,
    manifest=None,
    extra_texts=(),
    catalog_rows: list | Callable[[], list | None] | None = None,
    asker=None,
    lookups=None,
):
    """dev/126: the callable the content loop consults BEFORE generating for a
    data-loading node — the one place resolution initiates discovery.

    *lookups* is the lock a Solve batch holds around what its nodes' threads
    read of the account's store (``SolveBatch.dataset_lookups``): the
    Dataset Finder's search of the portals reads what the account holds.

    *catalog_rows* are the rows the Dataset Finder is shown, or what gives
    them when it is asked: a Solve batch's, whose rows a read of the listing
    the node's rounds make may change after the resolver is made
    (``SolveBatch._read_again_one_at_a_time``).

    Same policy on all three resolution paths (the Solve batch, the per-node
    Solve, Simulation Mode's validate): a node whose source is already
    grounded proceeds and the skip is recorded; an unresolved one gets ONE
    ``dataset.discover`` delegation whose candidates await the user in that
    node's own Dataset Finder chat; one whose Finder, asked before the first
    round, found nothing usable waits for another search in that chat when no
    round of it could pass, else gets the rounds :func:`_rounds_at_most`
    gives it, and waits so once the few it gives fail; a node already
    awaiting the user spends nothing at all. A pick the user made while the
    Finder searched, on a card it offered before, is the node's source
    whatever the Finder answered: its rounds are handed the pick, or it waits
    for the pick's download or install (:func:`_came_while_it_ran`).

    *asker* is whoever the Solve runs for (its ``acting_user``): its job's
    thread holds no request, so the Dataset Finder's run is handed it, and an
    editor's run holds the skills of the packages the owner added
    (``dataset_resolution.initiate``).
    """
    parent_manifest = manifest if manifest is not None else agents_catalog._resolve_definition(user_key, coord)

    def _resolve(node: dict, grounding_ctx, *, stage: str = "pre", ask: bool = True, rounds_failed: int = 0) -> dict:
        """``stage="pre"``: before round 0, when nothing in the project could
        ground this node's source. ``stage="post"``: after a round failed FOR
        its source (the gate refused the literal the builder wrote, or the
        builder declined), which is evidence no heuristic can override.
        ``ask=False`` asks no one and writes nothing: it says whether the node
        waits on a card (``awaiting``) and which card its Dataset Finder's
        record names now (``offer``, :func:`_card_on_offer`). *rounds_failed*:
        that many of the few rounds :func:`_rounds_at_most` gave failed, so
        the node waits for another search, saying both, and no one is asked."""
        from utk_curio.backend.app.projects import storage as projects_storage

        if rounds_failed > 0:
            return agents_dataset_resolution.wait_for_another_search(
                user_key, project_id, node, asked_by=attachment_id, rounds=rounds_failed,
            ) or {}
        node_id = str(node.get("id") or "")
        spec = projects_storage.read_spec(user_key, project_id)
        literal, project_literal = (
            _first_attempt_literals(spec, node, grounding_ctx, user_key=user_key, extra_texts=extra_texts)
            if stage == "pre" else (None, None)
        )
        state = agents_dataset_resolution.node_source_state(
            spec, node_id, grounded_literal=literal, project_literal=project_literal,
            user_key=user_key,
        )
        if not ask:
            waits = state["state"] in (agents_dataset_resolution.STATE_CANDIDATES_PENDING,
                                       agents_dataset_resolution.STATE_AWAITING_INSTALL)
            return {"state": "awaiting" if waits else state["state"],
                    "offer": _card_on_offer(spec, node_id, user_key=user_key)}
        if state["state"] == agents_dataset_resolution.STATE_RESOLVED:
            return _resolved(user_key, project_id, spec, node_id, state, literal or project_literal)
        since = (_rounds_since_found_nothing(spec, node, grounding_ctx, user_key=user_key,
                                             project_id=project_id, texts=extra_texts)
                 if state["state"] == agents_dataset_resolution.STATE_FOUND_NOTHING and stage == "pre" else 0)
        if since != 0:
            # Its Finder found nothing usable, and its rounds may pass since:
            # they run, as after a first ask with that source, and no one is asked.
            return _found_nothing_rounds(state, _card_on_offer(spec, node_id, user_key=user_key), since)
        if state["state"] != agents_dataset_resolution.STATE_UNRESOLVED:
            return _waits_on_the_user(user_key, project_id, spec, node, state, attachment_id)
        started = agents_dataset_resolution.initiate(
            user_key, project_id, node,
            config=config,
            parent_manifest=parent_manifest,
            parent_coord=coord,
            parent_execution_id=execution_id,
            parent_attachment_id=attachment_id,
            # The node's goal, then the dataflow's, in plain punctuation: the
            # Finder's chat shows its mission.
            mission="; ".join(
                t for t in [str(node.get("goal") or ""), *[str(x or "") for x in extra_texts]]
                if t
            )[:2000],
            catalog_rows=catalog_rows() if callable(catalog_rows) else catalog_rows,
            asker=asker,
            lookups=lookups,
            # What it names that the asker's listing holds none of, which its
            # Finder is told the listing holds no dataset by.
            unlisted=unlisted_named(grounding_ctx),
        )
        if started["status"] == "awaiting":
            return {"state": "awaiting", "detail": started["detail"],
                    "attachmentId": started.get("attachmentId"),
                    "wait": agents_dataset_resolution.WAITS_FOR_PICK}
        at_most = (_rounds_at_most(node, grounding_ctx, texts=extra_texts)
                   if stage == "pre" and started["status"] == "no-candidates" else None)
        if at_most == 0:
            # Nothing usable before the first round, and nothing its rounds may
            # pass with: none runs, and it waits for another search.
            waiting = agents_dataset_resolution.wait_for_another_search(
                user_key, project_id, node, asked_by=attachment_id,
            )
            if waiting is not None:
                return waiting
        if (stage == "pre" and started["status"] == "unavailable" and getattr(grounding_ctx, "named", None)
                and _rounds_at_most(node, grounding_ctx, texts=extra_texts) == 0):
            # Its Finder could not run, and the node names datasets none of
            # which is tied to it: nothing else stands in for what it names,
            # so no round runs (``VerifiedRounds``), and its Finder is asked
            # again after them, as after rounds refused for their source.
            at_most = 0
        came = _came_while_it_ran(user_key, project_id, node, attachment_id)
        if came is not None:
            return came
        # Discovery ran and found nothing usable, or the specialist could not
        # run at all. "Awaiting your selection" would be a lie (there is
        # nothing to select), so the node keeps its own honest outcome and the
        # discovery attempt rides along as the reason it stays unresolved,
        # with the card its Finder's record named before the ask, which an
        # ask that found nothing leaves as it was.
        return {"state": "unresolved", "detail": started["detail"],
                "attachmentId": started.get("attachmentId"),
                "discovery": started["status"], "offer": _card_on_offer(spec, node_id, user_key=user_key),
                **({"roundsAtMost": at_most} if at_most is not None else {})}

    return _resolve


def _resolved(user_key: str, project_id: str, spec: dict | None, node_id: str, state: dict,
              skip_literal: str | None) -> dict:
    """The source resolver's answer for a node whose source is settled
    (*state*): the user's pick, handed to the rounds (``confirmedSource``),
    or the literal that grounds it, *skip_literal*, recorded as why discovery
    was skipped."""
    from utk_curio.backend.app.projects import storage as projects_storage

    if skip_literal and state.get("attachmentId"):
        with projects_storage.spec_write_lock(user_key, project_id):
            fresh = dataflow_docs.live(user_key, project_id)
            if fresh is not None and agents_dataset_resolution.mark_skipped(
                fresh, state["attachmentId"], literal=skip_literal
            ):
                dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_curio(user_key, "dataset"))
    return {
        "state": "resolved",
        "detail": state["detail"] or (skip_literal or ""),
        "confirmedSource": agents_dataset_resolution.confirmed_source(
            spec, node_id, user_key=user_key,
        ),
    }


def _came_while_it_ran(user_key: str, project_id: str, node: dict, asker_id: str | None) -> dict | None:
    """What came for *node* while its Dataset Finder searched and found no
    card to offer, read from the dataflow as it is now: the user's pick on a
    card the Finder offered before, which is the node's source and is handed
    to its rounds, or waits for its download or install; or candidates
    another ask left waiting for the pick, which the chat of *asker_id*
    waits for too (:func:`_waits_on_the_user`). None when nothing came, and
    the Finder's answer stands."""
    from utk_curio.backend.app.projects import storage as projects_storage

    node_id = str(node.get("id") or "")
    spec = projects_storage.read_spec(user_key, project_id)
    state = agents_dataset_resolution.node_source_state(spec, node_id, user_key=user_key)
    if state["state"] == agents_dataset_resolution.STATE_RESOLVED:
        return _resolved(user_key, project_id, spec, node_id, state, None)
    if state["state"] in (agents_dataset_resolution.STATE_CANDIDATES_PENDING,
                          agents_dataset_resolution.STATE_AWAITING_INSTALL):
        return _waits_on_the_user(user_key, project_id, spec, node, state, asker_id)
    return None


def _card_on_offer(spec: dict | None, node_id: str, *, user_key: str) -> str | None:
    """The candidates card the Dataset Finder of *node_id* offers, as its
    record in *spec* names it (``discoveryId``), or None: the card a Solve's
    ask left waiting, or one its own chat offered."""
    record = agents_dataset_resolution.source_record(spec, node_id, user_key=user_key) or {}
    offer = record.get("discoveryId")
    return offer if isinstance(offer, str) else None


def _verify_candidate_parts(parts: list, loop_ctx: dict | None = None) -> None:
    """dev/67-4 (DEC-053): the Dataset Finder stops laundering — external
    candidate rows are verified DETERMINISTICALLY before they reach the user.
    URL-bearing rows are probed through the egress policy (first 4 — the
    run-budget shape; provider refinements like Socrata add dataset
    name/columns on top of the generic gate, which covers ANY dataset API);
    URL-less rows are loudly UNVERIFIED. The evidence rides the row into the
    card and the Node Builder handoff. A source's describe of a row's
    resource is asked as the loop's asker, the person a Solve's thread runs
    for, which holds no request, and reads what that person holds under the
    loop's lookup lock, a Solve batch's, when it gives one
    (``_LazyRoster.asked_by``). Then each card's rows are ranked by what can
    be done with them, and its lanes best first
    (``agents_content.rank_candidates``)."""
    # One budget for the whole pass, spent per real HTTP request rather than
    # per row. The old counter ticked once per candidate while a single row
    # could issue a dozen requests (a Socrata probe fetched twice, and every
    # fetch follows up to MAX_REDIRECTS hops), so the documented bound of
    # MAX_CALLS_PER_RUN bore no relation to what actually went out.
    # dev/114: the budget is the RUN's when a loop context rides along — the
    # grounding gate's mint-time probes and this pass spend the same budget,
    # ``budgets.RUN_EGRESS_CALLS`` requests. With a loop context, every row
    # its first probe verified is remembered (``_verified_urls``), so a
    # same-run confirmation grounds its URL without re-spending; one verified
    # when acquire probes it again is not.
    budget = (
        _run_egress_budget(loop_ctx)
        if loop_ctx is not None
        else egress.CallBudget(agents_budgets.RUN_EGRESS_CALLS)
    )
    # The checks of the rows' pages spend an allowance of their own, never
    # the budget the rows' describes need after the probes.
    pages = _run_page_budget(loop_ctx)
    roster = agents_roster._LazyRoster().asked_by(
        (loop_ctx or {}).get("asker"), lookups=(loop_ctx or {}).get("lookups"),
    )
    for part in parts:
        if not isinstance(part, dict) or part.get("type") != "datasetCandidates":
            continue
        lanes = part.get("lanes") or {}
        for row in lanes.get("external") or []:
            if not isinstance(row, dict):
                continue
            url = row.get("url")
            if not url:
                row["verification"] = verify.verify_external_source(None)
            elif budget.exhausted:
                row["verification"] = {
                    "status": "unverified",
                    "detail": "the egress budget was spent before this row, so it was not checked",
                }
            else:
                row["verification"] = verify.verify_external_source(url, budget=budget, page_budget=pages)
                if loop_ctx is not None and row["verification"].get("status") == "verified":
                    loop_ctx.setdefault("_verified_urls", {})[url] = row["verification"]
            agents_mint._mint_row_access(row)
            agents_acquire._mint_row_acquirable(row, roster, budget)
        agents_content.rank_candidates(part)


def _grounded_catalog_rows(rows: list, listing: list) -> tuple[list, int]:
    """The catalog-lane candidate *rows* whose ``datasetId`` the Data Catalog
    *listing* holds, and how many it dropped. A kept row says installed or not
    as the listing does, never as the reply did, and is named as the listing
    names it when the reply named it nothing."""
    listed = {str(r.get("id")): r for r in listing or [] if isinstance(r, dict) and r.get("id")}
    kept = []
    for row in rows:
        found = listed.get(str(row.get("datasetId"))) if isinstance(row, dict) else None
        if found is None:
            continue
        row["installed"] = bool(found.get("installed"))
        row.setdefault("name", found.get("name"))
        row.setdefault("sourceType", "catalog")
        kept.append(row)
    return kept, len(rows) - len(kept)


#: What a reply's candidates card becomes when none of its rows is left: the
#: user reads why, in place of a card with nothing to select.
_NO_CANDIDATES_CARD = {
    "type": "card",
    "kind": "error",
    "title": "No dataset candidates",
    "lines": ["None of the datasets this reply proposed is in your Data Catalog."],
}


def _no_candidates_card(*, under_the_floor: int = 0, not_in_the_catalog: int = 0) -> dict:
    """The card a candidates card becomes when none of its rows is left,
    saying why each went: *under_the_floor* rows were rated under the fit a
    source needs, and the Data Catalog does not hold the datasets
    *not_in_the_catalog* rows named. With neither counted, the Data Catalog
    holds none of them."""
    floor = agents_content.CANDIDATE_MIN_FIT
    if under_the_floor and not not_in_the_catalog:
        return {**_NO_CANDIDATES_CARD, "lines": [
            f"Every dataset this reply proposed was rated under a fit of {floor}: "
            "none of them holds the data asked for.",
        ]}
    if under_the_floor:
        return {**_NO_CANDIDATES_CARD, "lines": [
            f"{count_label(under_the_floor, 'dataset')} this reply proposed "
            f"{'was' if under_the_floor == 1 else 'were'} rated under a fit of {floor}: "
            "not the data asked for.",
            f"{count_label(not_in_the_catalog, 'other dataset')} it proposed "
            f"{'is' if not_in_the_catalog == 1 else 'are'} not in your Data Catalog.",
        ]}
    return {**_NO_CANDIDATES_CARD, "lines": list(_NO_CANDIDATES_CARD["lines"])}


def _ground_catalog_lanes(parts: list, listing) -> None:
    """A run's own candidates cards, checked as a delegated card is
    (``delegates._mint_candidates_from_delegate``): a row rated under the fit
    a source needs goes (``content.drop_under_the_fit_floor``), and a catalog
    row stays only when the Data Catalog listing holds its dataset, and says
    installed or not as the listing does (:func:`_grounded_catalog_rows`). A
    card left with no row is replaced by a card that says why
    (:func:`_no_candidates_card`). *listing* returns the listing's rows; it is
    called once, and only when a card holds a catalog row."""
    rows = None
    for index, part in enumerate(parts):
        if not isinstance(part, dict) or part.get("type") != "datasetCandidates":
            continue
        lanes = part.get("lanes") or {}
        under = agents_content.drop_under_the_fit_floor(part)
        dropped = 0
        if lanes.get("catalog"):
            if rows is None:
                rows = listing()
            lanes["catalog"], dropped = _grounded_catalog_rows(lanes["catalog"], rows)
        if not any(lanes.get(lane) for lane in ("catalog", "external")):
            parts[index] = _no_candidates_card(under_the_floor=under, not_in_the_catalog=dropped)


def _run_egress_budget(loop_ctx: dict) -> "egress.CallBudget":
    """dev/114: ONE egress budget per run (or per Solve batch) — created lazily
    on the loop context, shared by candidate verification and the grounding
    gate's probes, so ``MAX_CALLS_PER_RUN`` means the run's total."""
    budget = loop_ctx.get("_egress_budget")
    if budget is None:
        budget = egress.CallBudget(int(loop_ctx.get("_egress_limit") or agents_budgets.RUN_EGRESS_CALLS))
        loop_ctx["_egress_budget"] = budget
    return budget


def _run_page_budget(loop_ctx: dict | None) -> "egress.CallBudget":
    """The run's allowance for the checks of its rows' pages
    (``budgets.RUN_PAGE_PROBE_CALLS``), beside its egress budget and never
    from it, created lazily on the loop context as that budget is; one of
    its own for a pass with no loop context."""
    if loop_ctx is None:
        return egress.CallBudget(agents_budgets.RUN_PAGE_PROBE_CALLS)
    pages = loop_ctx.get("_page_budget")
    if pages is None:
        pages = egress.CallBudget(agents_budgets.RUN_PAGE_PROBE_CALLS)
        loop_ctx["_page_budget"] = pages
    return pages


def _catalog_listing_items(project_id: str, user=None) -> list | None:
    """The datasets the datasets domain lists for this project, the SAME
    listing ``catalog.search`` serves, read as *user*, else as the request's
    account; None, logged, when the catalog cannot be read. A row is of the
    dataflow (``installed``) only when the dataflow lists it
    (``dataflow_block.listed_of``): while it has editors, by its owner's own
    record, so that a ref an editor's tab wrote into its doc ties nothing to
    a loader and reaches no builder."""
    return _catalog_listing(project_id, user=user)[1]


#: Whether the read of the Data Catalog listing on this thread reads it again
#: (:func:`_reading_again`).
_AGAIN: contextvars.ContextVar[bool] = contextvars.ContextVar("grounding_listing_again", default=False)


@contextmanager
def _reading_again():
    """While it lasts, a read of the Data Catalog listing reads it again: a
    read that fails leaves what was read before to judge, and its warning
    says so (:func:`_catalog_listing`)."""
    token = _AGAIN.set(True)
    try:
        yield
    finally:
        _AGAIN.reset(token)


def _catalog_listing(project_id: str, user=None) -> tuple[list | None, list | None]:
    """One read of the Data Catalog listing for this project, as *user*,
    else as the request's account: ``(as the datasets domain lists it, as the
    dataflow lists it)``, the second :func:`_catalog_listing_items`. The
    first is what the catalog.search tool's rows are shaped from
    (``tools._catalog_rows_of``): a dataset Finder is shown both from one
    read (:func:`_discovery_listing`). ``(None, None)``, logged, when the
    catalog cannot be read, and the second None when what the dataflow lists
    cannot be. A first read that fails leaves catalog paths unknown for the
    run; a read again that fails (:func:`_reading_again`) leaves what was read
    before, and each warning says which."""
    again = _AGAIN.get()
    try:
        from flask import g, has_request_context

        from utk_curio.backend.app.datasets.application.catalog_service import (
            DatasetCatalogService,
        )

        if user is None:
            user = getattr(g, "user", None) if has_request_context() else None
        # No usage counts: the gate grounds no count, and counting reads every
        # dataflow of the account.
        listing = DatasetCatalogService(user).list_catalog(dataflow_id=project_id, consumer_counts=False)
        items = [item for item in (listing or {}).get("items") or [] if isinstance(item, dict)]
    except Exception:  # a broken catalog is data, never a run error
        if again:
            log.warning("Could not read the Data Catalog again for source grounding (project %s): "
                        "the grounding keeps what it read before", project_id, exc_info=True)
        else:
            log.warning(
                "Could not read the Data Catalog for source grounding (project %s): "
                "catalog paths are treated as unknown this run", project_id, exc_info=True,
            )
        return None, None
    try:
        listed = agents_dataflow_block.listed_of(project_id, user)
    except Exception:  # a broken record is data, never a run error
        if again:
            log.warning("Could not read again what project %s's dataflow lists for source grounding: "
                        "the grounding keeps what it read before", project_id, exc_info=True)
        else:
            log.warning(
                "Could not read what project %s's dataflow lists for source grounding: "
                "catalog paths are treated as unknown this run", project_id, exc_info=True,
            )
        return items, None
    return items, [{**item, "installed": False} if item.get("installed") and str(item.get("id")) not in listed
                   else item for item in items]


def _discovery_listing(project_id: str, *, user=None) -> tuple[list[dict], list | None]:
    """What a ``dataset.discover`` delegation reads of the Data Catalog, from
    one read of it (:func:`_catalog_listing`), as *user*, else as the
    request's account: ``(rows, items)``, the rows its Dataset Finder is
    shown and its candidates are checked against, as
    :func:`_catalog_rows_for_discovery` gives them, and the listing as the
    dataflow lists it, which what its node names is read against
    (:func:`unlisted_for`), as :func:`_catalog_listing_items` gives it.
    ``([], None)`` when the catalog cannot be read, as each reads one, and
    no rows when they cannot be shaped, logged, as :func:`_catalog_rows_for_discovery`
    gives none then."""
    raw, items = _catalog_listing(project_id, user=user)
    if raw is None:
        return [], items
    try:
        return tools._catalog_rows_of(raw), items
    except Exception:  # noqa: BLE001 - the delegate is told the catalog was unavailable
        log.warning("Data Catalog listing unavailable for project %s", project_id, exc_info=True)
        return [], items


def _catalog_grounding_refs(project_id: str, items: list | None = None) -> tuple[dict, dict]:
    """dev/114: ``(by_path, by_id)``, the datasets the datasets domain lists
    for this project, the SAME listing ``catalog.search`` serves, so a row the
    tool showed is grounded by construction: by resolved path (the historical
    literal form) and by id (the portable ``curio_data_path("<id>")`` call
    the loader recipe emits, resolved by the sandbox at run time). A failing
    catalog read degrades to empty maps (logged): the gate still refuses
    ungrounded sources, honestly, rather than inventing a neighborhood.
    *items*, the listing when the caller read it already, spares a second
    read (:func:`_catalog_listing_items`)."""
    if items is None:
        items = _catalog_listing_items(project_id)
    by_path: dict = {}
    by_id: dict = {}
    groups: dict[str, list] = {}
    for item in items or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        path = item.get("path")
        ref = source_grounding.CatalogRef(
            dataset_id=str(item.get("id")),
            title=str(item.get("title") or item.get("id") or ""),
            format=str(item.get("format") or ""),
            path=path if isinstance(path, str) else "",
            installed=bool(item.get("installed")),
            # A saved node output, as the Data Catalog's Computed rail lists it.
            computed=catalog_item_is_computed_provenance(item),
        )
        by_id[ref.dataset_id] = ref
        if isinstance(path, str) and path.strip():
            by_path[path] = ref
        group_id = item.get("groupId")
        if isinstance(group_id, str) and is_layer_group_id(group_id):
            groups.setdefault(group_id, []).append(item)
    # A layer group's own id, which ``curio_load_data("<group id>")`` loads as
    # its layers (a Data widget holds one once an OSM extract or a GeoPackage
    # is dropped), is known when its layers are.
    for group_id, members in groups.items():
        by_id.setdefault(group_id, source_grounding.CatalogRef(
            dataset_id=group_id,
            title=group_base_title(members, group_id),
            format=layer_group_kind(group_id) or "",
            path="",
            installed=any(bool(member.get("installed")) for member in members),
            computed=all(catalog_item_is_computed_provenance(member) for member in members),
        ))
    return by_path, by_id


def _catalog_reader(project_id: str):
    """``() -> (by_path, by_id) | None``: :func:`_catalog_grounding_refs` of
    the project's Data Catalog as the request's account reads it, read when it
    is called; None when the catalog cannot be read. A Solve's job and its
    pool's threads hold no request, so the account is taken now, in the
    request that starts the Solve, or the build or the chat's write whose
    grounding context it reads for (:func:`_grounding_catalog`)."""
    user = agents_askers.person()

    def _read():
        with _reading_again():
            items = _catalog_listing_items(project_id, user=user)
        return None if items is None else _catalog_grounding_refs(project_id, items)

    return _read


def _listing_read_again(user_key: str, project_id: str, base: dict, rows, *, user) -> tuple[dict, object] | None:
    """``(base, rows)``: a Solve's grounding base *base* (:func:`_solve_grounding_base`)
    and the Data Catalog rows *rows* its Dataset Finders are shown, with the
    listing as *user*, the person the Solve runs for, reads it now
    (:func:`_catalog_listing_items`): the base's datasets by path and by id,
    read (``catalog_read``), and the dataflow's datasets its builders'
    dataflow block lists; and *rows* read again too when they are
    unavailable (:func:`rows_unavailable`, as a read that failed gives
    them), else as they were, a listing that holds no dataset among them:
    rows that cannot be read stay so, for the next read. None when the
    listing cannot be read: then nothing changes."""
    with _reading_again():
        items = _catalog_listing_items(project_id, user=user)
    if items is None:
        return None
    if rows_unavailable(rows):
        rows = _catalog_rows_for_discovery(user_key, project_id, user=user)
    by_path, by_id = _catalog_grounding_refs(project_id, items)
    base = {**base, "catalog_paths": by_path, "catalog_ids": by_id, "catalog_read": True,
            "dataflow_datasets": agents_dataflow_block.datasets_in(items)}
    return base, rows


def reads_kept(base: dict, kept: Callable[[], dict], read_again: Callable[[], None] | None, lock) -> dict:
    """*base*, a Solve's grounding base (:func:`_solve_grounding_base`), whose
    reader of the Data Catalog (``read_catalog``) holds *lock* while it reads.
    While the base the Solve keeps (*kept*) is unread, it reads through
    *read_again*, which reads the listing again as the person the Solve runs
    for and keeps that read, the rows its Dataset Finders are shown among it
    (:func:`_listing_read_again`), so the first read that works, a round's own
    among them (:func:`_grounding_catalog`), is the Solve's for the rest of
    its pass. With no *read_again*, a Solve that runs for no person, it reads
    as *base*'s reader does. A Solve batch's reader
    (``SolveBatch._read_again_one_at_a_time``) and Solve this node's."""
    reader = base.get("read_catalog") if isinstance(base, dict) else None
    if not callable(reader):
        return base

    def _read():
        with lock:
            if read_again is None or kept().get("catalog_read", True):
                return reader()
            read_again()
            now = kept()
            if not now.get("catalog_read", True):
                return None
            return now.get("catalog_paths") or {}, now.get("catalog_ids") or {}

    return {**base, "read_catalog": _read}


def _session_grounding_evidence(
    user_key: str, project_id: str, loop_ctx: dict
) -> tuple[list[str], dict]:
    """dev/114: what this conversation already established — the user's own
    texts (the current message first) and every candidate row the runtime
    verified (persisted turns + this run's ``_verified_urls``). The task the
    runtime recorded for a delegate in its session is the delegating agent's
    words, not the user's (``sessions.a_persons_message``). A delegated write
    reads the chat that asked for it (``asked_in_session_id``), not the home
    chat it lands in."""
    texts: list[str] = []
    verified: dict = {}
    message = loop_ctx.get("message")
    if isinstance(message, str) and message.strip():
        texts.append(message)
    session_id = loop_ctx.get("asked_in_session_id") or loop_ctx.get("session_id")
    if isinstance(session_id, str):
        try:
            turns = sessions.read_turns(user_key, project_id, session_id)
        except Exception:
            turns = []
        for turn in turns:
            if sessions.a_persons_message(turn):
                texts.append(turn["text"])
            for part in turn.get("content") or []:
                if not isinstance(part, dict) or part.get("type") != "datasetCandidates":
                    continue
                for row in ((part.get("lanes") or {}).get("external") or []):
                    if not isinstance(row, dict):
                        continue
                    evidence = row.get("verification")
                    if (
                        isinstance(row.get("url"), str)
                        and isinstance(evidence, dict)
                        and evidence.get("status") == "verified"
                    ):
                        verified[row["url"]] = evidence
    for url, evidence in (loop_ctx.get("_verified_urls") or {}).items():
        verified[url] = evidence
    return texts, verified


def _grounding_catalog(project_id: str, base: dict | None) -> tuple[dict, dict, bool, object]:
    """``(by path, by id, read, read again)``: the Data Catalog a grounding
    context judges by (:func:`_grounding_context`), a Solve batch's base's
    when given (:func:`_solve_grounding_base`), else read now as the
    request's account (:func:`_catalog_listing_items`); whether that listing
    was read (``GroundingContext.catalog_read``); and its reader again, the
    base's, else one that reads it as the request's account
    (:func:`_catalog_reader`), as a build's rounds, which read it as they
    start, read it again while they run. A base whose listing could not be
    read is read again now with its reader, as a build reads it for each
    node's rounds: what the rounds decide before the first of them runs, a
    loader's Dataset Finder first among it (:func:`_names_none_held`), and
    what their gate judges then read the listing as it is, and only while no
    read works is it unread."""
    if base is not None:
        again = base.get("read_catalog")
        listing = (base.get("catalog_paths") or {}, base.get("catalog_ids") or {})
        read = bool(base.get("catalog_read", True))
        if not read and callable(again):
            try:
                fresh = again()
            except Exception:  # noqa: BLE001 - a read that fails leaves the listing unread
                fresh = None
            if fresh:
                listing, read = fresh, True
        return (*listing, read, again)
    items = _catalog_listing_items(project_id)
    by_path, by_id = _catalog_grounding_refs(project_id, items or [])
    return by_path, by_id, items is not None, _catalog_reader(project_id)


def _dataflow_paths(user_key: str, project_id: str) -> Callable[[], frozenset[str]]:
    """Reads the local paths the dataflow's nodes read as it is now
    (``GroundingContext.dataflow_paths``), in what Curio parses of each
    node's content by its template, and never in what a widget holds
    (``source_grounding.paths_read``); read once, when asked."""
    from utk_curio.backend.app.packages import service as packages_services

    @functools.lru_cache(maxsize=1)
    def _read() -> frozenset[str]:
        try:
            spec = dataflow_docs.read(user_key, project_id) or {}
            nodes = (spec.get("dataflow") or {}).get("nodes") or []
            templates = agents_roster._roster_templates(user_key, project_id) or {}
        except Exception:  # a dataflow that cannot be read grounds no path, never a run error
            log.warning("Could not read the paths project %s's nodes read for source grounding", project_id, exc_info=True)
            return frozenset()
        paths: set[str] = set()
        for node in nodes:
            if isinstance(node, dict):
                template = templates.get(packages_services.canonical_template_id(node.get("type")))
                paths |= source_grounding.paths_read(node.get("content"), template)
        return frozenset(paths)

    return _read


def _grounding_hints(user_key: str, project_id: str, loop_ctx: dict, verified: dict, secrets: dict) -> list[str]:
    """The corrective routes the gate names in a refusal
    (``GroundingContext.hints``), in this order: the Data Catalog's search
    when the run holds it; another agent's search for datasets when the
    run's agent offers it (:func:`_delegates_discovery`), else a URL
    verified in this conversation when *verified* holds one; synthetic
    data; and how to use the run's saved connection keys, six at most
    (:func:`_grounding_context`)."""
    hints: list[str] = []
    if "catalog.search" in (loop_ctx.get("granted") or []):
        hints.append(agent_text.message("grounding.hint-catalog-search"))
    if _delegates_discovery(user_key, project_id, loop_ctx.get("manifest")):
        hints.append(
            agent_text.message("grounding.hint-discover")
        )
    elif verified:
        hints.append(agent_text.message("grounding.hint-verified-url"))
    hints.append(
        agent_text.message("grounding.hint-synthetic")
    )
    if secrets:
        hints.append(
            agent_text.message(
                "grounding.hint-connection-key",
                use_lines="; ".join(
                ref.use_line for ref in list(secrets.values())[:6]
            ),
            )
        )
    return hints


def _grounding_context(
    user_key: str,
    project_id: str,
    loop_ctx: dict,
    *,
    node_type: object,
    params: dict | None = None,
    extra_texts: tuple = (),
    base: dict | None = None,
    is_data_loading: bool | None = None,
    request_texts: tuple = (),
    requested_ids=(),
    code_engine: str | None = None,
    chips: dict | None = None,
    current: str | None = None,
    names_of: dict | None = None,
) -> "source_grounding.GroundingContext":
    """dev/114 (DEC-072): everything the gate needs for ONE mint — catalog
    paths, the conversation's evidence, the run-budgeted prober, and the
    grant-aware corrective routes. ``base`` (a Solve batch's precomputed
    catalog paths / texts / verified map) replaces the per-mint reads; with
    or without it, the gate reads its Data Catalog again as
    ``GroundingContext.read_catalog`` says (:func:`_grounding_catalog`).

    The user's own messages, which hold the values a data-loading node's
    inline data may add, are the conversation's alone: not *extra_texts*
    (a delegate's intent) nor ``base`` (a Solve's task and goals), which a
    model often writes. *current* is the content the node holds now.

    Whether a loader's rows may be made up is asked of what is said of that
    loader: in a Solve, its own goal (*extra_texts* or *request_texts*) and
    what is said of every node (``base``'s ``asks``), so a goal that asks for
    made-up rows answers for no other loader of the same Solve.

    #411: the datasets the content must read are ``_requested_dataset_ids``
    plus ``requested_ids`` (the catalog rows the user confirmed for a Solve
    node), and it reads every one of those rows
    (``GroundingContext.picked_dataset_ids``). *names_of*, a loader, is tied
    to what it names (:func:`_tie_to_what_it_names`).

    *code_engine* is the engine the node's code runs in
    (``source_grounding.code_engine``), None for content that is no code: the
    gate holds the code's calls to it, and a Python node's imports to the
    modules a run hands it. *chips* are what a run resolves the node's chips
    with (:func:`_chip_context`), None where there is no dataflow."""
    from utk_curio.backend.app.packages import service as packages_services

    if is_data_loading is None:
        is_data_loading = bool(node_type) and source_grounding.loads_dataset(
            node_type, packages_services.roster_templates(user_key, project_id),
        )
    base_of = base if base is not None else {}
    keys = _keys_of(base, user_key)
    catalog_paths, catalog_ids, catalog_read, read_catalog = _grounding_catalog(project_id, base)
    if base is not None:
        texts = list(base.get("texts") or [])
        verified = dict(base.get("verified") or {})
        secrets = dict(base["secrets"]) if "secrets" in base else _connection_key_refs(keys)
        messages: tuple[str, ...] = ()
    else:
        texts, verified = _session_grounding_evidence(user_key, project_id, loop_ctx)
        secrets = _connection_key_refs(keys)
        messages = tuple(texts)
    models = dict(base_of["models"]) if "models" in base_of else _model_refs(user_key, project_id, keys)
    reachable, package_modules = None, None
    if code_engine == "python" and node_type:
        package_modules = (
            base_of["package_modules"] if "package_modules" in base_of
            else _package_modules(user_key, project_id, keys)
        )
        reachable = _reachable_modules(user_key, node_type, project_id, keys)
    texts.extend(t for t in extra_texts if isinstance(t, str) and t.strip())
    asks = [*base_of["asks"], *extra_texts, *request_texts] if "asks" in base_of else texts
    budget = _run_egress_budget(loop_ctx)
    pages = _run_page_budget(loop_ctx)
    cache: dict = loop_ctx.setdefault("_probe_cache", {})

    def _probe(url: str, *, headers=None, params=None) -> dict:
        keyed = bool(headers or params)
        if not keyed and url in cache:
            return cache[url]
        if budget.exhausted:
            return {
                "status": "unverified",
                "detail": agent_text.message("grounding.probe-budget-spent"),
            }
        if keyed:
            # dev/116: a probe carrying a connection key is evidence for ONE correction: never
            # cached under the bare URL, never a verified source (the caller redacts the outcome).
            return verify.verify_external_source(
                url, budget=budget, page_budget=pages, headers=headers, params=params,
            )
        result = verify.verify_external_source(url, budget=budget, page_budget=pages)
        if not (result.get("budgetSpent") or result.get("notMadeNow")):
            # Cut off by its budget, or its lookup or its connection not made
            # now, it found nothing of the URL: a later probe asks again.
            cache[url] = result
        if result.get("status") == "verified":
            loop_ctx.setdefault("_verified_urls", {})[url] = result
            # The context's own map too: a URL the gate verified THIS run is
            # evidence the next correction round is handed (dev/115 field fix,
            # 2026-09-08 — the current content's Census URL passed the gate by
            # probe, the correction saw an empty ``verifiedUrls`` and the
            # content builder rightly declined to write code).
            verified[url] = result
        return result

    hints = _grounding_hints(user_key, project_id, loop_ctx, verified, secrets)
    secret_values = _exec_secrets_resolver(keys)
    folders = source_grounding.whole_paths(texts)
    ctx = source_grounding.GroundingContext(
        catalog_paths=catalog_paths,
        catalog_ids=catalog_ids,
        catalog_read=catalog_read,
        read_catalog=read_catalog,
        # A lone /name may be a skill's, which a chat message names so.
        user_paths=source_grounding.user_paths(texts) | {p for p in folders if re.search(r"[^\\/][\\/]+[^\\/]", p)},
        user_folders=folders,
        dataflow_paths=_dataflow_paths(user_key, project_id),
        missing_paths=loop_ctx.setdefault("_missing_paths", set()),
        verified_urls=verified,
        synthetic_requested=source_grounding.synthetic_requested(asks, params),
        is_data_loading=is_data_loading,
        probe=_probe,
        hints=hints,
        secrets=secrets,
        secret_values=lambda names: secret_values(
            [f'curio_secret("{n}")' for n in names]
        ),
        requested_dataset_ids=(
            _requested_dataset_ids(loop_ctx, request_texts, catalog_ids) | set(requested_ids)
        ),
        picked_dataset_ids=frozenset(requested_ids),
        code_engine=code_engine,
        models=models,
        reachable_modules=reachable,
        package_modules=package_modules,
        chips=chips,
        user_messages=messages,
        current_content=current,
    )
    return _tie_to_what_it_names(ctx, names_of) if is_data_loading else ctx


def _tie_to_what_it_names(ctx: "source_grounding.GroundingContext", node: dict | None):
    """*ctx*, the grounding context of a build's round of *node*, a
    data-loading node the user picked no source for (:func:`_names_unless_picked`),
    tied to the datasets *node* names (:func:`datasets_named_by`) from its
    first round, when it names any, and to the choices of a widget an input
    picks for, one of which it loads (``GroundingContext.named``,
    :func:`datasets_tied_to`): a read of another dataset is refused, naming
    them, so no round builds it on another. What it names itself, those
    choices left out, is what #1673's rule reads
    (``GroundingContext.named_itself``, :func:`_names_none_held`), the
    choices only for a node that names nothing itself (:func:`_what_it_loads`)."""
    tying = _named_ids(node, ctx.catalog_ids, choices=True)
    if tying:
        ctx.named = frozenset(tying)
        ctx.named_itself = frozenset(_named_ids(node, ctx.catalog_ids))
        ctx.tied = datasets_tied_to(node, ctx)
    return ctx


def _delegates_discovery(user_key: str, project_id: str, manifest) -> bool:
    """Whether *manifest*'s agent asks another for datasets: its delegation
    paragraph offers ``dataset.discover`` (``delegation.offered_capability_entries``,
    the list the run is given)."""
    if not getattr(manifest, "delegates_to", None):
        return False
    try:
        spec = projects_storage.read_spec(user_key, project_id) or {}
        installed = set(project_agents.project_agents(spec))
        return any(
            capability == "dataset.discover"
            for capability, _name in delegation.offered_capability_entries(user_key, installed, manifest)
        )
    except Exception:  # noqa: BLE001 - an unreadable definition delegates nothing
        return False


def _requested_dataset_ids(loop_ctx: dict, request_texts: tuple, catalog_ids: dict) -> set[str]:
    """#411: the catalog ids named in the message this run answers, or in
    ``request_texts`` (a Solve node's own goal). #867: a message that names
    none, such as "go ahead", acts on the user's previous message, so the ids
    that one names are requested. An id in an older turn, the dataflow's task
    or another node's goal restricts nothing."""
    named = source_grounding.named_dataset_ids([loop_ctx.get("message"), *request_texts], catalog_ids)
    if named:
        return named
    return source_grounding.named_dataset_ids([loop_ctx.get("previous_message")], catalog_ids)


def _gate_generated_content(
    user_key: str,
    project_id: str,
    loop_ctx: dict,
    *,
    code: str,
    engine: object,
    node_type: object,
    params: dict | None = None,
    extra_texts: tuple = (),
    base: dict | None = None,
    is_data_loading: bool | None = None,
    request_texts: tuple = (),
    requested_ids=(),
    chips: dict | None = None,
    node_id: str | None = None,
    widgets: list | None = None,
    current: str | None = None,
    names_of: dict | None = None,
    for_a_package: bool = False,
) -> tuple["source_grounding.GroundingVerdict", str | None]:
    """The ONE call every agent-authored-content boundary makes (dev/114):
    ``(verdict, refusal_text | None)``. The refusal is model-correctable
    (DEC-067) and names only routes this run can take. *engine* is the one
    the node's code runs in (``source_grounding.code_engine``), None for
    content that is no code, which is read as a document; *chips*, what a
    run resolves the node's chips with (:func:`_chip_context`); *current*,
    the content the node holds now, the user's own; *names_of*, the node a
    build writes while the user has picked no source for it, which the
    datasets a data-loading node names tie (:func:`_grounding_context`);
    *for_a_package*, whether the code is a package template's, which other
    dataflows use too, so no path this dataflow's nodes read grounds it.
    Content whose sources are grounded and that is a chart's or a map's
    document is then checked as Solve checks one (:func:`_document_refusal`),
    for *node_id*'s saved node, or for the node a node.create adds with the
    *widgets* it declares: its refusal comes with a verdict that is ``ok``."""
    code_engine = engine if isinstance(engine, str) and engine else None
    ctx = _grounding_context(
        user_key, project_id, loop_ctx, node_type=node_type, params=params,
        extra_texts=extra_texts, base=base, is_data_loading=is_data_loading,
        request_texts=request_texts, requested_ids=requested_ids, code_engine=code_engine, chips=chips,
        current=current, names_of=names_of,
    )
    if for_a_package:
        ctx.dataflow_paths = None
    verdict = source_grounding.check_grounding(code, code_engine or "python", ctx)
    if not verdict.ok:
        return verdict, source_grounding.refusal_text(verdict, ctx)
    return verdict, _document_refusal(user_key, project_id, node_type, code, node_id=node_id, widgets=widgets)


#: The id the node a node.create adds goes by while its document is checked.
_PROPOSED_NODE_ID = "__proposed__"


def _document_refusal(
    user_key: str, project_id: str, node_type: object, code: object, *,
    node_id: str | None = None, widgets: list | None = None,
) -> str | None:
    """Why a chart's or a map's document an agent wrote does not validate, as
    Solve's document check says it (``document_validation``), or None; None
    for any other content. Its fields are not held to columns: a proposal's
    run is never handed its inputs' columns (DEC-063). Nor is an input it
    draws as map tiles held to the node's: the node may be wired after. Of a
    document a function of the node's package takes, only where it is no JSON
    (``execution/document_call.py``): its run says the rest."""
    if not isinstance(node_type, str) or not node_type or not isinstance(code, str):
        return None
    from utk_curio.backend.app.packages import service as packages_services

    try:
        templates = {t["id"]: t for t in packages_services.available_templates(user_key, project_id)}
    except Exception:  # noqa: BLE001 - an unreadable roster falls to the offline tables
        templates = {}
    grammar_id = workflow_spec.grammar_id_of(node_type, templates)
    run = workflow_spec.document_run_of(node_type, templates)
    if run is not None:
        _call, mistake = document_call.as_call(code, run)
        return mistake and document_validation.refusal_text(node_type, {"detail": mistake}, grammar_id=grammar_id)
    grammar = document_validation.grammar_of(node_type, grammar_id)
    if grammar is None:
        return None
    row = templates.get(node_type.split("@", 1)[0]) or {}
    verdict = document_validation.validate(
        node_type, _proposed_document(user_key, project_id, node_type, code, node_id, widgets, templates, grammar),
        grammar_id=grammar_id, content_kind=row.get("contentKind"),
    )
    if verdict["status"] != document_validation.STATUS_INVALID:
        return None
    return document_validation.refusal_text(node_type, verdict, grammar_id=grammar_id)


def _proposed_document(user_key, project_id, node_type, code, node_id, widgets, templates, grammar) -> str:
    """*code* with its references resolved as far as the dataflow knows them,
    as the canvas resolves them before it draws: the node's widgets, its
    wired inputs and their boxes. The node is *node_id*'s
    saved one, or the one a node.create adds, with the *widgets* it declares.
    A reference nothing resolves yet, such as the input chip of a circle no
    edge reaches, is left as written, and the validator reads it as Solve
    reads one of a node the saved dataflow does not hold."""
    spec_doc = projects_storage.read_spec(user_key, project_id) or {}
    dataflow = spec_doc.get("dataflow") if isinstance(spec_doc.get("dataflow"), dict) else {}
    nodes = [n for n in dataflow.get("nodes") or [] if isinstance(n, dict)]
    if node_id is None:
        node_id = _PROPOSED_NODE_ID
        nodes.append({"id": node_id, "type": node_type, "content": code,
                      "metadata": {"widgets": list(widgets or [])}})
    labels = {template_id: row.get("label") or "" for template_id, row in templates.items() if isinstance(row, dict)}
    try:
        spec = workflow_spec.parse_workflow_dict({**spec_doc, "dataflow": {**dataflow, "nodes": nodes}}, labels=labels)
    except Exception:  # noqa: BLE001 - a dataflow that cannot be read resolves nothing
        return code
    node = next((n for n in spec.nodes if n.id == node_id), None)
    if node is None:
        return code
    node = replace(node, may_stay_empty=workflow_spec.may_stay_empty(node.raw_type, templates))
    resolved, _unresolved_yet = spec.node_code_and_problems(node, "json", code, grammar)
    return resolved


def _loader_calls(kind: str) -> str:
    """The calls the gate reads a Data Catalog item of *kind* (``dataset`` or
    ``collection``) from, as the functions page gives them:
    ``curio_load_data("<id>") or curio_data_path("<id>")``."""
    names = [
        name for name, function in source_grounding.page_functions().items()
        if source_grounding.catalog_kind(function) == kind
    ]
    return " or ".join(f'{name}("<id>")' for name in names)


def _chip_context(spec: dict | None, node_id: object = None, widgets=None, *, widgets_tab: bool = True) -> dict | None:
    """What a run resolves a node's chips with, as ``WorkflowSpec.node_code``
    gives it: the node's widgets, its wired circles, each with the scenario
    label its rows carry, and the node's selection tags. *widgets* are those
    of a node the dataflow does not hold yet, as node.create adds it.
    *widgets_tab* is false for a node whose template has no Widgets tab,
    which the run tells so (``widgetsTab``). None without a dataflow."""
    from utk_curio.backend.app.execution import workflow_spec

    if not isinstance(spec, dict):
        return None
    try:
        flow = workflow_spec.parse_workflow_dict(spec)
        node = next((n for n in flow.nodes if n.id == node_id), None) if node_id else None
        labels = flow.input_scenarios(node.id) if node is not None else {}
        return {
            "widgets": list(widgets or []) if node is None else node.widgets,
            "inputs": [
                {"slot": slot, **({"scenario": labels[slot]} if slot in labels else {})}
                for slot in (flow.input_slots(node.id) if node is not None else [])
            ],
            "selections": node.selections if node is not None else [],
            "widgetsTab": widgets_tab,
        }
    except Exception:  # noqa: BLE001 - a dataflow that cannot be read resolves no chip
        log.warning("Could not read the dataflow to resolve chips for source grounding", exc_info=True)
        return None


def _reference_problems(
    code: str, current: str, engine: str | None, chips: dict | None, *, run: str | None = None,
) -> list[str]:
    """The run's own words for each reference in *code*, an agent's code for
    a node, that the node's run would refuse: what
    ``code_references.resolve_references`` says over the node's chips
    (*chips*, as :func:`_chip_context` gives them), as ``WorkflowSpec.node_code``
    calls it, each once, in the code's order. None for content that is no
    code (no *engine*: a chart's or a map's spec, which
    :func:`_document_refusal` judges), and none where the dataflow cannot be
    read (no *chips*). A document that *run*, a function of its package,
    takes is read as that call, as its run reads it. As the editor marks a node's chips, an empty Data
    waiting for its data is not the code at fault (``waits_for_data``); and a
    reference the node's code holds now (*current*) is the user's own, however
    often *code* reads it. A node with no Widgets tab (*chips*' ``widgetsTab``
    false) is told so, as its run tells it."""
    if run is not None:
        code, current, engine = document_call.as_call(code, run)[0], document_call.as_call(current, run)[0], "python"
    if engine is None or chips is None:
        return []
    # The language a run resolves the code in (``run_engine.sent_code``).
    language = "javascript" if engine == "javascript" else "python"
    widgets = chips.get("widgets") or []

    def problems(text: str) -> list[str]:
        _resolved, found = resolve_references(
            text, widgets, language, chips.get("inputs") or (), selections=chips.get("selections") or (),
            widgets_tab=chips.get("widgetsTab", True) is not False,
        )
        return [problem["message"] for problem in found if not waits_for_data(problem, widgets)]

    held = set(problems(current))
    return [message for message in dict.fromkeys(problems(code)) if message not in held]


def _source_grounding_inputs(ctx: "source_grounding.GroundingContext") -> dict:
    """dev/114: the grounding a tool-less content delegate is HANDED (the
    DEC-063 pattern: evidence as inputs): the catalog datasets, each by its
    id, its title and the line that reads it by its id, never its path on the
    server, which names the store of the account that holds it (dev check of
    11-30, side finding 5); the paths the user typed, those the dataflow's
    nodes read that the gate lets the node read too
    (``source_grounding.usable_dataflow_paths``), the URLs already verified,
    and the rule. Bounded; plain data. A loader whose Dataset Finder found
    nothing to pick, or whose source the user picked, is handed only the
    datasets tied to it (``ctx.tied``), the ones the gate lets it load
    (:func:`_handed_datasets`)."""
    datasets = [
        {
            "datasetId": ref.dataset_id,
            "title": ref.title,
            "format": ref.format,
            **_used_by(ref),
        }
        for ref in _handed_datasets(ctx)
    ]
    secrets = [
        {
            "name": ref.name,
            "host": ref.host,
            "delivery": ref.delivery,
            "use": ref.use_line,
        }
        for ref in list((ctx.secrets or {}).values())[:24]
    ]
    return {
        "catalogDatasets": datasets,
        "userPaths": sorted(ctx.user_paths)[:24],
        "dataflowPaths": source_grounding.usable_dataflow_paths(ctx)[:24],
        "verifiedUrls": sorted(ctx.verified_urls)[:24],
        "availableSecrets": secrets,
        "syntheticRequested": bool(ctx.synthetic_requested),
        "rule": agent_text.message(
            "grounding.source-rule", dataset_calls=_loader_calls('dataset'),
            collection_calls=_loader_calls('collection'),
            keyed_host=" " + agent_text.message("grounding.source-rule-keyed-host")
                if secrets else
                " " + agent_text.message("grounding.source-rule-no-key"),
            synthetic=" " + agent_text.message("grounding.source-rule-synthetic")
                if ctx.synthetic_requested else "",
            typed_values=" " + agent_text.message("grounding.source-rule-typed-values")
                if ctx.user_messages else "",
        ),
    }


def _used_by(ref: "source_grounding.CatalogRef") -> dict:
    """The line that reads the dataset *ref* by its id (``use``); for one of
    several files, whose own path is that of their list, the line that loads
    them all, and its ``files`` (``tools.dataset_loads``)."""
    if ref.format != "bundle":
        return {"use": ref.use_line}
    loads = tools.dataset_loads({"id": ref.dataset_id, "format": ref.format, "path": ref.path})
    return {"use": loads.pop("loader", ref.use_line), **loads}


#: How many Data Catalog datasets a content delegate is handed at most
#: (:func:`_handed_datasets`).
HANDED_DATASETS = 24


def _handed_datasets(ctx: "source_grounding.GroundingContext") -> list:
    """The Data Catalog datasets a content delegate is handed, at most
    :data:`HANDED_DATASETS`: those the listing lists, as its last read again
    lists them when one was made (``listed_now``: a dataset deleted since the
    rounds read the listing is gone), each one the node may load
    (``source_grounding._not_tied``), the datasets the user asked for by id
    first (``requested_dataset_ids``, the loader's picks among them), so no
    cut leaves one of them out. Ids are read bare (``bare_dataset_id``)."""
    bare = source_grounding.bare_dataset_id
    now = None if ctx.listed_now is None else {bare(dataset_id) for dataset_id in ctx.listed_now}
    asked = {bare(dataset_id) for dataset_id in ctx.requested_dataset_ids or ()}
    refs = [
        ref for dataset_id, ref in ctx.catalog_ids.items()
        if (now is None or bare(dataset_id) in now) and not source_grounding._not_tied(ref, ctx)
    ]
    return sorted(refs, key=lambda ref: bare(ref.dataset_id) not in asked)[:HANDED_DATASETS]


def _model_refs(user_key: str, project_id: str | None = None, keys: str | None = None) -> dict[str, tuple[int, ...]]:
    """The models a run of the dataflow *project_id* loads, ``{model id:
    (major, ...)}``: the model packages its account's store holds, which
    ``models.search`` lists and a node's ``curio_load_model`` runs; for a run
    an editor the dataflow's owner invited asked for, whose storage key
    *keys* (:func:`_keys_of`) is not her *user_key*, those of hers the
    dataflow uses and his own (``packages.RunsPackages``). A store that
    cannot be read holds none, so the gate refuses every model, as it does
    every key."""
    from utk_curio.backend.app.packages import service as packages_services

    try:
        held = packages_services.RunsPackages(user_key, project_id, keys).models()
    except Exception:  # noqa: BLE001 - an unreadable store adds no model
        log.warning("Could not read the models of %s for source grounding", user_key, exc_info=True)
        return {}
    models: dict[str, set[int]] = {}
    for item in held:
        if item.folder.name == item.manifest.dir_name:
            models.setdefault(item.manifest.package_id, set()).add(item.manifest.major)
    return {model_id: tuple(sorted(majors)) for model_id, majors in models.items()}


def _editors_owners(user_key: str, project_id: str, keys: str | None):
    """For a run an editor the dataflow's owner invited asked for, whose
    storage key *keys* (:func:`_keys_of`) is not the owner's *user_key*: the
    owner's packages the dataflow uses (``packages.OwnersPackages``), which
    the editor's runs read from her store. None for the owner's own run. The
    agents' routes admitted the editor (``access.agents_role``), so no
    database is asked: a Solve's job runs on a thread of its own."""
    if not keys or not project_id or keys == user_key:
        return None
    from utk_curio.backend.app.packages import service as packages_services

    return packages_services.OwnersPackages(user_key, project_id)


def _package_modules(user_key: str, project_id: str, keys: str | None = None) -> dict:
    """Every module a package ships, by name, with the nodes that import it
    (``packages.module_index``). For an editor's run (*keys*), those of the
    dataflow's packages and the editor's own, as the run gets them, and none
    of the owner's other packages. It never raises: what it cannot read adds
    nothing, so the gate judges no import of it."""
    from utk_curio.backend.app.packages import service as packages_services

    owners = _editors_owners(user_key, project_id, keys)
    if owners is None:
        return packages_services.module_index(user_key, project_id)
    return packages_services.module_index(keys, project_id, owners=owners)


def _reachable_modules(user_key: str, node_type: object, project_id: str,
                       keys: str | None = None) -> frozenset[str]:
    """The modules a run hands a node of *node_type* (``packages.modules_for_node``,
    the run's own reader): those of its package and of the packages it
    depends on, for an editor's run (*keys*) as that run gets them. A
    built-in Python node gets the built-in package's."""
    from utk_curio.backend.app.packages import service as packages_services

    owners = _editors_owners(user_key, project_id, keys)
    if owners is None:
        found = packages_services.modules_for_node(user_key, node_type, project_id)
    else:
        found = packages_services.modules_for_node(keys, node_type, project_id, owners=owners)
    sources = found if isinstance(found, list) else [found] if isinstance(found, dict) else []
    return frozenset(name for source in sources for name in source.get("names") or ())


def _keys_of(base: dict | None, user_key: str, user=None) -> str:
    """The storage key whose saved connection keys a run lists and resolves:
    whoever asked for it, as a Solve's grounding base recorded them in the
    request thread (``"keys"``), else *user* or the request's account
    (``askers.keys_account``). An invited editor's run so names the editor's
    keys alone, never the owner's, and no value of the owner's resolves."""
    if isinstance(base, dict) and isinstance(base.get("keys"), str):
        return base["keys"]
    return agents_askers.keys_account(user_key, user)


def _connection_key_refs(user_key: str) -> dict:
    """dev/116: the saved connection keys of the account *user_key*, whoever
    asked for the run (:func:`_keys_of`), as ``SecretRef``s: names, hosts and
    delivery, never values. Read in the request thread; a missing or
    unreadable store is simply no keys."""
    from utk_curio.backend.app.users.connection_keys import default_store

    try:
        return {
            ref.name: source_grounding.SecretRef(ref.name, ref.host, ref.delivery)
            for ref in default_store().list(user_key)
        }
    except Exception:
        return {}


def _exec_secrets_resolver(user_key: str):
    """dev/116: ``codes -> {name: value}`` for the ``curio_secret("<name>")``
    calls in *codes* — the ONE reader of values on the agent path. The user
    key, that of whoever asked for the run (:func:`_keys_of`), is captured
    here (request thread); the store needs no request context, so a job
    thread may call the closure per round (dev/115 lesson 1). A look-up
    that only keeps a text without the values (*touch* false) marks no key
    used."""
    from utk_curio.backend.app.users.connection_keys import default_store, secret_names

    def _resolve(codes, *, touch: bool = True) -> dict:
        names: list[str] = []
        for code in codes or ():
            for name in secret_names(code):
                if name not in names:
                    names.append(name)
        if not names:
            return {}
        try:
            return default_store().resolve(user_key, names, touch=touch)
        except Exception:
            return {}

    return _resolve


def _saved_key_values(user_key: str) -> dict:
    """The values of every saved connection key of the account *user_key*,
    whoever asked for the run (:func:`_keys_of`), by name, looked up marking
    none used: what a text made of what its runs read is kept without.
    Raises when the store cannot be listed, so its caller keeps nothing of
    such a text (``askers.saved_key_values``)."""
    return agents_askers.saved_key_values(user_key)


def _solve_grounding_base(
    user_key: str, project_id: str, spec: dict | None, nodes_by_id: dict, targets: list
) -> dict:
    """dev/114: ONE grounding base per Solve batch, built in the request
    thread (workers hold no request context): catalog paths, the mission and
    plan texts (the human-authored intents), the session-free verified
    map (empty: Solve has no candidates transcript of its own), the models
    a run loads and the modules its packages ship (an invited editor's:
    :func:`_model_refs`, :func:`_package_modules`), and the saved keys of whoever asked
    for the Solve, with the storage key they are under (``"keys"``,
    :func:`_keys_of`). ``"read_catalog"`` reads the Data Catalog again, as
    the same account, for a gate that meets an id the first read did not
    find (:func:`_catalog_reader`). ``"asks"`` are the texts that may ask for
    made-up rows for each node alike: the mission, and the goal of a base
    made for one node alone."""
    dataflow = (spec or {}).get("dataflow") or {}
    asks = [str(dataflow.get("task") or ""), str(dataflow.get("name") or "")]
    goals = [str((nodes_by_id.get(node_id) or {}).get("goal") or "") for node_id in targets]
    if len(goals) == 1:
        asks += goals
    items = _catalog_listing_items(project_id)
    by_path, by_id = _catalog_grounding_refs(project_id, items or [])
    keys = _keys_of(None, user_key)
    return {
        "catalog_paths": by_path,
        "catalog_ids": by_id,
        # Whether those were read: a listing that could not be is no word of
        # what it holds (``GroundingContext.catalog_read``).
        "catalog_read": items is not None,
        "read_catalog": _catalog_reader(project_id),
        "texts": [t for t in dict.fromkeys([*asks, *goals]) if t.strip()],
        "asks": asks,
        "verified": {},
        "keys": keys,
        "secrets": _connection_key_refs(keys),
        "models": _model_refs(user_key, project_id, keys),
        "package_modules": _package_modules(user_key, project_id, keys),
        # The dataflow's datasets with their lines, for the dataflow block
        # each node's content-mode runs are given, from the same listing.
        "dataflow_datasets": agents_dataflow_block.datasets_in(items),
    }

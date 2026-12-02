"""The datasets a loader an agent built reads, and who adds them to its dataflow.

Application layer of the agents package. Each reader of a dataflow resolves
the Data Catalog ids a loader's code names its own way
(``DatasetCatalogService.resolve_execution_paths``): the owner's runs read her
own store, and an editor she invited reads, of hers, only the datasets the
dataflow lists, then his own store and the shared catalog. A dashboard
viewer's run reads as the owner (``runs/viewer.py``).

What the dataflow lists is read from its owner's own record
(``installed.listed_by_the_owner``, ``collaboration.owner_uses``): the
folders she put in it herself that its refs still name. Never from the refs
of the dataflow's doc alone, which an editor's tab writes too. A layer group
is read as its reader's runs read it: an editor's build, by the layers he can
see (:func:`_layers_read`).

While the dataflow has editors, everything a build's run executes may read
only what the dataflow lists and what Curio ships (:func:`before_the_run`):
every node of the run's slice, of every kind, as the build took it
(``VerifiedRounds._round_nodes``, the codes its datasets are looked up for).
Anything else stops the run before the sandbox, since a run's trail, which
every editor reads in the node's chats, may hold its rows. A dataset of her
own store her build reads is asked of her, on the card an editor's request
uses (``editor_requests.ask``'s *her_build*), and one of his own store his
build reads is asked of her as his pick of it is
(``dataset_selection._ask_the_owner``); the node waits for her review. Any
other dataset, an ask that cannot be filed, or a build whose asker is not
known runs nothing and fails. With no editors nothing is asked: her runs read
her store.

After the rounds, by the code a loader's round wrote (:func:`reads`), never
by the words of a goal or a task, which an editor writes as the owner does:

* **Nothing of hers joins the dataflow from shared text.** Her build adds a
  dataset Curio ships that its code reads, as a pick of it adds it
  (``acquire._add_to_the_dataflow``), and an editor's request for it settles,
  since it is not hers. A dataset of her own store is never added by a build.
* **No editor's build looks into her store.** His build grounds and asks by
  his own listing, which holds of hers only what the dataflow lists, so an id
  or a title of hers he names is one that exists nowhere. A dataset Curio
  ships that his loader's code reads asks her, as his pick of it does, and the
  loader waits for her review as such a pick does: ``awaiting-install``,
  nothing written.

While her review of what a node's source waits for stands, its build asks no
model (:func:`wait_before_the_rounds`), until the node holds a newer source of
its own, as ``grounding._node_own_source`` reads one. Her Apply ends the wait
(``dataset_selection.settle_source_waits``), and so does an add of her own of
the dataset (Add to project, Add to all projects, her Apply of an install
card, her build's add of a dataset Curio ships:
``editor_requests.settle_listed``); her Dismiss ends it saying she declined,
which stands until a new pick or a changed goal
(``dataset_resolution.declined_of``); and once no editor is left, what her
build asked her for leaves her review and the wait ends
(``editor_requests.drop_her_builds``), her own ask that joined an editor's
request among it. A node whose slice reads what she was asked for waits too,
asking no model, and her chat's write of a loader on a dataset of hers leaves
its wait with its Dataset Finder, as her build's does. The chat that asked for
the build says once that Curio asked her (:func:`asked_said`).

The builds this covers are Build & validate's, a plan row's Solve's, Solve
this node's and a plan's Solve's (``rounds._verified_content_rounds``'
*joins_the_dataflow*), and a chat's write or create of a loader
(``mint._mint_node_content_write`` and ``_mint_node_create``,
:func:`before_a_write`, :func:`after_a_write`), which runs nothing.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import logging

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import catalog as agents_catalog
from utk_curio.backend.app.agents.application import dataset_resolution as agents_dataset_resolution
from utk_curio.backend.app.agents.application import dataset_selection as agents_dataset_selection
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.proposals import acquire as agents_acquire
from utk_curio.backend.app.agents.application.solve import simulation as agents_simulation
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
from utk_curio.backend.app.datasets.domain.constants import is_layer_group_id
from utk_curio.backend.app.execution.code_references import node_run_code
from utk_curio.backend.app.projects import editor_requests as projects_editor_requests
from utk_curio.backend.app.projects import storage as projects_storage

log = logging.getLogger(__name__)

#: The kind of request a dataset is asked of the dataflow's owner as.
_DATASETS = "datasets"
#: The evidence kind of a loader whose dataset the dataflow's owner declined
#: to add (her Dismiss of the request), which ends before any round while its
#: goal is the one she declined it for.
DECLINED = "declined"


# ── what a loader reads, and whose it is ────────────────────────────────────


def reads(node: dict, code: str) -> list[str]:
    """The Data Catalog ids the loader *node* reads with *code* as its code,
    first seen first: those its ``curio_load_data``, ``curio_data_path`` and
    ``curio_load_collection`` calls name, as its run writes its widgets into
    them (``node_run_code``), the ids ``/processPythonCode`` resolves."""
    return dataset_ids_in_code(node_run_code({**(node or {}), "content": str(code or "")}))


def not_listed(user_key: str, project_id: str, ids, *, store_key: str | None = None, listed: set[str] | None = None,
               shared: tuple | None = None) -> list[str]:
    """Those of *ids* the dataflow *project_id*, which the store *user_key*
    holds, does not list by its owner's own record
    (``installed.listed_by_the_owner``, or *listed* when the caller read it):
    never by the refs of its doc, which an editor's tab writes too. A layer
    group's id is listed when every layer of it its run reads is
    (:func:`_layers_read`, of the shared catalog *shared*, else read once
    here): for an editor's build, whose own store is *store_key*, those he
    can see. A computed output is listed only as any dataset is: one made
    from her data before an editor came may hold its rows."""
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner

    ids = list(ids or ())
    if not ids:
        return []
    if listed is None:
        listed = listed_by_the_owner(user_key, project_id)
    if shared is None and any(is_layer_group_id(dataset_id) for dataset_id in ids):
        shared = _shared_catalog()
    out: list[str] = []
    for dataset_id in ids:
        if dataset_id in out:
            continue
        if is_layer_group_id(dataset_id):
            layers = _layers_read(user_key, dataset_id, listed, store_key=store_key, shared=shared)
            if layers and layers <= listed:
                continue
        elif dataset_id in listed:
            continue
        out.append(dataset_id)
    return out


def _shared_catalog() -> tuple[set[str], dict[str, set[str]]]:
    """The shared Data Catalog, read once for a check: the ids of what Curio
    ships and the layers of each layer group of them
    (``editor_requests.shared_index``)."""
    from utk_curio.backend.app.datasets.application import editor_requests as datasets_editor_requests

    return datasets_editor_requests.shared_index()


def _layers_read(user_key: str, group_id: str, listed: set[str], *, store_key: str | None = None,
                 shared: tuple) -> set[str]:
    """The layers of the group *group_id* a run reads, as its reader's runs
    read the group (``listing.py``'s ``members_of``): for her build, each
    layer of it her store *user_key* holds; for an editor's, whose own store
    is *store_key*, each of hers the dataflow lists (*listed*) and each of
    his own, never a layer of hers it does not list, which would tell him
    the group has more; and for both, each the shared catalog *shared*
    holds. None when a store's datasets do not read: the group is then
    neither listed nor Curio's."""
    layers = _layers_of(user_key, group_id)
    if layers is not None and store_key is not None and store_key != user_key:
        his = _layers_of(store_key, group_id)
        layers = None if his is None else (layers & listed) | his
    return None if layers is None else layers | set(shared[1].get(group_id) or ())


def _layers_of(store_key: str, group_id: str) -> set[str] | None:
    """The ids of the layers of the group *group_id* the store *store_key*
    holds (:func:`_store_datasets`); None when its datasets do not read."""
    held = _store_datasets(store_key)
    return None if held is None else {dataset_id for dataset_id, group in held if group == group_id}


#: The store reads of the check running on this thread, by store key, so a
#: check reads each store's index once (:func:`_one_read_per_store`).
_STORE_READS: contextvars.ContextVar[dict | None] = contextvars.ContextVar("loader_datasets_store_reads",
                                                                          default=None)


@contextlib.contextmanager
def _one_read_per_store():
    """Within it, each store's datasets are read once (:func:`_store_datasets`)."""
    token = _STORE_READS.set({}) if _STORE_READS.get() is None else None
    try:
        yield
    finally:
        if token is not None:
            _STORE_READS.reset(token)


def _reads_each_store_once(check):
    """*check*, a check of a build or a write, reading each store once."""

    @functools.wraps(check)
    def once(*args, **kwargs):
        with _one_read_per_store():
            return check(*args, **kwargs)

    return once


def _store_datasets(store_key: str) -> list[tuple[str, str | None]] | None:
    """The ``(id, layer group)`` of each dataset the store *store_key* holds:
    by its index, else by its manifests on disk when the index does not read
    (``index.rows_or_manifests``), since the index's safe read answers an
    empty store on any failure; None when neither reads, so every check
    treats the store's every dataset and layer as hers. A copy of a dataset
    Curio ships, which the index leaves out, is none."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    reads = _STORE_READS.get()
    if reads is not None and store_key in reads:
        return reads[store_key]
    rows = index_repo.rows_or_manifests(store_key)
    held = None if rows is None else [(str(row.dataset_id), row.group_id or None) for row in rows.values()
                                      if row.dataset_id]
    if reads is not None:
        reads[store_key] = held
    return held


def _shipped(user_key: str, ids, *, listed: set[str], shared: tuple, store_key: str | None = None) -> list[str]:
    """Those of *ids* Curio ships as the run's reader reads them: a dataset
    the shared catalog *shared* holds that the reader's own store does not
    (*store_key*, his, else *user_key*, hers), since a store's own copy is
    read first, however it was published; and a layer group each layer of
    which its run reads (:func:`_layers_read`) is listed (*listed*) or so
    shipped. A layer published from her store keeps its group's id, so a
    group of hers with a layer published is still hers."""
    ids = list(ids or ())
    if not ids:
        return []
    own = _held_ids(store_key or user_key)

    def curios(dataset_id: str) -> bool:
        return dataset_id in shared[0] and dataset_id not in own

    out: list[str] = []
    for dataset_id in ids:
        if is_layer_group_id(dataset_id):
            layers = _layers_read(user_key, dataset_id, listed, store_key=store_key, shared=shared)
            if layers and all(layer in listed or curios(layer) for layer in layers):
                out.append(dataset_id)
        elif curios(dataset_id):
            out.append(dataset_id)
    return out


def _adds_of(shipped: list[str], *, listed: set[str], shared: tuple) -> list[str]:
    """What a build of hers adds for the datasets Curio ships of *shipped*
    (:func:`_shipped`): each, and of a layer group, each layer of it Curio
    ships that the dataflow does not list (*listed*), never the group, whose
    add puts in every layer of it the reader's listing holds
    (``mutations._install_layer_group``)."""
    adds: list[str] = []
    for dataset_id in shipped:
        each = sorted(set(shared[1].get(dataset_id) or ()) - listed) if is_layer_group_id(dataset_id) else [dataset_id]
        adds += [layer for layer in each if layer not in adds]
    return adds


class _Everything:
    """What a store holds when its datasets do not read: every id, so none
    counts as Curio's."""

    def __contains__(self, _item) -> bool:
        return True


def _held_ids(store_key: str):
    """The ids of the datasets the store *store_key* holds
    (:func:`_store_datasets`): a copy of a dataset Curio ships is none, and
    every id is one when its datasets do not read."""
    held = _store_datasets(store_key)
    return _Everything() if held is None else {dataset_id for dataset_id, _group in held}


def _in_store(store_key: str, ids) -> list[str]:
    """Those of *ids* the store *store_key* holds, by their ids or their
    layer group's (:func:`_store_datasets`); none when its datasets do not
    read, so nothing of it is asked for and the run is not run."""
    held = _store_datasets(store_key) or []
    named = {each for dataset_id, group in held for each in (dataset_id, group) if each}
    return [dataset_id for dataset_id in ids if dataset_id in named]


def _store_of(asker) -> str | None:
    """The key of the store of *asker*'s own datasets."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(asker) if asker is not None else None


def has_editors(project_id: str) -> bool:
    """Whether the owner invited anyone to edit the dataflow *project_id*
    (``access.add_editor``, which adds an editor at once)."""
    from utk_curio.backend.app.projects import repositories as projects_repo

    return bool(projects_repo.editors_of(project_id))


def owner_reviewing(project_id: str, asker) -> str | None:
    """The name of the owner of the dataflow *project_id* when *asker* is an
    editor she invited, whose builds change no account but his own and ask
    her instead; None for her, and for anyone else."""
    from utk_curio.backend.app.projects import access

    project = _project(project_id)
    if asker is None or project is None or access.agents_role(asker, project) != access.EDITOR:
        return None
    return _named(project)


def _project(project_id: str):
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    return db.session.get(Project, project_id)


def _named(project) -> str:
    """The name of the owner of *project*, as her review is named for."""
    owner = getattr(project, "owner", None)
    return (owner.name or owner.username) if owner is not None else "the owner"


# ── asking her, and the loader's wait ────────────────────────────────────────


def _added_by_the_owner(asker, project_id: str, ids: list[str]) -> list[str]:
    """Add each of *ids*, datasets Curio ships, to the dataflow, as her Add to
    project adds one and as a pick's dataset joins it
    (``acquire._add_to_the_dataflow``), as *asker*, the dataflow's owner. A
    shipped dataset is not hers, so an editor's request for one added
    settles, as her own add settles it (``editor_requests.settle_listed``).
    Returns a line for each the Data Catalog refused."""
    rows = [{"lane": "catalog", "datasetId": dataset_id, "name": dataset_id} for dataset_id in ids]
    refused = agents_acquire._add_to_the_dataflow(asker, project_id, rows)
    for row in rows:
        if row.get("installed"):
            projects_editor_requests.settle_listed(asker, project_id, _DATASETS, row["datasetId"])
    return [
        f"the dataset {row['datasetId']} could not be added to the dataflow: {str(exc)[:200].rstrip('.')}"
        for row, exc in refused
    ]


def _asked_of_her(asker, project_id: str, ids: list[str]) -> list[dict]:
    """The pick rows of those of *ids* an editor asks the dataflow's owner to
    add (``editor_requests.asked_for``): each a dataset of his own store, or
    one Curio ships, that the dataflow does not list, named by its title. Of
    her store his asks name nothing: a dataset only she holds is no more
    asked for than one no Data Catalog holds."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.projects.repositories import NotFoundError

    rows: list[dict] = []
    for dataset_id in ids:
        try:
            asked = projects_editor_requests.asked_for(asker, project_id, _DATASETS, dataset_id, add=True)
        except (projects_editor_requests.RequestError, DatasetCatalogError, NotFoundError):
            continue
        if asked.reason:
            continue
        name = str((asked.fields or {}).get("datasetName") or dataset_id)
        rows.append({"lane": "catalog", "sourceType": "catalog", "datasetId": dataset_id,
                     "name": name[:120], "installed": False})
    return rows


def _her_rows(ids: list[str]) -> list[dict]:
    """The pick rows of datasets of the owner's own that a build of hers asks
    her to add, each named by its id alone, as every chat and card an editor
    reads names it: their titles stay in her review. Her store holds each
    (``imported``), so the pick waits only on her review."""
    return [{"lane": "catalog", "sourceType": "catalog", "datasetId": dataset_id, "name": dataset_id,
             "installed": False, "imported": True} for dataset_id in ids]


def _she_is_asked(user_key: str, project_id: str, spec: dict | None, node: dict, rows: list[dict], *,
                  asker, owner: str, her_build: bool = False, code: str | None = None) -> bool:
    """File the requests that the owner add each of *rows*, naming the loader
    *node* as its header does, as an editor's pick of each would
    (``dataset_selection._ask_the_owner``), or, with *her_build*, her own
    build's, on the same card: one request stands for a dataset, whoever
    asked. Each keeps what the node held as the dataflow holds it, its code
    (*code*, else *node*'s) and its widgets' datasets
    (``dataset_resolution.held_by``, ``nodeHeld``), so a wait it holds ends
    once the node holds something else (:func:`_asked_for`). Marks each row
    it asked for ``awaitsOwner``. Whether one waits for her review."""
    node_id = str(node.get("id") or "") or None
    name = agents_dataset_selection._node_name(user_key, project_id, spec, node_id) if node_id else None
    held = agents_dataset_resolution.held_by(node if code is None else {**node, "content": code})
    try:
        asked = agents_dataset_selection._ask_the_owner(
            asker, project_id, rows, node_id=node_id, owner=owner, node_name=name, her_build=her_build,
            node_held=held if node_id else None,
        )
    except AgentServiceError:
        log.warning("The datasets of loader %s could not be asked of the owner of %s", node_id, project_id,
                    exc_info=True)
        return False
    return asked is not None


def _record_the_wait(user_key: str, project_id: str, node: dict, rows: list[dict], *, asker,
                     parent_coord: str = "", parent_manifest=None) -> dict | None:
    """Record on the loader *node*'s Dataset Finder that its source waits for
    the owner's review of *rows*, beside the picks its record holds
    (``dataset_resolution.record_asked``), the Finder attached first when the
    loader has none, as discovery attaches it; the plans that hold the loader
    follow (``simulation.follow_the_sources``). Written as *asker*, who asked.
    Returns the state the loader waits in, as the source resolver answers
    one, or None when no Finder can hold it."""
    node_id = str(node.get("id") or "")
    finder = _finder_of(user_key, project_id, node, parent_coord=parent_coord, parent_manifest=parent_manifest)
    if not node_id or finder is None:
        return None
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = dataflow_docs.live(user_key, project_id)
        if fresh is None or attachments.get_attachment(fresh, finder) is None:
            return None
        agents_dataset_resolution.record_asked(fresh, finder, rows)
        agents_simulation.follow_the_sources(user_key, project_id, fresh)
        dataflow_docs.write(user_key, project_id, fresh,
                            dataflow_docs.person(agents_askers.account(user_key, asker), "dataset"))
        detail = agents_dataset_resolution.node_source_state(fresh, node_id, user_key=user_key)["detail"]
    return {"state": "awaiting", "detail": detail, "attachmentId": finder,
            "wait": agents_dataset_resolution.WAITS_FOR_INSTALL}


def _finder_of(user_key: str, project_id: str, node: dict, *, parent_coord: str = "",
               parent_manifest=None) -> str | None:
    """The loader *node*'s own Dataset Finder, attached as discovery attaches
    one when the loader has none (``dataset_resolution._attach_the_finder``),
    the Finder the agent that builds it (*parent_manifest*, or the agent
    *parent_coord*) delegates finding datasets to; None when none can be."""
    spec = dataflow_docs.read(user_key, project_id)
    found = agents_dataset_resolution.finder_attachment(spec, str(node.get("id") or ""), user_key=user_key)
    if found is not None:
        return found.get("attachmentId")
    manifest = parent_manifest or (agents_catalog._resolve_definition(user_key, parent_coord) if parent_coord else None)
    resolution = delegation.resolve(
        user_key, project_id, manifest, agents_dataset_resolution.DISCOVER,
    ) if manifest is not None else None
    if resolution is None or resolution.outcome != "ok":
        return None
    finder_name = getattr(resolution.manifest, "name", None) or resolution.coord
    attached = agents_dataset_resolution._attach_the_finder(user_key, project_id, node, resolution, finder_name)
    return attached.get("attachmentId") if attached.get("status") == "ok" else None


def _waits_for_her(loop, rows: list[dict], owner: str, *, asker, parent_coord: str) -> dict:
    """The outcome of the loader of *loop* once Curio asked *owner* for the
    datasets of *rows*: it waits for her review, nothing written, as a pick
    of them would, and the chat that asked says so once (``askedOwner``)."""
    state = _record_the_wait(loop.user_key, loop.project_id, loop.node, rows, asker=asker,
                             parent_coord=parent_coord)
    if state is None:
        return _left_unbuilt(loop, rows, owner, rounds=loop.rounds_used)
    loop.rounds_trace.append(f"awaiting its install: {str(state.get('detail') or '')[:160]}")
    waits = loop._awaiting_source(state, rounds=loop.rounds_used, after=None, stopped_by="source")
    return _asked_now(waits, owner, rows)


# ── a build's rounds ─────────────────────────────────────────────────────────


@_reads_each_store_once
def wait_before_the_rounds(loop, *, asker, parent_coord: str) -> dict | None:
    """Before the rounds of the node of *loop* (``VerifiedRounds``), any
    asker's: the outcome the loop answers when nothing changed since the
    owner's answer was asked for, asking no model; None when its rounds run.
    It waits while its Dataset Finder's record holds a pick whose request she
    has neither applied nor dismissed (:func:`_her_review_waits`), and ends
    saying she declined one she dismissed, while its goal is the same
    (``dataset_resolution.declined_of``): unless the node holds a newer source
    of its own (:func:`_newer_own_source`), as a pick that waits is ended.
    Any other node waits while a request names it for what its code reads,
    or, when no Finder holds its wait, a loader whose Finder is gone or a node
    of any other kind, while it holds what it held when the request named it,
    its code and its widgets' datasets (:func:`_asked_for`); and while the
    dataflow has editors, so does a
    node a node of whose slice reads what a request names that node for
    (:func:`_asked_upstream`)."""
    if asker is None:
        return None
    spec = dataflow_docs.read(loop.user_key, loop.project_id) or loop.spec
    node = _node_in(spec, loop.node_id) or loop.node
    finder = agents_dataset_resolution.finder_attachment(spec, loop.node_id, user_key=loop.user_key) or {}
    record = finder.get(agents_dataset_resolution.RECORD_KEY)
    record = record if isinstance(record, dict) else None
    if _newer_own_source(loop, record, node):
        return None
    declined = agents_dataset_resolution.declined_of(record, node)
    if declined is not None:
        return _declined(loop, declined)
    if _her_review_waits(asker, loop.project_id, record):
        state = {
            "state": "awaiting", "attachmentId": finder.get("attachmentId"),
            "detail": agents_dataset_resolution.node_source_state(spec, loop.node_id, user_key=loop.user_key)["detail"],
            "wait": agents_dataset_resolution.WAITS_FOR_INSTALL,
        }
        return loop._awaiting_source(state, rounds=0, after=None, stopped_by=None)
    named = _asked_for(asker, loop, node, finder=bool(finder)) or _asked_upstream(loop, spec, asker)
    if named:
        # An editor's drawer does not list what her own build asked for.
        drawer = owner_reviewing(loop.project_id, asker) is None or not any(row.get("herBuild") for row in named)
        return _left_unbuilt(loop, named, _named(_project(loop.project_id)), rounds=0, asked=False, drawer=drawer)
    return None


def _asked_upstream(loop, spec: dict | None, asker) -> list[dict]:
    """While the dataflow has editors, the pick rows of what a request asks
    the owner for that a node upstream of the node of *loop* reads by its
    code as the dataflow holds it, the request naming that node, outside what
    a run may read (:func:`_outside_the_allowlist`): each round's run would
    stop on it again (:func:`before_the_run`), so no model is asked first."""
    from utk_curio.backend.app.execution.run_plan import ancestors

    if not has_editors(loop.project_id):
        return []
    dataflow = (spec or {}).get("dataflow") or {}
    upstream = set(ancestors(loop.node_id, [e for e in dataflow.get("edges") or [] if isinstance(e, dict)]))
    read: dict[str, set[str]] = {}
    for node in dataflow.get("nodes") or []:
        if isinstance(node, dict) and node.get("id") in upstream and node.get("id") != loop.node_id:
            for dataset_id in dataset_ids_in_code(node_run_code(node)):
                read.setdefault(dataset_id, set()).add(str(node["id"]))
    if not read:
        return []
    owner = owner_reviewing(loop.project_id, asker)
    outside = set(_outside_the_allowlist(loop.user_key, loop.project_id, list(read),
                                         store_key=_store_of(asker) if owner is not None else None))
    return [_request_row(request) for request in _requested(asker, loop.project_id)
            if str(request.get("datasetId") or "") in outside
            and read[str(request["datasetId"])] & set(request.get("nodeIds") or [])]


@_reads_each_store_once
def before_the_run(loop, *, asker, parent_coord: str) -> dict | None:
    """Just before the sandbox runs a round of the node of *loop*, any
    build's, while the dataflow has editors: everything the run executes may
    read only what the dataflow lists by her own record and what Curio ships
    (:func:`_outside_the_allowlist`), every node of the run's slice as the
    build took it (:func:`_read_by_the_run`), since a run's trail, which every
    editor reads, may hold the rows it read. Anything else stops the run:
    a dataset of her own store her build reads, or one of his own store his
    build reads, is asked of her and the node waits for her review
    (:func:`_asked_before_the_run`); any other, an ask that cannot be filed,
    or a build whose asker is not known runs nothing and fails
    (:func:`_not_run`). His build's sorting reads his store and the shared
    catalog alone, so an id of hers he names is one that exists nowhere.
    None when the run goes on."""
    if not has_editors(loop.project_id):
        return None
    read = _read_by_the_run(loop)
    owner = owner_reviewing(loop.project_id, asker) if asker is not None else None
    outside = _outside_the_allowlist(loop.user_key, loop.project_id, list(read),
                                     store_key=_store_of(asker) if owner is not None else None)
    if not outside:
        return None
    if asker is None:
        return _not_run(loop, outside)
    if owner is None:
        rows = _her_rows(_in_store(loop.user_key, outside))
    else:
        rows = _asked_of_her(asker, loop.project_id, outside)
    asked = {str(row["datasetId"]) for row in rows}
    if asked != set(outside):
        return _not_run(loop, [dataset_id for dataset_id in outside if dataset_id not in asked])
    return _asked_before_the_run(loop, rows, read, asker=asker, owner=owner, parent_coord=parent_coord)


def _read_by_the_run(loop) -> dict[str, dict]:
    """Each Data Catalog id a round's run reads, first seen first, with the
    first node whose code reads it: every node of the slice the run goes
    through, as the build took it (``VerifiedRounds._round_nodes``), whose
    codes are what the run's datasets are looked up for."""
    read: dict[str, dict] = {}
    for node, code in loop._round_nodes():
        for dataset_id in dataset_ids_in_code(code):
            read.setdefault(dataset_id, node)
    return read


def _outside_the_allowlist(user_key: str, project_id: str, ids: list[str], *,
                           store_key: str | None = None) -> list[str]:
    """Those of *ids* a build's run may not read while the dataflow
    *project_id* has editors: all but what it lists by her own record
    (:func:`not_listed`, a layer group by its layers in the store
    *store_key*, an editor's own, else hers) and what Curio ships as the
    run's reader reads it (:func:`_shipped`), the shared catalog read once."""
    return _unlisted_and_outside(user_key, project_id, ids, store_key=store_key)[1]


def _unlisted_and_outside(user_key: str, project_id: str, ids: list[str], *,
                          store_key: str | None = None) -> tuple[list[str], list[str]]:
    """Those of *ids* the dataflow does not list by her own record
    (:func:`not_listed`), and of them those its run may not read while it has
    editors (:func:`_outside_the_allowlist`): all but what Curio ships."""
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner

    if not ids:
        return [], []
    listed = listed_by_the_owner(user_key, project_id)
    shared = _shared_catalog()
    unlisted = not_listed(user_key, project_id, ids, store_key=store_key, listed=listed, shared=shared)
    shipped = set(_shipped(user_key, unlisted, listed=listed, shared=shared, store_key=store_key))
    return unlisted, [dataset_id for dataset_id in unlisted if dataset_id not in shipped]


def _asked_before_the_run(loop, rows: list[dict], read: dict[str, dict], *, asker, owner: str | None,
                          parent_coord: str) -> dict:
    """The outcome of a build whose run would read the datasets of *rows*,
    each asked of the dataflow's owner now, by the node whose code reads it
    (*read*): the request names that node. A loader of its own reading them
    alone waits on its Dataset Finder's record, as a pick of them would
    (:func:`_waits_for_her`); any other node, or a node whose slice holds
    another reader of them, waits as a node no Finder holds does
    (:func:`_left_unbuilt`). An ask that cannot be filed runs nothing."""
    her_name = owner if owner is not None else _named(_project(loop.project_id))
    by_node: dict[str, list[dict]] = {}
    nodes: dict[str, dict] = {}
    for row in rows:
        node = read[str(row["datasetId"])]
        node_id = str(node.get("id") or "")
        by_node.setdefault(node_id, []).append(row)
        nodes[node_id] = node
    for node_id, asked in by_node.items():
        # The node built is the candidate here: the dataflow holds its code as the build took it.
        held = str(loop.node.get("content") or "") if node_id == str(loop.node_id) else None
        if not _she_is_asked(loop.user_key, loop.project_id, loop.spec, nodes[node_id], asked, asker=asker,
                             owner=her_name, her_build=owner is None, code=held):
            return _not_run(loop, [str(row["datasetId"]) for row in asked])
    if loop.is_data_loading and set(by_node) == {str(loop.node_id)}:
        return _waits_for_her(loop, rows, her_name, asker=asker, parent_coord=parent_coord)
    return _left_unbuilt(loop, rows, her_name, rounds=loop.rounds_used)


def _not_run(loop, ids: list[str]) -> dict:
    """The outcome of a build whose run would read *ids*, which the dataflow
    does not list by its owner's own record, while it has editors, and which
    no request asks her for: nothing runs, and the build fails saying so,
    the same for every dataset, whoever's store holds it
    (``dataset_resolution.unlisted_said``)."""
    detail = agents_dataset_resolution.unlisted_said(ids)
    loop.rounds_trace.append(detail[:200])
    return {
        "verdict": "fail", "evidence": {"kind": agents_dataset_resolution.UNLISTED, "detail": detail},
        "rounds": loop.rounds_used, "candidate": "", "delegations": loop.delegations,
        "roundsTrace": loop.rounds_trace, "attempts": loop.attempts, "stoppedBy": "source",
    }


@_reads_each_store_once
def join_after_the_rounds(loop, outcome: dict, *, asker, parent_coord: str) -> dict:
    """After the rounds of the loader of *loop*: *outcome*, the loop's, once
    each dataset the code a round generated and that passed its check reads,
    as the build took the loader, and that the dataflow does not list by her
    own record, joins it or is asked for. The owner's build adds each dataset
    Curio ships, saying in the trail any the Data Catalog refused; one of her
    own it never adds (:func:`before_the_run` asks for it). An editor's asks
    her for each Curio ships, as for any of his own (asked before the run
    while the dataflow has editors), and the loader then waits for her
    review, its code not written, as his pick of the dataset would wait. The
    node's own code, kept as it was, is the hand-typed loader this rule
    leaves alone. A layer group Curio ships joins by its layers alone
    (:func:`_adds_of`)."""
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner

    if outcome.get("verdict") != "pass" or loop.use_current or not loop.is_data_loading or asker is None:
        return outcome
    read = reads(loop.node, str(outcome.get("candidate") or ""))
    if not read:
        return outcome
    spec = dataflow_docs.read(loop.user_key, loop.project_id) or loop.spec
    node = _node_in(spec, loop.node_id) or loop.node
    owner = owner_reviewing(loop.project_id, asker)
    listed, shared = listed_by_the_owner(loop.user_key, loop.project_id), _shared_catalog()
    ids = not_listed(loop.user_key, loop.project_id, read, store_key=_store_of(asker) if owner is not None else None,
                     listed=listed, shared=shared)
    if not ids:
        return outcome
    if owner is None:
        shipped = _shipped(loop.user_key, ids, listed=listed, shared=shared)
        loop.rounds_trace.extend(_added_by_the_owner(asker, loop.project_id,
                                                     _adds_of(shipped, listed=listed, shared=shared)))
        return outcome
    rows = _asked_of_her(asker, loop.project_id, ids)
    if not rows or not _she_is_asked(loop.user_key, loop.project_id, spec, node, rows, asker=asker, owner=owner):
        return outcome
    return _waits_for_her(loop, rows, owner, asker=asker, parent_coord=parent_coord)


def _her_review_waits(asker, project_id: str, record: dict | None) -> bool:
    """Whether the Dataset Finder's *record* holds a pick that awaits the
    owner's review (``awaitsOwner``) and whose request she has neither
    applied nor dismissed, whoever asked for it."""
    if agents_dataset_resolution.source_wait(record) != agents_dataset_resolution.WAITS_FOR_INSTALL:
        return False
    awaited = {
        str(pick["datasetId"]) for pick in (record or {}).get("picks") or []
        if isinstance(pick, dict) and pick.get("awaitsOwner") and not pick.get("installed") and pick.get("datasetId")
    }
    return bool(awaited & {str(request.get("datasetId") or "") for request in _requested(asker, project_id)})


def _requested(asker, project_id: str) -> list[dict]:
    """The dataflow's requests for datasets the owner has not reviewed that
    stand, whoever asked: a request her Apply refuses, its asker gone, holds
    no build (``editor_requests.pending``'s *standing*). None for a dataflow
    with no row, such as a hosted guest's own copy, which no editor shares."""
    from utk_curio.backend.app.projects.repositories import NotFoundError

    try:
        return projects_editor_requests.pending(asker, project_id, _DATASETS, everyone=True, standing=True)
    except (projects_editor_requests.RequestError, NotFoundError):
        return []


def _asked_for(asker, loop, node: dict, *, finder: bool) -> list[dict]:
    """The pick rows of the datasets a request that stands names the node of
    *loop* for, which no Dataset Finder of the node holds the wait of: those
    its code, as *node* holds it now, reads (a Finder attached after her ask,
    as a later build's search attaches one, holds no wait), and on a node no
    Finder holds (*finder*), any while it holds what it held when the request
    named it, its code, as its language reads it, and its widgets' datasets,
    none added and none dropped, compared as every wait compares them
    (``nodeHeld``, ``dataset_resolution.held_since``; for a request that kept
    none, while its code reads nothing): a build would ask the same again.
    Only those its run
    may still not read (:func:`_outside_the_allowlist`), as a dataset the
    dataflow came to list by a change that settled no request, but for an
    editor's own ask of one Curio ships, which his build asks her for while
    the dataflow does not list it (:func:`join_after_the_rounds`); her
    build's ask of one she published holds no build of his, whose run reads
    it as Curio's. Each is named as its request names it to every editor, by
    its title, or by its id alone for what her build asked for
    (``herBuild``), as the build that asked named it."""
    reading = set(reads(node, str(node.get("content") or "")))
    # The language its code runs in, which its code is compared by.
    engine = getattr(getattr(loop, "grounding_ctx", None), "code_engine", None)

    def holds(request: dict) -> bool:
        if str(request.get("datasetId") or "") in reading:
            return True
        kept = (request.get("nodeHeld") or {}).get(loop.node_id)
        if finder:
            return False
        if not isinstance(kept, dict):
            return not reading
        since = agents_dataset_resolution.held_since(kept, node, engine=engine)
        return not (since.code or since.datasets or since.dropped)

    requests = [request for request in _requested(asker, loop.project_id)
                if loop.node_id in (request.get("nodeIds") or []) and holds(request)]
    if not requests:
        return []
    editor = owner_reviewing(loop.project_id, asker) is not None
    unlisted, outside = _unlisted_and_outside(loop.user_key, loop.project_id,
                                              sorted({str(request.get("datasetId") or "") for request in requests}),
                                              store_key=_store_of(asker) if editor else None)
    return [_request_row(request) for request in requests
            if str(request.get("datasetId") or "") in outside
            or (editor and str(request.get("datasetId") or "") in unlisted and _asked_by(request, asker))]


def _asked_by(request: dict, asker) -> bool:
    """Whether *asker* asked for *request*: first (``by``) or since (``askers``)."""
    account = str(getattr(asker, "id", "") or "")
    return bool(account) and (str((request.get("by") or {}).get("account") or "") == account
                              or account in (request.get("askers") or []))


def _request_row(request: dict) -> dict:
    """The pick row of the dataset *request* asks the owner for, named as
    the request names it to every editor (:func:`_asked_for`), and whether a
    build of hers asked for it (``herBuild``), which no editor's drawer
    lists."""
    dataset_id = str(request.get("datasetId") or "")
    name = dataset_id if request.get("herBuild") else str(request.get("datasetName") or dataset_id)
    return {"lane": "catalog", "sourceType": "catalog", "datasetId": dataset_id, "name": name[:120],
            "installed": False, **({"herBuild": True} if request.get("herBuild") else {})}


def _newer_own_source(loop, record: dict | None, node: dict) -> bool:
    """Whether *node* holds a source of its own newer than what it held when
    its Dataset Finder's *record* was made, as main's
    ``grounding._node_own_source`` reads one for a pick that waits: code the
    gate grounds on a source, changed since, or a dataset its widgets did not
    hold then. A comment typed into its code is none. While she declined a
    dataset for it, what it held when she was asked counts as a wait's does.
    A record that waits for nothing holds nothing newer."""
    since = agents_dataset_resolution.held_while_waiting(record)
    if since is None and agents_dataset_resolution.declined_of(record, node) is not None:
        since = dict(record.get("held") or {})
    if since is None:
        return False
    return agents_grounding._node_own_source(node, loop.grounding_ctx, since=since) is not None


def _declined(loop, declined: dict) -> dict:
    """The outcome of a loader whose dataset the dataflow's owner declined to
    add, while its goal is the one she declined it for: it fails saying so,
    with no round run, and nothing asks her again until a new pick or a
    changed goal."""
    detail = agents_dataset_resolution.declined_said(declined)
    loop.rounds_trace.append(detail[:200])
    return {
        "verdict": "fail", "evidence": {"kind": DECLINED, "detail": detail},
        "rounds": 0, "candidate": "", "delegations": loop.delegations,
        "roundsTrace": loop.rounds_trace, "attempts": loop.attempts, "stoppedBy": "source",
    }


def _left_unbuilt(loop, rows: list[dict], owner: str, *, rounds: int, asked: bool = True,
                  drawer: bool = True) -> dict:
    """The outcome of a loader whose datasets wait for the owner's review
    but which has no Dataset Finder to hold the wait: nothing is written, and
    the loader fails, saying it waits for her, and where she reviews it but
    for an editor whose drawer does not list the request (*drawer*). *asked*:
    Curio asked her now, which the chat that asked says once."""
    names = ", ".join(_names_of(rows))
    detail = f"{names} waits {agents_dataset_resolution.owners_review(owner, 'it', drawer=drawer)}"
    loop.rounds_trace.append(f"awaiting {owner}'s review: {names[:160]}")
    outcome = {
        "verdict": "fail", "evidence": {"kind": agents_dataset_resolution.AWAITING_OWNER, "detail": detail},
        "rounds": rounds, "candidate": "", "delegations": loop.delegations,
        "roundsTrace": loop.rounds_trace, "attempts": loop.attempts, "stoppedBy": "source",
    }
    return _asked_now(outcome, owner, rows) if asked else outcome


def _names_of(rows: list[dict]) -> list[str]:
    """The datasets of *rows* by the names an ask of them gives."""
    return [str(row.get("name") or row["datasetId"]) for row in rows]


def _asked_now(outcome: dict, owner: str, rows: list[dict]) -> dict:
    """*outcome*, a loader's, whose build asked *owner*, the dataflow's owner,
    to add the datasets of *rows* now: its evidence says so (``askedOwner``),
    so the chat that asked tells its person once (:func:`asked_said`)."""
    outcome["evidence"]["askedOwner"] = {"owner": owner, "names": _names_of(rows)}
    return outcome


def asked_said(subject: str, asked: dict) -> str:
    """What the chat that asked for a loader's build is told when the build
    asked the dataflow's owner to add the datasets its code reads (*asked*,
    an outcome's ``askedOwner``): that Curio asked for them, and whom the
    loader waits for and where she reviews it. *subject* names the loader:
    its name, or "it"."""
    names = [str(name) for name in asked.get("names") or []]
    them = "it" if len(names) <= 1 else "them"
    return (f"{subject} reads {', '.join(names)}, which this dataflow does not hold, so Curio asked for {them}: "
            f"the loader waits {agents_dataset_resolution.owners_review(str(asked.get('owner') or ''), them)}")


def _node_in(spec: dict | None, node_id: object) -> dict | None:
    """The node *node_id* of *spec*, as the dataflow holds it now."""
    return next(
        (n for n in ((spec or {}).get("dataflow") or {}).get("nodes") or []
         if isinstance(n, dict) and n.get("id") == node_id),
        None,
    )


# ── a chat's write ───────────────────────────────────────────────────────────


@_reads_each_store_once
def before_a_write(user_key: str, project_id: str, loop_ctx: dict, node: dict, code: str, *,
                   created: bool = False) -> tuple[str, str, None] | None:
    """Before a chat's write of *code* into the loader *node* (*created*: a
    new node of a loader's template), an editor's: each dataset of his own
    store, or one Curio ships, that the code reads and the dataflow does not
    list asks the owner for it, and the write is not made. The loader waits
    for her review on its Dataset Finder's record, when it has one, and the
    tool's answer, which says so, is no refusal for the model to write again
    (``proposed``, as an install that waits for a review). The owner's write
    lands first (:func:`after_a_write`). None when the write goes on."""
    if not source_grounding.loads_dataset(node.get("type")):
        return None
    asker = loop_ctx.get("asker") or agents_spec_reads._acting_user()
    owner = owner_reviewing(project_id, asker)
    if owner is None:
        return None
    spec = dataflow_docs.read(user_key, project_id)
    ids = not_listed(user_key, project_id, reads(node, code), store_key=_store_of(asker))
    rows = _asked_of_her(asker, project_id, ids) if ids else []
    if not rows or not _she_is_asked(user_key, project_id, spec, {} if created else node, rows, asker=asker,
                                     owner=owner):
        return None
    names = ", ".join(_names_of(rows))
    if created:
        return "proposed", agent_text.message("mint.loader-create-waits-for-the-owner", datasets=names, owner=owner), None
    _record_the_wait(user_key, project_id, node, rows, asker=asker, parent_manifest=loop_ctx.get("manifest"))
    return "proposed", agent_text.message("mint.loader-write-waits-for-the-owner", datasets=names, owner=owner), None


@_reads_each_store_once
def after_a_write(user_key: str, project_id: str, loop_ctx: dict, node: dict, code: str) -> None:
    """After the owner's chat wrote *code* into the loader *node*, or created
    one of a loader's template, and the write landed: each dataset Curio
    ships that it reads joins the dataflow, as her Add to project adds one,
    and an editor's request for it settles; each of her own store it reads
    that the dataflow does not list is asked of her, while the dataflow has
    editors, on the card an editor's request uses, and joins only by her
    Apply. The loader's Dataset Finder holds its wait for her review, as for
    a build of hers (:func:`_waits_for_her`), so her next build asks no model
    until she answers, and her Dismiss sticks. A write runs nothing, so
    nothing of it shows an editor its rows."""
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner

    if not source_grounding.loads_dataset(node.get("type")):
        return
    asker = loop_ctx.get("asker") or agents_spec_reads._acting_user()
    if asker is None or owner_reviewing(project_id, asker) is not None:
        return
    read = reads(node, code)
    if not read:
        return
    spec = dataflow_docs.read(user_key, project_id)
    listed, shared = listed_by_the_owner(user_key, project_id), _shared_catalog()
    ids = not_listed(user_key, project_id, read, listed=listed, shared=shared)
    shipped = _shipped(user_key, ids, listed=listed, shared=shared)
    adds = _adds_of(shipped, listed=listed, shared=shared)
    for line in _added_by_the_owner(asker, project_id, adds) if adds else ():
        log.warning("A loader's dataset did not join dataflow %s: %s", project_id, line)
    hers = _in_store(user_key, [dataset_id for dataset_id in ids if dataset_id not in shipped])
    rows = _her_rows(hers)
    asked = hers and has_editors(project_id) and _she_is_asked(
        user_key, project_id, spec, node, rows, asker=asker, owner=_named(_project(project_id)), her_build=True,
        code=code)
    if asked and node.get("id"):
        # A create's new loader has no id here: its request names no node.
        _record_the_wait(user_key, project_id, node, rows, asker=asker, parent_manifest=loop_ctx.get("manifest"))

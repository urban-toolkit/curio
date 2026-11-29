"""The datasets a loader an agent built reads join its dataflow, as a pick's dataset joins it.

Application layer of the agents package. Each reader of a dataflow resolves
the Data Catalog ids a loader's code names its own way
(``DatasetCatalogService.resolve_execution_paths``): the owner's runs read her
own store, and an editor she invited reads, of hers, only the datasets the
dataflow lists, then his own store and the shared catalog. So a loader that
reads a dataset its dataflow does not list runs for whoever built it, and
fails for the others as not available.

The rule is the pick's, through the pick's code (the owner's "Pick adds it",
11-26): each dataset a loader an agent built reads (:func:`reads`) that its
dataflow does not list (:func:`not_listed`) joins it as a pick's dataset does.

* The owner's build adds each one at once, as her Add to project adds it
  (``acquire._add_to_the_dataflow``), a dataset Curio ships among them.
* An editor's build changes no account but his own. It asks her to add each
  one, the request naming the loader (``dataset_selection._ask_the_owner``),
  a dataset Curio ships among them, as his pick of one asks her, and the
  loader waits for her review as such a pick does: its Dataset Finder's
  record holds each dataset as a pick that awaits her (``awaitsOwner``), so a
  plan's ledger reads the loader as ``awaiting-install``. Nothing is written,
  and while her review waits no round of the loader asks a model
  (:func:`wait_before_the_rounds`). The chat that asked for the build says
  once that Curio asked her (:func:`asked_said`), and the plan's pause, Solve
  this node and a plan's Solve say whose review the loader waits for
  (``dataset_resolution.reviewer_of``). Her Apply ends the wait
  (``dataset_selection.settle_source_waits``), and so does her own change
  that lists the dataset, her Add to project or a build of hers that reads
  it (``projects/editor_requests.settle_listed``): a plan's pause keeps the
  loader as ``added``, and its Resume, the row's Solve or Solve this node
  builds it. A goal that names a dataset only her store holds, which no run
  of his reads, asks her for it before any round.

The resolver's boundary stays as it is: an editor's run reads, of the owner's
datasets, only those the dataflow lists.

The loaders an agent builds here are Build & validate's, a plan row's Solve's
and Solve this node's (``rounds._verified_content_rounds``'
*joins_the_dataflow*), and a chat's write of a loader's code
(``mint._mint_node_content_write`` and ``_mint_node_create``,
:func:`before_a_write`). A loader typed by hand is not, nor a plan's Solve of
all its nodes at once, whose rounds run on the threads of its pool.
"""

from __future__ import annotations

import logging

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


# ── what a loader reads, and what its dataflow lists ────────────────────────


def reads(node: dict, code: str) -> list[str]:
    """The Data Catalog ids the loader *node* reads with *code* as its code,
    first seen first: those its ``curio_load_data``, ``curio_data_path`` and
    ``curio_load_collection`` calls name, as its run writes its widgets into
    them (``node_run_code``), the ids ``/processPythonCode`` resolves."""
    return dataset_ids_in_code(node_run_code({**(node or {}), "content": str(code or "")}))


def not_listed(user_key: str, project_id: str, spec: dict | None, ids) -> list[str]:
    """Those of *ids* the dataflow of *spec* does not list
    (``dataset_resolution.held_datasets``): a layer group's id unless the
    dataflow lists every layer of it the store *user_key* holds, the
    dataflow's own; a computed output of this dataflow is never among them,
    since the dataflow that made it reads it."""
    held = agents_dataset_resolution.held_datasets(spec)
    out: list[str] = []
    for dataset_id in ids or ():
        if dataset_id in out or _made_here(project_id, dataset_id):
            continue
        if is_layer_group_id(dataset_id):
            layers = _layers_of(user_key, dataset_id)
            if layers and layers <= held:
                continue
        elif dataset_id in held:
            continue
        out.append(dataset_id)
    return out


def _layers_of(user_key: str, group_id: str) -> set[str]:
    """The ids of the layers of the group *group_id* the store *user_key*
    holds, by its dataset index."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    return {
        str(row.dataset_id) for row in index_repo.safe_sync_rows_by_dir(user_key).values()
        if row.group_id == group_id and row.dataset_id
    }


def _made_here(project_id: str, dataset_id: str) -> bool:
    """Whether *dataset_id* is an output a node of the dataflow *project_id*
    computed (``computed.<dataflow>.<node>``)."""
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    return dataset_id.startswith(computed_dataset_id("n", project_id).rsplit(".", 1)[0] + ".")


def owner_reviewing(project_id: str, asker) -> str | None:
    """The name of the owner of the dataflow *project_id* when *asker* is an
    editor she invited, whose builds change no account but his own and ask
    her instead; None for her, and for anyone else."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    if asker is None:
        return None
    project = db.session.get(Project, project_id)
    if project is None or access.agents_role(asker, project) != access.EDITOR:
        return None
    owner = project.owner
    return (owner.name or owner.username) if owner is not None else "the owner"


# ── joining ──────────────────────────────────────────────────────────────────


def _added_by_the_owner(asker, project_id: str, ids: list[str]) -> list[str]:
    """Add each of *ids* to the dataflow, as her Add to project adds it and as
    a pick's dataset joins it (``acquire._add_to_the_dataflow``), as *asker*,
    the dataflow's owner. Returns a line for each the Data Catalog refused."""
    rows = [{"lane": "catalog", "datasetId": dataset_id, "name": dataset_id} for dataset_id in ids]
    refused = agents_acquire._add_to_the_dataflow(asker, project_id, rows)
    return [
        f"the dataset {row['datasetId']} could not be added to the dataflow: {str(exc)[:200].rstrip('.')}"
        for row, exc in refused
    ]


def _asked_of_her(asker, project_id: str, ids: list[str], *, hers_alone: bool = False) -> list[dict]:
    """The pick rows of those of *ids* an editor asks the dataflow's owner to
    add (``editor_requests.asked_for``): each a dataset of his, of hers or
    one Curio ships that the dataflow does not list, named by its title, or
    by its id alone when only her store holds it, whose title he is never
    shown. With *hers_alone*, only those only her store holds. A dataset no
    Data Catalog holds is not asked for."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.projects.repositories import NotFoundError

    rows: list[dict] = []
    for dataset_id in ids:
        try:
            asked = projects_editor_requests.asked_for(
                asker, project_id, _DATASETS, dataset_id, add=True, owners_own=True,
            )
        except (projects_editor_requests.RequestError, DatasetCatalogError, NotFoundError):
            continue
        fields = asked.fields or {}
        if asked.reason or (hers_alone and not fields.get("ownersOwn")):
            continue
        name = dataset_id if fields.get("ownersOwn") else str(fields.get("datasetName") or dataset_id)
        rows.append({"lane": "catalog", "sourceType": "catalog", "datasetId": dataset_id,
                     "name": name[:120], "installed": False})
    return rows


def _she_is_asked(user_key: str, project_id: str, spec: dict | None, node: dict, rows: list[dict], *,
                  asker, owner: str) -> bool:
    """File the editor's requests that the owner add each of *rows*, naming
    the loader *node* as its header does, as his pick of each would
    (``dataset_selection._ask_the_owner``), which marks each row it asked for
    ``awaitsOwner``. Whether one waits for her review."""
    node_id = str(node.get("id") or "") or None
    name = agents_dataset_selection._node_name(user_key, project_id, spec, node_id) if node_id else None
    try:
        asked = agents_dataset_selection._ask_the_owner(
            asker, project_id, rows, node_id=node_id, owner=owner, node_name=name,
        )
    except AgentServiceError:
        log.warning("The datasets of loader %s could not be asked of the owner of %s", node_id, project_id,
                    exc_info=True)
        return False
    return asked is not None


def _the_loader_waits(user_key: str, project_id: str, node: dict, rows: list[dict], *,
                      parent_coord: str = "", parent_manifest=None) -> dict | None:
    """Record on the loader *node*'s Dataset Finder that its source waits for
    the owner's review of *rows*, as an editor's pick of them is recorded
    (``dataset_resolution.record_selection``), the Finder attached first when
    the loader has none, as discovery attaches it; the plans that hold the
    loader follow (``simulation.follow_the_sources``). Returns the state the
    loader waits in, as the source resolver answers one, or None when no
    Finder can hold it."""
    node_id = str(node.get("id") or "")
    finder = _finder_of(user_key, project_id, node, parent_coord=parent_coord, parent_manifest=parent_manifest)
    if not node_id or finder is None:
        return None
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = dataflow_docs.live(user_key, project_id)
        if fresh is None or attachments.get_attachment(fresh, finder) is None:
            return None
        agents_dataset_resolution.record_selection(fresh, finder, rows)
        agents_simulation.follow_the_sources(user_key, fresh)
        dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_curio(user_key, "dataset"))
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


# ── a build's rounds ─────────────────────────────────────────────────────────


def wait_before_the_rounds(loop, *, asker, parent_coord: str) -> dict | None:
    """Before an editor's rounds of the loader of *loop* (``VerifiedRounds``):
    the outcome the loop answers when the loader waits for the owner's review,
    asking no one; None when its rounds run. It waits while its Dataset
    Finder's record holds a pick that awaits her and whose request she has
    not reviewed (:func:`_her_review_waits`), whatever else may ground it,
    since a loader built from a dataset of his before she adds it reads, in
    her runs, nothing; and when its goal or the dataflow's task names a
    dataset only her store holds, which no run of his reads: then she is
    asked for it (:func:`_hers_alone_named`)."""
    owner = owner_reviewing(loop.project_id, asker) if loop.is_data_loading else None
    if owner is None:
        return None
    spec = dataflow_docs.read(loop.user_key, loop.project_id) or loop.spec
    node = _node_in(spec, loop.node_id) or loop.node
    record = agents_dataset_resolution.source_record(spec, loop.node_id, user_key=loop.user_key)
    if _her_review_waits(asker, loop.project_id, record):
        finder = agents_dataset_resolution.finder_attachment(spec, loop.node_id, user_key=loop.user_key) or {}
        state = {
            "state": "awaiting", "attachmentId": finder.get("attachmentId"),
            "detail": agents_dataset_resolution.node_source_state(spec, loop.node_id, user_key=loop.user_key)["detail"],
            "wait": agents_dataset_resolution.WAITS_FOR_INSTALL,
        }
        return loop._awaiting_source(state, rounds=0, after=None, stopped_by=None)
    if agents_dataset_resolution.source_wait(record) is not None or agents_dataset_resolution.confirmed_source(
        spec, loop.node_id, user_key=loop.user_key,
    ):
        # It waits for something else, or a pick gave it its source: its
        # rounds' own resolver reads that.
        return None
    texts = (str(node.get("goal") or ""), str(((spec or {}).get("dataflow") or {}).get("task") or ""))
    rows = _asked_of_her(asker, loop.project_id, _hers_alone_named(loop.user_key, texts), hers_alone=True)
    if not rows or not _she_is_asked(loop.user_key, loop.project_id, spec, node, rows, asker=asker, owner=owner):
        return None
    state = _the_loader_waits(loop.user_key, loop.project_id, node, rows, parent_coord=parent_coord)
    if state is None:
        return _left_unbuilt(loop, rows, owner, rounds=0)
    return _asked_now(loop._awaiting_source(state, rounds=0, after=None, stopped_by=None), owner, rows)


def join_after_the_rounds(loop, outcome: dict, *, asker, parent_coord: str) -> dict:
    """After the rounds of the loader of *loop*: *outcome*, the loop's, once
    each dataset its code reads that the dataflow does not list joins the
    dataflow. Code a round generated that passed its check: the owner's
    build adds each dataset at once, and says in the trail any the Data
    Catalog refused; an editor's asks her for each, and the loader then waits
    for her review, its code not written, as his pick of the dataset would
    wait. The node's own code, kept as it was, is the hand-typed loader this
    rule leaves alone."""
    if outcome.get("verdict") != "pass" or loop.use_current or not loop.is_data_loading or asker is None:
        return outcome
    spec = dataflow_docs.read(loop.user_key, loop.project_id) or loop.spec
    node = _node_in(spec, loop.node_id) or loop.node
    ids = not_listed(loop.user_key, loop.project_id, spec, reads(node, str(outcome.get("candidate") or "")))
    if not ids:
        return outcome
    owner = owner_reviewing(loop.project_id, asker)
    if owner is None:
        loop.rounds_trace.extend(_added_by_the_owner(asker, loop.project_id, ids))
        return outcome
    rows = _asked_of_her(asker, loop.project_id, ids)
    if not rows or not _she_is_asked(loop.user_key, loop.project_id, spec, node, rows, asker=asker, owner=owner):
        return outcome
    state = _the_loader_waits(loop.user_key, loop.project_id, node, rows, parent_coord=parent_coord)
    if state is None:
        return _left_unbuilt(loop, rows, owner, rounds=outcome.get("rounds") or 0)
    loop.rounds_trace.append(f"awaiting its install: {str(state.get('detail') or '')[:160]}")
    waits = loop._awaiting_source(state, rounds=outcome.get("rounds") or 0, after=None, stopped_by="source")
    return _asked_now(waits, owner, rows)


def _her_review_waits(asker, project_id: str, record: dict | None) -> bool:
    """Whether the Dataset Finder's *record* holds a pick that awaits the
    owner's review (``awaitsOwner``) and whose request she has neither
    applied nor dismissed."""
    if agents_dataset_resolution.source_wait(record) != agents_dataset_resolution.WAITS_FOR_INSTALL:
        return False
    awaited = {
        str(pick["datasetId"]) for pick in (record or {}).get("picks") or []
        if isinstance(pick, dict) and pick.get("awaitsOwner") and not pick.get("installed") and pick.get("datasetId")
    }
    if not awaited:
        return False
    try:
        pending = projects_editor_requests.pending(asker, project_id, _DATASETS)
    except projects_editor_requests.RequestError:
        return False
    return any(str(request.get("datasetId") or "") in awaited for request in pending)


def _hers_alone_named(user_key: str, texts) -> list[str]:
    """The datasets of the store *user_key*, the dataflow owner's, that
    *texts* name by their ids (``source_grounding.named_dataset_ids``): those
    an editor's build may need her to add."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    held: set[str] = set()
    for row in index_repo.safe_sync_rows_by_dir(user_key).values():
        held.update(str(each) for each in (row.dataset_id, row.group_id) if each)
    return sorted(source_grounding.named_dataset_ids(texts, held))


def _left_unbuilt(loop, rows: list[dict], owner: str, *, rounds: int) -> dict:
    """The outcome of a loader whose datasets wait for the owner's review
    but which has no Dataset Finder to hold the wait: nothing is written, and
    the loader fails, saying it waits for her."""
    names = ", ".join(_names_of(rows))
    detail = f"{names} waits {agents_dataset_resolution.owners_review(owner, 'it')}"
    loop.rounds_trace.append(f"awaiting {owner}'s review: {names[:160]}")
    return _asked_now({
        "verdict": "fail", "evidence": {"kind": "awaiting-owner", "detail": detail},
        "rounds": rounds, "candidate": "", "delegations": loop.delegations,
        "roundsTrace": loop.rounds_trace, "attempts": loop.attempts, "stoppedBy": "source",
    }, owner, rows)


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
    asked the dataflow's owner to add the datasets the loader needs, the ones
    its code reads or its goal names (*asked*, an outcome's ``askedOwner``):
    that Curio asked for them, and whom the loader waits for and where she
    reviews it. *subject* names the loader: its name, or "it"."""
    names = [str(name) for name in asked.get("names") or []]
    them = "it" if len(names) <= 1 else "them"
    return (f"{subject} needs {', '.join(names)}, which this dataflow does not hold, so Curio asked for {them}: "
            f"the loader waits {agents_dataset_resolution.owners_review(str(asked.get('owner') or ''), them)}")


def _node_in(spec: dict | None, node_id: object) -> dict | None:
    """The node *node_id* of *spec*, as the dataflow holds it now."""
    return next(
        (n for n in ((spec or {}).get("dataflow") or {}).get("nodes") or []
         if isinstance(n, dict) and n.get("id") == node_id),
        None,
    )


# ── a chat's write ───────────────────────────────────────────────────────────


def before_a_write(user_key: str, project_id: str, loop_ctx: dict, node: dict, code: str, *,
                   created: bool = False) -> tuple[str, str, None] | None:
    """Before a chat's write of *code* into the loader *node* (*created*: a
    new node of a loader's template): each dataset the code reads that the
    dataflow does not list joins it. The owner's write adds each one at once,
    then lands. An editor's asks her for each and is not written: the loader
    waits for her review on its Dataset Finder's record, when it has one,
    and the tool's answer, which says so, is no refusal for the model to
    write again (``proposed``, as an install that waits for a review).
    None when the write goes on."""
    if not source_grounding.loads_dataset(node.get("type")):
        return None
    asker = loop_ctx.get("asker") or agents_spec_reads._acting_user()
    if asker is None:
        return None
    spec = dataflow_docs.read(user_key, project_id)
    ids = not_listed(user_key, project_id, spec, reads(node, code))
    if not ids:
        return None
    owner = owner_reviewing(project_id, asker)
    if owner is None:
        for line in _added_by_the_owner(asker, project_id, ids):
            log.warning("A loader's dataset did not join dataflow %s: %s", project_id, line)
        return None
    rows = _asked_of_her(asker, project_id, ids)
    if not rows or not _she_is_asked(user_key, project_id, spec, {} if created else node, rows, asker=asker,
                                     owner=owner):
        return None
    names = ", ".join(_names_of(rows))
    if created:
        return "proposed", agent_text.message("mint.loader-create-waits-for-the-owner", datasets=names, owner=owner), None
    _the_loader_waits(user_key, project_id, node, rows, parent_manifest=loop_ctx.get("manifest"))
    return "proposed", agent_text.message("mint.loader-write-waits-for-the-owner", datasets=names, owner=owner), None

"""The user's dataset selection on a candidates card, and the fetch it delegates through Solve (memo dev/132).

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import logging
import threading
import time

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.agents.infrastructure import provider_config
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import catalog as agents_catalog
from utk_curio.backend.app.agents.application import dataset_resolution as agents_dataset_resolution
from utk_curio.backend.app.agents.application import editors as agents_editors
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.proposals import acquire as agents_acquire
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.solve import budgets as agents_budgets
from utk_curio.backend.app.agents.application.solve import node_solve as agents_node_solve
from utk_curio.backend.app.agents.application.solve import node_work as agents_node_work
from utk_curio.backend.app.agents.application.solve import simulation as agents_simulation
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.application.turns import roster as agents_roster
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import content as agents_content
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.infrastructure import agent_jobs as agents_agent_jobs
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.common import job_registry
from utk_curio.backend.app.projects import editor_requests as projects_editor_requests
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.projects import visitor_copies

log = logging.getLogger(__name__)

#: What an agent a selection is recorded on declares.
SELECT = "dataset.select"

#: What a selection's delegation says when a plan waits for the node: the
#: plan's agent goes on with it (:func:`_plan_waiting`), and nothing builds
#: beside.
PLAN_WAITING = "plan-waiting"

#: What a selection's delegation says when work that builds the loader runs
#: on it, a Solve of the whole plan of a plan that holds it or Solve this
#: node on it (:func:`_the_work_on`): the loader's build waits for its end
#: (:func:`_builds_once_the_work_ends`), and why, in the words its card and
#: its chats say.
SOLVE_RUNNING = "session-running"
BUILT_ONCE_THE_SOLVE_ENDS = "the loader is built from this source once the running Solve ends"
#: What a build that waited for a Solve says while every place among the
#: person's Solves and tries in the background is held
#: (:func:`_waits_for_a_place`), and while every place the Solves and tries
#: of this Curio's hosted guests take together is (``agent_jobs.GUESTS``),
#: in the guide's words.
BUILT_ONCE_A_JOB_ENDS = (
    "the loader is built from this source once one of your Solves and tries in the background ends"
)
BUILT_ONCE_A_GUESTS_JOB_ENDS = (
    "the loader is built from this source once one of the guests' Solves and tries in the background ends"
)
#: How many times more a build refused a place while one looked free starts,
#: as a start in another backend process can take it first, before it says
#: it could not start (:func:`_built_once_it_ends`).
PLACE_TRIES = 3
#: How long a build waits for a place at most, from its first wait: past the
#: longest a Solve runs (``budgets.DEFAULT_SOLVE_BATCH_DEADLINE_S``). Then
#: it says it could not start.
PLACE_WAIT_S = 60 * 60


def record_dataset_selection(
    user_key: str, project_id: str, attachment_id: str, picks: object,
    guest: bool = False, owner_reviews: str | None = None, discovery_id: str | None = None,
) -> dict:
    """dev/126: record the user's confirmed dataset selection for a node.

    The picks are ``{lane, key}`` pairs (a catalog row's ``datasetId`` or an
    external row's ``url``), resolved against the candidates card they were
    made on (*discovery_id*), persisted in this attachment's own session, or
    against the LATEST card when the pick names none. The client therefore
    sends identifiers only: a source the runtime never proposed (and never
    probed) cannot enter through this endpoint. External picks are re-probed
    at confirmation time through the ``DEC-053`` chokepoint, and the verdict
    is what the record keeps: an unreachable pick does not resolve the node.

    A pick on a card the Finder's record no longer offers is refused (409): a
    card newer candidates replaced, one whose node needs no pick any more, or
    one gone with a cleared chat. So a pick is never read against another
    card's rows, and starts no build beside the plan.

    A pick of a Data Catalog dataset the dataflow does not hold adds it to
    the dataflow at once, as a pick downloads a row Curio downloads (the
    owner's "Pick adds it", 11-26): :func:`_add_catalog_picks`.

    *owner_reviews* names the dataflow's owner when an editor the owner
    invited confirms: a pick Curio would download into the Data Catalog then
    refuses the whole confirmation, before anything is downloaded or recorded
    (``editors.download_refusal``), and a pick of a dataset the dataflow does
    not hold asks the owner to add it, as his Add to project does, and waits
    for her review.
    """

    spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
    record = agents_spec_reads._record_or_404(spec, attachment_id)
    coord = str(record.get("coord") or "")
    name = agents_spec_reads._agent_name(user_key, coord) or coord
    if not agents_spec_reads._declares(user_key, coord, SELECT):
        # The agent a selection belongs to, as its manifest names it: the
        # dataflow's own, else the shipped one.
        selector = agents_spec_reads._agent_name(
            user_key, agents_spec_reads._installed_coord_declaring(spec, SELECT, user_key=user_key) or "",
        ) or agents_spec_reads._shipped_name_declaring(SELECT) or "dataset selector"
        raise AgentServiceError(
            f"a dataset selection belongs to a {selector} attachment, an agent that "
            f"declares {SELECT}; {name} does not",
            400,
        )
    target = record.get("target") or {}
    if target.get("kind") != "node":
        raise AgentServiceError(
            f"a dataset selection belongs to a {name} attached to a node, not to the "
            f"{target.get('kind') or 'dataflow'}",
            400,
        )
    session_id = record.get("sessionId")
    turns = (
        sessions.read_turns(user_key, project_id, session_id)
        if isinstance(session_id, str) else []
    )
    cards = [
        p for turn in turns for p in (turn.get("content") or [])
        if isinstance(p, dict) and p.get("type") == "datasetCandidates"
    ]
    if discovery_id is None:
        part = cards[-1] if cards else None
    else:
        _still_offered(record, discovery_id, name)
        part = next((p for p in reversed(cards) if p.get("discoveryId") == discovery_id), None)
        if part is None:
            raise AgentServiceError(f"these candidates are no longer in the {name}'s chat", 409)
    rows = _resolved_picks(user_key, project_id, part, picks, editor=owner_reviews is not None)
    roster = _probe_the_external_picks_again(rows)
    acquired = [r for r in rows if r["lane"] == "external" and r.get("acquirable")]
    if owner_reviews is not None and acquired:
        raise AgentServiceError(agents_editors.download_refusal(owner_reviews, acquired), 403)
    # A row Curio can download is downloaded now, by the Discovery Catalog, and
    # recorded as the catalog pick it becomes, titled as its portal titles it.
    acquisitions = agents_acquire._acquire_confirmed_picks(rows, roster=roster)
    node_id = str(target.get("targetId") or "")
    # Before the spec lock, which the add's own write takes.
    added = _add_catalog_picks(user_key, project_id, spec, rows, node_id=node_id, owner_reviews=owner_reviews)
    listing = _listing_ids(project_id)
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = agents_spec_reads._live_spec_or_404(user_key, project_id)
        if discovery_id is not None:
            # Newer candidates may have come while the picks were checked.
            _still_offered(agents_spec_reads._record_or_404(fresh, attachment_id), discovery_id, name)
        state = agents_dataset_resolution.record_selection(
            fresh, attachment_id, rows, picked_from=(part or {}).get("discoveryId"), listing=listing,
        )
        if state is None:
            raise AgentServiceError(f"attachment {attachment_id!r} not found", 404)
        # A plan that waits for the node waits as the record now says: for
        # the download or the install of the pick, or no more, and then its
        # agent goes on with it (or its running Build & validate builds it).
        moved = agents_simulation.follow_the_sources(user_key, project_id, fresh)
        waiting_plan = agents_simulation.plan_waiting_on(fresh, node_id)
        dataflow_docs.write(user_key, project_id, fresh, agents_spec_reads._person(user_key, "dataset"))
    # A download that outlasted the confirmation's wait is settled as it
    # fails, once the pick it is for is recorded, whenever it fails.
    agents_acquire._follow_the_downloads(user_key, project_id, acquisitions)
    released = next((m for m in moved if m["nodeId"] == node_id and m["state"] == "created"), None)
    payload = {
        "attachmentId": attachment_id,
        "nodeId": target.get("targetId"),
        "status": state["status"],
        "picks": rows,
        # When the record says so: a tab's card says what the record says
        # once the record says something newer (a download that failed).
        "recordedAt": state.get("recordedAt"),
    }
    askers = agents_dataset_resolution.askers_of(state)
    if askers:
        # The chats that asked for the candidates and hold their card, which
        # say the source is recorded too.
        payload["askedBy"] = askers[0]
        payload["askers"] = askers
    # dev/132 (R1): a confirmed row code can FETCH is handed to the node's own
    # builder automatically: the owner asked for the delegation, not for a
    # prompt they must compose. A manual row is not delegated: its file does
    # not exist yet, and its card teaches the download and offers Import.
    if acquisitions:
        payload["acquisitions"] = acquisitions
    delegated = _delegate_confirmed_fetch(
        user_key, project_id, node_id, rows, state, guest=guest, released=released,
    ) or agents_acquire._acquisition_outcome(
        acquisitions, once_it_lands=_once_it_lands(user_key, waiting_plan),
    ) or _add_outcome(user_key, fresh, added, waiting_plan, node_id)
    if delegated is not None:
        payload["delegated"] = delegated
    after = _what_comes_next(user_key, rows, state, delegated, waiting_plan)
    failed = [summary for summary in acquisitions if summary.get("status") == "failed"]
    if failed and (delegated or {}).get("status") != "acquire-failed":
        # A download that failed beside a source the node is built from,
        # said before what comes of the pick.
        after = f"{_sentence(agents_acquire._acquisition_outcome(failed)['reason'])} {after}"
    if (added or {}).get("status") == ADD_FAILED and delegated is not added:
        # A dataset the pick downloaded or imported that the dataflow would
        # not take, said beside what comes of the pick.
        after = f"{_sentence(added['reason'])} {after}"
    _keep_what_comes_next(user_key, project_id, attachment_id, state, after)
    _say_the_source_is_recorded(user_key, project_id, fresh, attachment_id, rows, state, after, node_id=node_id)
    if (delegated or {}).get("status") == SOLVE_RUNNING:
        # Once the card says the build waits: work that ends meanwhile starts
        # it, whose own sentence then comes after.
        _builds_once_the_work_ends(user_key, project_id, attachment_id, node_id, rows, state, guest=guest)
    return payload


def _resolved_picks(user_key: str, project_id: str, part: dict | None, picks: object, *, editor: bool) -> list[dict]:
    """The rows *picks* name on the card *part*, read again from the Data
    Catalog listing (``dataset_resolution.resolve_picks``); a pick that names
    no such row is refused (422).

    dev/132: the listing, so a dataset the user just imported from the
    card's download steps can be confirmed, though the card predates the
    file. For an *editor* the owner invited, a row of the card his listing
    does not hold is read from the owner's (her own datasets, which a card a
    run of hers made offers), so his pick asks her to add it
    (:func:`_add_catalog_picks`); a dataset of hers no card offered is never
    read for him."""
    try:
        return agents_dataset_resolution.resolve_picks(
            part, picks,
            catalog_rows=agents_grounding._catalog_rows_for_discovery(user_key, project_id),
            owners_listing=(
                (lambda: agents_grounding._catalog_rows_for_discovery(
                    user_key, project_id, user=agents_spec_reads._dataflow_owner(project_id)))
                if editor else None
            ),
        )
    except agents_dataset_resolution.DatasetResolutionError as exc:
        raise AgentServiceError(str(exc), 422) from exc


def _listing_ids(project_id: str) -> set[str] | None:
    """The ids of the Data Catalog listing of the person picking, read as a
    build reads which datasets a loader's widget and goal name it holds
    (``grounding._grounding_base``'s ``catalog_ids``): what sent the loader to
    its card, which its pick takes the place of, is what that listing does
    not hold (``dataset_resolution.replaced_by_the_pick``). None when it
    cannot be read."""
    items = agents_grounding._catalog_listing_items(project_id)
    return None if items is None else set(agents_grounding._catalog_grounding_refs(project_id, items)[1])


def _probe_the_external_picks_again(rows: list[dict]) -> "agents_roster._LazyRoster":
    """Probe each external pick again, and say again what can be done with
    it: the card may be minutes or days old, and the record must carry what
    is true now (the row keeps its own mint-time verdict in the transcript
    either way), as the delegation that follows depends on it (dev/132).
    Returns the roster it was confirmed with, which holds what each portal
    described of its rows, the title of each resource among it."""
    budget = egress.CallBudget(agents_budgets.RUN_EGRESS_CALLS)
    pages = egress.CallBudget(agents_budgets.RUN_PAGE_PROBE_CALLS)
    roster = agents_roster._LazyRoster()
    for row in rows:
        if row["lane"] != "external":
            continue
        if row.get("url"):
            row["verification"] = verify.verify_external_source(row["url"], budget=budget, page_budget=pages)
            agents_mint._mint_row_access(row)
        agents_acquire._mint_row_acquirable(row, roster, budget)
    return roster


def settle_source_waits(user_key: str, project_id: str) -> None:
    """End each wait of a node's source that came to an end outside a Solve:
    a pick whose dataset the dataflow holds now, as the owner's Apply of an
    editor's request adds it, or whose download landed
    (``acquire._settle_discovery_acquisitions``). Registered with the editor
    requests (``projects/editor_requests.py``, ``when_applied``), whose Apply
    calls it with the dataflow's owner key.

    Her Apply starts no run: it approves adding the dataset, not spending a
    build, and the editor who picked may have no tab open, or two. What
    waited for such a node goes on from a click, as the pick said
    (:func:`_once_it_is_added`): a pause it waited in stands, saying its
    source was added, and its Resume builds it; a row's Solve that left it
    waiting is on its row; outside a plan, Solve this node, in its Node
    Builder's chat, builds it."""
    agents_acquire._settle_discovery_acquisitions(user_key, project_id, keeps_the_pause=True)


def decline_source_waits(user_key: str, project_id: str, request: dict) -> None:
    """The dataflow's owner dismissed *request*: each node whose source waited
    for her review of its dataset waits no longer, its record keeping what
    she declined against the node's goal (``dataset_resolution.mark_declined``),
    which every tab's card says. A plan that waited for such a node places it
    again; its next build says she declined, and asks her nothing, until a
    new pick or a changed goal. A request her Apply refused since it stood no
    more ends so too, its words saying why, for whom (``ended``,
    ``endedFor``): every editor who asked for it left the dataflow
    (``editor_requests.ASKER_LEFT``), or the store it copies from is no longer
    its asker's (``STORE_MOVED``). Registered with the editor requests
    (``when_dismissed``), which call it with the dataflow's owner key."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    owner = project.owner if project is not None else None
    name = (owner.name or owner.username) if owner is not None else "the owner"
    if not request.get("datasetId"):
        return
    ended = request.get("ended")
    who = projects_editor_requests.names_said([str(each) for each in request.get("endedFor") or []])
    left = who if ended == projects_editor_requests.ASKER_LEFT else None
    moved = who if ended == projects_editor_requests.STORE_MOVED else None
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = dataflow_docs.live(user_key, project_id)
        if fresh is None or not agents_dataset_resolution.mark_declined(fresh, request, owner=name, left=left,
                                                                         moved=moved):
            return
        agents_simulation.follow_the_sources(user_key, project_id, fresh)
        dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.person(user_key, "dataset"))


def release_source_waits(user_key: str, project_id: str, request: dict) -> None:
    """A request a build of the owner's made (``herBuild``) left her review
    because the dataflow has no editors left: each node whose source waited
    on it waits no longer, its pick a source of her store as it is
    (``dataset_resolution.release_awaited``), since her runs read her store.
    A plan that waited for such a node goes on from a click: its pause
    stands, and its Resume builds it. Of an editor's request her own ask
    joined, only her nodes' waits end (``herNodesOnly``). Registered with the
    editor requests (``when_withdrawn``), which call it with the dataflow's
    owner key."""
    if not request.get("datasetId"):
        return
    nodes = set(request.get("nodeIds") or []) if request.get("herNodesOnly") else None
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = dataflow_docs.live(user_key, project_id)
        if fresh is None or not agents_dataset_resolution.release_awaited(fresh, request, nodes=nodes):
            return
        agents_simulation.follow_the_sources(user_key, project_id, fresh, keeps_the_pause=True)
        dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.person(user_key, "dataset"))


# The owner's Apply of an editor's request ends the wait of a pick for what it
# added, at once, her Dismiss ends it saying she declined, and a request of her
# build's that leaves her review once no editor is left ends it as it is: the
# projects package tells what it applied, dismissed or withdrew, and imports
# nothing of the agents.
projects_editor_requests.when_applied(settle_source_waits)
projects_editor_requests.when_dismissed(decline_source_waits)
projects_editor_requests.when_withdrawn(release_source_waits)


#: What a pick's answer says when its Data Catalog dataset waits for the
#: dataflow owner's review of an editor's request, and when it could not be
#: added to the dataflow.
OWNER_REVIEW = "owner-review"
ADD_FAILED = "add-failed"


def _add_catalog_picks(user_key: str, project_id: str, spec: dict, rows: list[dict], *, node_id: str,
                       owner_reviews: str | None) -> dict | None:
    """The owner's "Pick adds it" (11-26): each picked Data Catalog dataset
    the dataflow does not hold is added to it now, as Add to project adds it
    (``acquire._add_to_the_dataflow``), so the pick resolves the node and a
    plan that waits for it goes on. So is a dataset already in the account's
    store: one the pick's download landed (``imported``), and one imported
    from a card's download steps.

    An editor the owner invited (*owner_reviews*, her name) changes no
    account but his own: his pick asks her to add the dataset, as his Add to
    project does (``projects/editor_requests.py``, the request naming the
    node of *spec*, as its header does), whether it is his, the shared
    catalog's or one of her own a card offered (:func:`_ask_the_owner`), and
    waits for her review. Her Apply adds it and ends the wait
    (:func:`settle_source_waits`).

    A pick whose download outlasted the confirmation's wait (``acquiring``)
    names no dataset yet: its landing adds it (``_settle_discovery_acquisitions``).

    Returns a summary while a pick still waits: ``owner-review`` with the
    names and the owner, or ``add-failed`` with why the Data Catalog refused
    the add. None when the dataflow holds every pick."""
    needed = [
        row for row in rows
        if row.get("lane") == "catalog" and row.get("datasetId") and not row.get("acquiring")
        and not row.get("installed")
    ]
    if not needed:
        return None
    user = agents_spec_reads._acting_user()
    if owner_reviews is not None:
        return _ask_the_owner(user, project_id, needed, node_id=node_id, owner=owner_reviews,
                              node_name=_node_name(user_key, project_id, spec, node_id))
    refused = agents_acquire._add_to_the_dataflow(user, project_id, needed)
    if not refused:
        return None
    # Each refusal is said, in Curio's words first: a name keeps its own case.
    return {"status": ADD_FAILED, "reason": "; ".join(
        f"the picked dataset {row.get('name') or row.get('datasetId')} could not be added to the dataflow: "
        f"{str(exc)[:200].rstrip('.')}"
        for row, exc in refused
    )}


def _node_name(user_key: str, project_id: str, spec: dict | None, node_id: str) -> str:
    """The node *node_id* of *spec*, named as its header on the canvas names
    it (``dataset_resolution.node_label``)."""
    node = next(
        (n for n in ((spec or {}).get("dataflow") or {}).get("nodes") or []
         if isinstance(n, dict) and n.get("id") == node_id),
        {"id": node_id},
    )
    return agents_dataset_resolution.node_label(user_key, project_id, node)


def _ask_the_owner(user, project_id: str, rows: list[dict], *, node_id: str, owner: str,
                   node_name: str | None = None, her_build: bool = False,
                   node_held: dict | None = None) -> dict | None:
    """An editor's request that the dataflow's *owner* add each of *rows*,
    naming the node *node_id* and its name (*node_name*), which her card
    shows: a dataset of his, which her Apply copies into her store, one of
    the shared catalog, or one of her own, which a card of a run of hers
    offered (``owners_own``: the listing he picked from vouched for each row,
    :func:`_resolved_picks`). A dataset the dataflow holds already needs no
    request. *her_build*: the owner's own ask, for a build of hers
    (``loader_datasets``), the same request on the same card. *node_held*:
    a build's, what the node holds as the dataflow holds it
    (``dataset_resolution.held_by``).

    Every row is checked before any is asked for, so a row the requests
    refuse, one no Data Catalog holds any more, refuses the pick (422) and
    leaves no request of its other rows in her review."""
    for row in rows:
        _asked_of_the_owner(user, project_id, row, node_id=node_id, check=True, her_build=her_build)
    waiting = []
    for row in rows:
        answer = _asked_of_the_owner(user, project_id, row, node_id=node_id, node_name=node_name,
                                     her_build=her_build, node_held=node_held)
        if answer.get("requested"):
            waiting.append(str(row.get("name") or row["datasetId"]))
            # The pick waits for her review, a dataset he imported into his
            # own store among them: the dataflow holds it once she adds it.
            # Her name says whose review it waits for, wherever the wait is said,
            # and the request it waits on is named, so that her answer to it
            # touches no pick of another request for the same dataset.
            row["awaitsOwner"] = True
            row["reviewer"] = owner
            request_id = str((answer.get("request") or {}).get("proposalId") or "")
            if request_id:
                row["requestId"] = request_id
        else:
            row["installed"] = True
    return {"status": OWNER_REVIEW, "names": waiting, "owner": owner} if waiting else None


def _asked_of_the_owner(user, project_id: str, row: dict, *, node_id: str, node_name: str | None = None,
                        check: bool = False, her_build: bool = False, node_held: dict | None = None) -> dict:
    """The editor's request for the dataset of *row* (:func:`_ask_the_owner`),
    or with *check* the request's checks alone, which ask for nothing. A
    refusal is the pick's: the request's own status, or a 422 for a dataset
    no Data Catalog holds."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

    dataset_id = str(row["datasetId"])
    try:
        if check:
            projects_editor_requests.check(user, project_id, "datasets", dataset_id, add=True, owners_own=True,
                                           her_build=her_build)
            return {}
        return projects_editor_requests.ask(user, project_id, "datasets", dataset_id, node_id=node_id,
                                            node_name=node_name, add=True, owners_own=True, her_build=her_build,
                                            node_held=node_held)
    except projects_editor_requests.RequestError as exc:
        raise AgentServiceError(str(exc), exc.status) from exc
    except DatasetCatalogError as exc:
        raise AgentServiceError(
            f"{row.get('name') or dataset_id!r} is not in the Data Catalog: select a dataset it holds", 422,
        ) from exc


def _add_outcome(user_key: str, spec: dict, added: dict | None, waiting_plan: dict | None,
                 node_id: str) -> dict | None:
    """What a pick's answer says of a picked Data Catalog dataset that still
    waits (*added*, :func:`_add_catalog_picks`): for the owner's review, then
    what builds the loader once she added it (:func:`_once_it_is_added`), or
    why the add failed. The sentence opens with Curio's words, so a name it
    holds keeps its own case (:func:`_sentence`)."""
    if not added or added.get("status") != OWNER_REVIEW:
        return added
    names = ", ".join(added["names"])
    then = _once_it_is_added(user_key, spec, node_id, waiting_plan)
    return {
        "status": OWNER_REVIEW,
        "reason": f"the pick waits {agents_dataset_resolution.owners_review(added['owner'], names)}; {then}",
    }


def _once_it_is_added(user_key: str, spec: dict, node_id: str, waiting_plan: dict | None) -> str:
    """What builds the loader once the dataflow's owner adds the dataset an
    editor's pick asked her for. Her Apply starts no run
    (:func:`settle_source_waits`), so this names the control that does, which
    is on screen once she has added it: the plan's Resume, whose pause stands,
    or Build & validate plan on a line that holds no Resume
    (:func:`_resume_or_start`); while another node of the plan waits for a
    pick, which holds Resume off the line, the added loader's row's Solve,
    which the line names then, as a download's sentence names it; the plan
    row's Solve that left the loader waiting, as for a download
    (:func:`_once_it_lands`); outside a plan, Solve this node, in the chat of
    the loader's builder (*spec*'s agent on the node that writes its code),
    or, with none on the loader, the builder to attach first."""
    if (waiting_plan and waiting_plan.get("pausedOn") and not waiting_plan.get("running")
            and not waiting_plan.get("picksWait")):
        # Her Apply keeps the pause, and its Resume is on the line.
        return _resume_or_start(_plan_agent_name(user_key, waiting_plan["coord"]), "once it is added")
    if waiting_plan:
        return _once_it_lands(user_key, waiting_plan).replace("once it lands", "once it is added")
    builder = agents_spec_reads._node_attachment_declaring(spec, "node.content.generate", node_id, user_key=user_key)
    if builder is None:
        writer = agents_spec_reads._shipped_name_declaring("node.content.generate")
        agent = f"a {writer}" if writer else "an agent that writes node content"
        return (f"once it is added, attach {agent} to the loader and press Solve this node in its chat to build "
                "the loader")
    name = _plan_agent_name(user_key, str(builder.get("coord") or ""))
    return f"once it is added, press Solve this node in the loader's {name} chat to build the loader"


def _still_offered(record: dict, discovery_id: str, name: str) -> None:
    """Refuse a pick on the candidates card *discovery_id* (409) unless the
    Finder's *record* offers it now: newer candidates replaced it, or the
    node needs no pick from it any more (a skip, or the card went with a
    cleared chat)."""
    offered = ((record or {}).get(agents_dataset_resolution.RECORD_KEY) or {}).get("discoveryId")
    if offered == discovery_id:
        return
    if offered:
        raise AgentServiceError("newer candidates replaced these: pick one on the newest card", 409)
    raise AgentServiceError(f"the {name} no longer asks for a pick on these candidates", 409)


def _plan_agent_name(user_key: str, coord: str) -> str:
    """The plan's agent, as its manifest names it."""
    return agents_spec_reads._agent_name(user_key, coord) or coord.split("@", 1)[0]


def _once_it_lands(user_key: str, waiting_plan: dict | None) -> str:
    """What builds the loader once its source is here, for a source that
    downloads or waits for its install (*waiting_plan*, the plan that still
    waits for the node, from ``simulation.plan_waiting_on``): Solve the node
    when no plan waits for it; else nothing settles the source's arrival by
    itself, so the plan's Resume does when its build paused on the node, or
    Build & validate plan on a line that holds no Resume
    (:func:`_resume_or_start`), and the node's row's Solve otherwise. While
    another node of the plan waits for the user's pick (``picksWait``), the
    plan's line holds no Resume, so this names the row's Solve, on the plan's
    card, which builds the loader then. A build that runs on the plan now may
    pause on the node, or be stopped, which keeps no pause: Resume then, or
    the start a line that holds no Resume goes on with."""
    if not waiting_plan:
        return "Solve the node once it lands"
    name = _plan_agent_name(user_key, waiting_plan["coord"])
    if waiting_plan.get("running"):
        return _resume_or_start(name, "once it lands", step=waiting_plan.get("running") == "step")
    if waiting_plan.get("pausedOn") and not waiting_plan.get("picksWait"):
        return _resume_or_start(name, "once it lands")
    return f"once it lands, press its row's Solve in the {name}'s chat to build the loader"


def _resume_or_start(name: str, when: str, *, step: bool = False) -> str:
    """What builds the loader *when* its source is here, on the line of the
    plan agent *name*, whose pause may stand or not: Resume, or, on a line
    that holds no Resume, the start that goes on: one Step after a Step's run
    (*step*), as a pick goes on (:func:`_plan_waiting`), else Build &
    validate plan."""
    start = "Step" if step else "Build & validate plan"
    return (f"{when}, press Resume in the {name}'s chat, or {start} when the plan's line holds no Resume, to build "
            "the loader")


def _sentence(reason: str) -> str:
    """*reason* as a sentence (``dataset_resolution.sentence``)."""
    return agents_dataset_resolution.sentence(reason)


def _what_comes_next(user_key: str, rows: list[dict], state: dict, delegated: dict | None,
                     waiting_plan: dict | None) -> str:
    """What comes of the pick, in one sentence, as the server decided it: the
    plan going on, the node's builder writing the loader, a portal file to
    import, a download or an install to wait for and what builds the loader
    then, or what the user must do. Both chats' Source recorded turns, kept
    for the agents, end with it, and the Finder's record keeps it (``next``),
    which the card says in every tab: after the pick on its Recorded line, and
    under its Use this source while the pick leaves it open. It never
    promises a build nobody starts."""
    status = (delegated or {}).get("status")
    reason = str((delegated or {}).get("reason") or "")
    if status == "acquire-failed" and state["status"] == agents_dataset_resolution.STATE_CANDIDATES_PENDING:
        # Nothing the node can be built from was picked: the card waits for
        # another pick, and says why.
        return agent_text.message("dataset.pick-download-failed", failed=_sentence(reason))
    if status in (PLAN_WAITING, "no-builder", "acquire-failed", OWNER_REVIEW, ADD_FAILED, SOLVE_RUNNING):
        return _sentence(reason)
    if status == "delegating":
        return f"Its {(delegated or {}).get('name') or 'builder'} is writing the loader from this source."
    if status == "manual-download":
        return ("It is a portal download: follow the steps on its card and use Import dataset, and the loader is "
                "built from the imported dataset.")
    if status == "skipped":
        return f"The loader's build could not start: {reason.rstrip('.')}."
    then = _once_it_lands(user_key, waiting_plan)
    if any(r.get("acquiring") for r in rows):
        return f"{agents_dataset_resolution.on_its_way_said({'picks': rows}, it='It')}: {then}."
    if state["status"] == agents_dataset_resolution.STATE_AWAITING_INSTALL:
        if not waiting_plan:
            return "It must be installed from the Data Catalog before Solve can load it."
        return f"It must be installed from the Data Catalog: {then.replace('once it lands', 'once it is')}."
    if state["status"] == agents_dataset_resolution.STATE_RESOLVED:
        return "Solve the node to build its loader from this source."
    return "Nothing selectable was confirmed: its link answered with an error, or not at all. Pick another row."


def _keep_what_comes_next(user_key: str, project_id: str, attachment_id: str, state: dict, after: str) -> None:
    """The Finder's record keeps what comes of its pick (``next``), while it
    still holds that pick: a pick recorded meanwhile keeps its own."""
    if not after:
        return
    try:
        with projects_storage.spec_write_lock(user_key, project_id):
            fresh = agents_spec_reads._live_spec_or_404(user_key, project_id)
            record = attachments.get_attachment(fresh, attachment_id)
            current = (record or {}).get(agents_dataset_resolution.RECORD_KEY)
            if not isinstance(current, dict) or current.get("recordedAt") != state.get("recordedAt") or (
                current.get("picks") != state.get("picks")
            ):
                return
            current["next"] = after
            record["revision"] = int(record.get("revision", 1)) + 1
            dataflow_docs.write(user_key, project_id, fresh, agents_spec_reads._person(user_key, "dataset"))
    except Exception:  # noqa: BLE001 - the Source recorded turns say it either way
        log.warning("Could not keep what comes of the pick on %s", attachment_id, exc_info=True)


def _say_the_source_is_recorded(user_key: str, project_id: str, spec: dict, attachment_id: str,
                                rows: list[dict], state: dict, after: str, *, node_id: str) -> None:
    """The Finder's chat keeps, for the agents, what was recorded and what
    comes next (*after*, :func:`_what_comes_next`), once the selection's
    delegation is decided, and so does every chat that asked for the
    candidates and holds their card (the record's askers), each in the same
    words, naming the node as its header does. No chat draws the turn
    (``forAgents``): the card's Recorded line says the pick and what comes
    next (the record's ``next``), in every chat that holds it. *spec* is the
    dataflow the selection wrote. Read outside the spec lock: a node with no
    title is named by its template's label, from the package store."""
    try:
        names = ", ".join(str(r.get("name") or r.get("datasetId") or r.get("url")) for r in rows)
        lines = [
            f"{r['lane']} · {r.get('name') or r.get('datasetId') or r.get('url')}"
            + (f" · {_verdict_words(r.get('verification'))}"
               if r["lane"] == "external" else
               (" · being added" if agents_content.is_endpoint(r) else " · downloading") if r.get("acquiring") else
               (" · installed" if r.get("installed") else " · not installed yet"))
            for r in rows[:8]
        ]
        then = f" {after}" if after else ""
        card = {
            "type": "card",
            "kind": "result" if state["status"] != agents_dataset_resolution.STATE_CANDIDATES_PENDING
            else "error",
            "title": "Dataset selection recorded",
            "lines": lines,
        }
        node = next(
            (n for n in (spec.get("dataflow") or {}).get("nodes") or []
             if isinstance(n, dict) and n.get("id") == node_id),
            {"id": node_id},
        )
        said = f"Source recorded for {agents_dataset_resolution.node_label(user_key, project_id, node)}: {names}.{then}"
        finder_session = (attachments.get_attachment(spec, attachment_id) or {}).get("sessionId")
        if isinstance(finder_session, str):
            sessions.append_turns(
                user_key, project_id, finder_session, attachment_id,
                [sessions.make_turn("agent", said, content=[card], for_agents=True)],
            )
        for asker in [a for a in agents_dataset_resolution.askers_of(state) if a != attachment_id]:
            asker_session = (attachments.get_attachment(spec, asker) or {}).get("sessionId")
            if isinstance(asker_session, str):
                sessions.append_turns(
                    user_key, project_id, asker_session, asker,
                    [sessions.make_turn("agent", said, content=[card], for_agents=True)],
                )
    except Exception:  # noqa: BLE001
        log.warning("Could not log the dataset selection for %s", attachment_id,
                    exc_info=True)


def _verdict_words(verification: dict | None) -> str:
    """What an external pick's link answered, in the words its card's chip
    says it (``verificationChip.tsx``)."""
    verification = verification if isinstance(verification, dict) else {}
    status = verification.get("status")
    if status == verify.VERIFIED:
        return "web page" if verification.get("webPage") else "verified"
    if status in verify.FAILED_STATUSES:
        http_status = verification.get("httpStatus")
        return f"answered {http_status}" if isinstance(http_status, int) else "unreachable"
    return str(status or "unverified")


#: dev/132: the two rows worth delegating a fetch for — an external row the
#: probe could read, and a catalog row already installed (its path exists).
#: A row Curio downloads is never one: it becomes a catalog pick instead, and
#: one whose download failed is no source (``acquireError``).
def _fetchable_picks(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if row.get("lane") == "external" and (row.get("acquirable") or row.get("acquireError")):
            continue
        if row.get("lane") == "external" and row.get("access") == verify.ACCESS_FETCHABLE:
            out.append(row)
        elif row.get("lane") == "catalog" and (row.get("installed") or row.get("imported")):
            out.append(row)
    return out


def _delegate_confirmed_fetch(
    user_key: str,
    project_id: str,
    node_id: str,
    rows: list[dict],
    state: dict,
    *,
    guest: bool = False,
    released: dict | None = None,
) -> dict | None:
    """dev/132 (R1): start the node's own builder on the confirmed source.

    The owner's instruction — *"The datafinder should be able to automatically
    delegate the code to fetch external api datasets"* — closes `DEC-047`'s
    manual seam: the Finder no longer composes a prompt for the user to send.
    Nothing here authors anything itself: it starts the SAME detached per-node
    Solve the user's own button starts (dev/115, `DEC-073`), which reads the
    recorded source (dev/126), verifies before writing (dev/129) and lands
    its code in a node that already has some as the agent's change, with its
    Undo.

    Returns what happened — ``delegating`` with the job's execution id,
    ``session-running`` while work that builds the loader runs on it
    (:func:`_the_work_on`), whose end the build waits for once the caller
    told the card so (:func:`_builds_once_the_work_ends`), since that work
    leaves a loader that holds code as it is, ``plan-waiting`` when a plan's Build & validate or its row's Solve
    stopped at the node to wait for its source, which the pick ended
    (*released*, from ``simulation.follow_the_sources``: the plan's agent goes
    on with it, so nothing builds here), ``manual-download`` when the
    file is still on a portal, or a reason, never raising: a selection is
    recorded whether or not a build can start.

    The build runs on the BUILDER's LLM configuration, resolved once it is
    picked: the selection was posted to the Dataset Finder, whose choice in API
    Settings says nothing about what builds the node.
    """

    if not node_id or state.get("status") != agents_dataset_resolution.STATE_RESOLVED:
        return None
    fetchable = _fetchable_picks(rows)
    if not fetchable:
        manual = [
            r for r in rows
            if (r or {}).get("access") == verify.ACCESS_MANUAL and not (r or {}).get("acquirable")
        ]
        if manual:
            return {
                "status": "manual-download",
                "reason": (
                    "this source is a portal download: follow the steps on the "
                    "card and use Import dataset; solving continues from the "
                    "imported dataset"
                ),
            }
    elif _the_work_on(user_key, project_id, node_id) is not None:
        return {"status": SOLVE_RUNNING, "reason": BUILT_ONCE_THE_SOLVE_ENDS}
    # A plan that stopped at this node to wait for its source goes on with it
    # itself: started here too, the loader would be built twice.
    if released is not None:
        return _plan_waiting(user_key, project_id, node_id, released)
    if not fetchable:
        return None
    try:
        spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
    except AgentServiceError:
        return None
    # dev/132: the node's content agent writes its fetch code (`DEC-047`).
    builder = agents_spec_reads._node_attachment_declaring(
        spec, "node.content.generate", node_id, user_key=user_key,
    )
    if builder is None:
        writer = agents_spec_reads._shipped_name_declaring("node.content.generate")
        return {
            "status": "no-builder",
            "reason": (
                "no builder is attached to this node: Solve the node, or attach "
                + (f"a {writer} to it" if writer else "an agent that writes node content to it")
            ),
        }
    builder_id = str(builder.get("attachmentId") or "")
    builder_coord = str(builder.get("coord") or "")
    builder_manifest = agents_catalog._resolve_definition(user_key, builder_coord)
    builder_name = getattr(builder_manifest, "name", None) or builder_coord.split("@", 1)[0]
    try:
        config = provider_config.resolve_llm(user_key, builder_coord.split("@", 1)[0], guest=guest)
        subscription = agents_node_solve.solve_node_stream(
            user_key, project_id, builder_id, config, node_id=node_id,
        )
    except provider_config.ProviderConfigError as exc:
        return {"status": "skipped", "reason": f"the node's {builder_name} cannot start: {exc}"}
    except AgentServiceError as exc:
        return {"status": "skipped", "reason": str(exc), "httpStatus": exc.status}
    except Exception:  # noqa: BLE001 — a selection is recorded regardless
        log.warning("Could not delegate the fetch for node %s", node_id, exc_info=True)
        return {"status": "skipped", "reason": "the build could not be started"}
    job = agents_agent_jobs.live_job(user_key, project_id, builder_id)
    del subscription  # the job is detached; the client re-attaches to it
    return {
        "status": "delegating",
        "attachmentId": builder_id,
        "nodeId": node_id,
        # The builder that writes the loader, as its manifest names it.
        "name": builder_name,
        "sources": [
            str(r.get("name") or r.get("datasetId") or r.get("url") or "")[:120]
            for r in fetchable[:8]
        ],
        **({"executionId": job.job_id} if job is not None else {}),
    }


def _the_work_on(user_key: str, project_id: str, node_id: str):
    """The job of the work that runs on the loader *node_id* now and builds
    it: a Solve of the whole plan of a plan that holds it, or Solve this node
    on it, as the rule that holds a start of Solve this node back reads them
    (``node_work.held_back``); None while neither runs. A Solve of a plan
    that does not hold the loader leaves its build to start at once."""
    try:
        spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
    except AgentServiceError:
        return None
    return (agents_node_work.batch_job_over(user_key, project_id, spec, node_id)
            or agents_node_work.solve_this_node_job(user_key, project_id, spec, node_id))


def _builds_once_the_work_ends(user_key: str, project_id: str, finder: str | None, node_id: str,
                               rows: list[dict], state: dict, *, guest: bool) -> None:
    """The build of the loader *node_id* from the pick *state* waits for the
    end of the work that runs on the loader (:func:`_the_work_on`,
    ``agent_jobs.after_its_end``, :func:`_built_once_it_ends`): two builders
    on one node would race for its content, so the build never runs beside
    it. Called once the Finder's card says the build waits: work that ended
    since, or runs no more, leaves the build to start now, and its sentence
    comes after. The latest pick on a loader is the one built."""
    built = _built_once_it_ends(user_key, project_id, finder, node_id, rows, state, guest=guest)
    running = _the_work_on(user_key, project_id, node_id)
    if running is None or not agents_agent_jobs.after_its_end(running, _the_build_of(project_id, node_id), built):
        built()


def _built_once_it_ends(user_key: str, project_id: str, finder: str | None, node_id: str,
                        rows: list[dict], state: dict, *, guest: bool):
    """The build of the loader *node_id* from the pick *state* on the
    Finder *finder*, for when the work running on the loader at the pick
    ends: started as a pick outside that work starts its build
    (:func:`_delegate_confirmed_fetch`), in the request that picked, taken on
    again (``askers.as_asked``), for the visitor who picked, in a context of
    the app, and only while the Finder's record still holds that pick: a
    pick recorded since builds from its own. Work that runs on the loader
    then, a newer Solve, is waited for in turn, the card told so first
    (:func:`_builds_once_the_work_ends`), and nothing is written after.
    Refused a place among the background jobs its person's bounds count, it
    waits for one (:func:`_waits_for_a_place`), :data:`PLACE_WAIT_S` at most
    from its first wait; refused while a place looks free, as a start in
    another backend process can take it first, it starts again,
    :data:`PLACE_TRIES` times at most. A look for a place that fails, as
    reading the places' file can in a start of several backend processes,
    ends the wait before it begins. The Finder's record says what came of it
    (``next``, :func:`_what_comes_next`), as after a pick outside that work:
    the builder writing the loader, what it waits for, or why the build could
    not start, the refusal of its place among them. Once a reset of the test
    rig holds it (``agent_jobs.held_by_a_reset``), begun after the wait that
    runs it or under way, it starts nothing, writes nothing to the Finder's
    record and waits for nothing more: what it would build is the test's
    before the reset."""
    taken = agents_askers.asking()
    waited: dict = {}

    def _say(after: str) -> None:
        if finder and not agents_agent_jobs.held_by_a_reset():
            _keep_what_comes_next(user_key, project_id, finder, state, after)

    def _build() -> None:
        with agents_askers.as_asked(taken):
            outcome: dict = {}
            for _start in range(1 + PLACE_TRIES):
                if agents_agent_jobs.held_by_a_reset() or not _still_picked(user_key, project_id, finder, state):
                    return
                outcome = _delegate_confirmed_fetch(user_key, project_id, node_id, rows, state, guest=guest) or {}
                if agents_agent_jobs.held_by_a_reset():
                    return
                if outcome.get("status") == SOLVE_RUNNING:
                    _say(_what_comes_next(user_key, rows, state, outcome, None))
                    _builds_once_the_work_ends(user_key, project_id, finder, node_id, rows, state, guest=guest)
                    return
                if outcome.get("httpStatus") != 429:
                    break
                until = waited.setdefault("until", time.monotonic() + PLACE_WAIT_S)
                try:
                    if _waits_for_a_place(user_key, project_id, node_id, built, _say, until=until):
                        return
                except Exception:  # its look for a place failed: it waits for nothing, and says so below
                    log.warning("The build of node %s from its pick could not look for a place", node_id,
                                exc_info=True)
                    break
            if outcome.get("status") != "delegating":
                log.warning("The build of node %s from its pick did not start once the work on it ended: %s",
                            node_id, outcome.get("reason") or outcome.get("status"))
            _say(_what_comes_next(user_key, rows, state, outcome, None))

    built = job_registry.in_app_context(visitor_copies.carrying(_build))
    return built


def _the_build_of(project_id: str, node_id: str) -> str:
    """What the build of the loader *node_id* of the dataflow *project_id*
    from its pick waits for a job's end as (``agent_jobs.after_its_end``'s
    key): one waiting build of a loader, the latest."""
    return f"the build of {node_id} in {project_id} from its pick"


def _waits_for_a_place(user_key: str, project_id: str, node_id: str, then, say, *,
                       until: float | None = None) -> bool:
    """Whether *then*, the build of the loader *node_id* of the dataflow
    *project_id* refused a place among the background jobs of the person
    *user_key*, waits for one: True, *say* told first what it waits for,
    when a bound its start counts in is full now (:func:`_no_place`): the
    person's own (``agent_jobs.MAX_ACTIVE_JOBS_PER_USER``, a hosted guest's
    own visitor's), or every hosted guest's together
    (``agent_jobs.MAX_ACTIVE_GUEST_JOBS``), each said in its own words.
    *then* starts once, at the first of: the end of a job this process runs
    that holds a place there (``agent_jobs.live_jobs_holding``,
    ``after_its_end``); in a start of several backend processes, a look that
    finds a place another one freed (``agent_jobs.after_a_place``); *until*
    (``time.monotonic``, :data:`PLACE_WAIT_S` from now by default); or a look
    once those waits are kept that finds a place free, as a job that ended
    meanwhile leaves one, and which, should it fail, leaves them to end the
    wait. False when a place is free now, when *until* has passed, and when
    nothing here could end the wait: the caller starts the build again, or
    says why it could not start. The first look's failure is raised, before
    *say* is told anything."""
    until = time.monotonic() + PLACE_WAIT_S if until is None else until
    room = _the_builder_of(user_key, project_id, node_id) or _the_build_of(project_id, node_id)
    refused = _no_place(user_key, project_id, room)
    if refused is None or time.monotonic() >= until:
        return False
    holding = agents_agent_jobs.live_jobs_holding(user_key, refused)
    across = agents_agent_jobs.counted_across_processes()
    if not holding and not across:
        return False
    started, guard = threading.Event(), threading.Lock()

    def _first() -> None:
        with guard:
            if started.is_set():
                return
            started.set()
        then()

    guests = refused.group == agents_agent_jobs.GUESTS
    say(_sentence(BUILT_ONCE_A_GUESTS_JOB_ENDS if guests else BUILT_ONCE_A_JOB_ENDS))
    key = _the_build_of(project_id, node_id)
    for job in holding:
        agents_agent_jobs.after_its_end(job, key, _first)
    if across:
        agents_agent_jobs.after_a_place(user_key, project_id, room, _first, until=until, stop=started)
    try:
        free = _no_place(user_key, project_id, room) is None
    except Exception:  # the waits kept end the wait all the same
        log.warning("A look for a place for the build of node %s failed; its waits stand", node_id, exc_info=True)
        free = False
    if free:
        _first()
    return True


def _the_builder_of(user_key: str, project_id: str, node_id: str) -> str | None:
    """The attachment id of the builder of the loader *node_id*, whose job
    its build starts, or None when the dataflow names none, or cannot be
    read."""
    try:
        spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
    except Exception:  # noqa: BLE001 - a dataflow that cannot be read names no builder
        return None
    builder = agents_spec_reads._node_attachment_declaring(spec, "node.content.generate", node_id, user_key=user_key)
    return str((builder or {}).get("attachmentId") or "") or None


def _no_place(user_key: str, project_id: str, room: str):
    """The refusal a start of a job of the attachment *room* of the dataflow
    *project_id* meets now for want of a place in a bound it counts in (429,
    ``agent_jobs.check_can_start``), or None when it finds one: a start
    refused for another reason, *room* running a job of its own, waits for
    no place."""
    try:
        agents_agent_jobs.check_can_start(user_key, project_id, room)
    except agents_agent_jobs.JobRefused as exc:
        return exc if exc.status == 429 else None
    return None


def _still_picked(user_key: str, project_id: str, finder: str | None, state: dict) -> bool:
    """Whether the record of the Finder *finder* still holds the pick
    *state*, resolved, as the dataflow holds it now: a pick recorded since
    carries a time of its own (``recordedAt``), or, recorded in the same
    second, picks of its own. True with no Finder named."""
    if not finder:
        return True
    try:
        spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
    except AgentServiceError:
        return False
    current = (attachments.get_attachment(spec, finder) or {}).get(agents_dataset_resolution.RECORD_KEY)
    return isinstance(current, dict) and current.get("recordedAt") == state.get("recordedAt") and (
        current.get("picks") == state.get("picks")
    ) and current.get("status") == agents_dataset_resolution.STATE_RESOLVED


#: How the plan goes on after the pick, by what left the node waiting
#: (``simulation.follow_the_sources``' ``waitedBy``): as the user was going.
_GOES_ON_WITH = {"auto": "build", "step": "step", "node": "node"}


def _node_named(user_key: str, project_id: str, node_id: str) -> str:
    """The node *node_id* by the name its header shows, whole words only, as
    the card of its candidates names it, as the dataflow is now; "the loader"
    when the dataflow no longer holds it, or cannot be read."""
    try:
        spec = dataflow_docs.read(user_key, project_id) or {}
        node = next(
            (n for n in (spec.get("dataflow") or {}).get("nodes") or []
             if isinstance(n, dict) and n.get("id") == node_id),
            None,
        )
        if node is None:
            return "the loader"
        return labels.on_a_word(agents_dataset_resolution.node_label(user_key, project_id, node), 120)
    except Exception:  # noqa: BLE001 - the answer names the loader instead
        log.warning("Could not name the node %s of a pick", node_id, exc_info=True)
        return "the loader"


def _plan_waiting(user_key: str, project_id: str, node_id: str, released: dict) -> dict:
    """What the pick's answer says when it ended a plan's wait for the node
    (*released*, an entry of ``simulation.follow_the_sources``), and how the
    plan goes on, naming the node as its header does ("The Dataflow Builder
    builds CPL branches from it."): the words the card's Recorded line ends
    with (the record's ``next``), which every tab shows after the build
    ends, so they name no run that ends with it. A Build & validate running
    now builds the loader ("The Dataflow Builder builds X from it."), and a
    running Step's next Step does, which the person presses ("The Dataflow
    Builder's next Step builds X from it."): nothing more is to start
    (``continueWith`` None, ``running`` names the run). Otherwise the plan's
    agent goes on by itself, from the tab that picked, as the user was going
    (``waitedBy``): with Build & validate (``build``) after a Build &
    validate, with one Step (``step``) after a Step, and with the plan row's
    Solve (``node``) that left the node waiting, for its ``ref``. A wait no
    record says the cause of goes on with Build & validate when it paused on
    the loader, else with the row's Solve. Nothing goes on that would be
    refused: a build or a Step while another node of the plan is solved on
    its own (``held``), and the row's Solve while its start would be
    (``rowHeld``, ``node_work.held_back``). Then the pause stands with the
    source recorded, nothing starts, and the words say which control to
    press, in the plan agent's chat, to build the node: the plan line's
    Resume while the line holds it (``resumes``), once the Solve running on
    the plan ends, else the node's row's Solve, once that Solve ends when the
    row's Solve would be refused too. The words are the agents' text
    (``messages.md``'s ``dataset.pick-*``)."""
    name = _plan_agent_name(user_key, released["coord"])
    node = _node_named(user_key, project_id, node_id)
    running = released.get("running")
    row_held = released.get("rowHeld")
    goes_on = (_GOES_ON_WITH.get(str(released.get("waitedBy") or ""))
               or ("build" if released.get("pausedOn") else "node"))
    if running:
        continue_with = None
    elif goes_on == "node":
        continue_with = None if row_held else goes_on
    else:
        continue_with = None if released.get("held") else goes_on
    if running == "step":
        reason = agent_text.message("dataset.pick-next-step-builds", name=name, node=node)
    elif continue_with == "step":
        reason = agent_text.message("dataset.pick-goes-on-by-one-step", name=name)
    elif running or continue_with:
        reason = agent_text.message("dataset.pick-builds", name=name, node=node)
    elif released.get("resumes"):
        reason = agent_text.message("dataset.pick-press-resume-after", name=name, node=node)
    elif row_held:
        reason = agent_text.message("dataset.pick-press-row-solve-after", name=name, node=node)
    else:
        reason = agent_text.message("dataset.pick-press-row-solve", name=name, node=node)
    return {
        "status": PLAN_WAITING,
        "attachmentId": released["attachmentId"],
        "nodeId": node_id,
        "ref": released.get("ref"),
        "running": running,
        "continueWith": continue_with,
        "reason": reason,
    }

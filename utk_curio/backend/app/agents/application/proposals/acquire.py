"""The Discovery Catalog acquisition proposal: a row minted as acquirable, the confirmed picks applied through the discovery service, the outcome settled.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import logging
import time
import uuid

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import dataset_resolution as agents_dataset_resolution
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.proposals import store as agents_store
from utk_curio.backend.app.agents.application.solve import simulation as agents_simulation
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.agents.domain import agent_text

log = logging.getLogger(__name__)


def _acquire_format(row: dict) -> str | None:
    """The format to download a confirmed row as, when it can be named: a
    ``direct`` row's from the content type the probe saw, JSON apart, a
    connector row's from its own ``format`` when that is one the
    Discovery Catalog accepts, else from its link's extension when the link
    names the row's resource, as a portal's coordinate minted from a link has
    it: Chicago's ``/resource/x8fc-8rcq.geojson`` downloads as GeoJSON, where
    the portal's first format is CSV.

    JSON does not say what a link's file is: a portal's metadata, which
    stands for a link to its data (``verify._refine_with``), is JSON whatever
    the file is, and many a server sends GeoJSON as JSON. Such a ``direct``
    row names no format, and its download reads one from the link's
    extension, else from the file's own name, content type and first bytes.
    But a link that answered JSON itself under another extension, as an API's
    ``/contents/trees.csv`` does, is JSON."""
    from utk_curio.backend.app.discovery.domain import formats
    from utk_curio.backend.app.discovery.domain.manifest import DISCOVERY_ACQUIRABLE_FORMATS

    checked = row.get("verification") or {}
    probed = formats.CONTENT_TYPE_FORMATS.get(formats.content_type_of(
        {"Content-Type": str(checked.get("contentType") or "")}
    ))
    if probed and row.get("resourceId") == row.get("url"):
        if probed == "json" and (checked.get("provider") or formats.link_format(row["url"]) in (None, "geojson")):
            return None
        return probed
    named = str(row.get("format") or "").strip().lower()
    if named in DISCOVERY_ACQUIRABLE_FORMATS:
        return named
    linked = formats.link_format(row.get("url")) if _link_names_its_resource(row) else None
    return linked if linked in DISCOVERY_ACQUIRABLE_FORMATS else None


def _link_names_its_resource(row: dict) -> bool:
    """Whether *row*'s link names its resource: a provider's recogniser finds
    the row's ``resourceId`` in it, as ``_LazyRoster.portal_coordinate``
    finds the dataset id a link's coordinate is minted with. A link to
    another file says nothing of the resource's format."""
    from utk_curio.backend.app.discovery.providers import RECOGNISERS

    url, resource_id = str(row.get("url") or ""), row.get("resourceId")
    return bool(url and resource_id) and any(
        provider.recognize(url) == resource_id for provider in RECOGNISERS
    )


def _picked_from(service, row: dict) -> str | None:
    """Where a downloaded row's data comes from, which the card's Recorded line
    names: its Discovery Catalog source by the name the catalog gives it, such
    as City of Chicago Data Portal; for a link downloaded as it is (Direct URL),
    the row's provider, else the link's host. None when none can be read."""
    from urllib.parse import urlparse

    source_name, direct = "", False
    try:
        manifest = service.get_manifest(row["sourceId"])
        source_name = str(getattr(manifest, "name", "") or "").strip()
        direct = getattr(getattr(manifest, "provider", None), "type", None) == "direct"
    except Exception:  # noqa: BLE001 - a source it cannot read leaves the row's own words
        source_name = ""
    if source_name and not direct:
        return source_name[:120]
    provider = str(row.get("provider") or "").strip()
    if provider:
        return provider[:120]
    return urlparse(str(row.get("url") or row.get("resourceId") or "")).hostname or None


def _acquire_confirmed_picks(rows: list[dict], roster: "_LazyRoster | None" = None) -> list[dict]:
    """Download every confirmed acquirable row through the Discovery Catalog, and record
    each as the catalog pick it becomes.

    The download is ``DiscoveryService.start_acquire``, the one the Discovery Catalog page
    uses, so the dataset carries its ``discoverySource`` and a resource the account
    already holds is not fetched again. It adds an endpoint too, which downloads
    nothing (``content.is_endpoint``). It is named as the page's Download
    names it, after the portal's own title (:func:`_portal_title`, from the
    describe *roster* asked when the row was confirmed), not after its file.
    It is not handed to a builder: the
    builder writes fetch code, and here Curio fetches. Every download shares one
    wait. One that lands inside it becomes an imported catalog pick, which the
    pick then adds to the dataflow, as it adds a Data Catalog row; one still
    running becomes a pick that is ``acquiring``, named with the process's
    store of download jobs (``jobs.START``), settled by
    ``_settle_discovery_acquisitions`` once the dataset is held, and as it
    fails (:func:`_follow_the_downloads`). Each pick keeps where its data comes
    from (:func:`_picked_from`). Returns one summary per download.
    """
    from utk_curio.backend.app.discovery.application import jobs as discovery_jobs
    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

    summaries: list[dict] = []
    running: list[tuple[int, dict, str, str | None]] = []
    service = None
    for index, row in enumerate(rows):
        if row.get("lane") != "external" or not row.get("acquirable"):
            continue
        service = service or _discovery_service()
        summary = {"name": row.get("name"), "sourceId": row["sourceId"],
                   "resourceId": row["resourceId"]}
        try:
            started = service.start_acquire(
                row["sourceId"], row["resourceId"], fmt=_acquire_format(row), title=_portal_title(row, roster),
            )
        except DiscoveryError as exc:
            _download_failed(row, str(exc))
            summaries.append({**summary, "status": "failed", "error": row["acquireError"]})
            continue
        origin = _picked_from(service, row)
        if started.get("alreadyPresent"):
            dataset_id = (started.get("dataset") or {}).get("id")
            rows[index] = agents_dataset_resolution.acquired_pick(row, dataset_id, origin=origin)
            summaries.append({**summary, "status": "acquired", "datasetId": dataset_id,
                              "alreadyPresent": True})
        else:
            running.append((index, summary, str(started.get("jobId") or ""), origin))
    deadline = time.monotonic() + _DISCOVERY_APPLY_WAIT_S
    for index, summary, job_id, origin in running:
        row = rows[index]
        outcome = _await_discovery_job(service, job_id, deadline=deadline) or {}
        status = outcome.get("status")
        dataset_id = outcome.get("datasetId") or (outcome.get("dataset") or {}).get("id")
        if status == "completed" and dataset_id:
            rows[index] = agents_dataset_resolution.acquired_pick(row, dataset_id, origin=origin)
            summaries.append({**summary, "status": "acquired", "datasetId": dataset_id})
        elif status in ("failed", "refused", "cancelled"):
            _download_failed(row, str(outcome.get("error") or f"the download was {status}"))
            summaries.append({**summary, "status": "failed", "error": row["acquireError"]})
        else:
            rows[index] = agents_dataset_resolution.acquiring_pick(
                row, job_id, origin=origin, start=discovery_jobs.START,
            )
            summaries.append({**summary, "status": "acquiring", "jobId": job_id})
    return summaries


#: Why the download of a pick failed when the process that ran it stopped
#: before its file landed: a restart ends every download in flight
#: (``discovery/application/jobs.py``).
RESTARTED = "Curio restarted before it finished"

#: The ends of a download job that land no file.
_ENDS_WITH_NO_FILE = ("failed", "refused", "cancelled")


def _why_it_ended(row: dict) -> str:
    """Why the download job of *row*, which landed no file, ended."""
    return str(row.get("error") or f"the download was {row.get('status')}")


def _follow_the_downloads(user_key: str, project_id: str, acquisitions: list[dict]) -> None:
    """Settle each pick of a download that outlasted the confirmation's wait
    once the download fails, as one that failed within it is settled: the
    Discovery Catalog tells when its job ends (``DiscoveryService.when_job_ends``),
    at once when it ended already. Called once the pick's record is written,
    so the settle finds the pick. A download that lands is settled at the
    next Solve, as before (:func:`_settle_discovery_acquisitions`)."""
    running = [a for a in acquisitions or [] if a.get("status") == "acquiring" and a.get("jobId")]
    if not running:
        return
    try:
        service = _discovery_service()
    except Exception:  # noqa: BLE001 - the next Solve settles them
        log.warning("Could not follow the downloads of dataflow %s", project_id, exc_info=True)
        return
    for summary in running:
        job_id = str(summary["jobId"])

        def _ended(row: dict, job_id: str = job_id) -> None:
            if row.get("status") in _ENDS_WITH_NO_FILE:
                _settle_downloads_that_failed(user_key, project_id, {job_id: _why_it_ended(row)})

        try:
            service.when_job_ends(job_id, _ended)
        except Exception:  # noqa: BLE001 - the next Solve settles it
            log.warning("Could not follow download job %s", job_id, exc_info=True)


def _settle_downloads_that_failed(user_key: str, project_id: str, failed: dict[str, str]) -> None:
    """Settle the picks of the dataflow whose downloads failed (*failed*: why,
    by job id, ``dataset_resolution.settle_failed_downloads``), and the plans
    that waited for them, which wait now for another pick: this settle
    starts no run, so a pause stands (``simulation.follow_the_sources``)."""
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = dataflow_docs.live(user_key, project_id)
        if fresh is None or not agents_dataset_resolution.settle_failed_downloads(fresh, failed):
            return
        agents_simulation.follow_the_sources(user_key, project_id, fresh, keeps_the_pause=True)
        dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_curio(user_key, "dataset"))


def _downloads_that_failed(project_id: str, spec: dict | None, held: dict) -> dict[str, str]:
    """Why each download a pick of *spec* waits for landed no file, by job
    id: one this process ran that ended so, and one an earlier start ran,
    which ended with the process that ran it (:data:`RESTARTED`), unless the
    dataflow's owner holds its file (*held*, by coordinate, or her store's).
    Its job's end told this process already (:func:`_follow_the_downloads`);
    this catches what that missed. A job this process does not hold, one
    swept or another account's, is left as it is."""
    from utk_curio.backend.app.discovery.application import jobs as discovery_jobs

    failed: dict[str, str] = {}
    service = None
    owners: dict | None = None
    for job_id, start, coordinate in agents_dataset_resolution.acquiring_jobs(spec):
        resource = (coordinate.get("sourceId"), coordinate.get("resourceId"))
        if resource in held:
            continue
        if start == discovery_jobs.START:
            try:
                service = service or _discovery_service()
                row = service.get_job(job_id)
            except Exception:  # noqa: BLE001 - swept, or another account's: its end was told
                continue
            if isinstance(row, dict) and row.get("status") in _ENDS_WITH_NO_FILE:
                failed[job_id] = _why_it_ended(row)
            continue
        if owners is None:
            owners = _held_by_the_owner(project_id)
        if owners is not None and resource not in owners:
            failed[job_id] = RESTARTED
    return failed


def _landed_as(spec: dict | None) -> dict:
    """The dataset each download a pick of *spec* waits for landed as, by the
    ``(sourceId, resourceId)`` of the pick, for the jobs of the request's user
    this process still holds. The same bytes are one dataset, so it can be one
    the account holds from another resource, which that resource alone finds
    (:func:`_held_discovery_resources`): a layer of ArcGIS Hub under its id
    from before, or a file another portal lists too."""
    from utk_curio.backend.app.discovery.application import jobs as discovery_jobs

    landed: dict = {}
    for job_id, start, coordinate in agents_dataset_resolution.acquiring_jobs(spec):
        if start != discovery_jobs.START:
            continue
        try:
            row = _discovery_service().get_job(job_id)
        except Exception:  # noqa: BLE001 - swept, or another account's
            continue
        if isinstance(row, dict) and row.get("status") == "completed" and row.get("datasetId"):
            landed[(coordinate.get("sourceId"), coordinate.get("resourceId"))] = str(row["datasetId"])
    return landed


def _held_by_the_owner(project_id: str) -> dict | None:
    """What the dataflow's owner holds from the Discovery Catalog, by
    ``(sourceId, resourceId)``: her pick's download lands in her store,
    whoever reads it. A hosted guest's own copy, which has no row, is its
    own: the acting user's. None when no store can be read, which fails no
    download."""
    user = agents_spec_reads._dataflow_owner(project_id) or agents_spec_reads._acting_user()
    if user is None:
        return None
    try:
        from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

        return UserDatasetRepository(user).discovery_resource_index()
    except Exception:  # noqa: BLE001 - an unreadable store fails nothing
        log.warning("Could not read what the owner of dataflow %s holds", project_id, exc_info=True)
        return None


def _download_failed(row: dict, error: str) -> None:
    """*row*, a confirmed row whose download failed, keeps why
    (``acquireError``) and claims no download any more: its other fields say
    what it is, such as a portal's page a person downloads by hand. So the
    pick is no source of its node (``dataset_resolution.record_selection``),
    no builder is told Curio downloads it, and its card in every tab offers
    no Download of it (``dataset_resolution.cards_as_held``)."""
    row["acquireError"] = error[:200]
    row.pop("acquirable", None)


def _portal_title(row: dict, roster: "_LazyRoster | None" = None) -> str | None:
    """What a confirmed row's download is titled in the Data Catalog: the
    title its portal gives the resource, which the describe that confirmed
    the row answered (``_LazyRoster.described_name``), as the Discovery
    Catalog page's Download names a portal's dataset after the row it shows,
    the portal's own, not after the remote file ("x8fc-8rcq.geojson"). None
    when no portal described it, as for a link Direct URL downloads: the
    download names itself after its file, as the page's pasted link does.
    The row's own name, which the model wrote, never titles a dataset."""
    named = roster.described_name(row.get("sourceId"), row.get("resourceId")) if roster is not None else None
    return str(named or "").strip() or None


def _add_to_the_dataflow(user, project_id: str, rows: list[dict]) -> list[tuple[dict, Exception]]:
    """Add the dataset of each of *rows*, a pick's Data Catalog rows, to the
    dataflow, as Add to project adds it (the Data Catalog's install), as
    *user*, marking each row ``installed``: the one way a picked dataset
    joins the dataflow, a Data Catalog row's (``dataset_selection._add_catalog_picks``)
    and a pick's download's, whenever it lands. Each is added on its own, so
    a dataset the Data Catalog refuses keeps none of the others out. Returns
    each row it refused, with why; empty once every one is added."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    refused: list[tuple[dict, Exception]] = []
    for row in rows:
        try:
            DatasetCatalogService(user).install_dataset(project_id, str(row["datasetId"]))
        except Exception as exc:  # noqa: BLE001 - the pick waits for its install, and says why
            log.warning("Could not add the picked dataset %s to dataflow %s", row.get("datasetId"), project_id,
                        exc_info=True)
            refused.append((row, exc))
            continue
        row["installed"] = True
    return refused


def _acquisition_outcome(acquisitions: list[dict], *,
                         once_it_lands: str = "Solve the node once it lands") -> dict | None:
    """What the confirmation says when no builder was started: a download still
    running, or one that failed. A running download's reason ends with what
    builds the loader once it lands (*once_it_lands*): nothing settles its
    landing by itself, so the user's Solve of the node, or, for a loader a
    plan waits on, the plan's Resume or the node's row's Solve
    (``dataset_selection._once_it_lands``)."""
    running = [a for a in acquisitions if a.get("status") == "acquiring"]
    failed = [a for a in acquisitions if a.get("status") == "failed"]
    if running:
        names = ", ".join(str(a.get("name") or a.get("resourceId")) for a in running)
        return {
            "status": "acquiring",
            "jobIds": [a["jobId"] for a in running],
            "reason": f"{names} is downloading into your Data Catalog; {once_it_lands}",
        }
    if failed:
        first = failed[0]
        return {
            "status": "acquire-failed",
            "reason": agents_dataset_resolution.download_failed_said(
                first.get("name") or first.get("resourceId"), first.get("error"),
            ),
        }
    return None


def _settle_discovery_acquisitions(user_key: str, project_id: str, *, keeps_the_pause: bool = False) -> None:
    """Resolve nodes whose confirmed pick has come since it was confirmed: a
    download that landed, or a dataset the dataflow holds now that a pick
    waited for the install of, however it was added (Add to project, the
    owner's Apply of an editor's request). A download that landed joins the
    dataflow first, as a pick's dataset does (:func:`_add_to_the_dataflow`),
    before the spec lock, which the add's own write takes. A download that
    ended with no file is settled as one that failed within the pick's wait
    (:func:`_downloads_that_failed`): the node waits for another pick.

    Called at the entry of a Solve, Solve this node and each validation of a
    plan's node (Build & validate, Resume, a row's Solve), while the request's
    user can read the datasets domain (a detached job cannot); an install
    needs only the dataflow. Reads the spec first, so a project with nothing
    to settle costs one read. A plan that waited for such a node goes on with
    it (``simulation.follow_the_sources``): a running Build & validate builds
    it, or the next one does. So does a node whose Dataset Finder found no
    usable source, once the dataflow holds a dataset it did not hold then,
    however it was added (``dataset_resolution.search_ended``).
    *keeps_the_pause*: this settle starts no run, as the owner's Apply's, so
    a pause that waited for such a node stands, and its Resume builds it.
    """

    spec = projects_storage.read_spec(user_key, project_id)
    downloading = agents_dataset_resolution.has_acquiring_picks(spec)
    awaited = agents_dataset_resolution.installs_awaited(spec)
    searching = any(
        agents_dataset_resolution.source_wait(record.get(agents_dataset_resolution.RECORD_KEY))
        == agents_dataset_resolution.WAITS_FOR_SEARCH
        for record in attachments.list_attachments(spec or {})
    )
    # What the dataflow lists (``dataset_resolution.listed_of``): while it has
    # editors, her own record, so that a ref an editor's tab wrote into its
    # doc settles no pick and ends no search.
    listed = agents_dataset_resolution.listed_of(user_key, project_id, spec) if awaited or searching else set()
    if not downloading and not awaited & listed:
        if agents_dataset_resolution.searches_ended(spec, listed):
            agents_simulation.follow_ended_searches(user_key, project_id, keeps_the_pause=keeps_the_pause)
        return
    held = {**_landed_as(spec), **_held_discovery_resources(project_id)} if downloading else {}
    landed = _landed_downloads(spec, held)
    refused = _add_to_the_dataflow(agents_spec_reads._acting_user(), project_id, landed) if landed else []
    # A download that landed no file, and one an earlier start ran, which a
    # restart ended: settled as one that failed within the pick's wait.
    failed = _downloads_that_failed(project_id, spec, held) if downloading else {}
    told: list[tuple[str, list]] = []
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = dataflow_docs.live(user_key, project_id)
        if fresh is None:
            return
        # The picks whose download this settle lands, decided on the dataflow
        # as it is now: a settle that ran meanwhile landed its own, and said so.
        landed_here = agents_dataset_resolution.settle_acquisitions(fresh, held) if held else []
        _say_which_joined(fresh, {row["datasetId"] for row in landed if row.get("installed")})
        told = _say_it_could_not_join(fresh, refused, landed_here=landed_here)
        listed = agents_dataset_resolution.listed_of(user_key, project_id, fresh)
        failed_here = agents_dataset_resolution.settle_failed_downloads(fresh, failed) if failed else []
        changed = landed_here + failed_here + agents_dataset_resolution.settle_installs(fresh, listed)
        moved = (agents_simulation.follow_the_sources(user_key, project_id, fresh, keeps_the_pause=keeps_the_pause,
                                                      listed=listed)
                 if changed or agents_dataset_resolution.searches_ended(fresh, listed) else [])
        if changed or told or moved:
            dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_curio(user_key, "dataset"))
    for said, chats in told:
        _tell_the_chats(user_key, project_id, said, chats)


def _landed_downloads(spec: dict | None, held: dict) -> list[dict]:
    """A Data Catalog row for each dataset a pick's download landed as, which
    the account holds now (*held*, by its Discovery coordinate) and the
    dataflow of *spec* does not: what joins the dataflow."""
    in_the_dataflow = agents_dataset_resolution.held_datasets(spec)
    rows: list[dict] = []
    for record in attachments.list_attachments(spec or {}):
        state = record.get(agents_dataset_resolution.RECORD_KEY)
        for pick in (state.get("picks") or []) if isinstance(state, dict) else []:
            if not isinstance(pick, dict) or not pick.get("acquiring"):
                continue
            coordinate = pick.get("discoverySource") or {}
            dataset_id = held.get((coordinate.get("sourceId"), coordinate.get("resourceId")))
            if dataset_id and str(dataset_id) not in in_the_dataflow | {row["datasetId"] for row in rows}:
                rows.append({"lane": "catalog", "datasetId": str(dataset_id), "name": pick.get("name")})
    return rows


def _say_which_joined(spec: dict, joined: set) -> None:
    """Each landed download's pick whose dataset joined the dataflow
    (*joined*) says so (``installed``), as a pick's add does."""
    for record in attachments.list_attachments(spec) if joined else []:
        state = record.get(agents_dataset_resolution.RECORD_KEY)
        for pick in (state.get("picks") or []) if isinstance(state, dict) else []:
            if isinstance(pick, dict) and pick.get("imported") and str(pick.get("datasetId") or "") in joined:
                pick["installed"] = True


def _say_it_could_not_join(spec: dict, refused: list[tuple[dict, Exception]], *,
                           landed_here: list) -> list[tuple[str, list[tuple[str, str]]]]:
    """Each pick whose download landed as the dataset of a row the Data
    Catalog would not add to the dataflow (*refused*, each row with why)
    says so where what comes of it shows (``next``), in Curio's words first,
    so the name keeps its case; a pick two of whose downloads were refused
    says both. The dataset is the account's, so its loader still reads it.
    Only the Dataset Finders whose download this settle landed say it
    (*landed_here*, ``dataset_resolution.settle_acquisitions``' answer under
    the spec lock), and none once the dataflow holds the dataset: a settle
    that ran meanwhile landed it and said what came of it, and another pick
    of the dataset says its own. Returns, for each refusal a pick says, the
    sentence and the chats that say it in a turn, as they said the pick
    (:func:`_tell_the_chats`): each such pick's Finder's, and every chat that
    asked for its card, by attachment and session."""
    told: list[tuple[str, list[tuple[str, str]]]] = []
    said_on: set[str] = set()
    for row, exc in refused:
        if str(row["datasetId"]) in agents_dataset_resolution.held_datasets(spec):
            continue
        name = row.get("name") or row["datasetId"]
        said = f"The downloaded dataset {name} could not be added to the dataflow: {str(exc)[:200].rstrip('.')}."
        finders: list[str] = []
        chats: list[tuple[str, str]] = []
        for record in attachments.list_attachments(spec):
            state = record.get(agents_dataset_resolution.RECORD_KEY)
            picks = state.get("picks") if isinstance(state, dict) else None
            finder = str(record.get("attachmentId") or "")
            if finder not in landed_here or not any(
                isinstance(pick, dict) and str(pick.get("datasetId") or "") == row["datasetId"] for pick in picks or []
            ):
                continue
            state["next"] = f"{state.get('next') or ''} {said}".strip() if finder in said_on else said
            said_on.add(finder)
            finders.append(finder)
            record["revision"] = int(record.get("revision", 1)) + 1
            for chat in [finder, *agents_dataset_resolution.askers_of(state)]:
                session = (attachments.get_attachment(spec, chat) or {}).get("sessionId")
                if chat and isinstance(session, str) and (chat, session) not in chats:
                    chats.append((chat, session))
        if finders:
            told.append((said, chats))
    return told


def _tell_the_chats(user_key: str, project_id: str, said: str, chats: list[tuple[str, str]]) -> None:
    """Each of *chats* (attachment, session) says *said* in an agent turn,
    as a pick's chats say what comes of it: once a download lands, its add
    to the dataflow is what comes of the pick. A chat that cannot be
    written is logged; the record's ``next`` says it all the same."""
    for chat, session in chats:
        try:
            sessions.append_turns(user_key, project_id, session, chat, [sessions.make_turn("agent", said)])
        except Exception:  # noqa: BLE001 - the record says it either way
            log.warning("Could not say in %s that a download could not join the dataflow", chat, exc_info=True)


def _held_discovery_resources(project_id: str) -> dict:
    """What the acting user's store holds from the Discovery Catalog, by
    ``(sourceId, resourceId)``; empty with no request's user, or a store that
    cannot be read."""
    user = agents_spec_reads._acting_user()
    if user is None:
        return {}
    try:
        from utk_curio.backend.app.datasets.repositories.user_store import (
            UserDatasetRepository,
        )

        return UserDatasetRepository(user).discovery_resource_index()
    except Exception:  # noqa: BLE001 - an unreadable store settles nothing
        log.warning("Could not read the held Discovery Catalog datasets for project %s",
                    project_id, exc_info=True)
        return {}


def _discovery_service(*, store_reads=None):
    """The Discovery Catalog of the request's account (*store_reads* as
    :func:`_discovery_service_for` takes it)."""
    from flask import g

    return _discovery_service_for(getattr(g, "user", None), store_reads=store_reads)


def _discovery_service_for(user, *, store_reads=None):
    """The Discovery Catalog of *user*: the request's account, or the person
    a job's thread runs for, which holds no request (a Solve's
    ``acting_user``). A portal's rate limit and token are that account's. Its
    reads of what the account holds are made under *store_reads* when given:
    the lock a Solve batch's threads take around such reads
    (``SolveBatch.dataset_lookups``)."""
    from utk_curio.backend.app.discovery.service import DiscoveryService
    from utk_curio.backend.app.projects.services import _user_dir_key

    return DiscoveryService(
        _user_dir_key(user) if user is not None else None, user=user, store_reads=store_reads,
    )


def _why_not_offered(manifest, resource_id: str) -> str | None:
    """Why no agent proposes to add *resource_id* of the source *manifest*
    describes, in the words the model reads, or None when one may: a source
    with no download, a storage or a model source, or a service's resource
    whose add requires an answer of a person (``offered_to_agents``), which is
    given on the source's own page. An id the service does not declare is the
    describe's to refuse, unless the service has nothing to offer."""
    if not manifest.capabilities.download:
        return agent_text.message("acquire.source-offers-no-downloads", name=manifest.name)
    if manifest.is_storage:
        return agent_text.message("acquire.storage-source-not-offered", name=manifest.name)
    if manifest.is_model:
        return agent_text.message("acquire.model-source-not-datasets", name=manifest.name)
    declared = resource_id if manifest.is_service and manifest.resource(resource_id) is not None else None
    if manifest.is_service and not manifest.offered_to_agents(declared):
        return agent_text.message("acquire.service-source-not-offered", name=manifest.name)
    return None


def _mint_discovery_acquire(
    user_key: str, project_id: str, loop_ctx: dict, req: dict
) -> tuple[str, str, dict | None]:
    """Propose downloading ONE portal resource into the Data Catalog, or
    adding ONE endpoint to it, which downloads nothing and so proposes no
    format.

    **Grounded in a real describe() call**, the way ``_mint_dataset_install`` is
    grounded in ``_resolve_catalog_dataset``: the card shows the portal's own
    name, format and size, not the model's claim about them. A model that
    invented a resource id produces a refusal here rather than a proposal the
    user approves on the strength of a fabricated description.

    Every refusal is honest chat instead of a dead proposal (docs/06
    idempotence), and each names what to do about it.
    """
    from utk_curio.backend.app.common.egress_policy import EgressRefused
    from utk_curio.backend.app.discovery.domain.errors import (
        CredentialRequired,
        DiscoveryError,
    )

    params = req.get("params") or {}
    source_id = str(params.get("sourceId") or "").strip()
    resource_id = str(params.get("resourceId") or "").strip()
    fmt = str(params.get("format") or "").strip().lower() or None
    if not source_id or not resource_id:
        return "refused", agent_text.message("acquire.source-and-resource-required"), None

    service = _discovery_service()
    try:
        manifest = service.get_manifest(source_id)
    except DiscoveryError:
        known = [
            row.get("dirName")
            for row in (service.list_catalog().get("sources") or [])
        ]
        return (
            "refused",
            agent_text.message(
                "acquire.unknown-source", source_id=repr(source_id), known=', '.join(str(k) for k in known) or 'none',
            ),
            None,
        )
    refusal = _why_not_offered(manifest, resource_id)
    if refusal is not None:
        return "refused", refusal, None
    if manifest.is_service:
        # What it lands as is the manifest's to say, not the model's.
        fmt = None

    held = service._acquire.already_held(manifest, resource_id, fmt)
    if held is not None:
        return (
            "refused",
            agent_text.message("acquire.already-held", title=repr(held.get('title'))),
            None,
        )

    try:
        detail = service.describe_resource(source_id, resource_id)
    except CredentialRequired as exc:
        help_url = manifest.auth.help_url
        return (
            "refused",
            agent_text.message(
                "acquire.credential-required", exc=exc, secret_id=manifest.auth.secret_id,
                help=f' ({help_url})' if help_url else '',
            ),
            None,
        )
    except (DiscoveryError, EgressRefused) as exc:
        # A host the egress policy refuses is a source that could not
        # describe the resource: its words name the host and the reason.
        return "refused", agent_text.message(
            "acquire.describe-failed", name=manifest.name, resource_id=repr(resource_id), exc=exc,
        ), None
    if detail.get("unavailableReason"):
        # Described, with no download of its own, as an ArcGIS Hub service of
        # several layers is: its reason says how to list what does download.
        return "refused", agent_text.message(
            "acquire.no-download", name=manifest.name, resource_id=repr(resource_id),
            reason=detail["unavailableReason"],
        ), None

    offered = [str(f) for f in (detail.get("formats") or [])]
    if fmt and fmt not in offered:
        return (
            "refused",
            agent_text.message(
                "acquire.format-not-offered", fmt=repr(fmt),
                offered=', '.join(offered) or agent_text.message("acquire.format-not-offered-none"),
            ),
            None,
        )

    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None

    name = str(detail.get("name") or resource_id)
    # What an endpoint's request answers with, and where it lies; empty for
    # what is downloaded.
    endpoint = content.endpoint_fields(detail)
    chosen = None if endpoint else fmt or (offered[0] if offered else None)
    proposal_id = uuid.uuid4().hex
    summary = f"Add endpoint · {name}" if endpoint else f"Download dataset · {name}"
    preview_bits = [name, manifest.name]
    if endpoint:
        preview_bits.append("Adding it downloads nothing")
    elif chosen:
        preview_bits.append(chosen.upper())
    part = content.make_proposal_part(
        proposal_id=proposal_id,
        tool="discovery.acquire",
        summary=summary,
        preview=" · ".join(preview_bits),
        pins={"sourceId": manifest.dir_name, "resourceId": resource_id,
              # What tells the card an endpoint from a download.
              **({"returns": endpoint["returns"]} if endpoint else {"format": chosen})},
    )
    agents_store._store_proposal(
        user_key,
        project_id,
        spec,
        loop_ctx,
        {
            "proposalId": proposal_id,
            "tool": "discovery.acquire",
            "sourceId": manifest.dir_name,
            "sourceName": manifest.name,
            "resourceId": resource_id,
            "format": chosen,
            **endpoint,
            "datasetName": name,
            "summary": summary,
            "status": "pending",
        },
        part,
    )
    return (
        "proposed",
        agent_text.message(
            "acquire.proposed-endpoint", proposal_id=proposal_id, name=repr(name), source=manifest.name,
        ) if endpoint else agent_text.message(
            "acquire.proposed", proposal_id=proposal_id, name=repr(name), source=manifest.name,
        ),
        part,
    )


def _apply_discovery_acquire(
    user_key: str,
    project_id: str,
    attachment_id: str,
    proposal_id: str,
    spec: dict,
    proposal: dict,
    session_id: object,
) -> dict:
    """The ONLY path that downloads, or adds an endpoint, which downloads
    nothing. Never the model loop.

    Re-resolves the source first: one removed between mint and apply is the
    drift analogue ``_apply_dataset_install`` handles the same way, 409 +
    ``stale``, rather than a confusing failure at the portal.

    Waits briefly on the job so the common case - a small file from a
    responsive portal - answers with the dataset. A slow one hands back the
    job id and says so, which is honest either way and is one code path rather
    than two. The proposal is applied either way (:func:`_proposal_applied`),
    but for a job that ends with nothing, which marks it ``stale`` with why,
    within the wait or after it (:func:`_follow_the_applied`).
    """
    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

    source_id = proposal.get("sourceId", "")
    resource_id = proposal.get("resourceId", "")
    service = _discovery_service()
    try:
        service.get_manifest(source_id)
    except DiscoveryError as exc:
        raise agents_store._mark_stale(
            user_key, project_id, proposal_id, spec, proposal, session_id,
            f"that Discovery Catalog source is no longer available ({exc}) - ask the "
            "agent to search again",
        )
    try:
        started = service.start_acquire(
            source_id, resource_id, fmt=proposal.get("format") or None
        )
    except DiscoveryError as exc:
        raise agents_store._mark_stale(
            user_key, project_id, proposal_id, spec, proposal, session_id, str(exc)
        )

    job_id, outcome = None, started
    if not started.get("alreadyPresent"):
        job_id = started.get("jobId")
        outcome = _await_discovery_job(service, job_id) or {}
        if outcome.get("status") in _ENDS_WITH_NO_FILE:
            raise agents_store._mark_stale(
                user_key, project_id, proposal_id, spec, proposal, session_id,
                outcome.get("error") or "that download did not finish",
            )
    dataset_id = (outcome.get("dataset") or {}).get("id")
    applied = _proposal_applied(
        user_key, project_id, attachment_id, proposal_id, proposal, session_id, dataset_id=dataset_id, job_id=job_id,
    )
    if job_id and not dataset_id:
        _follow_the_applied(service, user_key, project_id, attachment_id, proposal_id, proposal, job_id)
    return applied


def _follow_the_applied(
    service, user_key: str, project_id: str, attachment_id: str, proposal_id: str, proposal: dict, job_id: str,
) -> None:
    """Settle the proposal *proposal_id*, applied while its job *job_id* still
    ran, if the job ends with nothing, as one whose job ended so within the
    Apply's wait is settled: it is ``stale``, and a turn of its chat says why.
    The Discovery Catalog tells when the job ends
    (``DiscoveryService.when_job_ends``), at once when it ended already, so
    this is called once the proposal is written as applied. A job that brings
    its dataset changes nothing here: the chat said it was on its way."""

    def _ended(row: dict) -> None:
        if row.get("status") not in _ENDS_WITH_NO_FILE:
            return
        with projects_storage.spec_write_lock(user_key, project_id):
            fresh = dataflow_docs.live(user_key, project_id)
            record = attachments.get_attachment(fresh, attachment_id) if fresh is not None else None
            if record is None:
                return  # the agent left the dataflow, and its chat with it
            kept = attachments.find_proposal(fresh, attachment_id, proposal_id)
            if kept is not None:
                kept["status"] = "stale"
                dataflow_docs.write(user_key, project_id, fresh, dataflow_docs.by_curio(user_key, "dataset"))
            session_id = record.get("sessionId")
        if not isinstance(session_id, str):
            return
        sessions.update_proposal_status(user_key, project_id, session_id, proposal_id, "stale")
        said = agents_dataset_resolution.sentence(agents_dataset_resolution.download_failed_said(
            proposal.get("datasetName") or proposal.get("resourceId"), _why_it_ended(row),
        ))
        sessions.append_turns(user_key, project_id, session_id, attachment_id, [sessions.make_turn("agent", said)])

    service.when_job_ends(job_id, _ended)


def _proposal_applied(
    user_key: str,
    project_id: str,
    attachment_id: str,
    proposal_id: str,
    proposal: dict,
    session_id: object,
    *,
    dataset_id: str | None,
    job_id: str | None,
) -> dict:
    """The proposal *proposal_id*, applied, as the Apply of every other
    install leaves its own (``apply.py``): its card reads Applied and offers
    no Apply any more, and a turn of its chat says what came of it. The
    dataset *dataset_id* is in the Data Catalog, or, with none yet, the job
    *job_id* is bringing it there.

    The dataflow may have changed while the job was waited for, so it is read
    again, and written under the spec lock."""
    with projects_storage.spec_write_lock(user_key, project_id):
        spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
        proposal = attachments.find_proposal(spec, attachment_id, proposal_id) or proposal
        proposal["status"] = "applied"
        dataflow_docs.write(
            user_key, project_id, spec, agents_spec_reads._agent_actor(user_key, spec, attachment_id, "apply"),
        )
    name = str(proposal.get("datasetName") or proposal.get("resourceId"))
    if dataset_id:
        title = "Applied: in your Data Catalog"
        said = agent_text.message("acquire.applied", name=name)
    else:
        title = "Applied: on its way to your Data Catalog"
        said = agent_text.message("acquire.applied-on-its-way", name=name)
    agents_store._log_applied_turn(
        user_key, project_id, session_id, attachment_id, proposal_id, said, title,
        [name, *([dataset_id] if dataset_id else []), f"proposal {proposal_id[:8]}"],
    )
    return {
        "attachmentId": attachment_id,
        "proposalId": proposal_id,
        "status": "applied",
        "mutationApplied": True,
        "datasetId": dataset_id,
        "jobId": job_id,
    }


#: How long the apply endpoint waits before handing the job back. Long enough
#: for a small file from a responsive portal, short enough not to hold a
#: request open on a large one.
_DISCOVERY_APPLY_WAIT_S = 20


def _await_discovery_job(service, job_id: str | None, *, deadline: float | None = None) -> dict | None:
    """The row of the job *job_id* once it ended, or None when it still runs
    at the *deadline*. It is read once even past it: the picks of one
    confirmation share a deadline, and what landed while another pick's
    download used it up is here, not on its way."""
    if not job_id:
        return None
    if deadline is None:
        deadline = time.monotonic() + _DISCOVERY_APPLY_WAIT_S
    while True:
        row = service.get_job(job_id)
        if row.get("status") in ("completed", *_ENDS_WITH_NO_FILE):
            return row
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.1)


def _mint_row_acquirable(row: dict, roster: "_LazyRoster", budget=None) -> None:
    """Whether Curio can download this row into the Data Catalog: the one answer.

    The model may name a source; it may not claim the source can be acted on,
    so a model-supplied ``acquirable`` never survives, nor do the fields that
    say a row is an endpoint (``content.ENDPOINT_FIELDS``), which are its
    source's. The answer reads the roster, the source and the probe, never
    the run's grants: a person confirming the row uses the download route,
    which needs only their sign-in, and an agent's own ``discovery.acquire``
    proposal is checked against its grant where it is minted.

    - A connector source (anything but ``direct``) is acquirable when the
      roster has it, it downloads, and it describes the resource: the
      Discovery Catalog confirms the resource id, as for a
      ``discovery.acquire`` proposal, spending one call of *budget*, the
      run's web budget, when one is given. The connector knows how to fetch
      the resource, so the probe of a landing page does not decide it. Once
      the budget is spent the source is not asked: the row keeps its
      coordinate, unconfirmed, and is not acquirable (:func:`_unconfirmed`),
      as it does when the source gave no answer (:func:`_source_describes`:
      a rate limit, a portal not reached or answering 408, 429 or a 5xx).
      A service declares its resources, so confirming one asks no one and
      costs no call, and one whose add requires an answer of a person is not
      acquirable here (``offered_to_agents``).
    - A ``direct`` source downloads the URL itself, so the probe decides: an
      https URL the probe read as data, whose content type maps to a format the
      source accepts or which is a zip or a gzip the download unpacks, and
      whose ``resourceId`` is that same URL, so what is downloaded is what was
      probed. A link whose probe could not be made now (``notMadeNow``), a
      verdict of this process rather than of the link, is probed once more
      here, spending *budget*, but for its page check, which has an
      allowance of its own (``verify._PAGE_PROBE_CALLS``), and the row's
      access is minted again from that probe (:func:`_probed_again`).

    A row with a plain link and no coordinate gets one minted here, after
    parsing, so it is never model-supplied and never meets the parser's length
    cap: first its portal's, when the link is on a portal of the roster,
    names a dataset id its provider takes and asks for nothing more of it (no
    query; ``_LazyRoster.portal_coordinate``), which Curio downloads whole
    through the portal's own export; then a ``direct`` one, which downloads
    the link as it is, tried when the portal refused its coordinate. A
    coordinate, minted or the model's, stays only when the row qualifies or
    the source did not answer for it (not asked, or no answer), so one the
    source refused never reaches a download, a builder or a file's
    provenance. A portal's coordinate left unconfirmed, by the spent web
    budget or a portal that gave no answer, stays, as a copied one does, and
    the pick asks the portal with a budget of its own, rather than the link
    alone, which can answer less than the export (a Socrata link with no
    ``$limit`` answers its first 1,000 rows). A downloadable row offers that
    and nothing else, so it carries no portal steps.
    """
    for key in ("acquirable", *content.ENDPOINT_FIELDS):
        row.pop(key, None)
    url = str(row.get("url") or "")
    if (row.get("sourceId") and row.get("resourceId")) or not url.startswith("https://"):
        _keep_if_acquirable(row, roster, budget)
        return
    direct = roster.direct()
    for coordinate in (roster.portal_coordinate(url), (direct, url) if direct else None):
        if coordinate is None:
            continue
        row["sourceId"], row["resourceId"] = coordinate
        if _keep_if_acquirable(row, roster, budget) is not False:
            return


def _keep_if_acquirable(row: dict, roster: "_LazyRoster", budget=None) -> bool | None:
    """Mark *row* acquirable, and as an endpoint's when it is one, or take its
    coordinate off when its source refused it; a coordinate its source did not
    answer for (not asked, or no answer) stays. Returns :func:`_acquirable`'s
    verdict."""
    verdict = _acquirable(row, roster, budget)
    if verdict:
        row["acquirable"] = True
        row.pop("downloadSteps", None)
        endpoint = content.endpoint_fields(roster.declared(row.get("sourceId"), row.get("resourceId")))
        if endpoint:
            # Nothing of it downloads, so no format the model wrote holds.
            row.pop("format", None)
            row.update(endpoint)
    elif verdict is not None:
        row.pop("sourceId", None)
        row.pop("resourceId", None)
    return verdict


def _unconfirmed(rows: list) -> int:
    """How many of *rows* keep a Discovery coordinate the source did not
    confirm, not asked, the run's web budget being spent, or giving no answer
    (:func:`_source_describes`): after :func:`_mint_row_acquirable`, every
    row with a coordinate that is not acquirable."""
    return sum(
        1 for row in rows or []
        if isinstance(row, dict) and row.get("sourceId") and row.get("resourceId")
        and not row.get("acquirable")
    )


def _source_describes(dir_name: str, resource_id: str, asker=None, lookups=None) -> dict | bool | None:
    """Whether the Discovery Catalog describes *resource_id* of the source
    *dir_name*: the call a ``discovery.acquire`` proposal is grounded in,
    asked as *asker* when given, the person a Solve's thread runs for, else
    as the request's account. A describe asked as no one would share one rate
    limit per portal with every other and send no token. Its read of what
    that account holds of the resource is made under *lookups* when given,
    the Solve batch's lock on such reads (``SolveBatch.dataset_lookups``).
    A yes is what the source described, the resource's own ``name`` among
    it, which titles its download (:func:`_portal_title`).

    A describe that fails is a no, but one that got no answer is None
    (the failure's ``unanswered``: Curio's rate limit for the account refused
    it, or the portal could not be reached or answered 408, 429 or a 5xx):
    the resource is unconfirmed, as when the run's web budget is spent, and
    confirming its row asks the source again. A portal that answered, a 404
    for an id it does not have among other answers, answered no. So did a
    source that describes the resource but has no download of it
    (``unavailableReason``, such as an ArcGIS Hub item that is no layer)."""
    try:
        service = (_discovery_service_for(asker, store_reads=lookups) if asker is not None
                   else _discovery_service(store_reads=lookups))
        described = service.describe_resource(dir_name, resource_id)
    except Exception as exc:  # noqa: BLE001 - an unconfirmed resource is not offered, never a run error
        if getattr(exc, "unanswered", False):
            log.info("%s gave no answer for %s (%s): the row keeps its coordinate, unconfirmed",
                     dir_name, resource_id, exc)
            return None
        log.info("%s did not describe %s (%s): the row is not offered for download",
                 dir_name, resource_id, exc)
        return False
    if isinstance(described, dict) and described.get("acquirable") is False:
        log.info("%s has no download of %s (%s): the row is not offered for download",
                 dir_name, resource_id, described.get("unavailableReason"))
        return False
    return described if isinstance(described, dict) and described else True


def _probed_again(row: dict, url: str, budget=None) -> None:
    """Probe *row*'s link *url* once more when its last probe could not be
    made now (``notMadeNow``: this process was out of open files or memory,
    or a socket it held was no longer connected), spending *budget*, the
    run's web budget, when one is given; then mint what can be done with the
    row again from this probe, as ``mint._mint_row_access`` mints it: its
    ``verification``, ``access`` and ``accessWhy``, and a manual download's
    ``downloadSteps``. A probe that cannot be made now again leaves its
    access unknown, and so does a *budget* with no call left, with which the
    link is not probed again and the row stays as its probe left it. Given
    a *budget*, the probe's check of the link's page, for a link a provider
    family recognizes that is not the family's own data or metadata
    endpoint, has an allowance of its own (``verify._PAGE_PROBE_CALLS``,
    given by ``verify._refine_with``), not the run's allowance for its rows'
    pages (``budgets.RUN_PAGE_PROBE_CALLS``)."""
    verification = row.get("verification")
    if not (isinstance(verification, dict) and verification.get("notMadeNow")):
        return
    if budget is not None and budget.exhausted:
        return
    outcome = verify.verify_external_source(url, budget=budget)
    verdict = verify.classify_access(outcome, url)
    row["verification"], row["access"], row["accessWhy"] = outcome, verdict["access"], verdict["why"]
    if verdict["access"] == verify.ACCESS_MANUAL:
        steps = verify.download_steps(row, outcome)
        if steps:
            row["downloadSteps"] = steps


def _acquirable(row: dict, roster: "_LazyRoster", budget=None) -> bool | None:
    """Whether Curio can download *row*, or add the endpoint it names: True or
    False, or None for a connector row whose source did not answer for it:
    not asked, the budget being spent, or giving no answer
    (:func:`_source_describes`). A Direct URL row whose link's probe could
    not be made now is probed once more first (:func:`_probed_again`)."""
    source = roster.get(row.get("sourceId")) if row.get("resourceId") else None
    kind = (source or {}).get("kind")
    # A storage source (a folder, a bucket, a dataset repository) is added from
    # the Discovery Catalog page, and so is a service's resource whose add
    # requires an answer of a person, such as an area (``offered_to_agents``).
    # A model source holds no dataset.
    if kind in ("storage", "model"):
        return False
    if kind == "service":
        if not (roster.declared(row["sourceId"], row["resourceId"]) or {}).get("offeredToAgents"):
            return False
        # It declares what it holds: its describe asks no one.
        budget = None
    capabilities = (source or {}).get("capabilities") or {}
    if not capabilities.get("download"):
        return False
    if source.get("provider") != "direct":
        return roster.describes(row["sourceId"], row["resourceId"], _source_describes, budget=budget)
    url = str(row.get("url") or "")
    if not url.startswith("https://") or row.get("resourceId") != url:
        return False
    _probed_again(row, url, budget)
    if row.get("access") != verify.ACCESS_FETCHABLE:
        return False
    from utk_curio.backend.app.discovery.domain import formats

    raw_type = str((row.get("verification") or {}).get("contentType") or "")
    # A zip or a gzip is unpacked on the way in, so what it holds is decided
    # once it arrives, against the same formats.
    if verify.is_unpacked_archive(raw_type, (row.get("verification") or {}).get("finalUrl") or url):
        return True
    content_type = formats.content_type_of({"Content-Type": raw_type})
    return formats.CONTENT_TYPE_FORMATS.get(content_type) in (capabilities.get("formats") or ())

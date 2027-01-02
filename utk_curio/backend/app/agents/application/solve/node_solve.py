"""Per-node Solve: the stream and its events.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextlib
import threading
import time
import uuid
from collections.abc import Mapping

from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import catalog as agents_catalog
from utk_curio.backend.app.agents.application import dataset_resolution as agents_dataset_resolution
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import lifecycle as agents_lifecycle
from utk_curio.backend.app.agents.application import loader_datasets as agents_loader_datasets
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.proposals import acquire as agents_acquire
from utk_curio.backend.app.agents.application.solve import node_work as agents_node_work
from utk_curio.backend.app.agents.application.solve import rounds as agents_rounds
from utk_curio.backend.app.agents.application.solve import session as agents_session
from utk_curio.backend.app.agents.application.solve import simulation as agents_simulation
from utk_curio.backend.app.agents.application.solve import validate as agents_validate
from utk_curio.backend.app.agents.application.turns import delegates as agents_delegates
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.application.turns import policy as agents_policy
from utk_curio.backend.app.agents.application.turns import roster as agents_roster
from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import widget_grammar
from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.execution import workflow_spec
from utk_curio.backend.app.collaboration import agent_peers
from utk_curio.backend.app.collaboration import dataflow_docs, owner_guard


def solve_label(node: dict, *, templates: Mapping[str, str]) -> str:
    """What a Solve's turns call *node*: the name its header on the canvas
    shows, its title whole or else its template's label from *templates*
    (``labels.node_label``)."""
    return labels.node_label(node, templates=templates)


def solve_node_stream(
    user_key: str,
    project_id: str,
    attachment_id: str,
    config: ProviderConfig,
    *,
    node_id: str,
    exec_fn=None,
):
    """dev/115 (DEC-073, Amendment A2): the per-node Solve — the user's
    explicit ask to run, fix, and re-run ONE node's code from the node's own
    agent (any attachment whose manifest resolves ``node.content.generate``).

    Round 0 executes the node's CURRENT content as-is; corrections run the
    shared loop. Corrected code that passed lands in a node that already had
    content as the agent's change, through ``node.content.write`` and its
    checks, with its Undo; an EMPTY node is written directly on PASS;
    exhaustion writes nothing and says so; a sandbox outage says "not
    verified". Detached like the batch: the request subscribes.

    Eager validation (404/409 stay JSON); the generator yields
    ``solve_node_started``, the loop's ``generation_round`` /
    ``node_executed`` / ``round_verdict``, a ``change`` when corrected code
    lands, and ``done {verdict, rounds, attempts, unchanged?, written?,
    changeId?, changeAttachmentId?, sourceWait?}``. It does not start while
    a build or a Solve of the whole plan runs on a plan that holds the node,
    or while a plan row's Solve runs on it (409, ``node_work``): it claims its
    job, then checks again, and takes the job back when one of them started
    since its first check (``node_work.claimed``).
    """
    # Only the process that owns the dataflow runs its Solves, refused before
    # anything is read or repaired.
    owner_guard.refuse(project_id, what="a Solve")
    spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
    record = agents_spec_reads._record_or_404(spec, attachment_id)
    # DEC-080 (dev/126): as the batch — the per-node Solve resolves the same
    # required delegates.
    if agents_lifecycle._repair_required_closure(
        user_key, project_id, record.get("coord", ""), attachment_id=attachment_id
    ):
        spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
        record = agents_spec_reads._record_or_404(spec, attachment_id)
    if not isinstance(node_id, str) or not node_id:
        raise AgentServiceError("a nodeId is required", 422)
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None:
        raise AgentServiceError(f"node {node_id!r} not found in the saved spec", 404)
    # Work on the node holds this Solve back (``node_work``): a build or a
    # Solve of the whole plan of a plan that holds the node would build it
    # beside this one, and so would a row's Solve of it.
    held = agents_node_work.held_back(agents_node_work.NODE, user_key, project_id, spec, attachment_id, node_id)
    if held is not None:
        raise AgentServiceError(held, 409)
    manifest = agents_catalog._resolve_definition(user_key, record.get("coord", ""))
    resolution = delegation.resolve(
        user_key, project_id, manifest, "node.content.generate"
    ) if manifest is not None else delegation.Resolution("unresolvable")
    if resolution.outcome != "ok":
        raise AgentServiceError(agents_rounds._no_content_agent(resolution), 409)
    templates = agents_roster._roster_templates(user_key, project_id)
    agents_session._check_delegate_llms(
        user_key, project_id, manifest, config, agents_session._delegate_capabilities([node], templates),
    )
    try:
        agent_jobs.check_can_start(user_key, project_id, attachment_id)
    except agent_jobs.JobRefused as exc:
        raise AgentServiceError(str(exc), exc.status)
    execution_id = uuid.uuid4().hex
    # Request-context pieces, resolved before the job thread starts. A
    # dataset's path and a collection are looked up when a round's code reads
    # them, as the acting user (``grounding._session_dataset_paths``,
    # ``_session_collections``): on a pip install a lookup downloads a shipped
    # dataset the pip package leaves out, and one of a collection mounts its
    # bucket.
    agents_acquire._settle_discovery_acquisitions(user_key, project_id)
    base = agents_grounding._solve_grounding_base(user_key, project_id, spec, {node_id: node}, [node_id])
    dataset_paths: dict = {}
    collections = agents_grounding._solve_collections(base.get("catalog_ids") or {})
    events = _solve_node_events(
        user_key, project_id, attachment_id, config, spec, node, resolution,
        record.get("coord", ""), record.get("sessionId"), execution_id, exec_fn,
        manifest=manifest, grounding_base=base, dataset_paths=dataset_paths, collections=collections,
        catalog_rows=agents_grounding._catalog_rows_for_discovery(user_key, project_id),
        templates=templates,
        acting_user=agents_spec_reads._acting_user(),
        # The session of whoever asked, read here too: each run carries it.
        artifact_session=agents_spec_reads._acting_token(),
        # Who asked, as the room names them, read here: the job's thread holds no request.
        room_asker=agents_room.asker(),
    )

    def _the_job():
        try:
            return agent_jobs.register_job(
                user_key=user_key, project_id=project_id, attachment_id=attachment_id,
                kind="solve-node", job_id=execution_id, redact_values={"llm-api-key": config.api_key},
            )
        except agent_jobs.JobRefused as exc:
            raise AgentServiceError(str(exc), exc.status)

    # Claimed, then checked again: a build, a row's Solve or a Solve of the
    # whole plan that started since the checks above refuses this one.
    job = agents_node_work.claimed(
        agents_node_work.NODE, user_key, project_id, attachment_id, node_id=node_id, claim=_the_job,
    )
    try:
        agent_jobs.run_job(job, events)
    except agent_jobs.JobRefused as exc:
        raise AgentServiceError(str(exc), exc.status)
    return agent_jobs.subscribe(job)


def _solve_node_events(
    user_key: str,
    project_id: str,
    attachment_id: str,
    config: ProviderConfig,
    spec: dict,
    node: dict,
    resolution,
    coord: str,
    session_id,
    execution_id: str,
    exec_fn,
    *,
    manifest,
    grounding_base: dict,
    dataset_paths: dict,
    collections: dict | None = None,
    templates: dict | None = None,
    catalog_rows: list | None = None,
    acting_user=None,
    artifact_session: str | None = None,
    room_asker: agents_room.Asker | None = None,
):
    """The per-node Solve (dev/115 A2): its agent at work in the dataflow's
    room (``in_the_room.at_work``) from its start until it has said its
    verdict, then the changes it landed, for a canvas no doc binds, and done."""
    with agents_room.at_work(user_key, project_id, attachment_id, coord=coord, manifest=manifest,
                             who=room_asker) as peer:
        done = yield from _solved_node(
            user_key, project_id, attachment_id, config, spec, node, resolution, coord, session_id,
            execution_id, exec_fn, manifest=manifest, grounding_base=grounding_base,
            dataset_paths=dataset_paths, collections=collections, templates=templates, catalog_rows=catalog_rows,
            acting_user=acting_user, artifact_session=artifact_session, room_asker=room_asker, peer=peer,
        )
    for landed in done.pop("landed", None) or []:
        yield "change", landed
    yield "done", done


def _the_listing_before_the_rounds(user_key: str, project_id: str, grounding_base: dict, catalog_rows,
                                   acting_user) -> tuple[dict, object]:
    """``(grounding base, Finder rows)`` for the per-node Solve's rounds: as its
    start read them, or, when it could not read the Data Catalog listing or
    the rows its Dataset Finder is shown, as the person the Solve runs for
    reads them now (``grounding._listing_read_again``), as a Solve's batch
    reads them before a node's rounds (``SolveBatch._the_listing_before_the_rounds``):
    for the rounds, the dataflow block, the rows the node's Dataset Finder is
    shown and what the landed code is checked against alike."""
    rows_unavailable = agents_grounding.rows_unavailable(catalog_rows)
    if acting_user is None or ((grounding_base or {}).get("catalog_read", True) and not rows_unavailable):
        return grounding_base, catalog_rows
    fresh = agents_grounding._listing_read_again(user_key, project_id, grounding_base, catalog_rows, user=acting_user)
    return fresh if fresh is not None else (grounding_base, catalog_rows)


def _solved_node(
    user_key: str,
    project_id: str,
    attachment_id: str,
    config: ProviderConfig,
    spec: dict,
    node: dict,
    resolution,
    coord: str,
    session_id,
    execution_id: str,
    exec_fn,
    *,
    manifest,
    grounding_base: dict,
    dataset_paths: dict,
    collections: dict | None = None,
    templates: dict | None = None,
    catalog_rows: list | None = None,
    acting_user=None,
    artifact_session: str | None = None,
    room_asker: agents_room.Asker | None = None,
    peer: agent_peers.Peer | None = None,
):
    """The per-node Solve body (dev/115 A2) over the ONE verified loop; returns
    its done payload, with the changes it landed (``landed``)."""
    node_id = node.get("id")
    label = solve_label(node, templates=node_names.template_labels(user_key, project_id))
    started = time.monotonic()
    had_content = bool(str(node.get("content") or "").strip())
    yield "solve_node_started", {
        "nodeId": node_id, "executionId": execution_id, "hasContent": had_content,
    }
    grounding_base, catalog_rows = _the_listing_before_the_rounds(
        user_key, project_id, grounding_base, catalog_rows, acting_user,
    )

    kind = workflow_spec.content_kind(str(node.get("type") or ""), templates)
    # dev/134: a DOCUMENT kind (Vega-Lite, an AUTK grammar) goes through the
    # SAME loop as code — the runner reports "not executable" and dev/129's
    # validator decides whether the document is written. The per-node Solve used
    # to refuse these outright, which left the batch's unguarded write path as
    # the only way to fill such a node.
    if kind not in (workflow_spec.CONTENT_KIND_CODE, workflow_spec.CONTENT_KIND_GRAMMAR):
        # dev/118 (DEC-075) → dev/119 → dev/134: a kind that authors nothing at
        # all (a pool, a simple view) or presentation content with no
        # validator. No round, no sandbox, no generation: nothing this loop
        # could verify; say so and change nothing.
        outcome = _not_executable_outcome(node, label, kind)
    else:
        outcome = yield from _run_node_loop(
            user_key, project_id, attachment_id, config, spec, node, resolution, coord, session_id,
            execution_id, exec_fn, manifest=manifest, grounding_base=grounding_base,
            dataset_paths=dataset_paths, collections=collections, catalog_rows=catalog_rows,
            acting_user=acting_user, artifact_session=artifact_session,
        )
    verdict = outcome["verdict"]
    attempts = outcome["attempts"]
    rounds = outcome["rounds"]
    done: dict = {"nodeId": node_id, "verdict": verdict, "rounds": rounds,
                  "attempts": attempts, "evidence": outcome["evidence"],
                  # dev/127: which bound ended the loop, for the row's notice.
                  "stoppedBy": outcome.get("stoppedBy")}
    # A chart's or a map's document its grammar validated: its trail says so,
    # and when no round failed it has no attempts to fix.
    validated = labels.document_validated(verdict, outcome["evidence"])
    nothing_failed = (validated or outcome["evidence"].get("browserInput")) and all(
        a.get("verdict") == "not-executable" for a in attempts)
    trail_lines = _trail_lines(attempts, validated=validated)
    text, card_kind, parts = _conclude(
        user_key, project_id, attachment_id, session_id, spec, node, label, had_content,
        grounding_base, outcome, done, asker=acting_user, room_asker=room_asker, peer=peer,
    )
    if _built(done):
        # Built outside a plan that holds the node: the plan counts it as
        # built, so its Build & validate never builds it again, and keeps the
        # check this Solve made, which the node's row says.
        agents_simulation.built_outside_the_plan(
            user_key, project_id, node_id,
            change=({"changeId": done["changeId"], "attachmentId": done.get("changeAttachmentId") or attachment_id}
                    if done.get("changeId") else None),
            check=agents_validate.check_of(done),
            checked_code=_checked_code(node, outcome, done),
            actor=agents_spec_reads._agent_actor(user_key, spec, attachment_id, "solve", acting_user),
        )
    card = {
        "type": "card", "kind": card_kind,
        "title": f"Solve · {labels.verdict_words(verdict, outcome['evidence'], capitals=True)} after {rounds} "
                 f"round{'s' if rounds != 1 else ''}",
        "lines": trail_lines[:10],
    }
    if verdict != "pass" and attempts and not nothing_failed:
        # dev/127: the trail itself, with the code each attempt ran — in THIS
        # chat, durably, not only in the transient row above.
        trail_part = agents_rounds._solve_attempts_part(
            spec, node_id, label,
            {"attempts": attempts, "rounds": rounds, "verdict": verdict,
             "stoppedBy": outcome.get("stoppedBy")},
            user_key=user_key,
        )
        if trail_part is not None:
            parts.append(trail_part)
    if any(part.get("type") == "solveAttempts" or (part.get("type") == "change" and part.get("validation"))
           for part in parts):
        # Its rounds are in view already, under the change card's
        # Verification or on the attempts card: the trail is a run detail.
        card["runDetails"] = True
    if isinstance(session_id, str):
        _append_solve_turn(user_key, project_id, attachment_id, session_id, coord, config, execution_id,
                           started, text, card_kind, card, parts, outcome, verdict)
    return done


def _checked_code(node: dict, outcome: dict, done: dict) -> str:
    """The code this Solve's check ran on, which the plan's ledger keeps the
    digest of: the code its change wrote into the node, as the canvas was
    told it, the code it wrote into an empty node, else the code the node
    held when the Solve began, which its first round ran."""
    for landed in done.get("landed") or []:
        wrote = agents_validate.written_code(landed, node.get("id"))
        if wrote is not None:
            return wrote
    if done.get("written"):
        return str(outcome.get("candidate") or "")
    return str(node.get("content") or "")


def _built(done: dict) -> bool:
    """Whether the per-node Solve left code in the node that passed its check,
    or a document that validated: the node's current code, kept, or what the
    Solve wrote into it, directly or as the agent's change."""
    return done.get("verdict") in ("pass", "not-executable") and bool(
        done.get("unchanged") or done.get("written") or done.get("changeId")
    )


def _not_executable_outcome(node: dict, label: str, kind: str) -> dict:
    """dev/118 (DEC-075) → dev/119 → dev/134: a kind that authors nothing at all (a pool, a
    simple view) or presentation content with no validator. No round, no
    sandbox, no generation — nothing this loop could verify; say so and change nothing."""
    reason = (
        f"{label!r} ({node.get('type')}) is wired, not written, as this kind has no "
        "content to author; it renders or forwards its input"
        if kind == workflow_spec.CONTENT_KIND_NONE else
        f"{label!r} ({node.get('type')}) has no code the sandbox could run, as it works "
        "in the browser or through its own service; Run the dataflow to see it"
    )
    outcome = {
        "verdict": "not-executable",
        "evidence": {"kind": "not-executable", "detail": reason},
        "rounds": 0, "candidate": "", "delegations": [],
        "roundsTrace": [f"not executable: {reason}"], "attempts": [],
    }
    return outcome


def _run_node_loop(
    user_key, project_id, attachment_id, config, spec, node, resolution, coord, session_id,
    execution_id, exec_fn, *, manifest, grounding_base, dataset_paths, catalog_rows, acting_user,
    collections=None, artifact_session=None,
):
    """The per-node Solve's rounds: the ONE verified-content loop, started from the node's current
    content, with the traced delegate runner (the trace lands in this node's own home). While
    the listing is unread, a read the rounds make reads it again, as a Solve's batch does, and
    the Solve keeps that read, the rows its node's Dataset Finder is shown among it
    (``grounding.reads_kept``)."""
    node_id = node.get("id")
    collections = {} if collections is None else collections
    kept = {"base": grounding_base, "rows": catalog_rows}

    def _read_again() -> None:
        fresh = agents_grounding._listing_read_again(user_key, project_id, kept["base"], kept["rows"],
                                                     user=acting_user)
        if fresh is not None:
            kept["base"], kept["rows"] = fresh

    grounding_base = agents_grounding.reads_kept(
        grounding_base, lambda: kept["base"], _read_again if acting_user is not None else None, threading.RLock(),
    )
    # The saved keys of whoever asked, as the request recorded them in the base.
    keys = agents_grounding._keys_of(grounding_base, user_key, acting_user)
    # The dataflow block of every round's content-mode run, with the datasets
    # of the grounding base: as the request read them before the job started,
    # or as the job read them again when the request could not
    # (:func:`_the_listing_before_the_rounds`).
    dataflow_block = agents_dataflow_block.compose(
        user_key, project_id, node_type=node.get("type"),
        datasets=(grounding_base or {}).get("dataflow_datasets"), user=acting_user, keys=keys,
    )

    def _traced(delegate_inputs, refused=None):
        st, tx, ch, _h = agents_delegates._run_delegate_traced(
            user_key, project_id, resolution.coord,
            "node.content.generate", delegate_inputs, config,
            parent_execution_id=execution_id,
            parent_coord=coord,
            attachment_id=attachment_id,
            node_id=node_id,
            home_create=False,
            dataflow_block=dataflow_block,
            refused=refused,
            asker=acting_user,
        )
        return st, tx, ch

    # The account the rounds' runs are made for, which their results are
    # read for too, and the owners they read for.
    from utk_curio.backend.app.execution.runner import run_account

    runs_for, runs_owners = run_account(user_key, project_id, acting_user)
    outcome = yield from agents_rounds._verified_content_rounds(
        user_key, project_id,
        spec=spec, node=node, resolution=resolution, config=config,
        parent_execution_id=execution_id, parent_coord=coord,
        attachment_id=attachment_id, exec_fn=exec_fn,
        grounding_loop_ctx={"granted": [], "manifest": manifest,
                            "attachment_id": attachment_id, "session_id": session_id},
        grounding_base=grounding_base,
        start_from_current=True,
        delegate_runner=_traced,
        # dev/132 (closes dev/131 F4): looked up as the round's code reads
        # them, a dataset that arrived after this job started among them.
        # The per-pill Solve and the Finder's own delegation both come
        # through here.
        dataset_paths_fn=lambda codes, formats, unavailable=None: agents_grounding._session_dataset_paths(
            project_id, acting_user, dataset_paths, codes, formats, unavailable,
        ),
        # The collections, each looked up the same way when a round's code
        # reads it, on the job's thread, and handed to the thread each
        # attempt runs on.
        collections_fn=lambda codes: agents_grounding._session_collections(
            project_id, user_key, acting_user, collections, codes
        ),
        # dev/133: an empty result is a failed round here too — the
        # per-node Solve is where the owner presses "solve this node".
        result_summary_fn=agents_session._artifact_summary_fn(keys, account=runs_for, owners=runs_owners),
        exec_user_key=user_key,
        acting_user=acting_user,
        artifact_session=artifact_session,
        # The datasets the loader it builds reads join its dataflow.
        joins_the_dataflow=True,
        secrets_fn=agents_grounding._exec_secrets_resolver(keys),
        resolve_source=agents_grounding._source_resolver(
            user_key, project_id, coord=coord, attachment_id=attachment_id,
            execution_id=execution_id, config=config, manifest=manifest,
            extra_texts=(str((spec.get("dataflow") or {}).get("task") or ""),),
            # As the Solve keeps them now: a read again its rounds made shows
            # its Finder the rows of that read.
            catalog_rows=lambda: kept["rows"],
            asker=acting_user,
        ),
    )
    return outcome


def _trail_lines(attempts: list, *, validated: bool = False) -> list[str]:
    """One line per attempt (the first eight): round, verdict, kind, and why.
    With *validated*, a document's round the sandbox did not run reads as its
    grammar validated it."""
    trail_lines = []
    for attempt in attempts[:8]:
        if validated and attempt.get("verdict") == "not-executable":
            trail_lines.append(f"round {attempt.get('round')} · {labels.DOCUMENT_VALIDATED}")
            continue
        why = agents_rounds._attempt_why(attempt, limit=160)
        line = f"round {attempt.get('round')} · {attempt.get('verdict')} · {attempt.get('kind')}"
        if attempt.get("verdict") == "pass":
            line += f" · {attempt.get('outputDataType') or '?'}"
        elif why:
            line += f": {why}"
        if attempt.get("verdict") != "pass" and attempt.get("endpointEvidence"):
            line += f" · endpoint: {kept_text.kept(attempt['endpointEvidence'], None, 200)}"
        trail_lines.append(line)
    return trail_lines


def _write_empty_node(user_key, project_id, node_id, candidate: str, *, actor=None, widgets=()) -> bool:
    """An empty node (a plan placeholder solved from its own agent) is written directly on PASS —
    parity with the Dataflow Builder's Solve; a node that gained content meanwhile, before this
    read or before its write (``dataflow_docs.write``'s refusal), is left alone. *actor*: who
    writes it. *widgets*, those the code declares, land with it in the same write or not at all
    (``tied``): a node that took a widget of one of their names meanwhile is left alone too, as
    is one removed meanwhile."""
    try:
        fresh = agents_spec_reads._live_spec_or_404(user_key, project_id)
        target = next(
            (n for n in (fresh.get("dataflow") or {}).get("nodes") or []
             if isinstance(n, dict) and n.get("id") == node_id), None,
        )
        if target is not None and not str(target.get("content") or "").strip():
            declared = [dict(widget) for widget in widgets or () if isinstance(widget, dict)]
            metadata = target.get("metadata") if isinstance(target.get("metadata"), dict) else {}
            if widget_grammar.taken(metadata.get("widgets") or [], declared):
                return False
            target["content"] = candidate
            if declared:
                target["metadata"] = {**metadata, "widgets": [*(metadata.get("widgets") or []), *declared]}
            written = dataflow_docs.write(
                user_key, project_id, fresh, actor or dataflow_docs.by_agent(None, user_key, "solve"),
                tied=(node_id,),
            )
            return not written.refused
    except Exception:
        return False
    return False


def _write_empty_node_held(user_key, project_id, spec, node_id, candidate: str, *, actor=None,
                           peer: agent_peers.Peer | None = None, widgets=()) -> tuple[bool, str | None]:
    """:func:`_write_empty_node`, held by the Solve's agent at work in the room
    (``agent_peers.holding``): after anyone else in the node (not whoever
    asked), it takes the node's lock and names the node in its state for the
    write and a second after. ``(written, who still held the node)``: nothing
    is written while someone else still holds it once the wait ends."""
    if peer is None:
        return _write_empty_node(user_key, project_id, node_id, candidate, actor=actor, widgets=widgets), None
    with agent_peers.holding(peer, [node_id], agents_room.content_writes(spec, node_id)) as hold:
        if hold.held_by is not None:
            return False, hold.held_by
        written = _write_empty_node(user_key, project_id, node_id, candidate, actor=actor, widgets=widgets)
        hold.keep = written
        hold.did = (("changed", "node", node_id),)
        return written, None


def _change_over_content(user_key, project_id, attachment_id, session_id, node_id, outcome: dict, done: dict,
                         grounding_base, parts: list, *, executed: bool, asker=None, room_asker=None) -> bool:
    """Land *outcome*'s candidate over the node's content as the agent's
    change, with its Undo, and say so in *done* (the change's ids, its canvas
    mutation as ``landed``) and in *parts* (its card, when it lands in this
    chat). Code that ran (*executed*) carries the trail that passed; a
    document the sandbox cannot run carries none, as it has no run's verdict.
    Whether it landed."""
    # The job's thread holds no request: the change waits for anyone but
    # the account that asked, and is named after it.
    stream: dict = {"asker_id": getattr(asker, "id", None), "asker": asker, "room_asker": room_asker}
    part, home_att, _mint_text = agents_delegates._mint_content_review_from_delegate(
        user_key, project_id,
        node_id=node_id,
        generated_text=outcome["candidate"],
        widgets=outcome.get("widgets") or (),
        parent_attachment_id=attachment_id,
        parent_session_id=session_id,
        local_turn=False,
        parent_loop_ctx=stream,
        validation={"verdict": outcome["verdict"], "rounds": outcome["rounds"],
                    "evidence": outcome["evidence"], "attempts": outcome["attempts"]} if executed else None,
        grounding_base=grounding_base,
    )
    done["landed"] = list(stream.get("_landed") or [])
    if part is None:
        return False
    done["changeId"] = part["changeId"]
    done["changeAttachmentId"] = home_att
    if home_att == attachment_id:
        parts.append(part)
    return True


def _code_not_run(user_key, project_id, attachment_id, session_id, spec, node_id, label, had_content,
                  grounding_base, outcome: dict, done: dict, parts: list, *, asker, room_asker, peer) -> str:
    """What the per-node Solve says of code that reads what only a browser
    makes, which it could not run: the node's own stays, and a builder's is
    written as a document that validated is, for a run of the dataflow to
    show."""
    why = f"{outcome['evidence']['detail']}."
    if outcome["attempts"][0].get("source") == "current content" and outcome["rounds"] == 1:
        done["unchanged"] = True
        return f"Changed nothing in {label!r}: {why}"
    if had_content:
        landed = _change_over_content(user_key, project_id, attachment_id, session_id, node_id, outcome, done,
                                      grounding_base, parts, executed=False, asker=asker, room_asker=room_asker)
    else:
        landed, _held_by = _write_empty_node_held(
            user_key, project_id, spec, node_id, outcome["candidate"], peer=peer, widgets=outcome.get("widgets") or (),
            actor=agents_spec_reads._agent_actor(user_key, spec, attachment_id, "solve", asker))
        done["written"] = landed
    return f"Wrote {label!r}: {why}" if landed else (
        f"Wrote nothing in {label!r}: someone is editing it, or it changed meanwhile.")


def _conclude(user_key, project_id, attachment_id, session_id, spec, node, label, had_content,
              grounding_base, outcome: dict, done: dict, asker=None, room_asker=None,
              peer=None) -> tuple[str, str, list]:
    """What the per-node Solve says and shows for its verdict: the text, the card kind and the
    content parts (the change's card when PASS writes corrected code, or a corrected document
    validates; the caller adds the attempt trail). A document that validated is written as code
    that passed is. Writes the verdict-specific fields (unchanged, written, change ids, remedy) into *done*,
    and the change's canvas mutation as ``landed``, for the stream. *asker*: the person the job
    took when it started, whom a change it writes names, an invited editor among them;
    *room_asker*, the same as the room names them. *peer*: the Solve's agent at work in the room,
    which holds the node it writes."""
    node_id = node.get("id")
    verdict = outcome["verdict"]
    attempts = outcome["attempts"]
    rounds = outcome["rounds"]
    unchanged = (
        verdict == "pass" and rounds == 1 and attempts
        and attempts[0].get("source") == "current content"
    )
    parts: list = []
    what, did = labels.what_ran(outcome.get("evidence"))
    if verdict == "pass" and unchanged:
        text = f"Verified {label!r}: its current {what} {did}; no change needed."
        done["unchanged"] = True
        card_kind = "result"
    elif verdict == "pass" and not had_content:
        # An empty node (a plan placeholder solved from its own agent) is
        # written directly on PASS — parity with the Dataflow Builder's Solve.
        written, held_by = _write_empty_node_held(
            user_key, project_id, spec, node_id, outcome["candidate"],
            actor=agents_spec_reads._agent_actor(user_key, spec, attachment_id, "solve", asker), peer=peer,
            widgets=outcome.get("widgets") or (),
        )
        done["written"] = written
        text = (
            f"Solved {label!r}: the {what} {did} after {rounds} round"
            f"{'s' if rounds != 1 else ''} and was written to the node."
            if written else
            f"Solved {label!r}: the {what} {did}, but {held_by} is editing the node, so nothing was written."
            if held_by else
            f"Solved {label!r}: the {what} {did}, but the node changed meanwhile, so nothing was written: "
            f"it gained content or a widget the {what} declares, or was removed."
        )
        card_kind = "result"
    elif verdict == "pass":
        if _change_over_content(user_key, project_id, attachment_id, session_id, node_id, outcome, done,
                                grounding_base, parts, executed=True, asker=asker, room_asker=room_asker):
            text = (
                f"Solved {label!r}: the corrected {what} {did} after {rounds} "
                f"round{'s' if rounds != 1 else ''} and was written to the node."
            )
        else:
            text = f"Solved {label!r}, but the {what} could not be written: nothing was changed."
        card_kind = "result"
    elif verdict == "infrastructure":
        text = (
            f"Not verified: the sandbox could not run code while solving {label!r}, so "
            "nothing was run, corrected, or written. Retry when it is back."
        )
        card_kind = "error"
    elif (verdict == "not-executable" and (outcome.get("evidence") or {}).get("documentValidated")
          and str(outcome.get("candidate") or "").strip()):
        # dev/129: a document that validated lands as code that passed does:
        # written into an empty node, and over the node's content as the
        # agent's change. The node's own document, valid as it is, stays.
        document = outcome["evidence"]["documentValidated"]
        unrun = ("Its data loaded. " if outcome["evidence"].get("dataLoaded") else "") + (
            "The sandbox cannot run this kind, so it was not executed: Run the dataflow to see it render.")
        kept = rounds == 1 and attempts and attempts[0].get("source") == "current content"
        if kept:
            # The node's own document, valid as it is, stays: it counts as
            # built, as code that ran as it is does.
            done["unchanged"] = True
            text = f"Validated {label!r}: its {document} document is valid, so nothing was changed. {unrun}"
        elif not had_content:
            written, held_by = _write_empty_node_held(
                user_key, project_id, spec, node_id, outcome["candidate"],
                actor=agents_spec_reads._agent_actor(user_key, spec, attachment_id, "solve", asker), peer=peer,
                widgets=outcome.get("widgets") or (),
            )
            done["written"] = written
            text = (
                f"Validated {label!r}: its {document} document is valid and was written to the node. {unrun}"
                if written else
                f"Validated {label!r}: its {document} document is valid, but {held_by} is editing the node, "
                "so nothing was written."
                if held_by else
                f"Validated {label!r}: its {document} document is valid, but the node changed meanwhile, "
                "so nothing was written: it gained content, or was removed."
            )
        elif _change_over_content(user_key, project_id, attachment_id, session_id, node_id, outcome, done,
                                  grounding_base, parts, executed=False, asker=asker, room_asker=room_asker):
            text = f"Validated {label!r}: the corrected {document} document is valid and was written to the node. {unrun}"
        else:
            text = f"Validated {label!r}, but the document could not be written: nothing was changed."
        card_kind = "result"
    elif verdict == "not-executable" and outcome["evidence"].get("browserInput"):
        text = _code_not_run(
            user_key, project_id, attachment_id, session_id, spec, node_id, label, had_content, grounding_base,
            outcome, done, parts, asker=asker, room_asker=room_asker, peer=peer)
        card_kind = "result"
    elif verdict == "not-executable":
        # dev/129: a document that nothing could check says so, and is not
        # written.
        doc_evidence = outcome.get("evidence") or {}
        if doc_evidence.get("documentUnchecked") and not doc_evidence.get("documentPassive"):
            text = (
                f"Wrote nothing for {label!r}: {kept_text.kept(doc_evidence['documentUnchecked'], None, 200)}. "
                "Nothing unchecked is put into a node."
            )
        else:
            text = (
                f"Not executable: {label!r} has no code the sandbox could run, as it works in the "
                "browser or through its own service. Run the dataflow to see it. Nothing was changed."
            )
        card_kind = "result"
    elif verdict == "awaiting-source":
        # dev/126: the source is not here yet. Nothing was generated or
        # written. It waits for what the node's Dataset Finder's record says
        # (``sourceWait``): the user's pick on the card its Finder's chat
        # holds, and this chat too when its Solve asked for the candidates, a
        # download into the Data Catalog, or the install of the dataset
        # picked. A pick already made is never asked for again.
        text = _awaiting_source_text(user_key, project_id, attachment_id, node_id, label, outcome, done)
        card_kind = "result"
    elif (outcome.get("evidence") or {}).get("upstreamEmpty"):
        text = agents_grounding._then_sentence(
            f"Not verified: {(outcome.get('evidence') or {}).get('detail') or 'an upstream node has no content yet'}",
            f"{label!r} waits for it: solve or fill that node, then Solve this one again. Nothing was changed.",
        )
        card_kind = "result"
    else:
        text, card_kind = _not_fixed(label, outcome, done), "error"
    return text, card_kind, parts


def _awaiting_source_text(user_key, project_id, attachment_id, node_id, label, outcome: dict,
                          done: dict) -> str:
    """What the per-node Solve says while the node's source is not here yet: the
    wait its Dataset Finder's record names, a download into the Data Catalog,
    the install of the dataset picked, the user's pick, on the card above
    when this chat asked for the candidates, or, when the Finder found no
    usable source, why and what to do (the evidence's detail,
    ``dataset_resolution.found_nothing_said``). Writes the wait
    (``sourceWait``) and, when the outcome carries one, the remedy into
    *done*."""
    evidence = outcome.get("evidence") or {}
    remedy_payload = evidence.get("remedy")
    if isinstance(remedy_payload, dict):
        done["remedy"] = remedy_payload
    record = agents_dataset_resolution.source_record(
        dataflow_docs.read(user_key, project_id), node_id, user_key=user_key,
    ) or {}
    wait = (
        evidence.get("sourceWait")
        or agents_dataset_resolution.source_wait(record)
        or agents_dataset_resolution.WAITS_FOR_PICK
    )
    done["sourceWait"] = wait
    picked = agents_dataset_resolution._picks_detail(record) or "the source picked for it"
    # The datasets this Solve asked the dataflow's owner for, which its loader
    # needs (``loader_datasets``), and whose review an install waits for.
    asked = evidence.get("askedOwner") if isinstance(evidence.get("askedOwner"), dict) else None
    reviewer = agents_dataset_resolution.reviewer_of(record)
    if reviewer is None and asked is not None:
        reviewer = str(asked.get("owner") or "")
    if wait == agents_dataset_resolution.WAITS_FOR_DOWNLOAD:
        text = (
            f"Awaiting the source of {label!r}: {picked} is downloading into the Data Catalog. "
            "Solve this node again once it lands. Nothing was generated or written."
        )
    elif wait == agents_dataset_resolution.WAITS_FOR_INSTALL and reviewer is not None:
        # Only the owner applies an invited editor's request: the row says
        # whose review it waits for, never to install it.
        done["sourceWait"], done["reviewer"] = agents_dataset_resolution.WAITS_FOR_REVIEW, reviewer
        # A Solve that asked her now generated the code it held back.
        said, kept = ((agents_loader_datasets.asked_said("it", asked), "Nothing was written.") if asked is not None
                      else (f"{picked} waits {agents_dataset_resolution.owners_review(reviewer, 'it')}",
                            "Nothing was generated or written."))
        text = f"Awaiting the source of {label!r}: {said}. Solve this node again once it is added. {kept}"
    elif wait == agents_dataset_resolution.WAITS_FOR_INSTALL:
        text = (
            f"Awaiting the source of {label!r}: {picked}, picked for it, is not installed yet. "
            "Install it from the Data Catalog, then Solve this node again. Nothing was generated or written."
        )
    elif wait == agents_dataset_resolution.WAITS_FOR_SEARCH:
        # Once the few rounds another source gave it failed, their code was
        # generated, and none of it was written.
        said = evidence.get("detail") or agents_dataset_resolution.found_nothing_said(None)
        unwritten = "Nothing was written." if outcome.get("rounds") else "Nothing was generated or written."
        text = f"Awaiting a source for {label!r}: {said}. {unwritten}"
    else:
        finder = (
            agents_spec_reads._attachment_agent_name(
                user_key, project_id, (remedy_payload or {}).get("attachmentId"),
            )
            or agents_spec_reads._shipped_name_declaring("dataset.discover")
        )
        where = (
            "Its candidates are on the card above: pick one with Use this source, and the loader is built from it."
            if attachment_id in agents_dataset_resolution.askers_of(record) else
            f"Open {finder} on this node and pick one with Use this source; the loader is built from it."
        )
        text = (
            f"Awaiting a source for {label!r}: {evidence.get('detail') or 'a dataset must be selected'}. "
            f"{where} Nothing was generated or written."
        )
    return text


def _not_fixed(label: str, outcome: dict, done: dict, *, attempts_in: str | None = None) -> str:
    """What the per-node Solve says when nothing was written, read by the
    failure's kind as the batch reads it. The builder's one-line answer on a
    node that loads no data is Solve's answer for the node, in the builder's
    words. A decline for the node's source ends with its remedy, as written.
    Every attempt is listed below the line; in a chat that holds none of
    them, the line says where they are instead (*attempts_in*, such as "the
    node's Node Builder"). Writes the remedy, when the outcome carries one,
    into *done*."""
    rounds = outcome["rounds"]
    evidence = outcome.get("evidence") or {}
    head = (
        f"Not fixed after {rounds} attempt{'s' if rounds != 1 else ''}"
        f"{agents_rounds._stopped_by_clause(outcome.get('stoppedBy'))}"
    )
    if evidence.get("kind") == agents_rounds.ONE_LINE_ANSWER_KIND:
        answer = str(outcome.get("candidate") or "").strip()
        return agents_grounding._then_sentence(f"{head}. Its answer for {label!r}: {answer}", "Nothing was written.")
    if isinstance(evidence.get("askedOwner"), dict):
        # Its code passed, and the datasets it reads wait for the owner's
        # review, which no Dataset Finder of the loader holds.
        return f"Not written: {agents_loader_datasets.asked_said(repr(label), evidence['askedOwner'])}."
    if evidence.get("kind") == agents_loader_datasets.DECLINED:
        # The owner declined the dataset it was to read: nothing ran.
        return f"Not built: {evidence.get('detail')}. Nothing was generated or written."
    if evidence.get("kind") == agents_dataset_resolution.UNLISTED:
        # Its run would read what the dataflow does not list while it has
        # editors: nothing ran, so no attempt is listed with code it ran. Its
        # row says the same (``notRun``).
        done["notRun"] = str(evidence.get("detail") or "")
        return f"Not run: {done['notRun']}. Nothing was written."
    listed = (f"Every attempt, with the code it ran, is in {attempts_in}" if attempts_in
              else "Every attempt is listed below with the code it ran")
    text = f"{head}: {label!r} still fails. {listed}; nothing was written."
    remedy_payload = evidence.get("remedy")
    if isinstance(remedy_payload, dict):
        done["remedy"] = remedy_payload
    if evidence.get("kind") == "source-missing":
        text = agents_grounding._then_sentence(text, agents_grounding._source_missing_remedy(remedy_payload))
    return text


def _append_solve_turn(user_key, project_id, attachment_id, session_id, coord, config, execution_id,
                       started, text, card_kind, card, parts, outcome, verdict) -> None:
    """The agent turn that carries the verdict, the card and the parts, with the execution record."""
    with contextlib.suppress(Exception):
        sessions.append_turns(
            user_key, project_id, session_id, attachment_id,
            [sessions.make_turn(
                "agent", text, error=(card_kind == "error"),
                content=[card, *parts],
                execution=agents_policy._execution_record(
                    execution_id,
                    {"coord": coord, "provider": getattr(config, "api_type", None),
                     "model": getattr(config, "model", None), "tools": [], "intentEdited": False},
                    {}, started, "ok" if verdict in ("pass", "not-executable") else "error",
                    delegations=[c for c in outcome["delegations"] if c is not None],
                ),
            )],
        )

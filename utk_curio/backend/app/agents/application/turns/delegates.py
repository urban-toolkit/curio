"""Delegation inside a turn: resolving the delegate, running it traced, and minting candidates, changes, notes, and drafts from its reply.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import contextlib
import logging
import json as _json
import re as _re2
import time
import uuid

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import builders_check
from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import node_context
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import lifecycle as agents_lifecycle
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tools as agents_tools
from utk_curio.backend.app.agents.application.proposals import acquire as agents_acquire
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.application.turns import roster as agents_roster
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.projects import storage as projects_storage

log = logging.getLogger(__name__)

#: A list of candidates, as JSON or as XML, whatever holds it: what
#: :func:`_candidates_block_error` tells from a reply that lists none.
_LISTS_CANDIDATES_RE = _re2.compile(r'"datasetCandidates"\s*:|"lanes"\s*:\s*\{|<datasetCandidates\b')


def _candidates_answer(child_text: str) -> content.CandidatesBlock | None:
    """The block of a reply that is its ``datasetCandidates`` answer: the last
    that names them, in any form a chat reads a card from
    (``content.candidates_blocks``), never an example of the block shown
    before it; None when none names them. Both readers of a Finder's reply
    read this one (:func:`_extract_candidates_reply`,
    :func:`_candidates_block_error`)."""
    blocks = content.candidates_blocks(child_text)
    return blocks[-1] if blocks else None


def _extract_candidates_reply(child_text: str) -> dict | None:
    """dev/114: the child reply's ``datasetCandidates`` payload, or None:
    schema-only recognition (DEC-063), a JSON object whose
    ``datasetCandidates.lanes`` is a dict, read from the reply's answer
    (:func:`_candidates_answer`). Chat JSON never matches."""
    answer = _candidates_answer(child_text) if isinstance(child_text, str) else None
    block = (answer.payload or {}).get("datasetCandidates") if answer is not None else None
    return block if isinstance(block, dict) and isinstance(block.get("lanes"), dict) else None


def _with_the_lists_before(child_text: str, lanes: dict) -> dict:
    """*lanes*, those of the answer of a Finder's reply, and the rows the lists
    before it name that they do not: a Finder may write a list for each lane,
    or for each kind of data, and a chat makes a card of each
    (``content.extract_content``). Here one card holds them all, since a node
    waits for the pick of one. A list before the answer counts when it reads
    whole, and adds rows while its lane has room for them."""
    before = [content._parse_dataset_candidates((block.payload or {}).get("datasetCandidates"))
              for block in content.candidates_blocks(child_text)[:-1]]
    if not any(before):
        return lanes
    # Each list's fits are read by its own rule before the rows stand together.
    lanes = {**lanes, **(content._parse_dataset_candidates({"lanes": lanes}) or {}).get("lanes", {})}
    for lane, rows in (one for part in before if part for one in part["lanes"].items()):
        held = lanes[lane] if isinstance(lanes.get(lane), list) else []
        named = {content.candidate_key(row) for row in held if isinstance(row, dict)}
        new = [row for row in rows if content.candidate_key(row) not in named]
        lanes[lane] = [*held, *new[:max(0, content._CANDIDATES_MAX_ROWS_PER_LANE - len(held))]]
    return lanes


#: Where :func:`_mint_candidates_from_delegate` leaves, on its loop context,
#: why it made no card: how many rows the reply named, how many named a
#: dataset the Data Catalog does not hold (``dropped``), how many were rated
#: under the fit floor (``under``), and whether no list of candidates could
#: be read in the reply (``unread``). A list that was read and names no row
#: found nothing. :func:`say_no_card` says it in the Finder's chat.
NO_CARD = "_no_card"


def no_card_words(why: dict, label: str | None) -> str:
    """What a Dataset Finder's chat says when the runtime made no card of its
    reply (*why*, :data:`NO_CARD`), for the node named *label* when there is
    one: what it found, and why none is offered. A list that names nothing
    found no usable source, as the places that wait on the Finder say
    (``dataset_resolution.found_nothing_said``); only a reply whose list
    Curio could not read says so. The Finder reads the line again as its own
    words, so each is a message of the base entry's ``messages.md``."""
    named = int(why.get("named") or 0)
    dropped, under = int(why.get("dropped") or 0), int(why.get("under") or 0)
    for_node = f" for {label}" if label else ""
    if why.get("unread"):
        return agent_text.message("dataset.finder-could-not-read", for_node=for_node)
    if not named:
        return agent_text.message("dataset.finder-found-nothing", for_node=for_node)
    reasons = []
    if dropped:
        reasons.append(agent_text.message(
            "dataset.finder-not-in-the-catalog", count=dropped, verb="is" if dropped == 1 else "are"))
    if under:
        reasons.append(agent_text.message(
            "dataset.finder-under-the-fit", count=under, verb="was" if under == 1 else "were",
            min_fit=content.CANDIDATE_MIN_FIT,
        ))
    return agent_text.message(
        "dataset.finder-none-offered", named=named, s=_plural_s(named), for_node=for_node,
        why=f": {' and '.join(reasons)}" if reasons else "",
    )


def say_no_card(user_key: str, project_id: str, attachment_id: str | None, why: dict | None,
                *, label: str | None = None) -> None:
    """Say in the chat of the Dataset Finder *attachment_id* what it found
    and why none of it is offered, when the runtime made no card of its
    reply (*why*, :data:`NO_CARD`): its reply, which stays drawn, holds the
    rows, and no card shows them."""
    if not why or not attachment_id:
        return
    try:
        spec = dataflow_docs.read(user_key, project_id) or {}
        session_id = (attachments.get_attachment(spec, attachment_id) or {}).get("sessionId")
        if isinstance(session_id, str):
            sessions.append_turns(user_key, project_id, session_id, attachment_id,
                                  [sessions.make_turn("agent", no_card_words(why, label))])
    except Exception:  # noqa: BLE001 - the reply itself stays in the chat either way
        log.warning("Could not say why %s's candidates made no card", attachment_id, exc_info=True)


def candidates_elsewhere_words(count: int, asker: str | None) -> str:
    """What a Dataset Finder's chat says when the card of the *count*
    candidates it found is in the chat of the agent that asked, *asker*."""
    where = f"the {asker}'s chat" if asker else "the chat that asked,"
    return f"I found {count} candidate{_plural_s(count)}; {'it is' if count == 1 else 'they are'} in {where} to pick from."


def say_candidates_elsewhere(user_key: str, project_id: str, attachment_id: str | None, card: dict, *,
                             asker_name: str | None, asker_attachment_id: str | None) -> None:
    """Say in the chat of the Dataset Finder *attachment_id* where the card
    of its candidates, *card*, is: in the chat of the agent that asked
    (*asker_attachment_id*, named *asker_name*), whose turn holds it. Its
    part (``candidatesElsewhere``, naming that chat and the card's
    ``discoveryId``) tells the chat that its reply's candidates are shown
    there, so the reply is drawn without them (board F4), while that chat
    holds the card (``attachment_management.get_attachment_session``)."""
    if not attachment_id or attachment_id == asker_attachment_id:
        return
    lanes = card.get("lanes") if isinstance(card, dict) else None
    count = sum(len(rows) for rows in (lanes or {}).values() if isinstance(rows, list))
    try:
        spec = dataflow_docs.read(user_key, project_id) or {}
        session_id = (attachments.get_attachment(spec, attachment_id) or {}).get("sessionId")
        if isinstance(session_id, str):
            sessions.append_turns(user_key, project_id, session_id, attachment_id, [sessions.make_turn(
                "agent", candidates_elsewhere_words(count, asker_name),
                content=[{"type": "candidatesElsewhere", "attachmentId": asker_attachment_id,
                          "discoveryId": card.get("discoveryId")}],
            )])
    except Exception:  # noqa: BLE001 - the card is in the chat that asked either way
        log.warning("Could not say where %s's candidates are", attachment_id, exc_info=True)


def _mint_candidates_from_delegate(
    loop_ctx: dict, child_text: str, catalog_rows: list, *, name: str | None = None
) -> tuple[dict | None, str, str]:
    """dev/114: a successful ``dataset.discover`` delegation becomes the
    two-lane ``datasetCandidates`` part on the PARENT's turn — runtime-minted:
    catalog rows not in the runtime's own catalog listing are dropped (tool-
    grounded, never model-claimed), external rows get the DEC-053 verdict, and
    the run is marked so a same-turn node.create is refused (the user reviews
    first). *name* is the delegate's, as its manifest gives it. Returns
    ``(part | None, text_for_model, outcome)``."""
    who = name or agent_text.message("dataset.candidates-finder-fallback")
    loop_ctx.pop(NO_CARD, None)
    block = _extract_candidates_reply(child_text)
    if block is None:
        loop_ctx[NO_CARD] = {"named": 0, "unread": True}
        return None, agent_text.message("dataset.candidates-unrecognized", who=who), "no-candidates"
    lanes = _with_the_lists_before(child_text, block.get("lanes") or {})
    catalog_raw = lanes.get("catalog") if isinstance(lanes.get("catalog"), list) else []
    external_raw = lanes.get("external") if isinstance(lanes.get("external"), list) else []
    kept, dropped = agents_grounding._grounded_catalog_rows(catalog_raw, catalog_rows)
    parsed = content._parse_dataset_candidates({"lanes": {
        "external": external_raw,
        "catalog": kept,
    }})
    named = len(catalog_raw) + len(external_raw)
    if parsed is None:
        # A list read whole that names no row found nothing: a lane may be
        # left null. Rows named that do not parse, a lane that is neither a
        # list nor null, or rows under a lane Curio does not read, are a list
        # Curio could not read.
        lists = all(lanes[lane] is None or isinstance(lanes[lane], list)
                    for lane in content._CANDIDATE_LANES if lane in lanes)
        elsewhere = any(isinstance(rows, list) and rows
                        for lane, rows in lanes.items() if lane not in content._CANDIDATE_LANES)
        unread = not lists or elsewhere or (bool(named) and (not dropped or bool(external_raw or kept)))
        loop_ctx[NO_CARD] = {"named": named, "dropped": dropped, "unread": unread}
        note = (" " + agent_text.message("dataset.candidates-none-usable-dropped", dropped=dropped, s=_plural_s(dropped))
                if dropped else "")
        return None, agent_text.message("dataset.candidates-none-usable", who=who, note=note), "no-candidates"
    # The rows the Finder itself rated as not the data go before any probe.
    under = content.drop_under_the_fit_floor(parsed)
    if not any(parsed["lanes"].values()):
        loop_ctx[NO_CARD] = {"named": named, "dropped": dropped, "under": under}
        notes = [agent_text.message("dataset.candidates-none-usable-dropped", dropped=dropped, s=_plural_s(dropped))
                 ] if dropped else []
        notes.append(agent_text.message(
            "dataset.candidates-none-usable-under-the-fit-floor", dropped=under, s=_plural_s(under),
            min_fit=content.CANDIDATE_MIN_FIT,
        ))
        return None, agent_text.message("dataset.candidates-none-usable", who=who,
                                        note=" " + " ".join(notes)), "no-candidates"
    agents_grounding._verify_candidate_parts([parsed], loop_ctx)
    loop_ctx["_candidates_pending_review"] = True
    total = sum(len(v) for v in parsed["lanes"].values())
    note = (" " + agent_text.message("dataset.candidates-shown-dropped", dropped=dropped, s=_plural_s(dropped))
            if dropped else "")
    if under:
        note += " " + agent_text.message(
            "dataset.candidates-shown-under-the-fit-floor", dropped=under, s=_plural_s(under),
            min_fit=content.CANDIDATE_MIN_FIT,
        )
    unconfirmed = agents_acquire._unconfirmed(parsed["lanes"].get("external"))
    if unconfirmed:
        note += " " + agent_text.message(
            "dataset.candidates-unconfirmed", unconfirmed=unconfirmed, s=_plural_s(unconfirmed),
        )
    return parsed, agent_text.message("dataset.candidates-shown", total=total, s=_plural_s(total), note=note), "ok"


def _plural_s(count: int) -> str:
    """The ending a message's noun takes after *count*: "s", but none after 1."""
    return "" if count == 1 else "s"


def _dataset_discover_inputs(
    user_key: str, project_id: str, inputs: dict, *, catalog_rows: list | None = None, portals: bool = False,
    asker=None, lookups=None, unlisted=(),
) -> dict:
    """dev/114: the sixth DEC-063 application — a tool-less Dataset Finder
    child gets the catalog listing, the Discovery Catalog's search for its
    need when its agent may search it, and the reply schema as INPUTS.

    The catalog is always the runtime's: *catalog_rows* when the caller
    listed them (a Solve lists them while its request lasts), else read here.
    A ``catalog`` the parent wrote into its request is replaced, since the
    child's candidates are checked against the runtime's listing and a list
    the parent made up would only mislead it. The child is shown the
    listing's first rows, as catalog.search shows them, and how many it was
    not shown.

    A child whose agent is granted discovery.search (*portals*,
    :func:`_searches_portals`) is also handed the ``discovery`` input, the
    portals the runtime searched for it as *asker*, the account a job's
    thread runs for, its store read under *lookups* when given
    (:func:`_delegated_discovery_rows`), and told of it by its reply
    contract. Any other child gets neither, as a chat run of its agent is
    told nothing of the portals: a ``discovery`` the parent wrote goes.

    *unlisted* are the ids its node names that the asker's listing holds
    none of (``grounding.unlisted_named``): the child is told so
    (:data:`NAMED_NOT_LISTED`), on every ask of it, a build's, a Solve's and
    a chat's alike."""
    enriched = dict(inputs)
    # What the node names that the listing does not hold is the runtime's
    # word alone, as the catalog is.
    enriched.pop(NAMED_NOT_LISTED, None)
    if unlisted:
        enriched[NAMED_NOT_LISTED] = named_not_listed(unlisted)
    rows = (
        catalog_rows if catalog_rows is not None
        else agents_grounding._catalog_rows_for_discovery(user_key, project_id)
    )
    enriched["catalog"] = {
        "note": (
            agent_text.message("dataset.catalog-listed")
            if rows else
            agent_text.message("dataset.catalog-unavailable")
        ),
        **tools._cut("rows", rows, tools._CATALOG_SEARCH_MAX_ROWS),
    }
    if portals:
        enriched["discovery"] = _delegated_discovery_rows(enriched, asker=asker, lookups=lookups)
    else:
        enriched.pop("discovery", None)
    if "discoveryReplyContract" not in enriched:
        enriched["discoveryReplyContract"] = _discovery_reply_contract(portals=portals)
    return enriched


#: The input that tells a delegated Dataset Finder which ids its node names
#: that the Data Catalog listing of the person its search is for holds none
#: of (:func:`named_not_listed`). Only the runtime writes it.
NAMED_NOT_LISTED = "namedNotListed"


def named_not_listed(ids) -> dict:
    """The input :data:`NAMED_NOT_LISTED` of a loader whose Data widget or
    goal names *ids*, none of which the asker's listing holds: the ids, and
    the words that tell its Dataset Finder that no row of its catalog input
    is one of them, so it says nothing of a row as the dataset the loader
    names (dev check of 11-30, side finding 2). Only the asker's listing is
    read, so the words are the same whether an id exists anywhere or not: an
    editor's loader naming the owner's dataset that the dataflow does not
    list reads as one naming an id that exists nowhere (#1673)."""
    named = sorted({str(dataset_id) for dataset_id in ids or () if dataset_id})
    one = len(named) == 1
    return {"ids": named, "note": agent_text.message(
        "dataset.finder-named-not-listed",
        ids=" and ".join(named),
        that_id="that id" if one else "any of those ids",
        that_dataset="that dataset" if one else "one of them",
    )}


#: The section of ``frames.md`` that frames what a chat run is handed of the
#: node its agent is attached to (:func:`finders_own_inputs`).
ATTACHED_NODE_FRAME = "attached-node-inputs"


def finders_own_inputs(user_key: str, project_id: str, manifest, target) -> str | None:
    """What a chat run of a Dataset Finder (an agent that declares
    ``dataset.discover``) attached to a loader, *target*, is handed of it:
    the :data:`NAMED_NOT_LISTED` input every ask of it is handed
    (:func:`_dataset_discover_inputs`), read for the same node in the same
    way (``grounding.unlisted_for``), as the person who asks reads the Data
    Catalog, under the frame of ``frames.md``'s :data:`ATTACHED_NODE_FRAME`.
    None for any other run, and for a loader that names nothing of the kind."""
    target = target if isinstance(target, dict) else {}
    if target.get("kind") != "node" or "dataset.discover" not in (getattr(manifest, "capability_ids", None) or ()):
        return None
    unlisted = agents_grounding.unlisted_for(user_key, project_id, target.get("targetId"))
    if not unlisted:
        return None
    inputs = {NAMED_NOT_LISTED: named_not_listed(unlisted)}
    return f"{agent_text.section(builtin.FRAMES_FILE, ATTACHED_NODE_FRAME)}\n{_json.dumps(inputs, ensure_ascii=False, indent=2)}"


#: How many of the Discovery Catalog's rows a delegated Dataset Finder is
#: handed: as many as a candidates card's lane holds.
_DELEGATED_DISCOVERY_MAX_ROWS = content._CANDIDATES_MAX_ROWS_PER_LANE


#: The names an agent that hands a search on gives what it needs, first the
#: runtime's own: no agent is told one. Any other input is never searched for.
_NEED_NAMES = ("mission", "intent", "query", "q", "need", "request", "task", "question", "goal", "description")


def _discovery_need(inputs: dict) -> str:
    """What a delegated Dataset Finder is asked to find, as the portals are
    searched for it: its node's goal, else what its caller says it needs."""
    context = inputs.get("nodeContext") if isinstance(inputs.get("nodeContext"), dict) else {}
    for text in (context.get("intent"), *map(inputs.get, _NEED_NAMES)):
        if isinstance(text, str) and text.strip():
            return text.strip()[:tools._CATALOG_PARAM_MAX_CHARS]
    return ""


def _delegated_discovery_rows(inputs: dict, *, asker=None, lookups=None) -> dict:
    """ONE search of the Discovery Catalog's portals for a tool-less Dataset
    Finder child (DEC-046), run by the RUNTIME as discovery.search runs it, as
    ``research.notes.compose`` children get the runtime's web search: the
    child cannot search, so on its own it could name a portal's dataset only
    from memory, as a guess. Searched as *asker* when given (a Solve's thread
    holds no request), else as the request's account. The search ends with a
    read of what the account holds (the held formats, which sync the dataset
    index), so a Solve's threads hold their lock on such reads (*lookups*,
    ``SolveBatch.dataset_lookups``) around that read alone, never around the
    portals' fan-out: two loaders of one wave search at once.

    What the catalog's services offer goes with the rows, whatever the search
    found (``services``, ``tools._discovery_offers``): what a source declares
    is found only when it says every word of a search, and it says few goals
    word for word.

    The search is the portals' own fan-out, outside the run's web budget,
    which the card's probes and describes keep whole. A search that fails is
    a note the child is told to report, never a failed discovery."""
    need = _discovery_need(inputs)
    if not need:
        return {"note": agent_text.message("dataset.discovery-unavailable")}
    try:
        rows, unavailable = tools._discovery_search_rows({"q": need}, user=asker, store_reads=lookups)
    except Exception:  # noqa: BLE001 - the child still gets its other inputs, and says the search failed
        log.warning("The Discovery Catalog could not be searched for a Dataset Finder's need", exc_info=True)
        return {"note": agent_text.message("dataset.discovery-unavailable")}
    payload = {
        "note": agent_text.message("dataset.discovery-searched"),
        "query": need,
        **tools._cut("resources", rows, _DELEGATED_DISCOVERY_MAX_ROWS),
    }
    if unavailable:
        payload["unavailableSources"] = unavailable
    offers = tools._discovery_offers(user=asker)
    if offers:
        payload.update(tools._cut("services", offers, tools._DISCOVERY_MAX_ROWS))
    return payload


#: dev/126: capabilities whose node-scoped work homes at the DELEGATE's own
#: node attachment rather than dev/72's default, the node's content agent:
#: discovery belongs in the chat of the agent that owns it, which is also where
#: the user selects a source. Every other capability keeps dev/72's behavior,
#: and so do these when that agent cannot live on the node (its manifest's
#: compatibleTargets decide).
_HOMED_AT_THE_DELEGATE = frozenset({"dataset.discover", "dataset.select"})


def _delegation_home(
    spec: dict,
    coord: str,
    capability: str,
    inputs: dict,
    *,
    node_id: str | None = None,
    create: bool = True,
    user_key: str | None = None,
    project_id: str | None = None,
) -> tuple[dict | None, bool]:
    """Where a delegated task LIVES (memo dev/72): node-scoped work → the
    target node's content agent, the attachment that declares
    ``node.content.generate`` (dev/71's; best-effort created); everything else
    → an existing attachment of the DELEGATE's agent id (canvas-scoped
    preferred), else a new canvas attachment of the resolved coord. Returns
    ``(record | None, created)``, best-effort throughout: a missing home never
    fails a delegation. dev/126: a capability in ``_HOMED_AT_THE_DELEGATE``
    homes at the delegate's own node attachment."""
    target_node = node_id or (inputs or {}).get("nodeId")
    if isinstance(target_node, str) and target_node:
        node_type = next(
            (
                n.get("type") for n in (spec.get("dataflow") or {}).get("nodes") or []
                if isinstance(n, dict) and n.get("id") == target_node
            ),
            None,
        )

        def templates() -> dict | None:
            # The project's roster, read only to attach an agent.
            return agents_roster._roster_templates(user_key, project_id) if user_key and project_id else None

        if capability in _HOMED_AT_THE_DELEGATE and coord:
            home_agent = coord.split("@", 1)[0]
            existing = agents_spec_reads._node_attachment_of(spec, home_agent, target_node)
            if existing is not None:
                return existing, False
            if create:
                row = agents_plans._attach_node_agent(
                    user_key, spec, home_agent, target_node, node_type, templates=templates(),
                )
                if row.get("attachmentId"):
                    return attachments.get_attachment(spec, row["attachmentId"]), True
            # That agent cannot live on this node: dev/72's default applies.
        home = agents_spec_reads._node_attachment_declaring(
            spec, "node.content.generate", target_node, user_key=user_key,
        )
        if home is not None:
            return home, False
        if create:
            att_id = agents_plans._attach_node_builder(
                spec, target_node, user_key=user_key, node_type=node_type, templates=templates(),
            )
            if att_id:
                return attachments.get_attachment(spec, att_id), True
        return None, False
    if delegation.runs_as_a_helper(coord, capability):
        # A helper's work has no home of its own, an internal agent's, which
        # is never attached, and a card's that it runs as a helper does (the
        # builders' check of their code): the parent's trace carries it.
        return None, False
    agent_id = coord.split("@", 1)[0]
    fallback = None
    for rec in attachments.list_attachments(spec):
        if rec.get("coord", "").split("@", 1)[0] == agent_id:
            if (rec.get("target") or {}).get("kind") == "canvas":
                return rec, False
            fallback = fallback or rec
    if fallback is not None:
        return fallback, False
    if not create:
        return None, False
    try:
        rec = attachments.attach(
            spec, coord, {"kind": "canvas"},
            attachment_id=uuid.uuid4().hex, session_id=uuid.uuid4().hex,
        )
        return rec, True
    except Exception:
        return None, False


def _delegation_task_text(capability: str, inputs: dict) -> str:
    """A one-line task summary for the delegated agent's chat — the key
    intent, never the raw inputs dump. A Dataset Finder's task says the
    mission its candidates are for."""
    parts = [capability]
    for key in ("intent", "mission", "question", "url", "endpoint", "nodeType"):
        value = (inputs or {}).get(key)
        if isinstance(value, str) and value.strip():
            parts.append(f"{key}: {value.strip()[:160]}")
    return " · ".join(parts)[:480]


def _is_own_mode_without_a_node(
    coord: str, parent_coord: str, inputs: dict, node_id: str | None
) -> bool:
    """Whether a delegated task is the parent agent's own mode, for no node."""
    same_agent = coord.split("@", 1)[0] == (parent_coord or "").split("@", 1)[0]
    target_node = node_id or (inputs or {}).get("nodeId")
    return same_agent and not (isinstance(target_node, str) and target_node)


def _run_delegate_traced(
    user_key: str,
    project_id: str,
    coord: str,
    capability: str,
    inputs: dict,
    config: ProviderConfig,
    *,
    parent_execution_id: str,
    parent_coord: str,
    attachment_id: str | None,
    parent_name: str | None = None,
    node_id: str | None = None,
    home_create: bool = True,
    dataflow_block: str | None = None,
    refused: str | None = None,
    asker=None,
    stay=None,
    who: agents_room.Asker | None = None,
) -> tuple[str, str, dict, str | None]:
    """One delegated task, TRACED (memo dev/72): the DEC-046 seam stays pure —
    this wrapper resolves the task's home attachment, writes the framed task
    turn, runs the child, writes the result turn (bounded reply + a
    structured trace card + the child's execution record), and returns the
    home id alongside the classic tuple. Exactly two turns per task; every
    trace step is best-effort: no delegation ever fails over it.

    An agent that hands work to one of its own modes and names no node opens
    no chat of its own: like an internal agent's, its record rides the
    parent's turn. *dataflow_block*, *refused* and *asker* go to the child as
    ``delegation.run_delegate`` says.

    With *stay*, an ``ExitStack`` the caller holds while it lands what the
    run made, the delegate is at work in the dataflow's room as the agent of
    its home (else of the parent's attachment, whose peer it then shares),
    asked by *who*, with the skills its run is handed, until the caller lets
    it go."""
    home_attachment_id: str | None = None
    home_session_id: str | None = None
    try:
        spec = dataflow_docs.live(user_key, project_id)
        if spec is not None and not _is_own_mode_without_a_node(coord, parent_coord, inputs, node_id):
            home, created = _delegation_home(
                spec, coord, capability, inputs, node_id=node_id, create=home_create,
                user_key=user_key, project_id=project_id,
            )
            if home is not None:
                home_attachment_id = home.get("attachmentId")
                home_session_id = home.get("sessionId")
                if created:
                    dataflow_docs.write(user_key, project_id, spec, dataflow_docs.by_agent(coord, user_key, "delegate"))
    except Exception:
        home_attachment_id = home_session_id = None
    peer = None
    if stay is not None:
        peer = stay.enter_context(agents_room.at_work(
            user_key, project_id, home_attachment_id or attachment_id, coord=coord, who=who,
        ))
    # Without a name, the id's last segment: my-helper for agent.acme.my-helper.
    parent_label = parent_name or parent_coord.split("@", 1)[0].rsplit(".", 1)[-1]
    if isinstance(home_session_id, str):
        asked = _asked_task(user_key, project_id, capability, inputs, node_id)
        with contextlib.suppress(Exception):
            sessions.append_turns(
                user_key, project_id, home_session_id, home_attachment_id,
                [sessions.make_turn(
                    "user",
                    f"{sessions.DELEGATED_TURN_PREFIX}{parent_label}] "
                    f"{_delegation_task_text(capability, inputs)}",
                    asked={"by": parent_label, "task": asked} if asked else None,
                )],
            )
    started = time.monotonic()
    status, text, child = delegation.run_delegate(
        user_key, project_id, coord, capability, inputs, config,
        parent_execution_id=parent_execution_id,
        parent_coord=parent_coord,
        attachment_id=attachment_id,
        dataflow_block=dataflow_block,
        refused=refused,
        asker=asker,
        uses_skills=peer.use_skills if peer is not None else None,
    )
    if isinstance(home_session_id, str):
        with contextlib.suppress(Exception):
            lines = [f"{capability} · {status}"]
            verification = (inputs or {}).get("verification")
            if isinstance(verification, dict):
                detail = verification.get("detail") or verification.get("datasetName") or ""
                lines.append(
                    f"runtime-verified: {verification.get('status')}"
                    + (f" ({detail})" if detail else "")
                )
            lines.append(f"{int((time.monotonic() - started) * 1000)} ms")
            kept = (text or "")[:2000]
            # A call the delegate wrote as text and its run did not run stays
            # in its words; the chat leaves it out and says so (board F4).
            left = content.calls_in_curio_blocks(kept)
            sessions.append_turns(
                user_key, project_id, home_session_id, home_attachment_id,
                [sessions.make_turn(
                    "agent",
                    kept,
                    error=status != "ok",
                    execution=child,
                    # The delegated run's trace: a run detail, which the
                    # viewer's Show run details draws (board S08, G4).
                    content=[{
                        "type": "card",
                        "kind": "result" if status == "ok" else "error",
                        "title": f"Delegated task · {status}",
                        "lines": [l[:300] for l in lines[:10]],
                        "runDetails": True,
                    }, *([{"type": "callNotRun", "tools": left}] if left else [])],
                )],
            )
    return status, text, child, home_attachment_id


def _asked_task(user_key: str, project_id: str, capability: str, inputs: dict, node_id: str | None) -> str | None:
    """The task another agent asks of a Dataset Finder, in the words its chat
    draws on one quiet line ("Asked by the Dataflow Builder: find a source
    for CPL branches."), naming the node as its header does, as the dataflow
    is now; None for any other task, whose framing turn the chat draws as it
    is, and None when the node cannot be read, so the framing turn, which the
    Finder reads, is written either way."""
    if capability != "dataset.discover":
        return None
    target = node_id or (inputs or {}).get("nodeId")
    if not isinstance(target, str) or not target:
        return "find a source"
    try:
        spec = dataflow_docs.read(user_key, project_id) or {}
        node = next(
            (n for n in (spec.get("dataflow") or {}).get("nodes") or []
             if isinstance(n, dict) and n.get("id") == target),
            None,
        )
        if node is None:
            return "find a source"
        # Its title, else its template's label, read only when it has none.
        title = node_names.saved_node_title(node)
        name = labels.on_a_word(
            title or labels.node_label(node, templates=node_names.template_labels(user_key, project_id)), 120,
        )
    except Exception:  # noqa: BLE001 - the framing turn is written without the line's node
        log.warning("Could not name the node of a delegated search on %s", project_id, exc_info=True)
        return None
    return f"find a source for {name}"


def _delegation_part_for(resolution, capability: str, status: str, text: str,
                         home_attachment_id: str | None, child: dict | None = None) -> dict:
    manifest = getattr(resolution, "manifest", None)
    pins = (child or {}).get("pins") or {}
    return content.make_delegation_part(
        capability=capability,
        coord=getattr(resolution, "coord", "") or "",
        name=getattr(manifest, "name", None) or getattr(resolution, "coord", "") or capability,
        category=getattr(manifest, "category", "") or "",
        attachment_id=home_attachment_id,
        status=status,
        summary=(text or "")[:200],
        model=str(pins.get("model") or ""),
        llm_label=str((pins.get("llm") or {}).get("label") or ""),
    )


def _delegate_target_node_id(loop_ctx: dict, inputs: dict) -> str | None:
    """The node a content-generation delegation writes for: the one its
    ``nodeId`` input names; else none when it names a ``nodeType``, the
    template of a new node, whose content returns to the run for its
    ``node.create``; else the node the run's agent is attached to. The
    resolution ``_enriched_delegate_inputs`` grounds the child with."""
    node_id = (inputs or {}).get("nodeId")
    if isinstance(node_id, str) and node_id:
        return node_id
    if _new_node_type(inputs):
        return None
    target = loop_ctx.get("target")
    if isinstance(target, dict) and target.get("kind") == "node":
        target_id = target.get("targetId")
        if isinstance(target_id, str) and target_id:
            return target_id
    return None


def _new_node_type(inputs: dict | None) -> str | None:
    """The template of the new node a content-generation delegation writes
    for: its ``nodeType`` input, when it names no ``nodeId``."""
    inputs = inputs or {}
    node_id = inputs.get("nodeId")
    node_type = inputs.get("nodeType")
    if isinstance(node_id, str) and node_id:
        return None
    return node_type.strip() if isinstance(node_type, str) and node_type.strip() else None


def _mint_content_review_from_delegate(
    user_key: str,
    project_id: str,
    *,
    node_id: str,
    generated_text: str,
    parent_attachment_id,
    parent_session_id,
    local_turn: bool = False,
    parent_loop_ctx: dict | None = None,
    validation: dict | None = None,
    grounding_base: dict | None = None,
    delegate_coord: str | None = None,
    widgets: object = None,
) -> tuple[dict | None, str | None, str]:
    """dev/73: the ONE content sequence: a successful ``node.content.generate``
    delegation's code lands in the node by the RUNTIME, through the
    ``node.content.write`` mint and its checks, as the agent's change. It
    never depends on the model sending the code again as a second
    toolRequest.

    Lands at the dev/72 delegation home (the node's own agent) when one
    exists (find-only; the traced delegation already created it when it
    could), else at the parent attachment: the change is that attachment's,
    and its Undo is in that chat. The change's turn is written at a foreign
    home (the parent's composed turn carries the part locally);
    ``local_turn=True`` writes it unconditionally. *delegate_coord* is the
    agent that generated the content. The canvas mutation rides the parent's
    stream. Returns ``(change_part | None, home_attachment_id,
    text_for_model)``; on failure the text is the honest refusal to feed
    back. The widgets the content declares land with it: *widgets*, those a
    Solve's rounds judged, else those *generated_text* declares
    (``content.declared_widgets``), which the mint judges.
    """
    text_out = content.extract_node_content(generated_text)
    if widgets is None:
        widgets = content.declared_widgets(generated_text)
    home_att, home_sess = parent_attachment_id, parent_session_id
    home_name = None
    node_label = node_id
    with contextlib.suppress(Exception):
        fresh_spec = projects_storage.read_spec(user_key, project_id)
        home, _ = _delegation_home(
            fresh_spec or {}, delegate_coord or "", "node.content.generate", {},
            node_id=node_id, create=False, user_key=user_key,
        )
        if home is not None:
            home_att = home.get("attachmentId")
            home_sess = home.get("sessionId")
            home_name = agents_spec_reads._agent_name(user_key, str(home.get("coord") or ""))
        for node in ((fresh_spec or {}).get("dataflow") or {}).get("nodes") or []:
            if isinstance(node, dict) and node.get("id") == node_id:
                node_label = labels.node_label(node, templates=node_names.template_labels(user_key, project_id)) or node_id
                break
    # dev/114: the mint's grounding gate reads the PARENT run's evidence
    # (current message and the one before it, verified rows, probe cache, grants) — the home
    # session alone would not know what the user just typed.
    mint_ctx = {
        k: v for k, v in (parent_loop_ctx or {}).items()
        if k in ("message", "previous_message", "_verified_urls", "_egress_budget", "_probe_cache",
                 "granted", "manifest", "asker_id", "asker", "room_asker")
    }
    mint_ctx.update({"attachment_id": home_att, "session_id": home_sess})
    if isinstance(parent_session_id, str):
        # The change lands in the home's chat, but the user's words are in the
        # chat that asked for it, which the gate reads.
        mint_ctx["asked_in_session_id"] = parent_session_id
    if parent_loop_ctx is not None:
        # The change's canvas mutation rides the parent's stream.
        mint_ctx["_landed"] = parent_loop_ctx.setdefault("_landed", [])
    if grounding_base is not None:
        # dev/115: a job thread holds no request context: the gate grounds
        # against the batch's precomputed catalog refs, not a live listing.
        mint_ctx["_grounding_base"] = grounding_base
    p_status, p_error, part = agents_mint._mint_node_content_write(
        user_key, project_id,
        mint_ctx,
        {"tool": "node.content.write",
         "params": {"nodeId": node_id, "content": text_out}},
        widgets=widgets,
    )
    if part is None:
        # Whole, as a node.content.write's refusal reaches its own agent: what
        # to do instead comes last.
        return None, home_att, agent_text.message(
            "delegate.content-not-written", error=p_error or agent_text.message("delegate.content-not-minted-unknown"),
        )
    if validation:
        # dev/115: an EXECUTED change carries its verdict and attempt trail,
        # stamped before the turn is written so the persisted part has it.
        part["validation"] = dict(validation)
    if isinstance(home_sess, str) and (local_turn or home_att != parent_attachment_id):
        with contextlib.suppress(Exception):
            sessions.append_turns(
                user_key, project_id, home_sess, home_att,
                [sessions.make_turn(
                    "agent",
                    f"Wrote the content of {node_label!r}.",
                    content=[part],
                )],
            )
    where = (
        agent_text.message("delegate.content-minted-here")
        if home_att == parent_attachment_id
        else agent_text.message("delegate.content-minted-at-node", home_name=home_name or 'content')
    )
    return part, home_att, agent_text.message(
        "delegate.content-written", node_id=repr(node_id), where=where,
    )


# dev/90: the package-authoring capabilities whose delegation success feeds
# the delegate-draft mint below (the Node Builder's package-writing mode; the
# `package.create-or-extend` intent resolves to these). Canonical definition
# lives in content.py (dev/90 A6 — the tail contract sizes their inputs).
PACKAGE_AUTHORING_CAPABILITIES = content.PACKAGE_AUTHORING_CAPABILITIES


# --- What a delegated run is told to reply with ---------------------------------
#
# The base entry's delegate-contracts.md, one section per contract, which the
# runtime puts in a delegate's inputs (the dev/67-6 enrichment pattern:
# deterministic server-side inputs, never model-invented). DEC-046 children
# are tool-less and never see the grants paragraph where a tool's schema
# lives, so a child answers to a schema it can SEE.


def _contracts_section(name: str) -> str:
    """The section *name* of the base entry's ``delegate-contracts.md``."""
    return agent_text.section(builtin.DELEGATE_CONTRACTS_FILE, name)


#: Each reply contract parsed, by its section, with the text it was parsed from.
_PARSED_CONTRACTS: dict[str, tuple[str, dict]] = {}


def _contract(name: str) -> dict:
    """The reply contract the section *name* of ``delegate-contracts.md``
    holds as its one block fenced as json: one dict while the section reads
    the same, as when it was this module's constant; no caller changes it."""
    text = _contracts_section(name)
    held = _PARSED_CONTRACTS.get(name)
    if held is None or held[0] != text:
        where = f"{agent_text.PAGE_PREFIX}{builtin.DELEGATE_CONTRACTS_FILE}, section {name}"
        held = _PARSED_CONTRACTS[name] = (text, agent_text.json_block(text, where))
    return held[1]


def _build_request_contract() -> dict:
    """The build-request contract a delegated package-writing call receives:
    the section ``build-request`` of ``delegate-contracts.md`` (dev/90 A8: a
    live run showed the child inventing a plausible-but-wrong shape,
    "package"/"behaviors"/"behaviorKey", twice, and the parent cannot teach a
    schema it does not carry either).

    The package backend contract is no part of it: every run of a
    package-writing mode is handed the skill ``package-contract`` (its
    capability's ``skills``, ``skill_runs.for_delegated``), so the run holds
    that contract once, in its system turn."""
    return _contract("build-request")


def _notes_reply_contract() -> dict:
    """dev/95 (Follow-up D): the reply schema for a delegated
    ``research.notes.compose``, the section ``notes-reply`` of
    ``delegate-contracts.md``, taught via inputs and recognized ONLY by this
    schema at the mint (DEC-063: never by reading intent out of prose)."""
    return _contract("notes-reply")


def _discovery_reply_contract(*, portals: bool = False) -> str:
    """dev/114: what a tool-less Dataset Finder child answers to, the section
    ``dataset-candidates`` of ``delegate-contracts.md``, then the
    ``datasetCandidates`` block of ``protocol.md`` (#269: ONE schema, never a
    second copy).

    A child whose agent is granted discovery.search (*portals*) is handed the
    portals' rows (``discovery``), so its rule goes on with the section
    ``dataset-candidates-from-portals`` of ``delegate-contracts.md`` and the
    block with the section of that name of ``protocol.md``: how an external
    row carries a portal's coordinate, as a chat run granted discovery.search
    is told (``content.tail_instruction``). Every word is its pages'."""
    candidates = agent_text.section(builtin.PROTOCOL_FILE, "dataset-candidates")
    if not portals:
        return f"{_contracts_section('dataset-candidates')}\n\n{candidates}"
    rule = f"{_contracts_section('dataset-candidates')}\n{_contracts_section('dataset-candidates-from-portals')}"
    coordinate = agent_text.section(builtin.PROTOCOL_FILE, "dataset-candidates-from-portals")
    return f"{rule}\n\n{candidates}\n{coordinate}"


def _searches_portals(manifest) -> bool:
    """Whether a delegate whose agent is *manifest* is granted discovery.search,
    as a chat run of that agent is (``content.tail_instruction``): only such a
    delegate is handed the portals' rows and told how a row carries their
    coordinate."""
    if manifest is None:
        return False
    return content._DISCOVERY_CANDIDATES_TOOL in tools.resolve_grants(getattr(manifest, "tools", None) or [])


def _extract_reuse_finding(child_text: str) -> dict | None:
    """The child's "one of these already does it" answer, or None (dev/94).

    Deterministic and schema-keyed, never a heuristic over prose: the contract
    teaches exactly ``{"reuseExisting": {"dirName": …, "reason": …}}``, and
    only that shape counts. Guessing at intent from free text would put model
    wording in charge of control flow, which is precisely the mistake the
    typed-tail protocol exists to avoid.
    """

    if not isinstance(child_text, str) or not child_text.strip():
        return None
    candidates: list[str] = []
    stripped = child_text.strip()
    if stripped.startswith("{"):
        candidates.append(stripped)
    for match in _re2.finditer(
            r"```(?:json|curio\.v1)?\s*\n(.*?)```", child_text, _re2.DOTALL):
        candidates.append(match.group(1).strip())
    for candidate in candidates:
        try:
            payload = _json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        finding = payload.get("reuseExisting")
        if not isinstance(finding, dict):
            continue
        dir_name = finding.get("dirName")
        if isinstance(dir_name, str) and dir_name.strip():
            reason = finding.get("reason")
            return {
                "dirName": dir_name.strip()[:120],
                "reason": reason.strip()[:300] if isinstance(reason, str) else "",
            }
    return None


def _reuse_finding_text(user_key: str, project_id: str, finding: dict) -> str:
    """What the parent is told when the delegate declines to author.

    Names the package and, load-bearing for the parent's next move, whether
    this project has it: an enlisted package can be used straight away, a
    store-only one needs the reviewed ``package.install`` first (dev/93 D4's
    middle rung). Unknown enlistment state simply omits the hint.
    """
    dir_name = finding["dirName"]
    reason = f" ({finding['reason']})" if finding.get("reason") else ""
    hint = ""
    try:
        from utk_curio.backend.app.packages import service as packages_services

        enlisted = dir_name in packages_services.get_project_lockfile(user_key, project_id)
        hint = (
            " " + agent_text.message("delegate.reuse-existing-enlisted")
            if enlisted else
            " " + agent_text.message("delegate.reuse-existing-not-enlisted", dir_name=dir_name)
        )
    except Exception:  # noqa: BLE001 — an unknown lockfile just omits the hint
        pass
    return agent_text.message("delegate.reuse-existing", dir_name=dir_name, reason=reason, hint=hint)


#: Bounds on the runtime-gathered search rows injected into a delegation —
#: the child's context is finite; five sourced rows beat fifty raw ones.
_DELEGATED_SEARCH_MAX_ROWS = 5


_DELEGATED_SEARCH_FIELD_CHARS = 300


def _delegated_search_results(question: object) -> dict:
    """dev/95: ONE egress-policed search, executed by the RUNTIME for a
    tool-less ``research.notes.compose`` child (the dev/67-4 posture —
    exactly how ``research.verify`` children get runtime-run validator
    evidence). Failures ride in as their honest error text: the child must
    SAY search was unavailable, never invent findings."""
    if not isinstance(question, str) or not question.strip():
        return {"error": agent_text.message("delegate.search-no-question")}

    status, text = agents_tools._execute_web_search({"q": question.strip()})
    if status != "ok":
        return {"error": text}

    try:
        rows = _json.loads(text).get("results") or []
    except (ValueError, AttributeError):
        return {"error": agent_text.message("delegate.search-malformed")}
    bounded = []
    for row in rows[:_DELEGATED_SEARCH_MAX_ROWS]:
        if not isinstance(row, dict):
            continue
        bounded.append({
            key: str(row.get(key) or "")[:_DELEGATED_SEARCH_FIELD_CHARS]
            for key in ("title", "url", "snippet")
        })
    return {"query": question.strip(), "results": bounded}


def _extract_notes_reply(child_text: str) -> dict | None:
    """The child reply's ``notesReplyContract`` payload, or None.

    Schema-only recognition (DEC-063): a JSON object — bare, or inside one
    ```/```json fence — whose ``notes`` key is a LIST counts; nothing else
    does. Answer-only replies still carry ``"notes": []`` per the contract,
    so arbitrary chat JSON never matches by accident."""

    if not isinstance(child_text, str) or not child_text.strip():
        return None
    candidates = [child_text.strip()]
    candidates += [m.group(1).strip() for m in _re2.finditer(
        r"```(?:json)?[ \t]*\n(.*?)\n?```", child_text, _re2.DOTALL)]
    for candidate in candidates:
        try:
            payload = _json.loads(candidate)
        except ValueError:
            continue
        if isinstance(payload, dict) and isinstance(payload.get("notes"), list):
            return payload
    return None


#: dev/95: the A13 defaults the runtime fills when a reply row omits its
#: color — question note yellow, answer notes green (user/model-chosen colors
#: always win; defaults only fill absences).
_NOTES_DEFAULT_COLORS = ("yellow", "green")


#: dev/105 A2: a node header is a short line — bounded like the goal.
NODE_TITLE_MAX_CHARS = 120


def _notes_agent_run(loop_ctx: dict) -> bool:
    """True when the run's manifest declares ``research.notes.compose`` — the
    ONE capability whose node.create defaults follow the A13 row (dev/105
    A2). Keyed on the capability, never the agent id."""
    manifest = loop_ctx.get("manifest")
    return "research.notes.compose" in (getattr(manifest, "capability_ids", None) or [])


def _mint_notes_from_delegate(
    user_key: str, project_id: str, loop_ctx: dict, child_text: str,
) -> tuple[list, str, str]:
    """dev/95 (Follow-up D): the one-mint-policy extended to note sequences.

    A successful ``research.notes.compose`` delegation whose bounded child
    reply matches the notes schema becomes notes the RUNTIME adds at the
    parent's attachment: one per row, in order, each the agent's change with
    its own Undo, each row checked through ``_mint_node_create`` (the ONE
    creation lane: dev/93 template vocabulary, A12 content bounds, dev/89
    appearance normalization). Gated on the PARENT's ``node.create`` grant
    (the ``_mint_package_draft_from_delegate`` posture). Degradations land as
    text with the way out named: no grant, no or an invalid template (the
    Researcher's own attachment owns the enlist and author ladder, which
    depth 1 keeps out of reach here), every row refused.

    Returns ``(change_parts, text_for_model, outcome)``: outcome "ok" when
    the delegation produced its answer (notes added, legitimately empty, or
    honestly skipped for a missing template), "failed" when the reply broke
    the contract or notes existed but none could be added.
    """
    payload = _extract_notes_reply(child_text)
    if payload is None:
        return [], agent_text.message("delegate.notes-contract-mismatch"), "failed"
    answer = payload.get("answer")
    answer = answer.strip() if isinstance(answer, str) else ""
    rows = _notes_from_delegate_inputs({"notes": payload.get("notes")}) or []
    if not rows:
        # Empty notes is a VALID reply (no findings / no template offered) —
        # the answer is the product (dev/93 D5: this run produced it).
        return [], (answer or agent_text.message("delegate.notes-empty")), "ok"
    if "node.create" not in (loop_ctx.get("granted") or []):
        return [], agent_text.message("delegate.notes-not-granted", answer=f"{answer}\n\n" if answer else ""), "failed"
    node_type = payload.get("nodeType")
    entry = err = None
    if isinstance(node_type, str) and node_type.strip():
        entry, err = agents_roster._available_template(user_key, project_id, node_type.strip())
    if entry is None:
        reason = (
            agent_text.message("delegate.notes-skipped-template-error", err=err)
            if err else agent_text.message("delegate.notes-skipped-no-template")
        )
        return [], agent_text.message("delegate.notes-skipped", answer=f"{answer}\n\n" if answer else "", reason=reason), "ok"
    parts: list = []
    last_refusal = ""
    for index, row in enumerate(rows):
        appearance = row.get("appearance") or {
            "backgroundColor": _NOTES_DEFAULT_COLORS[min(index, 1)]}
        req = {"params": {
            "nodeType": entry["id"],
            "content": row["content"],
            # dev/105 A2: the row's title is the note's HEADER (what the
            # behavior renders), not its purpose line.
            **({"title": row["title"]} if row.get("title") else {}),
            "appearance": appearance,
        }}
        status, text, part = agents_mint._mint_node_create(user_key, project_id, loop_ctx, req)
        if status == agents_changes.LANDED and part is not None:
            parts.append(part)
        else:
            last_refusal = text
    if not parts:
        return [], agent_text.message(
            "delegate.notes-none-added", answer=f"{answer}\n\n" if answer else "", last_refusal=last_refusal,
        ), "failed"
    summary = agent_text.message(
        "delegate.notes-added", answer=f"{answer}\n\n" if answer else "", count=len(parts), s=_plural_s(len(parts)),
        refusal=f" ({last_refusal})" if last_refusal else "",
    )
    return parts, summary, "ok"


def _extract_draft_params(child_text: str) -> dict | None:
    """The child reply's build-request payload, or None.

    Thin wrapper over :func:`_extract_draft_params_verbose` — see there for
    the accepted shapes and for why the failure reason matters.
    """
    params, _ = _extract_draft_params_verbose(child_text)
    return params


def _extract_draft_params_verbose(child_text: str) -> tuple[dict | None, str]:
    """The child reply's build-request payload, or ``(None, why_not)``.

    Accepted shapes (the reply is already bounded by
    ``delegation.DELEGATE_RESULT_MAX_CHARS``): the whole reply as one JSON
    object, or one fenced ```/```json/```curio.v1 block containing it; the
    object may be the build request itself, wrapped as
    ``{"packageDraft": {...}}``, or — dev/90 A7, the instruction-faithful
    delegate shape — a ``package.draft.apply`` toolRequest whose ``params``
    are the request (a tool-less child that follows its own tool teaching
    emits exactly that; the payload is unwrapped, never executed as a tool).
    A candidate must carry ``mode`` + ``manifest`` to count — arbitrary JSON
    in a chatty reply never parses as a draft by accident.

    The REASON is the point (memo dev/93 D5). Returning a bare ``None`` made
    this a dead end for the parent: the runtime discarded the reply and said
    "refine the delegation inputs and try again" with no parse error, no
    offending fragment, and no line number — so the parent's "refinement" was
    to re-delegate under a DIFFERENT package id, which is how one weather
    question produced two near-identical note packages in a single run. A
    correction round needs something to correct against; the shape here
    mirrors ``_parse_dataflow_plan_verbose``, which plans have had since
    dev/54.
    """

    if not isinstance(child_text, str) or not child_text.strip():
        return None, agent_text.message("delegate.draft-empty")
    candidates: list[str] = []
    stripped = child_text.strip()
    if stripped.startswith("{"):
        candidates.append(stripped)
    for match in _re2.finditer(
            r"```(?:json|curio\.v1)?\s*\n(.*?)```", child_text, _re2.DOTALL):
        candidates.append(match.group(1).strip())
    if not candidates:
        return None, agent_text.message("delegate.draft-no-json")
    decode_errors: list[str] = []
    shape_errors: list[str] = []
    for candidate in candidates:
        try:
            payload = _json.loads(candidate)
        except (ValueError, TypeError) as exc:
            decode_errors.append(str(exc))
            continue
        if not isinstance(payload, dict):
            shape_errors.append(agent_text.message("delegate.draft-not-object", name=type(payload).__name__))
            continue
        tool_req = payload.get("toolRequest")
        if (isinstance(tool_req, dict)
                and tool_req.get("tool") == "package.draft.apply"
                and isinstance(tool_req.get("params"), dict)):
            payload = tool_req["params"]  # dev/90 A7: unwrap, never execute
        wrapped = payload.get("packageDraft")
        inner = wrapped if isinstance(wrapped, dict) else payload
        if (isinstance(inner, dict) and inner.get("mode") in ("create", "extend")
                and isinstance(inner.get("manifest"), dict)):
            return inner, ""
        keys = ", ".join(sorted(k for k in inner if isinstance(k, str))[:12]) or "none"
        shape_errors.append(
            agent_text.message("delegate.draft-not-build-request", keys=keys)
        )
    if decode_errors and not shape_errors:
        # The overwhelmingly common weak-model failure: a long body containing
        # an embedded source file, cut off mid-string. Say so explicitly —
        # "invalid JSON" alone does not tell the model what to do differently.
        return None, agent_text.message("delegate.draft-json-invalid", decode_errors=decode_errors[0])
    return None, (shape_errors or decode_errors)[0]


def _notes_from_delegate_inputs(inputs: dict) -> list[dict] | None:
    """The parent's findings as typed note rows (dev/90 A12), or None.

    Accepts ``inputs.notes`` (or ``inputs.findings``): a list of objects with
    non-empty string ``content`` (the finding text — the reason the note
    exists), optional ``title``, optional ``color`` /
    ``appearance.backgroundColor``. Malformed rows are skipped; an empty
    result is None (nothing to enforce).
    """
    raw = inputs.get("notes") or inputs.get("findings")
    if not isinstance(raw, list):
        return None
    rows: list[dict] = []
    for item in raw[:content.MAX_NOTES]:
        if not isinstance(item, dict):
            continue
        content_text = item.get("content")
        if not isinstance(content_text, str) or not content_text.strip():
            continue
        row: dict = {"content": content_text}
        title = item.get("title")
        if isinstance(title, str) and title.strip():
            row["title"] = title.strip()
        color = item.get("color")
        if not isinstance(color, str) or not color:
            appearance = item.get("appearance")
            color = (appearance or {}).get("backgroundColor") if isinstance(
                appearance, dict) else None
        if isinstance(color, str) and color:
            row["appearance"] = {"backgroundColor": color}
        rows.append(row)
    return rows or None


def _reconcile_draft_notes(params: dict, notes: list[dict]) -> bool:
    """dev/90 A12: the PARENT's findings are authoritative note content.

    When the delegation inputs carried notes, they replace the draft's
    ``nodes[]`` wholesale — the child owns the LOOK (manifest, behavior
    source), the parent owns the FACTS, and the runtime marries them
    deterministically (models are never trusted to relay content; the live
    failure was child-invented filler and empty notes). The template comes
    from the draft itself: the first preview template when declared, else
    the manifest's first template. Returns True when a replacement happened.
    """
    manifest = params.get("manifest")
    if not isinstance(manifest, dict):
        return False
    template_id = None
    preview = params.get("previewTemplates")
    if isinstance(preview, list) and preview and isinstance(preview[0], str):
        template_id = preview[0]
    if template_id is None:
        for template in manifest.get("templates") or []:
            if isinstance(template, dict) and isinstance(template.get("id"), str):
                template_id = template["id"]
                break
    if template_id is None:
        return False
    params["nodes"] = [{"templateId": template_id, **row} for row in notes]
    return True


# How many extra attempts a delegated draft gets, mirroring the node-content
# path's ``_VALIDATE_CORRECTION_ROUNDS``. Plans have had correction rounds
# since dev/54 and generated node content since dev/67; the delegated package
# draft was the ONE mutation lane with none, and a weak local model emitting a
# long JSON body containing an embedded source file gets it slightly wrong as
# the NORMAL case, not the exception (memo dev/93 D5).
_DRAFT_CORRECTION_ROUNDS = 2


def _mint_package_draft_from_delegate(
    user_key: str, project_id: str, loop_ctx: dict, child_text: str,
    delegate_inputs: dict | None = None,
    redelegate=None,
) -> tuple[dict | None, str, str]:
    """dev/90: the dev/73 one-mint-policy extended to package drafts.

    A successful package-authoring delegation whose bounded child reply
    parses as a build request becomes a reviewed ``package.draft.apply``
    proposal minted by the RUNTIME at the parent's attachment — depth-1
    children are structurally tool-less, so the delegate can never emit the
    toolRequest itself. The mint reuses ``_mint_package_draft_apply``
    verbatim (one build/validation path); a reply that does not parse, a
    parent without the ``package.draft.apply`` grant, or a draft the build
    service refuses are all data the parent recovers from in chat — never a
    silent drop, never an unreviewed mutation.

    dev/93 D5 adds the CORRECTION ROUNDS every other mutation lane already
    had. ``redelegate(inputs) -> (status, text)`` re-runs the SAME delegate
    with ``previousAttempt`` + ``validationError`` appended to its inputs, so
    the model that made the mistake is the one that fixes it, against the real
    error. The package id from the first parseable draft is PINNED across
    rounds: a delegate that renames its package mid-correction is failing the
    correction, not authoring a new package — renaming is exactly what
    happened when the parent had no error to act on (curio.notes, then
    curio.postits, in one run).

    Returns ``(proposal_part | None, text_for_model, outcome)`` where outcome
    is ``"ok"`` only when a proposal was minted. The caller passes that to the
    delegation part instead of the child RUN's status, so a card can never
    read "Delegated task · ok" beside a summary saying nothing was produced.
    """
    if "package.draft.apply" not in (loop_ctx.get("granted") or []):
        return None, agent_text.message("delegate.draft-not-granted"), "failed"

    notes = _notes_from_delegate_inputs(delegate_inputs or {})
    pinned_package_id: str | None = None
    attempt_text = child_text
    last_error = ""
    rounds = 1 + (_DRAFT_CORRECTION_ROUNDS if redelegate is not None else 0)

    for round_index in range(rounds):
        # dev/94: "one of these already does it" is a COMPLETE answer, checked
        # before the draft parse — the doctrine is reuse-first, so a reply that
        # names a reuse target is deliberately declining to author and must not
        # be read as a failed draft. It spends NO correction rounds (nothing
        # failed) and reports "ok": dev/93 D5's rule is that a run producing
        # NOTHING must not claim success, and this run produced the answer.
        finding = _extract_reuse_finding(attempt_text)
        if finding is not None:
            return None, _reuse_finding_text(user_key, project_id, finding), "ok"
        params, parse_error = _extract_draft_params_verbose(attempt_text)
        if params is not None:
            draft_id = (params.get("manifest") or {}).get("id")
            if pinned_package_id is None and isinstance(draft_id, str):
                pinned_package_id = draft_id
            if (pinned_package_id is not None and isinstance(draft_id, str)
                    and draft_id != pinned_package_id):
                parse_error = agent_text.message(
                    "delegate.draft-renamed", pinned_package_id=repr(pinned_package_id), draft_id=repr(draft_id),
                )
                params = None
        if params is not None:
            # dev/90 A12: the parent's findings override the draft's nodes —
            # the reference contract is "the agent's answer IS the note", and
            # the live failures were child-invented filler / empty notes.
            reconciled = _reconcile_draft_notes(params, notes) if notes else False
            status, text, part = agents_mint._mint_package_draft_apply(
                user_key, project_id, loop_ctx, {"params": params}
            )
            if status == "proposed":
                if reconciled:
                    text += (
                        " " + agent_text.message("delegate.draft-notes-reconciled", count=len(notes), s=_plural_s(len(notes)))
                    )
                if round_index:
                    text += " " + agent_text.message("delegate.draft-corrected", round_index=round_index, s=_plural_s(round_index))
                return part, text, "ok"
            # The build service refused. Some refusals cannot improve by
            # re-authoring (a policy or permission verdict); retrying those
            # would burn the parent's rounds to reach the same answer.
            last_error = text
            if not _draft_refusal_is_correctable(text):
                return None, text, "failed"
        else:
            last_error = parse_error

        if redelegate is None or round_index == rounds - 1:
            break
        status, attempt_text = redelegate({
            "previousAttempt": (attempt_text or "")[:6000],
            "validationError": last_error[:2000],
        })
        if status != "ok":
            return None, agents_mint.DraftRefusal(agent_text.message(
                "delegate.draft-rerun-failed", attempt_text=attempt_text or agent_text.message("delegate.draft-rerun-failed-no-reply"), last_error=last_error,
            ), last_error), "failed"

    spent = " " + agent_text.message("delegate.draft-unusable-attempts", rounds=rounds) if rounds > 1 else ""
    return None, agents_mint.DraftRefusal(
        agent_text.message("delegate.draft-unusable", spent=spent, last_error=last_error), last_error), "failed"


def _draft_corrector(
    user_key: str, project_id: str, loop_ctx: dict, req: dict, resolution,
    config, execution_id: str, delegations: list,
):
    """A ``redelegate(extra_inputs) -> (status, text)`` for the draft loop.

    Re-runs the SAME delegate, at the same coordinate and capability, with the
    original inputs plus ``previousAttempt``/``validationError`` — the shape
    the node-content path has used since dev/67, so a delegate that already
    understands self-correction there needs no new teaching here. Every
    attempt is traced: its execution record joins ``delegations`` exactly like
    the first, so the rounds are visible in the transcript rather than being
    an invisible retry.
    """
    def _redelegate(extra: dict) -> tuple[str, str]:
        inputs = dict(req.get("inputs") or {})
        inputs.update(extra)
        enriched = _enriched_delegate_inputs(user_key, project_id, loop_ctx, req["capability"], inputs)
        status, text, child, _home = _run_delegate_traced(
            user_key,
            project_id,
            resolution.coord,
            req["capability"],
            enriched,
            config,
            parent_execution_id=execution_id,
            parent_coord=loop_ctx["coord"],
            attachment_id=loop_ctx.get("attachment_id"),
            parent_name=getattr(loop_ctx.get("manifest"), "name", None),
            dataflow_block=agents_dataflow_block.for_delegated_run(
                user_key, project_id, req["capability"], enriched,
                datasets=loop_ctx.get("dataflow_datasets"),
            ),
            asker=loop_ctx.get("asker"),
        )
        delegations.append(child)
        return status, text

    return _redelegate


#: How many characters before a candidates block's parse error its reason
#: quotes, so the Finder asked again sees where the block broke.
_BLOCK_ERROR_CONTEXT = 60


def _candidates_block_error(child_text: str) -> str | None:
    """Why the ``datasetCandidates`` block of a Dataset Finder's reply cannot
    be read, or None: its block is read (:func:`_extract_candidates_reply`),
    or the reply lists no candidates, as prose lists none. Its block is the
    reply's answer (:func:`_candidates_answer`). The reason names the JSON
    error, where it is and the words just before it, as a draft's parse error
    names its own (:func:`_extract_draft_params_verbose`), that the reply
    ends before its block does, or that what lists its candidates is no block
    of them, so the Finder asked again can mend the block
    (:func:`_asked_again_for_the_block`)."""
    if not isinstance(child_text, str) or _extract_candidates_reply(child_text) is not None:
        return None
    answer = _candidates_answer(child_text)
    if answer is None:
        if _LISTS_CANDIDATES_RE.search(child_text) is None:
            return None
        return "no JSON object on lines of its own names datasetCandidates"
    if answer.cut:
        return "the block was cut off before its closing fence"
    if answer.payload is not None:
        return "it parses, but its datasetCandidates holds no lanes object"
    body = answer.body
    try:
        _json.loads(body)
    except (ValueError, RecursionError) as exc:
        at = getattr(exc, "pos", None)
        near = f", near {body[max(0, at - _BLOCK_ERROR_CONTEXT):at + 1]!r}" if isinstance(at, int) else ""
        return f"{exc}{near}"
    return None


def _asked_again_for_the_block(child_text: str, ask_again) -> str:
    """The reply of a delegated Dataset Finder to mint its candidates from:
    *child_text*, or, when its candidates block does not parse
    (:func:`_candidates_block_error`) or it holds none, as one in prose alone,
    the reply of the same Finder asked once more for the block: one that found
    nothing answers with a block too, its lanes empty. *ask_again* ``(extra
    inputs) -> (status, text)`` runs it with the inputs of its first run and
    these: the reply, and what is wrong with it (``previousAttempt``,
    ``validationError``), the inputs of every delegate's correction
    (:func:`_draft_corrector`). It is asked once: a block that still does not
    parse, or is not there, counts as found nothing. A run that fails, or
    raises, leaves the first reply. A Solve's ask
    (``dataset_resolution.initiate``) and a chat's delegation (``turn_loop``)
    both read their Finder's reply through it."""
    if ask_again is None or not isinstance(child_text, str) or _extract_candidates_reply(child_text) is not None:
        return child_text
    why = _candidates_block_error(child_text)
    wrong = (agent_text.message("dataset.candidates-block-unparsed", error=why) if why
             else agent_text.message("dataset.candidates-block-missing"))
    try:
        status, again = ask_again({"previousAttempt": child_text[:6000], "validationError": wrong[:2000]})
    except Exception:  # noqa: BLE001 - the first reply counts as it is
        log.warning("The Dataset Finder could not be asked again for its candidates block", exc_info=True)
        return child_text
    return again if status == "ok" and isinstance(again, str) and again.strip() else child_text


def _draft_refusal_is_correctable(refusal: str) -> bool:
    """Whether re-authoring could plausibly fix a build-service refusal.

    A malformed manifest, a bad file, a failed probe: the model can fix those.
    A permission or policy verdict is the build service's answer, not a typo —
    re-running the delegate would spend the parent's rounds arriving at the
    same refusal (memo dev/93 edge cases 31/37).
    """
    text = (refusal or "").lower()
    terminal = (
        "policy blocked", "permission", "not granted", "conflict",
        "is built-in", "already installed",
    )
    return not any(marker in text for marker in terminal)


# Bounds for the authoring delegate's reuse evidence (memo dev/94). The payload
# has to bound ITSELF: delegation._frame_inputs applies no size limit to the
# inputs body (only the child's REPLY is capped), so an account with a large
# package store would otherwise crowd the child's context.
_REUSE_EVIDENCE_MAX_PACKAGES = 40


_REUSE_EVIDENCE_MAX_TEMPLATES = 8


_REUSE_EVIDENCE_DESC_CHARS = 200


def _authoring_reuse_evidence(
    user_key: str, project_id: str, *, note: str | None = None, asker=None
) -> dict | None:
    """What already exists, for a TOOL-LESS authoring delegate (memo dev/94),
    and, under *note*, for a delegated ``package.recommend``, which has no
    catalog tool either. For a run an invited editor asked for (*asker*, the
    asker a job names, else the request's account; ``askers.editors_store``),
    what his runs can use.

    The package agent's instruction opened with "Reuse first. Before authoring
    anything, read packages.catalog … never a duplicate package", and it held
    that tool only as a direct attachment. As a DEC-046 delegate it runs
    structurally tool-less, which is the path packages are actually authored
    on, so its first instruction was unexecutable and it had no way to know:
    one weather question produced two near-identical note packages while a
    usable one sat in the user's store. The runtime therefore serves the
    evidence the instruction depends on, exactly as it already serves the
    build-request contract (dev/90 A8) and verification results (dev/67-4).

    ``installedInProject`` is CARRIED, not filtered on: both answers are
    actionable and they differ — an enlisted package means "extend or reuse
    it", an installed-but-not-enlisted one means "report it, the parent can
    enlist it" (dev/93 D4's middle rung). Collapsing them would recreate the
    one-bucket mistake that caused this.

    Returns None when there is nothing to report (or the registry is
    unreadable) — honest absence, and the delegation proceeds either way.
    """
    from utk_curio.backend.app.packages import service as packages_services

    try:
        # ONE snapshot for the whole payload (memo dev/99 R2). This used to
        # call three public readers, each of which independently resolved the
        # project lockfile and walked the package store — three spec reads and
        # three traversals to build one piece of evidence. The composite also
        # makes the payload coherent once the seed lock reaches readers: every
        # part of it then describes the same instant, instead of three
        # individually-consistent reads that can straddle a seeding pass.
        landscape = packages_services.template_landscape(
            user_key, project_id, editor_key=agents_askers.editors_store(user_key, asker),
        )
        rows = landscape["catalog"]
        # Template ids make ``mode: "extend"`` followable rather than a guess.
        # Both listings are canonical and unversioned; keyed by packageId so a
        # row can name what it would be extending.
        by_package: dict[str, list[str]] = {}
        for entry in landscape["available"] + landscape["notEnlisted"]:
            package_id = str(entry["id"]).split("/", 1)[0]
            ids = by_package.setdefault(package_id, [])
            if entry["id"] not in ids:
                ids.append(entry["id"])
    except Exception:  # a broken registry degrades to no evidence, never a 500
        log.warning(
            "Could not compose reuse evidence for project %s — the authoring "
            "delegate will run without it", project_id, exc_info=True,
        )
        return None

    packages: list[dict] = []
    for row in rows[:_REUSE_EVIDENCE_MAX_PACKAGES]:
        item = {
            "dirName": row["dirName"],
            "name": row["name"],
            "description": (row.get("description") or "")[:_REUSE_EVIDENCE_DESC_CHARS],
            "installedInProject": bool(row.get("installed")),
        }
        templates = by_package.get(row["packageId"]) or []
        if templates:
            item["templates"] = templates[:_REUSE_EVIDENCE_MAX_TEMPLATES]
        packages.append(item)
    if len(rows) > len(packages):
        log.warning(
            "Reuse evidence truncated for project %s: %d of %d packages listed",
            project_id, len(packages), len(rows),
        )
    if not packages:
        return None
    return {
        "note": note or agent_text.message("delegate.reuse-evidence"),
        # The delegate cannot read the rest: it is told how many it was not shown.
        **({"packagesElided": len(rows) - len(packages)} if len(rows) > len(packages) else {}),
        "packages": packages,
    }


#: :func:`_enriched_delegate_inputs`' *listing* when its caller read none.
_NO_LISTING = object()


def _enriched_delegate_inputs(
    user_key: str, project_id: str, loop_ctx: dict, capability: str, inputs: dict,
    *, catalog_rows: list | None = None, delegate=None, unlisted=None, listing=_NO_LISTING, check=None,
) -> dict:
    """dev/67-6: content-generation delegates get the composed node context
    appended server-side (never overwriting the model's own keys) — the child
    stops generating blind to the graph. The node resolves as
    :func:`_delegate_target_node_id` resolves it; no node, no context (honest
    absence beats a fabricated neighborhood). A new node, named by its
    ``nodeType``, is grounded as that template: a data-loading one gets its
    sources, whatever node the agent is attached to.

    *catalog_rows* is the Data Catalog listing a ``dataset.discover`` child is
    shown, when the caller has already read it (:func:`_dataset_discover_inputs`),
    and *delegate* the manifest of the child's agent, whose grants say whether
    it is handed the portals' rows too (:func:`_searches_portals`). *unlisted*,
    the ids its node names that the asker's listing holds none of, when the
    caller read them (a build's or a Solve's ask, ``dataset_resolution.initiate``);
    else, for a chat's ask, they are read here for the node it is for, by the
    same reading (``grounding.unlisted_for``), against *listing*, the listing
    as the dataflow lists it, when the caller read it with *catalog_rows*
    (``grounding._discovery_listing``, None when it could not be read), so a
    delegation reads the Data Catalog once. *check*, for the builders'
    check, is what the turn decided it is handed and whose run it waited for
    (``builders_check.decided``); without it, the check is decided and its
    run waited for here (``builders_check.inputs``)."""
    if capability == "research.verify" and "verification" not in inputs:
        # dev/67-4: DEC-046 children are structurally tool-less — the runtime
        # runs the deterministic validators and the child synthesizes over
        # REAL evidence (the researcher's own attachment runs use the web
        # tools directly).
        url = inputs.get("url") or inputs.get("endpoint")
        if isinstance(url, str) and url.strip():
            return {**inputs, "verification": verify.verify_external_source(url)}
        return inputs
    if capability == "package.recommend":
        # A tool-less recommendation recommends from the packages that exist:
        # the same rows an authoring delegate is shown, as its only candidates.
        if "existingPackages" not in inputs:
            evidence = _authoring_reuse_evidence(
                user_key, project_id, note=agent_text.message("delegate.recommend-evidence"),
                asker=loop_ctx.get("asker"))
            if evidence:
                inputs = {**inputs, "existingPackages": evidence}
        return inputs
    if capability in PACKAGE_AUTHORING_CAPABILITIES:
        # dev/90 A8: tool-less authoring delegates get the build-request
        # contract server-side — the child answers to a schema it can SEE,
        # never a shape it has to invent (the model's own keys always win).
        if "buildRequestContract" not in inputs:
            inputs = {**inputs, "buildRequestContract": _build_request_contract()}
        # dev/94: and the reuse evidence its instruction's first line depends
        # on — "read packages.catalog before authoring" names a tool a
        # delegate does not have.
        if "existingPackages" not in inputs:
            evidence = _authoring_reuse_evidence(user_key, project_id, asker=loop_ctx.get("asker"))
            if evidence:
                inputs = {**inputs, "existingPackages": evidence}
        return inputs
    if capability == "research.notes.compose":
        # dev/95 (Follow-up D) — the FIFTH runtime-supplied-inputs application
        # (dev/67-4 verification, dev/67-6 nodeContext, A8 contract, dev/94
        # existingPackages): a DEC-046 child holds no web tools and cannot
        # browse the roster, so the runtime gathers the ONE policed search,
        # offers the installed presentation templates as candidates, and
        # teaches the reply schema. Model-supplied keys always win.
        enriched = dict(inputs)
        if "searchResults" not in enriched:
            enriched["searchResults"] = _delegated_search_results(
                enriched.get("question"))
        if "notesTemplates" not in enriched:
            from utk_curio.backend.app.packages import service as packages_services

            enriched["notesTemplates"] = packages_services.presentation_templates(
                user_key, project_id)
        if "notesReplyContract" not in enriched:
            enriched["notesReplyContract"] = _notes_reply_contract()
        return enriched
    if capability == "dataset.discover":
        # dev/114 — the SIXTH runtime-supplied-inputs application (DEC-063):
        # a tool-less Dataset Finder child cannot run catalog.search or
        # discovery.search, so the runtime lists the catalog for it, searches
        # the portals for a child whose agent may search them, as the run's
        # asker, and teaches the ONE reply schema (#269's). Model-supplied
        # keys win, but for the catalog and the portals' rows: those are
        # always the runtime's.
        if unlisted is None:
            unlisted = agents_grounding.unlisted_for(
                user_key, project_id, _delegate_target_node_id(loop_ctx, inputs), asker=loop_ctx.get("asker"),
                **({} if listing is _NO_LISTING else {"items": listing}),
            )
        return _dataset_discover_inputs(user_key, project_id, inputs, catalog_rows=catalog_rows,
                                        portals=_searches_portals(delegate), asker=loop_ctx.get("asker"),
                                        lookups=loop_ctx.get("lookups"), unlisted=unlisted)
    if capability == builders_check.CAPABILITY:
        # The builders' check is handed the node's context and how a try of
        # it went just now, run before the check reads a word (builders_check).
        if check is not None:
            return check.handed()
        return builders_check.inputs(user_key, project_id, loop_ctx, inputs,
                                     _delegate_target_node_id(loop_ctx, inputs))
    if capability != "node.content.generate" or "nodeContext" in inputs:
        return inputs
    node_id = _delegate_target_node_id(loop_ctx, inputs)
    node_type = _new_node_type(inputs)
    if node_id:
        spec = projects_storage.read_spec(user_key, project_id)
        composed = node_context.compose_node_context(
            user_key, project_id, spec, node_id, reader=loop_ctx.get("asker"),
        )
        if composed is None:
            return inputs
        enriched = {**inputs, "nodeContext": composed}
        node_type = composed.get("nodeType")
    elif node_type:
        # A new node: there is no node to give the context of, and it is
        # grounded as its template, whatever node the agent is attached to.
        enriched = dict(inputs)
    else:
        return inputs
    # dev/114 — the SEVENTH application: a data-loading node's content child
    # is HANDED its grounded sources (catalog paths, the user's paths, the
    # URLs already verified) instead of guessing a filename. The paths are the
    # ones the user typed and those the dataflow's nodes read, which the
    # write's gate holds the content to: the intent is the delegating agent's words.
    if "sourceGrounding" not in enriched and source_grounding.loads_dataset(
        node_type, agents_roster._roster_templates(user_key, project_id)
    ):
        enriched["sourceGrounding"] = agents_grounding._source_grounding_inputs(
            agents_grounding._grounding_context(user_key, project_id, loop_ctx, node_type=node_type,
                                                is_data_loading=True)
        )
    return enriched


def _resolve_delegate_request(
    user_key: str, project_id: str, loop_ctx: dict, req: dict, minted: list
) -> tuple[str, str, "delegation.Resolution | None"]:
    """Resolution half of one delegateRequest (memo dev/48): ``("ok", ...)``
    with the resolution when a child run may start; otherwise the refusal /
    missing-specialist result to feed back (proposals appended to *minted*)."""
    capability = req.get("capability", "")
    manifest = loop_ctx.get("manifest")
    if manifest is None or not manifest.delegates_to:
        return "refused", agent_text.message("delegate.no-delegates"), None
    resolution = delegation.resolve(user_key, project_id, manifest, capability)
    if resolution.outcome == "ok":
        return "ok", "", resolution
    if resolution.outcome == "not-installed":
        # DEC-080 (dev/126): a REQUIRED delegate that is missing is a closure
        # the user already consented to — repaired once, here, instead of
        # stalling the conversation on an install proposal for it. A merely
        # PREFERRED delegate keeps the reviewed install lane below
        # (`REQ-ORCH-001`), unchanged.
        dependency_id = (resolution.coord or "").split("@", 1)[0]
        required_ids = {
            c.split("@", 1)[0]
            for c in delegation.required_closure(user_key, manifest)[0]
        }
        if dependency_id in required_ids and agents_lifecycle._repair_required_closure(
            user_key, project_id, loop_ctx.get("coord") or "",
            attachment_id=loop_ctx.get("attachment_id"),
        ):
            retried = delegation.resolve(user_key, project_id, manifest, capability)
            if retried.outcome == "ok":
                return "ok", "", retried
        status, text, part = agents_mint._mint_project_install(
            user_key,
            project_id,
            loop_ctx,
            resolution.coord,
            resolution.manifest.name if resolution.manifest else resolution.coord,
            capability,
        )
        if part is not None:
            minted.append(part)
        return status, text, None
    return (
        "refused",
        agent_text.message("delegate.capability-undeclared", capability=repr(capability)),
        None,
    )

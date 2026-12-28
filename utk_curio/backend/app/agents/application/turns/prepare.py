"""Preparing one turn (messages, grants, context) and persisting the exchange.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import logging

from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import contracts
from utk_curio.backend.app.agents.infrastructure import chat_capabilities
from utk_curio.backend.app.agents.infrastructure import provider_config
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.repositories import catalog_settings
from utk_curio.backend.app.agents.repositories import project_agents
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import catalog as agents_catalog
from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import lifecycle as agents_lifecycle
from utk_curio.backend.app.agents.application import run_tools as agents_run_tools
from utk_curio.backend.app.agents.application import skill_runs as agents_skill_runs
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.turns import canvas_context as agents_canvas_context
from utk_curio.backend.app.agents.application.turns import delegates as agents_delegates
from utk_curio.backend.app.agents.application.turns import examples as agents_examples
from utk_curio.backend.app.agents.application.turns import policy as agents_policy
from utk_curio.backend.app.agents.application.turns import prompts as agents_prompts
from utk_curio.backend.app.agents.application.turns import roster as agents_roster

log = logging.getLogger(__name__)


def _prepare_run(
    user_key: str,
    project_id: str,
    attachment_id: str,
    message: str,
    config: ProviderConfig,
    run_context: str | None = None,
) -> tuple[str, str | None, list, dict, bool, dict]:
    """Shared run/stream setup: resolve the attachment, its instruction (intent
    override → prompt source, dev/19), the provider messages including the
    bounded session context (dev/20), and the effective run policy (dev/24).
    Returns ``(coord, session_id, messages, run_policy, wants_title, pins,
    loop_ctx)``; ``session_id`` is None for a record without one (stateless
    fallback), ``wants_title`` is True when this message is the conversation's
    first — an untitled, never-manually-renamed attachment with no prior user
    turn — so a title should be auto-generated after the reply (memo dev/25),
    ``pins`` are the DEC-031 reproducibility pins resolved from what actually
    dispatches (memo dev/37): coord, prompt digest, intent-edited flag,
    provider/model, granted tools (dev/39), and the effective-policy snapshot
    (no secrets), and ``loop_ctx`` carries what the dev/41 tool loop needs
    (granted ids + the attachment target). A required manifest tool that
    resolves no grant refuses the run here — validation stage, before
    admission, so it consumes no quota."""
    spec, record, coord, manifest, requested_tools, instruction = _runnable(user_key, project_id, attachment_id)
    # An edited intent replaces the instruction slot only, so the preamble,
    # the configuration and every runtime-owned slot still apply
    # (contracts.compose_system).
    preamble = agents_prompts._resolve_prompt_text(user_key, coord, "system")
    configuration = (
        catalog_settings.configuration_for(user_key, manifest.config_keys())
        if manifest is not None else None
    )
    session_id = record.get("sessionId")
    if not isinstance(session_id, str):
        session_id = None
    prior = sessions.read_turns(user_key, project_id, session_id) if session_id else []
    # The skills the run lists, those it is handed for its node, those its
    # conversation loaded before, and those the message names, /<name> each
    # (skill_runs).
    run_skills = agents_skill_runs.for_chat(
        user_key, project_id, manifest, spec, record.get("target"), preamble, prior, message=message,
    )
    # Grant-less runs keep the T2 tail byte-identical; granted runs get the
    # toolRequest paragraph (memos dev/39/41). The run's map of contracts holds
    # the tools of the dataflow's packages beside Curio's (run_tools).
    held, resolved = agents_run_tools.for_chat(user_key, project_id, manifest, spec)
    dropped = sorted({req.id for req in requested_tools} - set(resolved))
    if dropped:
        renamed = any(t.startswith("datalake.") for t in dropped)
        log.warning("Agent %s runs without tools Curio does not have: %s%s", coord, ", ".join(dropped),
                    " (the datalake.* tools are discovery.* now)" if renamed else "")
    # skill.read exactly when the run lists skills, whatever the manifest asks.
    granted = agents_skill_runs.grants(resolved, run_skills)
    runtime_blocks = _roster_blocks(user_key, project_id, manifest, granted)
    # Worked examples: the shipped dataflows closest to this run, for an
    # agent that takes them. Chosen per run, so they ride the runtime slot
    # beside the roster and the cached preamble stays fixed.
    runtime_blocks.append(agents_examples.attached_block(coord, spec, record.get("target"), message))
    # A Dataset Finder on a loader is told in its own chat what every ask of
    # it is told: the ids the loader names that the asker's listing holds none of.
    runtime_blocks.append(agents_delegates.finders_own_inputs(user_key, project_id, manifest, record.get("target")))
    # Delegation (dev/48, DEC-046): offered only when the manifest names
    # delegates that resolve to visible definitions — server-resolved, never
    # the manifest's raw list. Each capability is offered under the name of
    # the agent this dataflow would run for it.
    entries: list = []
    if manifest is not None and manifest.delegates_to:
        entries = delegation.offered_capability_entries(
            user_key, set(project_agents.project_agents(spec)), manifest,
        )
    native_tools = _native_tools_for(config, user_key, granted, entries, run_skills.names, held)

    def compose(*, native: bool) -> dict:
        """The run's system turn for one protocol, its skills as they are now."""
        return _system_content(preamble, instruction, configuration, granted, runtime_blocks, entries,
                               native=native, run_skills=run_skills, held=held)

    fenced_system = compose(native=False)
    system = compose(native=True) if native_tools else fenced_system
    # What the dataflow can use, for a run that can write a node's code: data
    # the run reads beside the canvas context, never a runtime-owned slot. Its
    # datasets are read once a turn, and the turn's delegated runs reuse them.
    dataflow_datasets = (
        agents_dataflow_block.read_datasets(project_id)
        if agents_dataflow_block.writes_code(granted, manifest) else None
    )
    dataflow_block = agents_dataflow_block.for_chat_run(
        user_key, project_id, spec, record.get("target"), granted, manifest=manifest, datasets=dataflow_datasets,
    )
    selections = agents_canvas_context.selections(manifest, run_context)
    # The dataflow's graph joins the context for the reads that take it,
    # read on the server from the dataflow as it is now (canvas_context).
    run_context = agents_canvas_context.compose(user_key, project_id, manifest, record.get("target"), run_context)
    messages = _messages(system, prior, run_context, message, dataflow_block)
    wants_title = (
        not record.get("title")
        and not record.get("titleEdited")
        and not any(t.get("role") == "user" for t in prior)
    )
    run_policy = agents_policy._run_policy(user_key, project_id, coord, spec, record)
    pins = _run_pins(coord, manifest, record, config, granted, run_policy, configuration,
                     protocol=("native" if native_tools else "fenced") if granted or entries else None)
    if run_skills.pins():
        pins["skills"] = run_skills.pins()
    loop_ctx = {
        "granted": granted,
        # The run's map of tool contracts, by which its calls are read and run.
        agents_run_tools.CONTRACTS: held,
        "target": record.get("target"),
        "attachment_id": attachment_id,
        "session_id": session_id,
        # Delegation context (dev/48): the parent's identity + manifest for
        # delegatesTo resolution inside the loop.
        "coord": coord,
        "manifest": manifest,
        # The capabilities the run is offered to delegate, which make a block
        # of the model's a delegation to correct, as a granted tool makes one a
        # tool request (tool_rounds._handle_tool_reply).
        "delegable": [capability for capability, _name in entries],
        # The tool protocol (_RunConversation): the native tools offered, and
        # the fenced system turn a refusal of them falls back to.
        "native_tools": native_tools,
        "fenced_system": fenced_system,
        # #867: a follow-up such as "go ahead" acts on what this message asked.
        "previous_message": _previous_user_text(prior),
        # The dataflow's datasets the block was composed with, which the
        # dataflow blocks of this turn's delegated runs reuse (None: not read).
        "dataflow_datasets": dataflow_datasets,
        # What the asker selected in charts and maps, by their message, whose
        # rows node.output.read reads (output_rows; None: told of none).
        "selections": selections,
        # The run's skills: what skill.read loads from and records loading.
        "skills": run_skills,
        # The run's system turn, composed again once the pick for its message
        # added to those skills (skill_picks), after the turn is admitted, and
        # what was said before the message, which that pick reads.
        "compose": compose,
        "last_exchange": sessions.last_exchange(prior),
        # Who wrote the message, which its turn names (askers.writer).
        "writer": agents_askers.writer(),
    }
    return coord, session_id, messages, run_policy, wants_title, pins, loop_ctx


def check_runnable(user_key: str, project_id: str, attachment_id: str) -> None:
    """What an ask is checked for in the request that asks, before its turn
    waits or runs: the attachment is there (404), and its agent has every tool
    it requires and an instruction (422). The turn checks them again when it
    starts (:func:`_prepare_run`)."""
    _runnable(user_key, project_id, attachment_id)


def _runnable(user_key: str, project_id: str, attachment_id: str) -> tuple:
    """The spec, the attachment record, its coord, its manifest, the tools it
    asks for and its instruction, refused when the agent lacks a required
    tool or an instruction (422)."""
    spec, record, coord = _resolve_run_target(user_key, project_id, attachment_id)
    manifest = agents_catalog._resolve_definition(user_key, coord)
    requested_tools = manifest.tools if manifest is not None else []
    missing = tools.missing_required(requested_tools, agents_run_tools.held_by_agent(manifest))
    if missing:
        raise AgentServiceError(
            f"required tool{'' if len(missing) == 1 else 's'} not available for this agent: "
            f"{', '.join(sorted(missing))}", 422
        )
    instruction = record.get("intent") or agents_prompts._resolve_instruction_text(user_key, coord)
    if instruction is None:
        raise AgentServiceError(
            f"no instruction prompt available for {coord!r} (not materialized)", 422
        )
    return spec, record, coord, manifest, requested_tools, instruction


def _previous_user_text(prior: list) -> str | None:
    """The text of the user's turn before this run's message, or None."""
    for turn in reversed(prior or []):
        if (
            isinstance(turn, dict) and turn.get("role") == "user"
            and isinstance(turn.get("text"), str) and not turn.get("error")
        ):
            return turn["text"]
    return None


def _resolve_run_target(user_key: str, project_id: str, attachment_id: str) -> tuple[dict, dict, str]:
    """The spec, the attachment record and its coord — after DEC-080 (dev/126): a project whose
    lockfile predates this agent's requiresAgents declaration gets it completed HERE, before the
    messages are composed, so the run resolves its required delegates instead of stalling on a
    reviewed install for one of them."""
    spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
    record = agents_spec_reads._record_or_404(spec, attachment_id)
    coord = record.get("coord", "")
    if agents_lifecycle._repair_required_closure(user_key, project_id, coord, attachment_id=attachment_id):
        spec = agents_spec_reads._read_spec_or_404(user_key, project_id)
        record = agents_spec_reads._record_or_404(spec, attachment_id)
    return spec, record, coord


def _roster_blocks(user_key: str, project_id: str, manifest, granted: list) -> list:
    """The runtime blocks a run's grants earn: the live template roster (dev/48, dev/52, dev/93)
    and, for a run that can enlist, what the user owns but this project has not enlisted (dev/93 D4)."""
    runtime_blocks: list[str | None] = []
    # Reuse-first (dev/48; plans too, dev/52): a grant that can put a template
    # on the canvas, into the project, or author a new one carries the live
    # template roster, composed fresh per run from the packages registry — the
    # prompt bytes never bake in template ids, and the model is never left to
    # guess. dev/93 commit 4 widened this from node.create/dataflow.plan.write
    # to package.install and package.draft.apply so it covers every agent that
    # declares the `installedTemplates` read, which let the duplicate
    # client-side roster be retired: an authoring agent especially needs to see
    # what already exists, since not seeing it is how one weather question
    # produced two near-identical note packages.
    if not agents_roster.ROSTER_GRANTS.isdisjoint(granted):
        # dev/99 R1.1: ONE snapshot feeds both halves of the roster. Fetching
        # them separately left the two lists able to describe different
        # instants — a package could appear as "not enlisted" in one and be
        # missing from the other — which is the tear the composite exists to
        # remove.
        from utk_curio.backend.app.packages import service as packages_services

        try:
            # An invited editor's chat lists what his runs can use (askers.editors_store).
            landscape = packages_services.template_landscape(
                user_key, project_id, editor_key=agents_askers.editors_store(user_key),
            )
        except Exception as exc:  # a broken registry degrades to no listing, not a 500
            # dev/105: but never SILENTLY — a vanished roster is the dev/93 D2
            # failure shape (a swallowed cause surfacing layers away as "that
            # template is not available"), so the cause is logged here.
            log.warning(
                "Template roster unavailable for project %s (%s: %s) — run "
                "proceeds without it", project_id, type(exc).__name__, exc,
            )
            landscape = None
        templates_block = agents_roster._available_templates_block(
            project_id, landscape,
            notes_agent="research.notes.compose" in (
                getattr(manifest, "capability_ids", None) or []
            ),
        )
        runtime_blocks.append(templates_block)
        # dev/93 D4: the second half of the roster — what the user owns but
        # this project has not enlisted — goes only to a run that can act on
        # it. Offering it without the grant would name a door the model
        # cannot open, which is how the Researcher ended up authoring a
        # duplicate package instead.
        if "package.install" in granted:
            runtime_blocks.append(agents_roster._enlistable_templates_block(
                project_id, landscape, agents_roster._TEMPLATES_BLOCK_MAX_ENTRIES
            ))
    return runtime_blocks


def _system_content(preamble, instruction, configuration, granted: list, runtime_blocks: list, entries: list,
                    *, native: bool, run_skills=None, held: tools.Contracts | None = None) -> dict:
    """The system message for one protocol: the two differ only in how a tool or a delegate is asked for.
    The run's skills (``skill_runs``) take the slots after the preamble: the catalog, then the skills it holds.
    *held* is the run's map of contracts, by which its tools are told."""
    blocks = list(runtime_blocks)
    if entries:
        blocks.append(content.delegation_instruction(entries, native_tools=native))
    return contracts.system_message(contracts.compose_system(
        preamble=preamble,
        skill_catalog=agents_skill_runs.catalog_text(run_skills) if run_skills is not None else None,
        skills=agents_skill_runs.skills_text(run_skills) if run_skills is not None else None,
        instruction=instruction,
        configuration=configuration,
        tool_protocol=content.tail_instruction(
            tools.grant_descriptions(granted, held), native_tools=native
        ),
        runtime=blocks,
    ))


def _messages(system: dict, prior: list, run_context: str | None, message: str,
              dataflow_block: str | None = None) -> list[dict]:
    """The provider messages: the system turn, the bounded session context, the dataflow block
    when the run has one (``application/dataflow_block.py``: what this dataflow can use, composed
    fresh for each send and never persisted, like the canvas context), the ephemeral grounded
    context (memo dev/44: the client-composed live-canvas inputs ride ONE provider message per
    send, recomputed fresh each time, never persisted, never replayed; absent, the turn is as
    before), and the message."""
    context_block = agents_policy._bounded_context(run_context)
    return [
        system,
        *sessions.context_messages(prior),
        *([agents_dataflow_block.message(dataflow_block)] if dataflow_block else []),
        *(
            [{"role": "user", "content": f"{agents_policy.context_frame()}\n{context_block}"}]
            if context_block
            else []
        ),
        {"role": "user", "content": message},
    ]


def _run_pins(coord: str, manifest, record: dict, config: ProviderConfig, granted: list, run_policy: dict,
              configuration, *, protocol: str | None) -> dict:
    """The DEC-031 reproducibility pins resolved from what actually dispatches (memo dev/37)."""
    return {
        "coord": coord,
        # The coordinate names a major; the version says which one ran.
        "version": manifest.version if manifest is not None else None,
        "promptSha256": agents_prompts._prompt_digest(manifest),
        "intentEdited": bool(record.get("intent")),
        "provider": config.api_type,
        "model": config.model,
        # Which LLM configuration answered, never its key.
        "llm": provider_config.llm_pin(config),
        # Granted tool ids (dev/39): requested ∩ registry ∩ policy.
        "tools": granted,
        "policy": run_policy["policy_pins"],
        **agents_prompts._configuration_pin(configuration),
        # How the run asks for a tool or a delegate, when it can ask at all.
        **({"toolProtocol": protocol} if protocol else {}),
    }


def _native_tools_for(
    config: ProviderConfig, user_key: str, granted: list, entries: list, skills: list | None = None,
    held: tools.Contracts | None = None,
) -> list | None:
    """The run's tools and delegates as native tools, when its LLM
    configuration calls tools natively (``chat_capabilities``); None puts the
    run on the fenced protocol. A run with nothing to call asks nothing.
    ``skill.read`` takes the names of *skills*, the skills the run lists, and
    *held* is the run's map of contracts."""
    if not granted and not entries:
        return None
    try:
        protocol = chat_capabilities.chat_capabilities(config, user_key).protocol
    except Exception as exc:  # the question never fails a run: it runs fenced
        log.warning("Could not tell whether %s calls tools natively (%s: %s); using the fenced protocol",
                    config.model, type(exc).__name__, exc)
        return None
    if protocol != "native":
        return None
    return tools.native_tools(granted, [capability for capability, _ in entries], skills=skills, held=held)


def _persist_exchange(
    user_key: str,
    project_id: str,
    session_id: str | None,
    attachment_id: str,
    message: str,
    reply: str,
    *,
    error: bool = False,
    execution: dict | None = None,
    parts: list | None = None,
    writer: dict | None = None,
) -> None:
    """Persist one exchange to the session (no-op without a session id). Error
    markers are display-only history, excluded from future context (dev/20).
    The execution record (dev/37) and content parts (dev/39) ride the agent
    turn; *writer*, who wrote the message, rides the user turn. The exchange
    is the turn's own, whose events reach every tab that follows the chat
    (``turn_jobs``), so the room is told nothing more of it."""
    if session_id is None:
        return
    sessions.append_turns(
        user_key,
        project_id,
        session_id,
        attachment_id,
        [
            sessions.make_turn("user", message, by=writer),
            sessions.make_turn("agent", reply, error=error, execution=execution, content=parts),
        ],
        told_by_its_ask=True,
    )

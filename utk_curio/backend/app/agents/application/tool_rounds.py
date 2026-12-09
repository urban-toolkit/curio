"""Tool and plan reply handling inside a turn: round caps, refusals, correction messages, and read-tool execution.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import json as _json
import logging
import re
import time
import traceback

from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.infrastructure import chat_capabilities
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.infrastructure.providers import ToolCall
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import skill_runs as agents_skill_runs
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects import editor_requests as projects_editor_requests
from utk_curio.backend.app.projects import storage as projects_storage

log = logging.getLogger(__name__)


def _plan_correction_message(errors: list[str], *, native: bool = False) -> dict:
    """The corrective round's feedback (dev/54): precise, model-actionable,
    and explicit that the invalid block never reached the user. A run on
    native tools is asked for the plan as a call instead of a block."""
    if native:
        fence = agent_text.message("tool-round.plan-fence")
        listed = "\n".join(f"- {e}" for e in [e for e in errors if e != fence][:10])
        return {
            "role": "user",
            "content": agent_text.message(
                "tool-round.plan-invalid-native", plan_tool=tools.wire_name('dataflow.plan.write'), listed=listed,
            ),
        }
    listed = "\n".join(f"- {e}" for e in errors[:10])
    return {
        "role": "user",
        "content": agent_text.message("tool-round.plan-invalid", listed=listed),
    }


def _tool_failure(tool_id: str, loop_ctx: dict, exc: Exception) -> str:
    """What a tool that raised *exc* answers the model, a read, or a mint
    before anything it can change moved (:func:`_changed_since`): the read
    tools' words for a failure (``tools.execute_read_tool``), so the chat
    turn goes on. Called in the ``except`` that took *exc*, it logs the
    traceback as a failed turn's is logged, so a bug in a mint still shows:
    the job's key scope takes every key out of the line
    (``sink_keys.install_log_scrub``), and a refusal of an address says only
    the host and the policy's reason, its address kept as data
    (``EgressRefused``)."""
    log.error("tool %s of attachment %s failed:\n%s", tool_id, loop_ctx.get("attachment_id"), traceback.format_exc())
    return agent_text.message("tools.tool-failed", exc=exc)


#: No mint ran yet, so nothing of one can have changed (:func:`_execute_tool_request`).
_UNREAD = object()


def _mint_marks(user_key: str, project_id: str, loop_ctx: dict, tool_id: str) -> tuple | None:
    """What a mint of the chat's attachment, of the tool *tool_id*, can
    change, as it stands now, read before the mint runs and again once it
    raised (:func:`_changed_since`):

    * the dataflow: where its doc's log ends (``dataflow_docs.log_end_of``),
      which every change to the doc moves as it lands, one that only deletes
      among them, and which stays moved when the spec file's write after it
      fails;
    * what lives beside the doc, such as the attachment's proposals: the spec
      file's revision and the file itself, which every write of it replaces
      (``storage.write_spec``);
    * the requests an invited editor asks the owner for, of every kind, kept
      in one file beside the spec (``editor_requests.REQUESTS_FILE``), which
      every write of it replaces: an editor's write of a loader files one
      (``loader_datasets.before_a_write``), and the owner's settles or files
      one (``loader_datasets.after_a_write``);
    * for a tool whose work is a proposal, any but ``changes.CHANGE_TOOLS``,
      the statuses of the proposals in the chat's transcript, where a later
      reply's proposal supersedes those before it (``store._store_proposal``).
      A change stores no proposal, so its marks never read the transcript.

    A draft's build is not among them: a second call of the same draft
    re-attaches to its job and its staged artifact (``jobs.create_job``).
    None when one of them could not be read."""
    try:
        folder = projects_storage.project_dir(user_key, project_id)
        return (
            dataflow_docs.log_end_of(user_key, project_id),
            projects_storage.spec_revision(user_key, project_id),
            _file_mark(folder / projects_storage.SPEC_FILE),
            _file_mark(folder / projects_editor_requests.REQUESTS_FILE),
            () if tool_id in agents_changes.CHANGE_TOOLS
            else _proposal_statuses(user_key, project_id, loop_ctx.get("session_id")),
        )
    except Exception:  # noqa: BLE001 - a mark that could not be read rules no change out
        log.warning("what a mint can change in dataflow %s could not be read", project_id, exc_info=True)
        return None


def _file_mark(path) -> tuple | None:
    """The file at *path* as it stands, by what a write through a temporary
    file moved over it changes: its inode, its size and the time of its last
    write. None when there is none."""
    try:
        status = path.stat()
    except FileNotFoundError:
        return None
    return status.st_ino, status.st_size, status.st_mtime_ns


def _proposal_statuses(user_key: str, project_id: str, session_id) -> tuple:
    """Each proposal of the chat *session_id* with its status, in order."""
    try:
        turns = sessions.read_turns(user_key, project_id, session_id)
    except sessions.SessionError:
        return ()  # no chat by that id: no proposal of it
    return tuple(
        (part.get("proposalId"), part.get("status"))
        for turn in turns for part in turn.get("content") or []
        if isinstance(part, dict) and part.get("type") == "proposal"
    )


def _changed_since(marks, user_key: str, project_id: str, loop_ctx: dict, tool_id: str) -> bool:
    """Whether anything a mint of the tool *tool_id* can change moved since
    *marks* were read (:func:`_mint_marks`), a co-editor's change meanwhile
    among them. A mark that could not be read, then or now, counts as moved:
    only a mint known to have changed nothing answers with its failure."""
    if marks is None:
        return True
    now = _mint_marks(user_key, project_id, loop_ctx, tool_id)
    return now is None or now != marks


def _mint_plan_block(user_key: str, project_id: str, loop_ctx: dict, plan) -> tuple[str, str, dict | None]:
    """A plan's block, minted by the mint its ``dataflow.plan.write`` call
    runs, with the call's check of what that mint changed
    (:func:`_execute_tool_request`). A mint that raises before anything it
    can change moved (:func:`_changed_since`) answers ``error`` with a
    tool's failure (:func:`_tool_failure`), which the model is answered with
    as for the plan's call that failed (``turn_loop``). One that raises once
    its plan began to land raises: the chat turn ends, as before, so no step
    lands twice. Landed or failed, the block adds no call to the run's record
    (``tool_calls``) and no line of a call to the chat (the ``tool_*``
    events): only the call form does."""
    marks = _mint_marks(user_key, project_id, loop_ctx, "dataflow.plan.write")
    try:
        return agents_plans._mint_dataflow_plan(user_key, project_id, loop_ctx, plan)
    except Exception as exc:  # noqa: BLE001 - a plan that changed nothing answers with its failure
        if _changed_since(marks, user_key, project_id, loop_ctx, "dataflow.plan.write"):
            log.warning("the plan of attachment %s raised once it began to land; the turn ends",
                        loop_ctx.get("attachment_id"))
            raise
        return "error", _tool_failure("dataflow.plan.write", loop_ctx, exc), None


def _handle_plan_reply(
    user_key: str,
    project_id: str,
    loop_ctx: dict,
    reply: str,
    parts: list,
    minted: list,
    rounds_used: int,
) -> tuple[str, list]:
    """In-loop plan handling (dev/52 mint, dev/54 correction rounds).

    Returns ``(kind, payload, visible_override)``: ``("none", parts, None)``:
    not a plan situation (ungranted agents keep the informational part;
    generic fail-open untouched); ``("mint", parts, override?)``: the
    plan landed (its change card appended to *minted*; the override strips a
    scanned fence block from the persisted text, dev/56); ``("correct", errors,
    None)``: feed the errors back and re-round (shares the MAX_TOOL_ROUNDS
    budget); ``("cap", parts+card, None)``: budget exhausted, fail loudly,
    never silently. ``("failed", [text], None)``: the plan's mint raised
    before anything it can change moved (:func:`_mint_plan_block`), so its
    failure is what the model is answered with, never a plan to correct,
    since the plan was not invalid: ``turn_loop`` answers the model as
    ``_tool_round`` answers the plan's call that failed, though the block
    adds no call to the run's record and no line of a call to the chat."""
    if "dataflow.plan.write" not in loop_ctx.get("granted", []):
        return "none", parts, None
    fence_guidance = agent_text.message("tool-round.plan-fence")
    plan_part = next((p for p in parts if p.get("type") == "dataflowPlan"), None)
    if plan_part is not None:
        status, error_text, part = _mint_plan_block(user_key, project_id, loop_ctx, plan_part)
        if part is not None:
            minted.append(part)
            return "mint", [p for p in parts if p is not plan_part], None
        if status == "error":
            return _plan_failed(error_text, parts, rounds_used)
        errors = [error_text]
    else:
        _, tail_body = content.split_tail(reply)
        errors = content.plan_tail_diagnosis(tail_body)
        if not errors:
            # No terminal-tail attempt: the fence-agnostic scanner (dev/56):
            # models emit ```json / bare fences, often mid-reply.
            stripped, raw = content.extract_plan_attempt(reply)
            if raw is None:
                return "none", parts, None  # genuinely not a plan attempt
            if isinstance(raw, str):
                errors = (content.plan_tail_diagnosis(raw) or []) + [fence_guidance]
            else:
                plan, plan_errors = content.parse_dataflow_plan_verbose(raw)
                if not plan_errors:
                    status, error_text, part = _mint_plan_block(user_key, project_id, loop_ctx, plan)
                    if part is not None:
                        minted.append(part)
                        # The plan's card is its home: the raw JSON block is
                        # stripped from the persisted text.
                        return "mint", parts, stripped
                    if status == "error":
                        return _plan_failed(error_text, parts, rounds_used)
                    errors = [error_text, fence_guidance]
                else:
                    errors = plan_errors + [fence_guidance]
    if rounds_used < MAX_TOOL_ROUNDS:
        return "correct", errors, None
    card = _plan_cap_card(errors)
    return "cap", [p for p in parts if p.get("type") != "dataflowPlan"] + [card], None


def _plan_failed(text: str, parts: list, rounds_used: int) -> tuple[str, list, None]:
    """A plan block whose mint failed, *text* its failure: below the cap,
    what the model is answered with for the next round, as for the plan's
    call that failed (``"failed"``); at the cap, its card, as the plan's call
    that fails on its last try gets (``turn_loop.AttachmentTurn._tool_round``)."""
    if rounds_used < MAX_TOOL_ROUNDS:
        return "failed", [text], None
    return "cap", [p for p in parts if p.get("type") != "dataflowPlan"] + [_plan_cap_card([text])], None


def _plan_cap_card(errors: list[str]) -> dict:
    """The visible outcome of a plan whose last try, after every correction
    round, was still invalid (dev/54), whether a block, a request or a native
    call made it."""
    return {
        "type": "card",
        "kind": "error",
        "title": "Plan could not be made",
        "lines": [e[:300] for e in errors[:10]],
    }


def _is_plan_request(loop_ctx: dict, req: dict) -> bool:
    """Whether *req* is the run's plan made as a request: a native call of
    dataflow.plan.write, or the toolRequest form a fenced reply may use
    (dev/55). It gets a plan block's tries (dev/54): an invalid one is a
    correction round while rounds remain, and the try after the last
    correction lands or ends in :func:`_plan_cap_card`."""
    return (
        req.get("type") == "toolRequest"
        and req.get("tool") == "dataflow.plan.write"
        and "dataflow.plan.write" in (loop_ctx.get("granted") or [])
    )


def _is_plan_call(loop_ctx: dict, call: ToolCall) -> bool:
    """Whether the native *call* is of the run's plan, readable or not."""
    return _is_plan_request(loop_ctx, {"type": "toolRequest", "tool": tools.tool_id_of(call.name)})


def _tool_correction_message(errors: list[str], *, native: bool = False) -> dict:
    """The corrective round's feedback for a tool request (#245) — the
    ``_plan_correction_message`` twin: precise, model-actionable, and explicit
    that the invalid block never reached the user. A run on native tools is
    asked for a call instead of a block."""
    if native:
        fence = agent_text.message("tool-round.tool-fence")
        listed = "\n".join(f"- {e}" for e in [e for e in errors if e != fence][:10])
        return {
            "role": "user",
            "content": agent_text.message("tool-round.tool-invalid-native", listed=listed),
        }
    listed = "\n".join(f"- {e}" for e in errors[:10])
    return {
        "role": "user",
        "content": agent_text.message("tool-round.tool-invalid", listed=listed),
    }


def _tool_cap_card(errors: list[str], *, title: str = "Request not made") -> dict:
    """The visible outcome of a request attempt that never became a request
    the runtime could run.

    Distinct from :func:`_round_cap_cutoff_card`, which reports a *valid*
    request dangling at the round cap. This one reports a tool request the
    runtime could never parse, whatever its tool (a change, an install or a
    read), or a delegation it could never make (*title* says which), and it is
    the ONLY thing the user sees of that block: see ``_handle_tool_reply`` for
    why the raw JSON is dropped.
    """
    return {
        "type": "card",
        "kind": "error",
        "title": title,
        "lines": [e[:300] for e in errors[:10]],
    }


def _requested_tool_of(payload: object) -> str | None:
    if isinstance(payload, dict) and isinstance(payload.get("tool"), str):
        return payload["tool"]
    return None


def _handle_tool_reply(
    loop_ctx: dict,
    reply: str,
    parts: list,
    rounds_used: int,
) -> tuple[str, list, str | None, dict | None]:
    """In-loop toolRequest recovery (#245) — the dev/56 fence-agnostic scan and
    the dev/54 correction rounds that plans already have, for tool requests,
    and for a delegation's ``delegateRequest`` the same way.

    Consulted ONLY after ``extract_content`` produced no request and
    ``_handle_plan_reply`` returned ``"none"``, so every existing path is
    byte-unchanged. ``extract_content`` itself is not touched: recovery lives
    here, exactly as ``extract_plan_attempt`` does for plans.

    Returns ``(kind, payload, visible_override, request)``:
    ``("none", parts, None, None)`` — not a request attempt, generic fail-open
    applies; ``("request", parts, stripped, req)`` — recovered, and the caller
    runs it through the ordinary request path (grant check, mint, and round
    accounting all unchanged); ``("correct", errors, None, None)`` — feed the
    errors back and re-round (shares the MAX_TOOL_ROUNDS budget, since a
    correction costs a real provider call); ``("cap", parts+card, stripped,
    None)`` — budget exhausted: fail loudly, never silently.
    """
    granted = loop_ctx.get("granted") or []
    # The capabilities the run may delegate: a delegation names one, as a tool
    # request names a granted tool.
    delegable = loop_ctx.get("delegable") or []
    if not granted and not delegable:
        # A run with no tools and no delegates cannot be attempting either: an
        # agent quoting the protocol keeps the pre-#245 fail-open behaviour exactly.
        return "none", parts, None, None

    def _claimed(payload: object) -> bool:
        """A request is ours to correct only when it names a GRANTED tool, or,
        for a delegation, a capability the run may delegate.

        Without this the runtime would 'correct' a model that merely echoed
        the literal ``{"tool": "<tool id>", "params": {}}`` out of the tail
        instruction (valid JSON) and burn rounds on nothing.
        """
        delegation = payload.get("delegateRequest") if isinstance(payload, dict) else None
        if isinstance(delegation, dict):
            return delegation.get("capability") in delegable
        tool = _requested_tool_of(payload)
        return tool is not None and tool in granted

    def _names_ours(text: str, delegation: bool) -> bool:
        """Whether broken JSON names a granted tool or, for a delegation, a
        capability the run may delegate, so a malformed block about something
        else stays the model's text."""
        return any(f'"{name}"' in text for name in (delegable if delegation else granted))

    visible_override: str | None = None
    fence_guidance = agent_text.message("tool-round.tool-fence")

    _, tail_body = content.split_tail(reply)
    errors = content.tool_tail_diagnosis(tail_body)
    delegation = bool(errors) and '"delegateRequest"' in tail_body
    if errors:
        try:
            payload = _json.loads(tail_body)
        except (ValueError, TypeError):
            payload = None
        if delegation:
            if not (_claimed(payload) if isinstance(payload, dict) else _names_ours(tail_body, True)):
                return "none", parts, None, None
        else:
            tool = _requested_tool_of(payload.get("toolRequest")) if isinstance(payload, dict) else None
            if tool is not None and tool not in granted:
                return "none", parts, None, None
    else:
        # No terminal-tail attempt (or a valid one, which never reaches here):
        # scan every fence, wherever the model put it.
        stripped, raw = content.extract_tool_request_attempt(reply)
        if raw is None:
            return "none", parts, None, None
        if isinstance(raw, str):
            # Broken JSON: claim it only when it names what the run holds.
            delegation = '"delegateRequest"' in raw
            if not _names_ours(raw, delegation):
                return "none", parts, None, None
            errors = (content.tool_tail_diagnosis(raw) or []) + [fence_guidance]
        else:
            if not _claimed(raw):
                return "none", parts, None, None
            delegation = "delegateRequest" in raw
            request, request_errors = (
                content.parse_delegate_request_verbose(raw["delegateRequest"]) if delegation
                else content.parse_tool_request_verbose(raw)
            )
            if request is not None:
                return "request", parts, stripped, request
            errors = request_errors + [fence_guidance]
        visible_override = stripped

    if rounds_used < MAX_TOOL_ROUNDS:
        return "correct", errors, None, None
    # The cap. Unlike a plan tail (dev/54 releases it — a plan is a spec the
    # user can read), a mutate request's params are an entire source file:
    # releasing it IS the bug this fixes (#245 — 60KB of Python rendered as
    # chat prose under an Apply button that never existed). The model's own
    # prose still shows; only the machine block drops, and the card names
    # precisely why, which is more actionable than the JSON ever was.
    if visible_override is None:
        visible_override, _ = content.split_tail(reply)
    card = _tool_cap_card(errors, title="Delegation not made" if delegation else "Request not made")
    return "cap", list(parts) + [card], visible_override, None


# How many tool executions one run may make that spend a round (memo dev/41).
# A runtime constant until someone needs to tune it.
# dev/73: 3, the Node Builder's documented modify flow (read the node →
# delegate generation → write the node) is a three-round sequence; 2 forced
# models that follow their instructions to answer in prose instead of writing.
# A plan's last try, in the call after the last round, is judged too, as a
# plan block in the reply after the last round is (``_is_plan_request``).
#
# The calls of the model one turn's loop makes: one before each round, one
# before each execution that spends none (``skill_runs.FREE_READS`` skill
# reads, MAX_REFUSED_ROUNDS parameter refusals and FREE_WEB_READS web reads
# that worked, a turn), the last round's call, that call once more when its
# reply left no answer (a call written as text, or no text at all:
# ``turn_loop.AttachmentTurn._asks_again``, once a turn), and the same call
# again on the fenced protocol when the endpoint refuses the native tools
# (``NativeToolsRefused``, once). So at most MAX_TOOL_ROUNDS +
# skill_runs.FREE_READS + MAX_REFUSED_ROUNDS + FREE_WEB_READS + 3 calls, 16
# today. The conversation's title, a delegate's own run and a request the
# provider layer sends again (``providers._asked_with_room``,
# ``_ask_for_stream``) are not among them.
MAX_TOOL_ROUNDS = 3


# dev/105 D2: a PARAMETER refusal — the mint rejected the request's params
# before touching any store, provider, or delegate — is a millisecond
# round-trip that produced exactly the correction the model needs. It does
# not spend a MAX_TOOL_ROUNDS round (that budget is provider cost; a refusal
# costs none) — up to this many per run, after which refusals count as rounds
# again so a model that never corrects still hits the dev/73 cap and its
# cutoff card. The live failure this fixes: search + two refusals = cap, and
# the reuse ladder's last rung (AUTHOR) was unreachable no matter what the
# model decided next.
MAX_REFUSED_ROUNDS = 2


# A web read that worked (``_web_read_worked``) does not spend a
# MAX_TOOL_ROUNDS round either, up to this many a turn, as a skill read does
# not (``skill_runs.FREE_READS``). The owner's call, 11-25: "tasks that search
# and read pages should get more than 3 tool rounds". In the SearXNG proving
# run 45671908088 (DeepSeek, the Researcher), research-notes case 3 called
# web.search, web.fetch and web.fetch, each of which worked, and then had no
# round left to write its notes; 12 of research-notes' 18 runs and 15 of
# fact-checking's 18 reached the cap on their third web read, so three reads
# is where the cap stopped them, not what they needed. Four is the egress
# budget's own number (``egress.MAX_CALLS_PER_RUN``, the web calls a run may
# make, which its instructions state): every web read a turn may make is free
# while it works, and the turn's rounds are left for what the reads were for,
# such as one note per finding. A web read that failed (a search its provider
# answered with an empty answer, a page that is not JSON or not with 200, a
# page read that answered other than 200, the egress policy's refusal, a
# timeout, a provider it could not reach) spends a round as before, so a dead
# provider cannot keep a turn going, and
# one refused for its params is a parameter refusal (MAX_REFUSED_ROUNDS),
# which gives back its web call (``_execute_tool_request``).
FREE_WEB_READS = 4

#: The web reads (FREE_WEB_READS).
_WEB_READS = ("web.search", "web.fetch")


def _web_read_worked(tool_id: str, status: str, text: object) -> bool:
    """Whether *tool_id*'s call was a web read that worked: a search its
    provider answered with 200 and JSON, its rows or none (any other answer
    is an ``error``, ``tools._execute_web_search``), or a page that answered
    200 (its result is ``ok`` whatever the page answered, and holds the
    answer's ``status``, ``tools._execute_web_fetch``). A result the
    tool-result cap cut reads as not worked."""
    if tool_id not in _WEB_READS or status != "ok":
        return False
    if tool_id == "web.search":
        return True
    try:
        return _json.loads(str(text)).get("status") == 200
    except (ValueError, AttributeError):
        return False


class ParamRefusal(str):
    """The typed marker for a parameter refusal's text (dev/105 D2).

    A ``str`` subclass so every existing consumer — the tool-result message,
    the execution record, tests asserting on the text — sees a plain string;
    only the loop's round accounting asks ``isinstance``. A refusal caused by
    a broken store/catalog/spec is deliberately NOT one of these: that cost
    real work and must keep counting as a round so a dead store cannot loop.
    """


def _refuse_params(text: str) -> tuple[str, str, None]:
    """``("refused", ParamRefusal(text), None)`` — the mint return for a
    request the model can fix by changing its params."""
    return "refused", ParamRefusal(text), None


# The mutate tools _mint_proposal dispatches (dev/73): a request for one of
# these dangling at the round cap is a cut-off change or install, surfaced
# as an error card, never silently dropped under the reply's confident prose.
MUTATE_PROPOSAL_TOOLS = frozenset({
    "node.content.write",
    "node.settings.write",
    "node.create",
    "dataset.install",
    "discovery.acquire",
    "package.install",  # dev/84
    "package.draft.apply",  # dev/89
    "dataflow.plan.write",
})


def _round_cap_cutoff_card(tool: str) -> dict:
    """The visible outcome of a mutate toolRequest dropped at the round cap."""
    return {
        "type": "card",
        "kind": "error",
        "title": "Request cut off",
        "lines": [
            f"the run hit its tool-round limit before the {tool} request "
            "could be made: ask the agent to continue",
        ],
    }


#: The tools that spend the per-run web budget. ``discovery.sources`` is absent
#: on purpose: it reads manifests off disk, and charging it would burn a run's
#: allowance on a free call.
_EGRESS_TOOLS = ("web.fetch", "web.search", "discovery.search")


def _egress_cost(tool_id: str, params: dict) -> int:
    """How many requests this tool call will make."""
    if tool_id == "discovery.search":
        return tools.discovery_sources_contacted(params)
    return 1


def _show_the_room_its_skills(project_id: str, loop_ctx: dict) -> None:
    """The agent at work in the room lists the skills it loaded
    (``in_the_room.uses_skills``). It runs after each skill.read that is not
    refused, an already-loaded answer and a file's read included, though
    neither loads a skill. A failure to show them is logged and leaves the
    read as it was: its answer and its record stand. A room it failed to show
    is shown again only at the next such read, so a failure at the turn's
    last read is never shown."""
    try:
        agents_room.uses_skills(project_id, loop_ctx.get("attachment_id"), loop_ctx["skills"].loaded)
    except Exception:  # noqa: BLE001 - the read is done; only the room's list waits for the next one
        log.warning("the room of dataflow %s could not be shown the skills attachment %s loaded",
                    project_id, loop_ctx.get("attachment_id"), exc_info=True)


def _execute_tool_request(
    user_key: str, project_id: str, loop_ctx: dict, req: dict, tool_calls: list, minted: list
) -> tuple[str, str]:
    """Handle one model toolRequest inside the loop (memo dev/41), the chat
    turn's: no other loop runs tools (``turn_loop.AttachmentTurn._tool_round``).

    A granted read contract executes; a granted mutate contract runs its
    mint: a change to the dataflow lands as the agent's change, and an
    install becomes a proposal the person reviews (`DEC-006`). Everything
    else resolves to a synthetic result the model can recover from: loudly
    to the model, invisibly to the user, never a run error. A granted call
    that raises before it changed anything answers ``error`` with the read
    tools' words for a failure (:func:`_tool_failure`), and the turn goes on;
    the server's log keeps its traceback. A mint that raises once its change
    began to land (:func:`_changed_since`) raises: the turn ends, as before,
    so nothing lands twice.

    A call answered ``error`` leaves on *loop_ctx*, and on what it holds,
    no record of work it did not do that a later call's answer reads, but
    for the web budget's charge: a skill.read records a skill or a file only
    once its text is read (``skill_runs.read``), and shows the room the
    skills it loaded only after that, a failure there logged and the read's
    answer kept. What stays is the web budget's charge (``egressCalls``),
    made as the call is asked, by the requests it would make, and given back
    only for a parameter refusal, so a web read answered ``error`` keeps it
    whether or not a request went out; and what the call did do: the
    grounding gate's budgets it spent (``_egress_budget`` and
    ``_page_budget``, which count requests sent) and the outcome of each
    probe it made, whatever came of the call (``_probe_cache``,
    ``_verified_urls``). This holds for the calls run here (skill.read, the
    eight mints of ``mint._mint_proposal``, the read tools, handed only its
    ``target`` and ``asker``, which they read) and for a plan's block
    (:func:`_mint_plan_block`). A mint's other writes to *loop_ctx* follow
    its change's landing, after which a raise ends the turn (``_landed``,
    ``_note_creates``), or name the run's mints rather than the call
    (``_mint_sequence_id``).

    Appends to ``tool_calls`` (the execution record's tool history) and
    ``minted`` (the change and proposal parts for the persisted turn). A
    granted call that failed also records the line the chat may show for it
    (:func:`_failure_fields`, #447)."""
    tool_id = req.get("tool", "")
    started = time.monotonic()
    granted = tool_id in loop_ctx["granted"]
    if not granted:
        status, text = "refused", agent_text.message("tool-round.not-granted", tool=repr(tool_id))
    elif tool_id in _EGRESS_TOOLS and loop_ctx.get("egressCalls", 0) >= egress.MAX_CALLS_PER_RUN:
        # dev/67-4 (DEC-053): the per-run egress budget: verification, never
        # crawling. The refusal is data the model must surface honestly.
        status, text = "error", agent_text.message("tool-round.egress-spent", calls=egress.MAX_CALLS_PER_RUN)
    else:
        marks = _UNREAD
        try:
            if tool_id in _EGRESS_TOOLS:
                # Charged by the number of requests the call will ACTUALLY make,
                # not one per tool call. A federated discovery.search contacts every
                # searchable portal, so a flat tick would let one call issue five
                # requests against a budget of four - the same undercount
                # CallBudget's docstring records being fixed once already, where a
                # Socrata verification fetched twice per row.
                loop_ctx["egressCalls"] = loop_ctx.get("egressCalls", 0) + _egress_cost(
                    tool_id, req.get("params") or {}
                )
            contract = tools.REGISTRY.get(tool_id)
            if contract is None:
                status, text = "refused", agent_text.message("tool-round.not-available", tool=repr(tool_id))
            elif tool_id == agents_skill_runs.TOOL and loop_ctx.get("skills") is not None:
                # A skill, from the run's own list, recorded as loaded once
                # read; a name or a path the model can fix is a parameter
                # refusal.
                status, text = agents_skill_runs.read(loop_ctx["skills"], req.get("params") or {})
                if status == "refused":
                    text = ParamRefusal(text)
                else:
                    _show_the_room_its_skills(project_id, loop_ctx)
            elif contract.effect == "mutate":
                # What its mint can change, read before it runs: one that
                # raises answers with its failure only when none of it moved.
                marks = _mint_marks(user_key, project_id, loop_ctx, tool_id)
                status, text, part = agents_mint._mint_proposal(user_key, project_id, loop_ctx, req)
                if part is not None:
                    minted.append(part)
            else:
                status, text = tools.execute_read_tool(
                    tool_id,
                    user_key=user_key,
                    project_id=project_id,
                    target=loop_ctx.get("target"),
                    params=req.get("params") or {},
                    # Who the run is for: the asker a Solve's thread names, else
                    # the request's account, which a chat turn's job reads in a
                    # request of its own (``askers.as_asked``). What a run printed
                    # is theirs to read or not.
                    reader=loop_ctx.get("asker"),
                )
                if status == "refused" and tool_id in _WEB_READS:
                    # A web read with no URL or no query, which the model can
                    # give, is a parameter refusal, as a skill's name is. It
                    # made no request, so it gives back the web call charged
                    # above, and the reads after it keep the whole budget.
                    text = ParamRefusal(text)
                    loop_ctx["egressCalls"] -= _egress_cost(tool_id, req.get("params") or {})
        except Exception as exc:  # noqa: BLE001 - a tool that changed nothing answers with its failure
            if marks is not _UNREAD and _changed_since(marks, user_key, project_id, loop_ctx, tool_id):
                # Its change began to land: the turn ends, as it did before
                # this catch, and what landed stays once.
                log.warning("tool %s of attachment %s raised once its change began to land; the turn ends",
                            tool_id, loop_ctx.get("attachment_id"))
                raise
            status, text = "error", _tool_failure(tool_id, loop_ctx, exc)
    record = {
        "tool": tool_id,
        "status": status,
        "durationMs": int((time.monotonic() - started) * 1000),
    }
    if granted:
        # An ungranted request stays the model's alone (dev/41).
        record.update(_failure_fields(status, text))
        record.update(_failure_record(status, text, req.get("params")))
    tool_calls.append(record)
    return status, text


def _tool_result_message(tool_id: str, status: str, text: str, *, final: bool) -> dict:
    """The tool result fed back as provider context (untrusted data, framed)."""
    suffix = "\n" + agent_text.message("tool-round.final-round") if final else ""
    return {"role": "user", "content": f"[tool result] {tool_id}: {status}\n{text}{suffix}"}


def _delegate_result_message(
    coord: str | None, capability: str, status: str, text: str, *, final: bool
) -> dict:
    """The delegate's result fed back as provider context (untrusted data,
    framed — memo dev/48 §3.4)."""
    who = f"{coord} ({capability})" if coord else capability
    suffix = "\n" + agent_text.message("tool-round.final-round") if final else ""
    return {"role": "user", "content": f"[delegate result] {who}: {status}\n{text}{suffix}"}


#: The statuses of a result that is not an error: a read, an install
#: proposed for review, a change that landed (``changes.LANDED``).
_NATIVE_OK_STATUSES = frozenset({"ok", "proposed", "applied"})

#: How long a failed call's reason may be: one line under the reply (#447).
_FAILURE_REASON_MAX_CHARS = 300

#: A URL's query string. A search provider's key rides there
#: (``CURIO_SEARCH_URL``), and transport errors repeat the URL they failed on.
_URL_QUERY = re.compile(r"\?[^\s'\"()<>]+")


def _failure_reason(status: str, text: object) -> str | None:
    """What the chat shows, and the turn saves, for a call that did not
    succeed (#447): the first line of its result, with URL query strings cut
    and the length bounded. None for a call that succeeded, so its event and
    record keep their shape."""
    if status in _NATIVE_OK_STATUSES:
        return None
    lines = str(text or "").strip().splitlines()
    if not lines:
        return None
    reason = _URL_QUERY.sub("?…", lines[0].strip())
    if len(reason) > _FAILURE_REASON_MAX_CHARS:
        reason = reason[: _FAILURE_REASON_MAX_CHARS - 1] + "…"
    return reason


#: How much of a failed call's whole result, and of the params it gave, its
#: record keeps.
_FAILURE_DETAIL_MAX_CHARS = 2000
_FAILURE_ARGUMENTS_MAX_CHARS = 4000


def _bounded_text(text: str, limit: int) -> str:
    """*text* with URL query strings cut and its length bounded."""
    text = _URL_QUERY.sub("?…", text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _failure_record(status: str, text: object, params: object) -> dict:
    """What the record of a granted call that did not succeed keeps beside
    its reason, so a look at the run later finds why it failed: the whole
    result, every problem a refusal lists (``detail``), and the params the call
    gave, as JSON (``arguments``), each bounded and with URL query strings cut,
    as the reason is. The chat's event carries neither. Empty for a call that
    succeeded."""
    if status in _NATIVE_OK_STATUSES:
        return {}
    fields: dict = {}
    detail = str(text or "").strip()
    if detail:
        fields["detail"] = _bounded_text(detail, _FAILURE_DETAIL_MAX_CHARS)
    try:
        arguments = _json.dumps(params if params is not None else {}, ensure_ascii=False)
    except (TypeError, ValueError):
        arguments = str(params)
    fields["arguments"] = _bounded_text(arguments, _FAILURE_ARGUMENTS_MAX_CHARS)
    return fields


def _failure_fields(status: str, text: object) -> dict:
    """The fields a granted call that did not succeed adds to its record and
    its ``tool_result`` event (#447): ``reason``, and ``egress`` when the
    egress policy refused it. The chat keeps an egress refusal's line under the
    reply, and any other one only when no later call of the same tool in the
    turn succeeded. Empty for a call that succeeded."""
    reason = _failure_reason(status, text)
    if reason is None:
        return {}
    fields: dict = {"reason": reason}
    if str(text).startswith(agent_text.message("tools.egress-refused")):
        fields["egress"] = True
    return fields


def _native_request(call: ToolCall) -> tuple[dict | None, list[str]]:
    """*call* as the request part its fenced block would parse to, or why it
    is not one."""
    if call.error:
        return None, [call.error]
    if call.name == tools.DELEGATE_TOOL:
        # Its inputs given as JSON text, read back first, as below.
        return content.parse_delegate_request_verbose(
            tools.native_arguments(tools.DELEGATE_TOOL, call.arguments)
        )
    tool_id = tools.tool_id_of(call.name)
    if tool_id is None:
        return None, [agent_text.message("tool-round.no-such-tool", name=repr(call.name))]
    # The values its schema gives as JSON text, read back first, so the
    # parser sees the params a fenced block would hold.
    return content.parse_tool_request_verbose(
        {"tool": tool_id, "params": tools.native_arguments(tool_id, call.arguments)}
    )


def _native_result_text(status: str, text: str, *, final: bool) -> str:
    body = text if status in _NATIVE_OK_STATUSES and text else (
        f"{status}: {text}" if text else status
    )
    return body + ("\n" + agent_text.message("tool-round.final-round") if final else "")


def _fenced_request_reply(text: str, req: dict) -> str:
    """A reply whose request was a native call, as the fenced protocol
    writes it: its text, then the request's block."""

    if req.get("type") == "delegateRequest":
        payload = {"delegateRequest": {"capability": req.get("capability"),
                                       "inputs": req.get("inputs") or {}}}
    else:
        payload = {"toolRequest": {"tool": req.get("tool"), "params": req.get("params") or {}}}
    block = f"{content.TAIL_FENCE}\n{_json.dumps(payload, ensure_ascii=False)}\n```"
    return f"{text}\n\n{block}" if text else block


def _unreadable_call_reply(text: str, call: ToolCall) -> str:
    """A reply whose native call could not be read, as the fenced protocol
    writes it."""
    if call.name == tools.DELEGATE_TOOL:
        return _fenced_request_reply(text, {**(call.arguments or {}), "type": "delegateRequest"})
    return _fenced_request_reply(text, {"type": "toolRequest",
                                        "tool": tools.tool_id_of(call.name) or call.name,
                                        "params": call.arguments or {}})


def _is_mutate_call(call: ToolCall) -> bool:
    return tools.tool_id_of(call.name) in MUTATE_PROPOSAL_TOOLS


class _RunConversation:
    """The provider messages of one attached run, in the tool protocol it speaks.

    A run on native tools keeps the fenced form of every round beside the
    native one, so when its endpoint refuses the tools mid-run
    (``NativeToolsRefused``) the conversation carries on, fenced, from where it
    was. The refusal is recorded (``chat_capabilities.record_native_refusal``)
    once a fenced call has succeeded, which shows it was about the tools.
    """

    def __init__(self, messages: list, loop_ctx: dict):
        self.native_tools = loop_ctx.get("native_tools") or None
        fenced_system = loop_ctx.get("fenced_system")
        self._native = list(messages) if self.native_tools else None
        self._fenced = (
            [fenced_system, *messages[1:]]
            if self.native_tools and fenced_system is not None
            else list(messages)
        )
        self._refused: str | None = None

    @property
    def messages(self) -> list:
        return self._native if self.native_tools else self._fenced

    def offer(self, rounds_used: int, plan_try: bool = False, *, asked_again: bool = False) -> dict:
        """The next call's tool keywords. None on the fenced protocol, so its
        call is exactly what it was before native tools; on the last round the
        model may not call one, unless the round before corrected a plan
        (*plan_try*): that round asked for the plan again, and a native plan
        is a call, as a fenced reply may still hold a plan block then. The
        last round's call asked once more, its reply having written a call as
        text anyway (*asked_again*, ``turn_loop``), offers none at all: no
        tools and no ``tool_choice``."""
        if not self.native_tools or asked_again:
            return {}
        last = rounds_used >= MAX_TOOL_ROUNDS and not plan_try
        return {
            "tools": self.native_tools,
            "tool_choice": "none" if last else "auto",
        }

    def native_calls(self, turn: ChatTurn) -> tuple:
        """*turn*'s native calls, when this run offered any."""
        return tuple(turn.tool_calls) if self.native_tools else ()

    def fall_back(self, refusal: Exception, pins: dict) -> None:
        self.native_tools = None
        self._native = None
        self._refused = str(refusal)
        pins["toolProtocol"] = "fenced"
        pins["nativeToolsRefused"] = True

    def answered(self, config: ProviderConfig, user_key: str) -> None:
        if self._refused is not None:
            chat_capabilities.record_native_refusal(config, user_key, self._refused)
            self._refused = None

    def _lists(self) -> list:
        return [m for m in (self._native, self._fenced) if m is not None]

    def add_text_round(self, reply: str, feedback: dict, native_feedback: dict | None = None) -> None:
        """A reply answered with a user message: a correction, or the result
        of a request it wrote as a fenced block. *native_feedback* is what the
        native conversation receives instead, when its wording differs."""
        for messages in self._lists():
            messages.append({"role": "assistant", "content": reply})
            messages.append(
                native_feedback if native_feedback is not None and messages is self._native
                else feedback
            )

    def add_call_round(
        self, turn: ChatTurn, req: dict, status: str, text: str, *,
        final: bool, fenced_feedback: dict,
    ) -> None:
        """A reply whose first native call ran as *req*."""
        self._fenced.append({"role": "assistant", "content": _fenced_request_reply(turn.text, req)})
        self._fenced.append(fenced_feedback)
        self._answer_calls(
            turn, _native_result_text(status, text, final=final),
            is_error=status not in _NATIVE_OK_STATUSES,
        )

    def add_unreadable_call_round(self, turn: ChatTurn, errors: list[str], *, final: bool) -> None:
        """A reply whose first native call could not be read: the errors go
        back as its result, and the fenced form is a correction."""
        first = turn.tool_calls[0]
        self._fenced.append({"role": "assistant", "content": _unreadable_call_reply(turn.text, first)})
        self._fenced.append(_tool_correction_message(errors))
        listed = "\n".join(f"- {e}" for e in errors[:10])
        self._answer_calls(
            turn,
            agent_text.message(
                "tool-round.invalid-call", listed=listed,
                final_note="\n" + agent_text.message("tool-round.final-round") if final else "",
            ),
            is_error=True,
        )

    def _answer_calls(self, turn: ChatTurn, first_result: str, *, is_error: bool) -> None:
        if self._native is None:
            return
        self._native.append({
            "role": "assistant",
            "content": turn.text,
            "tool_calls": [
                # A call's signature goes back to its provider with it (Gemini's thought signature).
                {"id": call.id, "name": call.name, "arguments": call.arguments,
                 **({"signature": call.signature} if getattr(call, "signature", None) is not None else {})}
                for call in turn.tool_calls
            ],
        })
        first, *rest = turn.tool_calls
        self._native.append({"role": "tool", "tool_call_id": first.id, "name": first.name,
                             "content": first_result, "is_error": is_error})
        for call in rest:
            self._native.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                                 "content": agent_text.message("tool-round.not-run"), "is_error": True})

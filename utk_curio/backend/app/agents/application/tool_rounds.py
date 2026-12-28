"""Tool and plan reply handling inside a turn: refusals, correction messages, read-tool execution, and a run's conversation.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import copy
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
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans
from utk_curio.backend.app.agents.application import dataflow_tries as agents_dataflow_tries
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import networks as agents_networks
from utk_curio.backend.app.agents.application import node_checks as agents_node_checks
from utk_curio.backend.app.agents.application import output_pictures as agents_output_pictures
from utk_curio.backend.app.agents.application import output_rows as agents_output_rows
from utk_curio.backend.app.agents.application import package_calls as agents_package_calls
from utk_curio.backend.app.agents.application import run_tools as agents_run_tools
from utk_curio.backend.app.agents.application import skill_pictures as agents_skill_pictures
from utk_curio.backend.app.agents.application import skill_runs as agents_skill_runs
from utk_curio.backend.app.agents.application import view_pictures as agents_view_pictures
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


def _plan_request(plan: dict) -> dict:
    """A plan a reply wrote as a block, as the request a native call of the
    plan is: dataflow.plan.write, its params the plan as the model wrote it.
    The block is answered as that call is, and made at most once while
    nothing else lands (``turn_loop``'s ``_made_again``), by the same key."""
    return {"type": "toolRequest", "tool": "dataflow.plan.write", "params": plan}


def _written_plan(reply: str, plan_part: dict) -> dict:
    """The plan of the block of *reply* that *plan_part*, a plan part of the
    reply's (``content.extract_content``), was read from, as the model wrote
    it: the reply's last block, or one before it, as a plan written before a
    block of suggested prompts is, or the first of two plans, read in the
    reply's order, as its parts are. When no block can be read so, a copy of
    *plan_part* without its type. Either is the plan's own, which nothing
    that reads or writes *plan_part* reaches, as a mint writes a scenario's
    id, name and color into the plan it reads."""
    visible, tail_body = content.split_tail(reply)
    bodies = [match.group(1) for match in content._ANY_BLOCK_RE.finditer(visible or "")]
    if tail_body is not None:
        bodies.append(tail_body)
    for body in bodies:
        if plan_part not in (content.parse_parts(body) or []):
            continue
        try:
            payload = _json.loads(body)
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict) and isinstance(payload.get("dataflowPlan"), dict):
            return payload["dataflowPlan"]
    return copy.deepcopy({key: value for key, value in plan_part.items() if key != "type"})


def _made_again_result() -> tuple[str, str]:
    """The result of a change the turn made already and nothing landed
    since: not made twice (``tool-round.made-again``), a call not run."""
    return "error", NotRun(agent_text.message("tool-round.made-again"))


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
    * for a tool whose work is a proposal, any whose contract lands no change,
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
            () if (contract := agents_run_tools.of_run(loop_ctx).get(tool_id)) is not None and contract.lands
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
    *,
    made_again=None,
) -> tuple[str, list, str | None, tuple | None]:
    """In-loop plan handling (dev/52 mint, dev/54 correction rounds).

    Returns ``(kind, payload, visible_override, ran)``:
    ``("none", parts, None, None)``, not a plan situation (ungranted agents
    keep the informational part; generic fail-open untouched);
    ``("mint", parts, override?, ran)``, the plan landed (its change card
    appended to *minted*; the override strips a scanned fence block from the
    persisted text, dev/56); ``("again", parts, override?, ran)``, the plan
    is one the turn made already, with nothing landed since
    (``made_again(req)`` answers so), and is not made twice; ``("failed",
    [text], None, ran)``, the plan's mint raised before anything it can
    change moved (:func:`_mint_plan_block`), so its failure is what the
    model is answered with, never a plan to correct, since the plan was not
    invalid: ``turn_loop`` answers the model as ``_tool_round`` answers the
    plan's call that failed, though the block adds no call to the run's
    record and no line of a call to the chat; ``("correct", errors, None,
    None)``, feed the errors back and re-round, a round that changes
    nothing: a turn that ends on such rounds ends with
    :func:`_plan_cap_card`, failing loudly, never silently. *ran* is
    ``(req, key, status, text)``: the plan as its call (:func:`_plan_request`),
    with the plan as the model wrote it (:func:`_written_plan`); the key it
    is kept as made by (:func:`_request_key`), taken before the mint writes
    into the plan it reads; and the result its turn answers it with, as a
    native call of the plan is answered."""
    if "dataflow.plan.write" not in loop_ctx.get("granted", []):
        return "none", parts, None, None
    fence_guidance = agent_text.message("tool-round.plan-fence")
    plan_part = next((p for p in parts if p.get("type") == "dataflowPlan"), None)
    if plan_part is not None:
        req = _plan_request(_written_plan(reply, plan_part))
        key = _request_key(req)
        rest = [p for p in parts if p is not plan_part]
        if made_again is not None and made_again(req):
            return "again", rest, None, (req, key, *_made_again_result())
        status, error_text, part = _mint_plan_block(user_key, project_id, loop_ctx, plan_part)
        if part is not None:
            minted.append(part)
            return "mint", rest, None, (req, key, status, error_text)
        if status == "error":
            return "failed", [error_text], None, (req, key, status, error_text)
        errors = [error_text]
    else:
        _, tail_body = content.split_tail(reply)
        errors = content.plan_tail_diagnosis(tail_body)
        if not errors:
            # No terminal-tail attempt: the fence-agnostic scanner (dev/56):
            # models emit ```json / bare fences, often mid-reply.
            stripped, raw = content.extract_plan_attempt(reply)
            if raw is None:
                return "none", parts, None, None  # genuinely not a plan attempt
            if isinstance(raw, str):
                errors = (content.plan_tail_diagnosis(raw) or []) + [fence_guidance]
            else:
                plan, plan_errors = content.parse_dataflow_plan_verbose(raw)
                if not plan_errors:
                    # The plan's card is its home: the raw JSON block is
                    # stripped from the persisted text.
                    req = _plan_request(raw)
                    key = _request_key(req)
                    if made_again is not None and made_again(req):
                        return "again", parts, stripped, (req, key, *_made_again_result())
                    status, error_text, part = _mint_plan_block(user_key, project_id, loop_ctx, plan)
                    if part is not None:
                        minted.append(part)
                        return "mint", parts, stripped, (req, key, status, error_text)
                    if status == "error":
                        return "failed", [error_text], None, (req, key, status, error_text)
                    errors = [error_text, fence_guidance]
                else:
                    errors = plan_errors + [fence_guidance]
    return "correct", errors, None, None


def _plan_cap_card(errors: list[str]) -> dict:
    """The visible outcome of a plan still invalid when its turn ended on
    rounds that changed nothing (dev/54; ``turn_loop``, "What ends a turn"),
    whether a block, a request or a native call made it."""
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
    correction round, and a turn that ends on such rounds ends in
    :func:`_plan_cap_card`."""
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

    It reports a tool request the runtime could never parse, whatever its
    tool (a change, an install or a read), or a delegation it could never
    make (*title* says which), when its turn ended on rounds that changed
    nothing, and it is the ONLY thing the user sees of that block: see
    ``_handle_tool_reply`` for why the raw JSON is dropped.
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
) -> tuple[str, list, str | None, dict | None]:
    """In-loop toolRequest recovery (#245) — the dev/56 fence-agnostic scan and
    the dev/54 correction rounds that plans already have, for tool requests,
    and for a delegation's ``delegateRequest`` the same way.

    Consulted ONLY after ``extract_content`` produced no request and
    ``_handle_plan_reply`` returned ``"none"``, so every existing path is
    byte-unchanged. ``extract_content`` itself is not touched: recovery lives
    here, exactly as ``extract_plan_attempt`` does for plans.

    Returns ``(kind, payload, visible_override, extra)``:
    ``("none", parts, None, None)``, not a request attempt, generic fail-open
    applies; ``("request", parts, stripped, req)``, recovered, and the caller
    runs it through the ordinary request path (grant check and mint
    unchanged); ``("correct", errors, stripped, card)``, feed the errors back
    and re-round, a round that changes nothing. Should the turn end on such
    rounds, it fails loudly, never silently: it shows the reply's text without
    the block (*stripped*) and *card* (:func:`_tool_cap_card`) says why the
    request was not made.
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

    # Should the turn end on it: unlike a plan tail (dev/54 releases it: a
    # plan is a spec the user can read), a mutate request's params are an
    # entire source file: releasing it IS the bug this fixes (#245: 60KB of
    # Python rendered as chat prose under an Apply button that never
    # existed). The model's own prose still shows; only the machine block
    # drops, and the card names precisely why, which is more actionable than
    # the JSON ever was.
    if visible_override is None:
        visible_override, _ = content.split_tail(reply)
    card = _tool_cap_card(errors, title="Delegation not made" if delegation else "Request not made")
    return "correct", errors, visible_override, card


#: The web reads: one refused for its params made no request, so it gives
#: back the web call it was charged (``_execute_tool_request``).
_WEB_READS = ("web.search", "web.fetch")


class ParamRefusal(str):
    """The typed marker for a parameter refusal's text (dev/105 D2): the
    mint, or a read, refused the request's params before touching any store,
    provider or delegate, and the model can fix them.

    A ``str`` subclass so every existing consumer (the tool-result message,
    the execution record, tests asserting on the text) sees a plain string.
    A turn counts it with every other refusal, as a round that changed
    nothing (``turn_loop``, "What ends a turn").
    """


def _refuse_params(text: str) -> tuple[str, str, None]:
    """``("refused", ParamRefusal(text), None)`` — the mint return for a
    request the model can fix by changing its params."""
    return "refused", ParamRefusal(text), None


class NotRun(str):
    """The text of a call the runtime did not run: the run's web calls were
    spent (``tool-round.egress-spent``), or its turn made the same change or
    proposal already (``tool-round.made-again``). Its status stays ``error``,
    as the model reads it, and a turn counts it with the refusals, as a round
    that changed nothing (``turn_loop``, "What ends a turn")."""


# Curio's own tools whose call changes the dataflow or proposes an install, the
# ones _mint_proposal dispatches (dev/73). A run asks its own map
# (run_tools.mutating), which holds packages' changes too. A streamed round
# holds back a request block that names one and fails to parse, never showing
# it (#245: the params of a write are a whole source file), and a turn that
# ends on a request for one it could not make shows a card, never a silent
# drop under the reply's confident prose.
MUTATE_PROPOSAL_TOOLS = frozenset(
    tool_id for tool_id, contract in tools.REGISTRY.items() if contract.effect == "mutate"
)


#: The tools that spend the per-run web budget. ``discovery.sources`` is absent
#: on purpose: it reads manifests off disk, and charging it would burn a run's
#: allowance on a free call.
_EGRESS_TOOLS = ("web.fetch", "web.search", "discovery.search")


def _egress_cost(tool_id: str, params: dict) -> int:
    """How many requests this tool call will make: none for a
    ``discovery.search`` that asks no portal, which costs nothing and runs
    whatever the run has spent."""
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


def _with_the_views_skills(user_key: str, project_id: str, loop_ctx: dict, req: dict, text: str) -> str:
    """*text*, the result of a view tool (``skill_runs.VIEW_TOOLS``), with the
    skills of the node it reached that the chat on the canvas does not hold
    yet, as ``skill.read`` loads them (``skill_runs.handed_on_touch``), the
    room shown them as after a read. A refusal hands them too, since how the
    node names its views and selections is what the model fixes a call by; a
    call not run hands none, and a failure to find them is logged and leaves
    the result as it was."""
    run = loop_ctx.get("skills")
    if run is None or isinstance(text, NotRun):
        return text
    try:
        node_id = tools._resolve_node_id(loop_ctx.get("target"), req.get("params") or {})
        handed = agents_skill_runs.handed_on_touch(
            user_key, project_id, run, dataflow_docs.read(user_key, project_id), node_id,
        )
    except Exception:  # noqa: BLE001 - the call's own result stands
        log.warning("the skills of the view attachment %s reached could not be read", loop_ctx.get("attachment_id"),
                    exc_info=True)
        return text
    if not handed:
        return text
    _show_the_room_its_skills(project_id, loop_ctx)
    joined = f"{text}\n\n{agents_skill_runs.handed_text(node_id, handed)}"
    return ParamRefusal(joined) if isinstance(text, ParamRefusal) else joined


def _own_tool_result(
    user_key: str, project_id: str, loop_ctx: dict, req: dict, minted: list,
) -> tuple[str, str] | None:
    """The ``(status, text)`` of a call of a tool the turn runs by an
    executor of its own (:func:`_execute_tool_request`), or ``None`` for any
    other tool, which the mint and read paths run."""
    tool_id = req.get("tool", "")
    params = req.get("params") or {}
    contract = agents_run_tools.of_run(loop_ctx).get(tool_id)
    if isinstance(contract, tools.PackageTool):
        # A tool a node package defines, a read or a change.
        return agents_package_calls.run(user_key, project_id, loop_ctx, contract, params, minted)
    if tool_id == agents_view_pictures.TOOL:
        # A picture of a chart or a map, asked of a tab of the asker's
        # before the call ran (view_pictures.ask), or the text a model
        # that takes no pictures gets instead.
        return agents_view_pictures.see(user_key, project_id, loop_ctx, minted)
    if tool_id == agents_dataflow_tries.TOOL:
        # Nodes run with other widget values as the asker, in a run of
        # its own that keeps nothing, inside the turn (dataflow_tries).
        return agents_dataflow_tries.run(user_key, project_id, loop_ctx, params)
    if tool_id == agents_node_checks.TOOL:
        # Checks run on what a node shows the asker, their answers
        # kept on the turn for its report (node_checks).
        return agents_node_checks.run(user_key, project_id, loop_ctx, params)
    if tool_id == agents_networks.TOOL:
        # Where the lines a map draws do not join, with a card of its
        # counts (networks).
        return agents_networks.run(user_key, project_id, loop_ctx, params, minted)
    if tool_id == agents_view_pictures.OUTPUT_TOOL:
        # A picture of an image a node made, drawn on the server, as
        # view_pictures.ask readied it, or the file's details instead.
        return agents_output_pictures.see(user_key, project_id, loop_ctx, minted)
    if tool_id == agents_output_rows.TOOL and agents_output_rows.asks_rows(params):
        # Rows of a node's output by a condition; a call that names
        # none reads the output's summary, as the read tools do.
        status, text = agents_output_rows.execute(user_key, project_id, loop_ctx, params)
        return status, (ParamRefusal(text) if status == "refused" else text)
    return None


def _execute_tool_request(
    user_key: str, project_id: str, loop_ctx: dict, req: dict, tool_calls: list, minted: list,
    *, made_again: bool = False,
) -> tuple[str, str]:
    """Handle one model toolRequest inside the loop (memo dev/41), the chat
    turn's: no other loop runs tools (``turn_loop.AttachmentTurn._tool_round``).

    A granted read contract executes; a granted mutate contract runs its
    mint: a change to the dataflow lands as the agent's change, and an
    install becomes a proposal the person reviews (`DEC-006`). Everything
    else resolves to a synthetic result the model can recover from: loudly
    to the model, invisibly to the user, never a run error. A change or a
    proposal its turn made already (*made_again*, ``turn_loop``'s
    ``_made_again``) is not made twice: a call not run (:class:`NotRun`). A
    granted call that raises before it changed anything answers ``error``
    with the read tools' words for a failure (:func:`_tool_failure`), and
    the turn goes on; the server's log keeps its traceback. A mint that
    raises once its change began to land (:func:`_changed_since`) raises:
    the turn ends, as before, so nothing lands twice.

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
    mints of ``mint._mint_proposal``, the read tools, handed only its
    ``target`` and ``asker``, which they read) and for a plan's block
    (:func:`_mint_plan_block`). A mint's other writes to *loop_ctx* follow
    its change's landing, after which a raise ends the turn (``_landed``,
    ``_note_creates``, ``map_changes._MADE``), name the run's mints rather
    than the call (``_mint_sequence_id``), or come with the card a refusal
    shows once a turn (``map_changes._CARD_SHOWN``).

    Appends to ``tool_calls`` (the execution record's tool history) and
    ``minted`` (the change and proposal parts for the persisted turn). A
    granted call that failed also records the line the chat may show for it
    (:func:`_failure_fields`, #447)."""
    tool_id = req.get("tool", "")
    contract = agents_run_tools.of_run(loop_ctx).get(tool_id)
    started = time.monotonic()
    granted = tool_id in loop_ctx["granted"]
    if not granted:
        status, text = "refused", agent_text.message("tool-round.not-granted", tool=repr(tool_id))
    elif made_again:
        status, text = _made_again_result()
    elif (
        tool_id in _EGRESS_TOOLS
        and loop_ctx.get("egressCalls", 0) >= egress.MAX_CALLS_PER_RUN
        and _egress_cost(tool_id, req.get("params") or {})
    ):
        # dev/67-4 (DEC-053): the per-run egress budget: verification, never
        # crawling. The refusal is data the model must surface honestly.
        status, text = "error", NotRun(
            agent_text.message("tool-round.egress-spent", calls=egress.MAX_CALLS_PER_RUN)
        )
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
            if contract is not None and contract.effect == "mutate":
                # What the call can change, read before it runs: one that
                # raises answers with its failure only when none of it moved.
                marks = _mint_marks(user_key, project_id, loop_ctx, tool_id)
            if contract is None:
                status, text = "refused", agent_text.message("tool-round.not-available", tool=repr(tool_id))
            elif tool_id == agents_skill_runs.TOOL and loop_ctx.get("skills") is not None:
                # A skill or a file of one, from the run's own list, recorded
                # once read, a picture as view_pictures.ask readied it; a name
                # or a path the model can fix is a parameter refusal.
                status, text = (agents_skill_pictures.see(loop_ctx)
                                or agents_skill_runs.read(loop_ctx["skills"], req.get("params") or {}))
                if status == "refused":
                    text = ParamRefusal(text)
                else:
                    _show_the_room_its_skills(project_id, loop_ctx)
            elif (own := _own_tool_result(user_key, project_id, loop_ctx, req, minted)) is not None:
                # A package's tool, a picture, a try, a check or rows by a
                # condition, each run by its own executor (:func:`_own_tool_result`).
                status, text = own
            elif contract.effect == "mutate":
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
        record.update(_failure_fields(status, text, contract))
        record.update(_failure_record(status, text, req.get("params")))
    tool_calls.append(record)
    if granted and tool_id in agents_skill_runs.VIEW_TOOLS:
        text = _with_the_views_skills(user_key, project_id, loop_ctx, req, text)
    return status, text


#: The frame of a tool's result and of a delegate's, as the model reads them.
_TOOL_RESULT = "[tool result]"
_DELEGATE_RESULT = "[delegate result]"


def _tool_result_message(tool_id: str, status: str, text: str) -> dict:
    """The tool result fed back as provider context (untrusted data, framed)."""
    return {"role": "user", "content": f"{_TOOL_RESULT} {tool_id}: {status}\n{text}"}


def _delegate_result_message(coord: str | None, capability: str, status: str, text: str) -> dict:
    """The delegate's result fed back as provider context (untrusted data,
    framed — memo dev/48 §3.4)."""
    who = f"{coord} ({capability})" if coord else capability
    return {"role": "user", "content": f"{_DELEGATE_RESULT} {who}: {status}\n{text}"}


#: How long the line that names a call may be (:func:`_call_named`).
_CALL_NAMED_MAX_CHARS = 200


def _request_key(req: dict) -> str:
    """*req*, a tool request or a delegation, as one string: its tool, or the
    capability it delegates, then its params or inputs as sorted JSON. Two
    calls with the same key asked for the same thing."""
    if req.get("type") == "delegateRequest":
        name, params = req.get("capability"), req.get("inputs")
    else:
        name, params = req.get("tool"), req.get("params")
    try:
        args = _json.dumps(params if params is not None else {}, ensure_ascii=False,
                           sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        args = str(params)
    return f"{name} {args}"


def _call_named(req: dict) -> str:
    """The line that names *req* once its result is left out
    (``tool-round.result-left-out``): its key (:func:`_request_key`), cut to
    :data:`_CALL_NAMED_MAX_CHARS`."""
    line = _request_key(req)
    return line if len(line) <= _CALL_NAMED_MAX_CHARS else line[: _CALL_NAMED_MAX_CHARS - 1] + "…"


#: The marks a model may write around a node's id, as around a word it quotes,
#: each with the one that closes it: straight and curly quotes, guillemets,
#: backticks, and square, angle and corner brackets.
_MARKS = {
    "'": "'", '"': '"', "‘": "’", "“": "”", "‹": "›", "«": "»", "`": "`",
    "[": "]", "<": ">", "⟨": "⟩", "〈": "〉", "《": "》", "「": "」", "『": "』",
}
#: How many layers of them are taken off a text.
_MARK_LAYERS = 2
#: The params of a trial whose keys are nodes' ids.
_KEYED_BY_NODE = {"dataflow.try": ("values", "checks"), "dashboard.try": ("values",)}


def _marked(text: object) -> bool:
    """Whether *text* has a layer of :data:`_MARKS` around something."""
    return isinstance(text, str) and len(text) > 2 and _MARKS.get(text[0]) == text[-1]


def _plain_id(text: object, ids: set) -> object:
    """The one of *ids* that *text* is once the marks around it are off, up to
    :data:`_MARK_LAYERS` layers; *text* as it is when it is one of them itself,
    or none of them even so: what is inside the marks is never guessed at."""
    bare = text
    for _layer in range(_MARK_LAYERS):
        if not _marked(bare) or bare in ids:
            break
        bare = bare[1:-1]
    return bare if isinstance(bare, str) and bare in ids else text


def _plain_keys(held: dict, ids: set) -> dict:
    """*held*, a param of a trial by node, with each key as :func:`_plain_id`
    reads it. A node named twice keeps both its keys, so nothing given for it
    is dropped: the trial refuses the one with marks."""
    read: dict = {}
    for key, value in held.items():
        bare = _plain_id(key, ids)
        read[key if bare in held or bare in read else bare] = value
    return read


def _with_plain_ids(user_key: str, project_id: str, req: dict) -> dict:
    """*req*, a call as its model wrote it, naming each node by its id alone:
    where a text that stands for one, its ``nodeId``, one of its ``nodeIds`` or
    a key of a trial's :data:`_KEYED_BY_NODE`, is none of the dataflow's ids
    but is one without the marks around it (:func:`_plain_id`), a copy of the
    call with that id. The turn reads a call so before anything else does
    (``turn_loop``'s ``rounds``), so no tool has to, and what is kept, shown
    and counted of the call is its plain ids. The dataflow is read only for a
    call that has such a mark; when it cannot be, the call stays as it was
    written, for its tool's own checks."""
    params = req.get("params") or {}
    listed = params["nodeIds"] if isinstance(params.get("nodeIds"), list) else []
    keyed = [name for name in _KEYED_BY_NODE.get(req.get("tool"), ()) if isinstance(params.get(name), dict)]
    if not any(map(_marked, [params.get("nodeId"), *listed, *(key for name in keyed for key in params[name])])):
        return req
    try:
        spec = dataflow_docs.read(user_key, project_id) or {}
        ids = {node.get("id") for node in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(node, dict)}
    except Exception:  # noqa: BLE001 - the tool reads the dataflow itself, and says what is wrong
        log.warning("the ids of the nodes of dataflow %s could not be read", project_id, exc_info=True)
        return req
    plain = {name: _plain_keys(params[name], ids) for name in keyed}
    if "nodeId" in params:
        plain["nodeId"] = _plain_id(params["nodeId"], ids)
    if listed:
        plain["nodeIds"] = [_plain_id(one, ids) for one in listed]
    return {**req, "params": {**params, **plain}}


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


def _failure_fields(status: str, text: object, contract: tools.ToolContract | None = None) -> dict:
    """The fields a granted call that did not succeed adds to its record and
    its ``tool_result`` event (#447): ``reason``, ``egress`` when the egress
    policy refused it, and ``label``, what a package's tool is called
    (*contract*), by which the chat names its call. The chat keeps an egress
    refusal's line under the reply, and any other one only when no later call
    of the same tool in the turn succeeded. Empty for a call that succeeded."""
    reason = _failure_reason(status, text)
    if reason is None:
        return {}
    fields: dict = {"reason": reason}
    if str(text).startswith(agent_text.message("tools.egress-refused")):
        fields["egress"] = True
    if isinstance(contract, tools.PackageTool):
        fields["label"] = contract.label
    return fields


def _native_request(call: ToolCall, held: tools.Contracts | None = None) -> tuple[dict | None, list[str]]:
    """*call* as the request part its fenced block would parse to, or why it
    is not one. *held* is the run's map of contracts (``run_tools.of_run``),
    Curio's own without it."""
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
        {"tool": tool_id, "params": tools.native_arguments(tool_id, call.arguments, held)}
    )


def _native_result_text(status: str, text: str) -> str:
    return text if status in _NATIVE_OK_STATUSES and text else (
        f"{status}: {text}" if text else status
    )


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


def _is_mutate_call(call: ToolCall, loop_ctx: dict) -> bool:
    """Whether the native *call* is of a tool of the run's that changes the
    dataflow or proposes an install (``run_tools.mutating``)."""
    return tools.tool_id_of(call.name) in agents_run_tools.mutating(loop_ctx)


class _RunConversation:
    """The provider messages of one attached run, in the tool protocol it speaks.

    A run on native tools keeps the fenced form of every round beside the
    native one, so when its endpoint refuses the tools mid-run
    (``NativeToolsRefused``) the conversation carries on, fenced, from where it
    was. The refusal is recorded (``chat_capabilities.record_native_refusal``)
    once a fenced call has succeeded, which shows it was about the tools.

    It keeps where each round's result of a call lies in both forms, so that
    when the model's server refuses the conversation as too long for its
    context window, the results of the reads before the last round are left
    out (:meth:`shrink`).

    A refusal of a request that carries a picture (``PicturesRefused``) says
    nothing of the tools: the turn's pictures are taken out of both forms,
    each result that carried one saying none was sent, and each call of
    ``view.picture`` or ``node.output.picture``, and each ``skill.read`` of a
    picture, after answers at once that no picture can be sent in this turn
    (:meth:`withhold_pictures`). The protocol stays as it was, and nothing is
    recorded.
    """

    def __init__(self, messages: list, loop_ctx: dict):
        #: The turn's loop context, which marks its pictures withheld
        #: (:meth:`withhold_pictures`).
        self._loop_ctx = loop_ctx
        self.native_tools = loop_ctx.get("native_tools") or None
        fenced_system = loop_ctx.get("fenced_system")
        self._native = list(messages) if self.native_tools else None
        self._fenced = (
            [fenced_system, *messages[1:]]
            if self.native_tools and fenced_system is not None
            else list(messages)
        )
        self._refused: str | None = None
        #: The rounds added to the conversation so far.
        self.rounds = 0
        #: Each result of a call: its round, the line that names the call
        #: (:func:`_call_named`), the call's key (:func:`_request_key`), its
        #: place in the fenced form and in the native one, whether it was left
        #: out, and what of the run's skills it carries
        #: (``skill_runs.RunSkills.brought``).
        self._results: list[dict] = []
        #: The result that carries the latest picture of each view or file
        #: (:meth:`show_picture`), by the view or the file it shows
        #: (``pictures.view_key``, ``pictures.output_key``,
        #: ``pictures.skill_key``), with what it says of its picture and what
        #: it says once the picture is withheld (:meth:`withhold_pictures`).
        self._pictured: dict[str, tuple] = {}
        #: Whether the turn's pictures go as their lines (:meth:`withhold_pictures`).
        self._withholding = False

    @property
    def messages(self) -> list:
        return self._native if self.native_tools else self._fenced

    def offer(self) -> dict:
        """The next call's tool keywords. None on the fenced protocol, so its
        call is exactly what it was before native tools; on native tools every
        call offers them, and the model calls one or answers
        (``tool_choice`` auto)."""
        if not self.native_tools:
            return {}
        return {"tools": self.native_tools, "tool_choice": "auto"}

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

    def add_text_round(
        self, reply: str, feedback: dict, native_feedback: dict | None = None, *, req: dict | None = None,
    ) -> None:
        """A reply answered with a user message: a correction, or the result
        of the request *req* it wrote as a fenced block, which :meth:`shrink`
        may leave out. *native_feedback* is what the native conversation
        receives instead, when its wording differs."""
        self.rounds += 1
        for messages in self._lists():
            messages.append({"role": "assistant", "content": reply})
            messages.append(
                native_feedback if native_feedback is not None and messages is self._native
                else feedback
            )
        if req is not None:
            self._keep(req, len(self._native) - 1 if self._native is not None else None)

    def add_call_round(
        self, turn: ChatTurn, req: dict, status: str, text: str, *, fenced_feedback: dict,
    ) -> None:
        """A reply whose first native call ran as *req*, whose result
        :meth:`shrink` may leave out."""
        self.rounds += 1
        self._fenced.append({"role": "assistant", "content": _fenced_request_reply(turn.text, req)})
        self._fenced.append(fenced_feedback)
        native = self._answer_calls(
            turn, _native_result_text(status, text),
            is_error=status not in _NATIVE_OK_STATUSES,
        )
        self._keep(req, native)

    def add_unreadable_call_round(self, turn: ChatTurn, errors: list[str]) -> None:
        """A reply whose first native call could not be read: the errors go
        back as its result, and the fenced form is a correction."""
        self.rounds += 1
        first = turn.tool_calls[0]
        self._fenced.append({"role": "assistant", "content": _unreadable_call_reply(turn.text, first)})
        self._fenced.append(_tool_correction_message(errors))
        listed = "\n".join(f"- {e}" for e in errors[:10])
        self._answer_calls(
            turn, agent_text.message("tool-round.invalid-call", listed=listed), is_error=True,
        )

    def _keep(self, req: dict, native: int | None) -> None:
        """Where the result of *req*, the round just added, lies: last in the
        fenced form, and at *native* in the native one. The result of a
        change, a proposal or a delegation is never left out (:meth:`shrink`):
        it says what landed or what was done, and made again it would make a
        second copy."""
        whole = (req.get("type") == "delegateRequest"
                 or req.get("tool") in agents_run_tools.mutating(self._loop_ctx))
        skills = self._loop_ctx.get("skills")
        self._results.append({"round": self.rounds, "call": _call_named(req), "key": _request_key(req), "whole": whole,
                              "fenced": len(self._fenced) - 1, "native": native, "leftOut": False,
                              "carried": skills.brought() if skills is not None else []})

    def show_picture(self, seen) -> None:
        """Send the picture *seen*, ``(view, picture, taken, withheld)`` that
        the round just added saw (``view_pictures.seen``), *view* the view
        ``view.picture`` drew, the file ``node.output.picture`` drew or the
        skill's picture ``skill.read`` read (``pictures.view_key``,
        ``pictures.output_key``, ``pictures.skill_key``), with that round's
        result, in both forms; each provider puts it where its API takes one
        (``providers``). An earlier picture of the same view or the same file
        this turn is left out of the request, a line in its result saying a
        later one replaced it. Once the turn's pictures are withheld
        (:meth:`withhold_pictures`), the result says *withheld* where it said
        *taken*, and no picture goes. Nothing for None.

        Each result changed is a new message in its place, so a list sent
        before keeps what it sent."""
        if seen is None or not self._results:
            return
        view, picture, taken, withheld = seen
        earlier = self._pictured.get(view)
        if earlier is not None:
            self._change(earlier[0], _picture_replaced)
        result = self._results[-1]
        self._change(result, _with_picture, picture)
        self._pictured[view] = (result, taken, withheld)
        if self._withholding:
            self.withhold_pictures()

    def withhold_pictures(self) -> bool:
        """Take every picture out of both forms, the model's server having
        refused a request that carried one (``PicturesRefused``): each result
        that carried one says that none was sent (``view_pictures.seen``),
        and each call of ``view.picture`` or ``node.output.picture``, and each
        ``skill.read`` of a picture, after answers at once that no picture can
        be sent in this turn, with no tab asked and nothing drawn
        (``view_pictures.withhold``). False when no message carried a picture.

        Each result changed is a new message in its place, so a list sent
        before keeps what it sent."""
        self._withholding = True
        agents_view_pictures.withhold(self._loop_ctx)
        withheld = False
        for result, taken, said in self._pictured.values():
            withheld = self._change(result, _picture_withheld, taken, said) or withheld
        self._pictured.clear()
        # show_picture put every picture there; any other would go in the
        # request asked again, and be refused again.
        for messages in self._lists():
            for at, message in enumerate(messages):
                if message.get("pictures"):
                    messages[at] = {key: value for key, value in message.items() if key != "pictures"}
                    withheld = True
        return withheld

    def _change(self, result: dict, change, *args) -> bool:
        """*result*'s message in both forms, each changed by ``change(message,
        *args)`` into a new message in its place; whether either changed."""
        places = [(self._fenced, result["fenced"])]
        if self._native is not None and result["native"] is not None:
            places.append((self._native, result["native"]))
        changed = False
        for messages, at in places:
            message = change(messages[at], *args)
            changed = changed or message is not messages[at]
            messages[at] = message
        return changed

    def shrink(self) -> list[str]:
        """Leave out the result of every read made before the last round, the
        model's server having refused the conversation as too long for its
        context window: each becomes one line that names the call and says it
        can be made again (``tool-round.result-left-out``), in both forms, and
        what it brought of the run's skills can be read, or handed, again
        (``skill_runs.RunSkills.let_go``). The model's own replies, the last
        round's results and the result of every change, proposal and
        delegation stay whole, and nothing is left out before such a refusal.
        Returns the calls whose results were left out, by their keys
        (:func:`_request_key`): none when no result was left to leave out.

        Each result left out is a new message in its place, so a list sent
        before keeps what it sent."""
        left_out = []
        for result in self._results:
            if result["leftOut"] or result["whole"] or result["round"] >= self.rounds:
                continue
            line = agent_text.message("tool-round.result-left-out", call=result["call"])
            self._fenced[result["fenced"]] = _left_out(self._fenced[result["fenced"]], line)
            if self._native is not None and result["native"] is not None:
                self._native[result["native"]] = _left_out(self._native[result["native"]], line)
            for name, path in result["carried"]:
                self._loop_ctx["skills"].let_go(name, path)
            result["leftOut"] = True
            left_out.append(result["key"])
        return left_out

    def _answer_calls(self, turn: ChatTurn, first_result: str, *, is_error: bool) -> int | None:
        """The native form's reply with *turn*'s calls and their results, the
        first's *first_result*; returns where that result lies, None on the
        fenced protocol."""
        if self._native is None:
            return None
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
        at = len(self._native) - 1
        for call in rest:
            self._native.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                                 "content": agent_text.message("tool-round.not-run"), "is_error": True})
        return at


def _left_out(message: dict, line: str) -> dict:
    """*message*, a call's result, as *line* (:meth:`_RunConversation.shrink`):
    a native tool message keeps its call's id, and a fenced one its frame. A
    picture it carried is left out with it."""
    kept = {key: value for key, value in message.items() if key != "pictures"}
    if message.get("role") == "tool":
        return {**kept, "content": line}
    text = str(message.get("content") or "")
    frame = next((frame for frame in (_TOOL_RESULT, _DELEGATE_RESULT) if text.startswith(frame)), None)
    return {**kept, "content": f"{frame} {line}" if frame else line}


def _picture_replaced(message: dict) -> dict:
    """*message*, a call's result that carried a picture of a view or a file
    a later result of the turn holds a newer picture of, without its picture:
    a line says it was replaced (``view-picture.replaced``)."""
    if not message.get("pictures"):
        return message
    kept = {key: value for key, value in message.items() if key != "pictures"}
    line = agent_text.message("view-picture.replaced")
    return {**kept, "content": f"{message.get('content') or ''}\n{line}"}


def _with_picture(message: dict, picture) -> dict:
    """*message*, a call's result, with *picture* (:meth:`_RunConversation.show_picture`)."""
    return {**message, "pictures": [picture]}


def _picture_withheld(message: dict, taken: str, withheld: str) -> dict:
    """*message*, a call's result that carried a picture, without it: where
    it said *taken*, that its picture comes with it, it says *withheld*
    (:meth:`_RunConversation.withhold_pictures`)."""
    if not message.get("pictures"):
        return message
    kept = {key: value for key, value in message.items() if key != "pictures"}
    text = str(message.get("content") or "")
    return {**kept, "content": text.replace(taken, withheld, 1) if taken in text else f"{text}\n{withheld}"}

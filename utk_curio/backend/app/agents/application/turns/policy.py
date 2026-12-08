"""Run policy, execution records, usage accounting, and the bounded attachment context.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility; every function keeps its name and body. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import time

from utk_curio.backend.app.agents.domain import agent_text, builtin


#: How long a turn may go on, counted from its start, its delegates' runs
#: included. Named after the Solve session's deadline
#: (``solve.budgets.DEFAULT_SOLVE_SESSION_DEADLINE_S``), and as long. A turn
#: asks its model again until it answers with no tool call, so this clock is
#: the end of a turn that never does: at its next step the turn ends as at
#: Stop, keeping what landed (``turn_loop``, "What ends a turn").
TURN_DEADLINE_S = 15 * 60

#: Rounds in a row that change nothing, after which a turn ends: rounds whose
#: every call was refused, written as text, or made again with the result it
#: had before (``turn_loop``, "What ends a turn"). Four is the tries a plan
#: had when a turn had three tool rounds and a last one to answer in.
UNCHANGED_ROUNDS = 4


def _turn_clock() -> float:
    """The clock a turn's deadline is read on: ``time.monotonic``, which a
    test moves on through this name."""
    return time.monotonic()


def _run_policy(
    user_key: str,
    project_id: str,
    coord: str,
    spec: dict,
    attachment_record: dict | None = None,
) -> dict:
    """Dispatch inputs for one run.

    This was admission, then a policy resolver, then a deployment-wide output
    cap with room for thinking on top of it. A run's requests now carry no
    output limit of their own: each model's server stops a reply at its own
    limit (``providers``, "A turn the server cut"). What remains is the two
    keys the ledger records, so a run can be attributed to a template and an
    attachment, and the pins of what ends a turn.
    """
    attachment_id = (attachment_record or {}).get("attachmentId")
    return {
        "admit": {
            "template_key": f"{project_id}/{coord}",
            "attachment_key": attachment_id if isinstance(attachment_id, str) else None,
        },
        # Pinned on the execution record: what the run was actually dispatched
        # with, so a later change of a constant does not rewrite history.
        "policy_pins": {"turnDeadlineS": TURN_DEADLINE_S, "unchangedRounds": UNCHANGED_ROUNDS},
    }


def _execution_record(
    execution_id: str,
    pins: dict,
    usage: dict,
    started: float,
    status: str,
    tool_calls: list | None = None,
    delegations: list | None = None,
    retry_of: str | None = None,
    skills_loaded: list | None = None,
    rounds: int = 0,
    ended_by: str | None = None,
) -> dict:
    """Assemble the per-run execution record persisted on the agent turn.

    ``usage`` is actual token counts or ``None``, never estimated - summed
    across loop rounds when tools ran, which is also when ``toolCalls``
    records what executed. There is no ``costUsd``: Curio ships no price
    table, so a USD figure would be invented. ``delegations`` lists the run's
    child execution records, each with its own pins, usage, and
    ``parentExecutionId`` back-link. ``skillsLoaded`` names the skills
    ``skill.read`` loaded, which the conversation's later runs are handed
    again; the skills the run listed and was handed are its pins'
    (``pins.skills``). ``rounds`` counts the replies the turn's model gave
    and ``endedBy`` says what ended the turn (``turn_loop``, "What ends a
    turn"), which together explain a turn that went on."""
    record = {
        "executionId": execution_id,
        "pins": pins,
        "usage": dict(usage) if usage else None,
        "durationMs": int((time.monotonic() - started) * 1000),
        "status": status,
    }
    if tool_calls:
        record["toolCalls"] = list(tool_calls)
    if delegations:
        record["delegations"] = list(delegations)
    if rounds:
        record["rounds"] = rounds
    if ended_by:
        record["endedBy"] = ended_by
    if retry_of:
        # dev/115 (DEC-021): a retry after an interruption is a NEW execution
        # linked to the one that expired — nothing was replayed.
        record["retryOf"] = retry_of
    if skills_loaded:
        record["skillsLoaded"] = list(skills_loaded)
    return record


def _add_usage(total: dict, sink: dict) -> None:
    """Sum one provider call's sink into the run's usage total (dev/41 — a
    tool loop makes several calls; the run settles their sum, dev/40). The
    cache counts are summed when a provider reported them."""
    for key in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens"):
        if isinstance(sink.get(key), int):
            total[key] = total.get(key, 0) + sink[key]


# Ephemeral run context (memo dev/44): the client-composed grounded inputs
# (live Trill, node id, subtask, …) framed as one provider message per send.
# Bounded server-side; legacy call sites sent unbounded payloads, this names
# the limit and truncates visibly instead of failing.
CONTEXT_MAX_CHARS = 120_000


def context_frame() -> str:
    """The line that opens the canvas context a run is given, framing it as
    data: the section ``canvas-context`` of the base entry's ``frames.md``.
    The context follows it on the next line."""
    return agent_text.section(builtin.FRAMES_FILE, "canvas-context")


def _bounded_context(run_context: str | None) -> str | None:
    if not isinstance(run_context, str) or not run_context.strip():
        return None
    if len(run_context) <= CONTEXT_MAX_CHARS:
        return run_context
    return run_context[:CONTEXT_MAX_CHARS] + ("\n" + agent_text.message("turn.context-truncated"))

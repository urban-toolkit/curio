"""Per-attachment chat session transcripts (persistent sessions, memo ``dev/20``).

Each attachment record carries a ``sessionId``; its transcript lives in a
private sidecar file OUTSIDE the project spec so the graph spec (and therefore
the share pipeline and canvas saves) never contains conversation content:

    .curio/users/<key>/projects/<pid>/agent-sessions/<sessionId>.json
    {"sessionId": ..., "attachmentId": ..., "turns": [{"role", "text", ...}], "clears": n}

A transcript lives exactly as long as its attachment (fail-closed interim
retention; final durations remain ``OQ-008``): every removal of attachments
deletes their files (:func:`delete_sessions_of`). A missing or unreadable
file reads as an empty transcript, so records that predate this store need no
migration.

The file counts the times its chat was cleared (``clears``, absent before the
first), which every other write keeps: a read answers it with the turns
(:func:`read_session`), so a tab that reads the chat again knows another tab
cleared it since, and drops the turns only it kept with the rest.

Every write reads the turns, changes them and writes the file whole, holding
the dataflow's chats lock (:func:`_writing`): a delegated task appends to its
home attachment's chat outside that attachment's queue, so two writes of one
chat can come at once, in two threads or two backend processes.

Each write is told once it is made (:func:`when_changed`): a turn appended,
a card's status set, a chat cleared. An ask's own exchange is not, since its
own events carry it already (``told_by_its_ask``).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from utk_curio.backend.app.agents.domain import networks
from utk_curio.backend.app.agents.domain import package_tools
from utk_curio.backend.app.agents.domain import pictures
from utk_curio.backend.app.agents.domain import reports
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.common.file_locks import exclusive_lock
from utk_curio.backend.app.projects import storage as projects_storage

log = logging.getLogger(__name__)

# Session ids are service-minted ``uuid4().hex``; the pattern keeps any value
# that reaches the filesystem a single safe path segment.
SESSION_ID_RE = re.compile(r"^[0-9a-f]{8,64}$")

# How many prior turns ride along as provider context on each run. A cost /
# context-size guard, not a display limit — the full transcript still renders.
CONTEXT_WINDOW_TURNS = 20

TURN_ROLES = ("user", "agent")

#: How the user turn the runtime writes for a delegated task begins, in the
#: session of the agent the task was handed to: ``[Delegated by Node Builder]
#: ...``. Its words are the delegating agent's, not a person's.
DELEGATED_TURN_PREFIX = "[Delegated by "


class SessionError(ValueError):
    """Raised for an invalid session id or malformed turn."""


def sessions_dir(user_key: str, project_id: str) -> Path:
    return projects_storage.project_dir(user_key, project_id) / "agent-sessions"


def _session_path(user_key: str, project_id: str, session_id: str) -> Path:
    if not (isinstance(session_id, str) and SESSION_ID_RE.match(session_id)):
        raise SessionError(f"invalid session id {session_id!r}")
    return sessions_dir(user_key, project_id) / f"{session_id}.json"


@contextlib.contextmanager
def _writing(user_key: str, project_id: str):
    """Hold the dataflow's chats, across threads and processes, while one of
    them is read, changed and written back: of two writes at once, the later
    would drop the other's turn."""
    folder = sessions_dir(user_key, project_id)
    folder.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(folder / ".sessions.lock", namespace="agent-sessions", key=f"{user_key}/{project_id}"):
        yield


def _write(path: Path, session_id: str, attachment_id, turns: list[dict], clears: int = 0) -> None:
    """Write a transcript whole, with the times it was cleared (*clears*),
    through a temporary file of this write's own, so a reader sees the old
    turns or the new ones: a half-written file reads as an empty transcript,
    which the next append would then write back."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    data: dict = {"sessionId": session_id, "attachmentId": attachment_id, "turns": turns}
    if clears:
        data["clears"] = clears
    try:
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path: Path) -> dict:
    """The session file as it stands; a missing or corrupt file reads as
    an empty one."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _turns_of(data: dict) -> list[dict]:
    turns = data.get("turns")
    return [t for t in turns if isinstance(t, dict)] if isinstance(turns, list) else []


def _clears_of(data: dict) -> int:
    clears = data.get("clears")
    return clears if isinstance(clears, int) and not isinstance(clears, bool) and clears > 0 else 0


def read_turns(user_key: str, project_id: str, session_id: str) -> list[dict]:
    """The session's turns, oldest first. Missing/corrupt file → empty list."""
    return _turns_of(_read(_session_path(user_key, project_id, session_id)))


def read_session(user_key: str, project_id: str, session_id: str) -> tuple[list[dict], int]:
    """The session's turns, oldest first, and how many times its chat was
    cleared (:func:`clear_turns`), both from one read of its file."""
    data = _read(_session_path(user_key, project_id, session_id))
    return _turns_of(data), _clears_of(data)


def a_persons_message(turn: dict) -> bool:
    """Whether *turn* is a message a person wrote: a user turn that is not
    the task the runtime recorded for a delegate (:data:`DELEGATED_TURN_PREFIX`)."""
    if not isinstance(turn, dict):
        return False
    text = turn.get("text")
    return turn.get("role") == "user" and isinstance(text, str) and not text.startswith(DELEGATED_TURN_PREFIX)


def last_exchange(turns: list[dict]) -> tuple[str, str] | None:
    """What a person's next message in a conversation of *turns* follows: the
    text of the last message a person wrote (:func:`a_persons_message`), and
    of the agent's answer to it, the turn after it, "" when there is none or
    it is an error. None when no person wrote one."""
    at = next((at for at in reversed(range(len(turns))) if a_persons_message(turns[at])), None)
    if at is None:
        return None
    answer = turns[at + 1] if at + 1 < len(turns) else {}
    answered = answer.get("role") == "agent" and not answer.get("error") and isinstance(answer.get("text"), str)
    return turns[at]["text"], answer["text"] if answered else ""


def make_turn(
    role: str,
    text: str,
    *,
    error: bool = False,
    execution: dict | None = None,
    content: list | None = None,
    by: dict | None = None,
    for_agents: bool = False,
    asked: dict | None = None,
) -> dict:
    """One turn of a transcript. *by*, on a person's message, names who wrote
    it, as a point of the dataflow's history names a person (``{kind,
    account, name}``): the owner and the editors the owner invited share an
    attachment's chat. *for_agents*: a turn the agents read, which the chat
    does not draw (``forAgents``), its news said elsewhere in the chat.
    *asked*, on the turn that hands an agent a task another agent asked of
    it: ``{by, task}``, which the chat draws as one quiet line, "Asked by the
    <by>: <task>.", where the agents read the turn's text."""
    if role not in TURN_ROLES:
        raise SessionError(f"turn role must be one of {TURN_ROLES}, got {role!r}")
    turn: dict = {
        "role": role,
        "text": text,
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    if by:
        turn["by"] = by
    if for_agents:
        turn["forAgents"] = True
    if asked:
        turn["asked"] = asked
    if error:
        turn["error"] = True
    if execution is not None:
        # Execution record (memo dev/37): the transcript IS the run history —
        # id, DEC-031 pins, duration, status, Actual usage ride the agent turn.
        turn["execution"] = execution
    if content:
        # Typed content parts (memo dev/39): validated structured content —
        # suggested prompts, cards — rides the agent turn it belongs to.
        turn["content"] = content
    return turn


#: What is told of a chat the server changed: each called with the dataflow's
#: key, its id and the attachment's id, after the write. The chat turns
#: register theirs (``turns/turn_jobs.py``): the room hears which chat changed.
_change_hooks: list = []


def when_changed(hook) -> None:
    """Call *hook* with ``(user_key, project_id, attachment_id)`` each time a
    chat changes: a turn appended (:func:`append_turns`), a card's status set
    (:func:`update_proposal_status`, :func:`update_change_status`) or the chat
    cleared (:func:`clear_turns`)."""
    if hook not in _change_hooks:
        _change_hooks.append(hook)


def _changed(user_key: str, project_id: str, attachment_id) -> None:
    """Tell :func:`when_changed`'s hooks that the chat of *attachment_id*
    changed. A hook that fails never fails the write, which stands."""
    if not isinstance(attachment_id, str):
        return
    for hook in list(_change_hooks):
        try:
            hook(user_key, project_id, attachment_id)
        except Exception:  # noqa: BLE001 - the write stands whether or not it was told
            log.exception("the change of chat %s of %s could not be told", attachment_id, project_id)


def append_turns(
    user_key: str, project_id: str, session_id: str, attachment_id: str, new_turns: list[dict],
    *, told_by_its_ask: bool = False,
) -> list[dict]:
    """Append turns and persist; returns the full transcript. The change is
    told (:func:`when_changed`), unless *told_by_its_ask*: the exchange of a
    chat turn, whose own events carry it to every tab that follows the chat.
    Every key of the dataflow's members is taken out of the new turns first
    (``sink_keys``)."""
    path = _session_path(user_key, project_id, session_id)
    new_turns = sink_keys.scrub(list(new_turns), dataflow=project_id, accounts=(user_key,))
    with _writing(user_key, project_id):
        turns = read_turns(user_key, project_id, session_id) + list(new_turns)
        _write(path, session_id, attachment_id, turns, _clears_of(_read(path)))
    if new_turns and not told_by_its_ask:
        _changed(user_key, project_id, attachment_id)
    return turns


def update_proposal_status(
    user_key: str, project_id: str, session_id: str, proposal_id: str, status: str
) -> bool:
    """Set the status of one persisted proposal part (memo dev/41).

    The transcript stays the display record of a proposal's lifecycle: apply/
    dismiss/supersede update the part in place (the one sanctioned turn edit —
    it changes proposal state, never text). Returns True when a part was
    updated; a missing session/part is False, never an error."""
    return _set_part_status(user_key, project_id, session_id, "proposal", "proposalId", proposal_id, status)


def update_change_status(
    user_key: str, project_id: str, session_id: str, change_id: str, status: str, *, also: dict | None = None
) -> bool:
    """Set the status of one persisted change part: an agent's change, undone
    from the chat, with the fields *also* gives (a plan undone anyway: who
    typed where; a network's fixes: which of them are undone, the change
    still applied while one is left). Returns True when a part was updated."""
    return _set_part_status(user_key, project_id, session_id, "change", "changeId", change_id, status, also=also)


def _set_part_status(user_key: str, project_id: str, session_id: str, kind: str, key: str,
                     part_id: str, status: str, *, also: dict | None = None) -> bool:
    """Set *status* on the transcript's parts of type *kind* whose *key* is
    *part_id*, with the fields *also* gives; whether any changed. A change
    is told (:func:`when_changed`)."""
    path = _session_path(user_key, project_id, session_id)
    if not path.exists():
        return False
    put = {**sink_keys.scrub(dict(also or {}), dataflow=project_id, accounts=(user_key,)), "status": status}
    with _writing(user_key, project_id):
        turns = read_turns(user_key, project_id, session_id)
        changed = False
        for turn in turns:
            for part in turn.get("content") or []:
                if (
                    isinstance(part, dict)
                    and part.get("type") == kind
                    and part.get(key) == part_id
                    and any(part.get(name) != value for name, value in put.items())
                ):
                    part.update(put)
                    changed = True
        if not changed:
            return False
        data = _read(path)
        attachment_id = data.get("attachmentId")
        _write(path, session_id, attachment_id, turns, _clears_of(data))
    _changed(user_key, project_id, attachment_id)
    return True


def _finders_told_of(turns: list) -> set:
    """The Dataset Finders' chats whose line says that *turns* hold the card
    of their candidates (a card's ``finderAttachmentId``): chats told when
    these turns go, so their line stops saying so."""
    return {
        part["finderAttachmentId"]
        for turn in turns if isinstance(turn, dict)
        for part in turn.get("content") or []
        if isinstance(part, dict) and part.get("type") == "datasetCandidates"
        and isinstance(part.get("finderAttachmentId"), str)
    }


#: What else goes with a cleared chat: each called with the dataflow's key,
#: its id and the attachment's id, after the chat's file is emptied. The
#: pictures its turns saw register theirs (``repositories/view_pictures.py``).
_clear_hooks: list = []


def when_cleared(hook) -> None:
    """Call *hook* with ``(user_key, project_id, attachment_id)`` each time a
    chat is cleared (:func:`clear_turns`)."""
    if hook not in _clear_hooks:
        _clear_hooks.append(hook)


def _cleared(user_key: str, project_id: str, attachment_id) -> None:
    """Tell :func:`when_cleared`'s hooks that the chat of *attachment_id* was
    cleared. A hook that fails never fails the clear, which stands."""
    for hook in list(_clear_hooks):
        try:
            hook(user_key, project_id, attachment_id)
        except Exception:  # noqa: BLE001 - the clear stands whether or not what goes with it went
            log.exception("what goes with chat %s of %s when it is cleared failed", attachment_id, project_id)


def clear_turns(user_key: str, project_id: str, session_id: str, attachment_id: str) -> int:
    """Empty the transcript but keep the session file/id, and count the
    clear; returns the times the chat was cleared. What goes with the chat
    goes (:func:`when_cleared`). Told (:func:`when_changed`), and so is each
    Finder's chat whose line said the card of its candidates was in this
    one."""
    path = _session_path(user_key, project_id, session_id)
    with _writing(user_key, project_id):
        finders = _finders_told_of(read_turns(user_key, project_id, session_id))
        clears = _clears_of(_read(path)) + 1
        _write(path, session_id, attachment_id, [], clears)
    _cleared(user_key, project_id, attachment_id)
    _changed(user_key, project_id, attachment_id)
    for finder in finders - {attachment_id}:
        _changed(user_key, project_id, finder)
    return clears


def delete_session(user_key: str, project_id: str, session_id: str) -> None:
    """Remove the transcript file entirely (detach / orphan-prune GC)."""
    try:
        _session_path(user_key, project_id, session_id).unlink(missing_ok=True)
    except (SessionError, OSError):
        # Best-effort GC: a malformed legacy id or racing delete never blocks
        # the detach/prune that triggered it.
        pass


#: What else ends with a removed attachment: each called with the dataflow's
#: key, its id and the attachment ids, after their transcripts are deleted.
#: The chat turns register theirs (``turns/turn_jobs.py``): an attachment's
#: asks end with it.
_removal_hooks: list = []


def when_removed(hook) -> None:
    """Call *hook* with ``(user_key, project_id, attachment_ids)`` each time
    attachments leave a dataflow (:func:`delete_sessions_of`)."""
    if hook not in _removal_hooks:
        _removal_hooks.append(hook)


def delete_sessions_of(user_key: str, project_id: str, records) -> None:
    """Delete the transcript of each attachment record of *records* a write
    took out of the dataflow: a transcript lives exactly as long as its
    attachment. Every removal of attachments ends here, after its write:
    a detach, removing an agent from the dataflow, a save or a plan that
    deletes the node or the connection an agent is attached to. What else
    ends with them is told (:func:`when_removed`), and each Finder's chat
    whose line said the card of its candidates was in one of them is told it
    changed (:func:`when_changed`)."""
    removed = []
    finders: set = set()
    for record in records or ():
        if not isinstance(record, dict):
            continue
        session_id = record.get("sessionId")
        if isinstance(session_id, str):
            try:
                finders |= _finders_told_of(read_turns(user_key, project_id, session_id))
            except (SessionError, OSError, ValueError):
                pass  # an unreadable transcript names no Finder's chat to tell
            delete_session(user_key, project_id, session_id)
        if isinstance(record.get("attachmentId"), str):
            removed.append(record["attachmentId"])
    for finder in finders - set(removed):
        _changed(user_key, project_id, finder)
    if removed:
        for hook in list(_removal_hooks):
            try:
                hook(user_key, project_id, removed)
            except Exception:  # noqa: BLE001 - what else ends never blocks the removal
                log.exception("what ends with attachments %s of %s failed", removed, project_id)


def context_messages(turns: list[dict], limit: int = CONTEXT_WINDOW_TURNS) -> list[dict]:
    """Map the last ``limit`` non-error turns to OpenAI-style chat messages.

    Error markers are display-only history and are excluded from provider
    context. An agent turn's changes follow its text, each as its card says
    what it did and whether it was undone, so a later run knows what landed:
    a plan's topology verdict among it; then a line for each picture it saw,
    one for each network it checked, one for each call of a package's tool
    that keeps one, its report without the rows its card shows, and why
    nothing it ran when its Stop or its clock came is kept.
    """
    usable = [
        t
        for t in turns
        if isinstance(t, dict)
        and t.get("role") in TURN_ROLES
        and isinstance(t.get("text"), str)
        and not t.get("error")
    ]
    role_map = {"user": "user", "agent": "assistant"}
    return [{"role": role_map[t["role"]],
             "content": t["text"] + _changes_said(t) + _pictures_said(t) + _networks_said(t) + _tools_said(t)
             + _report_said(t) + _stopped_said(t)}
            for t in usable[-limit:]]


def _stopped_said(turn: dict) -> str:
    """Why nothing of what *turn* ran when its Stop or its clock came is kept,
    as its record says it (``stoppedNote``), on a line of its own: a later
    turn knows that the node the builders' check ran was not judged."""
    execution = turn.get("execution") if isinstance(turn.get("execution"), dict) else {}
    note = execution.get("stoppedNote")
    return f"\n\n{note}" if isinstance(note, str) and note.strip() else ""


def _changes_said(turn: dict) -> str:
    """The changes *turn* holds, each in one bracketed line."""
    said = []
    for part in turn.get("content") or []:
        if not (isinstance(part, dict) and part.get("type") == "change"):
            continue
        lines = "; ".join(str(line) for line in part.get("lines") or [])
        undone = " (undone)" if part.get("status") == "undone" else ""
        said.append(f"[{part.get('summary')}{undone}{': ' + lines if lines else ''}]")
    return ("\n\n" + "\n".join(said)) if said else ""


def _pictures_said(turn: dict) -> str:
    """The pictures *turn* saw (``view.picture`` or ``node.output.picture``),
    each in one line: a later turn's request holds the line alone, never the
    picture."""
    said = [
        pictures.seen_line(part.get("nodeId"), part.get("tool"))
        for part in turn.get("content") or []
        if isinstance(part, dict) and part.get("type") == "picture"
    ]
    return ("\n\n" + "\n".join(said)) if said else ""


def _networks_said(turn: dict) -> str:
    """The networks *turn* checked, each in one line (``networks.said``): a
    later turn knows the call and its counts, and no place it found."""
    said = [
        networks.said(part)
        for part in turn.get("content") or []
        if isinstance(part, dict) and part.get("type") == networks.TYPE
    ]
    return ("\n\n" + "\n".join(said)) if said else ""


def _tools_said(turn: dict) -> str:
    """What *turn*'s calls of packages' tools found, each in the one line its
    part keeps (``package_tools.said``)."""
    said = [
        line for part in turn.get("content") or []
        if isinstance(part, dict) and part.get("type") == package_tools.TYPE and (line := package_tools.said(part))
    ]
    return ("\n\n" + "\n".join(said)) if said else ""


def _report_said(turn: dict) -> str:
    """The report *turn* ended with, in one line (``reports.said``): a later
    turn, such as one asked to run the checks again, knows what was checked
    and tried, and no row a check fails."""
    said = [
        reports.said(part)
        for part in turn.get("content") or []
        if isinstance(part, dict) and part.get("type") == reports.TYPE
    ]
    return ("\n\n" + "\n".join(said)) if said else ""

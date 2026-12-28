"""One chat turn on an attachment, as an object (memo dev/142, B3; re-derived on enh/agent-catalog).

``run_attachment`` and ``stream_attachment`` (memo dev/22) used to be two
copies of the same tool loop (memos dev/41/48), one blocking, one
streaming with dev/39's tail withholding, that drifted by a branch here and
an event there. :class:`AttachmentTurn` is that loop once. Every turn runs as
a job (``turn_jobs.py``) whose events reach the dataflow's room, so it always
yields them (:meth:`_emit`). Its provider round is two methods with one result
shape: a streamed one (:meth:`_streaming_round`), whose deltas are the reply as
it is written, and a blocking one (:meth:`_blocking_round`) for an ask whose
answer waits for the whole turn, whose reply arrives with its ``done``.

What a turn does: admission before dispatch (dev/40), the pick of the skills
its message needs (:meth:`_pick_skills`), the native-tools
fallback to the fenced protocol, the plan and tool correction rounds (dev/54,
#245), delegate rounds with what the runtime makes of their success: code written, drafts,
candidates, notes (dev/73/90/95/114), each change that lands as a ``change``
event, settlement and the persisted exchange, the title, and
review_required/content/done.

A request that carries a picture (``view.picture``) and that its model's
server refuses with a 400, 413 or 422 (``providers.PicturesRefused``) is no
refusal of the tools: it is asked again once, on the same protocol, each
call's result that carried a picture saying none was sent, and the rest of
the turn sends no picture: a later call of ``view.picture`` answers at once
that none can be sent in this turn, and asks no tab
(``_RunConversation.withhold_pictures``). Only a refusal of a request with no
picture falls back to the fenced protocol.

Any other request that the server refuses with one of those, for a reason
Curio does not know, is asked again once without the skills picked for the
message, when it held some, on the same protocol
(:meth:`AttachmentTurn._set_the_picks_aside`). Answered so, the turn goes on
without them. Refused again, the refusal was not of them, and says what any
other does: that the model takes no tools, after which the fenced request
holds the picked skills again (:meth:`AttachmentTurn._fall_back`), or that the
turn failed.

The rounds are the agent's work in the dataflow's room (:meth:`at_work`): it
joins as they begin, with who asked and the skills its run holds, and leaves
as they end, before the reply's settlement and its last events.

What ends a turn
================

A turn runs until its model answers with no call: after each round (a call
it ran, a plan block, a delegation, a correction) the model is asked again,
every call offering the tools (``tool_choice`` auto), and no count of rounds
ends it. A plan written as a block is answered as a native call of the plan
is, its result in the conversation, on either protocol. Each other end keeps
what the turn said and landed until then, adds its own line at the end of
the reply, which later turns read with the rest of it, and is named in the
record (``endedBy``, beside the model's replies, ``rounds``):

- Stop (:class:`Stop`): someone asked the turn to stop. It stops at its next
  step, between two pieces of the reply or before its next round, never in
  the middle of a tool's or a delegate's landing, and a model call it waits
  for, its own or a delegate's, whole or streamed, ends within seconds
  (``providers.bounded``), the native-tools trial its preparation or a
  delegate's asks among them, which then keeps no answer, so the next turn
  asks again. So does a try it waits for (``dataflow_tries.TryRun``), the
  builders' check's run of its node among them: the sandbox ends the steps
  that run and nothing they make is kept, and, for the builders' check, the
  delegate is not asked and the record says so (``stoppedNote``,
  :meth:`AttachmentTurn._check_run`). A package's tool ends its work, and
  settings, a selection or a map's edits that have not landed by then do not
  land (``changes.as_it_is_now``), which the chat says of the call. Its
  record names who stopped it (``stoppedBy``).
- The clock (``policy.TURN_DEADLINE_S``, 15 minutes from the turn's start,
  its delegates' runs counted): the turn ends as at Stop, at its next step
  or within seconds of a call it waits for, with ``turn.ended-at-deadline``.
- Rounds that change nothing (``policy.UNCHANGED_ROUNDS``, 4 in a row): a
  call refused (its grant, its params, a check), a call not run (the run's
  web calls spent, ``tool_rounds.NotRun``), a call written as text, a request
  or a plan the parser could not take, an empty reply, a call made again
  with the result it had before (:meth:`AttachmentTurn._changed_by`), or a
  change, a proposal or a delegation that succeeded asked for again with
  nothing landed since, which is not made twice
  (:meth:`AttachmentTurn._made_again`). Anything that landed, or a result
  the turn had not had, begins the count again, and a call made again after
  its result was left out counts as such a result, once
  (:meth:`AttachmentTurn._forget`). The turn ends with
  ``turn.ended-unchanged``.

A plan its last rounds asked for again and could not make gets the card that
says why, whether the turn ends on its answer, on rounds that changed
nothing, on Stop or on its clock (:meth:`AttachmentTurn._plan_not_made`); a
request its last rounds could not make gets its card when the turn ends on
rounds that changed nothing.
- The model's context window: when the server refuses a request as too long
  for it (``providers.ContextWindowExceeded``), the results of the reads made
  before the last round are left out, one line each that names the call and
  says it can be made again (``_RunConversation.shrink``), and the request
  is asked once more. A call made again brings what its result held, a
  skill or a skill's file too. A change's, a proposal's and a delegation's
  results stay whole, and nothing is left out before such a refusal.
  Refused again, or with nothing left to leave out, the request is asked
  without the skills picked for the message (:meth:`_pick_skills`), and with
  none of those the turn ends with ``turn.ended-context-full``.
- The server's limit: a round whose server stopped the reply at its own
  limit (``ChatTurn.cut_at_output_cap``). What the model wrote stays, all but
  a block it began and did not close, and nothing that round asked for runs,
  since a call's arguments and a request's block are cut too. The line says
  the server stopped the reply (``turn.cut-by-server``), or the model while
  it was still thinking, when its server streamed thinking and no reply came
  (``turn.cut-while-thinking-by-server``), and names the limit when the
  request carried one, as an Anthropic request carries its model's
  (``ChatTurn.cut_at``: ``turn.cut-at-output-limit``,
  ``turn.cut-while-thinking``); a reply that reached the end of the model's
  context window says that (Anthropic's ``model_context_window_exceeded``,
  ``turn.cut-at-context-window``). The record says ``cutAtOutputLimit``.

A model may write a call as text in its own call syntax (OpenAI's harmony
format, whose ``<|start|>``, ``<|message|>`` and ``<|call|>`` no answer holds),
and its server then sends that text as the reply, as muse-glimmer's did when a
round offered it no call. Such a call is no text of the turn's. Both rounds
leave it out from its header to the reply's end (:func:`_without_call_markup`),
a stream shows no piece of it (:func:`_stream_without_call_markup`), and
nothing runs it: a run that may call tools is asked to make it as a call, a
correction round, and a run that may not answers with the text before it. A
reply with no call is the turn's answer, and an answer right after a plan's
refusal comes with the plan's card, which says why the plan was not made. A
reply that holds no text, no call and no part is no answer: it is a round
that changed nothing, and the model is asked again with the same tools,
after a line that says its reply was empty (``tool-round.empty-reply``).
"""

from __future__ import annotations

import dataclasses
import logging
import re
import threading
import time
import uuid
from contextlib import ExitStack

from utk_curio.backend.app.agents.application.tool_rounds import _RunConversation
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import reports
from utk_curio.backend.app.agents.domain import tool_names
from utk_curio.backend.app.agents.domain.counts import count_label
from utk_curio.backend.app.agents.infrastructure import provider_config
from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn
from utk_curio.backend.app.agents.infrastructure.providers import ContextWindowExceeded
from utk_curio.backend.app.agents.infrastructure.providers import NativeToolsRefused
from utk_curio.backend.app.agents.infrastructure.providers import PicturesRefused
from utk_curio.backend.app.agents.infrastructure.providers import ToolCall
from utk_curio.backend.app.agents.repositories import ledger
from utk_curio.backend.app.agents.application import builders_check as agents_builders_check
from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import dataset_resolution as agents_dataset_resolution
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import reports as agents_reports
from utk_curio.backend.app.agents.application import run_tools as agents_run_tools
from utk_curio.backend.app.agents.application import skill_picks as agents_skill_picks
from utk_curio.backend.app.agents.application import skill_runs as agents_skill_runs
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools as agents_tools
from utk_curio.backend.app.agents.application import view_pictures as agents_view_pictures
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.solve import simulation as agents_simulation
from utk_curio.backend.app.agents.application.turns import delegates as agents_delegates
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.application.turns import policy as agents_policy
from utk_curio.backend.app.agents.application.turns import prepare as agents_prepare
from utk_curio.backend.app.agents.application.turns import titles as agents_titles
from utk_curio.backend.app.agents.infrastructure import providers as agents_providers

log = logging.getLogger(__name__)

CONTINUE = "continue"
BREAK = "break"


#: The tools whose results a report's verdict rests on
#: (:meth:`AttachmentTurn._keep_report`).
_JUDGED_BY = ("node.check", "dataflow.try", "dashboard.try")


def _before_an_open_block(text: str) -> str:
    """*text* without a ```curio.v1 block it begins and never closes, which a
    reply its server cut can end inside: such a block is half written, a
    request or a card that cannot be read, so it is no text to show. A block
    begins on a line of its own, as ``content.split_tail`` reads one."""
    at = text.rfind("\n" + content.TAIL_FENCE)
    at = at + 1 if at != -1 else (0 if text.startswith(content.TAIL_FENCE) else -1)
    if at == -1 or "\n```" in text[at + len(content.TAIL_FENCE):]:
        return text
    return text[:at].rstrip()


#: The tokens of a model's own call syntax, OpenAI's harmony format, which no
#: answer holds. muse-glimmer's call written as text, in a round that offered
#: it no call, holds them, 118 of its 486 replies in the 11-24 skill evaluation:
#: ``<|start|>assistant to=node__read<|message|><atem:function_calls>...``, or
#: the same from ``to=`` on.
_CALL_TOKENS = ("<|start|>", "<|message|>", "<|call|>")
#: A call's header right before its ``<|message|>``: whom it is to, its native
#: name, after the role or alone.
_CALL_HEADER = r"(?:assistant[ \t]{1,8})?to=[\w.\-]{1,64}[ \t]{0,8}"
_CALL_HEADER_BEFORE_MESSAGE = re.compile(r"(?<!\w)" + _CALL_HEADER + r"\Z")
#: The native name a call's header gives.
_CALL_TO = re.compile(r"(?<!\w)to=([\w.\-]{1,64})")


def _prefixes(word: str) -> str:
    """A pattern of every prefix of *word* from its first character on."""
    pattern = ""
    for char in reversed(word):
        pattern = re.escape(char) + (f"(?:{pattern})?" if pattern else "")
    return pattern


#: The end of a text that may still become the start of a call's markup: a
#: token begun, or a header that may yet reach its ``<|message|>``.
_MAY_BEGIN_A_CALL = re.compile(
    "(?:" + "|".join(_prefixes(token) for token in _CALL_TOKENS) + r")\Z"
    + r"|(?<!\w)(?:" + "|".join((
        _prefixes("assistant"),
        r"assistant[ \t]{1,8}",
        r"(?:assistant[ \t]{1,8})?" + _prefixes("to="),
        _CALL_HEADER + "(?:" + _prefixes("<|message|>") + ")?",
    )) + r")\Z"
)
#: The longest text that may still become the start of a call's markup.
_CALL_START_MAX = len("assistant") + 8 + len("to=") + 64 + 8 + len("<|message|>")


def _call_markup_at(text: str, start: int = 0) -> int | None:
    """Where a call *text* writes in a model's own call syntax begins, at
    *start* or after: at its first token, or at the header right before it
    when that token is its ``<|message|>``. None when *text* holds no token."""
    found = [at for at in (text.find(token, start) for token in _CALL_TOKENS) if at != -1]
    if not found:
        return None
    at = min(found)
    if text.startswith("<|message|>", at):
        header = _CALL_HEADER_BEFORE_MESSAGE.search(text, max(start, at - _CALL_START_MAX), at)
        if header is not None:
            return header.start()
    return at


def _without_call_markup(text: str) -> tuple[str, str | None]:
    """*text* before a call it writes in a model's own call syntax, and the
    call, from its start to the end of *text*: the call's markup. *text* and
    None when it writes none."""
    at = _call_markup_at(text)
    if at is None:
        return text, None
    return text[:at].rstrip(), text[at:]


def _called_tool(markup: str) -> str | None:
    """The tool id the header of the call *markup* names, its native name's
    ``__`` read as ``.`` (``tool_names.tool_id_of``), or None."""
    end = markup.find("<|message|>")
    named = _CALL_TO.search(markup, 0, end if end != -1 else len(markup))
    return tool_names.tool_id_of(named.group(1)) if named is not None else None


def _stream_without_call_markup(events, markup: list):
    """*events*, a streamed round's, with a call the model writes in its own
    call syntax left out: from the call's start (:func:`_call_markup_at`), its
    text goes to *markup*, never released, and only the text before it passes
    on. Text that may still begin a call is held back until it cannot, or the
    round ends; every other event passes as it comes."""
    pending = ""  # the text received and not passed on yet
    last = ""  # the last character passed on: a header may not begin after a word's
    for event in events:
        if not isinstance(event, str):
            yield event
            continue
        if markup:
            markup.append(event)
            continue
        pending += event
        text = last + pending
        at = _call_markup_at(text, len(last))
        if at is not None:
            if at > len(last):
                yield pending[: at - len(last)]
            markup.append(pending[at - len(last):])
            continue
        held = _MAY_BEGIN_A_CALL.search(text, max(len(last), len(text) - _CALL_START_MAX))
        upto = (held.start() if held is not None else len(text)) - len(last)
        if upto > 0:
            yield pending[:upto]
            last, pending = pending[upto - 1], pending[upto:]
    if pending and not markup:
        yield pending


class Stop:
    """Someone's ask to stop a turn, which the turn takes at its next step;
    ``by`` names who asked, as a chat message names its writer."""

    def __init__(self):
        self._asked = threading.Event()
        self.by: dict | None = None

    def ask(self, by: dict | None) -> bool:
        """Ask the turn to stop, as *by*. False when it was asked already,
        whose stop stays the first one's."""
        if self._asked.is_set():
            return False
        self.by = by
        self._asked.set()
        return True

    def asked(self) -> bool:
        return self._asked.is_set()


class AttachmentTurn:
    """One turn: prepared and admitted on construction, run by :meth:`rounds`."""

    def __init__(self, user_key: str, project_id: str, attachment_id: str, message: str,
                 config, run_context, *, streaming: bool, stop: Stop | None = None,
                 pictures: agents_view_pictures.PictureAsks | None = None):
        # The turn's start, which its clock counts from (policy.TURN_DEADLINE_S).
        self.clock_started = agents_policy._turn_clock()
        self.user_key = user_key
        self.project_id = project_id
        self.attachment_id = attachment_id
        self.message = message
        self.config = config
        self.streaming = streaming
        self.stop = stop
        # Whether the turn stopped when it was asked to (:class:`Stop`).
        self.stopped = False
        # Whether a round's server stopped its reply at its limit, which ended the turn.
        self.cut = False
        # What ended the turn (the module docstring's "What ends a turn"):
        # answer, stop, clock, unchanged, context or cut.
        self.ended_by = "answer"
        # What the turn settled with (:meth:`settle_ok`), for an ask that waits for it.
        self.result: dict | None = None
        # The preparation asks the model, as the native-tools trial does for
        # a model Curio has no answer for yet, in the turn's Stop and clock,
        # as its rounds do: either ends the trial within seconds, with no
        # answer kept, and the rounds then end the turn as they begin.
        with agents_providers.bounded(self._stopping):
            (self.coord, self.session_id, messages, self.run_policy, self.wants_title,
             self.pins, self.loop_ctx) = agents_prepare._prepare_run(
                user_key, project_id, attachment_id, message, config, run_context
            )
        # dev/114: the current user text — turns persist AFTER the run, so the
        # grounding gate cannot read it from the session; a path the user typed
        # is the one human-trusted source of a local path.
        self.loop_ctx["message"] = message
        # Who asked, as the agent's peer in the room names them, read here in
        # the request: the changes the turn lands wait for anyone else.
        self.loop_ctx["room_asker"] = agents_room.asker()
        # The pictures the turn asks of a tab of the asker's, which the
        # route hands their answers (view_pictures), and whether the turn
        # was asked to stop, which ends a wait for one.
        self.loop_ctx["pictures"] = pictures
        self.loop_ctx["stopping"] = self._stopping
        self.execution_id = uuid.uuid4().hex
        # Atomic admission (dev/40): after validation (an invalid request never
        # consumes quota), before provider dispatch (a denied run never reaches a
        # provider). The reservation IS this execution (one id), and the price
        # snapshot pinned here is what settlement charges. For a stream, a
        # quota/budget denial surfaces as a plain 429 before any streaming
        # begins, and consumes/persists nothing.
        self.reservation = ledger.reserve(
            user_key,
            reservation_id=self.execution_id,
            llm_config_id=config.config_id,
            **self.run_policy["admit"],
        )
        self.usage_total: dict = {}
        self.usage_sink: dict = {}
        self.tool_calls: list = []
        self.delegations: list = []
        self.minted: list = []
        # The changes that landed, which a blocking ask's answer carries.
        self.landed: list = []
        self.folded: list[str] = []
        # The requests the turn ran (or refused, saying so), whose copies its
        # words drop (content.without_copies_of).
        self.ran_calls: list = []
        self.final_parts: list = []
        # The parts of the last block that holds a report, of any round's
        # reply, for the turn's card, and how many checks and tries the turn
        # had run when it was written (_keep_report).
        self.reported: list = []
        self.judged_before_report = 0
        self.conversation = _RunConversation(messages, self.loop_ctx)
        # The tools the turn's latest call offered (_RunConversation.offer).
        self.offered: dict = {}
        # The replies the model gave this turn (the record's rounds).
        self.replies = 0
        # The rounds in a row that changed nothing (_unchanged), the
        # corrections the turn asked for (each event's attempt), each result
        # a call had, by its call (_changed_by), and the calls whose results
        # were taken out of those as they were left out (_forget).
        self.unchanged = 0
        self.corrections = 0
        self.results_seen: set = set()
        self.forgotten: set[str] = set()
        # Each change or proposal the turn made, and each delegation that
        # succeeded, by its call, with the count of the turn's changes that
        # had landed once it was made (_made_again); and how the latest
        # delegation ended (_note_made).
        self.made: dict[str, int] = {}
        # Of those delegations, the checks, whose result is their text alone
        # (_note_made): one asked again is told its result still holds.
        self.checks: set[str] = set()
        self.delegated: str | None = None
        # Why nothing of what the turn ran when its Stop or its clock came is
        # kept, in words its agent reads again (_check_run).
        self.stopped_note: str | None = None
        # The server refused the latest request as too long for the model's
        # context window, which is asked once more with less (rounds).
        self.context_refused = False
        # Whether the latest request's answer has begun to come, and, until
        # one is answered, the skills picked for the message that a refused
        # request held and the next goes without (_set_the_picks_aside).
        self.answering = False
        self.set_aside: list[str] = []
        # The last round corrected a plan, so the next call is the plan's next
        # try (plan_corrected); this round is that try (plan_try); and what the
        # plan's last refusal said (plan_errors).
        self.plan_corrected = False
        self.plan_try = False
        self.plan_errors: list[str] = []
        # A reply's candidates block that did not parse was asked for once
        # more this turn (_asks_for_the_block).
        self.block_asked_again = False
        self.started = time.monotonic()

    def _emit(self, name: str, payload):
        yield (name, payload)

    def _stopping(self) -> bool:
        """Whether someone asked the turn to stop, or its clock ran out
        (``policy.TURN_DEADLINE_S``), which it takes as a stop."""
        if self.stop is not None and self.stop.asked():
            return True
        return agents_policy._turn_clock() - self.clock_started >= agents_policy.TURN_DEADLINE_S

    def _stop_here(self, shown: str = "") -> None:
        """End the turn at Stop, or at its clock, which ends it as Stop does:
        what the round showed (*shown*) stays, a plan its last round, or the
        round before, asked for again was not made, and its card says why
        (:meth:`_plan_not_made`), and the clock's line says why it ended."""
        if shown:
            self.folded.append(shown)
        self._plan_not_made()
        if self.stop is not None and self.stop.asked():
            self.stopped = True
            self.ended_by = "stop"
            return
        self._end("clock", agent_text.message("turn.ended-at-deadline", minutes=agents_policy.TURN_DEADLINE_S // 60))

    def _end(self, why: str, line: str) -> None:
        """End the turn for *why* (``endedBy``), with *line* at its reply's end."""
        self.folded.append(line)
        self.ended_by = why

    def at_work(self):
        """The turn's agent at work in the dataflow's room for its rounds
        (``in_the_room.at_work``): named after its manifest, asked by whoever
        sent the message, holding the skills its run holds. A skill it loads
        joins them (``tool_rounds``)."""
        return agents_room.at_work(
            self.user_key, self.project_id, self.attachment_id,
            coord=self.coord, manifest=self.loop_ctx.get("manifest"), who=self.loop_ctx["room_asker"],
            skills=agents_room.held_skills(self.loop_ctx.get("skills")),
        )

    # ── the skills of the message ───────────────────────────────────────────

    def _pick_skills(self) -> None:
        """Before the first round, have the turn's model pick the skills its
        message needs (``skill_picks.pick``), which the turn then holds whole
        and the room is shown. No pick, or one that cannot be handed over,
        leaves the turn as it was. What the request spent is the turn's,
        whatever it answered; it is no reply of the turn's
        (:attr:`replies`)."""
        run_skills, spent = self.loop_ctx.get("skills"), {}
        picked = agents_skill_picks.pick(self.config, self.message, run_skills,
                                         before=self.loop_ctx.get("last_exchange"), usage_out=spent)
        agents_policy._add_usage(self.usage_total, spent)
        if picked is None:
            return
        try:
            self._hold_picked(picked)
        except Exception:  # noqa: BLE001 - a turn never fails for its pick
            log.warning("the skills picked for attachment %s could not be handed over", self.attachment_id,
                        exc_info=True)
            agents_skill_runs.hold_picked(run_skills, None)
            return
        agents_tool_rounds._show_the_room_its_skills(self.project_id, self.loop_ctx)

    def _hold_picked(self, names: list[str] | None) -> None:
        """The run holds the skills *names* picked for its message, or none
        and no pick for None (``skill_runs.hold_picked``): its system turn is
        composed again on each protocol, and its pins say so."""
        agents_skill_runs.hold_picked(self.loop_ctx["skills"], names)
        self.conversation.compose_again(self.loop_ctx["compose"])
        self.pins["skills"] = self.loop_ctx["skills"].pins()

    def _set_the_picks_aside(self) -> bool:
        """The model's server refused a request for a reason Curio does not
        know: have the next one hold none of the skills picked for the
        message. False when the refused one held none, so the refusal is of
        something else."""
        picked = self.pins.get("skills", {}).get("picked") or []
        if picked:
            self.set_aside = picked
            self._hold_picked(None)
        return bool(picked)

    def _fall_back(self, refusal: Exception) -> None:
        """The model's server takes no native tools after all: the turn goes
        on, on the fenced protocol. The skills picked for the message that
        the refused request was asked without, which was not of them, are
        held again."""
        self.conversation.fall_back(refusal, self.pins)
        if self.set_aside:
            self._hold_picked(self.set_aside)
            self.set_aside = []

    # ── the loop ────────────────────────────────────────────────────────────

    def rounds(self):
        """The tool loop (memos dev/41/48), after the pick of the message's
        skills (:meth:`_pick_skills`): parse → execute granted read tool
        / mint proposal / run depth-1 delegate → re-prompt, until the model
        answers with no call or the turn ends otherwise (the module
        docstring's "What ends a turn"). Each streamed round streams its own
        deltas; a toolRequest tail becomes tool events and a delegateRequest
        tail becomes delegate events, never text. A stop, or the clock, ends
        the loop before its next round, or in a round as the model writes or
        while the turn waits for it, a delegate's call among them
        (``providers.CallEnded``): what the model showed stays, and nothing
        it asked for in that round runs. A round its server cut ends it too
        (:meth:`_cut`)."""
        self._pick_skills()
        while True:
            if self._stopping():
                self._stop_here()
                break
            self.usage_sink, self.answering = {}, False
            try:
                result = yield from self._provider_round()
            except agents_providers.CallEnded:
                # Stop, or the clock, ended a blocking round's call before
                # the model answered: nothing came, and nothing runs.
                self._stop_here()
                break
            except PicturesRefused:
                # The endpoint refused a request that carried a picture: the
                # same round once more, on the same protocol, a line in place
                # of each picture, as the rest of the turn's pictures go. The
                # request asked again carries none, so its own refusal is
                # handled as any other request's.
                if not self.conversation.withhold_pictures():
                    raise
                continue
            except NativeToolsRefused as refusal:
                # The same round again, without the skills picked for the
                # message, or, when it held none, on the fenced protocol: the
                # endpoint takes no native tools after all.
                if not self._set_the_picks_aside():
                    self._fall_back(refusal)
                continue
            except ContextWindowExceeded:
                # Too long for the model's context window: the same round once
                # more, the results before the last round left out, then once
                # more without the skills picked for the message.
                left_out = [] if self.context_refused else self.conversation.shrink()
                if left_out:
                    self._forget(left_out)
                    self.context_refused = True
                elif self.pins.get("skills", {}).get("picked"):
                    self._hold_picked(None)
                else:
                    self._end("context", agent_text.message("turn.ended-context-full"))
                    break
                continue
            except Exception as exc:
                # Another refusal, before a word of the answer: the same round
                # again without the skills picked for the message.
                if self.answering or not agents_providers.is_refusal(exc) or not self._set_the_picks_aside():
                    raise
                continue
            self.context_refused, self.set_aside = False, []
            self.replies += 1
            self._keep_report(result["reply"])
            # Only a correction of a plan in this round makes the next its try.
            self.plan_try, self.plan_corrected = self.plan_corrected, False
            if self.usage_sink:
                # dev/80: interim Actual sums, once per provider round — the
                # client's live token counter ticks during long tool loops.
                # Additive; old clients skip unknown events.
                yield from self._emit("usage", {"usage": dict(self.usage_total)})
            if result.get("stopped") or self._stopping():
                # What the round showed stays; what it asked for does not run.
                self._stop_here(result["shown"] if result.get("stopped") else result["visible"])
                break
            if result["turn"].cut_at_output_cap:
                self._cut(result)
                break
            parts = result["parts"]
            req = parts[0] if parts and parts[0].get("type") in ("toolRequest", "delegateRequest") else None
            native_calls = self.conversation.native_calls(result["turn"])
            if native_calls:
                # A native call is the round's request, whatever the text says.
                token = yield from self._native_call_request(native_calls, result)
                if token == CONTINUE:
                    continue
                if token == BREAK:
                    break
                req = token
            if req is None:
                outcome = yield from self._reply_without_request(result)
                yield from self._emit_landed()
                if outcome == CONTINUE:
                    continue
                if outcome == BREAK:
                    break
                req = outcome  # a RECOVERED request (#245) takes the shared path below
            if result["visible"].strip():
                self.folded.append(result["visible"])
            # The turn runs it: a copy of it the words keep, as the model wrote
            # both, is no call that did not run (:meth:`settle_ok`).
            self.ran_calls.append(req)
            # What runs, and what is kept, shown and counted of it, names a
            # node its model wrote marks around by its id alone.
            req = agents_tool_rounds._with_plain_ids(self.user_key, self.project_id, req)
            # The call as it runs, as _made_again keys it, before a check or a
            # mint reads, and may change, what it gives.
            key = agents_tool_rounds._request_key(req)
            landed, minted = len(self.landed), len(self.minted)
            if req["type"] == "delegateRequest":
                changed = yield from self._delegate_round(req, result, native_calls)
            else:
                changed = yield from self._tool_round(req, result, native_calls)
            yield from self._emit_landed()
            self._note_made(req, key, landed, minted)
            if self._stopping():
                # Stop, or the clock, came while the round ran, such as while
                # the builders' check ran its node: the turn ends here.
                self._stop_here()
                break
            if self._unchanged(changed or len(self.landed) > landed):
                self._end_unchanged()
                break

    def _keep_report(self, reply: str) -> None:
        """Keep the last report of a round's *reply* for the turn's card,
        whatever the round went on with: more words, a call, Stop, or its
        server's cut. An earlier round's stands without the follow-up prompts
        beside it, which the rounds since may have answered, and only until a
        later one is written, one that does not read among them, or until
        something is checked or tried, of which its verdict knows nothing
        (:meth:`settle_ok`)."""
        blocks = content.report_blocks(reply)
        if blocks:
            match, self.reported = blocks[-1]
            self.judged_before_report = self._judged()
            reply = reply[match.end():]
        else:
            self.reported = [one for one in self.reported if one["type"] == reports.TYPE]
        if f'"{reports.TYPE}"' in reply:
            self.reported = []

    def _judged(self) -> int:
        """How many of the turn's checks and tries ran so far."""
        return sum(call.get("tool") in _JUDGED_BY and call.get("status") == "ok" for call in self.tool_calls)

    def _unchanged(self, changed: bool) -> bool:
        """Count the round just added: one that changed nothing adds to the
        rounds in a row that did, and one that changed anything begins them
        again. True once the turn ends on them (``policy.UNCHANGED_ROUNDS``)."""
        self.unchanged = 0 if changed else self.unchanged + 1
        return self.unchanged >= agents_policy.UNCHANGED_ROUNDS

    def _changed_by(self, req: dict, status: str, text, *, key: str | None = None) -> bool:
        """Whether the call *req*, which ended *status* with *text*, changed
        anything: a result the turn had not had. A call refused, or not run
        (``tool_rounds.NotRun``), changed nothing, nor did a call made again
        with the result it had before. *key* is the call's key when its
        caller took it before the round ran, else it is read from *req*
        (``tool_rounds._request_key``). What landed is its caller's to count."""
        if status == "refused" or isinstance(text, agents_tool_rounds.NotRun):
            return False
        result = (key or agents_tool_rounds._request_key(req), status, str(text))
        if result in self.results_seen:
            return False
        self.results_seen.add(result)
        return True

    def _forget(self, calls: list[str]) -> None:
        """The results of *calls*, by their keys, were left out of the
        conversation (``_RunConversation.shrink``): each call made again has a
        result the turn had not had (:meth:`_changed_by`), so a model that
        reads again what it lost goes on. Once a call: two results that never
        fit the model's context window together, each read again as the other
        is left out, still end the turn."""
        gone = set(calls) - self.forgotten
        self.forgotten |= gone
        self.results_seen = {seen for seen in self.results_seen if seen[0] not in gone}

    def _made_again(self, req: dict) -> bool:
        """Whether *req* asks again for a change or a proposal the turn made
        already, or for a delegation that succeeded: the same request
        (``tool_rounds._request_key``) as a call, a plan block or a
        delegation that landed a change or put one up for review, or as a
        delegation whose result is its text alone (``research.verify``),
        with no change of the turn's landed since. Such a call is not made
        again, so a model that sends the same node, plan, install, package,
        discovery or check round after round adds no copy of it nor runs its
        delegate again; its result says so, where what it made is
        (``tool-round.made-again``) or, for a check, that its result still
        holds (``tool-round.checked-again``), a call not run
        (``tool_rounds.NotRun``), a round that changed nothing.
        Once another change landed, the same request is made again, as it
        may change the dataflow back, and a package's tool goes on from its
        own edits and settings (:meth:`_note_made`). A delegation that failed
        is asked again."""
        return self.made.get(agents_tool_rounds._request_key(req)) == len(self.landed)

    def _note_made(self, req: dict, key: str, landed: int, minted: int) -> None:
        """Keep *req*, the round's call, as made (:meth:`_made_again`) when
        it landed a change or put one up for review, or delegated work that
        succeeded: a mutate tool's call that succeeded, or a delegation that
        ended ``ok`` (:attr:`delegated`) or did work (:meth:`_did_work`). One
        that succeeded and did none is a check, whose result is its text
        alone (:attr:`checks`). A call of a package's tool that landed edits
        or settings is not kept: what its function works on is other now, so
        the same call may go on, as one that changes so many lines a call. A
        selection changes nothing a tool reads. *key* is its key, taken
        before the round ran (``tool_rounds._request_key``); *landed* and
        *minted* are the counts of the turn's changes and of its parts before
        the round."""
        if req.get("type") == "delegateRequest":
            work = self._did_work(landed, minted)
            made = self.delegated == "ok" or work
            if made and not work:
                self.checks.add(key)
            elif made:
                self.checks.discard(key)
        else:
            goes_on = tool_names.of_package(str(req.get("tool"))) is not None and any(
                part.get("type") == "change" and part["kind"] != agents_changes.SELECTION for part in self.minted[minted:])
            made = (not goes_on and req.get("tool") in agents_run_tools.mutating(self.loop_ctx) and bool(self.tool_calls)
                    and self.tool_calls[-1].get("status") in agents_tool_rounds._NATIVE_OK_STATUSES)
        if made:
            self.made[key] = len(self.landed)

    def _did_work(self, landed: int, minted: int) -> bool:
        """Whether a delegation did more than answer, since the turn had
        *landed* changes and *minted* parts: a change of it landed, sent to
        the turn's events or not yet, or it added to the turn any part but
        its own ``delegation`` entry (a package draft's proposal, an
        install's, a card of dataset candidates)."""
        return len(self.landed) + len(self.loop_ctx.get("_landed") or ()) > landed or any(
            isinstance(part, dict) and part.get("type") != "delegation" for part in self.minted[minted:])

    def _in_words_alone(self, text: str, resolution, home: str | None) -> str:
        """*text*, the answer of a delegation that did no work, with what says
        that nothing changed after it (``delegate.in-words-alone``). An agent
        whose own chat keeps the work (*home*, which for work on a node may be
        the chat of the node's own agent), with a tool there that changes the
        dataflow or proposes an install, Curio's or a package's its manifest
        names, is one the user can ask for the change it writes of."""
        there, held = "", agents_run_tools.held_by_agent(resolution.manifest)
        its = agents_tools.resolve_grants(getattr(resolution.manifest, "tools", None) or (), held)
        if (home not in (None, self.loop_ctx.get("attachment_id"))
                and any(held[tool_id].effect == "mutate" for tool_id in its)
                and agents_spec_reads.attachment_agent_id(
                    self.user_key, self.project_id, home) == resolution.coord.split("@", 1)[0]):
            there = " " + agent_text.message("delegate.ask-there", agent=resolution.manifest.name)
        return f"{text}\n{agent_text.message('delegate.in-words-alone', there=there)}"

    def _end_unchanged(self) -> None:
        """End the turn on rounds that changed nothing: a plan its last round,
        or the round before, asked for again was not made, and its card says
        why (:meth:`_plan_not_made`); then the line that says why the turn
        ended."""
        self._plan_not_made()
        self._end("unchanged", agent_text.message("turn.ended-unchanged", rounds=agents_policy.UNCHANGED_ROUNDS))

    def _end_on_a_correction(self, result: dict, parts: list, *, visible: str | None = None):
        """End the turn on rounds that changed nothing, the last a correction:
        the reply's text stays, without the block it could not make
        (*visible*), with *parts*. A plan's block the stream held back shows
        after all, as the model's text (dev/54: a plan is a spec the user can
        read); a request's never does (``_handle_tool_reply``: its params may
        be a whole source file)."""
        if result.get("heldPlanTail"):
            yield from self._emit("delta", result["heldPlanTail"])
        shown = visible if visible is not None else result["visible"]
        if shown.strip():
            self.folded.append(shown)
        self.final_parts = list(parts)
        self._end_unchanged()

    def _cut(self, result: dict) -> None:
        """End the turn on a round whose server stopped the reply at its
        limit: its text stays, all but a block it began and did not close,
        and nothing it asked for runs (a call's arguments and a request's
        block are cut too), as with a stopped round. The reply ends with a
        line that says so, which later turns read with the rest of the reply:
        that the model's context window filled, when that stopped it
        (``ChatTurn.cut_at_context_window``); else it names the limit when the
        request carried one (``ChatTurn.cut_at``), and says the model was
        still thinking when its server streamed thinking and no reply came."""
        turn = result["turn"]
        kept = _before_an_open_block(result["visible"])
        if kept:
            self.folded.append(kept)
        thinking = turn.thinking and not kept
        limit = f"{turn.cut_at:,}" if turn.cut_at else None
        if turn.cut_at_context_window:
            line = agent_text.message("turn.cut-at-context-window")
        elif limit is not None and thinking:
            line = agent_text.message("turn.cut-while-thinking", limit=limit)
        elif limit is not None:
            line = agent_text.message("turn.cut-at-output-limit", limit=limit)
        elif thinking:
            line = agent_text.message("turn.cut-while-thinking-by-server")
        else:
            line = agent_text.message("turn.cut-by-server")
        self.cut = True
        self._end("cut", line)

    def _emit_landed(self):
        """Each change that landed since the last round, as a ``change``
        event: a tab no doc binds takes its canvas mutation, and every tab
        knows its chat holds a new change. A blocking ask's answer carries
        them too (``changes``)."""
        for landed in agents_changes.take_landed(self.loop_ctx):
            self.landed.append(landed)
            yield from self._emit("change", landed)

    def _native_call_request(self, native_calls: list, result: dict):
        """The round's request is its first native call. Returns the parsed
        request; CONTINUE for a call that could not be read, whose result
        asks for it again (a correction round); or BREAK when the turn ends
        on rounds that changed nothing: the text stays, and a change or a
        plan that could not be made gets its card."""
        req, call_errors = agents_tool_rounds._native_request(native_calls[0], agents_run_tools.of_run(self.loop_ctx))
        if req is not None:
            return req
        # A plan's call is corrected as a broken plan block is (dev/54).
        plan = agents_tool_rounds._is_plan_call(self.loop_ctx, native_calls[0])
        self.corrections += 1
        yield from self._emit("tool_revision", {"attempt": self.corrections, "errors": len(call_errors)})
        self.plan_corrected = plan
        if plan:
            self.plan_errors = list(call_errors)
        self.conversation.add_unreadable_call_round(result["turn"], call_errors)
        if not self._unchanged(False):
            return CONTINUE
        if result["visible"]:
            self.folded.append(result["visible"])
        if not plan and agents_tool_rounds._is_mutate_call(native_calls[0], self.loop_ctx):
            self.final_parts = [agents_tool_rounds._tool_cap_card(call_errors)]
        self._end_unchanged()
        return BREAK

    def _reply_without_request(self, result: dict):
        """Plan handling (dev/52 mint; dev/54 correction rounds), then the
        toolRequest twin (#245), then a call the model wrote as text in its
        own call syntax (``callMarkup``), when neither found a request: a
        plan block is the plan's call, answered as a native call of it is
        (:meth:`_plan_block_round`), a block whose mint raised before it
        changed anything as the plan's call that failed is
        (:meth:`_plan_block_failed`), and the turn goes on; a request or a
        plan the parser could not take is a correction round, which asks for
        it again, and so is a call written as text in a run that may call
        tools. A reply with none of them is the turn's answer, but for one
        with no text and no part, which is asked again
        (:meth:`_empty_reply`), and an answer right after a plan's refusal
        or failure gets the plan's card (:meth:`_plan_not_made`), as a turn
        that ends on such refusals does. Returns CONTINUE for a plan's round
        or a correction round, BREAK when the reply is final or the turn ends
        on rounds that changed nothing (:meth:`_end_on_a_correction`), or the
        recovered request."""
        kind, payload, visible_override, ran = agents_tool_rounds._handle_plan_reply(
            self.user_key, self.project_id, self.loop_ctx, result["reply"], result["parts"], self.minted,
            made_again=self._made_again,
        )
        if kind in ("mint", "again"):
            return (yield from self._plan_block_round(result, visible_override, ran))
        if kind == "failed":
            return (yield from self._plan_block_failed(result, ran))
        if kind == "correct":
            # Corrective prose is not folded: the invalid attempt never
            # reaches the user; the final round's text is the truth.
            self.corrections += 1
            self.plan_corrected, self.plan_errors = True, list(payload)
            yield from self._emit("plan_revision", {"attempt": self.corrections, "errors": len(payload)})
            self.conversation.add_text_round(
                result["reply"], agents_tool_rounds._plan_correction_message(payload),
                agents_tool_rounds._plan_correction_message(payload, native=True),
            )
            if not self._unchanged(False):
                return CONTINUE
            # The plan was not made: its card says why (_end_unchanged).
            yield from self._end_on_a_correction(
                result, [part for part in result["parts"] if part.get("type") != "dataflowPlan"],
            )
            return BREAK
        req = None
        if kind == "none":
            # #245: only once the plan handler has declined: a toolRequest the
            # parser could not take (wrong fence, trailing prose, correctable
            # params) must never fold into the chat as raw JSON.
            kind, payload, visible_override, extra = agents_tool_rounds._handle_tool_reply(
                self.loop_ctx, result["reply"], result["parts"]
            )
            if kind == "request":
                req = extra
            elif (kind == "none" and "callMarkup" in result
                    and (self.loop_ctx.get("granted") or self.loop_ctx.get("delegable"))):
                # A call written as text is asked for as a call. Should the
                # turn end on it, a change it named gets the card a request
                # block the parser could not take gets, which names the tool.
                kind, payload = "correct", [
                    agent_text.message("tool-round.call-as-text"), agent_text.message("tool-round.tool-fence"),
                ]
                called = _called_tool(result["callMarkup"])
                extra = (agents_tool_rounds._tool_cap_card([f"{called}: {payload[0]}"])
                         if called in agents_run_tools.mutating(self.loop_ctx)
                         else None)
            if kind == "correct":
                self.corrections += 1
                yield from self._emit("tool_revision", {"attempt": self.corrections, "errors": len(payload)})
                self.conversation.add_text_round(
                    result["reply"], agents_tool_rounds._tool_correction_message(payload),
                    agents_tool_rounds._tool_correction_message(payload, native=True),
                )
                if not self._unchanged(False):
                    return CONTINUE
                # The request was not made: the reply's text without its
                # block, and the card that says why.
                yield from self._end_on_a_correction(
                    result, [*result["parts"], *([extra] if extra else [])], visible=visible_override,
                )
                return BREAK
            if kind == "none" and self._asks_for_the_block(result, payload):
                yield from self._emit("tool_revision", {"attempt": self.corrections, "errors": 1})
                if not self._unchanged(False):
                    return CONTINUE
                yield from self._end_on_a_correction(result, payload)
                return BREAK
        if req is not None:
            # A RECOVERED request: fall through to the shared request path
            # with the block stripped from the text, so the grant re-check and
            # the mint apply.
            if visible_override is not None:
                result["visible"] = visible_override
            return req
        effective_visible = visible_override if visible_override is not None else result["visible"]
        if kind == "none" and not payload and "callMarkup" not in result and not result["reply"].strip():
            return self._empty_reply(result)
        if effective_visible.strip():
            self.folded.append(effective_visible)
        self.final_parts = payload
        # An answer right after a plan's refusal: the plan was not made, and
        # its card says why, never a silent drop under the answer.
        self._plan_not_made()
        return BREAK

    def _plan_block_round(self, result: dict, visible_override: str | None, ran: tuple):
        """A plan the reply wrote as a block, which landed or which the turn
        made already (``tool_rounds._handle_plan_reply``), answered as a
        native call of the plan is (:meth:`_tool_round`): the reply's text
        stays, the plan's result goes into the conversation, and the model is
        asked again, until it answers. A plan made so is kept as made
        (:meth:`_made_again`) by the key *ran* carries: the plan that landed,
        whichever block of the reply wrote it, as the model wrote it, taken
        before the mint wrote into the plan it read, so the same block sent
        again is not made again. Its tries are over (:meth:`_plan_not_made`).
        Returns CONTINUE, or BREAK when the turn ends on rounds that changed
        nothing."""
        req, key, status, text = ran
        visible = visible_override if visible_override is not None else result["visible"]
        if visible.strip():
            self.folded.append(visible)
        landed = len(self.landed)
        yield from self._emit_landed()
        if status in agents_tool_rounds._NATIVE_OK_STATUSES:
            self.made[key] = len(self.landed)
        self.plan_try = self.plan_corrected = False
        self.conversation.add_text_round(
            result["reply"], agents_tool_rounds._tool_result_message(req["tool"], status, text), req=req,
        )
        if self._unchanged(self._changed_by(req, status, text, key=key) or len(self.landed) > landed):
            self._end_unchanged()
            return BREAK
        return CONTINUE

    def _plan_block_failed(self, result: dict, ran: tuple):
        """A plan the reply wrote as a block whose mint raised before it
        changed anything (``tool_rounds._handle_plan_reply``'s ``failed``):
        the model is answered as :meth:`_tool_round` answers the plan's call
        that failed, a round counted as that call's is (:meth:`_changed_by`),
        and the plan's next try is open (:meth:`_plan_not_made`). The block
        adds no call to the run's record and no line of a call to the chat;
        :meth:`_tool_round` adds both for the call. Its words are not folded,
        as a correction's are not: the next round's are the truth, unless the
        turn ends on it (:meth:`_end_on_a_correction`). Returns CONTINUE, or
        BREAK when the turn ends on rounds that changed nothing."""
        req, key, status, text = ran
        self.plan_corrected, self.plan_errors = True, [text]
        self.conversation.add_text_round(
            result["reply"], agents_tool_rounds._tool_result_message(req["tool"], status, text), req=req,
        )
        if not self._unchanged(self._changed_by(req, status, text, key=key)):
            return CONTINUE
        # The plan was not made: its card says why (_end_unchanged).
        yield from self._end_on_a_correction(
            result, [part for part in result["parts"] if part.get("type") != "dataflowPlan"],
        )
        return BREAK

    def _asks_for_the_block(self, result: dict, parts) -> bool:
        """Whether the reply of the round *result* answers, which offers no
        candidates card (*parts*), is asked once more for its
        ``datasetCandidates`` block, which does not parse, with the parse
        error named (``delegates._candidates_block_error``), as a delegated
        Dataset Finder's reply is (``delegates._asked_again_for_the_block``):
        the reply of a node's Dataset Finder in its own chat, whose card the
        node waits on, as when the user asks it there for another search
        (``dataset_resolution.finds_for_its_node``). Once a turn, a correction
        round. Its text is not folded, as a plan's correction's is not: the
        reply that answers is the turn's, its card among it."""
        if self.block_asked_again:
            return False
        if any(isinstance(part, dict) and part.get("type") == "datasetCandidates" for part in parts or ()):
            return False
        why = agents_delegates._candidates_block_error(str(result.get("reply") or ""))
        if why is None or not agents_dataset_resolution.finds_for_its_node(
                self.user_key, self.project_id, self.attachment_id):
            return False
        self.block_asked_again = True
        self.corrections += 1
        self.conversation.add_text_round(result["reply"], {
            "role": "user", "content": agent_text.message("dataset.candidates-block-unparsed", error=why),
        })
        return True

    def _empty_reply(self, result: dict) -> str:
        """A reply with no text, no call and no part is no answer: a round
        that changed nothing, whose model is asked again with the same tools
        after a line that says its reply was empty (``tool-round.empty-reply``).
        A plan's try that came before it stays the next round's, so a plan a
        refusal asked for again is still the one the turn waits for. Returns
        CONTINUE, or BREAK when the turn ends on rounds that changed nothing
        (``policy.UNCHANGED_ROUNDS``)."""
        self.corrections += 1
        self.plan_corrected = self.plan_try
        self.conversation.add_text_round(
            result["reply"], {"role": "user", "content": agent_text.message("tool-round.empty-reply")},
        )
        if not self._unchanged(False):
            return CONTINUE
        self._end_unchanged()
        return BREAK

    def _plan_not_made(self) -> None:
        """A turn that ends with a plan its last round, or the round before,
        asked for again (``plan_corrected``, ``plan_try``) did not make it:
        its card says why, once, as for a plan whose every try was refused."""
        if not (self.plan_corrected or self.plan_try):
            return
        card = agents_tool_rounds._plan_cap_card(self.plan_errors)
        if card not in self.final_parts:
            self.final_parts = [*self.final_parts, card]

    def _re_prompt(self, result: dict, native_calls: list, req: dict, status: str, text,
                   *, result_msg: dict) -> None:
        if native_calls:
            self.conversation.add_call_round(result["turn"], req, status, text, fenced_feedback=result_msg)
        else:
            self.conversation.add_text_round(result["reply"], result_msg, req=req)

    # ── provider rounds ─────────────────────────────────────────────────────

    def _answered(self) -> None:
        self.answering = True
        self.conversation.answered(self.config, self.user_key)
        agents_policy._add_usage(self.usage_total, self.usage_sink)

    def _provider_round(self):
        """One call of the model, offered the tools the conversation gives it
        (:attr:`offered`). Its request carries no output limit: the model's
        server stops the reply at its own (``providers``, "A turn the server
        cut")."""
        self.offered = self.conversation.offer()
        if self.streaming:
            result = yield from self._streaming_round()
            self._answered()
            return result
        return self._blocking_round()

    def _blocking_round(self) -> dict:
        """One call of the model whose whole reply comes at once. Stop, or
        the clock, ends it within seconds while the model writes, raising
        ``providers.CallEnded`` (:meth:`rounds` ends the turn there)."""
        turn = ChatTurn.of(agents_providers.run_chat_turn(
            self.config,
            self.conversation.messages,
            usage_out=self.usage_sink,
            **self.offered,
        ))
        self._answered()
        # A call written as text is no text of the turn's: the round's reply
        # is what came before it, as a stream's is (_streaming_round).
        reply, markup = _without_call_markup(turn.text)
        if markup is not None:
            turn = dataclasses.replace(turn, text=reply)
        visible, parts = content.extract_content(reply)
        self._check_candidates(parts)
        result = {"reply": reply, "visible": visible, "parts": parts, "turn": turn}
        if markup is not None:
            result["callMarkup"] = markup
        return result

    def _check_candidates(self, parts: list) -> None:
        """dev/67-4: no unverified laundering. A candidates card the reply
        holds is checked before anyone sees it, as a delegated card is: its
        catalog rows against the Data Catalog listing, its external rows by
        the runtime's probe."""
        agents_grounding._ground_catalog_lanes(
            parts,
            lambda: agents_grounding._catalog_rows_for_discovery(self.user_key, self.project_id),
        )
        agents_grounding._verify_candidate_parts(parts, self.loop_ctx)

    @staticmethod
    def _hold_split(buf: str) -> tuple[str, str]:
        """Emit-now / keep split: retain the longest trailing suffix of *buf*
        that could still be the start of the tail-fence marker (≤ ~16 chars
        held back at any moment — imperceptible in the live transcript)."""
        marker = content.TAIL_FENCE
        for k in range(min(len(marker) - 1, len(buf)), 0, -1):
            if marker.startswith(buf[-k:]):
                return buf[:-k], buf[-k:]
        return buf, ""

    def _streaming_round(self):
        """Stream one provider round: yields ("delta", text) with the dev/39
        tail withholding, then returns {reply, visible, parts, turn}.
        ``heldPlanTail`` (dev/54): an INVALID tail that looks like a plan
        attempt is held instead of flushed — the correction round must not
        leak raw plan JSON to the user; the caller releases it when the turn
        ends on it (fail-open transparency, :meth:`_end_on_a_correction`).
        ``heldToolTail`` (#245): the same for a
        mutate toolRequest tail — and, unlike the plan tail, never released:
        the params are a whole source file, and streaming them as chat prose
        IS the bug (see ``_handle_tool_reply``). A stop asked meanwhile, or
        the clock, ends the round at the model's next piece, or within
        seconds while none comes (``providers.CallEnded``): it returns
        ``{stopped, shown, reply}``, *shown* the text its deltas showed and
        *reply* all the model wrote, and nothing more is read. The turn
        carries the stop reason the stream ended with; a tail held in a round
        its server cut is half written, so it is neither held for a
        correction nor released (:meth:`_cut`). A call the model writes as
        text in its own call syntax reaches none of this: the deltas come
        through :func:`_stream_without_call_markup`, which keeps it as
        ``callMarkup`` and never releases it, and the round's reply is what
        came before it, as a blocking round's is."""
        marker = content.TAIL_FENCE
        granted = self.loop_ctx.get("granted", [])
        hold_plan_tail = "dataflow.plan.write" in granted
        mutating = agents_run_tools.mutating(self.loop_ctx)
        hold_request_tail = bool(set(granted or []) & mutating)
        chunks: list[str] = []
        shown: list[str] = []  # what the round's deltas showed
        calls: list = []
        markup: list[str] = []  # a call written as text, from its start on
        buf = ""  # pass-mode text not yet emitted
        withheld: str | None = None  # not None → holding a candidate tail
        finish: dict = {}  # how the stream ended, once it has
        deltas = agents_providers.stream_chat_turn(
            self.config,
            self.conversation.messages,
            usage_out=self.usage_sink,
            finish=finish,
            **self.offered,
        )
        try:
            for delta in _stream_without_call_markup(deltas, markup):
                self.answering = True
                if self._stopping():
                    return {"stopped": True, "shown": "".join(shown), "reply": "".join(chunks)}
                if isinstance(delta, ToolCall):
                    calls.append(delta)  # a native call is an event, never text
                    continue
                if not isinstance(delta, str):
                    continue  # a text delta is a bare string
                chunks.append(delta)
                if withheld is not None:
                    withheld += delta
                    close = withheld.find("\n```", len(marker))
                    if close != -1 and withheld[close + 4 :].strip():
                        # Closed fence followed by more content: not terminal,
                        # so flush the closed block verbatim and rescan the
                        # rest. A report's never shows: it is the turn's card.
                        block = withheld[: close + 4]
                        if not content.report_blocks(withheld[: close + 5]):
                            shown.append(block)
                            yield ("delta", block)
                        buf = withheld[close + 4 :]
                        withheld = None
                    else:
                        continue
                else:
                    buf += delta
                idx = buf.find(marker)
                if idx != -1:
                    if buf[:idx]:
                        shown.append(buf[:idx])
                        yield ("delta", buf[:idx])
                    withheld = buf[idx:]
                    buf = ""
                else:
                    emit, buf = self._hold_split(buf)
                    if emit:
                        shown.append(emit)
                        yield ("delta", emit)
        except agents_providers.CallEnded:
            # Stop, or the clock, ended the call while the model wrote, or
            # before it sent anything: what the round showed stays.
            return {"stopped": True, "shown": "".join(shown), "reply": "".join(chunks)}
        finally:
            close_stream = getattr(deltas, "close", None)
            if close_stream is not None:
                close_stream()
        reply, called = _without_call_markup("".join(chunks) + "".join(markup))
        visible, parts = content.extract_content(reply)
        self._check_candidates(parts)
        turn = ChatTurn(text=reply, tool_calls=tuple(calls), stop_reason=str(finish.get("reason") or ""),
                        thinking=bool(finish.get("thinking")), output_limit=finish.get("limit") or None)
        result = {"reply": reply, "visible": visible, "parts": parts, "turn": turn}
        if called is not None:
            result["callMarkup"] = called
        # A tail its server cut is half written: neither held nor shown.
        if withheld is not None and not parts and not turn.cut_at_output_cap:
            if hold_plan_tail and (
                '"dataflowPlan"' in withheld or '"dataflow.plan.write"' in withheld
            ):
                # A failed plan attempt (dev/54): held for the correction
                # round instead of leaking raw JSON into the chat.
                result["heldPlanTail"] = withheld
            elif hold_request_tail and '"toolRequest"' in withheld and any(
                f'"{tool}"' in withheld for tool in mutating
            ):
                # #245: a failed mutate request. The old code fell to the
                # fail-open branch below and streamed the whole node source
                # into the transcript as it arrived.
                result["heldToolTail"] = withheld
            else:
                # Invalid or non-terminal tail: fail-open (dev/39 §4.2), the
                # withheld text is the model's, so it streams after all, but
                # for a report in it.
                yield ("delta", content.without_reports(withheld))
        elif withheld is None and buf:
            yield ("delta", buf)  # stream ended on a partial fence prefix
        return result

    # ── delegate and tool rounds ────────────────────────────────────────────

    def _delegate_round(self, req: dict, result: dict, native_calls: list):
        """Run the delegation *req* and answer it; returns whether it changed
        anything (:meth:`_changed_by`)."""
        yield from self._emit("delegate_requested", {"capability": req["capability"]})
        if self._made_again(req):
            # Its work landed or waits for review already, or its check's
            # result is the turn's, and nothing landed since: no run, and its
            # line says which.
            if agents_tool_rounds._request_key(req) in self.checks:
                line = agent_text.message("tool-round.checked-again")
            else:
                line = agent_text.message("tool-round.made-again")
            status, text, resolution = "error", agents_tool_rounds.NotRun(line), None
        else:
            status, text, resolution = agents_delegates._resolve_delegate_request(
                self.user_key, self.project_id, self.loop_ctx, req, self.minted
            )
        if resolution is not None:
            name = getattr(resolution.manifest, "name", None) if resolution.manifest else None
            # Whether Curio ships the agent asked: its lines name it with
            # "the", and an agent of the account's own by its name alone.
            shipped = builtin.is_shipped(resolution.coord)
            # The builders' check, decided before anything runs: the node it
            # is about, and the run of that node it waits for.
            check = agents_builders_check.decided(
                self.user_key, self.project_id, self.loop_ctx, req.get("inputs") or {},
                agents_delegates._delegate_target_node_id(self.loop_ctx, req.get("inputs") or {}),
            ) if req["capability"] == agents_builders_check.CAPABILITY else None
            yield from self._emit("delegate_started", {
                "capability": req["capability"], "coord": resolution.coord, "name": name, "shipped": shipped,
                **({"checkOf": check.title} if check is not None and check.title else {}),
            })
            if check is not None and not (yield from self._check_run(check, name, shipped)):
                # Stop, or the clock, came first: the delegate is not asked,
                # and nothing of the run is kept.
                self.delegated = "stopped"
                return False
            # The delegate is at work in the room from its run until what it
            # made has landed.
            landed, minted = len(self.landed), len(self.minted)
            with ExitStack() as stay:
                status, text, child, home_att, delegate_summary = self._run_delegate(req, resolution, stay, check)
            # A node's code goes back as it is written: the model that asked
            # writes the result into a node whole.
            if (status == "ok" and req["capability"] != agents_dataflow_block.NODE_CAPABILITY
                    and not self._did_work(landed, minted)):
                text = self._in_words_alone(text, resolution, home_att)
            # dev/72: the parent keeps the compact, linkable entry.
            self.minted.append(agents_delegates._delegation_part_for(
                resolution, req["capability"], status, delegate_summary, home_att,
                child=child,
            ))
            yield from self._emit("delegate_result", {
                "capability": req["capability"],
                "coord": resolution.coord,
                # dev/72: the live line can link too.
                "attachmentId": home_att,
                "name": name,
                "status": status,
                "durationMs": child.get("durationMs"),
                # What the child ran on, which may not be the parent's.
                "model": (child.get("pins") or {}).get("model"),
                "llmLabel": ((child.get("pins") or {}).get("llm") or {}).get("label"),
            })
            result_msg = agents_tool_rounds._delegate_result_message(
                resolution.coord, req["capability"], status, text
            )
        else:
            yield from self._emit("delegate_result", {"capability": req["capability"], "status": status})
            result_msg = agents_tool_rounds._delegate_result_message(None, req["capability"], status, text)
        self.delegated = status
        self._re_prompt(result, native_calls, req, status, text, result_msg=result_msg)
        return self._changed_by(req, status, text)

    def _check_run(self, check, name, shipped):
        """Run the node the builders' check *check* is about before the
        delegate *name* reads a word, and say so as it happens: its start,
        with the time it started, and its end, with how it ended and how
        long it ran, each naming the delegate and whether Curio ships it
        (*shipped*). A run that does not happen says nothing. Stop, or the
        clock, ends the wait at once and stops the run
        (``dataflow_tries.TryRun``), and the turn's record says that nothing
        of it is kept (``stoppedNote``). Whether the turn goes on."""
        if self._stopping():
            return False
        if not check.start(self._stopping):
            return True
        said = {"capability": agents_builders_check.CAPABILITY, "name": name, "shipped": shipped,
                "nodeId": check.node_id, "nodeTitle": check.title}
        yield from self._emit("check_run_started", {**said, "startedAt": check.started_at})
        stopped = not check.wait(self._stopping)
        yield from self._emit("check_run_ended", {
            **said, "outcome": "stopped" if stopped else check.outcome(), "durationMs": check.duration_ms(),
        })
        if stopped:
            self.stopped_note = agent_text.message("builders-check.stopped-while-running", node=check.title)
        return not stopped

    def _run_delegate(self, req: dict, resolution, stay=None, check=None):
        """Run the resolved delegate and mint what its success PROVES exists
        (dev/73 content, dev/90 draft, dev/114 candidates, dev/95 notes),
        runtime-minted, never the model's second step, the delegate at work in
        the room while *stay* holds it, the builders' check as *check* decided
        it. Returns (status, text, child, home_att, summary)."""
        loop_ctx = self.loop_ctx
        inputs = req.get("inputs") or {}
        # dev/73: node-scoped content generation homes its trace AND its
        # change at the node's own agent. Content for a new node (a
        # nodeType and no nodeId) has no node: it returns to this run, for
        # its node.create.
        gen_node_id = (
            agents_delegates._delegate_target_node_id(loop_ctx, inputs)
            if req["capability"] == "node.content.generate"
            else None
        )
        # Discovery: the runtime lists the Data Catalog once, as the person
        # who asks. The child is shown it and its candidates are checked
        # against it, whatever catalog the request carried, and what its node
        # names is read against it.
        catalog_rows, listing = (
            agents_grounding._discovery_listing(self.project_id, user=loop_ctx.get("asker"))
            if req["capability"] == "dataset.discover"
            else (None, None)
        )
        enriched = agents_delegates._enriched_delegate_inputs(
            self.user_key, self.project_id, loop_ctx, req["capability"], inputs,
            catalog_rows=catalog_rows, listing=listing, delegate=getattr(resolution, "manifest", None), check=check,
        )
        status, text, child, home_att = agents_delegates._run_delegate_traced(
            self.user_key,
            self.project_id,
            resolution.coord,
            req["capability"],
            enriched,
            self.config,
            parent_execution_id=self.execution_id,
            parent_coord=loop_ctx["coord"],
            attachment_id=loop_ctx.get("attachment_id"),
            parent_name=getattr(loop_ctx.get("manifest"), "name", None),
            node_id=gen_node_id,
            # What the dataflow can use, for a child that writes code: the
            # runtime's, never a value the model put in the inputs, with the
            # datasets this turn read already.
            dataflow_block=agents_dataflow_block.for_delegated_run(
                self.user_key, self.project_id, req["capability"], enriched,
                datasets=loop_ctx.get("dataflow_datasets"),
            ),
            asker=loop_ctx.get("asker"),
            stay=stay,
            who=loop_ctx["room_asker"],
        )
        self.delegations.append(child)
        delegate_summary = text
        if status == "ok" and gen_node_id:
            # dev/73: generation success: the runtime writes the code into
            # the node, never the model's second step.
            change_part, change_home, text = agents_delegates._mint_content_review_from_delegate(
                self.user_key, self.project_id,
                node_id=gen_node_id,
                generated_text=text,
                parent_attachment_id=loop_ctx.get("attachment_id"),
                parent_session_id=loop_ctx.get("session_id"),
                parent_loop_ctx=loop_ctx,
                delegate_coord=resolution.coord,
            )
            delegate_summary = text
            if change_part is not None:
                delegate_summary = f"content written into node {gen_node_id!r}"
                if change_home == loop_ctx.get("attachment_id"):
                    self.minted.append(change_part)
        elif status == "ok" and req["capability"] in agents_delegates.PACKAGE_AUTHORING_CAPABILITIES:
            # dev/90: authoring success ⇒ the reviewed draft EXISTS —
            # runtime-minted from the child's payload, never the model's
            # second step.
            draft_part, text, draft_outcome = agents_delegates._mint_package_draft_from_delegate(
                self.user_key, self.project_id, loop_ctx, text,
                delegate_inputs=inputs,
                redelegate=agents_delegates._draft_corrector(
                    self.user_key, self.project_id, loop_ctx, req, resolution,
                    self.config, self.execution_id, self.delegations,
                ),
            )
            delegate_summary = text
            if draft_part is not None:
                self.minted.append(draft_part)
                delegate_summary = "reviewed package draft proposed: it awaits Apply"
            # dev/93 D5: the delegation card reports the OUTCOME, not merely
            # that the child ran — "ok" beside "returned no parseable draft"
            # is how the parent learned nothing.
            status = draft_outcome
        elif status == "ok" and req["capability"] == "dataset.discover":
            # A reply whose candidates block does not parse: the same Finder,
            # with the same inputs, is asked once more for the block, the parse
            # error named, as a Solve's ask is (``dataset_resolution.initiate``).
            def _asked_again(extra: dict) -> tuple[str, str]:
                again_status, again_text, again_child, _again_home = agents_delegates._run_delegate_traced(
                    self.user_key, self.project_id, resolution.coord, req["capability"], {**enriched, **extra},
                    self.config, parent_execution_id=self.execution_id, parent_coord=loop_ctx["coord"],
                    attachment_id=loop_ctx.get("attachment_id"),
                    parent_name=getattr(loop_ctx.get("manifest"), "name", None), node_id=gen_node_id,
                    asker=loop_ctx.get("asker"), stay=stay, who=loop_ctx["room_asker"],
                )
                self.delegations.append(again_child)
                return again_status, again_text

            text = agents_delegates._asked_again_for_the_block(text, _asked_again)
            # dev/114: discovery success ⇒ the two-lane candidates part EXISTS
            # on this turn — runtime-minted (catalog rows tool-grounded,
            # external rows probed), never the model's claim.
            cand_part, text, cand_outcome = agents_delegates._mint_candidates_from_delegate(
                loop_ctx, text, catalog_rows,
                name=getattr(resolution.manifest, "name", None),
            )
            delegate_summary = text
            if cand_part is not None:
                self.minted.append(cand_part)
                delegate_summary = "dataset candidates shown for review: select and confirm"
                # The card is this turn's: the Finder's own chat, which holds
                # none, says where its candidates are (board F4), naming the
                # card by its id, and the card names the Finder's chat, which
                # is told when this chat is cleared or leaves (sessions).
                cand_part.setdefault("discoveryId", uuid.uuid4().hex)
                if isinstance(home_att, str) and home_att != loop_ctx.get("attachment_id"):
                    cand_part["finderAttachmentId"] = home_att
                agents_delegates.say_candidates_elsewhere(
                    self.user_key, self.project_id, home_att, cand_part,
                    asker_name=getattr(loop_ctx.get("manifest"), "name", None),
                    asker_attachment_id=loop_ctx.get("attachment_id"),
                )
            else:
                # No card shows its candidates: the Finder's own chat says
                # what it found and why none is offered, below its reply.
                agents_delegates.say_no_card(self.user_key, self.project_id, home_att,
                                             loop_ctx.get(agents_delegates.NO_CARD))
            status = cand_outcome
        elif status == "ok" and req["capability"] == "research.notes.compose":
            # dev/95 (Follow-up D): notes success ⇒ the notes EXIST, each the
            # agent's change, runtime-minted from the child's schema reply,
            # never the model's second step.
            note_parts, text, notes_outcome = agents_delegates._mint_notes_from_delegate(
                self.user_key, self.project_id, loop_ctx, text,
            )
            delegate_summary = text
            if note_parts:
                self.minted.extend(note_parts)
                delegate_summary = f"{count_label(len(note_parts), 'note')} added"
            status = notes_outcome
        return status, text, child, home_att, delegate_summary

    def _tool_round(self, req: dict, result: dict, native_calls: list):
        """Run *req* and answer it; returns whether it changed anything
        (:meth:`_changed_by`)."""
        yield from self._emit("tool_requested", {"tool": req["tool"]})
        yield from self._emit("tool_started", {"tool": req["tool"]})
        again = self._made_again(req)
        # A picture of a chart or a map is asked of a tab of the asker's
        # through the turn's own events before its call runs and waits.
        asked = agents_view_pictures.ask(self.user_key, self.project_id, self.loop_ctx, req, self.config)
        if asked is not None:
            yield from self._emit(agents_view_pictures.EVENT, asked)
        try:
            status, text = agents_tool_rounds._execute_tool_request(
                self.user_key, self.project_id, self.loop_ctx, req, self.tool_calls, self.minted, made_again=again,
            )
        finally:
            seen = agents_view_pictures.seen(self.loop_ctx)
        # The event carries what the call's record holds for the chat: why it
        # failed, whether the egress policy refused it (#447), and what a
        # package's tool is called.
        record = self.tool_calls[-1]
        extra = {key: record[key] for key in ("reason", "egress", "label") if key in record}
        yield from self._emit("tool_result", {"tool": req["tool"], "status": status, **extra})
        # A plan refused is a correction, as an invalid plan block is (dev/54):
        # its result asks for the plan again, and the next call may make it. A
        # plan made already and asked for again is no refusal: it was made.
        plan = agents_tool_rounds._is_plan_request(self.loop_ctx, req)
        plan_refused = plan and not again and status not in agents_tool_rounds._NATIVE_OK_STATUSES
        self.plan_corrected = plan_refused
        if plan_refused:
            self.plan_errors = [text]
        elif plan:
            # The plan was made: no try of it is left (_plan_not_made).
            self.plan_try = False
        result_msg = agents_tool_rounds._tool_result_message(req["tool"], status, text)
        self._re_prompt(result, native_calls, req, status, text, result_msg=result_msg)
        # The picture the call saw goes to the model with its result.
        self.conversation.show_picture(seen)
        return self._changed_by(req, status, text)

    # ── settlement ──────────────────────────────────────────────────────────

    def redacted(self, exc: BaseException) -> str:
        return provider_config.redact_error(exc, self.config)

    def settle_error(self, exc: BaseException) -> None:
        """An error settles too: the hold releases and the truth is recorded."""
        agents_policy._add_usage(self.usage_total, self.usage_sink)
        ledger.settle(self.user_key, self.reservation, usage=self.usage_total or None, status="error")
        agents_prepare._persist_exchange(
            self.user_key,
            self.project_id,
            self.session_id,
            self.attachment_id,
            self.message,
            f"(error) {self.redacted(exc)}",
            error=True,
            execution=agents_policy._execution_record(
                self.execution_id, self.pins, self.usage_total, self.started, "error", self.tool_calls,
                delegations=self.delegations,
                skills_loaded=self._skills_loaded(),
                rounds=self.replies,
            ),
            writer=self.loop_ctx.get("writer"),
        )

    def _skills_loaded(self) -> list[str]:
        """What skill.read loaded this turn, and what a view tool's result
        handed with it (``skill_runs.handed_on_touch``), which later turns
        are handed again."""
        run_skills = self.loop_ctx.get("skills")
        return list(run_skills.loaded) if run_skills is not None else []

    @staticmethod
    def _name_its_offers(parts: list) -> dict | None:
        """Every candidates card the turn holds gets an id of its own
        (``discoveryId``), which a pick on it names; returns the newest, which
        a node's Dataset Finder offers for its node
        (``dataset_resolution.offer_from_chat``), or None."""
        cards = [part for part in parts if isinstance(part, dict) and part.get("type") == "datasetCandidates"]
        for card in cards:
            card.setdefault("discoveryId", uuid.uuid4().hex)
        return cards[-1] if cards else None

    def settle_ok(self) -> dict:
        """Settle the reservation, persist both turns, title the conversation
        when this is its first exchange; returns the run's result payload. A
        stopped turn settles as ``stopped``, its record naming who stopped it
        (``stoppedBy``), with what it said and landed until then, and asks
        the model for no title. A turn its Stop or its clock ended while the
        builders' check ran its node says why nothing of that run is kept,
        in its record, its payload and its ``done`` (``stoppedNote``), which
        later turns read (``sessions.context_messages``). A turn its server
        cut (:meth:`_cut`) says so in its record, its payload and its
        ``done`` (``cutAtOutputLimit``). The record counts the model's
        replies (``rounds``) and names what ended the turn (``endedBy``, the
        module docstring's "What ends a turn")."""
        # A copy of a call the turn ran, which a model may write mid-reply
        # beside the block that runs, leaves the words, and so does a report,
        # which is the turn's card wherever the model wrote it.
        reply_text = content.without_reports(content.without_copies_of("\n\n".join(self.folded), self.ran_calls))
        ended_with = {part.get("type") for part in self.final_parts}
        kept = self.reported if self._judged() == self.judged_before_report else []
        final_parts = [*(part for part in kept if part["type"] not in ended_with), *self.final_parts]
        # proposals ride the turn (dev/41); a report holds what the turn checked and tried
        run_parts = self.minted + agents_reports.completed(final_parts, self.minted, self.loop_ctx)
        # A call the model wrote as text in Curio's own fence that the turn
        # did not run stays in its words, for the agents; the mark tells the
        # chat to leave it out and say it did not run (board F4).
        left = content.calls_in_curio_blocks(reply_text)
        if left:
            run_parts = run_parts + [{"type": "callNotRun", "tools": left}]
        status = "stopped" if self.stopped else "ok"
        ledger.settle(self.user_key, self.reservation, usage=self.usage_total or None, status=status)
        execution = agents_policy._execution_record(
            self.execution_id, self.pins, self.usage_total, self.started, status, self.tool_calls,
            delegations=self.delegations,
            skills_loaded=self._skills_loaded(),
            rounds=self.replies,
            ended_by=self.ended_by,
        )
        stopped = {"by": self.stop.by} if self.stopped and self.stop is not None else None
        if stopped is not None:
            execution["stoppedBy"] = stopped["by"]
        if self.stopped_note:
            execution["stoppedNote"] = self.stopped_note
        if self.cut:
            execution["cutAtOutputLimit"] = True
        offered = self._name_its_offers(run_parts)
        agents_prepare._persist_exchange(
            self.user_key,
            self.project_id,
            self.session_id,
            self.attachment_id,
            self.message,
            reply_text,
            execution=execution,
            parts=run_parts,
            writer=self.loop_ctx.get("writer"),
        )
        if offered is not None:
            # A node's Dataset Finder offered candidates in its own chat: its
            # record names the card as the one on offer now, once the card is
            # in the chat, and a plan that waited for its search waits for the
            # card's pick, in the same write.
            agents_dataset_resolution.offer_from_chat(
                self.user_key, self.project_id, self.attachment_id, offered,
                follow=agents_simulation.follow_the_sources,
            )
        # Title before the done frame: the reply text already streamed via
        # deltas, and the client's post-send refresh must see the title. Its
        # call is made under the turn's Stop and clock, as its rounds' are: a
        # turn its clock ended asks for none, and a Stop ends it within
        # seconds (``providers.bounded``).
        if self.wants_title and not self.stopped:
            with agents_providers.bounded(self._stopping):
                agents_titles._generate_conversation_title(
                    self.user_key, self.project_id, self.attachment_id, self.message, self.config
                )
        # The skills the reply's line under it names, as the persisted record
        # holds them: those its system turn held (pins.skills, its catalog
        # left out) and those it loaded (skillsLoaded).
        held = {key: names for key, names in (self.pins.get("skills") or {}).items() if key != "catalog"}
        self.result = {
            "attachmentId": self.attachment_id,
            "coord": self.coord,
            "reply": reply_text,
            "executionId": self.execution_id,
            "usage": execution["usage"],
            # dev/80: the run's wall-clock duration — matches the persisted record.
            "durationMs": execution["durationMs"],
            "content": run_parts,
            **({"skills": held} if held else {}),
            **({"skillsLoaded": execution["skillsLoaded"]} if execution.get("skillsLoaded") else {}),
            **({"stopped": stopped} if stopped is not None else {}),
            **({"stoppedNote": self.stopped_note} if self.stopped_note else {}),
            **({"cutAtOutputLimit": True} if self.cut else {}),
            # What the stream sends as change events, for a tab no doc binds.
            **({"changes": list(self.landed)} if self.landed else {}),
        }
        return self.result

    # ── the streaming envelope ──────────────────────────────────────────────

    def stream(self):
        """The turn's events: the dev/37 execution handshake, the loop's
        events, then review_required / content / done, or error. A stopped
        turn's done says who stopped it (``stopped``), and a turn its server
        cut says so (``cutAtOutputLimit``)."""
        # The typed-envelope handshake (memo dev/37): the execution identity
        # arrives before the first delta so a client can correlate the stream
        # with the record that will land on the transcript.
        yield ("execution", {"executionId": self.execution_id})
        try:
            # The agent is in the room while it works, and gone before its
            # reply's last events: a reply on screen means it left. Stop and
            # the clock end every model call its rounds make, its delegates'
            # among them, within seconds (``providers.bounded``).
            with self.at_work(), agents_providers.bounded(self._stopping):
                yield from self.rounds()
        except Exception as exc:  # provider failure mid-stream
            agents_providers.log_failure(f"turn {self.execution_id} of attachment {self.attachment_id}", exc, self.config)
            self.settle_error(exc)
            yield ("error", f"agent run failed: {self.redacted(exc)}")
            return
        payload = self.settle_ok()
        # An install waits for the person's review (dev/03:344 review_required).
        for part in self.minted:
            if part.get("type") != "proposal":
                continue  # dev/72: delegation entries and changes ride the content event
            yield (
                "review_required",
                {
                    "proposalId": part["proposalId"],
                    "tool": part["tool"],
                    "summary": part["summary"],
                },
            )
        if payload["content"]:
            yield ("content", {"parts": payload["content"]})
        yield (
            "done",
            {
                "reply": payload["reply"],
                "executionId": payload["executionId"],
                "usage": payload["usage"],
                # dev/80: the run's wall-clock duration — matches the
                # persisted execution record.
                "durationMs": payload["durationMs"],
                "content": payload["content"],
                # The skills the reply's line names, as the blocking answer
                # carries them, who stopped it and why nothing it ran then is
                # kept, and whether its server cut it.
                **{key: payload[key]
                   for key in ("skills", "skillsLoaded", "stopped", "stoppedNote", "cutAtOutputLimit")
                   if key in payload},
            },
        )

"""The skills a person's message needs, picked by the chat's own model before its turn's first round.

One short request reads the message, and the names and descriptions of the
skills the chat lists and does not hold (``skill_runs.to_pick``), in the
words of the section ``skill-pick`` of ``frames.md``. It answers with the
names of those the message needs, the most needed first, at most
``skills.PICKED_MOST``, or with none (``skills.picked_in``), and the turn
holds them whole from its first round (``skill_runs.hold_picked``, which
``turn_loop.AttachmentTurn`` calls), for this one message.

- **What it reads beside them.** The names of the skills the chat holds, so
  that none near them is picked in their place, and what was said right
  before the message (``sessions.last_exchange``), which tells what one such
  as "Yes, the second one" refers to. A long text goes in as its start and
  its end (:func:`_ends_of`).
- **When.** Once the turn is admitted, so one the ledger refuses asks nothing,
  and only for a message a person wrote (``sessions.a_persons_message``) in a
  chat with a skill left to pick. A delegated run, a mode and a Solve answer
  no such message.
- **When it fails.** A request that fails, one still unanswered after
  :data:`PICK_WAIT_S`, at Stop or at the turn's clock (``providers.bounded``),
  and an answer that names no skill it was given are no pick: the turn goes
  on with its list as it was, and its chat says nothing of it.
- **Where it is not asked for a while.** On an endpoint it does not suit
  (``providers.spared``): one whose server gets too many requests on the
  chat's key, whose next the turn needs, or whose model gave two picks in a
  row on that key no answer, but for one its turn's Stop or clock ended.
- **What it spends** is the turn's, whatever it answered.
- **Under test,** the scripted provider answers it apart from its queues
  (``testing_provider.run_scripted_pick``).
"""

from __future__ import annotations

import time

from utk_curio.backend.app.agents.application import skill_runs as agents_skill_runs
from utk_curio.backend.app.agents.domain import agent_text, builtin
from utk_curio.backend.app.agents.domain import skills as skill_format
from utk_curio.backend.app.agents.infrastructure import providers as agents_providers
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.agents.infrastructure.providers import ChatTurn, ProviderConfig
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.common import sink_keys
from utk_curio.common.redaction import cut_at_space

#: The section of ``frames.md`` the pick is asked in, and the two of what may
#: stand beside its skills: those the chat holds, and what was said before
#: the message.
PICK_SECTION = "skill-pick"
HELD_SECTION = "skill-pick-held"
BEFORE_SECTION = "skill-pick-before"
#: The most characters a pick reads of the message, and of each of the two
#: texts said before it.
MESSAGE_MAX_CHARS = 4000
BEFORE_MAX_CHARS = 600
#: Room for as many names as a pick gives, each as long as a name may be.
PICK_MAX_OUTPUT_TOKENS = 96
#: The room a model that thinks gets on top (``providers``, its "A model that
#: thinks"), as the conversation's title gives it.
PICK_THINKING_TOKENS = 1024
#: How long a turn waits for its pick, in seconds.
PICK_WAIT_S = 20.0


def pick(config: ProviderConfig, message: str, run: agents_skill_runs.RunSkills | None, *,
         before: tuple[str, str] | None = None, usage_out: dict | None = None) -> list[str] | None:
    """The skills *config*'s model picks for *message*, by name, of those
    *run* lists and does not hold; none is an answer too. *before* is the
    exchange the message follows (``sessions.last_exchange``). None when it
    was not asked, or gave no answer, as the module docstring says of each.
    *usage_out* gets what the request spent."""
    if run is None or not sessions.a_persons_message({"role": "user", "text": message}):
        return None
    offered = () if agents_providers.spared(config) else agents_skill_runs.to_pick(run)
    if not offered:
        return None
    ends_at, picked = time.monotonic() + PICK_WAIT_S, None
    try:
        with agents_providers.bounded(lambda: time.monotonic() >= ends_at):
            turn = _asked(config, _request(message, offered, run.held(), before), usage_out)
        # The last line of a reply its server cut may be the start of another name.
        answer = turn.text.rpartition("\n")[0] if turn.cut_at_output_cap else turn.text
        picked = skill_format.picked_in(answer, [skill.name for skill in offered], run.held())
    except Exception as exc:  # noqa: BLE001 - a turn never fails for its pick
        agents_providers.log_failure("the pick of a message's skills", exc, config)
        if agents_providers.is_too_many_requests(exc):
            agents_providers.spare(config)
    if picked is not None or not agents_providers.bound_ended():
        # A pick that Stop or the turn's clock ended says nothing of its endpoint.
        agents_providers.note_optional(config, answered=picked is not None)
    return picked


def _request(message: str, offered, held: list[str], before: tuple[str, str] | None) -> list[dict]:
    """What the pick sends: the words of :data:`PICK_SECTION`, with the skills
    *offered* and *message* in their places, and beside the skills the names
    of those the chat has *held* so far and what was said *before* the
    message, each only when there is one."""
    beside = [_section(HELD_SECTION, names=", ".join(held))] if held else []
    if before is not None:
        said = [f"<{who}>\n{_ends_of(text, BEFORE_MAX_CHARS)}\n</{who}>"
                for who, text in zip(("person", "agent"), before) if text.strip()]
        beside += [_section(BEFORE_SECTION, said="\n".join(said))] if said else []
    text = _section(PICK_SECTION, skills=agents_skill_runs.listing(offered),
                    beside="".join(f"\n\n{part}" for part in beside), message=_ends_of(message, MESSAGE_MAX_CHARS))
    return [{"role": "user", "content": text}]


def _section(name: str, **values: str) -> str:
    """The section *name* of ``frames.md``, *values* in their places."""
    return agent_text.fill(agent_text.section(builtin.FRAMES_FILE, name), values,
                           f"{agent_text.PAGE_PREFIX}{builtin.FRAMES_FILE}, section {name}")


def _ends_of(text: str, limit: int) -> str:
    """*text*, or, when it is longer than *limit* characters, its start and
    its end, half of them each, cut where white space stands. Every key of
    the run's scope (``sink_keys.keys``) is out of it before the cut, so no
    cut keeps a part of one."""
    text = sink_keys.keys().text(text).strip()
    if len(text) <= limit:
        return text
    return f"{cut_at_space(text, limit // 2)} … {cut_at_space(text, limit // 2, end=True)}"


def _asked(config: ProviderConfig, messages: list[dict], usage_out: dict | None) -> ChatTurn:
    """*config*'s model's answer to *messages*."""
    if config.api_type == "testing":
        return testing_provider.run_scripted_pick(messages, usage_out)
    return ChatTurn.of(agents_providers.run_chat_turn(
        config, messages, max_output_tokens=PICK_MAX_OUTPUT_TOKENS, usage_out=usage_out,
        thinking_tokens=PICK_THINKING_TOKENS,
    ))

"""The skills a person's message needs, picked by the chat's own model before its turn's first round.

One short request reads the message, and the names and descriptions of the
skills the chat lists and does not hold (``skill_runs.to_pick``), in the
words of the section ``skill-pick`` of ``frames.md``. It answers with the
names of those the message needs, the most needed first, at most
``skills.PICKED_MOST``, or with none (``skills.picked_in``), and the turn
holds them whole from its first round (``skill_runs.hold_picked``, which
``turn_loop.AttachmentTurn`` calls).

- **When.** Once the turn is admitted, so one the ledger refuses asks nothing,
  and only for a message a person wrote (``sessions.a_persons_message``) in a
  chat with a skill left to pick. A delegated run, a mode and a Solve answer
  no such message.
- **When it fails.** A request that fails, one still unanswered after
  :data:`PICK_WAIT_S`, at Stop or at the turn's clock (``providers.bounded``),
  and an answer that names nothing it was offered are no pick: the turn goes
  on with its list as it was, and its chat says nothing of it.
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

#: The section of ``frames.md`` the pick is asked in.
PICK_SECTION = "skill-pick"
#: Room for as many names as a pick gives, each as long as a name may be.
PICK_MAX_OUTPUT_TOKENS = 96
#: The room a model that thinks gets on top (``providers``, its "A model that
#: thinks"), as the conversation's title gives it.
PICK_THINKING_TOKENS = 1024
#: How long a turn waits for its pick, in seconds.
PICK_WAIT_S = 20.0


def pick(config: ProviderConfig, message: str, run: agents_skill_runs.RunSkills | None, *,
         usage_out: dict | None = None) -> list[str] | None:
    """The skills *config*'s model picks for *message*, by name, of those
    *run* lists and does not hold; none is an answer too. None when it was not
    asked, or gave no answer (the module docstring). *usage_out* gets what the
    request spent."""
    if run is None or not sessions.a_persons_message({"role": "user", "text": message}):
        return None
    offered = agents_skill_runs.to_pick(run)
    if not offered:
        return None
    ends_at = time.monotonic() + PICK_WAIT_S
    try:
        with agents_providers.bounded(lambda: time.monotonic() >= ends_at):
            turn = _asked(config, _request(message, offered), usage_out)
    except Exception as exc:  # noqa: BLE001 - a turn never fails for its pick
        agents_providers.log_failure("the pick of a message's skills", exc, config)
        return None
    # The last line of a reply its server cut may be the start of another name.
    answer = turn.text.rpartition("\n")[0] if turn.cut_at_output_cap else turn.text
    return skill_format.picked_in(answer, [skill.name for skill in offered])


def _request(message: str, offered) -> list[dict]:
    """What the pick sends: the words of :data:`PICK_SECTION`, with the skills
    *offered* and *message* in their places."""
    text = agent_text.fill(
        agent_text.section(builtin.FRAMES_FILE, PICK_SECTION),
        {"skills": agents_skill_runs.listing(offered), "message": message},
        f"{agent_text.PAGE_PREFIX}{builtin.FRAMES_FILE}, section {PICK_SECTION}",
    )
    return [{"role": "user", "content": text}]


def _asked(config: ProviderConfig, messages: list[dict], usage_out: dict | None) -> ChatTurn:
    """*config*'s model's answer to *messages*."""
    if config.api_type == "testing":
        return testing_provider.run_scripted_pick(messages, usage_out)
    return ChatTurn.of(agents_providers.run_chat_turn(
        config, messages, max_output_tokens=PICK_MAX_OUTPUT_TOKENS, usage_out=usage_out,
        thinking_tokens=PICK_THINKING_TOKENS,
    ))

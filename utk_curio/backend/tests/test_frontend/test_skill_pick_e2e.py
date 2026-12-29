"""Playwright E2E: a skill picked for a message is named under its reply.

Before a person's message is answered, the chat's own model is asked which of
the skills the chat lists and does not hold the message needs, and the turn is
handed them. With Show run details on, the line under the reply that names the
run's skills names a picked one, and its tooltip says that it was picked for
this message. A pick is for its one message: the next message is asked about
anew, with what was said before it and the skill offered again, and its reply
names what was picked for it and not the skill picked before. What the model
was asked is read back from the scripted provider, since the page cannot show
it.

Run::

    pytest utk_curio/backend/tests/test_frontend/test_skill_pick_e2e.py -v
"""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from utk_curio.backend.app.agents.domain import builtin

from .test_agent_chat_e2e import _open_chat, _open_dataflow_with_agent, _send
from .utils import (
    api_json,
    captured_agent_picks,
    captured_agent_prompts,
    hover_until_tooltip_says,
    install_session_cookie,
    script_agent_replies,
    show_run_details,
    stub_db_user,
    use_scripted_llm,
)

pytestmark = pytest.mark.accounts

USERNAME = "skillpick"
BUILDER = "agent.curio.node-builder@1"
#: Two messages that hold none of the words a skill names (``curio-asks``).
FIRST = "Let people set the year the chart shows"
SECOND = "Now the month too"
#: The line of a reply's skills, and what a skill's tooltip in it says.
LINE = '[data-curio-reply-skills="true"]'
PICKED = "Picked for this message"
KEPT = "Kept from earlier in this chat"


def _offered_to(pick: list) -> tuple[list[str], str]:
    """The skills one pick was asked to choose from, and all it was sent."""
    (request,) = pick
    return re.findall(r"<name>([^<]+)</name>", request["content"]), request["content"]


def _handed(backend: str, project_id: str, offered: list[str]) -> list[str]:
    """The skills of *offered* the latest turn was handed: those its system
    turn holds, the title's, which lists no skills, left out."""
    systems = ["\n".join(message.get("content") or "" for message in call if message.get("role") == "system")
               for call in captured_agent_prompts(backend, dataflow=project_id)]
    system = [text for text in systems if "<available_skills>" in text][-1]
    return [name for name in offered if f'<skill_content name="{name}">' in system]


def test_a_skill_picked_for_a_message_is_named_under_its_reply(page, frontend_server, current_server):
    page.emulate_media(reduced_motion="reduce")
    login = stub_db_user(current_server, username=USERNAME, name="Skill Pick User")
    install_session_cookie(page, frontend_server, login["token"])
    use_scripted_llm(current_server, login["token"])
    spec = builtin.get_builtin_manifest(BUILDER)
    session = {"page": page, "frontend": frontend_server, "backend": current_server,
               "token": login["token"], "username": USERNAME}
    project_id, attachment_id, base = _open_dataflow_with_agent(
        session, spec, project_name="A skill for the message", replies=("The year has a slider now.",))
    skills = api_json(f"{base}/attachments/{attachment_id}/skills", login["token"])["skills"]
    offered = [skill["name"] for skill in skills if not skill["held"]]
    assert len(offered) > 1, skills
    picked, then = offered[:2]
    script_agent_replies(current_server, picks=(picked,), reset=False, dataflow=project_id)

    panel = _open_chat(page, spec)
    _send(panel, FIRST)
    expect(panel.get_by_text("The year has a slider now.", exact=False)).to_be_visible(timeout=30000)
    show_run_details(panel)
    lines = panel.locator(LINE)
    expect(lines).to_have_count(1, timeout=15000)
    expect(lines.locator(f'[data-tooltip="{PICKED}"]')).to_have_text([picked])
    hover_until_tooltip_says(page, f'{LINE} [data-tooltip="{PICKED}"]', "the picked skill's name", [PICKED])

    (pick,) = captured_agent_picks(current_server, dataflow=project_id)
    names, sent = _offered_to(pick)
    assert names == offered and FIRST in sent, sent
    assert _handed(current_server, project_id, offered) == [picked]

    # The next message has a pick of its own, and its reply holds none of the first's.
    script_agent_replies(current_server, "The month has one too.", picks=(then,), reset=False, dataflow=project_id)
    _send(panel, SECOND)
    expect(panel.get_by_text("The month has one too.", exact=False)).to_be_visible(timeout=30000)
    expect(lines).to_have_count(2, timeout=15000)
    expect(lines.last.locator(f'[data-tooltip="{PICKED}"]')).to_have_text([then])
    expect(lines.last.locator(f'[data-tooltip="{KEPT}"]')).to_have_count(0)
    expect(lines.last).not_to_contain_text(picked)
    expect(lines.first.locator(f'[data-tooltip="{PICKED}"]')).to_have_text([picked])
    _, pick = captured_agent_picks(current_server, dataflow=project_id)
    names, sent = _offered_to(pick)
    assert names == offered and SECOND in sent, sent
    assert f"<person>\n{FIRST}\n</person>\n<agent>\nThe year has a slider now." in sent, sent
    assert _handed(current_server, project_id, offered) == [then]

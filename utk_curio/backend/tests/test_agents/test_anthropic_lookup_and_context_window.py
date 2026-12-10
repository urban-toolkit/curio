"""An Anthropic turn: its model's longest reply, and a context window that fills.

An Anthropic turn asks for no limit of its own, so it carries its model's
longest reply, as Anthropic's Models API lists it (``models.retrieve``). A
listing that answered is kept for the process. One that failed gives the
fallback, 64,000 tokens, and its model is asked again once 10 minutes have
passed, on the clock the provider port reads (``providers._lookup_clock``).
A reply Anthropic stopped because the model's context window filled (stop
reason ``model_context_window_exceeded``) is cut, as one stopped at its
limit is: the turn keeps what the model wrote and ends with the line that
says the context window filled.

Anthropic's SDK is a fake with no socket. What a test checks is read as a
value, so a checkout without these rules fails at an assertion.
"""

from __future__ import annotations

import json
import sys
import types

import pytest

from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests.test_agents import test_output_cap as output_cap

PATHS = ["run", "run/stream"]
#: The Anthropic model the deployment offers.
MODEL = "claude-test"
#: The longest reply Anthropic's Models API lists for it.
LISTED = 128_000
#: What a turn carries while its model's listing has failed.
FALLBACK = 64_000
#: How long a failed listing waits before its model is asked again.
RETRY_S = 600.0
#: The stop reason of a reply whose model's context window filled.
CONTEXT_WINDOW_FILLED = "model_context_window_exceeded"
#: What the model wrote before its context window filled, mid-sentence.
SO_FAR = "J and K go in the loading node's rows: its DataFrame gains"


def _is_title(messages) -> bool:
    """Whether *messages* are the conversation's title request's."""
    return bool(messages) and titles.title_prompt() in str(messages[0].get("content"))


def _is_turn(messages) -> bool:
    """Whether *messages* are a request of the turn that asks
    :data:`output_cap.MESSAGE`: they hold it, and are not the title's."""
    return output_cap.MESSAGE in json.dumps(messages or []) and not _is_title(messages)


class _Stream:
    """What ``messages.stream`` gives: its text, then its final message."""

    def __init__(self, final):
        self.final = final
        self.text_stream = iter([block.text for block in final.content])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.final


class _Anthropic:
    """Anthropic's SDK as Curio reaches it, with no socket. Every request,
    whole (``messages.create``) or streamed (``messages.stream``), is kept
    with how it was sent and answered *text* with *stop_reason*, the title's
    "Done." as a whole reply. The Models API lists :data:`LISTED` as the
    model's longest reply (``models.retrieve``), but for the listings
    *failing* names, counted from 1, which fail; each listing is kept with
    the time *clock* read when it was asked."""

    def __init__(self, *, text="Done.", stop_reason="end_turn", failing=(), clock=lambda: 0.0):
        self.text, self.stop_reason, self.failing, self.clock = text, stop_reason, failing, clock
        self.asked: list[tuple[str, dict]] = []
        self.listings: list[float] = []
        client = types.SimpleNamespace(
            messages=types.SimpleNamespace(create=self._create, stream=self._stream),
            models=types.SimpleNamespace(retrieve=self._retrieve),
        )
        client.with_options = lambda **settings: client
        self.module = types.SimpleNamespace(
            Anthropic=lambda **settings: client, DefaultHttpxClient=lambda **settings: None, NOT_GIVEN=object(),
        )

    def _final(self, asked: dict):
        whole = titles.title_prompt() in str(asked.get("system"))
        return types.SimpleNamespace(
            content=[types.SimpleNamespace(type="text", text="Done." if whole else self.text)], usage=None,
            stop_reason="end_turn" if whole else self.stop_reason,
        )

    def _create(self, **asked):
        self.asked.append(("create", asked))
        return self._final(asked)

    def _stream(self, **asked):
        self.asked.append(("stream", asked))
        return _Stream(self._final(asked))

    def _retrieve(self, model, **settings):
        self.listings.append(self.clock())
        if len(self.listings) in self.failing:
            raise ConnectionError("the Models API did not answer")
        return types.SimpleNamespace(id=model, max_tokens=LISTED)

    def sent(self, which=lambda messages: True) -> list[tuple[str, int | None]]:
        """How each request *which* picks was sent, and its ``max_tokens``.
        Anthropic's requests carry the system turn apart (``system``)."""
        return [(how, asked.get("max_tokens")) for how, asked in self.asked
                if which([{"role": "system", "content": str(asked.get("system"))}, *asked.get("messages", [])])]


def _message(message_id: str, **values) -> str | None:
    """The message *message_id* of messages.md, filled; None when the page
    has no such message, so a checkout without it fails at an assertion."""
    try:
        return agent_text.message(message_id, **values)
    except agent_text.AgentTextError:
        return None


def test_a_failed_listing_gives_the_fallback_and_its_model_is_asked_again_after_ten_minutes(monkeypatch):
    """The first listing fails: that turn and one 599 s later carry the
    fallback, and the listing is not asked again. At 600 s it is, answers,
    and that turn and every one after carry the longest reply it lists, with
    no listing asked again."""
    now = [0.0]
    monkeypatch.setattr(providers, "_lookup_clock", lambda: now[0], raising=False)
    fake = _Anthropic(failing=(1,), clock=lambda: now[0])
    monkeypatch.setitem(sys.modules, "anthropic", fake.module)
    config = ProviderConfig(api_key="k", api_type="anthropic", base_url="", model=MODEL)
    for moment in (0.0, RETRY_S - 1, RETRY_S, 10.0 ** 6):
        now[0] = moment
        turn = providers.run_chat_turn(config, [{"role": "user", "content": "Say done."}])
        assert turn.text == "Done.", turn
    assert fake.listings == [0.0, RETRY_S], fake.listings
    assert [limit for _, limit in fake.sent()] == [FALLBACK, FALLBACK, LISTED, LISTED], fake.asked


@pytest.mark.parametrize("path", PATHS)
def test_a_turn_whose_context_window_filled_keeps_what_it_wrote_and_says_the_window_filled(
        client, user_and_token, tmp_curio, alice_project, monkeypatch, path):
    fake = _Anthropic(text=SO_FAR, stop_reason=CONTEXT_WINDOW_FILLED)
    monkeypatch.setitem(sys.modules, "anthropic", fake.module)
    llm_deployment.change_first(monkeypatch, api_type="anthropic", base_url="", models=(MODEL,))
    _, token = user_and_token
    attachment_id = output_cap._attach(client, token, alice_project)
    ended = output_cap._ended(client, token, alice_project, attachment_id, path)
    line = _message("turn.cut-at-context-window")
    assert line is not None and ended.get("reply") == f"{SO_FAR}\n\n{line}", ended
    saved = output_cap._last_turn(client, token, alice_project, attachment_id)
    assert saved["text"] == ended["reply"]
    assert (saved["execution"]["status"], saved["execution"].get("endedBy")) == ("ok", "cut"), saved["execution"]
    assert len(fake.sent(_is_turn)) == 1, fake.asked

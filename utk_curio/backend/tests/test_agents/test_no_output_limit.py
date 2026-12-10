"""A turn's request carries no output limit of its own.

An OpenAI-compatible turn sends no ``max_tokens``: the model's server stops
the reply at its own limit. Anthropic's API needs one, so an Anthropic turn
sends its model's longest reply, as Anthropic's Models API lists it
(``models.retrieve``), read once per model and base URL, and streams it, as
Anthropic's SDK asks of a request that long. A small request keeps its own
limit, the conversation's title among them.

The OpenAI-compatible model is test_output_cap.py's stub server on
127.0.0.1; Anthropic's SDK is a fake with no socket.
"""

from __future__ import annotations

import json
import sys
import types

import pytest

from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests.test_agents import test_output_cap as output_cap

PATHS = ["run", "run/stream"]
#: The longest reply Anthropic's Models API lists for the test's model.
LISTED = 128_000
#: The Anthropic model the deployment offers.
ANTHROPIC_MODEL = "claude-test"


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
    """Anthropic's SDK as Curio reaches it, with no socket: the Models API
    lists *listed* as the model's longest reply (``models.retrieve``, on a
    copy of the client with settings of its own, ``with_options``, each kept
    in :attr:`copies`), and every request, whole (``messages.create``) or
    streamed (``messages.stream``), is answered "Done." and kept with how it
    was sent."""

    def __init__(self, listed: int):
        self.listed = listed
        self.asked: list[tuple[str, dict]] = []
        self.listings: list[str] = []
        self.copies: list[dict] = []
        self.final = types.SimpleNamespace(
            content=[types.SimpleNamespace(type="text", text="Done.")], usage=None, stop_reason="end_turn",
        )
        client = types.SimpleNamespace(
            messages=types.SimpleNamespace(create=self._create, stream=self._stream),
            models=types.SimpleNamespace(retrieve=self._retrieve),
        )
        client.with_options = lambda **settings: self.copies.append(settings) or client
        self.module = types.SimpleNamespace(
            Anthropic=lambda **settings: client, DefaultHttpxClient=lambda **settings: None, NOT_GIVEN=object(),
        )

    def _create(self, **asked):
        self.asked.append(("create", asked))
        return self.final

    def _stream(self, **asked):
        self.asked.append(("stream", asked))
        return _Stream(self.final)

    def _retrieve(self, model, **settings):
        self.listings.append(model)
        return types.SimpleNamespace(id=model, max_tokens=self.listed)

    def sent(self, which) -> list[tuple[str, int | None]]:
        """How each request *which* picks was sent, and its ``max_tokens``.
        Anthropic's requests carry the system turn apart (``system``)."""
        return [(how, asked.get("max_tokens")) for how, asked in self.asked
                if which([{"role": "system", "content": str(asked.get("system"))}, *asked.get("messages", [])])]


@pytest.mark.parametrize("path", PATHS)
def test_an_openai_compatible_turn_asks_with_no_output_limit(
        client, user_and_token, tmp_curio, alice_project, monkeypatch, path):
    """The turn's request sends no ``max_tokens``, and the title's its own."""
    server = output_cap._ModelServer(())
    try:
        llm_deployment.change_first(monkeypatch, base_url=server.base_url)
        _, token = user_and_token
        attachment_id = output_cap._attach(client, token, alice_project)
        ended = output_cap._ended(client, token, alice_project, attachment_id, path)
        assert ended.get("reply") == "Done.", ended
        turn = [asked for asked in server.requests if _is_turn(asked.get("messages"))]
        assert len(turn) == 1, server.requests
        assert {"max_tokens", "max_completion_tokens"} & set(turn[0]) == set(), turn[0]
        title = [asked.get("max_tokens") for asked in server.requests if _is_title(asked.get("messages"))]
        assert title == [titles.TITLE_MAX_OUTPUT_TOKENS], title
        saved = output_cap._last_turn(client, token, alice_project, attachment_id)
        assert saved["execution"]["status"] == "ok", saved["execution"]
    finally:
        server.close()


@pytest.mark.parametrize("path", PATHS)
def test_an_anthropic_turn_asks_for_its_models_longest_reply_and_streams_it(
        client, user_and_token, tmp_curio, alice_project, monkeypatch, path):
    """Two turns on Anthropic: each request is streamed with the longest
    reply the Models API lists for the model, which is asked once, on the
    turn's client, within 20 s and with no retry. The title, a small
    request, is sent whole with its own limit."""
    fake = _Anthropic(LISTED)
    monkeypatch.setitem(sys.modules, "anthropic", fake.module)
    getattr(providers, "_anthropic_maxima", {}).clear()
    llm_deployment.change_first(monkeypatch, api_type="anthropic", base_url="", models=(ANTHROPIC_MODEL,))
    _, token = user_and_token
    attachment_id = output_cap._attach(client, token, alice_project)
    for _ in range(2):
        ended = output_cap._ended(client, token, alice_project, attachment_id, path)
        assert ended.get("reply") == "Done.", ended
    assert fake.sent(_is_turn) == [("stream", LISTED)] * 2, fake.asked
    assert fake.listings == [ANTHROPIC_MODEL], fake.listings
    assert fake.copies == [{"timeout": 20.0, "max_retries": 0}], fake.copies
    assert fake.sent(_is_title) == [("create", titles.TITLE_MAX_OUTPUT_TOKENS)], fake.asked
